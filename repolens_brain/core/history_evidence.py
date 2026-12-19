"""Verify Python function history against committed Git revisions."""

import ast
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from pathlib import PurePosixPath
import re
import subprocess

from git import Repo
from git.exc import BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from repolens_brain.core.git_log import _detect_type

logger = logging.getLogger(__name__)
ACCESSORS = ("getter", "setter", "deleter")


@dataclass(frozen=True)
class Definition:
    syntax: str
    first_line: int
    line: int
    last_line: int
    node: ast.FunctionDef | ast.AsyncFunctionDef = field(compare=False, repr=False)


def _accessor(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "property":
            return "getter"
        if isinstance(decorator, ast.Attribute) and decorator.attr in ACCESSORS:
            return decorator.attr
    return None


def _functions(commit, path: str) -> dict[tuple[str, str | None], Definition]:
    if commit is None:
        return {}
    try:
        blob = commit.tree / path
    except KeyError:
        return {}
    return python_definitions(blob.data_stream.read())


def python_function_nodes(
    tree: ast.Module, *, only_name: str | None = None, strict: bool = False,
) -> dict[tuple[str, str | None], ast.FunctionDef | ast.AsyncFunctionDef]:
    """Find unambiguous Python definitions keyed by name and accessor."""
    definitions = {}
    ambiguous = set()

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = f"{scope}.{node.name}" if scope else node.name
            if only_name and scope != only_name and not only_name.startswith(scope + "."):
                return
            if not isinstance(node, ast.ClassDef) and (not only_name or scope == only_name):
                key = (scope, _accessor(node))
                if key in definitions:
                    if strict:
                        raise ValueError("Ambiguous historical definition")
                    ambiguous.add(key)
                definitions[key] = node
            if only_name and scope == only_name:
                return
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.expr):
                visit(child, scope)

    visit(tree, "")
    return {key: definition for key, definition in definitions.items() if key not in ambiguous}


def python_definitions(source: bytes | str) -> dict[tuple[str, str | None], Definition]:
    """Use the same scope and property rules for Git history and source previews."""
    return _definitions(ast.parse(source))


def _definitions(tree: ast.Module, name: str | None = None, *, strict: bool = False):
    return {
        key: Definition(
            ast.dump(node),
            min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]),
            node.lineno,
            node.end_lineno,
            node,
        )
        for key, node in python_function_nodes(tree, only_name=name, strict=strict).items()
    }


def _without_legacy_sibling(source: bytes, name: str, error: SyntaxError) -> ast.Module:
    """Exclude one unrelated top-level function containing a Python 2 tuple lambda."""
    if error.msg != "Lambda expression parameters cannot be parenthesized" or not error.lineno:
        raise error
    # Tree-sitter locates the scope only. Python must parse all remaining code,
    # including the original target, without relaxing any grammar rules.
    from unicodedata import normalize
    try:
        from tree_sitter import Parser
        from repolens_brain.core.lang_profiles import PYTHON

        source.decode("utf-8")
        root = Parser(language=PYTHON.load_language()).parse(source).root_node
    except (ImportError, TypeError, ValueError, RuntimeError):
        raise error
    if root.has_error:
        raise error
    row = error.lineno - 1
    for sibling in root.named_children:
        if sibling.type != "function_definition" or not sibling.start_point[0] <= row <= sibling.end_point[0]:
            continue
        identifier = sibling.child_by_field_name("name")
        if identifier is None or normalize("NFKC", identifier.text.decode()) == name.split(".", 1)[0]:
            raise error
        segment = source[sibling.start_byte:sibling.end_byte]
        masked = source[:sibling.start_byte] + b"\n" * segment.count(b"\n") + source[sibling.end_byte:]
        return ast.parse(masked)
    raise error


