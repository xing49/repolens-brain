"""Tests for CLI commands."""

from typer.testing import CliRunner

from repolens_brain.cli.main import app

runner = CliRunner()


class TestVersionCommand:
    def test_version(self):
        result = runner.invoke(app, ["version"])
        assert result.exit_code == 0
        assert "repolens-brain" in result.stdout


class TestScanCommand:
    def test_scan_simple_module(self, simple_module, tmp_path):
        output = tmp_path / "output"
        result = runner.invoke(app, [
            "scan", str(simple_module), "--output", str(output)
        ])
        assert result.exit_code == 0
        assert (output / "graph.json").exists()
        assert (output / "architecture.md").exists()

    def test_scan_nonexistent_path(self):
        result = runner.invoke(app, ["scan", "/nonexistent/path"])
        assert result.exit_code == 1

    def test_scan_file_not_directory(self, tmp_path):
        f = tmp_path / "test.py"
        f.write_text("x = 1")
        result = runner.invoke(app, ["scan", str(f)])
        assert result.exit_code == 1
