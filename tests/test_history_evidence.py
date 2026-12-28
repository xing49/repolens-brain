"""Regression coverage for function lineage independent of the evolution cache."""

import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys

import networkx as nx
import pytest
from git import Actor, Repo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.core.history_evidence import trace_python_function
from repolens_brain.core.query_engine import QueryEngine


@pytest.fixture
def history_repo(tmp_path):
    repo = Repo.init(tmp_path)
    author = Actor("Test Author", "test@example.invalid")

    def commit(message, **files):
        for filename, content in files.items():
            path = tmp_path / filename
            if content is None:
                path.unlink()
            else:
                path.write_text(content, encoding="utf-8")
        repo.git.add("-A")
        return repo.index.commit(message, author=author, committer=author).hexsha

    return tmp_path, commit


def engine_for(repo_path: Path, node_id: str, filename: str) -> QueryEngine:
    engine = QueryEngine(repo_path)
    engine.graph = nx.DiGraph()
    engine.graph.add_node(node_id, name=node_id.rsplit(".", 1)[-1], type="function", file=filename)
    return engine


def test_tuple_lambda_isolation_uses_structure_when_parser_reports_generic_error():
    from repolens_brain.core.history_evidence import _without_legacy_sibling

    source = b"def other():\n    return lambda (left, right): left\n\ndef count(): return 4\n"
    generic = SyntaxError("invalid syntax", ("mod.py", 2, 19, source.splitlines()[1].decode()))
    tree = _without_legacy_sibling(source, "count", generic)
    assert [(n.name, n.lineno) for n in tree.body] == [("count", 4)]
    # Ordinary lambdas, a second syntax error, and errors in the target must still fail.
    for changed in (source.replace(b"(left, right)", b"left"), source.replace(b": left", b": left +"),
                    source.replace(b"return 4", b"return +")):
        with pytest.raises(SyntaxError):
            _without_legacy_sibling(changed, "count", generic)
    with pytest.raises(SyntaxError):
        _without_legacy_sibling(source, "other", generic)


def test_legacy_lambda_outside_function_preserves_original_lines(history_repo):
    root, commit = history_repo
    legacy = "def other():\n    return lambda (a, b): a\n\n"
    old = "def count():\n    return 0\n"
    new = old.replace("0", "1")
    initial = commit("initial", **{"mod.py": legacy + old})
    fix = commit("fix: count", **{"mod.py": legacy + new})
    commit("modernize other", **{"mod.py": "def other(): pass\n" + new})
    changes, status = trace_python_function(root, "mod.py", "mod.count", None)
    assert [row["commit_id"] for row in changes] == [fix, initial]
    assert [row["line"] for row in changes] == [4, 4]
    assert status["status"] == "complete" and status["isolated_revisions"] == 2
    preview = CliRunner().invoke(app, ["check-edit", "mod.py", "--repo", str(root),
                                      "--old", "return 1", "--new", "return 0", "--json"])
    assert preview.exit_code == 0, preview.output
    payload = json.loads(preview.output)
    assert payload["isolated_revisions"] == {"mod.count": 2}
    assert payload["historical_fixes"][0]["commit_id"] == fix
    assert payload["historical_fixes"][0]["risk"] == "high"
    assert (root / "mod.py").read_text(encoding="utf-8") == "def other(): pass\n" + new


@pytest.mark.parametrize("broken", [
    "def count():\n    return lambda (x, y): x\n",
    "def other():\n    return lambda (x, y): x\n\ndef count():\n    return lambda (x, y): y\n",
    "def other():\n    return lambda (x, y): x\n\nthis is invalid !\ndef count(): pass\n",
    "def other():\n    return lambda (x, y): x\n\ndef count(:\n    return 2\n",
    "def other():\n    return lambda (x, y): x\n\ndef count(): pass\ndef count(): pass\n",
])
def test_legacy_lambda_never_fabricates_a_parent(history_repo, broken):
    root, commit = history_repo
    commit("old code", **{"mod.py": broken})
    commit("modernize", **{"mod.py": "def count():\n    return 1\n"})
    rows, status = trace_python_function(root, "mod.py", "mod.count", None)
    assert not rows
    assert status["status"] == "partial"


def test_shallow_checkout_and_linked_worktree_stop_at_boundary(history_repo):
    root, commit = history_repo
    commit("initial", **{"mod.py": "def count(): return 1\n"})
    commit("second", **{"mod.py": "def count(): return 2\n"})
    shallow, linked = root / "limited", root / "linked"
    with Repo.clone_from(root.as_uri(), shallow, depth=1) as repo:
        repo.git.worktree("add", "--detach", str(linked), "HEAD")
        for path in (shallow, linked):
            rows, status = trace_python_function(path, "mod.py", "mod.count", None)
            assert status["status"] == "partial" and "shallow" in status["detail"]
            assert len(rows) == 1


