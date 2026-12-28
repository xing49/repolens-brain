"""Edited function/method transitions verified against the immediate parent."""

import ast
from copy import copy, deepcopy

from repolens_brain.core.method_lineage import _body, _imported
from repolens_brain.core.receiver_conversion import _args, _redirected, conversion


def _name(node, name):
    return isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)


def _attr(node, owner, name):
    return isinstance(node, ast.Attribute) and node.attr == name and _name(node.value, owner)


def _same(left, right):
    return ast.dump(left) == ast.dump(right)


def _block(fn):
    return ast.Module(body=_body(fn), type_ignores=[])


def _simple(fn):
    return not any(isinstance(n, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                   ast.Global, ast.Nonlocal, ast.Import, ast.ImportFrom, ast.NamedExpr))
                   for n in ast.walk(_block(fn)))


def _single_arg(fn):
    args = fn.args
    if (len(args.args) == 1 and not args.posonlyargs and not args.kwonlyargs and not args.defaults
            and not args.vararg and not args.kwarg):
        return args.args[0]
    return None


def _static_shape(method, free):
    """Allow a single return guarded against ValueError or a leading availability check."""
    param, arg = _single_arg(method), _single_arg(free)
    if not param or not arg or not param.arg.lstrip("_") or param.arg.lstrip("_") != arg.arg:
        return None
    renamed = copy(param)
    renamed.arg = arg.arg
    if not _same(renamed, arg):
        return None
    left, right = _block(method), _block(free)
    if len(left.body) < 2 or len(right.body) < 2:
        return None
    guard = right.body[0]
    if (method.name == free.name and param.arg == arg.arg and isinstance(guard, ast.If)
            and not guard.orelse and len(guard.body) == 1 and isinstance(guard.body[0], ast.Return)
            and isinstance(guard.body[0].value, ast.Constant) and guard.body[0].value.value is None
            and isinstance(guard.test, ast.Compare) and isinstance(guard.test.left, ast.Name)
            and len(guard.test.ops) == 1 and isinstance(guard.test.ops[0], ast.Is)
            and isinstance(guard.test.comparators[0], ast.Constant) and guard.test.comparators[0].value is None
            and any(isinstance(n, ast.Attribute) and _name(n.value, guard.test.left.id) for n in ast.walk(left))
            and _same(left, ast.Module(right.body[1:], []))):
        return "precomputed"

    class Guard(ast.NodeTransformer):
        count = 0

        def visit_With(self, node):
            if (len(node.items) == len(node.body) == 1 and isinstance(node.body[0], ast.Return)
                    and node.items[0].optional_vars is None
                    and _same(node.items[0].context_expr, ast.parse("suppress(ValueError)", mode="eval").body)):
                self.count += 1
                return node.body[0]
            return node

    if any(isinstance(n, ast.Name) and (
            (n.id == arg.arg and arg.arg != param.arg) or (n.id == param.arg and not isinstance(n.ctx, ast.Load)))
            for n in ast.walk(left)):
        return None
    left = deepcopy(left)
    for n in ast.walk(left):
        if _name(n, param.arg):
            n.id = arg.arg
    strip = Guard()
    if _same(left, strip.visit(deepcopy(right))) and strip.count == 1:
        return "guarded"
    return None


def shape(old, new):
    a, b = old.definition, new.definition
    if (a.owner is None or b.owner is None or bool(a.owner) == bool(b.owner)
            or old.key[1] or new.key[1] or max(len(a.syntax), len(b.syntax)) > 60_000):
        return None
    method, free = (a.node, b.node) if a.owner else (b.node, a.node)
    if (type(method) is not type(free) or free.decorator_list or getattr(method, "type_params", ())
            or getattr(free, "type_params", ()) or not _simple(method) or not _simple(free)
            or (method.returns and ast.dump(method.returns)) != (free.returns and ast.dump(free.returns))):
        return None
    if a.owner and len(method.decorator_list) == 1 and _name(method.decorator_list[0], "staticmethod"):
        return _static_shape(method, free)
    if (a.owner or method.decorator_list or method.name != free.name or _args(method, receiver=True) is None
            or method.args.args[0].annotation or any(arg.arg == "self" for arg in free.args.args)
            or _args(free) is None or len(_body(method)) < 2):
        return None
    if old.path == new.path and _args(method, receiver=True) == _args(free):
        return "callback"
    if old.path != new.path and free.args.args and _args(method, receiver=True) == _args_after_first(free):
        return "registered"
    return None


