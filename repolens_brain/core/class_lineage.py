"""Corroborate top-level class renames using unchanged members and import edits."""

import ast
from collections import Counter
from copy import copy, deepcopy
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


def _owner_body(fn, owner, other):
    """Normalize explicit super calls and constructors only in a simple, unshadowed method."""
    if (not fn.args.args or fn.args.args[0].arg != "self" or fn.decorator_list
            or any(isinstance(x, (ast.ClassDef, ast.Lambda, ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal,
                                  ast.Match, ast.ExceptHandler, ast.comprehension))
                   or (isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x is not fn)
                   or (isinstance(x, ast.arg) and x.arg in (owner, other, "super"))
                   or (isinstance(x, ast.Name) and (x.id == other or (
                       x.id in (owner, "super", "self") and not isinstance(x.ctx, ast.Load))))
                   for x in ast.walk(fn))):
        return None
    tree = deepcopy(fn)
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
            continue
        if call.func.id == owner:
            call.func.id = "<class>"
        elif (call.func.id == "super" and len(call.args) == 2 and not call.keywords
              and isinstance(call.args[0], ast.Name) and call.args[0].id == owner
              and isinstance(call.args[1], ast.Name) and call.args[1].id == "self"):
            call.args[0].id = "<class>"
    return ast.dump(tree)


def _binding(tree, source, destination):
    """Find one explicit preservation of the old public name after the class."""
    hits = []
    for stmt in tree.body:
        if not isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            continue
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        if any(isinstance(t, ast.Name) and t.id == source for t in targets):
            if len(targets) != 1 or stmt.lineno <= destination.end_lineno:
                return None
            hits.append(stmt.value)
    if len(hits) != 1:
        return None
    for child in tree.body:
        if child is destination:
            continue
        if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if child.name in (source, destination.name):
                return None
            continue
        if isinstance(child, (ast.Import, ast.ImportFrom)) and any(
                (item.asname or item.name.split(".")[0]) in (source, destination.name, "*")
                for item in child.names):
            return None
        if any(isinstance(n, ast.Name) and n.id == destination.name and not isinstance(n.ctx, ast.Load)
               for n in ast.walk(child)):
            return None
    value, = hits
    if isinstance(value, ast.Name) and value.id == destination.name:
        return "alias"
    if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
            and value.func.id == destination.name and not value.args and not value.keywords):
        return "instance"
    return None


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
    removed, added, files = {}, {}, {}
    for filename, before, after in modules:
        files[filename] = before, after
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

    @lru_cache(maxsize=None)
    def shared(a, b):
        left, x = fingerprint(a)
        right, y = fingerprint(b)
        keys = x.keys() & y.keys()
        common = sorted(k for k in keys if x[k] == y[k])
        if left != right:
            return [], []
        if a.name != b.name and len(keys) >= 2:
            def changed(cls, other):
                remaining = keys.difference(common)
                return {m.name: _owner_body(m, cls.name, other.name) for m in cls.body
                        if getattr(m, "name", None) in remaining
                        and isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))}
            prior, current = changed(a, b), changed(b, a)
            normalized = sorted(k for k, value in prior.items() if value and value == current.get(k))
        else:
            normalized = []
        return common + normalized, normalized

    sources = []
    for key, node in removed.items():
        members, normalized = shared(node, added[dst])
        if len(members) >= 2:
            sources.append((key, node, members, normalized))
    if not sources:
        # Header edits prevent inference. Keep a boundary warning for substantial shared classes.
        for (filename, _), old in removed.items():
            if filename == path:
                left, right = fingerprint(old)[1], fingerprint(added[dst])[1]
                if sum(left[k] == right[k] for k in left.keys() & right.keys()) >= 2:
                    return None, "Possible class predecessor with a changed header. Verify the parent diff."
        return None, None
    if len(sources) != 1:
        return None, "Multiple possible class predecessors."
    src, node, members, normalized = sources[0]
    if any(key != dst and len(shared(node, other)[0]) >= 2 for key, other in added.items()):
        return None, "Multiple possible class destinations."
    witness = _import_change(modules, src, dst)
    binding = _binding(files[path][1], node.name, added[dst]) if src[0] == path else None
    if src[0] == path and node.name != owner:
        # An unchanged reference to the removed owner may now denote an unrelated object.
        if any(isinstance(n, ast.Name) and n.id == node.name for fn in added[dst].body
               if getattr(fn, "name", None) in members for n in ast.walk(fn)):
            return None, "Member still references the former class name."
    if normalized and (src[0] != path or (not binding and len(normalized) < 3)):
        return None, "Possible class change without independent owner evidence."
    if not witness and not binding and (src[0] != path or len(members) < 3):
        return None, "Possible class predecessor without a matching import change."
    return (src[0], node, members, witness, normalized, binding), None
