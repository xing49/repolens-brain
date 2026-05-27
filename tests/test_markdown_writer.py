"""Tests for MarkdownWriter."""

from repolens_brain.core.graph_builder import GraphBuilder
from repolens_brain.core.markdown_writer import MarkdownWriter


class TestMarkdownWriter:
    def test_generates_output(self, sample_nodes, sample_edges, tmp_path):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        output = tmp_path / "architecture.md"
        writer = MarkdownWriter()
        writer.write(G, output, repo_name="test-repo")
        assert output.exists()
        content = output.read_text(encoding="utf-8")
        assert len(content) > 0

    def test_contains_required_sections(self, sample_nodes, sample_edges, tmp_path):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        output = tmp_path / "architecture.md"
        writer = MarkdownWriter()
        writer.write(G, output, repo_name="test-repo")
        content = output.read_text(encoding="utf-8")
        assert "## File Structure" in content
        assert "## Classes" in content
        assert "## Top-level Functions" in content
        assert "## Call Graph Hubs" in content

    def test_lists_class_names(self, sample_nodes, sample_edges, tmp_path):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        output = tmp_path / "architecture.md"
        writer = MarkdownWriter()
        writer.write(G, output, repo_name="test-repo")
        content = output.read_text(encoding="utf-8")
        assert "Baz" in content

    def test_lists_function_names(self, sample_nodes, sample_edges, tmp_path):
        builder = GraphBuilder()
        G = builder.build(sample_nodes, sample_edges)
        output = tmp_path / "architecture.md"
        writer = MarkdownWriter()
        writer.write(G, output, repo_name="test-repo")
        content = output.read_text(encoding="utf-8")
        assert "foo" in content
        assert "bar" in content
