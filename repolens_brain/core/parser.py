"""ASTParser — tree-sitter based Python source code parser.

Extracts Node (functions, classes, files) and Edge (calls, imports) from
a directory of Python source files.
"""

import logging
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import tree_sitter_python as tsp
from tree_sitter import Language, Parser, Node as TSNode

from repolens_brain.storage.models import Node, Edge

logger = logging.getLogger(__name__)

# ── tree-sitter boilerplate ────────────────────────────────────────────────

_LANG = Language(tsp.language())


def _make_parser() -> Parser:
    return Parser(language=_LANG)


# ── helpers ─────────────────────────────────────────────────────────────────

def _child_by_field(node: TSNode, field: str) -> TSNode | None:
    """Return the named child matching *field*, or None."""
    return node.child_by_field_name(field)


def _named_children(node: TSNode) -> List[TSNode]:
    return [c for c in node.children if c.is_named]


def _text(node: TSNode) -> str:
    return node.text.decode("utf-8")


def _file_stem(file_path: Path, root: Path) -> str:
    """Build a dotted module name from a file path relative to *root*.

    Example: ``core/parser.py`` → ``core.parser``
    """
    rel = file_path.resolve().relative_to(root.resolve())
    parts = list(rel.parts)
    parts[-1] = Path(parts[-1]).stem
    return ".".join(parts)


# ── AST visitor ─────────────────────────────────────────────────────────────

class _Visitor:
    """Walk a tree-sitter CST once, collecting Nodes and Edges."""

    def __init__(self, file_stem: str, file_path: Path) -> None:
        self.file_stem = file_stem
        self.file_path = file_path
        self.nodes: List[Node] = []
        self.edges: List[Edge] = []

        # Scope stack: each entry is a dotted prefix like "module.ClassName"
        self._scope: List[str] = [file_stem]

        # Import table: local_name → fully_qualified_name
        self._imports: Dict[str, str] = {}

        # Names defined in this file (for call resolution)
        self._local_defs: Set[str] = set()

    # ── public entry ────────────────────────────────────────────────────

    def visit(self, root: TSNode) -> Tuple[List[Node], List[Edge]]:
        self._walk(root)
        # Only add a synthetic file-level node if we found something meaningful
        if any(n.type in ("class", "function") for n in self.nodes):
            file_node = Node(
                id=self.file_stem,
                type="file",
                name=str(self.file_path),
                file=str(self.file_path),
            )
            self.nodes.insert(0, file_node)
        return self.nodes, self.edges

    # ── tree walk ───────────────────────────────────────────────────────

    def _walk(self, node: TSNode) -> None:
        if not node.is_named:
            for child in node.children:
                self._walk(child)
            return

        handler = getattr(self, f"_on_{node.type}", None)
        if handler:
            handler(node)
        else:
            for child in node.children:
                self._walk(child)

    # ── definitions ─────────────────────────────────────────────────────

    def _on_function_definition(self, node: TSNode) -> None:
        name_node = _child_by_field(node, "name")
        if name_node is None:
            return  # malformed
        name = _text(name_node)
        qual_id = f"{self._scope[-1]}.{name}"
        self.nodes.append(Node(
            id=qual_id, type="function", name=name, file=str(self.file_path),
        ))
        self._local_defs.add(name)
        self._scope.append(qual_id)
        body = _child_by_field(node, "body")
        if body:
            self._walk(body)
        self._scope.pop()

    def _on_class_definition(self, node: TSNode) -> None:
        name_node = _child_by_field(node, "name")
        if name_node is None:
            return
        name = _text(name_node)
        qual_id = f"{self._scope[-1]}.{name}"
        self.nodes.append(Node(
            id=qual_id, type="class", name=name, file=str(self.file_path),
        ))
        self._local_defs.add(name)
        self._scope.append(qual_id)
        body = _child_by_field(node, "body")
        if body:
            self._walk(body)
        self._scope.pop()

    # ── imports ─────────────────────────────────────────────────────────

    def _on_import_statement(self, node: TSNode) -> None:
        for child in _named_children(node):
            if child.type == "dotted_name":
                mod = _text(child)
                self._imports[mod] = mod
                self.edges.append(Edge(
                    from_node=self._scope[-1],
                    to_node=mod,
                    type="IMPORTS",
                ))
            elif child.type == "aliased_import":
                # "import foo as bar"
                parts = _named_children(child)
                if len(parts) >= 1:
                    mod = _text(parts[0])
                    alias = _text(parts[-1]) if len(parts) >= 2 else mod
                    self._imports[alias] = mod
                    self.edges.append(Edge(
                        from_node=self._scope[-1],
                        to_node=mod,
                        type="IMPORTS",
                    ))

    def _on_import_from_statement(self, node: TSNode) -> None:
        module_name: Optional[str] = None
        imported_names: List[str] = []

        for child in _named_children(node):
            if child.type == "dotted_name" and module_name is None:
                module_name = _text(child)
            elif child.type == "dotted_name":
                imported_names.append(_text(child))
            elif child.type == "aliased_import":
                parts = _named_children(child)
                if parts:
                    imported_names.append(_text(parts[0]))

        if module_name is None:
            return

        for name in imported_names:
            fqn = f"{module_name}.{name}"
            self._imports[name] = fqn
            self.edges.append(Edge(
                from_node=self._scope[-1],
                to_node=fqn,
                type="IMPORTS",
            ))

    # ── calls ───────────────────────────────────────────────────────────

    def _on_call(self, node: TSNode) -> None:
        func_node = _child_by_field(node, "function")
        if func_node is None:
            return
        resolved = self._resolve_call(func_node)
        self.edges.append(Edge(
            from_node=self._scope[-1],
            to_node=resolved,
            type="CALLS",
        ))
        # Only walk arguments, not the function ident again
        args = _child_by_field(node, "arguments")
        if args:
            self._walk(args)

    def _resolve_call(self, func_node: TSNode) -> str:
        """Best-effort resolution of a call target to a fully-qualified name."""
        if func_node.type == "identifier":
            return self._resolve_identifier_call(_text(func_node))

        if func_node.type == "attribute":
            return self._resolve_attribute_call(func_node)

        return f"external:{_text(func_node)}"

    def _resolve_identifier_call(self, name: str) -> str:
        """Resolve a simple identifier call like ``foo()``."""
        if name in self._imports:
            return self._imports[name]
        if name in self._local_defs:
            return f"{self.file_stem}.{name}"
        return f"external:{name}"

    def _resolve_attribute_call(self, func_node: TSNode) -> str:
        """Resolve an attribute-chain call like ``os.path.join()``."""
        parts: List[str] = []
        current: TSNode | None = func_node
        while current is not None and current.type == "attribute":
            named = _named_children(current)
            attr_name = _text(named[-1]) if named else "?"
            parts.append(attr_name)
            obj_child = current.child_by_field_name("object")
            if obj_child is None:
                break
            current = obj_child if obj_child.type == "attribute" else obj_child
            if current is not None and current.type == "identifier":
                parts.append(_text(current))
                break
        parts.reverse()
        root_name = parts[0] if parts else "?"
        fqn = ".".join(parts)
        if root_name in self._imports:
            resolved_root = self._imports[root_name]
            if len(parts) > 1:
                return f"{resolved_root}.{'.'.join(parts[1:])}"
            return resolved_root
        if root_name in self._local_defs:
            return f"{self.file_stem}.{fqn}"
        return f"external:{fqn}"


