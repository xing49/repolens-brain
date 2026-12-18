"""Bounded Python source evidence at the same commit as the review's history."""

import ast
from dataclasses import dataclass
import io
from pathlib import Path, PurePosixPath
import tokenize

from git import Repo
from git.exc import BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from repolens_brain.core.history_evidence import python_function_nodes


MAX_FILE = 2_000_000
MAX_LINES = 24
MAX_WIDTH = 160
MAX_SITES = 4
MAX_USES = 5
MAX_OPERATIONS = 8
MAX_GUARDS = 6
SCOPES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
TRY_BLOCKS = (ast.Try, getattr(ast, "TryStar", ast.Try))
SCOPE = (
    "Selected Git source. Guards cover if/else, short circuits and simple early exits. "
    "Calls can fail before later guards run. Handlers are enclosing except clauses, "
    "not proof they catch a particular failure. Names and property accesses are candidates."
)


def coverage_lines(report, revision):
    """Only trust explicit line entries with exact repository-relative filenames."""
    if report is None:
        return None
    if not isinstance(report, dict) or not isinstance(report.get("files"), dict):
        raise ValueError("Use a coverage JSON object with a files mapping.")
    if report.get("revision", revision) != revision:
        raise ValueError("Coverage revision differs from the reviewed Git commit.")
    result = {}
    for name, record in report["files"].items():
        if not isinstance(name, str) or not isinstance(record, dict):
            raise ValueError("Invalid coverage file record.")
        path = name.replace("\\", "/").removeprefix("./")
        if path in result:
            raise ValueError("Duplicate coverage path.")
        lines = result[path] = {}
        for field, status in (("executed_lines", "executed"), ("missing_lines", "missed")):
            numbers = record.get(field, [])
            if not isinstance(numbers, list) or any(type(n) is not int or n < 1 for n in numbers):
                raise ValueError(f"Use positive integer line numbers for {field}.")
            for n in numbers:
                if lines.setdefault(n, status) != status:
                    raise ValueError("A line cannot be both executed and missing.")
    return result


@dataclass
class Source:
    lines: list[str]
    functions: dict
    imports: dict


def _source(commit, path):
    if not path or not path.endswith(".py") or ".." in PurePosixPath(path).parts:
        return None
    try:
        blob = commit.tree / path
        if blob.type != "blob" or blob.size > MAX_FILE or blob.mode == 0o120000:
            return None
        raw = blob.data_stream.read()
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        text = raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
        tree = ast.parse(text)
        imports = {}
        for item in tree.body:
            if isinstance(item, ast.ImportFrom):
                for alias in item.names:
                    imports[alias.asname or alias.name] = alias.name
        return Source(text.split("\n"), python_function_nodes(tree), imports)
    except (KeyError, OSError, SyntaxError, ValueError, LookupError, RecursionError):
        return None


def _module(path):
    return ".".join(PurePosixPath(path).with_suffix("").parts) + "."


def _guard(test, when):
    condition = ast.unparse(test)
    return {"line": test.lineno, "when": when, "condition": condition[:MAX_WIDTH],
            **({"truncated": True} if len(condition) > MAX_WIDTH else {})}


def _exits(block):
    return bool(block) and isinstance(block[-1], (ast.Return, ast.Raise))


def _sites(function, matches):
    """Keep enclosing tests and prior ifs whose branch returns or raises."""
    found = []

    def visit(node, guards):
        if isinstance(node, SCOPES):
            return
        if matches(node):
            found.append({
                "line": node.lineno, "guards": guards[-MAX_GUARDS:],
                **({"guards_truncated": True} if len(guards) > MAX_GUARDS else {}),
            })
        if isinstance(node, ast.If):
            visit(node.test, guards)
            block(node.body, [*guards, _guard(node.test, True)])
            block(node.orelse, [*guards, _guard(node.test, False)])
            return
        if isinstance(node, ast.IfExp):
            visit(node.test, guards)
            visit(node.body, [*guards, _guard(node.test, True)])
            visit(node.orelse, [*guards, _guard(node.test, False)])
            return
        if isinstance(node, ast.BoolOp):
            for operand in node.values:
                visit(operand, guards)
                guards = [*guards[-MAX_GUARDS:], _guard(operand, isinstance(node.op, ast.And))]
            return
        for _, value in ast.iter_fields(node):
            if isinstance(value, list):
                block(value, guards)
            elif isinstance(value, ast.AST):
                visit(value, guards)

    def block(items, guards):
        for stmt in items:
            if not isinstance(stmt, ast.AST):
                continue
            visit(stmt, guards)
            if isinstance(stmt, ast.If) and _exits(stmt.body) != _exits(stmt.orelse):
                guards = [*guards[-MAX_GUARDS:], _guard(stmt.test, _exits(stmt.orelse))]

    block(function.body, [])
    return found


