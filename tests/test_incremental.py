"""Tests for incremental analysis helpers."""

import json
from pathlib import Path

import pytest
from git import Actor, Repo

from repolens_brain.core.incremental import (
    _matches_stem,
    changed_files,
    remove_file_contributions,
)
from repolens_brain.storage.models import Edge, Node
from repolens_brain.core.parser import ASTParser
from repolens_brain.pipelines.scan_pipeline import ScanPipeline


class TestMatchesStem:
    def test_exact_match(self):
        assert _matches_stem("core.parser", "core.parser")

    def test_child_node(self):
        assert _matches_stem("core.parser.ASTParser.parse_file", "core.parser")

    def test_no_match_different_file(self):
        assert not _matches_stem("core.parser_v2.ASTParser", "core.parser")

    def test_no_match_common_prefix(self):
        assert not _matches_stem("core.parse", "core.parser")

    def test_file_node_matches(self):
        assert _matches_stem("core.parser", "core.parser")


class TestRemoveFileContributions:
    def test_removes_incoming_edges(self, tmp_path):
        nodes = [Node("a.run", "function", "run", "a.py")]
        edges = [Edge("b.call", "a.run", "CALLS")]
        assert remove_file_contributions(nodes, edges, [tmp_path / "a.py"], tmp_path) == ([], [])

    def test_removes_file_and_children(self):
        nodes = [
            Node(id="core.parser", type="file", name="parser.py", file="core/parser.py"),
            Node(id="core.parser.ASTParser", type="class", name="ASTParser", file="core/parser.py"),
            Node(id="core.parser.ASTParser.parse_file", type="function", name="parse_file", file="core/parser.py"),
            Node(id="core.graph_builder", type="file", name="graph_builder.py", file="core/graph_builder.py"),
        ]
        edges = [
            Edge(from_node="core.parser.ASTParser.parse_file", to_node="core.graph_builder", type="CALLS"),
            Edge(from_node="core.parser.ASTParser", to_node="core.parser.ASTParser.parse_file", type="CALLS"),
        ]
        kept_n, kept_e = remove_file_contributions(
            nodes, edges,
            [Path("core/parser.py")],
            Path("."),
        )
        assert len(kept_n) == 1
        assert kept_n[0].id == "core.graph_builder"
        # Both edges originate from removed nodes, so both removed
        assert len(kept_e) == 0

    def test_keeps_unrelated_nodes(self):
        nodes = [
            Node(id="a.foo", type="file", name="foo.py", file="a/foo.py"),
            Node(id="b.bar", type="file", name="bar.py", file="b/bar.py"),
        ]
        edges = []
        kept_n, _ = remove_file_contributions(
            nodes, edges,
            [Path("b/bar.py")],
            Path("."),
        )
        assert len(kept_n) == 1
        assert kept_n[0].id == "a.foo"

    def test_does_not_cross_file_prefix(self):
        """parser.py and parser_v2.py should not interfere."""
        nodes = [
            Node(id="x.parser", type="file", name="parser.py", file="x/parser.py"),
            Node(id="x.parser_v2", type="file", name="parser_v2.py", file="x/parser_v2.py"),
            Node(id="x.parser.func", type="function", name="func", file="x/parser.py"),
            Node(id="x.parser_v2.func", type="function", name="func", file="x/parser_v2.py"),
        ]
        edges = []
        kept_n, _ = remove_file_contributions(
            nodes, edges,
            [Path("x/parser.py")],
            Path("."),
        )
        kept_ids = {n.id for n in kept_n}
        assert "x.parser_v2" in kept_ids
        assert "x.parser_v2.func" in kept_ids
        assert "x.parser" not in kept_ids
        assert "x.parser.func" not in kept_ids


@pytest.fixture
def indexed_project(tmp_path):
    root = tmp_path / "source"
    actor = Actor("Scan Test", "scan@example.invalid")
    with Repo.init(root) as repo:
        (root / "helper.py").write_text("def helper(): pass\n")
        (root / "main.py").write_text("from helper import helper\ndef run(): helper()\n")
        repo.index.add(["helper.py", "main.py"])
        repo.index.commit("initial", author=actor, committer=actor)
        scan = ScanPipeline(root, tmp_path / "index", language="python")
        scan.run(incremental=True)
        yield scan, repo


def compare_full_scan(scan):
    actual = scan.run(incremental=True)
    clean = ScanPipeline(scan.repo_path, scan.output_dir.parent / "clean", language="python")
    assert actual == clean.run()
    graph = (scan.output_dir / "graph.json").read_bytes()
    assert graph == (clean.output_dir / "graph.json").read_bytes()
    return json.loads(graph)


@pytest.mark.parametrize("rename", [False, True])
def test_removed_source_and_dangling_caller(indexed_project, rename):
    scan, repo = indexed_project
    if rename:
        repo.git.mv("helper.py", "moved.py")
    else:
        repo.git.rm("helper.py")
    actor = Actor("Scan Test", "scan@example.invalid")
    repo.index.commit("move or remove", author=actor, committer=actor)
    changes = changed_files(scan.repo_path, "HEAD^")
    assert scan.repo_path / "helper.py" in changes
    if rename:
        assert scan.repo_path / "moved.py" in changes
    graph = compare_full_scan(scan)
    assert not {"helper", "helper.helper"} & {node["id"] for node in graph["nodes"]}
    assert not any(link["target"] == "moved.helper" for link in graph["links"])
    (scan.repo_path / "helper.py").write_text("def helper(): pass\n")
    restored = compare_full_scan(scan)
    assert {"source": "main.run", "target": "helper.helper", "type": "CALLS"} in restored["links"]


def test_reverted_dirty_changes_and_missing_graph(indexed_project):
    scan, _ = indexed_project
    path = scan.repo_path / "helper.py"
    original = path.read_bytes()
    path.write_text("def other(): pass\n")
    compare_full_scan(scan)
    path.write_bytes(original)
    compare_full_scan(scan)
    (scan.output_dir / "graph.json").unlink()
    compare_full_scan(scan)


def test_old_scan_state_and_damaged_cache_rebuild(indexed_project):
    scan, _ = indexed_project
    path = scan.output_dir / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    legacy = {key: state[key] for key in ("last_commit", "file_hashes")}
    for contents in (json.dumps(legacy), '{"file_hashes":'):
        path.write_text(contents, encoding="utf-8")
        (scan.output_dir / "graph.json").write_text('{"nodes": [], "links": []}')
        compare_full_scan(scan)


def test_incremental_reuses_unchanged_parses_and_rechecks_targets(indexed_project, monkeypatch):
    scan, _ = indexed_project
    path = scan.repo_path / "helper.py"
    path.write_text("def helper(): return 42\n")
    parsed = []
    parse = ASTParser.parse_file

    def record(self, file_path, root_path):
        parsed.append(file_path.name)
        return parse(self, file_path, root_path)

    monkeypatch.setattr(ASTParser, "parse_file", record)
    scan.run(incremental=True)
    scan.run(incremental=True)
    assert parsed == ["helper.py"]
    graph = json.loads((scan.output_dir / "graph.json").read_text(encoding="utf-8"))
    assert {"source": "main.run", "target": "helper.helper", "type": "CALLS"} in graph["links"]