def test_inspection_reuses_blobs_and_refreshes_after_commit(history_repo, monkeypatch):
    from repolens_brain.core import history_evidence as history

    root, commit = history_repo
    source = "def count(): return 0\n"
    first = commit("first", **{"mod.py": source})
    second = commit("second", **{"mod.py": source.replace("0", "1")})
    parses = []
    original = history._definitions

    def tracked(tree, name=None, **kwargs):
        parses.append(name)
        return original(tree, name, **kwargs)

    monkeypatch.setattr(history, "_definitions", tracked)
    rows, _ = trace_python_function(root, "mod.py", "mod.count", None)
    assert [r["commit_id"] for r in rows] == [second, first]
    assert parses == ["count", "count"]
    third = commit("third", **{"mod.py": source.replace("0", "2")})
    rows, _ = trace_python_function(root, "mod.py", "mod.count", None)
    assert rows[0]["commit_id"] == third


def test_multiple_edit_checks_use_one_snapshot(history_repo, monkeypatch):
    from repolens_brain import edit_hook

    root, commit = history_repo
    source = "def one(): return 1\ndef two(): return 1\n"
    revision = commit("initial", **{"mod.py": source})
    (root / "mod.py").write_text(source.replace("1", "2"), encoding="utf-8")
    heads = []

    def track(*args, **kwargs):
        if heads:
            commit("new HEAD", **{"mod.py": source.replace("1", "3")})
        rows, status = trace_python_function(*args, **kwargs)
        heads.append(rows[0]["commit_id"])
        return rows, status

    monkeypatch.setattr(edit_hook, "trace_python_function", track)
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {"file_path": "mod.py"}}
    assert edit_hook.inspect_edit(event, from_head=True)["checked"] == 2
    assert heads == [revision, revision]


def test_history_does_not_dump_unrelated_ast(history_repo, monkeypatch):
    import ast
    root, commit = history_repo
    commit("add", **{"mod.py": "def other(): pass\nclass A:\n    def count(self): return 1\n"})
    original = ast.dump
    calls = []

    def track(node, *args, **kwargs):
        if isinstance(node, ast.FunctionDef):
            calls.append(node.name)
        return original(node, *args, **kwargs)

    monkeypatch.setattr(ast, "dump", track)
    rows, status = trace_python_function(root, "mod.py", "mod.A.count", None)
    assert len(rows) == 1 and status["status"] == "complete"
    assert "other" not in calls


def test_function_history_crosses_file_rename_and_move_between_existing_files(history_repo):
    path, commit = history_repo
    with Repo(path) as repo:
        repo.git.config("diff.renames", "false")
    initial = commit("Initial functions", **{
        "old.py": "def calculate():\n    return 1\n\ndef keep():\n    return 0\n",
        "destination.py": "def existing():\n    return 0\n",
    })
    changed = commit("Adjust calculation", **{
        "old.py": "def calculate():\n    return 2\n\ndef keep():\n    return 0\n",
    })
    commit("Rename source", **{
        "old.py": None,
        "source file.py": "def calculate():\n    return 2\n\ndef keep():\n    return 0\n",
    })
    moved = commit("Move function", **{
        "source file.py": "def keep():\n    return 0\n",
        "destination.py": "def existing():\n    return 0\n\ndef calculate():\n    return 2\n",
    })
    latest = commit("Adjust calculation again", **{
        "destination.py": "def existing():\n    return 0\n\ndef calculate():\n    return 3\n",
    })
    engine = engine_for(path, "destination.calculate", "destination.py")
    result = engine.trace_decision_chain("destination.calculate")

    assert result["commits"] == []  # No repository-wide history index.
    assert result["symbol_history"]["status"] == "complete"
    assert [
        (row["commit_id"], row["path"], row["line"], row["change"])
        for row in result["symbol_changes"]
    ] == [
        (latest, "destination.py", 4, "modified"),
        (moved, "destination.py", 4, "moved"),
        (changed, "old.py", 1, "modified"),
        (initial, "old.py", 1, "added"),
    ]
    assert result["symbol_changes"][1]["previous_path"] == "source file.py"


def test_function_copy_does_not_attach_the_original_history(history_repo):
    path, commit = history_repo
    function = "def calculate():\n    return 1\n"
    commit("Create source", **{"first.py": function})
    copied = commit("Copy function", **{"second.py": function})
    engine = engine_for(path, "second.calculate", "second.py")

    rows = engine.trace_decision_chain("second.calculate")["symbol_changes"]
    assert [(row["commit_id"], row["change"]) for row in rows] == [(copied, "added")]


