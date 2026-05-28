"""Language profiles for multi-language AST parsing.

Each profile encapsulates the node type names and extraction logic for a
single language's tree-sitter grammar, allowing the ASTParser visitor to
remain language-agnostic.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from tree_sitter import Language, Node as TSNode

logger = logging.getLogger(__name__)


@dataclass
class LanguageProfile:
    """Defines how to parse a specific programming language.

    Each profile encapsulates the node type names and extraction logic
    for a single language's tree-sitter grammar.
    """

    name: str
    extensions: List[str]
    grammar_package: str

    # Node type sets for identification during tree walk
    function_types: Set[str] = field(default_factory=set)
    class_types: Set[str] = field(default_factory=set)
    import_types: Set[str] = field(default_factory=set)
    call_types: Set[str] = field(default_factory=set)

    # Node types that push a class scope *without* creating a class node.
    # Used for impl blocks (Rust), extension methods, etc.
    class_scope_types: Set[str] = field(default_factory=set)

    # Field names used to extract name/body from definitions
    name_field: str = "name"
    body_field: str = "body"

    # Language loader — set per-profile below
    _loader: Optional[Callable[[], "Language"]] = field(default=None, repr=False)

    def load_language(self) -> "Language":
        """Load and return the tree-sitter Language object."""
        if self._loader is None:
            raise RuntimeError(f"No language loader configured for {self.name}")
        return self._loader()

    # ── Name / Body extraction ────────────────────────────────────────

    def get_name_node(self, node: "TSNode") -> Optional["TSNode"]:
        return node.child_by_field_name(self.name_field)

    def get_name(self, node: "TSNode") -> Optional[str]:
        n = self.get_name_node(node)
        return n.text.decode("utf-8") if n else None

    def get_body(self, node: "TSNode") -> Optional["TSNode"]:
        return node.child_by_field_name(self.body_field)

    # ── Scoping ───────────────────────────────────────────────────────

    def get_definition_scope(
        self, node: "TSNode", file_stem: str, current_scope: str
    ) -> str:
        """Return the parent FQN for a definition node.

        Override for languages where definitions are scoped to a receiver
        type rather than the lexical parent (e.g. Go methods).
        """
        return current_scope

    def get_class_scope_name(
        self, node: "TSNode", file_stem: str
    ) -> Optional[str]:
        """Extract the class FQN from a class_scope_types node.

        Used for impl blocks (Rust), extension methods, etc. — nodes that
        push a class scope without creating a class node themselves.
        """
        return None

    # ── Import extraction ─────────────────────────────────────────────

    def extract_imports(self, node: "TSNode") -> List[Tuple[str, str]]:
        """Extract (local_name, edge_target) pairs from an import node.

        Each pair maps a name available in local scope to the fully-qualified
        name used as the edge target.
        """
        return []

    # ── Call extraction ───────────────────────────────────────────────

    def get_call_function(self, call_node: "TSNode") -> Optional["TSNode"]:
        """Get the function expression node of a call."""
        return call_node.child_by_field_name("function")

    def get_call_args(self, call_node: "TSNode") -> Optional["TSNode"]:
        """Get the arguments node of a call."""
        return call_node.child_by_field_name("arguments")

    def extract_call_target_text(self, func_node: "TSNode") -> str:
        """Get the text representation of a call's function expression."""
        return func_node.text.decode("utf-8")


# ═══════════════════════════════════════════════════════════════════════════════
# Language loaders (lazy imports so missing grammars don't block other languages)
# ═══════════════════════════════════════════════════════════════════════════════


def _load_python():
    import tree_sitter_python as tsp
    from tree_sitter import Language
    return Language(tsp.language())


def _load_javascript():
    import tree_sitter_javascript as tsj
    from tree_sitter import Language
    return Language(tsj.language())


def _load_typescript():
    import tree_sitter_typescript as tst
    from tree_sitter import Language
    return Language(tst.language_typescript())


def _load_tsx():
    import tree_sitter_typescript as tst
    from tree_sitter import Language
    return Language(tst.language_tsx())


def _load_go():
    import tree_sitter_go as tsg
    from tree_sitter import Language
    return Language(tsg.language())


def _load_c():
    import tree_sitter_c as tsc
    from tree_sitter import Language
    return Language(tsc.language())


def _load_cpp():
    import tree_sitter_cpp as tscpp
    from tree_sitter import Language
    return Language(tscpp.language())


def _load_rust():
    import tree_sitter_rust as tsr
    from tree_sitter import Language
    return Language(tsr.language())


# ═══════════════════════════════════════════════════════════════════════════════
# Python
# ═══════════════════════════════════════════════════════════════════════════════