def _callback(old, new, removed, added, before, references):
    # A helper passed as a value must migrate independently with its entire body intact.
    original = _block(old.definition.node)
    if any(isinstance(n, ast.Name) and n.id == "self" for n in ast.walk(original)):
        return False
    for helper in removed:
        if helper.path != old.path or helper is old or helper.definition.owner != "":
            continue
        name = helper.key[0]
        if sum(_name(n, name) for n in ast.walk(original)) != 1:
            continue
        destinations = [c for c in added if c.path == new.path and c.definition.owner == new.definition.owner
                        and c.definition.node.name == name and conversion(helper, c)]
        if len(destinations) != 1 or not references(before, name, helper.definition.node):
            continue
        rewritten = deepcopy(original)
        for call in ast.walk(rewritten):
            if isinstance(call, ast.Call):
                for i, arg in enumerate(call.args):
                    if _name(arg, name):
                        call.args[i] = ast.Attribute(ast.Name("self", ast.Load()), name, ast.Load())
        if not _same(original, rewritten) and _same(rewritten, _block(new.definition.node)):
            return True
    return False


def _bound_call(before, after, name, *, consumes_self=False):
    """Match one entire surrounding statement, including assignments and comprehensions."""
    if (not _simple(before) or not _simple(after) or _args(before, receiver=True) is None
            or _args(before, receiver=True) != _args(after, receiver=True)
            or any(isinstance(n, ast.Name) and n.id == "self" and not isinstance(n.ctx, ast.Load)
                   for fn in (before, after) for n in ast.walk(fn))):
        return False
    expected = {ast.dump(s) for s in _body(after)}
    for stmt in _body(before):
        changed = deepcopy(stmt)
        calls = [n for n in ast.walk(changed) if isinstance(n, ast.Call) and _name(n.func, name)]
        if len(calls) != 1:
            continue
        call, = calls
        if consumes_self:
            if not call.args or not _name(call.args[0], "self"):
                continue
            call.args = call.args[1:]
        call.func = ast.Attribute(ast.Name("self", ast.Load()), name, ast.Load())
        if ast.dump(changed) in expected:
            return True
    return False


def _guarded(old, new, changes, tree, references):
    binding = _imported(tree, new.path, "contextlib.py", "suppress")
    if not binding or not references(tree, "suppress", binding) or references(tree, "ValueError") is None:
        return None
    for path, _, after, prior, current in changes:
        if path != old.path:
            continue
        if path != new.path:
            name = new.key[0]
            binding = _imported(after, path, new.path, name)
            if not binding or not references(after, name, binding):
                continue
        for key in sorted(prior.keys() & current.keys(), key=str):
            if key[0].rpartition(".")[0] == old.definition.owner and _redirected(
                    prior[key], current[key], old, new, None):
                return f"{path} ({key[0]})", "Static helper extracted with a ValueError guard."
    return None



def _registered(old, new, removed, added, before, after, references):
    """A module function previously installed as a method moved alongside its caller."""
    owner = new.definition.owner
    fn = old.definition.node
    arg = fn.args.args[0]
    annotation = arg.annotation
    if not isinstance(annotation, ast.Attribute) or annotation.attr != owner or not isinstance(annotation.value, ast.Name):
        return None
    alias = annotation.value.id
    source = new.path[:-3].replace("/", ".").removeprefix("src.")
    imports = [item for stmt in before.body if isinstance(stmt, ast.ImportFrom) and not stmt.level
               for item in stmt.names if not item.asname and item.name == alias
               and source in (f"{stmt.module}.{alias}", f"{stmt.module}.{alias}." + source.split(".")[-1])]
    if len(imports) != 1 or references(before, alias, imports[0]) is None or arg.arg == alias:
        return None
    if _args(new.definition.node, receiver=True) != _args_after_first(fn):
        return None
    body = deepcopy(_block(fn))
    for node in ast.walk(body):
        if isinstance(node, ast.Name):
            if node.id == "self" or (node.id == arg.arg and not isinstance(node.ctx, ast.Load)):
                return None
            if node.id == arg.arg:
                node.id = "self"
    # Only shorten a type reference defined in the destination module.
    types = {s.name: s for s in after.body if isinstance(s, ast.ClassDef)}
    resolved = set()

    class LocalType(ast.NodeTransformer):
        def visit_Attribute(self, node):
            if (_name(node.value, alias) and node.attr in types and isinstance(node.ctx, ast.Load)
                    and references(after, node.attr, types[node.attr]) is not None):
                resolved.add(node.attr)
                return ast.Name(node.attr, ast.Load())
            return self.generic_visit(node)

    if not _same(LocalType().visit(body), _block(new.definition.node)) or not resolved:
        return None
    # Find the unique former assignment namespace.Class.method = caller.
    assignments = [s for s in before.body if isinstance(s, ast.Assign) and len(s.targets) == 1
                   and isinstance(s.targets[0], ast.Attribute) and _same(s.targets[0].value, annotation)
                   and isinstance(s.value, ast.Name)]
    for stmt in assignments:
        key = owner + "." + stmt.targets[0].attr
        prior = [c.definition.node for c in removed if c.path == old.path and c.key == (stmt.value.id, None)]
        moved = [c.definition.node for c in added if c.path == new.path and c.key == (key, None)]
        if len(prior) != 1 or len(moved) != 1:
            continue
        left, right = prior[0], moved[0]
        if (not left.args.args or left.args.args[0].annotation is None
                or not _same(left.args.args[0].annotation, annotation)
                or _args(left, receiver=True) is None or _args(left, receiver=True) != _args(right, receiver=True)
                or not references(before, left.name, left)
                or sum(t.targets[0].attr == right.name for t in assignments) != 1):
            continue
        if _bound_call(left, right, fn.name, consumes_self=True):
            return f"{old.path} ({left.name}) → {new.path} ({key})", "First argument became self in a registered caller."
    return None


