"""Contract tests for the same local review through CLI and real MCP stdio."""

import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys

from git import Actor, Repo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import networkx as nx
import pytest
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.core.query_engine import QueryEngine
from repolens_brain.core.review_context import MAX_MESSAGE, MAX_PATCH, build_review_context
from repolens_brain.mcp_server import review_change_prompt


def commit(root, source, message):
    author = Actor("Review Test", "review@example.invalid")
    (root / "billing.py").write_text(source, encoding="utf-8")
    with Repo(root) as repo:
        repo.index.add(["billing.py"])
        return repo.index.commit(message, author=author, committer=author).hexsha


def index(root, graph):
    path = root / "outputs/full/code/graph.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(nx.node_link_data(graph, edges="links")), encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    Repo.init(tmp_path).close()
    source = "def rate():\n    return 0\n\n\ndef other():\n    return 2\n"
    first = commit(tmp_path, source, "initial")
    source = source.replace("return 0", "return 1")
    fix = commit(tmp_path, source, "fix: minimum rate\n\nKeep the minimum at one.\n")
    commit(tmp_path, source.replace("return 2", "return 3"), "unrelated change")
    graph = nx.DiGraph()
    graph.add_node("billing.rate", file="billing.py", type="function")
    graph.add_node("billing.C", file="billing.py", type="class")
    graph.add_edge("billing.C", "billing.rate", type="CONTAINS")
    for i in reversed(range(7)):
        graph.add_node(f"invoice.pay{i}", file="pkg\\invoice.py", type="function")
        graph.add_edge(f"invoice.pay{i}", "billing.rate", type="CALLS")
    graph.add_edge("billing.rate", "external:len", type="CALLS")
    graph.add_node("billing.local", file="billing.py", type="function")
    graph.add_edge("billing.rate", "billing.local", type="CALLS")
    index(tmp_path, graph)
    return tmp_path, graph, first, fix


def test_review_only_reads_graph_and_symbol_history(project, monkeypatch):
    root, _, first, fix = project
    monkeypatch.setattr(QueryEngine, "load_all", lambda self: pytest.fail("loads unrelated layers"))
    packet = build_review_context(root, "billing.rate")
    assert "paths" not in packet and "revision" not in packet["history"]
    assert packet["history"]["status"] == "complete"
    assert [item["commit_id"] for item in packet["changes"]] == [fix, first]
    change = packet["changes"][0]
    assert change["path"] == "billing.py" and change["line"] == 1
    assert "Keep the minimum at one." in change["message"]
    assert "+    return 1" in change["patch"]
    assert "unrelated change" not in json.dumps(packet)
    assert packet["callers"]["total"] == 7
    assert [item["id"] for item in packet["callers"]["items"]] == [
        f"invoice.pay{i}" for i in range(5)
    ]
    assert packet["callers"]["items"][0]["file"] == "pkg/invoice.py"
    assert packet["callees"]["items"] == [
        {"id": "billing.local", "file": "billing.py"},
        {"id": "external:len", "file": None},
    ]


def test_truncation_is_not_silent(project):
    root, _, _, _ = project
    message = "fix: [blue] " + "文" * 750
    commit(root, "def rate():\n    return " + repr("x" * 1500) + "\n", message)
    packet = build_review_context(root, "billing.rate", limit=1)
    assert packet["history"]["has_more"]
    assert packet["history"]["status"] == "partial"
    row, = packet["changes"]
    assert row["message_truncated"] and row["message"] == message[:MAX_MESSAGE]
    assert row["patch_truncated"] and len(row["patch"]) == MAX_PATCH
    plain = CliRunner().invoke(app, ["review", "billing.rate", "--repo", str(root), "-n", "1"])
    assert plain.exit_code == 0, plain.output
    assert "[blue]" in plain.output
    assert "git show " + row["commit_id"] in plain.output


def test_property_accessors_stay_separate(project):
    root, graph, _, _ = project
    source = (
        "class Cart:\n    @property\n    def total(self):\n        return self._total\n"
        "    @total.setter\n    def total(self, value):\n        self._total = value\n"
    )
    first = commit(root, source, "Add total")
    updated = commit(root, source.replace("= value", "= max(0, value)"), "fix: setter")
    graph.add_node("billing.Cart.total", file="billing.py", type="function")
    index(root, graph)
    getter = build_review_context(root, "billing.Cart.total")
    setter = build_review_context(root, "billing.Cart.total", accessor="setter")
    assert getter["history"]["accessor"] == "getter"
    assert [row["commit_id"] for row in getter["changes"]] == [first]
    assert [row["commit_id"] for row in setter["changes"]] == [updated, first]


@pytest.mark.parametrize("args, expected", [
    (["billing.C"], "Python function"), (["wrong"], "qualified ID"),
    (["billing.rate", "--limit", "0"], "1 to 5"),
    (["billing.rate", "--limit", "6"], "1 to 5"),
    (["billing.rate", "--accessor", "unknown"], "getter"),
])
def test_cli_emits_json_errors(project, args, expected):
    result = CliRunner().invoke(app, ["review", *args, "--repo", str(project[0]), "--json"])
    assert result.exit_code == 1
    assert expected in json.loads(result.stdout)["error"]


def test_missing_or_corrupt_index_has_an_actionable_error(tmp_path):
    assert "init" in build_review_context(tmp_path, "billing.rate")["error"]
    (tmp_path / "graph.json").write_text("{", encoding="utf-8")
    error = build_review_context(tmp_path, "billing.rate", data_dir=tmp_path)
    assert "init" in error["error"]


