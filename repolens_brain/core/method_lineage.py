"""Validate receiver changes against declarations and retained call sites."""

import ast
from copy import copy, deepcopy
from pathlib import PurePosixPath


def _body(fn):
    return fn.body[1:] if ast.get_docstring(fn, clean=False) is not None else fn.body


def _registry_lookup(stmt, key):
    # item = getattr(self.registry, key)
    if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name) and isinstance(stmt.value, ast.Call)):
        call = stmt.value
        if (isinstance(call.func, ast.Name) and call.func.id == "getattr"
                and not call.keywords and len(call.args) == 2):
            obj, field = call.args
            if (isinstance(obj, ast.Attribute) and isinstance(obj.value, ast.Name)
                    and obj.value.id == "self" and isinstance(field, ast.Name) and field.id == key):
                return stmt.targets[0].id, obj.attr
    return None


def _receiver_body(body, receiver):
    # No nested bindings, reassignment, or capture of an existing local.
    tree = ast.Module(body=body, type_ignores=[])
    nodes = list(ast.walk(tree))
    if not any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
               and n.value.id == receiver for n in nodes):
        return None
    if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef,
                          ast.comprehension, ast.ImportFrom, ast.Import, ast.Global, ast.Nonlocal,
                          ast.ExceptHandler, ast.Match)) for n in nodes):
        return None
    if any(isinstance(n, ast.Name) and n.id == receiver and not isinstance(n.ctx, ast.Load)
           for n in nodes):
        return None
    tree = deepcopy(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == receiver:
            node.id = "<receiver>"
    return ast.dump(tree)


def method_shape(old, new):
    """Return a transformation only when both bodies agree after receiver substitution."""
    src, dst = old.definition, new.definition
    if (not src.owner or dst.owner is None or src.owner == dst.owner or old.key[1] or new.key[1]
            or max(len(src.syntax), len(dst.syntax)) > 60_000):
        return None
    left, right = src.node, dst.node
    if (type(left) is not type(right) or left.decorator_list or right.decorator_list
            or getattr(left, "type_params", ()) or getattr(right, "type_params", ())):
        return None
    a, b = copy(left.args), copy(right.args)
    if (a.posonlyargs or b.posonlyargs or len(a.args) <= len(a.defaults) or len(b.args) <= len(b.defaults)
            or a.args[0].arg != "self"):
        return None
    receiver = b.args[0].arg
    a.args, b.args = a.args[1:], b.args[1:]
    before, after = _body(left), _body(right)
    source_name = "self"
    registry = None
    if dst.owner:
        if receiver != "self" or left.name != right.name:
            return None
        if len(a.args) == len(b.args) + 1 and before:
            lookup = _registry_lookup(before[0], a.args[0].arg)
            if not lookup:
                return None
            source_name, registry = lookup
            a.args, before = a.args[1:], before[1:]
            if any(isinstance(n, ast.Name) and n.id in ("self", left.args.args[1].arg)
                   for stmt in before for n in ast.walk(stmt)):
                return None
    elif after and isinstance(after[0], ast.Assert):
        guard = ast.parse(f"assert isinstance({receiver}, {src.owner})").body[0]
        if ast.dump(after[0]) != ast.dump(guard):
            return None
        after = after[1:]
    if ast.dump(a) != ast.dump(b):
        return None
    body = _receiver_body(before, source_name)
    if body and body == _receiver_body(after, receiver):
        return ("function" if not dst.owner else "method", registry)
    return None


def _imported(tree, filename, destination, name):
    """Resolve a direct absolute or package-relative from-import without importing code."""
    module = destination[:-3].replace("/", ".").removesuffix(".__init__")
    found = []
    for stmt in tree.body:
        if not isinstance(stmt, ast.ImportFrom):
            continue
        source = stmt.module or ""
        if stmt.level:
            parts = PurePosixPath(filename).parts
            if stmt.level > len(parts):
                continue
            source = ".".join((*parts[:-stmt.level], source)).rstrip(".")
        if source in (module, module.removeprefix("src.")):
            found.extend(a for a in stmt.names if a.name == name and not a.asname)
    return found[0] if len(found) == 1 else None


def _calls(fn):
    """Compare direct calls in the same local expression context."""
    stack = list(fn.body)
    while stack:
        parent = stack.pop()
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        for item in ast.iter_child_nodes(parent):
            stack.append(item)
            if not isinstance(item, ast.Call):
                continue
            if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr, ast.Await)):
                field = "value"
            elif isinstance(parent, ast.Compare):
                field = "left"
            elif isinstance(parent, ast.Assert):
                field = "test"
            else:
                continue
            if getattr(parent, field) is item:
                context = copy(parent)
                setattr(context, field, ast.Constant(None))
                yield ast.dump(context), item


def _expected(call, old, new, registry):
    if not isinstance(call.func, ast.Attribute) or call.func.attr != old.definition.node.name:
        return None
    obj = call.func.value
    result = copy(call)
    if registry:
        if (not isinstance(obj, ast.Name) or not call.args or not isinstance(call.args[0], ast.Constant)
                or not isinstance(call.args[0].value, str) or not call.args[0].value.isidentifier()):
            return None
        container = ast.Attribute(obj, registry, ast.Load())
        receiver = ast.Attribute(container, call.args[0].value, ast.Load())
        result.func = ast.Attribute(receiver, call.func.attr, ast.Load())
        result.args = call.args[1:]
    elif new.definition.owner:
        if not (isinstance(obj, ast.Call) and isinstance(obj.func, ast.Name)
                and obj.func.id == old.definition.owner):
            return None
        constructor = copy(obj)
        constructor.func = ast.Name(new.definition.owner, ast.Load())
        result.func = ast.Attribute(constructor, call.func.attr, ast.Load())
    else:
        if not isinstance(obj, ast.Name):
            return None
        result.func = ast.Name(new.definition.node.name, ast.Load())
        result.args = [obj, *call.args]
    return ast.dump(result)


def method_caller(old, new, shape, changes, references):
    """Require an actual call replacement, never a call that was already present."""
    mode, registry = shape
    for path, before, after, prior, current in changes:
        imported = False
        if mode == "function":
            name = new.definition.node.name
            binding = new.definition.node
            if path != new.path:
                binding = _imported(after, path, new.path, name)
                if binding is None:
                    continue
                imported = True
            if not references(after, name, binding) or references(before, name) != []:
                continue
        elif not registry and (path != old.path or path != new.path):
            continue
        for key in sorted(prior.keys() & current.keys(), key=lambda k: (k[0], k[1] or "")):
            left, right = prior[key], current[key]
            if any(sum(1 for _ in ast.walk(fn)) > 2000 for fn in (left, right)):
                continue
            old_calls = list(_calls(left))
            expected = [((ctx, ast.dump(call)), (ctx, code)) for ctx, call in old_calls
                        if (code := _expected(call, old, new, registry))]
            if not expected:
                continue
            was = {(ctx, ast.dump(call)) for ctx, call in old_calls}
            now = {(ctx, ast.dump(call)) for ctx, call in _calls(right)}
            if any(origin not in now and destination in now and destination not in was
                   for origin, destination in expected):
                return f"{path} ({key[0]})", imported
    return None
