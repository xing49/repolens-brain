"""Incremental scanning — re-parse only changed files using git diff.

On the first scan a state file (``state.json``) is written into the output
directory recording the current HEAD commit and a hash of every scanned file.
Subsequent ``--incremental`` scans diff against the recorded commit, re-parse
only the changed files, and merge their contributions back into the existing
graph.
"""

import hashlib
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from git import Repo

from repolens_brain.storage.models import Edge, Node

logger = logging.getLogger(__name__)

# ── Scan state ──────────────────────────────────────────────────────────────


class ScanState:
    """Persisted metadata about the last scan for incremental updates."""

    def __init__(self, state_file: Path):
        self.state_file = state_file
        self.last_commit: str = ""
        self.file_hashes: Dict[str, str] = {}  # rel_path → sha256 hex

    def load(self) -> "ScanState":
        if self.state_file.exists():
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.last_commit = data.get("last_commit", "")
            self.file_hashes = data.get("file_hashes", {})
        return self

    def save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps(
                {"last_commit": self.last_commit, "file_hashes": self.file_hashes},
                indent=2,
            ),
            encoding="utf-8",
        )

    # ── helpers ────────────────────────────────────────────────────────

    @staticmethod
    def hash_file(path: Path) -> str:
        """SHA-256 hex digest of *path* contents."""
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def current_commit(repo_path: Path) -> Optional[str]:
        """Return the SHA of HEAD, or None if there are no commits."""
        try:
            repo = Repo(str(repo_path))
            if repo.head.is_valid():
                return repo.head.commit.hexsha
        except Exception:
            pass
        return None


# ── change detection ────────────────────────────────────────────────────────


def _find_git_root(path: Path) -> Optional[Path]:
    """Walk up from *path* to find the nearest .git directory."""
    p = path.resolve()
    while p != p.parent:
        if (p / ".git").exists():
            return p
        p = p.parent
    return None


def changed_files(repo_path: Path, since_commit: str) -> list[Path]:
    """Return files that differ between *since_commit* and HEAD.

    Uses ``git diff --name-only`` and ``git ls-files --others``.
    If the working tree is dirty (uncommitted changes), those files are
    also included.
    """
    git_root = _find_git_root(repo_path)
    if git_root is None:
        logger.warning("No git repository found — cannot determine changed files")
        return []

    repo = Repo(str(git_root))
    changed: set[Path] = set()

    # 1. Git diff between recorded commit and HEAD
    try:
        diff = repo.git.diff("--name-only", f"{since_commit}..HEAD")
        for line in diff.split("\n"):
            line = line.strip()
            if line:
                changed.add(git_root / line)
    except Exception:
        logger.debug("Could not diff %s..HEAD", since_commit[:8])

    # 2. Uncommitted changes (staged + unstaged)
    try:
        diff = repo.git.diff("--name-only", "HEAD")
        for line in diff.split("\n"):
            line = line.strip()
            if line:
                changed.add(git_root / line)
    except Exception:
        pass

    # 3. Untracked files
    try:
        others = repo.git.ls_files("--others", "--exclude-standard")
        for line in others.split("\n"):
            line = line.strip()
            if line:
                changed.add(git_root / line)
    except Exception:
        pass

    # Filter to files that actually exist and match the repo_path scope
    resolved = repo_path.resolve()
    result = []
    for f in sorted(changed):
        if f.exists() and f.resolve().is_relative_to(resolved):
            result.append(f)
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# Graph merge helpers
# ═══════════════════════════════════════════════════════════════════════════════


def _matches_stem(node_id: str, stem: str) -> bool:
    """Check if *node_id* belongs to *stem* (exact match or dot-separated child)."""
    if node_id == stem:
        return True
    return node_id.startswith(stem + ".")


def _file_stem_for_removal(file_path: Path, root: Path) -> str:
    """Return the dotted file stem used as a node-id prefix."""
    rel = file_path.resolve().relative_to(root.resolve())
    parts = list(rel.parts)
    parts[-1] = Path(parts[-1]).stem
    return ".".join(parts)


def remove_file_contributions(
    nodes: List[Node],
    edges: List[Edge],
    files: list[Path],
    root: Path,
) -> Tuple[List[Node], List[Edge]]:
    """Remove nodes and edges that belong to *files*.

    Returns new lists (the originals are left unchanged).
    """
    stems_to_remove = {
        _file_stem_for_removal(f, root) for f in files
    }

    kept_nodes = [
        n for n in nodes
        if not any(_matches_stem(n.id, s) for s in stems_to_remove)
    ]
    removed_ids = {
        n.id for n in nodes
        if any(_matches_stem(n.id, s) for s in stems_to_remove)
    }

    kept_edges = [
        e for e in edges
        if e.from_node not in removed_ids
    ]

    return kept_nodes, kept_edges
