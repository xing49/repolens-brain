"""ScanPipeline — orchestrate parse → build → output."""

import logging
from pathlib import Path

from repolens_brain.core.parser import ASTParser
from repolens_brain.core.graph_builder import GraphBuilder
from repolens_brain.core.markdown_writer import MarkdownWriter

logger = logging.getLogger(__name__)


class ScanPipeline:
    """Orchestrate a full scan: AST parse → graph build → markdown + JSON output."""

    def __init__(self, repo_path: Path, output_dir: Path):
        self.repo_path = repo_path.resolve()
        self.output_dir = output_dir.resolve()

    def run(self) -> dict:
        """Run the scan pipeline end-to-end. Returns graph statistics."""
        # 1. Parse
        logger.info("Parsing %s ...", self.repo_path)
        parser = ASTParser()
        nodes, edges = parser.parse_directory(self.repo_path)
        logger.info("Found %d nodes, %d edges", len(nodes), len(edges))

        # 2. Build graph
        builder = GraphBuilder()
        graph = builder.build(nodes, edges)

        # 3. Export
        self.output_dir.mkdir(parents=True, exist_ok=True)

        json_path = self.output_dir / "graph.json"
        builder.export_json(graph, json_path)
        logger.info("Graph JSON → %s", json_path)

        md_path = self.output_dir / "architecture.md"
        writer = MarkdownWriter()
        writer.write(graph, md_path, repo_name=self.repo_path.name)
        logger.info("Architecture doc → %s", md_path)

        return builder.get_stats(graph)
