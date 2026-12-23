"""Conservative, bidirectional matching at Python definition boundaries."""

import ast
from copy import copy
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import cached_property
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
    aliases: frozenset[str] = frozenset()

    @cached_property
    def body(self):
        return _body(self.definition.node)

    @cached_property
    def local_anchors(self):
        return _anchors(_local_nodes(self.definition.node))

    @cached_property
    def boundary_clues(self) -> set[str]:
        """Substantial outer statements only. Never sufficient to link two names."""
        if len(self.definition.syntax) > 60_000:
            return set()
        return {
            ast.dump(stmt) for stmt in self.definition.node.body
            if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.Return))
            and sum(1 for _ in ast.walk(stmt)) >= 7
        }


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


@dataclass(frozen=True)
class Match:
    lineage: str
    similarity: float | None = None
    evidence: str | None = None


def _without_docstring(node):
    # Strip only the declaration's own leading docstring, never nested code or literals.
    if ast.get_docstring(node, clean=False) is None:
        return node
    result = copy(node)
    result.body = node.body[1:]
    return result


def _anchors(nodes):
    return {ast.dump(n) for n in nodes
            if isinstance(n, (ast.Assign, ast.Return, ast.Call, ast.Compare, ast.BinOp))
            and sum(1 for _ in ast.walk(n)) >= 5}


def _body(node):
    statements = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    text = ast.unparse(ast.Module(body=statements, type_ignores=[]))
    tokens = [t.string for t in tokenize.generate_tokens(StringIO(text).readline)
              if t.type in (tokenize.NAME, tokenize.NUMBER, tokenize.STRING, tokenize.OP)]
    # Require actual shared structure in addition to a high token overlap.
    return tokens, _anchors(n for stmt in statements for n in ast.walk(stmt))


def _without_annotations(node):
    """Erase only this signature's annotations. Never visit defaults or nested code."""
    def bare(arg):
        if arg is None or arg.annotation is None:
            return arg
        result = copy(arg)
        result.annotation = None
        return result

    result = copy(node)
    result.returns = None
    args = result.args = copy(node.args)
    args.posonlyargs = [bare(a) for a in args.posonlyargs]
    args.args = [bare(a) for a in args.args]
    args.kwonlyargs = [bare(a) for a in args.kwonlyargs]
    args.vararg = bare(args.vararg)
    args.kwarg = bare(args.kwarg)
    return ast.dump(result)


def _overlap(old, new, minimum):
    if max(len(old.definition.syntax), len(new.definition.syntax)) > 60_000:
        return None
    b, right_anchors = new.body
    if not right_anchors or not 18 <= len(b) <= 1500:
        return None
    a, left_anchors = old.body
    if not 18 <= len(a) <= 1500 or left_anchors.isdisjoint(right_anchors):
        return None
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    if matcher.quick_ratio() < minimum:
        return None
    score = matcher.ratio()
    return round(score, 4) if score >= minimum else None


def _edited_move(old, new):
    if old.path == new.path or old.key != new.key:
        return None
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right) or ast.dump(left.args) != ast.dump(right.args):
        return None
    if [ast.dump(d) for d in left.decorator_list] != [ast.dump(d) for d in right.decorator_list]:
        return None
    return _overlap(old, new, 0.84)


def _local_nodes(fn):
    pending = list(fn.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))


def _guards(fn):
    return {ast.dump(n.test) for n in _local_nodes(fn) if isinstance(n, ast.If)
            and isinstance(n.test, (ast.Compare, ast.BoolOp, ast.Call))}


def _returned_imports(fn, *, wrapper):
    # Only count calls producing the return value. Incidental imports such
    # as a shared logger say little about the identity of the function.
    nodes = list(_local_nodes(fn))
    if wrapper:
        returned = {n.value.id for n in nodes if isinstance(n, ast.Return) and isinstance(n.value, ast.Name)}
        bodies = [n for n in fn.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name in returned]
        if len(bodies) != 1:
            return set()
        scope = bodies[0]
    else:
        scope = fn
    calls = set()
    for n in _local_nodes(scope):
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Call):
            callee = n.value.func
            while isinstance(callee, ast.Call):
                callee = callee.func
            if isinstance(callee, ast.Name):
                calls.add(callee.id)
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            calls.discard(n.id)
        elif isinstance(n, ast.arg):
            calls.discard(n.arg)
    return {(n.level, n.module, alias.name) for n in nodes if isinstance(n, ast.ImportFrom)
            for alias in n.names if (alias.asname or alias.name) in calls}


def _failure_blocks(fn):
    return {ast.dump(block) for stmt in fn.body
            for block in (stmt.handlers if isinstance(stmt, ast.Try) else [stmt])
            if isinstance(block, (ast.If, ast.ExceptHandler)) and not getattr(block, "orelse", [])
            and len(block.body) == 1 and isinstance(block.body[0], ast.Raise)
            and isinstance(block.body[0].exc, ast.Call) and block.body[0].exc.args}


