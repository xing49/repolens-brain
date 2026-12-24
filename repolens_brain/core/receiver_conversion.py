"""Evidence for adding or removing an instance receiver."""

import ast
from copy import copy, deepcopy

from repolens_brain.core.method_lineage import _body, _calls, _imported


def _args(fn, *, receiver=False, drop_last=False):
    args = copy(fn.args)
    if args.posonlyargs:
        return None
    if receiver and (not args.args or args.args[0].arg != "self" or len(args.args) <= len(args.defaults)):
        return None
    if drop_last and (args.defaults or not args.args):
        return None
    args.args = args.args[int(receiver): -1 if drop_last else None]
    return ast.dump(args)


def _option_rewrite(function, method):
    """Only one use of a trailing mapping is allowed, with an unchanged option name."""
    if _args(function, drop_last=True) != _args(method, receiver=True):
        return None
    parameter = function.args.args[-1].arg
    body = deepcopy(ast.Module(body=_body(function), type_ignores=[]))
    refs = [n for n in ast.walk(body) if isinstance(n, ast.Name) and n.id == parameter]
    if len(refs) != 1:
        return None
    calls = [n for n in ast.walk(body) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.value is refs[0] and n.func.attr == "get"]
    if len(calls) != 1:
        return None
    call = calls[0]
    if (call.keywords or len(call.args) not in (1, 2) or not isinstance(call.args[0], ast.Constant)
            or not isinstance(call.args[0].value, str)
            or (len(call.args) == 2 and not isinstance(call.args[1], ast.Constant))):
        return None
    result = ast.Module(body=_body(method), type_ignores=[])
    attrs = [n for n in ast.walk(result) if isinstance(n, ast.Attribute) and n.attr == call.args[0].value
             and isinstance(n.value, ast.Attribute) and isinstance(n.value.value, ast.Name)
             and n.value.value.id == "self"]
    if len(attrs) != 1:
        return None

    class Substitute(ast.NodeTransformer):
        def visit_Call(self, node):
            return attrs[0] if node is call else self.generic_visit(node)

    if ast.dump(Substitute().visit(body)) == ast.dump(result):
        return attrs[0].value.attr
    return None


def conversion(old, new, *, allow_rewrite=False):
    """Return the method, function and any configuration receiver to check in the caller."""
    a, b = old.definition, new.definition
    if (a.owner is None or b.owner is None or bool(a.owner) == bool(b.owner)
            or old.key[1] or new.key[1] or max(len(a.syntax), len(b.syntax)) > 60_000):
        return None
    member, free = (old, new) if a.owner else (new, old)
    method, function = member.definition.node, free.definition.node
    if (type(method) is not type(function) or method.decorator_list or function.decorator_list
            or getattr(method, "type_params", ()) or getattr(function, "type_params", ())
            or (method.returns and ast.dump(method.returns)) != (function.returns and ast.dump(function.returns))
            or _args(method, receiver=True) is None or _args(function) is None):
        return None
    if _args(method, receiver=True) == _args(function):
        if allow_rewrite and member is new and old.path == new.path:
            return member, free, None
        body = _body(method)
        if not body or (len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Raise, ast.Expr))):
            return None
        if len(body) == 1 and isinstance(body[0], ast.Return) and (
                body[0].value is None or isinstance(body[0].value, ast.Constant)):
            return None
        if any(isinstance(n, ast.Name) and n.id == "self" for stmt in body for n in ast.walk(stmt)):
            return None
        if [ast.dump(s) for s in body] == [ast.dump(s) for s in _body(function)]:
            return member, free, None
    elif member is new:
        option = _option_rewrite(function, method)
        if option:
            return member, free, option
    return None


def _redirected(member_fn, free_fn, member, free, option):
    """Preserve call arguments, keywords and surrounding expression."""
    expected = set()
    for ctx, call in _calls(member_fn):
        fn = call.func
        if (isinstance(fn, ast.Attribute) and fn.attr == member.definition.node.name
                and isinstance(fn.value, ast.Name) and fn.value.id == "self"):
            expected.add((ctx, ast.dump(ast.Call(ast.Name(free.key[0], ast.Load()), call.args, call.keywords))))
    if not expected:
        return False
    for ctx, call in _calls(free_fn):
        if not isinstance(call.func, ast.Name) or call.func.id != free.key[0]:
            continue
        if option:
            if not call.args:
                continue
            last = call.args[-1]
            if isinstance(last, ast.Attribute) and isinstance(last.value, ast.Attribute):
                last = last.value
            if not (isinstance(last, ast.Attribute) and last.attr == option
                    and isinstance(last.value, ast.Name) and last.value.id == "self"):
                continue
            call = copy(call)
            call.args = call.args[:-1]
        if (ctx, ast.dump(call)) in expected:
            return True
    return False