def _target_functions(commit, path, name, isolated=None):
    """Only materialize syntax dumps for the requested qualified name."""
    if commit is None:
        return {}
    try:
        blob = commit.tree / path
    except KeyError:
        return {}
    source = blob.data_stream.read()
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        if isolated is None:
            raise
        tree = _without_legacy_sibling(source, name, error)
        result = _definitions(tree, name, strict=True)
        isolated.add(commit.hexsha)
        return result
    return _definitions(tree, name)


def changed_python_functions(repo: Repo, sha: str, path: str) -> dict[tuple[str, str | None], dict]:
    """Return changed qualified IDs and accessor roles for decision indexing."""
    if not path.endswith(".py"):
        return {}
    try:
        commit = repo.commit(sha)
        parent = commit.parents[0] if commit.parents else None
        before = _functions(parent, path)
        after = _functions(commit, path)
    except (BadName, BadObject, GitCommandError, SyntaxError, UnicodeError, ValueError):
        return {}
    module = ".".join(PurePosixPath(path).with_suffix("").parts)
    return {
        (f"{module}.{name}", role): {
            "line": definition.line, "change": "modified" if (name, role) in before else "added",
        }
        for (name, role), definition in after.items()
        if (name, role) not in before or definition.syntax != before[(name, role)].syntax
    }


def _diff_path(header: str) -> str | None:
    # Git may append a tab after an unquoted path containing spaces.
    raw = header.split("\t", 1)[0]
    if raw == "/dev/null":
        return None
    if raw.startswith('"'):
        raw = ast.literal_eval(raw)
    return raw[2:]  # explicit a/ and b/ prefixes


def _line_history(repo: Repo, revision: str, path: str, definition: Definition):
    """Return Git's range history with the old and new paths for each patch."""
    output = subprocess.run(
        [
            "git", "-C", str(repo.working_tree_dir), "-c", "core.quotePath=false",
            "log", "--patch", "--find-renames", "--no-color", "--no-ext-diff", "--no-textconv",
            "--no-relative", "--src-prefix=a/", "--dst-prefix=b/",
            "--format=%x00%H%x00%cs%x00%s%x00",
            "-L", f"{definition.first_line},{definition.last_line}:{path}", revision,
        ],
        # Git must not inherit the MCP server's protocol input pipe on Windows.
        check=True, stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", errors="surrogateescape", timeout=30,
    ).stdout.split("\0")
    for i in range(1, len(output), 4):
        sha, date, subject, patch = output[i:i + 4]
        lines = patch.split("\n")
        old = next((line[4:] for line in lines if line.startswith("--- ")), None)
        new = next((line[4:] for line in lines if line.startswith("+++ ")), None)
        if new is not None:
            yield sha, date, subject, _diff_path(old or "/dev/null"), _diff_path(new), patch


def _inserted_range(patch: str, definition: Definition) -> bool:
    """Git can terminate -L at an insertion covering the entire relocated definition."""
    for hunk in re.finditer(r"^@@ -\d+,0 \+(\d+)(?:,(\d+))? @@", patch, re.MULTILINE):
        start = int(hunk[1])
        if start <= definition.first_line and definition.last_line < start + int(hunk[2] or 1):
            return True
    return False


def _moved_from(commit, parent, path: str, key: tuple[str, str | None], definition: Definition):
    """Locate a unique identical definition removed from another file in this commit."""
    if parent is None:
        return None
    matches = []
    for diff in parent.diff(commit):
        old_path = diff.a_path
        if not old_path or old_path == path or not old_path.endswith(".py"):
            continue
        retained_path = diff.b_path or old_path
        try:
            before = _functions(parent, old_path)
            after = _functions(commit, retained_path)
        except (SyntaxError, UnicodeError, ValueError):
            continue
        for old_key, previous in before.items():
            if (
                old_key[0].rsplit(".", 1)[-1] == key[0].rsplit(".", 1)[-1]
                and old_key[1] == key[1]
                and previous.syntax == definition.syntax
                and old_key not in after
            ):
                matches.append((old_path, old_key, previous))
    return matches[0] if len(matches) == 1 else None


