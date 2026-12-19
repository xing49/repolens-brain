"""Compare a proposed Python edit with the two sides of a historical change."""

import ast
from collections import Counter
from copy import copy, deepcopy
from dataclasses import dataclass

from repolens_brain.core.history_evidence import Definition


@dataclass(frozen=True)
class Snapshot:
    syntax: str
    statements: Counter[str]
    root: ast.AST
    fragments: Counter[str]


# Never match a bare name or literal across unrelated parts of a function.
_EXPRESSIONS = (ast.Compare, ast.Call, ast.BinOp, ast.UnaryOp, ast.Attribute, ast.Subscript)
_STATEMENTS = (ast.Return, ast.Assign, ast.AnnAssign, ast.Raise, ast.Expr)


def _replacements(left, right):
    """Candidate substitutions at the same position, skipping ambiguous list edits."""
    if isinstance(left, list) and isinstance(right, list):
        if len(left) == len(right):
            for a, b in zip(left, right):
                yield from _replacements(a, b)
        return
    if not isinstance(left, ast.AST) or not isinstance(right, ast.AST):
        return
    if (isinstance(left, ast.Expr) and isinstance(left.value, ast.Call)
            and isinstance(right, ast.If) and not right.orelse and len(right.body) == 1
            and ast.dump(right.body[0]) == ast.dump(left)):
        yield left, right
        return
    if (isinstance(left, _EXPRESSIONS) and isinstance(right, _EXPRESSIONS)
            or isinstance(left, _STATEMENTS) and type(left) is type(right)):
        if ast.dump(left) == ast.dump(right):
            return
        yield left, right
    if type(left) is type(right):
        for field, value in ast.iter_fields(left):
            yield from _replacements(value, getattr(right, field, None))


def _unique_change(before, after, removed, added):
    return (before.fragments[removed] == after.fragments[added] == 1
            and not before.fragments[added] and not after.fragments[removed])


def snapshot(definition: Definition) -> Snapshot:
    # Work on a copy. History and other scopes still need the original AST.
    root = deepcopy(definition.node)
    statements = Counter()
    fragments = Counter()
    for node in ast.walk(root):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if ast.get_docstring(node, clean=False) is not None:
                del node.body[0]
        for field, value in ast.iter_fields(node):
            if isinstance(value, list):
                value[:] = [child for child in value if not isinstance(child, ast.Pass)]
        if isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
            # Record a guard separately from statements in its suites. Editing
            # a sibling inside the same if block should not match the guard.
            header = copy(node)
            for field in ("body", "orelse", "finalbody", "handlers", "cases"):
                if isinstance(getattr(header, field, None), list):
                    setattr(header, field, [])
            statements[ast.dump(header)] += 1
        if isinstance(node, _EXPRESSIONS + _STATEMENTS):
            fragments[ast.dump(node)] += 1
    return Snapshot(ast.dump(root), statements, root, fragments)


class EditComparison:
    def __init__(self, current: Definition, proposed: Definition):
        original = snapshot(current)
        self.proposed = snapshot(proposed)
        self.changed = original.syntax != self.proposed.syntax
        self.removed = original.statements - self.proposed.statements
        self.added = self.proposed.statements - original.statements
        self.guards = set()
        self.replacements = []
        for left, right in _replacements(original.root, self.proposed.root):
            removed, added = ast.dump(left), ast.dump(right)
            if isinstance(right, ast.If) and original.fragments[removed] == self.proposed.fragments[removed] == 1:
                self.guards.add(added)
            elif _unique_change(original, self.proposed, removed, added):
                self.replacements.append((removed, added, left, right))

    def compare(self, parent: Definition, commit: Definition) -> dict | None:
        """Return the strongest structural match, independent of the commit title."""
        old, new = snapshot(parent), snapshot(commit)
        if old.syntax == new.syntax:
            return None
        exact = self.proposed.syntax == old.syntax
        if self.guards:
            for call, stmt in _replacements(new.root, old.root):
                if not isinstance(stmt, ast.If) or ast.dump(stmt) not in self.guards:
                    continue
                if not old.fragments[ast.dump(call)] == new.fragments[ast.dump(call)] == 1:
                    continue
                guard, action = ast.unparse(stmt.test), ast.unparse(stmt.body[0])
                return {"kind": "rollback" if exact else "partial",
                        "previous": f"if {guard}: {action}", "introduced": action,
                        "check": (f"Reach this block with {guard} false. Spy on {action} and "
                                  "assert it still runs. Repeat with the guard true.")}
        if exact:
            return {"kind": "rollback"}
        for removed, added, left, right in self.replacements:
            if _unique_change(old, new, added, removed):
                return {"kind": "partial", "previous": ast.unparse(right),
                        "introduced": ast.unparse(left)}
        if (self.removed & (new.statements - old.statements)
                or self.added & (old.statements - new.statements)):
            return {"kind": "overlap"}
        return None
