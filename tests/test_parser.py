"""Tests for ASTParser."""

from pathlib import Path

import pytest

from repolens_brain.core.parser import ASTParser
from tests.conftest import require_js, require_ts, require_go, require_c, require_cpp, require_rust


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


# ═══════════════════════════════════════════════════════════════════════════════
# JavaScript tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseJavaScript:
    def test_finds_all_functions(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        nodes, _ = parser.parse_directory(js_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert {"add", "subtract", "calculate", "compute"}.issubset(func_names)

    def test_finds_class(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        nodes, _ = parser.parse_directory(js_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Calculator" in class_names

    def test_methods_belong_to_class(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        nodes, _ = parser.parse_directory(js_module)
        func_ids = {n.id for n in nodes if n.type == "function"}
        assert "calculator.Calculator.compute" in func_ids
        assert "calculator.Calculator.constructor" in func_ids

    def test_calls_resolved(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        _, edges = parser.parse_directory(js_module)
        calls = {(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"}
        sources = {src for src, _ in calls}
        assert "calculate" in sources

    def test_import_edges_exist(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        _, edges = parser.parse_directory(js_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert any("./utils" in t for t in import_targets)

    def test_file_node_exists(self, js_module):
        require_js()
        parser = ASTParser(language="javascript")
        nodes, _ = parser.parse_directory(js_module)
        file_nodes = [n for n in nodes if n.type == "file"]
        assert len(file_nodes) == 1

    def test_skip_non_js_files(self, tmp_path):
        require_js()
        (tmp_path / "readme.md").write_text("# Hello")
        parser = ASTParser(language="javascript")
        nodes, edges = parser.parse_directory(tmp_path)
        assert nodes == []


# ═══════════════════════════════════════════════════════════════════════════════
# TypeScript tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseTypeScript:
    def test_finds_all_functions(self, ts_module):
        require_ts()
        parser = ASTParser(language="typescript")
        nodes, _ = parser.parse_directory(ts_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert {"add", "subtract", "process", "scale"}.issubset(func_names)

    def test_finds_class(self, ts_module):
        require_ts()
        parser = ASTParser(language="typescript")
        nodes, _ = parser.parse_directory(ts_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Processor" in class_names

    def test_import_edges_exist(self, ts_module):
        require_ts()
        parser = ASTParser(language="typescript")
        _, edges = parser.parse_directory(ts_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert any("./formatter" in t for t in import_targets)

    def test_calls_resolved(self, ts_module):
        require_ts()
        parser = ASTParser(language="typescript")
        _, edges = parser.parse_directory(ts_module)
        calls = [(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"]
        sources = {src for src, _ in calls}
        assert "process" in sources
        assert "scale" in sources


# ═══════════════════════════════════════════════════════════════════════════════
# Go tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseGo:
    def test_finds_all_functions(self, go_module):
        require_go()
        parser = ASTParser(language="go")
        nodes, _ = parser.parse_directory(go_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert func_names == {"Add", "Subtract", "Calculate", "Compute"}

    def test_finds_structs(self, go_module):
        require_go()
        parser = ASTParser(language="go")
        nodes, _ = parser.parse_directory(go_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Calculator" in class_names

    def test_method_scoped_to_struct(self, go_module):
        require_go()
        parser = ASTParser(language="go")
        nodes, _ = parser.parse_directory(go_module)
        method_ids = {n.id for n in nodes if n.name == "Compute"}
        # Compute should be scoped under Calculator struct
        assert any("Calculator.Compute" in mid for mid in method_ids), (
            f"Expected Compute scoped under Calculator, got: {method_ids}"
        )

    def test_import_edges_exist(self, go_module):
        require_go()
        parser = ASTParser(language="go")
        _, edges = parser.parse_directory(go_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert "fmt" in import_targets

    def test_calls_resolved(self, go_module):
        require_go()
        parser = ASTParser(language="go")
        _, edges = parser.parse_directory(go_module)
        calls = [(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"]
        sources = {src for src, _ in calls}
        assert "Calculate" in sources


# ═══════════════════════════════════════════════════════════════════════════════
# Rust tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseRust:
    def test_finds_all_functions(self, rust_module):
        require_rust()
        parser = ASTParser(language="rust")
        nodes, _ = parser.parse_directory(rust_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert {"add", "subtract", "calculate", "new", "compute"}.issubset(func_names)

    def test_finds_struct(self, rust_module):
        require_rust()
        parser = ASTParser(language="rust")
        nodes, _ = parser.parse_directory(rust_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Calculator" in class_names

    def test_use_edges_exist(self, rust_module):
        require_rust()
        parser = ASTParser(language="rust")
        _, edges = parser.parse_directory(rust_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert any("std::fmt::Display" in t for t in import_targets)

    def test_calls_resolved(self, rust_module):
        require_rust()
        parser = ASTParser(language="rust")
        _, edges = parser.parse_directory(rust_module)
        calls = [(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"]
        sources = {src for src, _ in calls}
        assert "calculate" in sources

    def test_impl_methods_scoped_to_struct(self, rust_module):
        require_rust()
        parser = ASTParser(language="rust")
        nodes, _ = parser.parse_directory(rust_module)
        method_ids = {n.id for n in nodes if n.name in ("new", "compute")}
        # new and compute should be scoped under Calculator
        for mid in method_ids:
            assert "Calculator." in mid, (
                f"Expected impl method scoped under Calculator, got: {mid}"
            )


# ═══════════════════════════════════════════════════════════════════════════════
# C tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseC:
    def test_finds_all_functions(self, c_module):
        require_c()
        parser = ASTParser(language="c")
        nodes, _ = parser.parse_directory(c_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert {"add", "subtract", "calculate", "compute"}.issubset(func_names)

    def test_finds_struct(self, c_module):
        require_c()
        parser = ASTParser(language="c")
        nodes, _ = parser.parse_directory(c_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Calculator" in class_names

    def test_include_edges_exist(self, c_module):
        require_c()
        parser = ASTParser(language="c")
        _, edges = parser.parse_directory(c_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert "stdio.h" in import_targets
        assert "utils.h" in import_targets

    def test_calls_resolved(self, c_module):
        require_c()
        parser = ASTParser(language="c")
        _, edges = parser.parse_directory(c_module)
        calls = {(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"}
        sources = {src for src, _ in calls}
        assert "calculate" in sources

    def test_file_node_exists(self, c_module):
        require_c()
        parser = ASTParser(language="c")
        nodes, _ = parser.parse_directory(c_module)
        file_nodes = [n for n in nodes if n.type == "file"]
        assert len(file_nodes) == 1

    def test_skip_non_c_files(self, tmp_path):
        require_c()
        (tmp_path / "readme.md").write_text("# Hello")
        parser = ASTParser(language="c")
        nodes, edges = parser.parse_directory(tmp_path)
        assert nodes == []


# ═══════════════════════════════════════════════════════════════════════════════
# C++ tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestParseCpp:
    def test_finds_all_functions(self, cpp_module):
        require_cpp()
        parser = ASTParser(language="cpp")
        nodes, _ = parser.parse_directory(cpp_module)
        func_names = {n.name for n in nodes if n.type == "function"}
        assert {"add", "subtract", "calculate", "compute", "reset"}.issubset(func_names)

    def test_finds_class(self, cpp_module):
        require_cpp()
        parser = ASTParser(language="cpp")
        nodes, _ = parser.parse_directory(cpp_module)
        class_names = {n.name for n in nodes if n.type == "class"}
        assert "Calculator" in class_names

    def test_methods_belong_to_class(self, cpp_module):
        require_cpp()
        parser = ASTParser(language="cpp")
        nodes, _ = parser.parse_directory(cpp_module)
        func_ids = {n.id for n in nodes if n.type == "function"}
        assert "calculator.Calculator.compute" in func_ids

    def test_include_edges_exist(self, cpp_module):
        require_cpp()
        parser = ASTParser(language="cpp")
        _, edges = parser.parse_directory(cpp_module)
        import_targets = {e.to_node for e in edges if e.type == "IMPORTS"}
        assert "iostream" in import_targets

    def test_calls_resolved(self, cpp_module):
        require_cpp()
        parser = ASTParser(language="cpp")
        _, edges = parser.parse_directory(cpp_module)
        calls = {(e.from_node.rsplit(".", 1)[-1], e.to_node)
                 for e in edges if e.type == "CALLS"}
        sources = {src for src, _ in calls}
        assert "calculate" in sources
        assert "compute" in sources


# ═══════════════════════════════════════════════════════════════════════════════
# Language profile tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestLanguageDetection:
    def test_detect_python(self):
        assert ASTParser.detect_language(Path("foo.py")) == "python"

    def test_detect_javascript(self):
        assert ASTParser.detect_language(Path("foo.js")) == "javascript"

    def test_detect_typescript(self):
        assert ASTParser.detect_language(Path("foo.ts")) == "typescript"

    def test_detect_c(self):
        assert ASTParser.detect_language(Path("foo.c")) == "c"
        assert ASTParser.detect_language(Path("foo.h")) == "c"

    def test_detect_cpp(self):
        assert ASTParser.detect_language(Path("foo.cpp")) == "cpp"
        assert ASTParser.detect_language(Path("foo.hpp")) == "cpp"

    def test_detect_go(self):
        assert ASTParser.detect_language(Path("foo.go")) == "go"

    def test_detect_rust(self):
        assert ASTParser.detect_language(Path("foo.rs")) == "rust"

    def test_detect_unknown(self):
        assert ASTParser.detect_language(Path("foo.xyz")) is None

    def test_unknown_language_raises(self):
        with pytest.raises(ValueError, match="Unknown language"):
            ASTParser(language="haskell")

    def test_language_by_profile_instance(self):
        from repolens_brain.core.lang_profiles import PYTHON
        parser = ASTParser(language=PYTHON)
        assert parser.profile.name == "python"
