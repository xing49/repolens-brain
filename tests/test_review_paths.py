"""Review paths are bounded source witnesses. Only a test report supplies hits."""

import json

from git import Actor, Repo
import networkx as nx
import pytest
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.core.review_context import build_review_context
from repolens_brain.core.review_paths import MAX_LINES, MAX_SITES


def project(root, target, source, caller=None):
    graph = nx.DiGraph()
    symbol = "api." + target
    files = {"api.py": source}
    graph.add_node(symbol, type="function", file="api.py")
    if caller:
        files["view.py"] = caller
        graph.add_node("view.render", type="function", file="view.py")
        graph.add_edge("view.render", symbol, type="CALLS")
    author = Actor("Tests", "test@example.invalid")
    with Repo.init(root) as repo:
        for name, text in files.items():
            (root / name).write_text(text, encoding="utf-8")
        repo.index.add(list(files))
        sha = repo.index.commit("initial", author=author, committer=author).hexsha
    (root / "graph.json").write_text(json.dumps(nx.node_link_data(graph, edges="links")), encoding="utf-8")
    return symbol, sha


def test_guards_early_exits_aliases_and_nested_scopes(tmp_path):
    caller = """from api import read as fetch
def render(value, enabled):
    if not value:
        return None
    def nested():
        return fetch()
    if enabled:
        return value.ready and fetch()
    else:
        return fetch() if value.valid else None
"""
    symbol, sha = project(tmp_path, "read", "def read():\n    return 1\n", caller)
    (tmp_path / "view.py").write_text("raise Exception('dirty workspace')", encoding="utf-8")
    packet = build_review_context(tmp_path, symbol, data_dir=tmp_path, include_paths=True, match="absent")
    paths = packet["paths"]
    assert packet["changes"] == []
    assert paths["revision"] == sha == packet["history"]["revision"]
    assert paths["status"] == "ok" and paths["kind"] == "indexed_call"
    caller, = paths["uses"]
    assert [(s["line"], [(g["condition"], g["when"]) for g in s["guards"]]) for s in caller["sites"]] == [
        (8, [("not value", False), ("enabled", True), ("value.ready", True)]),
        (10, [("not value", False), ("enabled", False), ("value.valid", True)]),
    ]
    assert "nested" not in json.dumps(caller)
    assert "dirty workspace" not in json.dumps(packet)


def test_handlers_protect_only_the_try_body(tmp_path):
    source = """def read():
    data = launch()
    try:
        try:
            return parse(data)
        except SyntaxError:
            return fallback()
        finally:
            close()
    except ValueError:
        raise
"""
    symbol, _ = project(tmp_path, "read", source)
    target = build_review_context(tmp_path, symbol, data_dir=tmp_path, include_paths=True)["paths"]["target"]
    ops = {op["operation"]: (op["handlers"], op["cleanup"]) for op in target["operations"]}
    assert ops == {"launch": ([], []), "parse": ([6, 10], [9]), "fallback": ([10], [9]),
                   "close": ([10], []), "raise": ([], [])}
    assert not target["operations_truncated"]


@pytest.mark.parametrize("accessor,expected", [
    ("getter", "values"), ("setter", "write"), ("deleter", "clear"),
])
def test_property_uses_are_separate_from_calls(tmp_path, accessor, expected):
    source = """class Options:
    @property
    def active(self):
        return self.flag
    @active.setter
    def active(self, value):
        self.flag = value
    @active.deleter
    def active(self):
        del self.flag
    def values(self, force):
        if force or self.active:
            return [1]
        return []
    def write(self):
        self.active = True
    def clear(self):
        del self.active

class Other:
    def unrelated(self):
        return self.active
"""
    symbol, _ = project(tmp_path, "Options.active", source)
    packet = build_review_context(tmp_path, symbol, data_dir=tmp_path, accessor=accessor, include_paths=True)
    assert packet["callers"]["total"] == 0
    paths = packet["paths"]
    assert paths["kind"] == "same_class_" + accessor
    row, = paths["uses"]
    assert row["id"] == "api.Options." + expected
    if accessor == "getter":
        assert row["sites"][0]["guards"] == [{"line": 12, "condition": "force", "when": False}]
        assert row["lines"][-1]["text"].strip() == "return []"


def test_coverage_distinguishes_misses_unknown_lines_and_paths(tmp_path):
    symbol, sha = project(tmp_path, "run", "def run(x):\n    if x:\n        return x\n    return 0\n")
    report = {"revision": sha, "files": {"./api.py": {"executed_lines": [2], "missing_lines": [3]},
                                        "other/api.py": {"executed_lines": [3, 4]}}}
    packet = build_review_context(tmp_path, symbol, data_dir=tmp_path, check_line=3, coverage=report)
    target = packet["paths"]["target"]
    assert target["check"]["coverage"] == "missed"
    assert target["check"]["guards"] == [{"line": 2, "condition": "x", "when": True}]
    assert [line["coverage"] for line in target["lines"]] == ["executed", "missed", "unknown"]
    path = tmp_path / "cov.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    args = ["review", symbol, "--repo", str(tmp_path), "--data", str(tmp_path), "--coverage", str(path)]
    plain = CliRunner().invoke(app, [*args, "--check-line", "3"])
    assert plain.exit_code == 0, plain.output
    assert ">    3 [missed]" in plain.output
    path.write_text("bad", encoding="utf-8")
    bad = CliRunner().invoke(app, [*args, "--json"])
    assert bad.exit_code == 1 and "coverage" in json.loads(bad.stdout)["error"]


@pytest.mark.parametrize("report", [
    {}, {"files": []}, {"revision": "other", "files": {}},
    {"files": {"api.py": {"executed_lines": [True]}}},
    {"files": {"api.py": {"executed_lines": [2], "missing_lines": [2]}}},
    {"files": {"api.py": {}, "./api.py": {}}},
])
def test_invalid_coverage_cannot_be_claimed_as_proof(tmp_path, report):
    symbol, _ = project(tmp_path, "run", "def run():\n    return 1\n")
    result = build_review_context(tmp_path, symbol, data_dir=tmp_path, coverage=report)
    assert "error" in result


def test_priority_limits_and_out_of_body_check(tmp_path):
    source = 'def work():\n    """docstring"""\n    def nested():\n        return 42\n'
    source += "    do_it()\n" * 40 + "    return True\n"
    caller = "def render():\n" + "    work()\n" * 10
    symbol, _ = project(tmp_path, "work", source, caller)
    for invalid in (-1, 1, 2, 4, 46):
        assert "error" in build_review_context(tmp_path, symbol, data_dir=tmp_path, check_line=invalid)
    result = build_review_context(tmp_path, symbol, data_dir=tmp_path, check_line=39)
    paths = result["paths"]
    assert paths["status"] == "partial"
    assert paths["target"]["operations_truncated"]
    assert len(paths["target"]["lines"]) == MAX_LINES
    assert paths["target"]["check"]["line"] == 39
    assert 39 in {line["line"] for line in paths["target"]["lines"]}
    assert paths["target"]["lines"][-1]["line"] == 45
    assert paths["uses"][0]["total_sites"] == 10
    assert len(paths["uses"][0]["sites"]) == MAX_SITES
