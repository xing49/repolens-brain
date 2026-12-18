"""ScanPipeline — orchestrate parse → build → output."""

import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from repolens_brain.core.incremental import ScanState
from repolens_brain.core.lang_profiles import LanguageProfile
from repolens_brain.core.parser import ASTParser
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
        """Reuse unchanged syntax, then resolve the entire current symbol set."""
        previous = ScanState(self.output_dir / "state.json")
        if incremental:
            previous.load()

        self.output_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.output_dir) as staging:
            stage = Path(staging)
            state = ScanState(stage / "state.json")
            state.last_commit = ScanState.current_commit(self.repo_path) or ""
            nodes: list[Node] = []
            edges: list[Edge] = []
            for parser in self._get_parsers().values():
                self._collect(parser, previous, state, nodes, edges)

            # An unchanged caller can acquire or lose a target in another file.
            # Always resolve raw edges, including previously ambiguous ones.
            resolved = SymbolResolver().build_index(nodes).resolve_edges(edges)
            stats = self._build_and_export(nodes, resolved, stage)
            state.save()
            # Only publish complete files, with the reuse cache written last.
            for name in ("graph.json", "architecture.md", "graph.html", "state.json"):
                (stage / name).replace(self.output_dir / name)
        return stats

    def _collect(
        self, parser: ASTParser, previous: ScanState, state: ScanState,
        nodes: list[Node], edges: list[Edge],
    ) -> None:
        language = parser.profile.name
        for path in parser.source_files(self.repo_path):
            relative = path.relative_to(self.repo_path).as_posix()
            try:
                digest = ScanState.hash_file(path)
                parsed = previous.lookup(relative, digest, language)
                if parsed is None:
                    parsed = parser.parse_file(path, self.repo_path)
            except Exception:
                logger.warning("Skipping %s (parse error)", path, exc_info=True)
                continue
            file_nodes, file_edges = parsed
            state.record(relative, digest, language, file_nodes, file_edges)
            nodes.extend(file_nodes)
            edges.extend(file_edges)

    def _get_parsers(self) -> dict[str, ASTParser]:
        if self.language is None or self.language == "auto":
            return ASTParser.auto(self.repo_path) or {"python": ASTParser()}
        parser = ASTParser(language=self.language)
        return {parser.profile.name: parser}

    def _build_and_export(self, nodes: list[Node], edges: list[Edge], stage: Path) -> dict:
        builder = GraphBuilder()
        graph = builder.build(nodes, edges)
        json_path = stage / "graph.json"
        builder.export_json(graph, json_path)
        MarkdownWriter().write(graph, stage / "architecture.md", repo_name=self.repo_path.name)
        generate_html(json_path, stage / "graph.html", title=self.repo_path.name)
        return builder.get_stats(graph)
