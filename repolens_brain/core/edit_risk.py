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


def snapshot(definition: Definition) -> Snapshot:
    # Work on a copy. History and other scopes still need the original AST.
    root = deepcopy(definition.node)
    statements = Counter()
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
    return Snapshot(ast.dump(root), statements)


class EditComparison:
    def __init__(self, current: Definition, proposed: Definition):
        original = snapshot(current)
        self.proposed = snapshot(proposed)
        self.changed = original.syntax != self.proposed.syntax
        self.removed = original.statements - self.proposed.statements
        self.added = self.proposed.statements - original.statements

    def compare(self, parent: Definition, commit: Definition) -> str | None:
        """Return the strongest structural match, independent of the commit title."""
        old, new = snapshot(parent), snapshot(commit)
        if old.syntax == new.syntax:
            return None
        if self.proposed.syntax == old.syntax:
            return "rollback"
        if (self.removed & (new.statements - old.statements)
                or self.added & (old.statements - new.statements)):
            return "overlap"
        return None
