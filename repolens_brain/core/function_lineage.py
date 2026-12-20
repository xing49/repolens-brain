"""Conservative, bidirectional matching at Python definition boundaries."""

import ast
from copy import copy
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from io import StringIO
import tokenize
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


def _body(node):
    statements = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    text = ast.unparse(ast.Module(body=statements, type_ignores=[]))
    tokens = [t.string for t in tokenize.generate_tokens(StringIO(text).readline)
              if t.type in (tokenize.NAME, tokenize.NUMBER, tokenize.STRING, tokenize.OP)]
    # Require actual shared structure in addition to a high token overlap.
    anchors = {ast.dump(n) for stmt in statements for n in ast.walk(stmt)
               if isinstance(n, (ast.Assign, ast.Return, ast.Call, ast.Compare, ast.BinOp))
               and sum(1 for _ in ast.walk(n)) >= 5}
    return tokens, anchors


def _edited_move(old, new):
    if old.path == new.path or old.key != new.key:
        return None
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right) or ast.dump(left.args) != ast.dump(right.args):
        return None
    if [ast.dump(d) for d in left.decorator_list] != [ast.dump(d) for d in right.decorator_list]:
        return None
    if max(len(old.definition.syntax), len(new.definition.syntax)) > 60_000:
        return None
    a, left_anchors = _body(left)
    b, right_anchors = _body(right)
    if not (18 <= min(len(a), len(b)) and max(len(a), len(b)) <= 1500 and left_anchors & right_anchors):
        return None
    score = SequenceMatcher(None, a, b, autojunk=False).ratio()
    return round(score, 4) if score >= 0.84 else None


def _score(old, new):
    return (True, None) if _exact(old, new) else (False, _edited_move(old, new))


def _unresolved(old: Candidate, new: Candidate) -> bool:
    """Weak evidence can qualify coverage, but must never extend the chain."""
    if old.key == new.key:
        return True
    if old.path != new.path or old.key[1] != new.key[1]:
        return False
    if old.key[0].rpartition(".")[0] != new.key[0].rpartition(".")[0]:
        return False
    left, right = old.definition.node, new.definition.node
    return type(left) is type(right) and ast.dump(left.args) == ast.dump(right.args)


def predecessor(removed, added, target):
    """Return a source, an optional inference score and any unresolved boundary."""
    sources = []
    for old in removed:
        exact, score = _score(old, target)
        if exact or score is not None:
            sources.append((old, score))
    if not sources:
        if any(_unresolved(old, target) for old in removed):
            return None, None, "Possible predecessor removed in the same commit. Check the parent diff."
        return None, None, None
    if len(sources) != 1:
        return None, None, "Multiple possible predecessors."
    source, score = sources[0]
    for other in added:
        if other is target:
            continue
        exact, alternative = _score(source, other)
        if exact or alternative is not None:
            return None, None, "Multiple possible destinations."
    return source, score, None
