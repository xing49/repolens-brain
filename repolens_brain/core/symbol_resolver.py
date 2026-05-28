"""SymbolResolver — post-process edges to resolve external:* targets.

After parsing all files, a global symbol table is built from all Node
objects.  Edges with ``external:`` targets are then re-resolved against
this table: if the short name maps to exactly one definition in the
project, the edge is rewritten to point to the fully-qualified ID.
"""

import logging
from collections import defaultdict
from typing import Dict, List

from repolens_brain.storage.models import Edge, Node

logger = logging.getLogger(__name__)


class SymbolResolver:
    """Resolve ``external:*`` call targets using a project-wide symbol table."""

    def __init__(self):
        # short_name → [fully_qualified_id, ...]
        self._index: Dict[str, List[str]] = defaultdict(list)
        # For dotted-path resolution: fqn → True (fast membership check)
        self._fqn_set: set[str] = set()

    def build_index(self, nodes: List[Node]) -> "SymbolResolver":
        """Build the symbol index from all parsed nodes."""
        for n in nodes:
            if n.type in ("function", "class"):
                self._index[n.name].append(n.id)
            self._fqn_set.add(n.id)
        logger.info("Symbol index: %d names, %d FQNs",
                     len(self._index), len(self._fqn_set))
        return self

    def resolve_edges(self, edges: List[Edge]) -> List[Edge]:
        """Return a new edge list with external:* targets resolved."""
        resolved: List[Edge] = []
        changed = 0

        for e in edges:
            if e.to_node.startswith("external:"):
                new_target = self._resolve_external(e.to_node)
                if new_target != e.to_node:
                    changed += 1
                resolved.append(Edge(
                    from_node=e.from_node,
                    to_node=new_target,
                    type=e.type,
                ))
            else:
                resolved.append(e)

        logger.info("Resolved %d/%d external edges", changed,
                     sum(1 for e in edges if e.to_node.startswith("external:")))
        return resolved

    def _resolve_external(self, target: str) -> str:
        """Attempt to resolve a single external:* target.

        Strategy (tried in order):
          1. Exact FQN match in the symbol table.
          2. Short-name match (last component) — only if unambiguous.
          3. Full dotted path match against FQN suffixes.
        """
        path = target[9:]  # strip "external:"
        if not path:
            return target

        # 1. Exact match
        if path in self._fqn_set:
            return path

        # 2. Short-name (last component) match
        short = path.rsplit(".", 1)[-1]
        if short in self._index and len(self._index[short]) == 1:
            return self._index[short][0]

        # 3. Dotted path suffix match: "ClassName.method" against all FQNs
        if "." in path:
            matching = [fqn for fqn in self._fqn_set if fqn.endswith("." + path) or fqn.endswith("." + path.replace(".", "::"))]
            if len(matching) == 1:
                return matching[0]

        return target  # ambiguous or unknown, keep as-is
