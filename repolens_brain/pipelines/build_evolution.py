"""EvolutionPipeline — git log → commit clusters → evolution.md + cache."""

import json
import logging
from dataclasses import asdict
from pathlib import Path

from repolens_brain.core.git_log import GitLogParser
from repolens_brain.core.evolution_writer import EvolutionWriter

logger = logging.getLogger(__name__)


class EvolutionPipeline:
    """Orchestrate git history extraction and evolution report generation."""

    def __init__(self, repo_path: Path, output_dir: Path):
        self.repo_path = repo_path.resolve()
        self.output_dir = output_dir.resolve()

    def run(self) -> dict:
        logger.info("Extracting git history from %s ...", self.repo_path)
        parser = GitLogParser()
        events = parser.parse(self.repo_path)
        logger.info("Found %d commits", len(events))

        clusters = parser.get_clusters(events)
        logger.info("Grouped into %d clusters", len(clusters))

        file_churn = parser.get_file_churn(events)

        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Cache for fast QueryEngine loading
        cache_path = self.output_dir / "evolution_cache.json"
        cache_path.write_text(
            json.dumps([asdict(e) for e in events], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Evolution cache → %s", cache_path)

        output_path = self.output_dir / "evolution.md"
        writer = EvolutionWriter()
        writer.write(events, clusters, file_churn, output_path,
                     repo_name=self.repo_path.name)

        logger.info("Evolution report → %s", output_path)

        return {
            "total_commits": len(events),
            "clusters": len(clusters),
            "files_touched": len(file_churn),
            "top_files": file_churn[:5],
        }
