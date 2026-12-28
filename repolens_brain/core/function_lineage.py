"""Conservative, bidirectional matching at Python definition boundaries."""

import ast
from copy import copy, deepcopy
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import cached_property
from io import StringIO
import tokenize
from typing import TYPE_CHECKING

from repolens_brain.core.conversion_edits import assignment as prior_assignment
from repolens_brain.core.conversion_edits import shape as edited_shape, witness as edited_caller
from repolens_brain.core.method_lineage import method_caller, method_shape
from repolens_brain.core.receiver_conversion import conversion, witness as conversion_caller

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
    caller: str | None = None
    imported: bool = False

    @property
    def score(self):
        """Points measure supporting checks within a rule, not a probability."""
        if self.lineage == "inferred_class_move":
            parts = {"class_header": 2, "members": 4, "import": int(self.imported)}
            return {"points": sum(parts.values()), "possible": 7, "components": parts}
        edited = self.lineage in ("inferred_move", "inferred_refactor", "inferred_move_rename")
        uses_calls = self.lineage in ("inferred_move_rename", "inferred_method_move", "inferred_receiver_change")
        parts = {
            "structure": 3 if edited else 4,
            "parameters": 1 if self.lineage == "inferred_annotation_move" else 2,
            "caller": 3 if self.caller else 0,
            "import": int(self.imported),
        }
        return {"points": sum(parts.values()), "possible": 6 + 3 * uses_calls + parts["import"],
                "components": parts}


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
        # An identical method under another owner still has a different receiver.
        return Match("exact_move") if old.path != new.path and old.key == new.key else None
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


def _references(tree, name, binding=None):
    """Reject shadowing anywhere in the module, even in unrelated scopes."""
    references = []
    for node in ast.walk(tree):
        if node is binding:
            continue
        if isinstance(node, ast.alias):
            if node.name == "*" or (node.asname or node.name.split(".")[0]) == name:
                return None
        elif isinstance(node, ast.Name) and node.id == name:
            if not isinstance(node.ctx, ast.Load):
                return None
            references.append(node)
        elif (getattr(node, "name", None) == name or getattr(node, "arg", None) == name
              or getattr(node, "rest", None) == name):
            return None
    return references


def direct_definition(tree, node):
    return node in tree.body and _references(tree, node.name, node) is not None


def _visible_caller(tree, node):
    return node in tree.body or any(isinstance(cls, ast.ClassDef) and node in cls.body for cls in tree.body)


def replaced_call(before, after, old, new, path, key):
    """Require a single direct call in a retained function and an exact new import."""
    name, role = key
    if before is None or after is None or "." in name or role:
        return None
    module = path[:-3].replace("/", ".").removesuffix(".__init__")
    imports = [alias for stmt in after.body if isinstance(stmt, ast.ImportFrom)
               and not stmt.level and stmt.module in (module, module.removeprefix("src."))
               for alias in stmt.names if alias.name == name and alias.asname is None]
    if len(imports) != 1:
        return None
    references = _references(after, name, imports[0])
    if not references or len(references) != 1 or _references(before, name) != []:
        return None
    for caller in old.keys() & new.keys():
        if not any(isinstance(n, ast.Call) and n.func is references[0] for n in _local_nodes(new[caller])):
            continue
        if not _visible_caller(before, old[caller]) or not _visible_caller(after, new[caller]):
            return None
        if sum(1 for _ in ast.walk(new[caller])) > 2000:
            return None
        # Restore just the changed callee on a private copy. Arguments, control
        # flow, annotations and every other part of this caller must be identical.
        prior = old[caller]
        if sum(1 for _ in ast.walk(prior)) > 2000:
            return None
        calls = [n for n in _local_nodes(prior) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and (n.func.id, None) in old and (n.func.id, None) not in new]
        if len(calls) != 1:
            return None
        origin = (calls[0].func.id, None)
        if old[origin] not in before.body or _references(before, origin[0], old[origin]) != [calls[0].func]:
            return None
        restored = deepcopy(new[caller])
        for node in _local_nodes(restored):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name:
                node.func.id = origin[0]
                break
        if ast.dump(restored) == ast.dump(prior):
            return origin, caller[0]
    return None


def _renamed_move(old, new):
    """Find competing structural matches before consulting any caller."""
    if (old.path == new.path or old.key == new.key or old.key[1] or new.key[1]
            or "." in old.key[0] or "." in new.key[0]):
        return None
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right):
        return None
    score = _overlap(old, new, 0.75)
    if score is None or len(old.local_anchors & new.local_anchors) < 2:
        return None
    # Compare all signature fields, including decorators, defaults and type parameters.
    a, b = copy(left), copy(right)
    a.name = b.name
    a.body = b.body = []
    return score if ast.dump(a) == ast.dump(b) else None


