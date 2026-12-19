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


def _terminal_exit(root):
    """Normalize bare returns directly inside handlers of a final loop."""
    if not root.body or not isinstance(root.body[-1], (ast.While, ast.For, ast.AsyncFor)):
        return None
    loop = root.body[-1]
    if loop.orelse:
        return None
    result = deepcopy(root)
    for statement in result.body[-1].body:
        if not isinstance(statement, ast.Try) or statement.finalbody:
            continue
        for handler in statement.handlers:
            if (len(handler.body) == 1 and isinstance(handler.body[0], ast.Return)
                    and handler.body[0].value is None):
                handler.body[0] = ast.Break()
    return ast.dump(result)


def _extracted_local(original, proposed):
    """Check a new single-use temporary in the next assignment or return.

    Limit the substitution to eager expressions. A moved call in a short-circuit
    branch, loop, lambda, comprehension or conditional can change evaluation.
    """
    if len(proposed.root.body) != len(original.root.body) + 1:
        return False
    body = proposed.root.body
    for i, (before, after) in enumerate(zip(original.root.body, body)):
        if ast.dump(before) == ast.dump(after):
            continue
        if (not isinstance(after, ast.Assign) or len(after.targets) != 1
                or not isinstance(after.targets[0], ast.Name)):
            return False
        name = after.targets[0].id
        if any((isinstance(node, ast.Name) and node.id == name)
               or (isinstance(node, ast.arg) and node.arg == name) for node in ast.walk(original.root)):
            return False
        following = body[i + 1]
        if not isinstance(following, (ast.Assign, ast.Return)):
            return False
        # Allow only a simple eager path from the use back to the statement.
        def eager(node):
            if isinstance(node, ast.Name):
                return node.id == name
            if isinstance(node, ast.BinOp):
                return eager(node.left) or (isinstance(node.left, (ast.Constant, ast.Name)) and eager(node.right))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                for arg in node.args:
                    if eager(arg):
                        return True
                    if not isinstance(arg, (ast.Constant, ast.Name)):
                        return False
            return False

        if not eager(following.value):
            return False
        class Inline(ast.NodeTransformer):
            def visit_Name(self, node):
                return after.value if node.id == name and isinstance(node.ctx, ast.Load) else node

        if sum(isinstance(n, ast.Name) and n.id == name for n in ast.walk(proposed.root)) != 2:
            return False
        restored = copy(proposed.root)
        restored.body = body[:i] + [Inline().visit(deepcopy(following))] + body[i + 2:]
        return ast.dump(restored) == original.syntax
    return False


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


def simple_return_hint_change(current: Definition, proposed: Definition) -> bool:
    """Recognize a replacement of just the return hint on an undecorated function."""
    left, right = current.node, proposed.node
    if left.decorator_list or right.decorator_list or left.returns is None or right.returns is None:
        return False
    # Calls, arbitrary operators and executable expressions deserve normal review.
    simple = (ast.Name, ast.Attribute, ast.Subscript, ast.Tuple, ast.List, ast.Load)
    for hint in (left.returns, right.returns):
        if any(not isinstance(node, simple) for node in ast.walk(hint)):
            return False
    restored = copy(right)
    restored.returns = left.returns
    return current.syntax != proposed.syntax and ast.dump(restored) == current.syntax


class EditComparison:
    def __init__(self, current: Definition, proposed: Definition):
        original = snapshot(current)
        self.proposed = snapshot(proposed)
        self.changed = original.syntax != self.proposed.syntax
        # Downgrade only weak statement overlap. A real reversal still wins.
        self.refactor = self.changed and (
            _terminal_exit(self.proposed.root) == original.syntax
            or _extracted_local(original, self.proposed)
        )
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
        if self.refactor:
            return None
        if (self.removed & (new.statements - old.statements)
                or self.added & (old.statements - new.statements)):
            return {"kind": "overlap"}
        return None