def _py_extract_imports(node) -> List[Tuple[str, str]]:
    """Extract imports from Python import_statement / import_from_statement."""
    entries: List[Tuple[str, str]] = []

    def _named_children(n):
        return [c for c in n.children if c.is_named]

    if node.type == "import_statement":
        for child in _named_children(node):
            if child.type == "dotted_name":
                mod = child.text.decode("utf-8")
                entries.append((mod, mod))
            elif child.type == "aliased_import":
                parts = _named_children(child)
                if parts:
                    mod = parts[0].text.decode("utf-8")
                    alias = parts[-1].text.decode("utf-8") if len(parts) >= 2 else mod
                    entries.append((alias, mod))

    elif node.type == "import_from_statement":
        module_name = ""
        for child in _named_children(node):
            if child.type == "dotted_name" and not module_name:
                module_name = child.text.decode("utf-8")
                break

        for child in _named_children(node):
            if child.type == "dotted_name":
                name = child.text.decode("utf-8")
                # Skip the module name (first dotted_name)
                if name == module_name:
                    continue
                entries.append((name, f"{module_name}.{name}"))
            elif child.type == "aliased_import":
                parts = _named_children(child)
                if parts:
                    name = parts[0].text.decode("utf-8")
                    alias = parts[-1].text.decode("utf-8") if len(parts) >= 2 else name
                    entries.append((alias, f"{module_name}.{name}"))

    return entries


PYTHON = LanguageProfile(
    name="python",
    extensions=[".py"],
    grammar_package="tree-sitter-python",
    function_types={"function_definition"},
    class_types={"class_definition"},
    import_types={"import_statement", "import_from_statement"},
    call_types={"call"},
    _loader=_load_python,
)
PYTHON.extract_imports = _py_extract_imports


# ═══════════════════════════════════════════════════════════════════════════════
# JavaScript
# ═══════════════════════════════════════════════════════════════════════════════


def _js_extract_imports(node) -> List[Tuple[str, str]]:
    """Extract imports from JS import_statement."""
    entries: List[Tuple[str, str]] = []
    source = ""
    for child in node.children:
        if child.type == "string" and child.is_named:
            source = child.text.decode("utf-8").strip("'\"")
            break

    if not source:
        return entries

    for child in node.children:
        if child.type == "import_clause":
            for item in child.children:
                if not item.is_named:
                    continue
                if item.type == "namespace_import":
                    # import * as foo from 'bar'
                    alias_node = item.child_by_field_name("alias")
                    if alias_node:
                        alias = alias_node.text.decode("utf-8")
                        entries.append((alias, source))
                elif item.type == "named_imports":
                    for spec in item.children:
                        if spec.type == "import_specifier":
                            name_node = spec.child_by_field_name("name")
                            alias_node = spec.child_by_field_name("alias")
                            name = name_node.text.decode("utf-8") if name_node else None
                            alias = alias_node.text.decode("utf-8") if alias_node else name
                            if name and alias:
                                entries.append((alias, f"{source}.{name}"))
                elif item.type == "identifier":
                    # import foo from 'bar' (default import)
                    name = item.text.decode("utf-8")
                    entries.append((name, f"{source}.default"))
    return entries


def _js_extract_call_target(func_node) -> str:
    """Extract call target text for JS call_expression."""
    return func_node.text.decode("utf-8")


JAVASCRIPT = LanguageProfile(
    name="javascript",
    extensions=[".js", ".jsx", ".mjs", ".cjs"],
    grammar_package="tree-sitter-javascript",
    function_types={
        "function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
        "generator_function_declaration",
    },
    class_types={"class_declaration", "class_expression"},
    import_types={"import_statement"},
    call_types={"call_expression"},
    _loader=_load_javascript,
)
JAVASCRIPT.extract_imports = _js_extract_imports
JAVASCRIPT.extract_call_target_text = _js_extract_call_target


# ═══════════════════════════════════════════════════════════════════════════════
# TypeScript
# ═══════════════════════════════════════════════════════════════════════════════

TYPESCRIPT = LanguageProfile(
    name="typescript",
    extensions=[".ts", ".mts", ".cts"],
    grammar_package="tree-sitter-typescript",
    function_types={
        "function_declaration",
        "function_expression",
        "arrow_function",
        "method_definition",
        "generator_function_declaration",
    },
    class_types={"class_declaration", "class_expression", "abstract_class_declaration"},
    import_types={"import_statement"},
    call_types={"call_expression"},
    _loader=_load_typescript,
)
TYPESCRIPT.extract_imports = _js_extract_imports
TYPESCRIPT.extract_call_target_text = _js_extract_call_target

