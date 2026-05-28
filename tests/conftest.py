"""Shared pytest fixtures."""

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def simple_module():
    return FIXTURES / "simple_module"


@pytest.fixture
def class_module():
    return FIXTURES / "class_module"


@pytest.fixture
def import_module():
    return FIXTURES / "import_module"


@pytest.fixture
def js_module():
    return FIXTURES / "js_module"


@pytest.fixture
def ts_module():
    return FIXTURES / "ts_module"


@pytest.fixture
def go_module():
    return FIXTURES / "go_module"


@pytest.fixture
def c_module():
    return FIXTURES / "c_module"


@pytest.fixture
def cpp_module():
    return FIXTURES / "cpp_module"


@pytest.fixture
def rust_module():
    return FIXTURES / "rust_module"


@pytest.fixture
def sample_nodes():
    """Return a minimal set of hand-crafted nodes for graph testing."""
    from repolens_brain.storage.models import Node
    return [
        Node(id="mod", type="file", name="mod", file="mod.py"),
        Node(id="mod.foo", type="function", name="foo", file="mod.py"),
        Node(id="mod.bar", type="function", name="bar", file="mod.py"),
        Node(id="mod.Baz", type="class", name="Baz", file="mod.py"),
        Node(id="mod.Baz.method", type="function", name="method", file="mod.py"),
    ]


@pytest.fixture
def sample_edges():
    """Return hand-crafted edges for graph testing."""
    from repolens_brain.storage.models import Edge
    return [
        Edge(from_node="mod.foo", to_node="mod.bar", type="CALLS"),
        Edge(from_node="mod.Baz.method", to_node="mod.foo", type="CALLS"),
        Edge(from_node="mod", to_node="mod.Baz", type="IMPORTS"),
    ]


# ── Helpers ────────────────────────────────────────────────────────────────


def _grammar_available(lang: str) -> bool:
    """Check if a tree-sitter grammar is installed."""
    try:
        from repolens_brain.core.lang_profiles import PROFILES
        PROFILES[lang].load_language()
        return True
    except ImportError:
        return False


def _require_grammar(lang: str):
    """Skip test if the grammar for *lang* is not installed."""
    if not _grammar_available(lang):
        pytest.skip(f"tree-sitter-{lang} not installed")


require_js = lambda: _require_grammar("javascript")
require_ts = lambda: _require_grammar("typescript")
require_go = lambda: _require_grammar("go")
require_c = lambda: _require_grammar("c")
require_cpp = lambda: _require_grammar("cpp")
require_rust = lambda: _require_grammar("rust")
