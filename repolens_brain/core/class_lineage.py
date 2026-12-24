"""Corroborate top-level class renames using unchanged members and import edits."""

import ast
from collections import Counter
from copy import copy
from functools import lru_cache
from pathlib import PurePosixPath


def classes(tree):
    if tree is None:
        return {}
    declarations = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    counts = Counter(n.name for n in declarations)
    return {n.name: n for n in declarations if counts[n.name] == 1}


def _members(node):
    # Count an accessor family at most once and ignore duplicated overloads.
    methods = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    counts = Counter(n.name for n in methods)
    result = {}
    for fn in methods:
        if counts[fn.name] != 1:
            continue
        body = fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body
        if len(body) == 1:
            stmt = body[0]
            if isinstance(stmt, (ast.Pass, ast.Raise)):
                continue
            if isinstance(stmt, (ast.Expr, ast.Return)) and (
                    stmt.value is None or isinstance(stmt.value, ast.Constant)):
                continue
        if body:
            result[fn.name] = ast.dump(fn)
    return result


def _header(node):
    header = copy(node)
    header.name = ""
    header.body = []
    return ast.dump(header)


def _imports(tree, filename, name):
    """Retain lexical scope and import alias. Ignore re-exports from unrelated paths."""
    def walk(node, scope):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope += (node.name,)
        if isinstance(node, ast.ImportFrom):
            path = node.module or ""
            if node.level:
                parts = PurePosixPath(filename).parts
                if node.level > len(parts):
                    return
                path = ".".join((*parts[:-node.level], path)).rstrip(".")
            for item in node.names:
                if item.name == name or item.asname == name or item.name == "*":
                    yield scope, path, item.name, item.asname
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.expr):
                yield from walk(child, scope)
    return list(walk(tree, ()))


def _import_change(modules, src, dst):
    def matching(tree, file, key):
        path, name = key
        hits = _imports(tree, file, name)
        module = path[:-3].replace("/", ".").removesuffix(".__init__")
        if len(hits) == 1:
            scope, origin, symbol, alias = hits[0]
            if origin in (module, module.removeprefix("src.")) and symbol == name:
                return scope, alias
        return None

    for file, before, after in modules:
        if before is None or after is None:
            continue
        old = matching(before, file, src)
        if old is not None and old == matching(after, file, dst):
            if src[1] != dst[1] and (_imports(before, file, dst[1]) or _imports(after, file, src[1])):
                continue
            return file
    return None


def class_transition(modules, path, owner):
    """Find a one-to-one class transition before using it for any member."""
    removed, added = {}, {}
    for filename, before, after in modules:
        left, right = classes(before), classes(after)
        for name in left.keys() - right.keys():
            removed[filename, name] = left[name]
        for name in right.keys() - left.keys():
            added[filename, name] = right[name]
    dst = path, owner
    if dst not in added or not removed:
        return None, None

    @lru_cache(maxsize=None)
    def fingerprint(node):
        return _header(node), _members(node)

    def shared(a, b):
        left, x = fingerprint(a)
        right, y = fingerprint(b)
        if left != right:
            return []
        return sorted(k for k in x.keys() & y.keys() if x[k] == y[k])

    sources = []
    for key, node in removed.items():
        members = shared(node, added[dst])
        if len(members) >= 2:
            sources.append((key, node, members))
    if not sources:
        return None, None
    if len(sources) != 1:
        return None, "Multiple possible class predecessors."
    src, node, members = sources[0]
    if any(key != dst and len(shared(node, other)) >= 2 for key, other in added.items()):
        return None, "Multiple possible class destinations."
    witness = _import_change(modules, src, dst)
    if not witness and (src[0] != path or len(members) < 3):
        return None, "Possible class predecessor without a matching import change."
    return (src[0], node, members, witness), None
