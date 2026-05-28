"""DecisionPipeline — commit diffs → LLM → decisions.md + bindings.json."""

import json
import logging
from pathlib import Path

from repolens_brain.core.decision_extractor import DecisionExtractor
from repolens_brain.core.decision_writer import DecisionWriter
from repolens_brain.core.git_log import GitLogParser
from repolens_brain.core.llm_client import available
from repolens_brain.storage.models import ChangeEvent

logger = logging.getLogger(__name__)


class DecisionPipeline:
    """Orchestrate: git log → LLM decision extraction → decisions.md + bindings.json."""

    def __init__(self, repo_path: Path, output_dir: Path, max_commits: int = 20):
        self.repo_path = repo_path.resolve()
        self.output_dir = output_dir.resolve()
        self.max_commits = max_commits

    def run(self) -> dict:
        # 1. Parse git history
        logger.info("Parsing git history from %s ...", self.repo_path)
        parser = GitLogParser()
        events = parser.parse(self.repo_path)
        logger.info("Found %d commits", len(events))

        # 2. Extract decisions via LLM
        llm_available = available()
        extractor = DecisionExtractor(max_commits=self.max_commits)
        decisions, bindings = extractor.extract(self.repo_path, events)

        # 3. Link to code nodes (Phase 1 data) if available
        self._link_nodes(extractor, bindings)

        # 4. Write output
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_path = self.output_dir / "decisions.md"
        writer = DecisionWriter()
        writer.write(decisions, bindings, output_path,
                     repo_name=self.repo_path.name)

        # 5. Persist bindings for cross-layer queries
        bindings_path = self.output_dir / "bindings.json"
        bindings_path.write_text(
            json.dumps(bindings, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Bindings → %s (%d entries)", bindings_path, len(bindings))

        logger.info("Decision report → %s", output_path)
        logger.info("Extracted %d decisions from %d commits", len(decisions), len(events))

        return {
            "total_commits": len(events),
            "commits_analyzed": len(decisions),
            "llm_available": llm_available,
            "decisions": [d.title for d in decisions],
        }

    def _link_nodes(self, extractor: DecisionExtractor, bindings: list) -> None:
        """Try to link decisions to code nodes from a previous Phase 1 scan."""
        graph_json = self.output_dir.parent / "code" / "graph.json"
        if not graph_json.exists():
            graph_json = self.output_dir / "graph.json"
        if not graph_json.exists():
            return

        try:
            import json
            data = json.loads(graph_json.read_text(encoding="utf-8"))
            from repolens_brain.storage.models import Node
            nodes = [
                Node(id=n["id"], type=n.get("type", ""), name=n.get("name", ""), file=n.get("file", ""))
                for n in data.get("nodes", [])
            ]
            extractor.find_affected_nodes(bindings, nodes)
        except Exception:
            logger.debug("Could not link decisions to code nodes", exc_info=True)