# ── public API ──────────────────────────────────────────────────────────────

class ASTParser:
    """Parse a directory of Python source files into Node and Edge lists."""

    def parse_directory(self, root_path: Path) -> Tuple[List[Node], List[Edge]]:
        """Walk *root_path* recursively and parse every ``.py`` file."""
        all_nodes: List[Node] = []
        all_edges: List[Edge] = []

        py_files = sorted(root_path.rglob("*.py"))
        logger.info("Scanning %d .py files in %s", len(py_files), root_path)

        for fpath in py_files:
            try:
                nodes, edges = self.parse_file(fpath, root_path)
                all_nodes.extend(nodes)
                all_edges.extend(edges)
            except Exception:
                logger.warning("Skipping %s (parse error)", fpath, exc_info=True)

        return all_nodes, all_edges

    def parse_file(
        self, file_path: Path, root_path: Path | None = None
    ) -> Tuple[List[Node], List[Edge]]:
        """Parse a single ``.py`` file, return its nodes and edges."""
        if root_path is None:
            root_path = file_path.parent  # fallback: treat file's dir as root
        stem = _file_stem(file_path, root_path)
        rel_path = file_path.resolve().relative_to(root_path.resolve())

        text_bytes = file_path.read_bytes()
        # Skip empty files
        if len(text_bytes.strip()) == 0:
            return [], []

        parser = _make_parser()
        tree = parser.parse(text_bytes)

        visitor = _Visitor(stem, rel_path)
        return visitor.visit(tree.root_node)