def test_getter_and_setter_history_are_independent(history_repo):
    path, commit = history_repo
    initial = """class Item:
    @property
    def price(self):
        return self._price

    @price.setter
    def price(self, value):
        self._price = value
"""
    root = commit("Add property", **{"item.py": initial})
    getter_source = initial.replace("return self._price", "return round(self._price, 2)")
    getter_changed = commit("Round on read", **{"item.py": getter_source})
    setter_source = getter_source.replace("self._price = value", "self._price = max(0, value)")
    setter_changed = commit("Clamp on write", **{"item.py": setter_source})
    engine = engine_for(path, "item.Item.price", "item.py")

    getter = engine.trace_decision_chain("item.Item.price")
    setter = engine.trace_decision_chain("item.Item.price", "setter")
    assert getter["symbol_history"]["accessor"] == "getter"
    assert [(row["commit_id"], row["line"]) for row in getter["symbol_changes"]] == [
        (getter_changed, 3), (root, 3),
    ]
    assert setter["symbol_history"]["accessor"] == "setter"
    assert [(row["commit_id"], row["line"]) for row in setter["symbol_changes"]] == [
        (setter_changed, 7), (root, 7),
    ]

    engine._bindings = [{
        "decision_title": "Clamp on write",
        "commit_id": setter_changed,
        "symbol_evidence": [{"node_id": "item.Item.price", "accessor": "setter"}],
    }]
    engine._build_cross_layer_index()
    assert engine.trace_decision_chain("item.Item.price")["direct_decisions"] == []
    setter_decisions = engine.trace_decision_chain("item.Item.price", "setter")["direct_decisions"]
    assert [decision["title"] for decision in setter_decisions] == ["Clamp on write"]

    graph_dir = path / "index"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text(
        json.dumps(nx.node_link_data(engine.graph, edges="links")), encoding="utf-8",
    )
    result = CliRunner().invoke(app, [
        "trace", "item.Item.price", "--repo", str(path), "--data", str(graph_dir),
        "--accessor", "setter",
    ])
    assert result.exit_code == 0, result.output
    assert f"{setter_changed[:12]}  modified at item.py:7" in result.output
    assert "Property accessor: setter" in result.output


@pytest.mark.parametrize("role", ["getter", "setter"])
def test_reordered_property_resumes_at_parent_lines(history_repo, role):
    root, commit = history_repo
    head = "class Item:\n"
    block = ("    @property\n    def price(self):\n        return self._price\n\n"
             "    @price.setter\n    def price(self, n):\n        self._price = n\n\n")
    padding = "".join(f"    flag{i} = {i}\n" for i in range(50))
    initial = commit("initial", **{"item.py": head + padding + block})
    block = block.replace("return self._price", "return round(self._price)")
    getter = commit("round price", **{"item.py": head + padding + block})
    block = block.replace("self._price = n", "self._price = max(n, 0)")
    setter = commit("fix negative prices", **{"item.py": head + padding + block})
    commit("reorder without editing the property", **{"item.py": head + block + padding})
    rows, status = trace_python_function(root, "item.py", "item.Item.price", role)
    assert status["status"] == "complete"
    assert [row["commit_id"] for row in rows] == [getter if role == "getter" else setter, initial]
    assert all(row["accessor"] == role and row["line"] > 50 for row in rows)
    rows, status = trace_python_function(root, "item.py", "item.Item.price", role, limit=1)
    assert len(rows) == 1 and status["has_more"] and status["status"] == "partial"


def test_limit_is_explicit_and_uses_most_recent_changes(history_repo):
    path, commit = history_repo
    commit("Add function", **{"item.py": "def read():\n    return 1\n"})
    latest = commit("Change function", **{"item.py": "def read():\n    return 2\n"})

    changes, coverage = trace_python_function(
        path, "item.py", "item.read", None, limit=1, include_patch=True,
    )

    assert [row["commit_id"] for row in changes] == [latest]
    assert "-    return 1" in changes[0]["patch"]
    assert "+    return 2" in changes[0]["patch"]
    assert coverage["status"] == "partial"
    assert coverage["has_more"]


def test_git_trace_responds_over_mcp_stdio(history_repo):
    path, commit = history_repo
    expected = commit("Add function", **{"item.py": "def read():\n    return 1\n"})
    engine = engine_for(path, "item.read", "item.py")
    index = path / "index"
    index.mkdir()
    (index / "graph.json").write_text(
        json.dumps(nx.node_link_data(engine.graph, edges="links")), encoding="utf-8",
    )
    (index / "evolution_cache.json").write_text("[]", encoding="utf-8")

    async def call_trace():
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "repolens_brain.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env={
                "REPOLENS_REPO_PATH": str(path),
                "REPOLENS_DATA_DIR": str(index),
                "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1",
                "REPOLENS_REMOTE_EMBEDDINGS": "0",
            },
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=10)) as client:
                await client.initialize()
                result = await client.call_tool("trace_decision_chain", {"node_id": "item.read"})
                assert not result.isError, result
                payload = getattr(result, "structuredContent", None) or json.loads(result.content[0].text)
                assert [row["commit_id"] for row in payload["symbol_changes"]] == [expected]

    asyncio.run(call_trace())