def trace_python_function(
    repo_path, path: str, node_id: str, accessor: str | None, limit: int = 20,
    *, include_patch: bool = False, include_commit_message: bool = False,
    compare_edit: Callable[[Definition, Definition], dict | None] | None = None,
    include_revision: bool = False,
):
    """Trace a committed function on demand, independent of the repository index."""
    result = {"status": "complete", "accessor": accessor, "limit": limit, "has_more": False}
    changes = []
    try:
        with Repo(repo_path) as repo:
            head = repo.head.commit
            if include_revision:
                result["revision"] = head.hexsha
            module = ".".join(PurePosixPath(path).with_suffix("").parts) + "."
            name = node_id.removeprefix(module)
            definitions = _target_functions(head, path, name)
            isolated = set()
            role = accessor or ("getter" if (name, "getter") in definitions else None)
            key = (name, role)
            result["accessor"] = role
            definition = definitions.get(key)
            if definition is None:
                result.update(status="unavailable", detail="No unique matching definition at Git HEAD.")
                return changes, result

            shallow = repo.git.rev_parse("--is-shallow-repository") == "true"
            if shallow:
                result.update(status="partial", detail="The repository is a shallow clone.")
            revision = head.hexsha
            while True:
                previous = None
                for sha, date, subject, old_path, new_path, patch in _line_history(
                    repo, revision, path, definition,
                ):
                    if new_path is None:
                        continue
                    commit = repo.commit(sha)
                    parent = commit.parents[0] if commit.parents else None
                    try:
                        after = _target_functions(commit, new_path, key[0], isolated).get(key)
                        before = _target_functions(parent, old_path or new_path, key[0], isolated).get(key)
                        if isolated:
                            result["isolated_revisions"] = len(isolated)
                    except (SyntaxError, UnicodeError, ValueError):
                        result.update(status="partial", detail="Some historical Python revisions could not be parsed.")
                        continue
                    if after is None:
                        continue
                    if before is not None and before.syntax == after.syntax:
                        # The same unique qualified name and accessor survived. Resume
                        # at its parent range without counting a layout-only change.
                        if (old_path == new_path and len(commit.parents) == 1
                                and before.first_line != after.first_line and _inserted_range(patch, after)):
                            previous = (parent.hexsha, old_path, key, before)
                            break
                        continue

                    moved_from = None
                    if before is None and not shallow:
                        moved_from = _moved_from(commit, parent, new_path, key, after)
                    if len(changes) == limit:
                        result.update(status="partial", has_more=True, detail="Result limit reached.")
                        return changes, result
                    entry = {
                        "commit_id": sha, "date": date, "type": _detect_type(subject),
                        "message": subject, "path": new_path, "line": after.line,
                        "change": "modified" if before is not None else "added",
                    }
                    if moved_from:
                        entry.update(change="moved", previous_path=moved_from[0])
                        previous = (parent.hexsha, *moved_from)
                    if key[1] is not None:
                        entry["accessor"] = key[1]
                    if before is not None and compare_edit is not None:
                        match = compare_edit(before, after)
                        if match:
                            entry["edit_match"] = match
                            entry["parent_commit_id"] = parent.hexsha
                            if match["kind"] == "rollback":
                                entry["matches_parent_definition"] = parent.hexsha
                    if include_commit_message:
                        entry["commit_message"] = commit.message
                    if include_patch:
                        patch = patch.strip()
                        entry["patch"] = patch[:16000]
                        entry["patch_truncated"] = len(patch) > 16000
                    changes.append(entry)
                    if before is None and (not shallow or parent is not None):
                        break
                if previous is None:
                    return changes, result
                revision, path, key, definition = previous
    except (BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError,
            OSError, subprocess.SubprocessError, SyntaxError, UnicodeError, ValueError, RecursionError):
        logger.debug("Could not trace %s in %s", node_id, path, exc_info=True)
        result.update(
            status="partial" if changes else "unavailable",
            detail="Git function history could not be fully read.",
        )
        return changes, result