def _extraction(left, right, path, added):
    before, after = _guards(left), _guards(right)
    if len(before & after) < 3 or len(before - after) < 2:
        return None
    returned = {n.value.func.id for n in _local_nodes(right) if isinstance(n, ast.Return)
                and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)}
    prior = {n.id for n in _local_nodes(left) if isinstance(n, ast.Name)}
    bound = {n.arg for n in ast.walk(right.args) if isinstance(n, ast.arg)}
    for n in _local_nodes(right):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            bound.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
            bound.add(n.name)
        elif isinstance(n, ast.alias):
            bound.add(n.asname or n.name.split(".")[0])
    helpers = returned - prior - bound
    evidence = []
    for candidate in added:
        name, role = candidate.key
        if (candidate.path != path or role or name not in helpers or name == right.name
                or len(candidate.definition.syntax) > 60_000):
            continue
        transferred = (before - after) & _guards(candidate.definition.node)
        if len(transferred) >= 2:
            evidence.append((len(transferred), name))
    if evidence:
        count, helper = max(evidence)
        return f"{len(before & after)} retained conditions and {count} conditions in newly called helper {helper}."
    return None


def _refactor(old, new, added):
    """Two narrow structural cases. Neither grants verified history."""
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right) or max(len(old.definition.syntax), len(new.definition.syntax)) > 60_000:
        return None
    if (ast.dump(left.args) != ast.dump(right.args)
            or [ast.dump(d) for d in left.decorator_list] != [ast.dump(d) for d in right.decorator_list]
            or (left.returns and ast.dump(left.returns)) != (right.returns and ast.dump(right.returns))):
        return None
    if old.path == new.path and left.name != right.name:
        blocks = _failure_blocks(left) & _failure_blocks(right)
        if len(blocks) >= 2 and _returned_imports(left, wrapper=True) & _returned_imports(right, wrapper=False):
            return Match("inferred_refactor", evidence=f"{len(blocks)} unchanged error branches "
                         "and the same imported call returned through a wrapper and then directly.")
    elif old.path != new.path and old.key == new.key and "." not in new.key[0]:
        reason = _extraction(left, right, new.path, added)
        if reason:
            return Match("inferred_refactor", evidence=reason)
    return None


def _match(old: Candidate, new: Candidate, added) -> Match | None:
    if old.key[1] != new.key[1]:
        return None
    if old.definition.syntax == new.definition.syntax:
        return Match("exact_move") if old.path != new.path else None
    left, right = old.definition.node, new.definition.node
    if left.name == right.name:
        # The full syntax comparison above already ruled out an exact move.
        if (old.path != new.path and old.key == new.key and _substantive(right)
                and _without_annotations(left) == _without_annotations(right)):
            return Match("inferred_annotation_move", evidence=(
                "Only signature annotations changed. Check runtime annotation use."
            ))
        score = _edited_move(old, new)
        if score is not None:
            return Match("inferred_move", score)
        return _refactor(old, new, added) if old.key == new.key else None
    if old.key[0].rpartition(".")[0] != new.key[0].rpartition(".")[0] or not _substantive(right):
        return None
    renamed = with_name(old.definition, right.name)
    if renamed.syntax == new.definition.syntax:
        return Match("exact_rename")
    if ast.get_docstring(left, clean=False) != ast.get_docstring(right, clean=False):
        if ast.dump(_without_docstring(renamed.node)) == ast.dump(_without_docstring(right)):
            return Match("inferred_rename")
    return _refactor(old, new, added) if old.path == new.path else None


def _unresolved(old: Candidate, new: Candidate) -> bool:
    """Weak evidence can qualify coverage, but must never extend the chain."""
    if old.key == new.key:
        return True
    if old.key[1] != new.key[1]:
        return False
    same_scope = old.key[0].rpartition(".")[0] == new.key[0].rpartition(".")[0]
    same_file = old.path == new.path
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right) or (not same_scope and (same_file or left.name != right.name)):
        return False
    if same_file and right.name in old.aliases and with_name(old.definition, right.name).syntax == new.definition.syntax:
        return True
    # A stub or constant result with the same parameters alone is too weak
    # to question an otherwise independent addition.
    if not _substantive(left) or not _substantive(right):
        return False
    if same_file and (ast.dump(left.args) == ast.dump(right.args)
                      or not new.boundary_clues.isdisjoint(old.boundary_clues)):
        return True
    similar_name = left.name.replace("_", "") == right.name.replace("_", "")
    if _overlap(old, new, 0.65 if similar_name else 0.75) is None:
        return False
    # Shared nested helpers alone say little when even the spelling changed.
    return similar_name or not old.local_anchors.isdisjoint(new.local_anchors)


def predecessor(removed, added, target):
    """Return a source, the matching evidence and any unresolved boundary."""
    sources = []
    for old in removed:
        match = _match(old, target, added)
        if match is not None:
            sources.append((old, match))
    if not sources:
        if any(_unresolved(old, target) for old in removed):
            return None, None, "Possible predecessor removed in the same commit. Check the parent diff."
        return None, None, None
    if len(sources) != 1:
        return None, None, "Multiple possible predecessors."
    source, match = sources[0]
    for other in added:
        if other is target:
            continue
        if _match(source, other, added) is not None:
            return None, None, "Multiple possible destinations."
    return source, match, None
