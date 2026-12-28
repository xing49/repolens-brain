"""Verify Python function history against committed Git revisions."""

import ast
from contextlib import nullcontext
from functools import cached_property
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
import os
from pathlib import PurePosixPath
import re
import subprocess

from git import Repo
from git.exc import BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from repolens_brain.core.git_log import _detect_type
from repolens_brain.core.class_lineage import classes, class_transition
from repolens_brain.core.function_lineage import Candidate, Match, direct_definition, predecessor, replaced_call, with_name

logger = logging.getLogger(__name__)
ACCESSORS = ("getter", "setter", "deleter")


@dataclass(frozen=True)
class Definition:
    syntax: str
    first_line: int
    line: int
    last_line: int
    node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef = field(compare=False, repr=False)
    owner: str | None = None
    class_line: int | None = None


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
    conflicts: set | None = None,
) -> dict[tuple[str, str | None], ast.FunctionDef | ast.AsyncFunctionDef]:
    """Find unambiguous Python definitions keyed by name and accessor."""
    definitions = {}
    ambiguous = conflicts if conflicts is not None else set()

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


def _scopes(tree):
    """Only direct declarations can prove a change of receiver."""
    if tree is None:
        return {}
    scopes = {}
    for item in tree.body:
        if isinstance(item, ast.ClassDef):
            for child in item.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scopes[child] = (item.name, item.lineno)
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scopes[item] = ("", None)
    return scopes


def _definition(node, scopes):
    first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
    return Definition(ast.dump(node), first, node.lineno, node.end_lineno, node,
                      *scopes.get(node, (None, None)))


def _definitions(tree: ast.Module, name: str | None = None, *, strict: bool = False):
    nodes = python_function_nodes(tree, only_name=name, strict=strict)
    scopes = _scopes(tree)
    return {key: _definition(node, scopes) for key, node in nodes.items()}


def _without_legacy_sibling(source: bytes, name: str, error: SyntaxError) -> ast.Module:
    """Exclude one unrelated top-level function containing a Python 2 tuple lambda."""
    if not error.lineno or b"lambda" not in source:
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
        # Python 3.10 can report a generic syntax error. Locate the tuple pattern
        # and require the entire module to parse after replacing only that pattern.
        pending = [sibling]
        patterns = []
        while pending:
            node = pending.pop()
            if not node.start_point[0] <= row <= node.end_point[0]:
                continue
            if node.type == "lambda_parameters":
                patterns.extend(part for part in node.named_children if part.type == "tuple_pattern"
                                and part.start_point[0] <= row <= part.end_point[0])
            pending.extend(node.named_children)
        if len(patterns) != 1:
            raise error
        pattern, = patterns
        ast.parse(source[:pattern.start_byte] + b"_tuple_argument" + source[pattern.end_byte:])
        segment = source[sibling.start_byte:sibling.end_byte]
        masked = source[:sibling.start_byte] + b"\n" * segment.count(b"\n") + source[sibling.end_byte:]
        return ast.parse(masked)
    raise error


class HistorySnapshot:
    """One read-only Git view per inspection. Never share handles between requests."""

    def __init__(self, repo):
        self.repo = repo
        self.targets = {}

    @cached_property
    def head(self):
        return self.repo.head.commit

    @cached_property
    def shallow(self):
        # The shallow boundary lives in the shared Git directory, including
        # for linked worktrees. Ask Git for overrides or any uncertain case.
        if not any(k in os.environ for k in ("GIT_SHALLOW_FILE", "GIT_COMMON_DIR", "GIT_DIR")):
            try:
                os.stat(os.path.join(self.repo.common_dir, "shallow"))
            except FileNotFoundError:
                return False
            except OSError:
                pass
        return self.repo.git.rev_parse("--is-shallow-repository") == "true"


