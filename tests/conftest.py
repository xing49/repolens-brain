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
