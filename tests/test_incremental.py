"""Tests for incremental analysis helpers."""

from pathlib import Path

from repolens_brain.core.incremental import (
    _matches_stem,
    remove_file_contributions,
)
from repolens_brain.storage.models import Edge, Node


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