def _possible_conversion(old, new):
    """A scope change with similar code can bound the walk even without caller proof."""
    a, b = old.definition, new.definition
    if (a.owner is None or b.owner is None or bool(a.owner) == bool(b.owner)
            or max(len(a.syntax), len(b.syntax)) > 60_000):
        return False
    member, free = (a.node, b.node) if a.owner else (b.node, a.node)
    static = len(member.decorator_list) == 1 and isinstance(member.decorator_list[0], ast.Name) and (
        member.decorator_list[0].id == "staticmethod")
    if free.decorator_list or (member.decorator_list and not static):
        return False
    if member.name == free.name:
        if a.owner and not static and not any(isinstance(n, ast.Name) and n.id == "self"
                                               for n in _local_nodes(member)):
            return False
        return _overlap(old, new, 0.70) is not None
    # A renamed static helper may also have dropped leading underscores on its argument.
    if not static or len(member.args.args) != 1 or len(free.args.args) != 1:
        return False
    left, right = member.args.args[0], free.args.args[0]
    if not left.arg.lstrip("_") or left.arg.lstrip("_") != right.arg.lstrip("_"):
        return False
    renamed = copy(left)
    renamed.arg = right.arg
    args = copy(member.args)
    args.args = [renamed]
    if ast.dump(args) != ast.dump(free.args):
        return False
    x, y = old.body[0], new.body[0]
    if not (18 <= len(x) <= 1500 and 18 <= len(y) <= 1500):
        return False

    def normalized(tokens):
        return ["<argument>" if t in (left.arg, right.arg) else t for t in tokens]

    return SequenceMatcher(None, normalized(x), normalized(y), autojunk=False).ratio() >= 0.75


def _has_receiver_call(method, receiver, changes, side):
    """Check that the hook was used from its own class on this side of the diff."""
    for path, _, _, prior, current in changes:
        if path != method.path:
            continue
        for (name, _), fn in (prior if side == "before" else current).items():
            if name.rpartition(".")[0] != method.definition.owner or fn is method.definition.node:
                continue
            if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr == method.definition.node.name and isinstance(n.func.value, ast.Name)
                   and n.func.value.id == receiver for n in _local_nodes(fn)):
                return True
    return False


def _possible_method_rewrite(old, new, changes):
    """Flag an edited scope or descriptor boundary without linking the definitions."""
    a, b = old.definition, new.definition
    if not a.owner or not b.owner or max(len(a.syntax), len(b.syntax)) > 60_000:
        return False
    left, right = a.node, b.node
    same_class = old.path == new.path and a.owner == b.owner
    if same_class:
        # A concrete class hook can become a required abstract method.
        if (len(left.decorator_list) == len(right.decorator_list) == 1
                and isinstance(left.decorator_list[0], ast.Name) and left.decorator_list[0].id == "classmethod"
                and isinstance(right.decorator_list[0], (ast.Name, ast.Attribute))
                and ast.unparse(right.decorator_list[0]).split(".")[-1] == "abstractmethod"
                and left.args.args and left.args.args[0].arg == "cls"
                and right.args.args and right.args.args[0].arg == "self"
                and len(right.body) == len(left.body) == 1 and isinstance(left.body[0], ast.Raise)
                and ast.dump(left.body[0]) == ast.dump(right.body[0])
                and _has_receiver_call(old, "cls", changes, "before")
                and _has_receiver_call(new, "self", changes, "after")):
            return True
        return (any(isinstance(d, ast.Name) and d.id == "property" for d in right.decorator_list)
                and not left.decorator_list and not old.boundary_clues.isdisjoint(new.boundary_clues)
                and len(old.local_anchors & new.local_anchors) >= 2)
    # Common returns and the same signature across unrelated classes are insufficient.
    return (len(old.local_anchors & new.local_anchors) >= 2
            and _overlap(old, new, 0.78) is not None)


def _unresolved(old: Candidate, new: Candidate, changes=()) -> bool:
    """Weak evidence can qualify coverage, but must never extend the chain."""
    if old.key == new.key:
        return True
    if old.key[1] != new.key[1]:
        return (old.key[1] is None and new.key[1] == "getter"
                and type(old.definition.node) is type(new.definition.node)
                and _possible_method_rewrite(old, new, changes))
    same_scope = old.key[0].rpartition(".")[0] == new.key[0].rpartition(".")[0]
    same_file = old.path == new.path
    left, right = old.definition.node, new.definition.node
    if type(left) is not type(right):
        return False
    if _possible_method_rewrite(old, new, changes):
        return True
    if not same_scope and _possible_conversion(old, new):
        return True
    if not same_scope and (same_file or left.name != right.name):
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
    if (same_file and max(len(old.definition.syntax), len(new.definition.syntax)) <= 60_000
            and _without_annotations(with_name(old.definition, right.name).node) == _without_annotations(right)):
        return True
    similar_name = left.name.replace("_", "") == right.name.replace("_", "")
    if _overlap(old, new, 0.65 if similar_name else 0.75) is None:
        return False
    # Shared nested helpers alone say little when even the spelling changed.
    return similar_name or not old.local_anchors.isdisjoint(new.local_anchors)