# TSX — same as TypeScript but for .tsx files
TSX = LanguageProfile(
    name="tsx",
    extensions=[".tsx"],
    grammar_package="tree-sitter-typescript",
    function_types=TYPESCRIPT.function_types,
    class_types=TYPESCRIPT.class_types,
    import_types=TYPESCRIPT.import_types,
    call_types=TYPESCRIPT.call_types,
    _loader=_load_tsx,
)
TSX.extract_imports = _js_extract_imports
TSX.extract_call_target_text = _js_extract_call_target


# ═══════════════════════════════════════════════════════════════════════════════
# Go
# ═══════════════════════════════════════════════════════════════════════════════


def _go_extract_imports(node) -> List[Tuple[str, str]]:
    """Extract imports from Go import_declaration."""
    entries: List[Tuple[str, str]] = []

    def _extract_spec(spec) -> Optional[Tuple[str, str]]:
        if spec.type != "import_spec":
            return None
        # Find the path string (interpreted_string_literal or raw_string_literal)
        path = ""
        for c in spec.children:
            if c.type in ("interpreted_string_literal", "raw_string_literal"):
                path = c.text.decode("utf-8").strip("'\"")
                break
        if not path:
            return None
        # Derive package name from last path segment
        pkg = path.rsplit("/", 1)[-1]
        alias_node = spec.child_by_field_name("alias")
        if alias_node:
            alias = alias_node.text.decode("utf-8")
        else:
            alias = pkg
        return (alias, pkg)

    # Direct import_spec children (single import)
    for child in node.children:
        if child.type == "import_spec":
            entry = _extract_spec(child)
            if entry:
                entries.append(entry)
        elif child.type == "import_spec_list":
            for spec in child.children:
                entry = _extract_spec(spec)
                if entry:
                    entries.append(entry)
    return entries


def _go_get_name(node) -> Optional[str]:
    """Extract name from Go definitions.

    type_declaration stores the name in a type_spec child:
      type_declaration → type_spec(name: type_identifier)
    """
    if node.type == "type_declaration":
        for child in node.children:
            if child.type == "type_spec" and child.is_named:
                name_node = child.child_by_field_name("name")
                if name_node:
                    return name_node.text.decode("utf-8")
        return None
    # function_declaration, method_declaration: standard name field
    name_node = node.child_by_field_name("name")
    return name_node.text.decode("utf-8") if name_node else None


def _go_get_definition_scope(node, file_stem: str, current_scope: str) -> str:
    """Scope Go method_declaration to its receiver type.

    method_declaration
      receiver: parameter_list       ← field name "receiver"
        parameter_declaration
          pointer_type → type_identifier "Calculator"
    """
    if node.type != "method_declaration":
        return current_scope
    receiver = node.child_by_field_name("receiver")
    if receiver:
        for child in receiver.children:
            if child.type == "parameter_declaration" and child.is_named:
                for inner in child.children:
                    if inner.type == "type_identifier" and inner.is_named:
                        rtype = inner.text.decode("utf-8")
                        return f"{file_stem}.{rtype}"
                    elif inner.type == "pointer_type":
                        for pchild in inner.children:
                            if pchild.type == "type_identifier" and pchild.is_named:
                                rtype = pchild.text.decode("utf-8")
                                return f"{file_stem}.{rtype}"
    return current_scope


GO = LanguageProfile(
    name="go",
    extensions=[".go"],
    grammar_package="tree-sitter-go",
    function_types={"function_declaration", "method_declaration"},
    class_types={"type_declaration"},
    import_types={"import_declaration"},
    call_types={"call_expression"},
    _loader=_load_go,
)
GO.get_name = _go_get_name
GO.get_definition_scope = _go_get_definition_scope
GO.extract_imports = _go_extract_imports


# ═══════════════════════════════════════════════════════════════════════════════
# C
# ═══════════════════════════════════════════════════════════════════════════════


def _c_get_name(node) -> Optional[str]:
    """Extract the name from a C function_definition or struct_specifier.

    C function_definition stores the name nested inside the declarator:
      function_definition → declarator(field) → declarator(field) → identifier
    """
    if node.type == "function_definition":
        decl = node.child_by_field_name("declarator")
        if decl:
            ident = decl.child_by_field_name("declarator")
            if ident:
                return ident.text.decode("utf-8")
        return None
    if node.type == "struct_specifier":
        name_node = node.child_by_field_name("name")
        if name_node:
            return name_node.text.decode("utf-8")
        return None
    # Fallback: use standard name field
    name_node = node.child_by_field_name("name")
    return name_node.text.decode("utf-8") if name_node else None


