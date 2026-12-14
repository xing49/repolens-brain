"""Core data structures for the Engineering Memory Graph System.

Three-layer memory model:
  - Node / Edge         → Space Memory (Code Layer)
  - ChangeEvent         → Time Memory (Evolution Layer)
  - Decision            → Meaning Memory (Decision Layer)
"""

from dataclasses import dataclass, field
from typing import List


@dataclass
class Node:
    """A code entity (function, class, or file)."""
    id: str           # Fully qualified: "pkg.module.ClassName" or "pkg.module.func_name"
    type: str         # "function" | "class" | "file"
    name: str         # Short name: "ClassName" or "func_name"
    file: str         # Relative file path from repo root


@dataclass
class Edge:
    """A directed relationship between two code entities."""
    from_node: str    # Source node .id
    to_node: str      # Target node .id
    type: str         # "CALLS" | "IMPORTS" | "WRITES" | "READS"


@dataclass
class ChangeEvent:
    """A git commit representing a point in the codebase evolution. (Phase 2)"""
    commit_id: str
    timestamp: str
    files_changed: List[str] = field(default_factory=list)
    diff_summary: str = ""
    type: str = ""    # "refactor" | "feature" | "fix"


@dataclass
class Decision:
    """An engineering decision extracted from PR/commit context. (Phase 3)"""
    title: str = ""
    context: str = ""         # PR / commit / issue reference
    alternatives: str = ""    # Comma-separated alternatives considered
    choice: str = ""
    reason: str = ""
    tradeoff: str = ""
    commit_id: str = ""