def _local_import(fn, path, destination, name):
    # Only accept a local import followed directly by a use in the same suite.
    for block in ast.walk(fn):
        body = getattr(block, "body", None)
        if not isinstance(body, list):
            continue
        for previous, current in zip(body, body[1:]):
            if isinstance(previous, ast.ImportFrom) and any(
                    isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
                    for n in ast.walk(current)):
                return _imported(ast.Module(body=[previous], type_ignores=[]), path, destination, name)
    return None


def _forwards(tree, path, stub, new, references):
    body = _body(stub)
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    call = body[0].value
    if (not isinstance(call, ast.Call) or call.keywords or not isinstance(call.func, ast.Attribute)
            or not isinstance(call.func.value, ast.Name) or call.func.attr != new.key[0]):
        return False
    module = call.func.value.id
    parent, _, leaf = new.path[:-3].rpartition("/")
    if leaf != module or not references(stub, module):
        return False
    if parent:
        binding = _imported(tree, path, parent + "/__init__.py", module)
    else:
        imports = [a for s in tree.body if isinstance(s, ast.Import) for a in s.names
                   if a.name == module and a.asname is None]
        binding = imports[0] if len(imports) == 1 else None
    args = [ast.Name(a.arg, ast.Load()) for a in stub.args.args[1:]]
    return binding is not None and [ast.dump(a) for a in call.args] == [ast.dump(a) for a in args]


def witness(shape, old, modules, changes, removed, added, references):
    member, free, option = shape
    to_function = member is old
    side = 2 if to_function else 1
    tree = next((row[side] for row in modules if row[0] == free.path), None)
    name = free.key[0]
    if tree is None or references(tree, name, free.definition.node) is None:
        return None
    for path, before, after, previous, current in changes:
        if path != member.path:
            continue
        members, functions = (previous, current) if to_function else (current, previous)
        for key in sorted(members.keys() & functions.keys(), key=lambda k: (k[0], k[1] or "")):
            if key[0].rpartition(".")[0] != member.definition.owner:
                continue
            left, right = members[key], functions[key]
            if not _redirected(left, right, member, free, option):
                continue
            imported = path != free.path
            if imported:
                caller_tree = after if to_function else before
                binding = _imported(caller_tree, path, free.path, name) or _local_import(right, path, free.path, name)
                if not binding or not references(caller_tree, name, binding):
                    continue
            return f"{path} ({key[0]})", imported
    # Both caller and callee left the same class. Require corresponding names,
    # compatible signatures and shared statements in the caller as well.
    if to_function and references(tree, name, free.definition.node):
        moved = []
        for path, _, after, previous, current in changes:
            if path != member.path:
                continue
            for key in previous.keys() & current.keys():
                if key[0].rpartition(".")[0] != member.definition.owner:
                    continue
                prior, stub = previous[key], current[key]
                for candidate in added:
                    if candidate is free or candidate.path != free.path or candidate.definition.owner != "":
                        continue
                    dest = candidate.definition.node
                    if (prior.name.lstrip("_") == dest.name.lstrip("_") and type(prior) is type(dest)
                            and not prior.decorator_list and not stub.decorator_list and not dest.decorator_list
                            and _args(prior, receiver=True) == _args(stub, receiver=True) == _args(dest)
                            and _args(dest) is not None and _forwards(after, path, stub, candidate, references)
                            and _redirected(prior, dest, member, free, None)):
                        moved.append((f"{path} ({key[0]}) → {free.path} ({dest.name})", True))
        for prior in removed:
            if prior is member or prior.path != member.path or prior.definition.owner != member.definition.owner:
                continue
            for current in added:
                if current is free or current.path != free.path or current.definition.owner != "":
                    continue
                a, b = prior.definition.node, current.definition.node
                if (a.name.lstrip("_") == b.name.lstrip("_") and type(a) is type(b)
                        and not a.decorator_list and not b.decorator_list
                        and _args(a, receiver=True) is not None and _args(a, receiver=True) == _args(b)
                        and _redirected(a, b, member, free, None)
                        and len(prior.local_anchors & current.local_anchors) >= 2):
                    moved.append((f"{prior.path} ({prior.key[0]}) → {current.path} ({current.key[0]})", False))
        if len(moved) == 1:
            return moved[0]
    return None
