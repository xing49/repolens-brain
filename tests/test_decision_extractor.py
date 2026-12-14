"""Tests for DecisionExtractor and LLM client."""

from pathlib import Path

import pytest
from git import Actor, Repo

from repolens_brain.core.decision_extractor import (
    _parse_decision_response,
    _skip_commit,
    DecisionExtractor,
)
from repolens_brain.core.llm_client import available
from repolens_brain.storage.models import ChangeEvent, Decision, Node


class TestParseDecisionResponse:
    def test_parses_standard_format_chinese(self):
        raw = """决策: 引入 Kafka 解耦支付流水
上下文: 支付模块同步调用导致订单创建超时
备选方案: Redis 队列, Celery 任务队列
选择: Kafka 消息队列
理由: 峰值吞吐量更高，已有运维经验
权衡: 延迟略增加，但吞吐量大幅提升"""
        d = _parse_decision_response(raw, "abc123")
        assert d is not None
        assert d.title == "引入 Kafka 解耦支付流水"
        assert "支付模块" in d.context
        assert "Redis" in d.alternatives
        assert "Kafka" in d.choice
        assert "吞吐量" in d.reason
        assert "延迟" in d.tradeoff

    def test_parses_colon_separator(self):
        raw = """Decision: Extract auth middleware
Context: Auth logic duplicated across 12 endpoints
Alternatives: Decorator, Middleware, Service class
Choice: Middleware
Reason: Cleanest separation of concerns
Tradeoff: Slightly harder to debug"""
        d = _parse_decision_response(raw, "def456")
        assert d is not None
        assert d.title == "Extract auth middleware"

    def test_rejects_non_decision(self):
        assert _parse_decision_response("非工程决策", "abc") is None
        assert _parse_decision_response("", "abc") is None

    def test_minimal_valid_decision(self):
        raw = "决策: Fix null pointer in parser"
        d = _parse_decision_response(raw, "abc")
        assert d is not None
        assert d.title == "Fix null pointer in parser"


class TestSkipCommit:
    def test_skip_no_code_files(self):
        e = ChangeEvent(
            commit_id="abc", timestamp="2026-01-01",
            files_changed=["README.md", "docs/index.md"],
            diff_summary="update docs", type="docs",
        )
        assert _skip_commit(e, "+updated readme\n+more docs") is True

    def test_skip_tiny_diff(self):
        e = ChangeEvent(
            commit_id="abc", timestamp="2026-01-01",
            files_changed=["src/main.py"],
            diff_summary="fix typo", type="fix",
        )
        assert _skip_commit(e, "+x = 1") is True

    def test_keep_code_change(self):
        e = ChangeEvent(
            commit_id="abc", timestamp="2026-01-01",
            files_changed=["src/parser.py"],
            diff_summary="feat: add parser", type="feature",
        )
        diff = "+def parse():\n+    pass\n+class Parser:\n+    def run(self):\n+        pass"
        assert _skip_commit(e, diff) is False


class TestDecisionExtractorOffline:
    def test_extract_without_llm(self):
        extractor = DecisionExtractor(max_commits=5)
        events = [
            ChangeEvent(
                commit_id="abc123", timestamp="2026-05-01",
                files_changed=["src/parser.py"],
                diff_summary="feat: add parser", type="feature",
            ),
        ]
        # Should not crash when LLM is unavailable
        decisions, bindings = extractor.extract(Path("."), events)
        assert isinstance(decisions, list)
        assert isinstance(bindings, list)

    def test_find_affected_nodes(self, tmp_path):
        extractor = DecisionExtractor()
        repo = Repo.init(tmp_path)
        extractor._repo = repo
        author = Actor("Test Author", "test@example.invalid")
        path = tmp_path / "parser.py"
        path.write_text("def parse(): return 1\ndef untouched(): return 2\n", encoding="utf-8")
        repo.index.add(["parser.py"])
        repo.index.commit("Initial functions", author=author, committer=author)
        path.write_text("def parse(): return 3\ndef untouched(): return 2\n", encoding="utf-8")
        repo.index.add(["parser.py"])
        changed = repo.index.commit("Change parser", author=author, committer=author)
        nodes = [
            Node(id="parser.parse", type="function", name="parse", file="parser.py"),
            Node(id="parser.untouched", type="function", name="untouched", file="parser.py"),
            Node(id="parser.added_later", type="function", name="added_later", file="parser.py"),
        ]
        bindings = [
            {
                "decision_title": "Add parser",
                "files": ["parser.py"],
                "commit_id": changed.hexsha,
            },
        ]
        result = extractor.find_affected_nodes(bindings, nodes)
        assert len(result) == 1
        affected = result[0]["affected_nodes"]
        assert affected == ["parser.parse"]
        assert result[0]["symbol_evidence"] == [
            {"node_id": "parser.parse", "file": "parser.py", "line": 1, "change": "modified"}
        ]


class TestLLMClient:
    def test_available_returns_bool(self):
        result = available()
        assert isinstance(result, bool)
