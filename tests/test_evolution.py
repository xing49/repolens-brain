"""Tests for EvolutionWriter and EvolutionPipeline."""

from pathlib import Path

from repolens_brain.core.evolution_writer import EvolutionWriter
from repolens_brain.core.git_log import GitLogParser
from repolens_brain.pipelines.build_evolution import EvolutionPipeline
from repolens_brain.storage.models import ChangeEvent


class TestEvolutionWriter:
    @staticmethod
    def _make_events():
        return [
            ChangeEvent(
                commit_id="abc12345",
                timestamp="2026-05-01T10:00:00",
                files_changed=["src/parser.py", "src/models.py"],
                diff_summary="feat: initial parser",
                type="feature",
            ),
            ChangeEvent(
                commit_id="def67890",
                timestamp="2026-05-03T14:00:00",
                files_changed=["src/parser.py"],
                diff_summary="fix: handle syntax errors",
                type="fix",
            ),
            ChangeEvent(
                commit_id="ghi11111",
                timestamp="2026-05-05T09:00:00",
                files_changed=["docs/readme.md"],
                diff_summary="docs: update readme",
                type="docs",
            ),
        ]

    def test_generates_output(self, tmp_path):
        events = self._make_events()
        output = tmp_path / "evolution.md"
        writer = EvolutionWriter()
        writer.write(events, [], [], output, repo_name="test")
        assert output.exists()
        content = output.read_text(encoding="utf-8")
        assert len(content) > 0

    def test_contains_sections(self, tmp_path):
        events = self._make_events()
        output = tmp_path / "evolution.md"
        writer = EvolutionWriter()
        writer.write(events, [], [], output, repo_name="test")
        content = output.read_text(encoding="utf-8")
        assert "## Summary" in content
        assert "## Commit Timeline" in content
        assert "## File Churn" in content
        assert "## Change Type Breakdown" in content

    def test_lists_commit_messages(self, tmp_path):
        events = self._make_events()
        output = tmp_path / "evolution.md"
        writer = EvolutionWriter()
        writer.write(events, [], [], output, repo_name="test")
        content = output.read_text(encoding="utf-8")
        assert "initial parser" in content
        assert "handle syntax errors" in content


class TestEvolutionPipeline:
    def test_runs_on_repolens(self, tmp_path):
        pipeline = EvolutionPipeline(Path("."), tmp_path / "output")
        stats = pipeline.run()
        assert stats["total_commits"] >= 5  # grows as we commit
        assert stats["clusters"] >= 1
        assert (tmp_path / "output" / "evolution.md").exists()

    def test_file_churn_ordering(self, tmp_path):
        pipeline = EvolutionPipeline(Path("."), tmp_path / "output")
        stats = pipeline.run()
        top = stats["top_files"]
        # Most-changed file should be first
        assert len(top) > 0
        assert top[0][1] >= top[-1][1] if len(top) > 1 else True
