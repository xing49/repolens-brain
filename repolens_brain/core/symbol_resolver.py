"""Resolve calls against the callable symbols in the current scan."""

from collections import defaultdict

from repolens_brain.storage.models import Edge, Node


class SymbolResolver:
    """Resolve exact and unambiguous shorthand references across files."""

    def __init__(self):
        self._index: dict[str, set[str]] = defaultdict(set)
        self._callables: set[str] = set()
        self._nodes: set[str] = set()

    def build_index(self, nodes: list[Node]) -> "SymbolResolver":
        self._index.clear()
        self._callables.clear()
        self._nodes = {node.id for node in nodes}
        for node in nodes:
            if node.type not in ("function", "class"):
                continue
            self._callables.add(node.id)
            self._index[node.name].add(node.id)
            # Imports often omit a source root such as "src". Keep all
            # candidates so duplicate qualified suffixes stay unresolved.
            suffix = node.id.replace("::", ".")
            while "." in suffix:
                suffix = suffix.split(".", 1)[1]
                self._index[suffix].add(node.id)
        return self

    def resolve_edges(self, edges: list[Edge]) -> list[Edge]:
        resolved = []
        for edge in edges:
            target = edge.to_node
            if edge.type == "CALLS":
                target = self._call_target(target)
            elif edge.type == "IMPORTS" and target not in self._nodes:
                target = "external:" + target.removeprefix("external:")
            resolved.append(Edge(edge.from_node, target, edge.type))
        return resolved

    def _call_target(self, target: str) -> str:
        path = target.removeprefix("external:")
        if path in self._callables:
            return path
        matches = self._index.get(path, set())
        if len(matches) == 1 and path not in self._nodes:
            return next(iter(matches))
        return f"external:{path}"
