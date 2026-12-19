"""Conservative, bidirectional matching at Python definition boundaries."""

import ast
from copy import copy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from repolens_brain.core.history_evidence import Definition


@dataclass(frozen=True)
class Candidate:
    path: str
    key: tuple[str, str | None]
    definition: "Definition"


def with_name(definition: "Definition", name: str) -> "Definition":
    """Change only the declaration and the matching property decorator on a copy."""
    original = definition.node
    if original.name == name:
        return definition
    node = copy(original)
    node.name = name
    node.decorator_list = list(original.decorator_list)
    for i, decorator in enumerate(node.decorator_list):
        if (isinstance(decorator, ast.Attribute) and decorator.attr in ("setter", "deleter")
                and isinstance(decorator.value, ast.Name) and decorator.value.id == original.name):
            updated = copy(decorator)
            updated.value = ast.Name(id=name, ctx=ast.Load())
            node.decorator_list[i] = updated
    return replace(definition, syntax=ast.dump(node), node=node)


def _substantive(node):
    body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    if not body:
        return False
    if len(body) == 1:
        stmt = body[0]
        if isinstance(stmt, (ast.Pass, ast.Raise)):
            return False
        if isinstance(stmt, (ast.Return, ast.Expr)) and (
                stmt.value is None or isinstance(stmt.value, ast.Constant)):
            return False
    return True


def _exact(old: Candidate, new: Candidate) -> bool:
    if old.key[1] != new.key[1]:
        return False
    if old.definition.syntax == new.definition.syntax:
        return old.path != new.path
    if old.definition.node.name == new.definition.node.name:
        return False
    if old.key[0].rpartition(".")[0] != new.key[0].rpartition(".")[0]:
        return False
    return (_substantive(new.definition.node)
            and with_name(old.definition, new.definition.node.name).syntax == new.definition.syntax)


def predecessor(removed, added, target):
    sources = [old for old in removed if _exact(old, target)]
    if not sources:
        return None, None
    if len(sources) != 1 or sum(_exact(sources[0], new) for new in added) != 1:
        return None, "Multiple possible predecessors or destinations."
    return sources[0], None