def _args_after_first(fn):
    args = copy(fn.args)
    if len(args.args) <= len(args.defaults):
        return None
    args.args = args.args[1:]
    return ast.dump(args)


def _precomputed(old, new, removed, after, changes, references):
    """Follow a static factory through executor dispatch to eager module constants."""
    if old.path != new.path:
        return None
    name, owner = new.key[0], old.definition.owner
    values = {}
    for stmt in after.body:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
                and isinstance(stmt.value, ast.Call) and _name(stmt.value.func, name)):
            continue
        call = stmt.value
        if (len(call.args) != 1 or call.keywords or not isinstance(call.args[0], ast.Constant)
                or type(call.args[0].value) is not bool or references(after, stmt.targets[0].id, stmt.targets[0]) is None):
            return None
        values[stmt.targets[0].id] = call.args[0].value
    if len(values) != 2 or set(values.values()) != {False, True}:
        return None
    for wrapper in removed:
        fn = wrapper.definition.node
        if (wrapper.path != old.path or wrapper.definition.owner != owner or fn.decorator_list
                or not isinstance(fn, ast.AsyncFunctionDef) or _args(fn, receiver=True) != _args(new.definition.node)):
            continue
        arg = fn.args.args[1].arg
        calls = [n.value for n in ast.walk(fn) if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)]
        if not any(isinstance(c.func, ast.Attribute) and c.func.attr == "run_in_executor" and not c.keywords
                   and len(c.args) == 3 and isinstance(c.args[0], ast.Constant) and c.args[0].value is None
                   and _attr(c.args[1], "self", name) and _name(c.args[2], arg) for c in calls):
            continue
        for path, _, _, previous, current in changes:
            if path != old.path:
                continue
            for key in sorted(previous.keys() & current.keys(), key=str):
                if key[0].rpartition(".")[0] != owner:
                    continue
                prior, now = previous[key], current[key]
                if not isinstance(prior, ast.AsyncFunctionDef) or not isinstance(now, ast.FunctionDef):
                    continue
                if (not _same(prior.args, now.args) or _args(prior, receiver=True) is None
                        or not _simple(prior) or not _simple(now)):
                    continue
                block = deepcopy(_block(now))
                seen = set()
                for stmt in ast.walk(block):
                    if isinstance(stmt, ast.Return) and isinstance(stmt.value, ast.Name) and stmt.value.id in values:
                        flag = values[stmt.value.id]
                        seen.add(flag)
                        method = ast.Attribute(ast.Name("self", ast.Load()), fn.name, ast.Load())
                        stmt.value = ast.Await(ast.Call(method, [ast.Constant(flag)], []))
                if len(seen) == 2 and _same(block, _block(prior)):
                    return (f"{path} ({key[0]})", f"Static factory gained a None guard. Both branches of "
                            f"{fn.name} now use precomputed values. Check initialization timing.")
    return None