def _target_functions(snapshot, commit, path, name, isolated=None):
    """Only materialize syntax dumps for the requested qualified name."""
    if commit is None:
        return {}
    try:
        blob = commit.tree / path
    except KeyError:
        return {}
    # Adjacent Git changes often share a blob. Retain only small target
    # definitions, never whole modules or results of syntax recovery.
    key = (blob.hexsha, name)
    if key in snapshot.targets:
        return snapshot.targets[key]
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
    result = _definitions(tree, name)
    if sum(len(d.syntax) for d in result.values()) <= 60_000:
        if len(snapshot.targets) >= 8:
            snapshot.targets.pop(next(iter(snapshot.targets)))
        snapshot.targets[key] = result
    return result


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
    # A class rename can leave every line of the method untouched.
    owner = definition.class_line
    header = ["-L", f"{owner},{owner}:{path}"] if owner is not None else []
    output = subprocess.run(
        [
            "git", "-C", str(repo.working_tree_dir), "-c", "core.quotePath=false",
            "log", "--patch", "--find-renames", "--no-color", "--no-ext-diff", "--no-textconv",
            "--no-relative", "--src-prefix=a/", "--dst-prefix=b/",
            "--format=%x00%H %P%x00%cs%x00%s%x00",
            *header, "-L", f"{definition.first_line},{definition.last_line}:{path}", revision,
        ],
        # Git must not inherit the MCP server's protocol input pipe on Windows.
        check=True, stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", errors="surrogateescape", timeout=30,
    ).stdout.split("\0")
    for i in range(1, len(output), 4):
        identity, date, subject, patch = output[i:i + 4]
        sha, _, visible_parents = identity.partition(" ")
        lines = patch.split("\n")
        old = next((line[4:] for line in lines if line.startswith("--- ")), None)
        new = next((line[4:] for line in lines if line.startswith("+++ ")), None)
        if new is not None:
            yield sha, bool(visible_parents), date, subject, _diff_path(old or "/dev/null"), _diff_path(new), patch


def _inserted_range(patch: str, definition: Definition) -> bool:
    """Git can terminate -L at an insertion covering the entire relocated definition."""
    for hunk in re.finditer(r"^@@ -\d+,0 \+(\d+)(?:,(\d+))? @@", patch, re.MULTILINE):
        start = int(hunk[1])
        if start <= definition.first_line and definition.last_line < start + int(hunk[2] or 1):
            return True
    return False


def _class_aliases(tree):
    """Read simple aliases in the same class as a removed method."""
    aliases = {}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef):
            continue
        for stmt in cls.body:
            if (isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Name)
                    and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
                aliases.setdefault(f"{cls.name}.{stmt.value.id}", set()).add(stmt.targets[0].id)
    return aliases


def _target_class(snapshot, commit, path, name, isolated=None):
    if commit is None:
        return {}
    try:
        blob = commit.tree / path
    except KeyError:
        return {}
    node = classes(ast.parse(blob.data_stream.read())).get(name)
    return {(name, None): _definition(node, {})} if node else {}


def _class_link(modules, path, owner, removed, target):
    transition, warning = class_transition(modules, path, owner)
    if not transition:
        return None, None, warning
    previous_path, node, members, witness, normalized, binding = transition
    if target is None:
        source = Candidate(previous_path, (node.name, None), _definition(node, {}))
    else:
        method = target.definition.node.name
        previous_key = (f"{node.name}.{method}", target.key[1])
        source = next((c for c in removed if c.path == previous_path and c.key == previous_key), None)
        if (source is None or method not in members
                or (method not in normalized and source.definition.syntax != target.definition.syntax)):
            return None, None, "Class changed with an unresolved member. Check the parent diff."
        members = [name for name in members if name != method]
    evidence = f"Class {node.name} → {owner}. Unchanged members include {', '.join(members[:4])}."
    if witness:
        evidence += f" Matching import change in {witness}."
    if normalized:
        evidence = (f"Class {node.name} → {owner}. Matching members include {', '.join(members[:4])}. "
                    "Checked explicit class references in super or constructor calls.")
    if binding:
        evidence += f" The old name now binds to the new {binding}."
    return source, Match("inferred_class_move", evidence=evidence, imported=bool(witness)), None