def test_uncommitted_definition_is_not_presented_as_verified(project):
    root, _, _, _ = project
    result = CliRunner().invoke(app, ["review", "billing.local", "--repo", str(root), "--json"])
    assert result.exit_code == 1
    packet = json.loads(result.stdout)
    assert packet["changes"] == []
    assert packet["history"]["status"] == "unavailable"


def test_cli_matches_real_stdio_mcp_and_prompt(project):
    root, _, _, fix = project
    args = ["review", "billing.rate", "--repo", str(root), "--json", "--data", str(root / "outputs/full/code")]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    packet = json.loads(result.stdout)
    assert packet["changes"][0]["commit_id"] == fix
    assert "review_context" in review_change_prompt("billing.rate", "Drop the minimum")
    focus_result = CliRunner().invoke(app, [*args, "--match", "minimum"])
    assert focus_result.exit_code == 0, focus_result.output
    focused = json.loads(focus_result.stdout)
    assert focused["focus"]["matching_changes_found"] == 1
    report = {"files": {"billing.py": {"executed_lines": [2]}}}
    report_file = root / "coverage.json"
    report_file.write_text(json.dumps(report), encoding="utf-8")
    path_args = [*args, "--check-line", "2", "--coverage", str(report_file)]
    paths_result = CliRunner().invoke(app, path_args)
    assert paths_result.exit_code == 0, paths_result.output
    checked = json.loads(paths_result.stdout)
    assert checked["paths"]["target"]["check"]["coverage"] == "executed"
    assert checked["paths"]["status"] == "partial"
    assert len(checked["paths"]["unresolved"]) == 5

    async def run():
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "repolens_brain.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env={
                "REPOLENS_REPO_PATH": str(root),
                "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1",
                "REPOLENS_REMOTE_EMBEDDINGS": "0",
            },
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=30)) as client:
                await client.initialize()
                found = await client.call_tool("ask_code", {"query": "rate"})
                assert not found.isError, found
                symbols = getattr(found, "structuredContent", None) or json.loads(found.content[0].text)
                assert "billing.rate" in [row["id"] for row in symbols["matches"]]
                answer = await client.call_tool("review_context", {"node_id": "billing.rate"})
                assert not answer.isError, answer
                payload = getattr(answer, "structuredContent", None) or json.loads(answer.content[0].text)
                assert payload == packet
                answer = await client.call_tool("review_context", {
                    "node_id": "billing.rate", "match": "minimum",
                })
                assert not answer.isError, answer
                payload = getattr(answer, "structuredContent", None) or json.loads(answer.content[0].text)
                assert payload == focused
                answer = await client.call_tool("review_context", {
                    "node_id": "billing.rate", "coverage": report, "check_line": 2,
                })
                assert not answer.isError, answer
                payload = getattr(answer, "structuredContent", None) or json.loads(answer.content[0].text)
                assert payload == checked

    asyncio.run(run())

def test_focus_finds_an_older_change_without_matching_unchanged_context(project):
    root, _, _, _ = project
    source = "def rate():\n    total = 0\n    return total\n"
    fix = commit(root, source.replace("total = 0", "total = 10"), "fix: FLOOR_TEN")
    for i in range(1, 5):
        commit(root, source.replace("total = 0", "total = 10").replace(
            "return total", f"return total + {i}"
        ), f"Add adjustment {i}")
    assert fix not in [
        row["commit_id"] for row in build_review_context(root, "billing.rate")["changes"]
    ]
    packet = build_review_context(root, "billing.rate", match=" floor_ten ")
    row, = packet["changes"]
    assert row["commit_id"] == fix and row["matched_in"] == ["subject"]
    assert packet["focus"]["term"] == "floor_ten"
    assert packet["focus"]["verified_changes_searched"] > 3

    # Later revisions retain this line as context. Only the commit modifying it can match.
    by_patch = build_review_context(root, "billing.rate", match="TOTAL = 10", limit=5)
    row, = by_patch["changes"]
    assert row["commit_id"] == fix and row["matched_in"] == ["patch"]
    none = build_review_context(root, "billing.rate", match="nonexistent term")
    assert none["changes"] == [] and none["focus"]["matching_changes_found"] == 0
    assert not none["focus"]["search_incomplete"]


def test_focus_uses_bounded_verified_scan_and_flags_search_gaps(project, monkeypatch):
    root, _, _, _ = project
    from repolens_brain.core import review_context

    def bounded(*args, limit, **kwargs):
        assert limit == 20
        assert kwargs["include_commit_message"]
        return [{
            "commit_id": "a" * 40, "date": "2026-12-15", "change": "modified",
            "path": "billing.py", "line": 1, "message": "Other subject",
            "commit_message": "Other subject\n\nDo not match the body.",
            "patch": "--- a/billing.py\n+++ b/billing.py\n@@ -1,2 +1,2 @@\n-b\n+a",
            "patch_truncated": True,
        }], {"status": "complete", "has_more": False, "limit": limit, "accessor": None}

    monkeypatch.setattr(review_context, "trace_python_function", bounded)
    for term in ("billing.py", "the body"):
        packet = build_review_context(root, "billing.rate", match=term)
        assert packet["changes"] == []
        assert packet["focus"]["search_incomplete"]


@pytest.mark.parametrize("term", [" ", "x" * 121, "two\nlines"])
def test_cli_rejects_invalid_focus(project, term):
    result = CliRunner().invoke(app, [
        "review", "billing.rate", "--repo", str(project[0]), "--match", term, "--json",
    ])
    assert result.exit_code == 1
    assert "single-line literal" in json.loads(result.stdout)["error"]
