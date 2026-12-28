"""Bounded historical excerpts and suggested checks. Never import the reviewed code."""

import ast
from collections import Counter
from pathlib import PurePosixPath
import re

from git import Repo
from git.exc import BadName, BadObject, GitCommandError

from repolens_brain.core.history_evidence import python_function_nodes


def _clip(text, limit=150):
    text = "".join(c if c.isprintable() else " " for c in text).rstrip()
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _diff(row):
    match = row["edit_match"]
    if match["kind"] == "partial":
        return {"before": [_clip(match["previous"])], "after": [_clip(match["introduced"])],
                "format": "normalized Python", "truncated": any(
                    len(match[k]) > 150 for k in ("previous", "introduced")
                )}
    # git log -L includes unchanged lines and patch headers. Show only changed code.
    before, after = [], []
    in_hunk = False
    for line in row["patch"].splitlines():
        if line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith(("-", "+")) and line[1:].strip():
            (before if line[0] == "-" else after).append(line[1:].rstrip())
    # Prefer executable lines to signature churn and closing parentheses.
    def select(lines):
        body = [x for x in lines if not x.lstrip().startswith(("@", "def ", "async def ", "#", '"""', "'''"))
                and x.strip(" \t,)]}")]
        return (body or lines)[:4]

    old, new = select(before), select(after)
    margin = min((len(x) - len(x.lstrip()) for x in old + new), default=0)
    return {"before": [_clip(line[margin:]) for line in old],
            "after": [_clip(line[margin:]) for line in new], "format": "Git",
            "truncated": row["patch_truncated"] or old != before or new != after
            or any(len(line) > 150 for line in before + after)}


def _data_row(node):
    """Recognize nested test data. No evaluation, including of powers or lambdas."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(_data_row(item) for item in node.elts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _data_row(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Pow, ast.Mult)):
        return _data_row(node.left) and _data_row(node.right)
    return False


def _test_lines(node):
    """Yield assertions and table entries, keeping nested arguments together."""
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            yield child, "assertion"
        elif (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
              and isinstance(child.func.value, ast.Name) and child.func.value.id == "self"
              and child.func.attr in ("assertEqual", "assertTrue", "assertFalse", "assertIsNone")):
            yield child, "unittest assertion"
        elif (isinstance(child, ast.For) and isinstance(child.target, ast.Tuple)
              and isinstance(child.iter, (ast.List, ast.Tuple))):
            for row in child.iter.elts:
                if isinstance(row, ast.Tuple) and len(row.elts) == len(child.target.elts):
                    yield row, "loop case"
    for decorator in node.decorator_list:
        if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "parametrize" and len(decorator.args) >= 2):
            for child in ast.walk(decorator.args[1]):
                if isinstance(child, ast.Tuple) and child.elts and _data_row(child):
                    yield child, "parameter row"


def _test_example(repo, row, symbol):
    """Find a new test example from a conventional companion module, if present."""
    stem = PurePosixPath(row["path"]).stem.lstrip("_")
    commit, parent = repo.commit(row["commit_id"]), repo.commit(row["parent_commit_id"])
    path = f"tests/test_{stem}.py"
    try:
        blob = commit.tree / path
    except KeyError:
        return None
    try:
        previous = parent.tree / path
    except KeyError:
        previous = None
    if (blob.type != "blob" or blob.size > 500_000
            or previous is not None and (previous.type != "blob" or previous.size > 500_000)):
        return None
    unchanged = previous is not None and previous.hexsha == blob.hexsha
    title = row["message"].lower()
    old = python_function_nodes(ast.parse(previous.data_stream.read())) if previous and not unchanged else {}
    new = python_function_nodes(ast.parse(blob.data_stream.read()))
    words = set(re.findall(r"[a-z]{3,}", symbol.lower()))
    target = symbol.rsplit(".", 1)[-1]
    candidates = []
    for key, node in new.items():
        if not node.name.startswith("test_"):
            continue
        common = words.intersection(node.name.lower().split("_"))
        references_target = any(
            (isinstance(n, ast.Name) and n.id == target)
            or (isinstance(n, ast.Attribute) and n.attr == target)
            for n in ast.walk(node)
        )
        if not (common or references_target or node.name == f"test_{stem}"):
            continue
        prior = Counter(ast.dump(line) for line, _ in _test_lines(old[key])) if key in old else Counter()
        for line, kind in _test_lines(node):
            syntax = ast.dump(line)
            if prior[syntax]:
                prior[syntax] -= 1
                continue
            if unchanged:
                # A test can predate the fix. Require a specific expected output
                # quoted in the title and a direct reference in the test.
                if (not references_target or kind != "parameter row" or len(line.elts) < 2
                        or not isinstance(line.elts[-1], ast.Constant)):
                    continue
                expected = line.elts[-1].value
                if not isinstance(expected, str) or len(expected.strip()) < 6 or expected.lower() not in title:
                    continue
            info = {
                "path": path, "line": line.lineno, "test": key[0], "kind": kind,
                "example": _clip(ast.unparse(line)),
            }
            if unchanged:
                info["preexisting"] = True
            identifiers = {n.id.lower() for n in ast.walk(node) if isinstance(n, ast.Name)}
            title_hits = len(identifiers.intersection(re.findall(r"[a-z]{4,}", title)))
            if kind == "unittest assertion":
                names = {arg.id for arg in line.args if isinstance(arg, ast.Name)}
                context = [_clip(ast.unparse(s), 100) for s in node.body if isinstance(s, ast.Assign)
                           and s.lineno < line.lineno and any(isinstance(t, ast.Name) and t.id in names
                                                              for t in s.targets)]
                if context:
                    info["setup"] = context[-2:]
            candidates.append(((references_target, len(common), title_hits), info))
            break
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else None


def edit_evidence(root, row, symbol):
    delta = _diff(row)
    example = None
    try:
        with Repo(root) as repo:
            example = _test_example(repo, row, symbol)
    except (BadName, BadObject, GitCommandError, OSError, SyntaxError, UnicodeError,
            ValueError, RecursionError):
        # Broken or unavailable test sources must not suppress a verified warning.
        pass
    focus = symbol.rsplit(".", 1)[-1]
    check = row["edit_match"].get("check")
    if not check and example:
        check = (f"Check whether {example['test']} reaches {focus}. If so, compare the original "
                 "and edited behavior using its historical example.")
    if not check and delta["after"]:
        line = delta["after"][0].strip()
        if line.startswith("return "):
            check = f"Exercise the changed path of {focus} and check the result against {line[7:]}."
        elif (any(x.lstrip().startswith("raise ") for x in delta["before"])
              and re.match(r"^[\w.]+\(", line)):
            check = (f"Reach the former exception path in {focus}. Verify whether {line.split('(')[0]} "
                     "is called and execution continues without the old exception.")
        elif row["edit_match"]["kind"] == "partial":
            check = (f"Choose inputs that distinguish {line!r} from {delta['before'][0]!r}. "
                     f"Compare the return value or side effects of {focus} before and after editing.")
        else:
            check = f"Exercise the changed path in {focus} and compare its effects around {line!r}."
    if not check:
        check = f"Exercise the removed path in {focus} and compare its return value and side effects."
    return {"subject": _clip(row["message"]), "parent_commit_id": row["parent_commit_id"],
            "diff": delta, "test_example": example, "suggested_check": _clip(check, 260)}