def _predecessor(commit, parent, path, key, *, is_class=False):
    """Collect both sides so a copy or split cannot silently inherit history."""
    if parent is None:
        return None, None, None
    removed, added = [], []
    callers = {}
    changes = []
    modules = []
    target_tree = None
    budget = 4_000_000
    for diff in parent.diff(commit, no_renames=True):
        filename = diff.a_path or diff.b_path
        if not filename or not filename.endswith(".py"):
            continue
        versions = []
        aliases = {}
        for blob in (diff.a_blob, diff.b_blob):
            conflicts = set()
            if blob is None:
                versions.append(({}, conflicts, None))
                continue
            budget -= blob.size
            if budget < 0 or blob.mode == 0o120000:
                return None, None, "Changed Python sources exceed the lineage scan limits."
            try:
                contents = blob.data_stream.read()
                try:
                    tree = ast.parse(contents)
                except SyntaxError as error:
                    tree = _without_legacy_sibling(contents, key[0], error)
                definitions = python_function_nodes(tree, conflicts=conflicts)
                if not versions and filename == path and "." in key[0]:
                    aliases = _class_aliases(tree)
            except (SyntaxError, UnicodeError, ValueError, RecursionError):
                return None, None, "Could not check every changed Python source for a predecessor."
            versions.append((definitions, conflicts, tree))
        (old, old_conflicts, before), (new, new_conflicts, after) = versions
        modules.append((filename, before, after))
        if is_class:
            continue
        if old.keys() & new.keys() and key[1] is None:
            changes.append((filename, before, after, old, new))
        if filename == path:
            target_tree = after
        elif old.keys() - new.keys():
            replaced = replaced_call(before, after, old, new, path, key)
            if replaced:
                origin, caller = replaced
                callers[filename, origin] = caller
        old_scopes, new_scopes = _scopes(before), _scopes(after)
        removed.extend(Candidate(filename, k, _definition(old[k], old_scopes), frozenset(aliases.get(k[0], ())))
                       for k in old.keys() - new.keys() - new_conflicts)
        added.extend(Candidate(filename, k, _definition(new[k], new_scopes))
                     for k in new.keys() - old.keys() - old_conflicts)
    if is_class:
        return _class_link(modules, path, key[0], removed, None)
    target = next((c for c in added if c.path == path and c.key == key), None)
    if target is None:
        return None, None, "No unique new definition at the history boundary."
    if target.definition.owner and not any(c.key == key for c in removed):
        link = _class_link(modules, path, target.definition.owner, removed, target)
        if link[0] or link[2]:
            return link
    if (target.definition.owner == "" and (callers or any(c.definition.owner for c in removed))
            and not direct_definition(target_tree, target.definition.node)):
        callers.clear()
        changes.clear()
    return predecessor(removed, added, target, callers, changes, modules)


