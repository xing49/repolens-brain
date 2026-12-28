"""Cache per-file parse results before cross-file symbol resolution."""

import hashlib
import json
import logging
from pathlib import Path
from typing import List, Optional, Tuple

from git import Repo

from repolens_brain.storage.models import Edge, Node

logger = logging.getLogger(__name__)


class ScanState:
    """A snapshot of the exact files contributing to a scan."""

    def __init__(self, state_file: Path):
        self.state_file = state_file
        self.last_commit = ""
        self.file_hashes: dict[str, str] = {}
        self.parses: dict[str, dict] = {}

    def load(self) -> "ScanState":
        if not self.state_file.is_file():
            return self
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Unreadable scan state, rebuilding the index")
            return self
        if isinstance(data, dict):
            self.last_commit = data.get("last_commit", "")
            if isinstance(data.get("file_hashes"), dict):
                self.file_hashes = data["file_hashes"]
            # Older state files have hashes but no reusable parse data.
            if data.get("version") == 2 and isinstance(data.get("parses"), dict):
                self.parses = data["parses"]
        return self

    def lookup(
        self, path: str, digest: str, language: str,
    ) -> tuple[list[Node], list[Edge]] | None:
        cached = self.parses.get(path)
        if self.file_hashes.get(path) != digest or not isinstance(cached, dict):
            return None
        if cached.get("language") != language:
            return None
        try:
            nodes = [Node(**node) for node in cached["nodes"]]
            edges = [Edge(**edge) for edge in cached["edges"]]
        except (KeyError, TypeError):
            return None
        return nodes, edges

    def record(
        self, path: str, digest: str, language: str, nodes: list[Node], edges: list[Edge],
    ) -> None:
        self.file_hashes[path] = digest
        self.parses[path] = {
            "language": language,
            "nodes": [vars(node) for node in nodes],
            "edges": [vars(edge) for edge in edges],
        }

    def save(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": 2,
            "last_commit": self.last_commit,
            "file_hashes": self.file_hashes,
            "parses": self.parses,
        }
        self.state_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def hash_file(path: Path) -> str:
        """SHA-256 hex digest of *path* contents."""
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def current_commit(repo_path: Path) -> Optional[str]:
        """Return the SHA of HEAD, or None if there are no commits."""
        try:
            with Repo(str(repo_path)) as repo:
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

    with Repo(str(git_root)) as repo:
        # Disabling rename detection includes both sides of a rename. NUL
        # delimiters keep whitespace and non-ASCII path names intact.
        changed = set()
        for revision in (f"{since_commit}..HEAD", "HEAD"):
            try:
                diff = repo.git.diff("--name-only", "--no-renames", "-z", revision)
                changed.update(diff.split("\0"))
            except Exception:
                logger.debug("Could not diff %s", revision, exc_info=True)
        others = repo.git.ls_files("--others", "--exclude-standard", "-z")
        changed.update(others.split("\0"))

    root = repo_path.resolve()
    return [
        git_root / name for name in sorted(changed)
        if name and (git_root / name).resolve().is_relative_to(root)
    ]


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
        if e.from_node not in removed_ids and e.to_node not in removed_ids
    ]

    return kept_nodes, kept_edges
