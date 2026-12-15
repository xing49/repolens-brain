"""Tests for the MCP server layer."""


from pathlib import Path
import pytest
from repolens_brain import mcp_server as mcp
from repolens_brain.core.query_engine import QueryEngine


@pytest.fixture(autouse=True)
def reset_engine():
    mcp._ENGINE = None
    mcp._ENGINE_KEY = None


@pytest.fixture
def code_env(monkeypatch, indexed_memory_repo):
    source, index, _ = indexed_memory_repo
    monkeypatch.setenv("REPOLENS_REPO_PATH", str(source))
    monkeypatch.setenv("REPOLENS_DATA_DIR", str(index / "code"))
    monkeypatch.setenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "1")
    monkeypatch.setenv("REPOLENS_REMOTE_EMBEDDINGS", "0")


@pytest.fixture
def full_env(monkeypatch, indexed_memory_repo):
    source, index, _ = indexed_memory_repo
    monkeypatch.setenv("REPOLENS_REPO_PATH", str(source))
    monkeypatch.setenv("REPOLENS_DATA_DIR", str(index))
    monkeypatch.setenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "1")
    monkeypatch.setenv("REPOLENS_REMOTE_EMBEDDINGS", "0")


def test_review_prompt_keeps_github_opt_in_and_requires_evidence():
    local = mcp.review_change_prompt("module.fn", "Remove a fallback")
    online = mcp.review_change_prompt("module.fn", "Remove a fallback", allow_github=True)
    assert "Do not call get_github_evidence" in local
    assert "use get_github_evidence" in online
    for prompt in (local, online):
        assert "without editing files" in prompt
        assert "rationale is unknown" in prompt
        assert "Symbol: module.fn" in prompt
        assert "Proposed change: Remove a fallback" in prompt


class TestAskCode:
    def test_combined_index_and_no_unrelated_sibling_data(self, tmp_path, monkeypatch, indexed_memory_repo):
        source, good_index, _ = indexed_memory_repo
        monkeypatch.setenv("REPOLENS_REPO_PATH", str(source))
        monkeypatch.setenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "1")
        monkeypatch.setenv("REPOLENS_REMOTE_EMBEDDINGS", "0")
        index = tmp_path / "index"
        graph = index / "code" / "graph.json"
        graph.parent.mkdir(parents=True)
        graph.write_bytes((good_index / "code/graph.json").read_bytes())
        unrelated = tmp_path / "unrelated"
        unrelated.mkdir()
        (unrelated / "decisions.md").write_text("## Decision 1: Irrelevant", encoding="utf-8")
        monkeypatch.setenv("REPOLENS_DATA_DIR", str(index))
        assert mcp.ask_code("parser")["total_matches"] > 0
        assert mcp.ask_why("Irrelevant")["matches"] == []
        assert QueryEngine(Path("."), tmp_path / "missing" / "index").load_all().graph is None

    def test_index_created_after_empty_lookup(self, tmp_path, monkeypatch, indexed_memory_repo):
        source, index, _ = indexed_memory_repo
        data = tmp_path / "late-index"
        monkeypatch.setenv("REPOLENS_REPO_PATH", str(source))
        monkeypatch.setenv("REPOLENS_DATA_DIR", str(data))
        monkeypatch.setenv("REPOLENS_SKIP_LOCAL_EMBEDDINGS", "1")
        monkeypatch.setenv("REPOLENS_REMOTE_EMBEDDINGS", "0")
        assert "error" in mcp.ask_code("parser")
        data.mkdir()
        (data / "graph.json").write_bytes((index / "code/graph.json").read_bytes())
        assert mcp.ask_code("parser")["total_matches"] > 0

    def test_finds_by_name(self, code_env):
        result = mcp.ask_code("parser")
        assert "error" not in result
        assert result["total_matches"] > 0

    def test_result_structure(self, code_env):
        result = mcp.ask_code("query_engine")
        assert "matches" in result
        assert "total_matches" in result
        for m in result["matches"][:2]:
            assert "id" in m
            assert "type" in m
            assert "name" in m
            assert "callers" in m
            assert "callees" in m

    def test_no_crash_on_gibberish(self, code_env):
        result = mcp.ask_code("xyznonexistentzzz123")
        assert "error" not in result

    def test_error_when_no_data(self, monkeypatch):
        monkeypatch.setenv("REPOLENS_DATA_DIR", "/tmp/repolens-nonexistent")
        result = mcp.ask_code("parser")
        assert isinstance(result, dict)
        assert "error" in result or result.get("total_matches", 0) == 0


class TestAskWhy:
    def test_finds_decisions(self, full_env):
        result = mcp.ask_why("empty")
        assert result["matches"][0]["title"] == "Empty parser input"
        assert result["matches"][0]["reason"]
        assert result["matches"][0]["choice"]

    def test_no_matches_for_nonsense(self, full_env):
        result = mcp.ask_why("xyznonexistentzzz")
        assert result["matches"] == []


class TestGetModuleHistory:
    def test_finds_file_history(self, full_env):
        result = mcp.get_module_history("parser")
        assert "matching_files" in result
        assert "commits" in result
        assert any("parser" in f for f in result["matching_files"])

    def test_empty_for_unknown_module(self, full_env):
        result = mcp.get_module_history("nonexistent_xyz")
        assert result["total_files"] == 0
        assert result["commits"] == []


class TestTraceCallChain:
    def test_traces_existing_node(self, code_env):
        result = mcp.trace_call_chain("repolens_brain.core.parser.ASTParser.parse_file", depth=2)
        assert "error" not in result, result.get("error", "")
        assert "chain" in result
        assert len(result["chain"]) > 0

    def test_missing_node(self, code_env):
        result = mcp.trace_call_chain("nonexistent.node.xyz", depth=2)
        assert "error" in result

    def test_depth_capped(self, code_env):
        result = mcp.trace_call_chain("repolens_brain.core.query_engine.QueryEngine.ask", depth=10)
        assert result["depth"] == 5


class TestTraceDecisionChain:
    def test_traces_full_chain(self, full_env, indexed_memory_repo):
        _, _, change = indexed_memory_repo
        result = mcp.trace_decision_chain("repolens_brain.core.parser.ASTParser.parse_file")
        assert "error" not in result
        assert change in [row["commit_id"] for row in result["symbol_changes"]]
        assert result["direct_decisions"][0]["commit_id"] == change

    def test_no_graph_returns_error(self, monkeypatch):
        monkeypatch.setenv("REPOLENS_DATA_DIR", "/tmp/repolens-nonexistent")
        result = mcp.trace_decision_chain("some.node")
        assert "error" in result