def trace_python_function(
    repo_path, path: str, node_id: str, accessor: str | None, limit: int = 20,
    *, include_patch: bool = False, include_commit_message: bool = False,
    compare_edit: Callable[[Definition, Definition], dict | None] | None = None,
    include_revision: bool = False, _snapshot: HistorySnapshot | None = None, is_class: bool = False,
):
    """Trace a committed function or top-level class independent of the repository index."""
    lookup = _target_class if is_class else _target_functions
    result = {"status": "complete", "accessor": accessor, "limit": limit, "has_more": False}
    changes = []
    try:
        with (nullcontext(_snapshot.repo) if _snapshot is not None else Repo(repo_path)) as repo:
            snapshot = _snapshot or HistorySnapshot(repo)
            head = snapshot.head
            if include_revision:
                result["revision"] = head.hexsha
            module = ".".join(PurePosixPath(path).with_suffix("").parts) + "."
            name = node_id.removeprefix(module)
            definitions = lookup(snapshot, head, path, name)
            isolated = set()
            role = accessor or ("getter" if (name, "getter") in definitions else None)
            key = (name, role)
            result["accessor"] = role
            definition = definitions.get(key)
            if definition is None:
                result.update(status="unavailable", detail="No unique matching definition at Git HEAD.")
                return changes, result

            shallow = snapshot.shallow
            if shallow:
                result.update(status="partial", detail="The repository is a shallow clone.")
            revision = head.hexsha
            while True:
                previous = None
                for sha, has_parent, date, subject, old_path, new_path, patch in _line_history(
                    repo, revision, path, definition,
                ):
                    if new_path is None:
                        continue
                    commit = repo.commit(sha)
                    # Raw commit objects still name inaccessible parents at a
                    # shallow boundary. Git's walk knows where to stop.
                    parent = commit.parents[0] if (not shallow or has_parent) and commit.parents else None
                    try:
                        after = lookup(snapshot, commit, new_path, key[0], isolated).get(key)
                        before = lookup(snapshot, parent, old_path or new_path, key[0], isolated).get(key)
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
                        # Git may merge an insertion with the adjacent class
                        # header, obscuring the zero-length old hunk.
                        if (old_path == new_path and len(commit.parents) == 1
                                and before.first_line != after.first_line
                                and (after.class_line is not None or _inserted_range(patch, after))):
                            previous = (parent.hexsha, old_path, key, before)
                            break
                        continue

                    if len(changes) == limit:
                        result.update(status="partial", has_more=True, detail="Result limit reached.")
                        return changes, result
                    entry = {
                        "commit_id": sha, "date": date, "type": _detect_type(subject),
                        "message": subject, "path": new_path, "line": after.line,
                        "change": "modified" if before is not None else "added",
                    }
                    entry["name"] = key[0]
                    if not shallow and (before is None or (old_path and old_path != new_path)):
                        source, link, detail = _predecessor(commit, parent, new_path, key, is_class=is_class)
                        if detail:
                            result.update(status="partial", detail=detail)
                            before = None
                            entry["change"] = "added"
                        if source:
                            renamed = source.definition.node.name != after.node.name
                            entry.update(change="renamed" if renamed else "moved",
                                         previous_name=source.key[0], previous_line=source.definition.line,
                                         lineage=link.lineage, lineage_score=link.score)
                            if source.path != new_path:
                                entry["previous_path"] = source.path
                            if link.similarity is not None:
                                entry["similarity"] = link.similarity
                            if link.evidence:
                                entry["lineage_evidence"] = link.evidence
                            if link.lineage == "inferred_receiver_change":
                                # The parent contains the old definition even when older syntax blocks the walk.
                                entry["previous_commit"] = parent.hexsha
                                entry["lineage_evidence"] += (
                                    f" Parent {parent.hexsha[:12]} at {source.path}:{source.definition.line}."
                                )
                            if link.lineage.startswith("inferred_"):
                                reason = {"inferred_move": "move with edits",
                                          "inferred_class_move": "class migration",
                                          "inferred_method_move": "method migration",
                                          "inferred_receiver_change": "function and method conversion",
                                          "inferred_move_rename": "move with a rename and edits",
                                          "inferred_annotation_move": "move with annotation changes",
                                          "inferred_rename": "rename with a docstring change",
                                          "inferred_refactor": "refactor"}[link.lineage]
                                result.update(status="partial", inferred=True,
                                              detail=f"Possible {reason}. Verify the prior definition.")
                            previous = (parent.hexsha, source.path, source.key, source.definition)
                            before = None
                    if result.get("inferred"):
                        entry["inferred"] = True
                    if key[1] is not None:
                        entry["accessor"] = key[1]
                    if before is not None and compare_edit is not None and not entry.get("inferred"):
                        current_name = name.rsplit(".", 1)[-1]
                        match = compare_edit(with_name(before, current_name), with_name(after, current_name))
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
