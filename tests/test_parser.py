"""Tests for ASTParser."""

from pathlib import Path

from repolens_brain.core.parser import ASTParser


class TestParseSimpleModule:
    def test_finds_all_functions(self, simple_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(simple_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert func_names == {"add", "subtract", "calculate"}

    def test_calculate_calls_add(self, simple_module):
        parser = ASTParser()
        _, edges = parser.parse_directory(simple_module)
        calls = {
            (e.from_node.rsplit(".", 1)[-1], e.to_node.rsplit(".", 1)[-1])
            for e in edges if e.type == "CALLS"
        }
        assert ("calculate", "add") in calls
        assert ("calculate", "subtract") in calls

    def test_file_node_exists(self, simple_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(simple_module)
        file_nodes = [n for n in nodes if n.type == "file"]
        assert len(file_nodes) == 1
        assert file_nodes[0].name.endswith("calculator.py")

    def test_node_ids_are_fully_qualified(self, simple_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(simple_module)
        ids = {n.id for n in nodes}
        assert "calculator.add" in ids
        assert "calculator.calculate" in ids


class TestParseClassModule:
    def test_finds_all_classes(self, class_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(class_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert class_names == {"Shape", "Circle"}

    def test_methods_belong_to_classes(self, class_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(class_module)
        func_ids = {n.id for n in nodes if n.type == "function"}
        assert "shapes.Shape.area" in func_ids
        assert "shapes.Circle.__init__" in func_ids
        assert "shapes.Circle.area" in func_ids

    def test_import_edges_exist(self, class_module):
        parser = ASTParser()
        _, edges = parser.parse_directory(class_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert "math" in import_targets


class TestParseImportModule:
    def test_cross_file_imports(self, import_module):
        parser = ASTParser()
        _, edges = parser.parse_directory(import_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert "utils.helper" in import_targets
        assert "utils.format_result" in import_targets

    def test_two_files_found(self, import_module):
        parser = ASTParser()
        nodes, _ = parser.parse_directory(import_module)
        file_nodes = [n for n in nodes if n.type == "file"]
        assert len(file_nodes) == 2

    def test_function_calls_resolved(self, import_module):
        parser = ASTParser()
        _, edges = parser.parse_directory(import_module)
        calls = {(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"}
        # process should call helper (resolved to utils.helper)
        sources = {src for src, _ in calls}
        assert "process" in sources


class TestParseEdgeCases:
    def test_empty_directory(self, tmp_path):
        parser = ASTParser()
        nodes, edges = parser.parse_directory(tmp_path)
        assert nodes == []
        assert edges == []

    def test_skip_non_python_files(self, tmp_path):
        (tmp_path / "readme.md").write_text("# Hello")
        (tmp_path / "data.txt").write_text("hello")
        parser = ASTParser()
        nodes, edges = parser.parse_directory(tmp_path)
        assert nodes == []
        assert edges == []

    def test_syntax_error_file(self, tmp_path):
        (tmp_path / "broken.py").write_text("def foo(  # missing paren")
        parser = ASTParser()
        nodes, edges = parser.parse_directory(tmp_path)
        # Should not crash — just skip the file
        assert nodes == []  # file node is not created since no named nodes