def assignment(old, new, modules):
    """Match a former module-level method installation, even if the method was renamed."""
    if (old.definition.owner != "" or not new.definition.owner or old.key[1] or new.key[1]
            or max(len(old.definition.syntax), len(new.definition.syntax)) > 60_000):
        return None
    fn, method = old.definition.node, new.definition.node
    if fn.name == method.name or fn.name.lstrip("_") != method.name.lstrip("_"):
        return None
    before = next((a for path, a, _ in modules if path == old.path), None)
    if before is None:
        return None
    for stmt in before.body:
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and _name(stmt.value, fn.name)):
            continue
        target = stmt.targets[0]
        if (isinstance(target, ast.Attribute) and target.attr == method.name
                and isinstance(target.value, ast.Attribute) and target.value.attr == new.definition.owner
                and isinstance(target.value.value, ast.Name)):
            return target
    return None


def _sentinel(tree, name, references):
    for stmt in tree.body:
        if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id == name and _same(stmt.value, ast.parse("object()", mode="eval").body)):
            return references(tree, name, stmt.targets[0]) is not None and references(tree, "object") is not None
    return False


def _installed(old, new, modules, before, after, references):
    target = assignment(old, new, modules)
    prior, current = old.definition.node, new.definition.node
    if (not target or _args(prior, receiver=True) is None or _args(prior) != _args(current)
            or not _single_arg(prior) or not isinstance(current.returns, ast.Name)
            or current.returns.id != "bool" or references(after, "bool") is None or prior.returns
            or len(_body(prior)) != 1 or len(_body(current)) != 1):
        return None
    namespace = target.value.value.id
    prefix = new.path[:-3].replace("/", ".").removeprefix("src.")
    bindings = [alias for stmt in before.body if isinstance(stmt, ast.ImportFrom) and not stmt.level
                for alias in stmt.names if alias.name == namespace and not alias.asname
                and (prefix + ".").startswith(f"{stmt.module}.{namespace}.")]
    if len(bindings) != 1 or references(before, namespace, bindings[0]) is None:
        return None
    remaining = next(b for path, _, b in modules if path == old.path)
    if not remaining or any(_same(n, target) for n in ast.walk(remaining)):
        return None
    # Only a sentinel used in an identity check may change. Verify its creation on both sides.
    def marker(fn):
        names = [n.comparators[0] for n in ast.walk(_block(fn))
                 if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.IsNot)
                 and isinstance(n.comparators[0], ast.Name) and isinstance(n.left, ast.Attribute)
                 and _name(n.left.value, "self")]
        return names[0] if len(names) == 1 else None

    left, right = marker(prior), marker(current)
    if (not left or not right or not _sentinel(before, left.id, references)
            or _sentinel(remaining, left.id, references)):
        return None
    body = deepcopy(_block(prior))
    for node in ast.walk(body):
        if _name(node, left.id):
            node.id = right.id
    if not _same(body, _block(current)):
        return None
    for path, parent, tree in modules:
        if tree is None or (parent and _sentinel(parent, right.id, references)):
            continue
        imported = _imported(after, new.path, path, right.id)
        binding = _imported(remaining, old.path, path, right.id)
        if (imported and binding and references(after, right.id, imported) and _sentinel(tree, right.id, references)
                and references(remaining, right.id, binding) is not None):
            return (f"{old.path} ({ast.unparse(target)} = {prior.name})",
                    f"Former class assignment became a method. Identity marker now from {path}.")
    return None


def witness(kind, old, new, removed, added, modules, changes, references):
    before = next((a for path, a, _ in modules if path == old.path), None)
    after = next((b for path, _, b in modules if path == new.path), None)
    if before is None or after is None:
        return None
    free, tree = (new, after) if old.definition.owner else (old, before)
    if free.definition.node not in tree.body or references(tree, free.key[0], free.definition.node) is None:
        return None
    if kind == "guarded":
        return _guarded(old, new, changes, after, references)
    if kind == "installed":
        return _installed(old, new, modules, before, after, references)
    if kind == "precomputed":
        return _precomputed(old, new, removed, after, changes, references)
    if kind == "registered":
        return _registered(old, new, removed, added, before, after, references)
    if not _callback(old, new, removed, added, before, references):
        return None
    for path, _, _, previous, current in changes:
        if path == old.path:
            for key in sorted(previous.keys() & current.keys(), key=str):
                if key[0].rpartition(".")[0] == new.definition.owner and _bound_call(
                        previous[key], current[key], free.key[0]):
                    return f"{path} ({key[0]})", "A callback moved with the helper into the same class."
    return None