def _c_extract_imports(node) -> List[Tuple[str, str]]:
    """Extract #include directives from C/C++ preproc_include."""
    entries: List[Tuple[str, str]] = []
    for child in node.children:
        if child.type == "system_lib_string":
            path = child.text.decode("utf-8").strip("<>")
            entries.append((path, path))
        elif child.type == "string_literal":
            path = child.text.decode("utf-8").strip('"')
            entries.append((path, path))
    return entries


# C function_definition uses 'declarator' field for the declarator and 'body' for the body.
# struct_specifier uses 'name' for the type_identifier and 'body' for field_declaration_list.
# Both work with get_body() since they share the 'body' field name.
C = LanguageProfile(
    name="c",
    extensions=[".c", ".h"],
    grammar_package="tree-sitter-c",
    function_types={"function_definition"},
    class_types={"struct_specifier"},
    import_types={"preproc_include"},
    call_types={"call_expression"},
    _loader=_load_c,
)
C.get_name = _c_get_name
C.extract_imports = _c_extract_imports


# ═══════════════════════════════════════════════════════════════════════════════
# C++
# ═══════════════════════════════════════════════════════════════════════════════

CPP = LanguageProfile(
    name="cpp",
    extensions=[".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"],
    grammar_package="tree-sitter-cpp",
    function_types={"function_definition"},
    class_types={"class_specifier", "struct_specifier"},
    import_types={"preproc_include"},
    call_types={"call_expression"},
    _loader=_load_cpp,
)
CPP.get_name = _c_get_name  # same declarator-based extraction
CPP.extract_imports = _c_extract_imports


# ═══════════════════════════════════════════════════════════════════════════════
# Rust
# ═══════════════════════════════════════════════════════════════════════════════


def _rust_extract_imports(node) -> List[Tuple[str, str]]:
    """Extract imports from Rust use_declaration.

    Handles:
      use foo::bar;              → [("bar", "foo::bar")]
      use foo::bar::Baz;         → [("Baz", "foo::bar::Baz")]
      use foo::{Bar, Baz};       → [("Bar", "foo::Bar"), ("Baz", "foo::Baz")]
      use foo::bar as b;         → [("b", "foo::bar")]
    """
    entries: List[Tuple[str, str]] = []
    text = node.text.decode("utf-8")
    # Strip 'use ' prefix
    inner = text[4:].strip().rstrip(";")

    # Handle grouped imports: foo::{Bar, Baz}
    if "::{" in inner:
        prefix, _, rest = inner.partition("::{")
        rest = rest.rstrip("}")
        for name in rest.split(","):
            name = name.strip()
            if " as " in name:
                orig, _, alias = name.partition(" as ")
                entries.append((alias.strip(), f"{prefix}::{orig.strip()}"))
            else:
                entries.append((name, f"{prefix}::{name}"))
        return entries

    # Handle simple: foo::bar::Baz or foo::bar as b
    parts = inner.split("::")
    if " as " in parts[-1]:
        last, _, alias = parts[-1].partition(" as ")
        parts[-1] = last.strip()
        entries.append((alias.strip(), "::".join(parts)))
    else:
        entries.append((parts[-1], inner))

    return entries


def _rust_get_class_scope_name(node, file_stem: str) -> Optional[str]:
    """Extract the type name from a Rust impl_item.

    impl_item
      type: type_identifier "Calculator"
      body: declaration_list
    """
    type_node = node.child_by_field_name("type")
    if type_node:
        return f"{file_stem}.{type_node.text.decode('utf-8')}"
    return None


RUST = LanguageProfile(
    name="rust",
    extensions=[".rs"],
    grammar_package="tree-sitter-rust",
    function_types={"function_item"},
    class_types={"struct_item", "enum_item", "trait_item"},
    import_types={"use_declaration"},
    call_types={"call_expression"},
    class_scope_types={"impl_item"},
    name_field="name",
    body_field="body",
    _loader=_load_rust,
)
RUST.extract_imports = _rust_extract_imports
RUST.get_class_scope_name = _rust_get_class_scope_name


# ═══════════════════════════════════════════════════════════════════════════════
# Registry
# ═══════════════════════════════════════════════════════════════════════════════

PROFILES: Dict[str, LanguageProfile] = {
    "python": PYTHON,
    "javascript": JAVASCRIPT,
    "js": JAVASCRIPT,
    "typescript": TYPESCRIPT,
    "ts": TYPESCRIPT,
    "tsx": TSX,
    "go": GO,
    "c": C,
    "cpp": CPP,
    "c++": CPP,
    "rust": RUST,
}

# Auto-detection: map file extension → profile
EXTENSION_MAP: Dict[str, str] = {}
for _name, _prof in PROFILES.items():
    for _ext in _prof.extensions:
        EXTENSION_MAP[_ext] = _prof.name
