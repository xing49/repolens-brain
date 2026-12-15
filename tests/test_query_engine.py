"""QueryEngine tests backed by a fresh Git fixture, not developer outputs."""

import pytest

from repolens_brain.core.query_engine import QueryEngine, _parse_decisions_md
from repolens_brain.storage.models import Decision


PARSER = "repolens_brain.core.parser.ASTParser.parse_file"


@pytest.fixture
def engine(indexed_memory_repo, monkeypatch):
    monkeypatch.setenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "1")
    monkeypatch.setenv("REPOLENS_REMOTE_EMBEDDINGS", "0")
    source, index, _ = indexed_memory_repo
    return QueryEngine(source, index).load_all()


class TestParseDecisionsMd:
    def test_parses_real_file(self, indexed_memory_repo):
        _, index, _ = indexed_memory_repo
        decisions = _parse_decisions_md(index / "decisions/decisions.md")
        assert len(decisions) == 1 and isinstance(decisions[0], Decision)
        assert decisions[0].title == "Empty parser input"

    def test_parses_minimal_md(self, tmp_path):
        md = tmp_path / "decisions.md"
        md.write_text("""# Decisions
## Decision 1: Test Decision
**Context**: Some situation
- **Choice**: Do the thing
- **Alternatives considered**: Option A, Option B
- **Reason**: It works better
- **Tradeoff**: Speed up, memory down
""", encoding="utf-8")
        decisions = _parse_decisions_md(md)
        assert len(decisions) == 1
        assert decisions[0].title == "Test Decision"
        assert decisions[0].choice == "Do the thing"


class TestQueryEngineAsk:
    def test_ask_finds_matches(self, engine):
        result = engine.ask("parser")
        assert "error" not in result
        assert PARSER in [match["id"] for match in result["matches"]]

    def test_ask_unknown_query(self, engine):
        assert engine.ask("zzz_nonexistent_zzz")["total_matches"] == 0

    def test_trace_call_chain(self, engine):
        chain = engine.trace_call_chain(PARSER, depth=2)
        assert "error" not in chain
        assert chain["root"] == PARSER


class TestQueryEngineEvolution:
    def test_evolution_finds_file(self, engine):
        result = engine.evolution("parser")
        assert result["total_files"] == 1
        assert result["matching_files"] == ["repolens_brain/core/parser.py"]

    def test_evolution_unknown_module(self, engine):
        assert engine.evolution("nonexistent_xyz")["total_files"] == 0


class TestQueryEngineWhy:
    def test_why_matches_by_keyword(self, engine, indexed_memory_repo):
        _, _, change = indexed_memory_repo
        result = engine.why("empty parser")
        assert result["matches"][0]["title"] == "Empty parser input"
        assert result["matches"][0]["sources"][0]["commit_id"] == change

    def test_why_no_matches_for_nonsense(self, engine):
        assert engine.why("xyznonexistentzzz")["matches"] == []


class TestTraceDecisionChain:
    def test_full_chain(self, engine, indexed_memory_repo):
        _, _, change = indexed_memory_repo
        trace = engine.trace_decision_chain(PARSER)
        assert trace["node"]["id"] == PARSER
        assert change in [row["commit_id"] for row in trace["symbol_changes"]]
        assert trace["decisions_from_commits"][0]["title"] == "Empty parser input"
        assert trace["direct_decisions"][0]["commit_id"] == change

    def test_without_graph(self, tmp_path):
        engine = QueryEngine(tmp_path / "missing-repo", tmp_path / "missing-index").load_all()
        assert "error" in engine.trace_decision_chain("some.node")

    def test_missing_node(self, engine):
        assert "error" in engine.trace_decision_chain("nonexistent.node.xyz")


class TestEngineEdgeCases:
    def test_ask_without_graph(self, tmp_path):
        engine = QueryEngine(tmp_path / "missing-repo", tmp_path / "missing-index").load_all()
        assert "no code graph" in engine.ask("anything")["error"].lower()

    def test_ask_decisions_disabled(self, engine):
        assert "related_decisions" not in engine.ask("parser", include_decisions=False)

    def test_trace_call_chain_missing_node(self, engine):
        assert "error" in engine.trace_call_chain("nonexistent.node.xyz")

    def test_evolution_empty_history(self, tmp_path):
        engine = QueryEngine(tmp_path / "missing-repo", tmp_path / "missing-index").load_all()
        assert engine.evolution("anything")["total_files"] == 0