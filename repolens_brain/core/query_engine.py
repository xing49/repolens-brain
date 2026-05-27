"""QueryEngine — cross-layer query over all three memory layers.

Loads persisted data (graph.json, git history, decisions) and provides
unified query methods:

  - ask(query)          → search code graph, trace call chains
  - evolution(module)   → show module change timeline
  - why(question)       → search decisions, show reasoning
"""

import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import networkx as nx

from repolens_brain.core.git_log import GitLogParser
from repolens_brain.storage.models import ChangeEvent, Decision, Node

logger = logging.getLogger(__name__)


class QueryEngine:
    """Unified query interface across all three memory layers."""

    def __init__(self, repo_path: Path, data_dir: Path | None = None):
        self.repo_path = repo_path.resolve()
        self.data_dir = (data_dir or repo_path).resolve()

        self.graph: Optional[nx.DiGraph] = None
        self.events: List[ChangeEvent] = []
        self.decisions: List[Decision] = []
        self.file_to_commits: Dict[str, List[ChangeEvent]] = defaultdict(list)

    # ── loading ─────────────────────────────────────────────────────────

    def load_all(self) -> "QueryEngine":
        """Load all three layers. Returns self for chaining."""
        self._load_graph()
        self._load_evolution()
        self._load_decisions()
        return self

    def _load_graph(self) -> None:
        graph_json = self.data_dir / "graph.json"
        if not graph_json.exists():
            logger.warning("graph.json not found at %s", graph_json)
            return
        data = json.loads(graph_json.read_text(encoding="utf-8"))
        self.graph = nx.node_link_graph(data, edges="links")
        logger.info("Loaded graph: %d nodes, %d edges",
                     self.graph.number_of_nodes(), self.graph.number_of_edges())

    def _load_evolution(self) -> None:
        try:
            parser = GitLogParser()
            self.events = parser.parse(self.repo_path)
        except Exception:
            logger.warning("Could not load git history", exc_info=True)
            return

        for e in self.events:
            for f in e.files_changed:
                self.file_to_commits[f].append(e)
        logger.info("Loaded %d commits, %d files tracked",
                     len(self.events), len(self.file_to_commits))

    def _load_decisions(self) -> None:
        decisions_md = self.data_dir / "decisions.md"
        if not decisions_md.exists():
            logger.warning("decisions.md not found at %s", decisions_md)
            return
        # Parse decisions from markdown
        self.decisions = _parse_decisions_md(decisions_md)
        logger.info("Loaded %d decisions", len(self.decisions))

    # ── ask: code graph query ───────────────────────────────────────────

    def ask(self, query: str) -> dict:
        """Search the code graph for entities matching *query*.

        Returns nodes, their callers, callees, and the local subgraph.
        """
        if self.graph is None:
            return {"error": "No code graph loaded. Run 'scan' first."}

        # Search nodes by keyword
        q = query.lower()
        matches = [
            (nid, attr) for nid, attr in self.graph.nodes(data=True)
            if q in nid.lower() or q in attr.get("name", "").lower()
        ]

        result: dict = {
            "query": query,
            "matches": [],
            "total_matches": len(matches),
        }

        for nid, attr in matches[:10]:
            node_info = {
                "id": nid,
                "type": attr.get("type", "?"),
                "name": attr.get("name", nid),
                "file": attr.get("file", "?"),
                "callers": [],
                "callees": [],
            }

            # Callers (incoming CALLS edges)
            if self.graph.has_node(nid):
                for src, _, d in self.graph.in_edges(nid, data=True):
                    if d.get("type") == "CALLS":
                        node_info["callers"].append(src)
                for _, dst, d in self.graph.out_edges(nid, data=True):
                    if d.get("type") == "CALLS":
                        node_info["callees"].append(dst)

            result["matches"].append(node_info)

        return result

    def trace_call_chain(self, node_id: str, depth: int = 3) -> dict:
        """Trace the call chain starting from *node_id* up to *depth* levels."""
        if self.graph is None or not self.graph.has_node(node_id):
            return {"error": f"Node not found: {node_id}"}

        visited = set()
        chain: List[dict] = []

        def _trace(nid: str, d: int):
            if d > depth or nid in visited:
                return
            visited.add(nid)
            node_attr = dict(self.graph.nodes[nid]) if self.graph.has_node(nid) else {}
            callees = []
            for _, dst, ed in self.graph.out_edges(nid, data=True):
                if ed.get("type") == "CALLS":
                    callees.append(dst)
                    _trace(dst, d + 1)
            chain.append({
                "id": nid,
                "name": node_attr.get("name", nid),
                "type": node_attr.get("type", "?"),
                "depth": d,
                "callees": callees,
            })

        _trace(node_id, 0)
        return {"root": node_id, "depth": depth, "chain": chain}

    # ── evolution: module timeline ──────────────────────────────────────

    def evolution(self, module: str) -> dict:
        """Show the evolution timeline for a file or module.

        If *module* matches a file path, show all commits that touched it.
        If it matches a function/class, trace back through git history.
        """
        q = module.lower()

        # Find matching files
        matching_files = sorted(
            f for f in self.file_to_commits if q in f.lower()
        )

        result: dict = {
            "query": module,
            "matching_files": matching_files[:10],
            "total_files": len(matching_files),
            "commits": [],
        }

        # Collect commits for matching files
        seen_commits: set[str] = set()
        for f in matching_files[:5]:
            for e in self.file_to_commits.get(f, []):
                if e.commit_id not in seen_commits:
                    seen_commits.add(e.commit_id)
                    result["commits"].append({
                        "commit_id": e.commit_id,
                        "date": e.timestamp[:10],
                        "type": e.type,
                        "message": e.diff_summary,
                        "file": f,
                    })

        result["commits"].sort(key=lambda c: c["date"])
        return result

    # ── why: decision lookup ────────────────────────────────────────────

    def why(self, question: str) -> dict:
        """Search engineering decisions for *question*.

        Splits the question into words and scores each decision by how
        many words match across title, context, reason, and choice.
        """
        words = [w.strip().lower() for w in question.split() if len(w.strip()) > 1]
        if not words:
            words = [question.lower()]

        matches = []

        for d in self.decisions:
            score = 0
            title_lower = d.title.lower()
            context_lower = d.context.lower()
            reason_lower = d.reason.lower()
            choice_lower = d.choice.lower()

            for w in words:
                if w in title_lower:
                    score += 10
                if w in context_lower:
                    score += 5
                if w in reason_lower:
                    score += 3
                if w in choice_lower:
                    score += 3
            if score > 0:
                matches.append({"score": score, "decision": d})

        matches.sort(key=lambda m: m["score"], reverse=True)

        return {
            "question": question,
            "matches": [
                {
                    "score": m["score"],
                    "title": m["decision"].title,
                    "context": m["decision"].context,
                    "alternatives": m["decision"].alternatives,
                    "choice": m["decision"].choice,
                    "reason": m["decision"].reason,
                    "tradeoff": m["decision"].tradeoff,
                }
                for m in matches
            ],
        }


# ── Markdown decision parser ────────────────────────────────────────────────

def _parse_decisions_md(path: Path) -> List[Decision]:
    """Parse decisions.md back into Decision objects."""
    text = path.read_text(encoding="utf-8")
    decisions: List[Decision] = []
    current: Optional[Decision] = None

    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("## Decision ") and ":" in line:
            if current:
                decisions.append(current)
            title = line.split(":", 1)[-1].strip()
            current = Decision(title=title)
            continue

        if current is None:
            continue

        if line.startswith("**Context**:"):
            current.context = line.split(":", 1)[-1].strip().rstrip("`")
        elif line.startswith("- **Choice**:"):
            current.choice = line.split(":", 1)[-1].strip()
        elif line.startswith("- **Alternatives"):
            current.alternatives = line.split(":", 1)[-1].strip()
        elif line.startswith("- **Reason**:"):
            current.reason = line.split(":", 1)[-1].strip()
        elif line.startswith("- **Tradeoff**:"):
            current.tradeoff = line.split(":", 1)[-1].strip()

    if current:
        decisions.append(current)

    return decisions
