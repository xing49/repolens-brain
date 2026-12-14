"""Verify changes to Python functions against committed source."""

import ast
from pathlib import PurePosixPath

from git import Repo
from git.exc import BadName, BadObject, GitCommandError


def _functions(commit, path: str) -> dict[str, tuple[str, int]]:
    if commit is None:
        return {}
    try:
        blob = commit.tree / path
    except KeyError:
        return {}
    tree = ast.parse(blob.data_stream.read())
    module = ".".join(PurePosixPath(path).with_suffix("").parts)
    definitions = {}
    ambiguous = set()

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = f"{scope}.{node.name}"
            if not isinstance(node, ast.ClassDef):
                if scope in definitions:
                    ambiguous.add(scope)
                definitions[scope] = (ast.dump(node), node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, module)
    return {name: value for name, value in definitions.items() if name not in ambiguous}


def changed_python_functions(repo: Repo, sha: str, path: str) -> dict[str, dict]:
    """Return added or changed definitions in the commit's first-parent diff."""
    if not path.endswith(".py"):
        return {}
    try:
        commit = repo.commit(sha)
        parent = commit.parents[0] if commit.parents else None
        before = _functions(parent, path)
        after = _functions(commit, path)
    except (BadName, BadObject, GitCommandError, SyntaxError, UnicodeError, ValueError):
        return {}
    return {
        name: {"line": line, "change": "added" if name not in before else "modified"}
        for name, (definition, line) in after.items()
        if name not in before or definition != before[name][0]
    }