def _operations(fn, check_line):
    """Map explicit calls and raises to lexical handlers, innermost first."""
    rows = []

    def visit(node, handlers, cleanup):
        if isinstance(node, SCOPES):
            return
        if isinstance(node, TRY_BLOCKS):
            local = [h.lineno for h in node.handlers]
            final = [node.finalbody[0].lineno] if node.finalbody else []
            for stmt in node.body:
                visit(stmt, local + handlers, final + cleanup)
            # The same except clauses do not protect an else, handler or finally.
            for stmt in [*node.handlers, *node.orelse]:
                visit(stmt, handlers, final + cleanup)
            for stmt in node.finalbody:
                visit(stmt, handlers, cleanup)
            return
        if isinstance(node, (ast.Call, ast.Raise)):
            rows.append((node, handlers, cleanup))
        for child in ast.iter_child_nodes(node):
            visit(child, handlers, cleanup)

    for stmt in fn.body:
        visit(stmt, [], [])

    # Prioritize the requested statement, protected calls and explicit raises.
    # Ordinary calls early in the function can fail before the first guard.
    def priority(index):
        node, handlers, cleanup = rows[index]
        return (node.lineno != check_line,
                not (handlers or cleanup or isinstance(node, ast.Raise)), node.lineno)

    selected = sorted(range(len(rows)), key=priority)[:MAX_OPERATIONS]
    operations = []
    for index in sorted(selected, key=lambda i: rows[i][0].lineno):
        node, handlers, cleanup = rows[index]
        label = "raise" if isinstance(node, ast.Raise) else ast.unparse(node.func)
        operations.append({
            "line": node.lineno, "operation": label[:MAX_WIDTH],
            "handlers": handlers[:MAX_GUARDS], "cleanup": cleanup[:MAX_GUARDS],
            **({"truncated": True} if len(label) > MAX_WIDTH or
               max(len(handlers), len(cleanup)) > MAX_GUARDS else {}),
        })
    return operations, len(rows) > len(operations) or any(op.get("truncated") for op in operations)


def _line(source, number, coverage):
    text = source.lines[number - 1].rstrip()
    row = {"line": number, "text": text[:MAX_WIDTH]}
    if len(text) > MAX_WIDTH:
        row["truncated"] = True
    if coverage is not None:
        row["coverage"] = coverage.get(number, "unknown")
    return row


def _body_lines(fn):
    """Skip docstrings and nested code, including nested test helpers."""
    skip = set()
    for node in ast.walk(fn):
        if node is not fn and isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            skip.update(range(first, node.end_lineno + 1))
    start = fn.body[0].lineno
    if ast.get_docstring(fn, clean=False) is not None:
        start = fn.body[0].end_lineno + 1
    return set(range(start, fn.end_lineno + 1)) - skip


def _excerpt(source, fn, path, symbol, coverage, *, sites=None, check_line=None):
    numbers = _body_lines(fn)
    lines = {n for n in numbers if source.lines[n - 1].strip()
             and not source.lines[n - 1].lstrip().startswith("#")}
    important = {check_line}
    row = {"id": symbol, "file": path, "line": fn.lineno}
    if sites is not None:
        row.update(sites=sites[:MAX_SITES], total_sites=len(sites))
        important.update(s["line"] for s in row["sites"])
    else:
        row["operations"], row["operations_truncated"] = _operations(fn, check_line)
        important.update(op["line"] for op in row["operations"])
    if check_line is not None:
        if check_line not in lines:
            raise ValueError("Choose a source line inside the reviewed function body at Git HEAD.")
        row["check"] = _line(source, check_line, coverage)
        statements = _sites(fn, lambda node: isinstance(node, ast.stmt) and node.lineno == check_line)
        if len(statements) == 1:
            row["check"].update(statements[0])
    # Prefer control flow over ordinary statements if the preview is full.
    control = ("if ", "elif ", "else:", "return", "raise", "try:", "except", "finally:", "yield", "for ")

    important.add(max(lines, default=None))

    def priority(n):
        if n in important:
            return 0, n
        return (1 if source.lines[n - 1].lstrip().startswith(control) else 2), n

    selected = sorted(lines, key=priority)[:MAX_LINES]
    row["lines"] = [_line(source, n, coverage) for n in sorted(selected)]
    row["truncated"] = len(selected) < len(lines) or any(line.get("truncated") for line in row["lines"])
    return row


