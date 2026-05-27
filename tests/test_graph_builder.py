"""Tests for GraphBuilder."""

import json
from pathlib import Path

from repolens_brain.core.graph_builder import GraphBuilder


class TestGraphBuilder:
    def test_build_creates_graph(self, sample_nodes, sample_edges):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        assert G.number_of_nodes() == 5
        assert G.number_of_edges() == 3

    def test_node_attributes_preserved(self, sample_nodes, sample_edges):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        assert G.nodes["mod.foo"]["type"] == "function"
        assert G.nodes["mod.foo"]["name"] == "foo"
        assert G.nodes["mod.foo"]["file"] == "mod.py"

    def test_edge_types_preserved(self, sample_nodes, sample_edges):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        edge_types = {d["type"] for _, _, d in G.edges(data=True)}
        assert "CALLS" in edge_types
        assert "IMPORTS" in edge_types

    def test_export_json(self, sample_nodes, sample_edges, tmp_path):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        output = tmp_path / "graph.json"
        builder.export_json(G, output)
        assert output.exists()
        data = json.loads(output.read_text())
        assert "nodes" in data
        assert "links" in data

    def test_get_stats(self, sample_nodes, sample_edges):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        stats = builder.get_stats(G)
        assert stats["node_count"] == 5
        assert stats["edge_count"] == 3
        assert stats["orphan_nodes"] >= 0
        assert "function" in stats["node_types"]
        assert "CALLS" in stats["edge_types"]


class TestRoundTrip:
    def test_node_link_roundtrip(self, sample_nodes, sample_edges):
        import networkx as nx
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        data = nx.node_link_data(G, edges="links")
        G2 = nx.node_link_graph(data, edges="links")
        assert G2.number_of_nodes() == G.number_of_nodes()
        assert G2.number_of_edges() == G.number_of_edges()
