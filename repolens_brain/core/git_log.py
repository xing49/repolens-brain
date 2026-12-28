"""GitLogParser — parse git history into ChangeEvent sequence.

Also provides commit clustering by file overlap + time window.
"""

import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from git import Repo

from repolens_brain.storage.models import ChangeEvent

logger = logging.getLogger(__name__)

# ── Commit type detection ───────────────────────────────────────────────────

_TYPE_PREFIXES = {
    "feat": "feature",
    "feature": "feature",
    "fix": "fix",
    "bug": "fix",
    "hotfix": "fix",
    "refactor": "refactor",
    "perf": "refactor",
    "style": "refactor",
    "docs": "docs",
    "test": "test",
    "chore": "chore",
    "build": "chore",
    "ci": "chore",
}


def _detect_type(message: str) -> str:
    """Infer change type from conventional commit prefix."""
    msg_lower = message.lower().strip()
    for prefix, ctype in _TYPE_PREFIXES.items():
        if msg_lower.startswith(prefix):
            return ctype
    # Heuristic: if message mentions "fix" or "bug", classify as fix
    if any(w in msg_lower for w in ("fix", "bug", "crash", "error")):
        return "fix"
    if any(w in msg_lower for w in ("refactor", "clean", "extract", "rename")):
        return "refactor"
    return "feature"


# ── Commit clustering ───────────────────────────────────────────────────────

def _files_overlap(a: Set[str], b: Set[str]) -> bool:
    return bool(a & b)


def cluster_commits(
    events: List[ChangeEvent], window_days: int = 7
) -> List[List[ChangeEvent]]:
    """Group commits into clusters by file overlap within a time window.

    Two commits belong to the same cluster if they share at least one
    changed file *and* their timestamps are within *window_days* of each
    other.  Chains are transitively merged (union-find).
    """
    if not events:
        return []

    # Parse timestamps once
    from datetime import datetime, timedelta, timezone
    timestamps: List[datetime] = []
    for e in events:
        try:
            timestamp = datetime.fromisoformat(e.timestamp)
            # Older cached events can omit the offset. Treat those as UTC.
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            timestamp = datetime.min.replace(tzinfo=timezone.utc)
        timestamps.append(timestamp)

    window = timedelta(days=window_days)

    # Union-Find
    n = len(events)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[rx] = ry

    # Build file → list of commit indices for quick lookup
    file_to_commits: Dict[str, List[int]] = defaultdict(list)
    for i, e in enumerate(events):
        for f in e.files_changed:
            file_to_commits[f].append(i)

    # For each file, union all commits that touched it within the window
    for indices in file_to_commits.values():
        for i in range(len(indices)):
            for j in range(i + 1, len(indices)):
                a, b = indices[i], indices[j]
                if abs((timestamps[a] - timestamps[b]).total_seconds()) <= window.total_seconds():
                    union(a, b)

    # Collect clusters
    clusters: Dict[int, List[int]] = defaultdict(list)
    for i in range(n):
        clusters[find(i)].append(i)

    # Compare instants, preserving the recorded offsets on the original events.
    ordered = sorted(clusters.values(), key=lambda indices: min(timestamps[i] for i in indices))
    return [[events[i] for i in indices] for indices in ordered]


# ── GitLogParser ─────────────────────────────────────────────────────────────

class GitLogParser:
    """Parse a git repository's commit history into ChangeEvent records."""

    def parse(
        self, repo_path: Path, max_commits: int = 500
    ) -> List[ChangeEvent]:
        """Extract commit history from *repo_path*."""
        repo = Repo(str(repo_path))
        events: List[ChangeEvent] = []

        commits = list(repo.iter_commits(max_count=max_commits))
        logger.info("Parsing %d commits from %s", len(commits), repo_path)

        for commit in commits:
            files = list(commit.stats.files.keys()) if commit.stats else []
            event = ChangeEvent(
                commit_id=commit.hexsha[:8],
                timestamp=commit.committed_datetime.isoformat(),
                files_changed=files,
                diff_summary=commit.message.split("\n")[0].strip(),
                type=_detect_type(commit.message),
            )
            events.append(event)

        # Sort chronologically (oldest first)
        events.reverse()
        return events

    def get_clusters(
        self, events: List[ChangeEvent], window_days: int = 7
    ) -> List[List[ChangeEvent]]:
        """Cluster parsed events and return groups."""
        return cluster_commits(events, window_days)

    def get_file_churn(self, events: List[ChangeEvent]) -> List[Tuple[str, int]]:
        """Return files ranked by number of commits touching them."""
        counts: Dict[str, int] = defaultdict(int)
        for e in events:
            for f in e.files_changed:
                counts[f] += 1
        return sorted(counts.items(), key=lambda x: x[1], reverse=True)
