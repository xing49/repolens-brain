"""Follow unique Python renames and moves through committed source, including ambiguity."""

from pathlib import Path

import networkx as nx
import pytest
from git import Actor, Repo

from repolens_brain.core.history_evidence import trace_python_function
from repolens_brain.core.review_context import build_review_context
from repolens_brain.edit_hook import historical_fixes


@pytest.fixture
def project(tmp_path):
    actor = Actor("Fixture", "test@example.invalid")
    with Repo.init(tmp_path) as repo:
        def commit(files, title="change"):
            for filename, source in files.items():
                path = tmp_path / filename
                if source is None:
                    path.unlink()
                else:
                    path.write_text(source, encoding="utf-8")
            repo.git.add("-A")
            return repo.index.commit(title, author=actor, committer=actor).hexsha
        yield tmp_path, commit


def trace(root, name="current", path="module.py", role=None, limit=20):
    return trace_python_function(root, path, Path(path).stem + "." + name, role, limit, include_patch=True)


def fn(name, value=1):
    return f"def {name}(x):\n    return max(x, {value})\n\n"


def test_rename_chain_and_earlier_fix(project):
    root, commit = project
    initial = commit({"module.py": fn("first", 0)})
    fix = commit({"module.py": fn("first")}, "fix: minimum")
    first = commit({"module.py": fn("intermediate")})
    last = commit({"module.py": fn("current")})
    rows, history = trace(root)
    assert history["status"] == "complete"
    assert [r["commit_id"] for r in rows] == [last, first, fix, initial]
    assert [r["change"] for r in rows] == ["renamed", "renamed", "modified", "added"]
    assert rows[0]["previous_name"] == "intermediate"
    assert rows[2]["name"] == "first"
    rows, history = trace(root, limit=1)
    assert len(rows) == 1 and history["has_more"]
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": "max(x, 1)", "new_string": "max(x, 0)"}}
    warning, = historical_fixes(event)
    assert warning["risk"] == "high" and warning["commit_id"] == fix
    assert warning["historical_name"] == "first"


def test_rename_across_files_in_review(project):
    import json
    root, commit = project
    old = commit({"source.py": fn("old") + fn("keep", 3), "module.py": fn("stay", 4)})
    commit({"source.py": fn("keep", 3), "module.py": fn("stay", 4) + fn("current")})
    graph = nx.DiGraph()
    graph.add_node("module.current", type="function", file="module.py")
    folder = root / "outputs/full/code"
    folder.mkdir(parents=True)
    (folder / "graph.json").write_text(json.dumps(nx.node_link_data(graph, edges="links")))
    packet = build_review_context(root, "module.current")
    latest, earlier = packet["changes"]
    assert latest["previous_path"] == "source.py" and latest["previous_name"] == "old"
    assert latest["change"] == "renamed" and latest["name"] == "current"
    assert earlier["commit_id"] == old and earlier["name"] == "old"


@pytest.mark.parametrize("role", ["getter", "setter"])
def test_property_pair_rename_preserves_accessor(project, role):
    root, commit = project
    text = ("class Item:\n    @property\n    def cost(self):\n        return self._amount\n"
            "    @cost.setter\n    def cost(self, x):\n        self._amount = max(0, x)\n")
    initial = commit({"module.py": text})
    commit({"module.py": text.replace("cost", "price")})
    rows, _ = trace(root, "Item.price", role=role)
    assert [r["change"] for r in rows] == ["renamed", "added"]
    assert rows[0]["previous_name"] == "Item.cost"
    assert rows[1]["commit_id"] == initial
    assert all(r["accessor"] == role for r in rows)


@pytest.mark.parametrize("original,updated", [
    (fn("old"), fn("old") + fn("current")),
    (fn("old") + fn("also"), fn("current")),
    (fn("old"), fn("new") + fn("current")),
    (fn("old"), fn("current", 9)),
    ("def old(): pass\n", "def current(): pass\n"),
    ("def old(): return None\n", "def current(): return None\n"),
])
def test_copy_ambiguity_or_stub_does_not_inherit(project, original, updated):
    root, commit = project
    commit({"module.py": original})
    new = commit({"module.py": updated})
    rows, _ = trace(root)
    assert [(r["commit_id"], r["change"]) for r in rows] == [(new, "added")]
