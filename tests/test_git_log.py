"""Tests for GitLogParser."""

from datetime import datetime
from pathlib import Path

from git import Actor, Repo

from repolens_brain.core.git_log import GitLogParser, cluster_commits, _detect_type
from repolens_brain.storage.models import ChangeEvent


class TestDetectType:
    def test_conventional_feat(self):
        assert _detect_type("feat: add new parser") == "feature"

    def test_conventional_fix(self):
        assert _detect_type("fix: handle null pointer") == "fix"

    def test_conventional_refactor(self):
        assert _detect_type("refactor: extract method") == "refactor"

    def test_heuristic_fix(self):
        assert _detect_type("crash when file is empty") == "fix"

    def test_heuristic_refactor(self):
        assert _detect_type("clean up unused imports") == "refactor"

    def test_default_feature(self):
        assert _detect_type("add some random stuff") == "feature"


class TestClusterCommits:
    @staticmethod
    def _make_event(cid: str, ts: str, files: list[str], ctype: str = "feature"):
        return ChangeEvent(
            commit_id=cid,
            timestamp=ts,
            files_changed=files,
            diff_summary=f"commit {cid}",
            type=ctype,
        )

    def test_empty(self):
        assert cluster_commits([]) == []

    def test_single_commit(self):
        e = self._make_event("a", "2026-05-01T00:00:00", ["f1.py"])
        clusters = cluster_commits([e])
        assert len(clusters) == 1
        assert len(clusters[0]) == 1

    def test_overlapping_files_same_cluster(self):
        a = self._make_event("a", "2026-05-01T00:00:00", ["f1.py"])
        b = self._make_event("b", "2026-05-02T00:00:00", ["f1.py"])
        clusters = cluster_commits([a, b])
        assert len(clusters) == 1
        assert len(clusters[0]) == 2

    def test_disjoint_files_separate_clusters(self):
        a = self._make_event("a", "2026-05-01T00:00:00", ["f1.py"])
        b = self._make_event("b", "2026-05-02T00:00:00", ["f2.py"])
        clusters = cluster_commits([a, b])
        assert len(clusters) == 2

    def test_window_violation_separate_clusters(self):
        a = self._make_event("a", "2026-05-01T00:00:00", ["f1.py"])
        b = self._make_event("b", "2026-05-20T00:00:00", ["f1.py"])  # 19 days later
        clusters = cluster_commits([a, b])
        assert len(clusters) == 2

    def test_transitive_merge(self):
        # a shares file with b, b shares file with c → all in one cluster
        a = self._make_event("a", "2026-05-01T00:00:00", ["f1.py"])
        b = self._make_event("b", "2026-05-03T00:00:00", ["f1.py", "f2.py"])
        c = self._make_event("c", "2026-05-05T00:00:00", ["f2.py"])
        clusters = cluster_commits([a, b, c])
        assert len(clusters) == 1

    def test_cluster_order_uses_instants_across_timezones(self):
        earlier = self._make_event("a", "2026-12-15T21:18:55+08:00", ["a.py"])
        later = self._make_event("b", "2026-12-15T07:07:08-08:00", ["b.py"])
        assert cluster_commits([later, earlier]) == [[earlier], [later]]


class TestGitLogParser:
    def test_parse_repolens(self):
        parser = GitLogParser()
        events = parser.parse(Path("."))
        assert len(events) >= 5  # grows as we commit
        assert all(isinstance(e, ChangeEvent) for e in events)
        assert all(len(e.commit_id) == 8 for e in events)

    def test_parse_chronological_order(self, tmp_path):
        actor = Actor("History Test", "history@example.invalid")
        dates = [
            "2026-12-15T21:18:55+08:00",
            "2026-12-15T07:07:08-08:00",
        ]
        with Repo.init(tmp_path) as repo:
            for date in dates:
                (tmp_path / "example.txt").write_text(date)
                repo.index.add(["example.txt"])
                repo.index.commit(
                    date, author=actor, committer=actor,
                    author_date=datetime.fromisoformat(date),
                    commit_date=datetime.fromisoformat(date),
                )
        events = GitLogParser().parse(tmp_path)
        timestamps = [datetime.fromisoformat(e.timestamp) for e in events]
        assert timestamps == sorted(datetime.fromisoformat(date) for date in dates)

    def test_types_detected(self):
        parser = GitLogParser()
        events = parser.parse(Path("."))
        types = {e.type for e in events}
        assert "feature" in types
        assert "refactor" in types
        assert "fix" in types

    def test_get_clusters(self):
        parser = GitLogParser()
        events = parser.parse(Path("."))
        clusters = parser.get_clusters(events)
        assert len(clusters) >= 1

    def test_get_file_churn(self):
        parser = GitLogParser()
        events = parser.parse(Path("."))
        churn = parser.get_file_churn(events)
        # parser.py was changed in 3 commits
        parser_files = [f for f, c in churn if "parser.py" in f]
        assert len(parser_files) >= 1
