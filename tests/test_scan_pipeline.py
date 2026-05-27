"""Integration tests for ScanPipeline."""

import json
from pathlib import Path

from repolens_brain.pipelines.scan_pipeline import ScanPipeline


class TestScanPipeline:
    def test_end_to_end_simple_module(self, simple_module, tmp_path):
        output_dir = tmp_path / "output"
        pipeline = ScanPipeline(simple_module, output_dir)
        stats = pipeline.run()

        assert stats["node_count"] > 0
        assert stats["edge_count"] > 0
        assert (output_dir / "graph.json").exists()
        assert (output_dir / "architecture.md").exists()

    def test_json_is_valid(self, simple_module, tmp_path):
        output_dir = tmp_path / "output"
        pipeline = ScanPipeline(simple_module, output_dir)
        pipeline.run()

        data = json.loads((output_dir / "graph.json").read_text(encoding="utf-8"))
        assert len(data["nodes"]) > 0

        node_ids = {n["id"] for n in data["nodes"]}
        assert "calculator.add" in node_ids

    def test_markdown_contains_module_name(self, simple_module, tmp_path):
        output_dir = tmp_path / "output"
        pipeline = ScanPipeline(simple_module, output_dir)
        pipeline.run()

        content = (output_dir / "architecture.md").read_text(encoding="utf-8")
        assert "calculator" in content.lower()

    def test_class_module_scan(self, class_module, tmp_path):
        output_dir = tmp_path / "output"
        pipeline = ScanPipeline(class_module, output_dir)
        stats = pipeline.run()
        assert stats["node_count"] > 0

    def test_import_module_scan(self, import_module, tmp_path):
        output_dir = tmp_path / "output"
        pipeline = ScanPipeline(import_module, output_dir)
        stats = pipeline.run()
        assert stats["node_count"] >= 4  # 2 files + functions
