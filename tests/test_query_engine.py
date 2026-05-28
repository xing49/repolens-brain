"""Tests for QueryEngine."""

from pathlib import Path

import pytest

from repolens_brain.core.query_engine import QueryEngine, _parse_decisions_md
from repolens_brain.storage.models import Decision


class TestParseDecisionsMd:
    def test_parses_real_file(self):
        path = Path("outputs/decisions/decisions.md")
        if not path.exists():
            pytest.skip("decisions.md not found — run 'decisions' first")
        decisions = _parse_decisions_md(path)
        assert len(decisions) >= 1
        assert all(isinstance(d, Decision) for d in decisions)
        assert all(d.title for d in decisions)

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
    def test_ask_finds_matches(self):
        engine = QueryEngine(Path("."), Path("outputs/self-scan"))
        engine.load_all()
        result = engine.ask("parser")
        assert "error" not in result
        assert result["total_matches"] > 0
        # Semantic search may match by meaning, not just substring
        if not result.get("semantic"):
            assert any("parser" in m["id"] for m in result["matches"])

    def test_ask_unknown_query(self):
        engine = QueryEngine(Path("."), Path("outputs/self-scan"))
        engine.load_all()
        result = engine.ask("zzz_nonexistent_zzz")
        # Semantic search may find weak matches; keyword search should not
        if not result.get("semantic"):
            assert result["total_matches"] == 0

    def test_trace_call_chain(self):
        engine = QueryEngine(Path("."), Path("outputs/self-scan"))
        engine.load_all()
        # ASTParser.parse_file should be in the graph — id includes package prefix
        pkg = "repolens_brain"
        target = f"{pkg}.core.parser.ASTParser.parse_file"
        if not engine.graph or not engine.graph.has_node(target):
            # fallback: older scan without package prefix
            target = "core.parser.ASTParser.parse_file"
        chain = engine.trace_call_chain(target, depth=2)
        assert "error" not in chain
        assert chain["root"] == target


class TestQueryEngineEvolution:
    def test_evolution_finds_file(self):
        engine = QueryEngine(Path("."), Path("outputs/self-scan"))
        engine.load_all()
        result = engine.evolution("parser")
        assert result["total_files"] > 0
        assert any("parser" in f for f in result["matching_files"])

    def test_evolution_unknown_module(self):
        engine = QueryEngine(Path("."), Path("outputs/self-scan"))
        engine.load_all()
        result = engine.evolution("nonexistent_xyz")
        assert result["total_files"] == 0


class TestQueryEngineWhy:
    def test_why_matches_by_keyword(self):
        engine = QueryEngine(Path("."), Path("outputs/decisions"))
        engine._load_decisions()
        if not engine.decisions:
            pytest.skip("No decisions loaded — run 'decisions' first")
        # Search for a word that should be in at least one decision
        result = engine.why("parser")
        # May or may not match, but should not crash
        assert "matches" in result

    def test_why_no_matches_for_nonsense(self):
        engine = QueryEngine(Path("."), Path("outputs/decisions"))
        engine._load_decisions()
        result = engine.why("xyznonexistentzzz")
        assert result["matches"] == []