def _property_use(node, name, role):
    if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == "self" and node.attr == name):
        return False
    return isinstance(node.ctx, {"getter": ast.Load, "setter": ast.Store, "deleter": ast.Del}[role])


def _call(node, name, imports):
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name):
        return imports.get(node.func.id, node.func.id) == name
    return isinstance(node.func, ast.Attribute) and node.func.attr == name


def _incomplete(row):
    if row["truncated"] or row.get("operations_truncated"):
        return True
    sites = row.get("sites", [])
    if len(sites) < row.get("total_sites", 0):
        return True
    return any(
        site.get("guards_truncated") or any(g.get("truncated") for g in site.get("guards", []))
        for site in [*sites, row.get("check", {})]
    )


def _collect(commit, path, symbol, role, callers, coverage, check_line):
    src = _source(commit, path)
    local = symbol.removeprefix(_module(path))
    fn = src.functions.get((local, role)) if src else None
    if not fn:
        return {"status": "unavailable", "detail": "No readable, unique Python definition at this revision."}
    owner, _, name = local.rpartition(".")
    sources = {path: src}
    uses, unresolved = [], []

    def excerpt(source, func, file, key, **kwargs):
        data = coverage.get(file, {}) if coverage is not None else None
        return _excerpt(source, func, file, key, data, **kwargs)

    if role:
        # Attribute reads and writes have no CALLS edge. Keep them distinct from calls.
        for (key, accessor), method in src.functions.items():
            if method is fn or key.rpartition(".")[0] != owner:
                continue
            sites = _sites(method, lambda node: _property_use(node, name, role))
            if sites:
                uses.append((_module(path) + key, path, method, accessor, sites))
    else:
        for item in callers["items"]:
            file, key = item["file"], item["id"]
            if file not in sources:
                sources[file] = _source(commit, file)
            source = sources[file]
            matched = False
            if source:
                for (qualified, accessor), method in source.functions.items():
                    if _module(file) + qualified != key:
                        continue
                    sites = _sites(method, lambda node: _call(node, name, source.imports))
                    if sites:
                        uses.append((key, file, method, accessor, sites))
                        matched = True
            if not matched:
                unresolved.append(key)

    previews = []
    for key, file, method, accessor, sites in uses[:MAX_USES]:
        preview = excerpt(sources[file], method, file, key, sites=sites)
        if accessor:
            preview["accessor"] = accessor
        previews.append(preview)
    partial = bool(unresolved or len(uses) > len(previews) or
                   (not role and callers["total"] > len(callers["items"])))
    target = excerpt(src, fn, path, symbol, check_line=check_line)
    partial |= any(_incomplete(row) for row in [target, *previews])
    return {
        "status": "partial" if partial else "ok", "revision": commit.hexsha,
        "scope": SCOPE, "target": target, "uses": previews, "unresolved": unresolved,
        "omitted_uses": len(uses) - len(previews),
        "kind": f"same_class_{role}" if role else "indexed_call",
    }


def review_paths(repo: Path, path, symbol, history, callers, coverage=None, check_line=None):
    revision = history.get("revision")
    if not revision:
        return {"status": "unavailable", "detail": "Git revision unavailable."}
    data = coverage_lines(coverage, revision)
    try:
        with Repo(repo) as git:
            result = _collect(git.commit(revision), path, symbol, history["accessor"],
                              callers, data, check_line)
    except (BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError,
            OSError, RecursionError):
        return {"status": "unavailable", "detail": "Cannot inspect committed source."}
    if coverage is not None:
        result["coverage_scope"] = (
            "Reported line hits only. Verify the checkout and isolate the intended test. "
            "A hit cannot prove which branch ran or what the test asserted."
        )
    return result
