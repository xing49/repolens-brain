"""QueryEngine — cross-layer query over all three memory layers.

Loads persisted data (graph.json, git history, decisions, bindings) and
provides unified query methods:

  - ask(query)          → search code graph, trace call chains, show decisions
  - evolution(module)   → show module change timeline
  - why(question)       → search decisions, show reasoning, show affected nodes
  - trace_decision_chain(node_id) → full cross-layer trace: function → commit → decision
"""

import json
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np
import networkx as nx
from repolens_brain.core.history_evidence import ACCESSORS, trace_python_function
from repolens_brain.core.git_log import GitLogParser
from repolens_brain.core.embeddings import (
    embeddings_available,
    encode_index,
    search_with_index,
)
from repolens_brain.storage.models import ChangeEvent, Decision, Node

logger = logging.getLogger(__name__)


class QueryEngine:
    """Unified query interface across all three memory layers.

    Cross-layer indices (built when bindings.json is available):

      - ``node_to_decisions``: node_id → [decision dicts]
      - ``decision_to_nodes``: decision_title → [node_ids]
    """

    def __init__(self, repo_path: Path, data_dir: Path | None = None):
        self.repo_path = repo_path.resolve()
        self.data_dir = (data_dir or repo_path).resolve()

        self.graph: Optional[nx.DiGraph] = None
        self.events: List[ChangeEvent] = []
        self.decisions: List[Decision] = []
        self.file_to_commits: Dict[str, List[ChangeEvent]] = defaultdict(list)

        # Cross-layer indices
        self._bindings: List[dict] = []
        self.node_to_decisions: Dict[str, List[dict]] = defaultdict(list)
        self.decision_to_nodes: Dict[str, List[str]] = defaultdict(list)

        # Semantic search
        self._embedding_enabled: bool = False
        self._node_texts: List[str] = []
        self._node_ids: List[str] = []
        self._decision_texts: List[str] = []
        self._decision_idx: List[int] = []  # maps decision_texts index → self.decisions index

        # Cached embedding vectors (computed lazily on first query)
        self._node_embeddings: Optional[np.ndarray] = None
        self._decision_embeddings: Optional[np.ndarray] = None

    # ── loading ─────────────────────────────────────────────────────────

    def load_all(self) -> "QueryEngine":
        """Load all three layers plus cross-layer bindings and semantic index.
        Returns self for chaining."""
        self.load_graph()
        self._load_evolution()
        self._load_decisions()
        self._load_bindings()
        self._build_cross_layer_index()
        self._build_embedding_index()
        return self

    def load_graph(self) -> None:
        """Read just the code graph without setting up other indexes or embeddings."""
        graph_json = self._find_file("graph.json")
        if graph_json is None:
            logger.debug("graph.json not found under %s", self.data_dir)
            return
        data = json.loads(graph_json.read_text(encoding="utf-8"))
        self.graph = nx.node_link_graph(data, edges="links")
        logger.info("Loaded graph: %d nodes, %d edges",
                     self.graph.number_of_nodes(), self.graph.number_of_edges())

    def _load_evolution(self) -> None:
        # Try cache first (fast path)
        cache = self._find_file("evolution_cache.json")
        if cache:
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
                self.events = [
                    ChangeEvent(
                        commit_id=e["commit_id"],
                        timestamp=e["timestamp"],
                        files_changed=e.get("files_changed", []),
                        diff_summary=e.get("diff_summary", ""),
                        type=e.get("type", ""),
                    )
                    for e in data
                ]
                for e in self.events:
                    for f in e.files_changed:
                        self.file_to_commits[f].append(e)
                logger.info("Loaded %d commits from cache, %d files tracked",
                             len(self.events), len(self.file_to_commits))
                return
            except Exception:
                logger.debug("Cache load failed, falling back to git parse", exc_info=True)

        # Slow path: parse git log
        try:
            parser = GitLogParser()
            self.events = parser.parse(self.repo_path)
        except Exception:
            logger.warning("Could not load git history", exc_info=True)
            return

        for e in self.events:
            for f in e.files_changed:
                self.file_to_commits[f].append(e)
        logger.info("Loaded %d commits from git, %d files tracked",
                     len(self.events), len(self.file_to_commits))

    def _load_decisions(self) -> None:
        decisions_md = self._find_file("decisions.md")
        if decisions_md is None:
            logger.warning("decisions.md not found")
            return
        self.decisions = _parse_decisions_md(decisions_md)
        logger.info("Loaded %d decisions", len(self.decisions))

    def _load_bindings(self) -> None:
        bindings_json = self._find_file("bindings.json")
        if bindings_json is None:
            logger.debug("bindings.json not found — cross-layer queries disabled")
            return
        self._bindings = json.loads(bindings_json.read_text(encoding="utf-8"))
        logger.info("Loaded %d bindings", len(self._bindings))

    def _find_file(self, filename: str) -> Optional[Path]:
        """Look in a flat index or the known directories of a combined index."""
        layer = {
            "graph.json": "code",
            "evolution_cache.json": "evolution",
            "decisions.md": "decisions",
            "bindings.json": "decisions",
        }[filename]
        roots = [self.data_dir, self.data_dir / layer]
        if self.data_dir.name in {"code", "evolution", "decisions"}:
            roots.append(self.data_dir.parent / layer)
        for root in roots:
            candidate = root / filename
            if candidate.is_file():
                return candidate
        return None

    def _build_cross_layer_index(self) -> None:
        """Build bidirectional node ↔ decision indices from bindings."""
        if not self._bindings:
            return
        for b in self._bindings:
            title = b.get("decision_title", "")
            d = {
                "title": title,
                "commit_id": b.get("commit_id", ""),
                "change_type": b.get("change_type", ""),
                "files": b.get("files", []),
                "rationale_status": b.get("rationale_status", "legacy_unverified"),
            }
            for evidence in b.get("symbol_evidence", []):
                nid = evidence["node_id"]
                role = evidence.get("accessor")
                self.node_to_decisions[nid].append({**d, "accessor": role} if role else d)
                if nid not in self.decision_to_nodes[title]:
                    self.decision_to_nodes[title].append(nid)

        logger.info("Cross-layer index: %d nodes → decisions, %d decisions → nodes",
                     len(self.node_to_decisions), len(self.decision_to_nodes))

    def _build_embedding_index(self) -> None:
        """Build text corpus for semantic search.

        Creates searchable text representations for all graph nodes and
        decisions. The embeddings themselves are computed lazily on the
        first semantic query, but the text corpus is ready at load time.
        """
        if not embeddings_available():
            logger.debug("No embedding backend — semantic search disabled")
            return

        # Node texts: "[type] name — file: path"
        if self.graph is not None:
            for nid, attr in self.graph.nodes(data=True):
                ntype = attr.get("type", "?")
                name = attr.get("name", nid)
                fpath = attr.get("file", "")
                text = f"[{ntype}] {name}"
                if fpath:
                    text += f" — file: {fpath}"
                self._node_texts.append(text)
                self._node_ids.append(nid)

        # Decision texts: "title. context. reason."
        for i, d in enumerate(self.decisions):
            parts = [d.title]
            if d.context:
                parts.append(d.context)
            if d.reason:
                parts.append(d.reason)
            self._decision_texts.append(". ".join(parts))
            self._decision_idx.append(i)

        self._embedding_enabled = True
        logger.info("Embedding index: %d nodes, %d decisions ready for semantic search",
                     len(self._node_texts), len(self._decision_texts))

    # ── semantic search helpers ──────────────────────────────────────────

    def _semantic_ask(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """Semantic search over code graph nodes. Returns (node_id, score) pairs."""
        if not self._embedding_enabled or not self._node_texts:
            return []
        if self._node_embeddings is None:
            self._node_embeddings = encode_index(self._node_texts)
        if self._node_embeddings is None:
            return []
        results = search_with_index(query, self._node_embeddings, top_k=top_k, min_score=0.25)
        return [(self._node_ids[i], score) for i, score in results]

    def _semantic_why(self, question: str, top_k: int = 10) -> List[Tuple[int, float]]:
        """Semantic search over decisions. Returns (decision_index, score) pairs."""
        if not self._embedding_enabled or not self._decision_texts:
            return []
        if self._decision_embeddings is None:
            self._decision_embeddings = encode_index(self._decision_texts)
        if self._decision_embeddings is None:
            return []
        results = search_with_index(question, self._decision_embeddings, top_k=top_k, min_score=0.1)
        return [(self._decision_idx[i], score) for i, score in results]

    # ── ask: code graph query ───────────────────────────────────────────

    def ask(self, query: str, include_decisions: bool = True) -> dict:
        """Search the code graph for entities matching *query*.

        Uses semantic search when embeddings are available, falling back
        to keyword matching. Returns nodes, their callers, callees, and
        — when cross-layer bindings are available — related engineering
        decisions.
        """
        if self.graph is None:
            return {"error": "No code graph loaded. Run 'scan' first."}

        # Try semantic search first, fall back to keyword
        semantic_matches = self._semantic_ask(query)
        top_semantic_score = semantic_matches[0][1] if semantic_matches else 0.0
        use_semantic = top_semantic_score >= 0.42  # confidence threshold

        if use_semantic:
            matched_pairs = []
            for nid, score in semantic_matches:
                if self.graph.has_node(nid):
                    matched_pairs.append((nid, dict(self.graph.nodes[nid]), score))
        else:
            # Fallback: keyword substring matching
            q = query.lower()
            matched_pairs = [
                (nid, attr, 0.0) for nid, attr in self.graph.nodes(data=True)
                if q in nid.lower() or q in attr.get("name", "").lower()
            ]

        result: dict = {
            "query": query,
            "semantic": use_semantic,
            "matches": [],
            "total_matches": len(matched_pairs),
        }

        # Collect decisions across all matched nodes for summary
        seen_decisions: Dict[str, dict] = {}

        for nid, attr, score in matched_pairs[:10]:
            node_info = {
                "id": nid,
                "type": attr.get("type", "?"),
                "name": attr.get("name", nid),
                "file": attr.get("file", "?"),
                "score": round(score, 4),
                "callers": [],
                "callees": [],
                "decisions": [],
            }

            # Callers (incoming CALLS edges)
            if self.graph.has_node(nid):
                for src, _, d in self.graph.in_edges(nid, data=True):
                    if d.get("type") == "CALLS":
                        node_info["callers"].append(src)
                for _, dst, d in self.graph.out_edges(nid, data=True):
                    if d.get("type") == "CALLS":
                        node_info["callees"].append(dst)

            # Cross-layer: attach related decisions
            if include_decisions and nid in self.node_to_decisions:
                node_info["decisions"] = self.node_to_decisions[nid]
                for d in self.node_to_decisions[nid]:
                    seen_decisions[d["title"]] = d

            result["matches"].append(node_info)

        if seen_decisions:
            result["related_decisions"] = list(seen_decisions.values())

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

        Uses semantic search when embeddings are available, falling back
        to keyword scoring across title, context, reason, and choice.
        When cross-layer bindings are available, includes affected node IDs.
        """
        # Try semantic search first
        semantic_matches = self._semantic_why(question)
        top_semantic_score = semantic_matches[0][1] if semantic_matches else 0.0
        use_semantic = top_semantic_score >= 0.3  # slightly lower for decisions (shorter texts)

        if use_semantic:
            matches = []
            for idx, score in semantic_matches:
                if idx < len(self.decisions):
                    # Normalise semantic score (cosine) to ~30 scale for display
                    display_score = min(int(score * 40), 30)
                    matches.append({
                        "score": display_score,
                        "semantic_score": round(score, 4),
                        "decision": self.decisions[idx],
                    })
        else:
            # Fallback: keyword scoring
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

        result_matches = []
        for m in matches:
            decision = m["decision"]
            sources = [
                {
                    "commit_id": b.get("commit_id", ""),
                    "commit_subject": b.get("commit_subject", ""),
                    "rationale_status": b.get("rationale_status", "legacy_unverified"),
                }
                for b in self._bindings
                if b.get("decision_title") == decision.title
                and (not decision.commit_id or b.get("commit_id") == decision.commit_id)
            ]
            entry = {
                "score": m["score"],
                "title": m["decision"].title,
                "context": m["decision"].context,
                "alternatives": m["decision"].alternatives,
                "choice": m["decision"].choice,
                "reason": m["decision"].reason,
                "tradeoff": m["decision"].tradeoff,
                "sources": sources,
                "rationale_status": sources[0]["rationale_status"] if len(sources) == 1 else "legacy_unverified",
            }
            if "semantic_score" in m:
                entry["semantic_score"] = m["semantic_score"]
            # Cross-layer: attach affected code nodes
            title = m["decision"].title
            if title in self.decision_to_nodes:
                entry["affected_nodes"] = self.decision_to_nodes[title][:20]
            result_matches.append(entry)

        return {
            "question": question,
            "semantic": use_semantic,
            "matches": result_matches,
        }

    # ── trace_decision_chain: full cross-layer trace ─────────────────────

    def trace_decision_chain(
        self, node_id: str, accessor: str | None = None, *, include_patch: bool = False,
    ) -> dict:
        """Trace a code node to Git changes and indexed engineering decisions."""
        if self.graph is None:
            return {"error": "No code graph loaded. Run 'scan' first."}
        if not self.graph.has_node(node_id):
            return {"error": f"Node not found: {node_id}"}

        node_attr = dict(self.graph.nodes[node_id])
        node_file = node_attr.get("file", "").replace("\\", "/")
        is_python_function = node_attr.get("type") == "function" and node_file.endswith(".py")
        if accessor is not None and (accessor not in ACCESSORS or not is_python_function):
            return {"error": "Use getter, setter, or deleter with a Python property."}

        # 1. Find commits that touched this file
        commits: List[dict] = []
        for f, events in self.file_to_commits.items():
            if node_file and f.replace("\\", "/") == node_file:
                for e in events:
                    commits.append({
                        "commit_id": e.commit_id,
                        "date": e.timestamp[:10],
                        "type": e.type,
                        "message": e.diff_summary,
                    })

        commits.sort(key=lambda c: c["date"])
        symbol_changes = []
        symbol_history = None
        is_class = node_attr.get("type") == "class" and node_file.endswith(".py")
        if is_python_function or is_class:
            symbol_changes, symbol_history = trace_python_function(
                self.repo_path, node_file, node_id, accessor, include_patch=include_patch, is_class=is_class,
            )

        # 2. Find decisions linked to these commits
        decision_matches: List[dict] = []
        seen_titles: Set[str] = set()
        related_commits = {commit["commit_id"][:8] for commit in [*commits, *symbol_changes]
                           if not commit.get("inferred")}
        for b in self._bindings:
            commit_id = b.get("commit_id", "")
            title = b.get("decision_title", "")
            if commit_id[:8] not in related_commits or not title or title in seen_titles:
                continue
            for d in self.decisions:
                if d.title == title and (not d.commit_id or d.commit_id == commit_id):
                    seen_titles.add(title)
                    decision_matches.append({
                        "title": d.title,
                        "context": d.context,
                        "choice": d.choice,
                        "reason": d.reason,
                        "tradeoff": d.tradeoff,
                        "alternatives": d.alternatives,
                        "commit_id": commit_id,
                        "rationale_status": b.get("rationale_status", "legacy_unverified"),
                    })
                    break

        # 3. Direct node→decision matches (from cross-layer index)
        direct_decisions = self.node_to_decisions.get(node_id, [])
        if symbol_history and symbol_history["accessor"]:
            direct_decisions = [
                decision for decision in direct_decisions
                if decision.get("accessor") == symbol_history["accessor"]
            ]

        return {
            "node": {
                "id": node_id,
                "name": node_attr.get("name", node_id),
                "type": node_attr.get("type", "?"),
                "file": node_file,
            },
            "commits": commits[:20],
            "symbol_changes": symbol_changes,
            "symbol_history": symbol_history,
            "decisions_from_commits": decision_matches,
            "direct_decisions": direct_decisions,
        }


# ── Markdown decision parser ────────────────────────────────────────────────

def _parse_decisions_md(path: Path) -> List[Decision]:
    """Parse decisions.md into Decision objects.

    Uses regex-based field extraction — tolerant of formatting variations,
    multi-line values, Chinese/English labels, and backtick-wrapped content.
    """
    text = path.read_text(encoding="utf-8")
    decisions: List[Decision] = []

    # Split on "## Decision N: " headers
    blocks = re.split(r"^## Decision \d+:\s*", text, flags=re.MULTILINE)
    # First block is the preamble (title, description), skip it
    for block in blocks[1:]:
        lines = block.strip().split("\n")
        title = lines[0].strip() if lines else ""
        if not title:
            continue

        d = Decision(title=title)

        # Field patterns — order matters for alternatives (match before choice substring)
        patterns: list[tuple[str, str]] = [
            ("context", r"\*\*Context\*\*\s*:\s*(.+)"),
            ("commit_id", r"-\s*\*\*Commit\*\*\s*:\s*(.+)"),
            ("alternatives", r"-\s*\*\*Alternatives[^*]*\*\*\s*:\s*(.+)"),
            ("choice", r"-\s*\*\*Choice\*\*\s*:\s*(.+)"),
            ("reason", r"-\s*\*\*Reason\*\*\s*:\s*(.+)"),
            ("tradeoff", r"-\s*\*\*Trade-?off\*\*\s*:\s*(.+)"),
        ]

        for field, pattern in patterns:
            m = re.search(pattern, block, re.MULTILINE)
            if m:
                value = m.group(1).strip().strip("`").strip()
                setattr(d, field, value)

        if d.title:
            decisions.append(d)

    return decisions
