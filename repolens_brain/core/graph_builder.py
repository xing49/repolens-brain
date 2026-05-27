"""GraphBuilder — build and export NetworkX DiGraph from Node/Edge lists."""

import json
from collections import Counter
from pathlib import Path
from typing import Dict, List

import networkx as nx

from repolens_brain.storage.models import Node, Edge


class GraphBuilder:
    """Build a directed graph from parsed nodes and edges."""

    def build(self, nodes: List[Node], edges: List[Edge]) -> nx.DiGraph:
        """Create a NetworkX DiGraph with all node/edge metadata."""
        G = nx.DiGraph()

        for n in nodes:
            G.add_node(n.id, type=n.type, name=n.name, file=n.file)

        for e in edges:
            # Only add edge if both endpoints exist (or create target on the fly)
            if e.from_node not in G:
                G.add_node(e.from_node, type="unknown", name=e.from_node, file="")
            if e.to_node not in G:
                G.add_node(e.to_node, type="unknown", name=e.to_node, file="")
            G.add_edge(e.from_node, e.to_node, type=e.type)

        return G

    def export_json(self, graph: nx.DiGraph, output_path: Path) -> None:
        """Serialize graph to JSON in node-link format."""
        data = nx.node_link_data(graph, edges="links")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                               encoding="utf-8")

    def get_top_hubs(self, graph: nx.DiGraph, n: int = 10) -> list[tuple[str, float]]:
        """Return the top-N nodes by out-degree centrality."""
        centrality = nx.out_degree_centrality(graph)
        return sorted(centrality.items(), key=lambda x: x[1], reverse=True)[:n]

    def get_stats(self, graph: nx.DiGraph) -> dict:
        """Return summary statistics for the graph."""
        edge_types = Counter(d["type"] for _, _, d in graph.edges(data=True))
        node_types = Counter(d["type"] for _, d in graph.nodes(data=True))
        orphans = sum(1 for n in graph.nodes() if graph.degree(n) == 0)
        return {
            "node_count": graph.number_of_nodes(),
            "edge_count": graph.number_of_edges(),
            "node_types": dict(node_types),
            "edge_types": dict(edge_types),
            "orphan_nodes": orphans,
        }
