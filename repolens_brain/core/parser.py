"""ASTParser — tree-sitter based multi-language source code parser.

Extracts Node (functions, classes, files) and Edge (calls, imports) from
a directory of source files in any supported language.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, TYPE_CHECKING

# Directories skipped during scanning
_EXCLUDED_DIRS: Set[str] = {
    ".git",
    ".hg",
    ".svn",
    ".claude",
    ".vscode",
    ".idea",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".eggs",
    "node_modules",
    "venv",
    ".venv",
    "env",
    ".env",
    "dist",
    "build",
    "target",  # Rust
    "vendor",  # Go
    ".next",
    ".nuxt",
    "coverage",
    "htmlcov",
    ".coverage",
    "site-packages",
}

from tree_sitter import Parser, Node as TSNode

from repolens_brain.core.lang_profiles import (
    EXTENSION_MAP,
    PROFILES,
    LanguageProfile,
)
from repolens_brain.storage.models import Edge, Node

if TYPE_CHECKING:
    from tree_sitter import Language

logger = logging.getLogger(__name__)


# ── helpers ─────────────────────────────────────────────────────────────────


def _named_children(node: TSNode) -> List[TSNode]:
    return [c for c in node.children if c.is_named]


def _is_excluded(file_path: Path, root: Path) -> bool:
    """Check if *file_path* is under an excluded directory."""
    try:
        rel = file_path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return any(part in _EXCLUDED_DIRS for part in rel.parts)


def _file_stem(file_path: Path, root: Path) -> str:
    """Build a dotted module name from a file path relative to *root*."""
    rel = file_path.resolve().relative_to(root.resolve())
    parts = list(rel.parts)
    parts[-1] = Path(parts[-1]).stem
    return ".".join(parts)


# ── AST visitor ─────────────────────────────────────────────────────────────


class _Visitor:
    """Walk a tree-sitter CST once, collecting Nodes and Edges.

    Language-agnostic — delegates language-specific logic to a LanguageProfile.
    """

    def __init__(self, file_stem: str, file_path: Path, profile: LanguageProfile) -> None:
        self.file_stem = file_stem
        self.file_path = file_path
        self.profile = profile
        self.nodes: List[Node] = []
        self.edges: List[Edge] = []

        # Scope stack: each entry is a dotted prefix like "module.ClassName"
        self._scope: List[str] = [file_stem]

        # Class scope stack: parallel to _scope but tracks only class FQNs
        self._class_stack: List[str] = []

        # Import table: local_name → fully_qualified_name
        self._imports: Dict[str, str] = {}

        # Names defined in this file (for call resolution)
        self._local_defs: Set[str] = set()
        # Python bodies can refer to definitions later in the module. Keep
        # conditional bindings as separate candidates in their lexical scope.
        self._bindings: dict[tuple[str, str], set[str]] = {}
        self._python_calls: list[tuple[tuple[str, ...], str]] = []
        self._class_scopes: set[str] = set()

    # ── public entry ────────────────────────────────────────────────────

    def visit(self, root: TSNode) -> Tuple[List[Node], List[Edge]]:
        self._walk(root)
        for scopes, target in self._python_calls:
            for resolved in self._python_targets(scopes, target):
                self.edges.append(Edge(scopes[-1], resolved, "CALLS"))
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

        p = self.profile
        if node.type in p.function_types:
            self._on_definition(node, "function")
        elif node.type in p.class_types:
            self._on_definition(node, "class")
        elif node.type in p.class_scope_types:
            self._on_class_scope(node)
        elif node.type in p.import_types:
            self._on_import(node)
        elif node.type in p.call_types:
            self._on_call(node)
        else:
            for child in node.children:
                self._walk(child)

    # ── definitions ─────────────────────────────────────────────────────

    def _on_definition(self, node: TSNode, kind: str) -> None:
        name = self.profile.get_name(node)
        if name is None:
            return
        parent_scope = self.profile.get_definition_scope(
            node, self.file_stem, self._scope[-1]
        )
        qual_id = f"{parent_scope}.{name}"
        self.nodes.append(Node(
            id=qual_id, type=kind, name=name, file=str(self.file_path),
        ))
        if self.profile.name == "python":
            self._bindings.setdefault((parent_scope, name), set()).add(qual_id)
            if kind == "class":
                self._class_scopes.add(qual_id)
        else:
            self._local_defs.add(name)
        self._scope.append(qual_id)
        if kind == "class":
            self._class_stack.append(qual_id)
        body = self.profile.get_body(node)
        if body:
            self._walk(body)
        self._scope.pop()
        if kind == "class":
            self._class_stack.pop()

    # ── class scope (impl blocks, etc.) ─────────────────────────────────

    def _on_class_scope(self, node: TSNode) -> None:
        """Push a class scope without creating a class node.

        Used for Rust impl_item, Go method sets, etc.
        """
        scope_name = self.profile.get_class_scope_name(node, self.file_stem)
        if scope_name is None:
            # Fallback: walk children normally
            for child in node.children:
                self._walk(child)
            return
        self._scope.append(scope_name)
        self._class_stack.append(scope_name)
        body = self.profile.get_body(node)
        if body:
            self._walk(body)
        self._class_stack.pop()
        self._scope.pop()

    # ── imports ─────────────────────────────────────────────────────────

    def _on_import(self, node: TSNode) -> None:
        for local_name, edge_target in self.profile.extract_imports(node):
            if self.profile.name == "python":
                if edge_target.startswith("."):
                    suffix = edge_target.lstrip(".")
                    level = len(edge_target) - len(suffix)
                    package = self.file_stem.split(".")[:-level]
                    if package:
                        edge_target = ".".join([*package, suffix])
                # Plain "import pkg.mod" binds pkg, while an alias binds the module.
                binding = edge_target
                if node.type == "import_statement" and "." in local_name:
                    local_name = binding = local_name.split(".", 1)[0]
                self._bindings.setdefault((self._scope[-1], local_name), set()).add(binding)
            else:
                self._imports[local_name] = edge_target
            self.edges.append(Edge(
                from_node=self._scope[-1],
                to_node=edge_target,
                type="IMPORTS",
            ))

    # ── calls ───────────────────────────────────────────────────────────

    def _on_call(self, node: TSNode) -> None:
        func_node = self.profile.get_call_function(node)
        if func_node is None:
            return
        target_text = self.profile.extract_call_target_text(func_node)
        if self.profile.name == "python":
            self._python_calls.append((tuple(self._scope), target_text))
        else:
            resolved = self._resolve_call_target(target_text)
            self.edges.append(Edge(self._scope[-1], resolved, "CALLS"))
        # Only walk arguments, not the function expression (avoid double-processing)
        args = self.profile.get_call_args(node)
        if args:
            self._walk(args)

    def _python_targets(self, scopes: tuple[str, ...], target: str) -> list[str]:
        root, dot, rest = target.partition(".")
        for scope in reversed(scopes):
            if scope in self._class_scopes and scope != scopes[-1]:
                if root in ("self", "cls") and dot:
                    return [f"{scope}.{rest}"]
                # A method does not inherit the class namespace as a closure.
                continue
            bindings = self._bindings.get((scope, root))
            if bindings:
                return [binding + dot + rest for binding in sorted(bindings)]
        return [f"external:{target}"]

    def _resolve_call_target(self, target_text: str) -> str:
        """Resolve a call target text using imports and local defs.

        Splits on both '.' and '::' separators. Checks if the root is an
        imported name, a locally-defined name, or an external reference.
        """
        # Normalize Rust-style path separators
        normalized = target_text.replace("::", ".")
        parts = normalized.split(".")
        root = parts[0]

        if root in self._imports:
            resolved_root = self._imports[root]
            if len(parts) > 1:
                return f"{resolved_root}.{'.'.join(parts[1:])}"
            return resolved_root

        # self.* / this.* calls → resolve to enclosing class FQN
        if root in ("self", "this") and self._class_stack:
            class_fqn = self._class_stack[-1]
            if len(parts) > 1:
                return f"{class_fqn}.{'.'.join(parts[1:])}"
            return class_fqn

        if root in self._local_defs:
            return f"{self.file_stem}.{normalized}"
        return f"external:{normalized}"


# ── public API ──────────────────────────────────────────────────────────────


class ASTParser:
    """Parse a directory of source files into Node and Edge lists.

    Supports multiple languages via LanguageProfile. Pass a profile name
    (e.g. ``"python"``, ``"javascript"``) or a ``LanguageProfile`` instance.
    """

    def __init__(self, language: str | LanguageProfile = "python"):
        if isinstance(language, LanguageProfile):
            self.profile = language
        elif language in PROFILES:
            self.profile = PROFILES[language]
        else:
            raise ValueError(
                f"Unknown language: {language}. "
                f"Available: {', '.join(PROFILES)}"
            )
        self._parser: Optional[Parser] = None

    def _get_parser(self) -> Parser:
        if self._parser is None:
            lang = self.profile.load_language()
            self._parser = Parser(language=lang)
        return self._parser

    def source_files(self, root_path: Path) -> list[Path]:
        """Enumerate the same inputs for full and incremental scans."""
        files = set()
        for ext in self.profile.extensions:
            for fpath in root_path.rglob(f"*{ext}"):
                if fpath.is_file() and not _is_excluded(fpath, root_path):
                    files.add(fpath)
        return sorted(files)

    def parse_directory(self, root_path: Path) -> Tuple[List[Node], List[Edge]]:
        """Walk *root_path* recursively and parse matching source files."""
        all_nodes: List[Node] = []
        all_edges: List[Edge] = []
        files = self.source_files(root_path)
        logger.info("Scanning %d %s files in %s",
                     len(files), self.profile.name, root_path)

        for fpath in files:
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
        """Parse a single source file, return its nodes and edges."""
        if root_path is None:
            root_path = file_path.parent
        stem = _file_stem(file_path, root_path)
        rel_path = file_path.resolve().relative_to(root_path.resolve())

        text_bytes = file_path.read_bytes()
        if len(text_bytes.strip()) == 0:
            return [], []

        parser = self._get_parser()
        tree = parser.parse(text_bytes)

        visitor = _Visitor(stem, rel_path, self.profile)
        return visitor.visit(tree.root_node)

    @staticmethod
    def detect_language(file_path: Path) -> Optional[str]:
        """Detect the language profile name from a file extension."""
        ext = file_path.suffix
        return EXTENSION_MAP.get(ext)

    @classmethod
    def auto(cls, root_path: Path) -> Dict[str, "ASTParser"]:
        """Create parsers for each language detected in *root_path*.

        Returns a dict mapping language name → parser.
        """
        parsers: Dict[str, ASTParser] = {}
        seen_exts: Set[str] = set()
        for ext, lang_name in EXTENSION_MAP.items():
            if ext in seen_exts:
                continue
            # Check if any files with this extension exist (excluding non-source dirs)
            found = False
            for fpath in root_path.rglob(f"*{ext}"):
                if not _is_excluded(fpath, root_path):
                    found = True
                    break
            if found:
                seen_exts.add(ext)
                if lang_name not in parsers:
                    parsers[lang_name] = cls(language=lang_name)
        return parsers