def predecessor(removed, added, target, callers=None, changes=(), modules=()):
    """Return a source, the matching evidence and any unresolved boundary."""
    sources = []
    for old in removed:
        match = _match(old, target, added)
        if match is not None:
            sources.append((old, match))
    methods = [(old, shape) for old in removed if (shape := method_shape(old, target))]
    if methods:
        if sources or len(methods) > 1:
            return None, None, "Multiple possible predecessors."
        old, shape = methods[0]
        if any(other is not old and other.definition.syntax == old.definition.syntax for other in removed):
            return None, None, "Multiple possible predecessors."
        witness = method_caller(old, target, shape, changes, _references)
        location, imported = witness or (None, False)
        evidence = f"Matching receiver access and changed call in {location}." if location else None
        if imported:
            evidence += f" Import points to {target.path}."
        sources.append((old, Match("inferred_method_move", evidence=evidence, caller=location, imported=imported)))
    conversions = [(old, shape) for old in removed if (shape := conversion(old, target))]
    if conversions:
        if sources or len(conversions) != 1:
            return None, None, "Multiple possible predecessors."
        old, shape = conversions[0]
        proof = conversion_caller(shape, old, modules, changes, removed, added, _references)
        if not proof:
            return None, None, "Possible receiver change without a verified caller. Check the parent diff."
        location, imported = proof
        reason = ("A mapping lookup became an instance attribute. Verify defaults."
                  if shape[2] else "Only an unused instance parameter differs in the executable definition.")
        sources.append((old, Match("inferred_receiver_change", caller=location, imported=imported,
                                   evidence=f"{reason} Matching call in {location}.")))
    if not sources:
        candidates = []
        for old in removed:
            if prior_assignment(old, target, modules):
                candidates.append((old, "installed"))
            elif _possible_conversion(old, target) and (kind := edited_shape(old, target)):
                candidates.append((old, kind))
        if len(candidates) > 1:
            return None, None, "Multiple possible predecessors."
        if candidates:
            old, kind = candidates[0]
            proof = edited_caller(kind, old, target, removed, added, modules, changes, _references)
            if not proof:
                return None, None, "Possible receiver conversion. Verify calls in the parent diff."
            if any(other is not target and (edited_shape(old, other) or prior_assignment(old, other, modules))
                   for other in added):
                return None, None, "Multiple possible destinations."
            location, reason = proof
            evidence = reason + (f" Binding in {location}." if kind == "installed" else f" Matching call in {location}.")
            sources.append((old, Match("inferred_receiver_change", caller=location, imported=old.path != target.path,
                                       evidence=evidence)))
    if not sources and callers:
        for old in removed:
            caller = callers.get((old.path, old.key))
            if not caller:
                continue
            score = _renamed_move(old, target)
            if score is None:
                continue
            if any(other is not old and _renamed_move(other, target) is not None for other in removed):
                return None, None, "Multiple possible predecessors."
            if any(other is not target and _renamed_move(old, other) is not None for other in added):
                return None, None, "Multiple possible destinations."
            sources.append((old, Match("inferred_move_rename", score, (
                f"Only the direct callee changed in {old.path} ({caller}). "
                f"The new import points to {target.path}. Verify the edited body."
            ), caller=caller, imported=True)))
    if not sources:
        # A rewrite or extraction can preserve a call and part of the body.
        # This weaker combination only qualifies coverage.
        if target.definition.owner:
            for old in removed:
                shape = conversion(old, target, allow_rewrite=True)
                if (shape and _overlap(old, target, 0.60) is not None
                        and len(old.local_anchors & target.local_anchors) >= 2
                        and conversion_caller(shape, old, modules, changes, removed, added, _references)):
                    return None, None, "Possible function-to-method rewrite. Check the parent diff."
        if any(_unresolved(old, target, changes) for old in removed):
            return None, None, "Possible predecessor removed in the same commit. Check the parent diff."
        return None, None, None
    if len(sources) != 1:
        return None, None, "Multiple possible predecessors."
    source, match = sources[0]
    if match.lineage in ("inferred_method_move", "inferred_move_rename", "inferred_receiver_change") and match.score["points"] < 9:
        return None, None, "Possible predecessor without a verified caller. Check the parent diff."
    for other in added:
        if other is target:
            continue
        if _match(source, other, added) is not None or method_shape(source, other) or conversion(source, other):
            return None, None, "Multiple possible destinations."
    return source, match, None
