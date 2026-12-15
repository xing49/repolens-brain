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


@pytest.fixture(scope="session")
def indexed_memory_repo(tmp_path_factory):
    """A real, synthetic Git repository and its isolated indexes; no checkout outputs."""
    import json
    from git import Actor, Repo
    from repolens_brain.pipelines.build_evolution import EvolutionPipeline
    from repolens_brain.pipelines.scan_pipeline import ScanPipeline

    root = tmp_path_factory.mktemp("memory-fixture")
    source = root / "source"
    index = root / "index"
    core = source / "repolens_brain" / "core"
    core.mkdir(parents=True)
    parser = core / "parser.py"
    parser_text = (
        "class ASTParser:\n"
        "    def parse_file(self, text):\n"
        "        return text.splitlines()\n"
        "\n"
        "    def parse_directory(self, documents):\n"
        "        return [self.parse_file(text) for text in documents]\n"
    )
    actor = Actor("Fixture Author", "fixture@example.invalid")
    with Repo.init(source) as repo:
        parser.write_text(parser_text, encoding="utf-8")
        (core / "query_engine.py").write_text(
            "class QueryEngine:\n"
            "    def ask(self, text):\n"
            "        return text.strip()\n", encoding="utf-8",
        )
        repo.index.add(["repolens_brain/core/parser.py", "repolens_brain/core/query_engine.py"])
        repo.index.commit("Add sample parser", author=actor, committer=actor)
        parser.write_text(
            parser_text.replace("        return text.splitlines()\n",
                                "        if not text.strip():\n            return []\n        return text.splitlines()\n"),
            encoding="utf-8",
        )
        repo.index.add(["repolens_brain/core/parser.py"])
        change = repo.index.commit(
            "fix: handle empty parser input\n\nKeep empty input consistent with an empty list.",
            author=actor, committer=actor,
        ).hexsha

    ScanPipeline(source, index / "code", language="python").run()
    EvolutionPipeline(source, index / "evolution").run()
    decisions = index / "decisions"
    decisions.mkdir()
    (decisions / "decisions.md").write_text(
        "# Decisions\n\n## Decision 1: Empty parser input\n"
        "**Context**: The parser can receive blank text.\n"
        f"- **Commit**: {change}\n"
        "- **Choice**: Return an empty list.\n"
        "- **Reason**: Keep empty input consistent with an empty list.\n",
        encoding="utf-8",
    )
    node_id = "repolens_brain.core.parser.ASTParser.parse_file"
    (decisions / "bindings.json").write_text(json.dumps([{
        "decision_title": "Empty parser input", "commit_id": change,
        "commit_subject": "fix: handle empty parser input", "change_type": "fix",
        "files": ["repolens_brain/core/parser.py"], "rationale_status": "author_excerpt",
        "symbol_evidence": [{"node_id": node_id}],
    }]), encoding="utf-8")
    return source, index, change