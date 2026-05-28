"""ScanPipeline — orchestrate parse → build → output."""

import logging
import time
from pathlib import Path
from typing import Dict, List, Union

from repolens_brain.core.incremental import (
    ScanState,
    changed_files,
    remove_file_contributions,
)
from repolens_brain.core.lang_profiles import LanguageProfile
from repolens_brain.core.parser import ASTParser, _is_excluded
from repolens_brain.core.graph_builder import GraphBuilder
from repolens_brain.core.markdown_writer import MarkdownWriter
from repolens_brain.core.symbol_resolver import SymbolResolver
from repolens_brain.core.visualizer import generate_html
from repolens_brain.storage.models import Edge, Node

logger = logging.getLogger(__name__)


class ScanPipeline:
    """Orchestrate a full scan: AST parse → graph build → markdown + JSON output.

    When *language* is ``"auto"`` or ``None``, all languages detected in the
    repository are parsed and merged into a single graph.
    """

    def __init__(
        self,
        repo_path: Path,
        output_dir: Path,
        language: str | LanguageProfile | None = None,
    ):
        self.repo_path = repo_path.resolve()
        self.output_dir = output_dir.resolve()
        self.language = language

    def run(self, incremental: bool = False) -> dict:
        """Run the scan pipeline end-to-end. Returns graph statistics."""
        if incremental:
            return self._run_incremental()
        return self._run_full()

    # ── parser resolution ────────────────────────────────────────────────

    def _get_parsers(self) -> Dict[str, ASTParser]:
        """Resolve language → ASTParser mapping.

        - ``"auto"`` or ``None``: auto-detect via ``ASTParser.auto()``
        - single language string: one parser
        - LanguageProfile: one parser
        """
        if self.language is None or self.language == "auto":
            parsers = ASTParser.auto(self.repo_path)
            if not parsers:
                logger.warning("No source files detected — defaulting to python")
                return {"python": ASTParser(language="python")}
            return parsers
        return {"python": ASTParser(language=self.language)}

    def _get_profile_extensions(self) -> set[str]:
        """Collect all file extensions across all resolved parsers."""
        exts: set[str] = set()
        for parser in self._get_parsers().values():
            exts.update(parser.profile.extensions)
        return exts

    # ── full scan ────────────────────────────────────────────────────────

    def _run_full(self) -> dict:
        t0 = time.perf_counter()
        parsers = self._get_parsers()
        lang_names = ", ".join(parsers)
        logger.info("Parsing %s (languages: %s) ...", self.repo_path, lang_names)

        all_nodes: List[Node] = []
        all_edges: List[Edge] = []
        for lang_name, parser in parsers.items():
            logger.info("  → %s ...", lang_name)
            nodes, edges = parser.parse_directory(self.repo_path)
            logger.info("  → %s: %d nodes, %d edges", lang_name, len(nodes), len(edges))
            all_nodes.extend(nodes)
            all_edges.extend(edges)

        logger.info("Total: %d nodes, %d edges", len(all_nodes), len(all_edges))
        all_nodes, all_edges = self._resolve_and_build(all_nodes, all_edges)
        stats = self._build_and_export(all_nodes, all_edges)

        self._save_state()
        elapsed = time.perf_counter() - t0
        logger.info("Full scan completed in %.1fs", elapsed)
        return stats

    def _run_incremental(self) -> dict:
        t0 = time.perf_counter()
        state_file = self.output_dir / "state.json"
        state = ScanState(state_file).load()

        if not state.last_commit:
            logger.info("No prior scan state found — falling back to full scan")
            return self._run_full()

        current_commit = ScanState.current_commit(self.repo_path)
        if current_commit == state.last_commit:
            logger.info("No new commits since last scan — checking dirty files")

        # Detect changed files
        changed = changed_files(self.repo_path, state.last_commit)
        if not changed:
            logger.info("No files changed since last scan — graph is up to date")
            return self._load_existing_stats()

        logger.info("Incremental: %d file(s) changed", len(changed))
        for f in changed:
            logger.info("  → %s", f)

        # Parse only changed files — auto-detect language per file
        parsers = self._get_parsers()
        profile_exts = self._get_profile_extensions()

        new_nodes, new_edges = [], []
        for fpath in changed:
            ext = fpath.suffix
            if ext not in profile_exts:
                continue
            lang_name = ASTParser.detect_language(fpath)
            parser = parsers.get(lang_name, list(parsers.values())[0])
            try:
                n, e = parser.parse_file(fpath, self.repo_path)
                new_nodes.extend(n)
                new_edges.extend(e)
            except Exception:
                logger.warning("Skipping %s (parse error)", fpath, exc_info=True)

        logger.info("Parsed %d nodes, %d edges from changed files",
                     len(new_nodes), len(new_edges))

        # Load existing graph data
        import json
        graph_json = self.output_dir / "graph.json"
        if not graph_json.exists():
            logger.warning("No existing graph.json — building from scratch")
            nodes, edges = self._resolve_and_build(new_nodes, new_edges, full=True)
            return self._build_and_export(nodes, edges)

        data = json.loads(graph_json.read_text(encoding="utf-8"))
        old_nodes = []
        old_edges = []
        for nd in data.get("nodes", []):
            from repolens_brain.storage.models import Node, Edge
            old_nodes.append(Node(
                id=nd.get("id", "?"),
                type=nd.get("type", "?"),
                name=nd.get("name", nd.get("id", "?")),
                file=nd.get("file", ""),
            ))
        for ln in data.get("links", []):
            from repolens_brain.storage.models import Node, Edge
            old_edges.append(Edge(
                from_node=ln.get("source", ln.get("from_node", "?")),
                to_node=ln.get("target", ln.get("to_node", "?")),
                type=ln.get("type", "?"),
            ))

        # Remove contributions from changed files and merge in new ones
        kept_nodes, kept_edges = remove_file_contributions(
            old_nodes, old_edges, changed, self.repo_path,
        )
        nodes = kept_nodes + new_nodes
        edges = kept_edges + new_edges

        logger.info("Merged: %d kept + %d new = %d nodes, %d kept + %d new = %d edges",
                     len(kept_nodes), len(new_nodes), len(nodes),
                     len(kept_edges), len(new_edges), len(edges))

        nodes, edges = self._resolve_and_build(nodes, edges, full=True)
        stats = self._build_and_export(nodes, edges)

        self._save_state()
        elapsed = time.perf_counter() - t0
        logger.info("Incremental scan completed in %.1fs", elapsed)
        return stats

    def _resolve_and_build(self, nodes, edges, full=False):
        """Run symbol resolution and return (nodes, edges)."""
        resolver = SymbolResolver().build_index(nodes)
        edges = resolver.resolve_edges(edges)
        return nodes, edges

    def _build_and_export(self, nodes, edges) -> dict:
        """Build graph, export JSON + markdown; return stats."""
        builder = GraphBuilder()
        graph = builder.build(nodes, edges)

        self.output_dir.mkdir(parents=True, exist_ok=True)

        json_path = self.output_dir / "graph.json"
        builder.export_json(graph, json_path)
        logger.info("Graph JSON -> %s", json_path)

        md_path = self.output_dir / "architecture.md"
        writer = MarkdownWriter()
        writer.write(graph, md_path, repo_name=self.repo_path.name)
        logger.info("Architecture doc -> %s", md_path)

        html_path = self.output_dir / "graph.html"
        generate_html(json_path, html_path, title=self.repo_path.name)
        logger.info("Visualization -> %s", html_path)

        return builder.get_stats(graph)

    def _save_state(self) -> None:
        state_file = self.output_dir / "state.json"
        state = ScanState(state_file)
        commit = ScanState.current_commit(self.repo_path)
        if commit:
            state.last_commit = commit

        # Hash all scanned files across all detected languages
        for ext in self._get_profile_extensions():
            for fpath in self.repo_path.rglob(f"*{ext}"):
                if _is_excluded(fpath, self.repo_path):
                    continue
                rel = str(fpath.resolve().relative_to(self.repo_path))
                state.file_hashes[rel] = ScanState.hash_file(fpath)

        state.save()
        logger.info("Scan state saved (commit: %s)", state.last_commit[:8] if state.last_commit else "N/A")

    def _load_existing_stats(self) -> dict:
        """Load stats from an existing graph.json (no re-scan needed)."""
        import json
        from collections import Counter

        graph_json = self.output_dir / "graph.json"
        if not graph_json.exists():
            return {"node_count": 0, "edge_count": 0, "node_types": {}, "edge_types": {}, "orphan_nodes": 0}

        data = json.loads(graph_json.read_text(encoding="utf-8"))
        nodes = data.get("nodes", [])
        edges = data.get("links", [])
        edge_types = Counter(e.get("type", "?") for e in edges)
        node_types = Counter(n.get("type", "?") for n in nodes)

        import networkx as nx
        graph = nx.node_link_graph(data, edges="links")
        orphans = sum(1 for n in graph.nodes() if graph.degree(n) == 0)

        return {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "node_types": dict(node_types),
            "edge_types": dict(edge_types),
            "orphan_nodes": orphans,
        }
