"""Follow unique Python renames and moves through committed source, including ambiguity."""

import json
from pathlib import Path

import networkx as nx
import pytest
from git import Actor, Repo

from repolens_brain.core.history_evidence import trace_python_function
from repolens_brain.core.review_context import build_review_context
from repolens_brain.edit_hook import historical_fixes


@pytest.fixture
def project(tmp_path):
    actor = Actor("Fixture", "test@example.invalid")
    with Repo.init(tmp_path) as repo:
        def commit(files, title="change"):
            for filename, source in files.items():
                path = tmp_path / filename
                if source is None:
                    path.unlink()
                else:
                    path.write_text(source, encoding="utf-8")
            repo.git.add("-A")
            return repo.index.commit(title, author=actor, committer=actor).hexsha
        yield tmp_path, commit


def trace(root, name="current", path="module.py", role=None, limit=20):
    return trace_python_function(root, path, Path(path).stem + "." + name, role, limit, include_patch=True)


def fn(name, value=1):
    return f"def {name}(x):\n    return max(x, {value})\n\n"


@pytest.mark.parametrize("variant", ["provider", "static", "sibling", "protocol", "bare_stub", "unrelated", "ambiguous"])
def test_edited_method_boundary(project, variant):
    root, commit = project
    before = ("class Source:\n    def work(self):\n        total = sum(self.items)\n"
              "        result = compute(total, self.limit)\n        return max(result, 0)\n")
    after = before.replace("Source", "Sink").replace("work", "_work").replace("self.limit", "self.source.limit")
    if variant == "static":
        before = before.replace("def work(self)", "@staticmethod\n    def work(items)").replace("self.items", "items")
        before = before.replace("self.limit", "items.limit")
        before, after = (s.replace("return max(result, 0)", "fallback = config.lookup('fallback')\n        return max(result, fallback)")
                         for s in (before, after))
        after = after.replace("def _work", "@property\n    def value")
    if variant == "sibling":
        after = before.replace("def work", "@property\n    def values").replace("max(result, 0)", "min(result, 10)")
    if variant == "unrelated":
        after = "class Sink:\n    def _work(self):\n        return max(self.errors, 0)\n"
    if variant in {"protocol", "bare_stub"}:
        before = "class Source:\n    @classmethod\n    def work(cls, entry): raise NotImplementedError\n"
        after = "class Source:\n    @abstractmethod\n    def choose(self): raise NotImplementedError\n"
        if variant == "protocol":
            before += "    @classmethod\n    def build(cls, entry): return cls.work(entry)\n"
            after += "    def build(self): return self.choose()\n"
    if variant == "ambiguous":
        before += before.replace("Source", "Other")
    commit({"module.py": before})
    commit({"module.py": after})
    method = {"static": "Sink.value", "sibling": "Source.values", "protocol": "Source.choose"}.get(variant, "Sink._work")
    if variant == "bare_stub":
        method = "Source.choose"
    rows, status = trace(root, method, role="getter" if variant in {"static", "sibling"} else None)
    assert status["status"] == ("complete" if variant in {"unrelated", "bare_stub"} else "partial")
    assert len(rows) == 1 and not status.get("inferred")


@pytest.mark.parametrize("variant", ["alias", "instance", "private", "shadow", "stale", "other_base", "ambiguous", "rebound"])
def test_owner_references_and_binding_at_class_transition(project, variant):
    root, commit = project
    src = ("class Old(Base):\n    def run(self, x):\n        return super(Old, self).run(x)\n"
           "    def next(self):\n        return self.stream.read()\n")
    dst = src.replace("Old", "New")
    if variant == "instance":
        dst += "Old: Final = New()\n"
    elif variant == "private":
        src = src.replace("return self.stream.read()", "return super(Old, self).read()")
        src += "    def close(self): return super(Old, self).close()\n"
        dst = src.replace("Old", "_Old")
    else:
        dst += "Old = New\n"
    if variant == "shadow":
        src, dst = (f.replace("self, x", "self, x, Old") for f in (src, dst))
    if variant == "stale":
        dst = dst.replace("super(New", "super(Old")
    if variant == "other_base":
        dst = dst.replace("(Base)", "(Other)")
    if variant == "ambiguous":
        dst += src.replace("Old", "Clone")
    if variant == "rebound":
        dst += "New = Other\n"
    origin = commit({"module.py": src})
    commit({"module.py": dst})
    rows, status = trace(root, "_Old.run" if variant == "private" else "New.run")
    if variant not in {"alias", "instance", "private"}:
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert status["status"] == "partial" and rows[1]["commit_id"] == origin
    assert rows[0]["previous_name"] == "Old.run" and rows[0]["lineage"] == "inferred_class_move"


@pytest.mark.parametrize("variant", ["match", "wrong_owner", "different_marker", "other_source", "missing_assignment",
                                     "retained", "rebound", "different_field", "missing_marker"])
def test_installed_function_becomes_declared_method(project, variant):
    root, commit = project
    (root / "pkg").mkdir()
    old = """from pkg import nodes
_unset = object()
def _ready(self):
    return self.value is not None and self.value is not _unset
nodes.Job.ready = _ready
"""
    new = """from pkg.constants import MISSING
class Job:
    def ready(self) -> bool:
        return self.value is not None and self.value is not MISSING
"""
    sentinel = "MISSING = object()\n"
    if variant == "wrong_owner":
        old = old.replace("nodes.Job", "nodes.Other")
    if variant == "different_marker":
        sentinel = "MISSING = None\n"
    if variant == "other_source":
        old = old.replace("from pkg", "from elsewhere")
    if variant == "missing_assignment":
        old = old.split("nodes.Job.ready")[0]
    if variant == "rebound":
        new += "MISSING = object()\n"
    if variant == "different_field":
        new = new.replace("self.value", "self.data")
    if variant == "missing_marker":
        sentinel = ""
    origin = commit({"old.py": old})
    commit({"old.py": old if variant == "retained" else "from pkg import nodes\nfrom pkg.constants import MISSING\n",
            "pkg/nodes.py": new, "pkg/constants.py": sentinel})
    rows, status = trace_python_function(root, "pkg/nodes.py", "pkg.nodes.Job.ready", None)
    if variant != "match":
        assert len(rows) == 1 and not status.get("inferred")
        if variant == "other_source":
            assert status["status"] == "partial"
        return
    assert status["status"] == "partial" and rows[1]["commit_id"] == origin
    assert "nodes.Job.ready" in rows[0]["lineage_evidence"]
    assert rows[0]["previous_commit"] == origin
    assert origin[:12] in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("variant", ["match", "wrong_class", "other_caller", "argument", "rebind", "other_module"])
def test_registered_caller_and_receiver_move(project, variant):
    root, commit = project
    old = """from pkg import models
def prepare(item: models.Job, config):
    output = {}
    for v in item.values:
        if isinstance(v, models.Token):
            output[v.name] = config
    return output
def run(self: models.Job, data):
    state = create(data)
    state.lookup = prepare(self, data.copy())
    return state
models.Job.execute = run
"""
    new = """class Token: pass
class Job:
    def execute(self, data):
        state = create(data)
        state.lookup = self.prepare(data.copy())
        return state
    def prepare(self, config):
        output = {}
        for v in self.values:
            if isinstance(v, Token):
                output[v.name] = config
        return output
"""
    if variant == "wrong_class":
        old = old.replace("models.Job.execute", "models.Other.execute")
    if variant == "other_caller":
        old = old.replace("execute = run", "execute = another")
    if variant == "argument":
        new = new.replace("data.copy()", "data")
    if variant == "rebind":
        new += "Token = object\n"
    if variant == "other_module":
        old = old.replace("from pkg", "from unrelated")
    (root / "pkg").mkdir()
    origin = commit({"module.py": old})
    commit({"module.py": None, "pkg/models.py": new})
    rows, status = trace_python_function(root, "pkg/models.py", "pkg.models.Job.prepare", None)
    if variant != "match":
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert rows[1]["commit_id"] == origin and status["status"] == "partial"
    assert "Job.execute" in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("variant", ["match", "other_callback", "one_value", "other_guard", "changed_branch", "edited"])
def test_static_factory_precomputed_in_parent_diff(project, variant):
    root, commit = project
    before = """class Client:
    @staticmethod
    def make(mode: bool):
        if mode:
            return backend.make()
        value = backend.empty()
        return fill(value)
    async def cached(self, mode: bool):
        return await loop.run_in_executor(None, self.make, mode)
    async def select(self, check):
        if check:
            return await self.cached(True)
        return await self.cached(False)
"""
    after = """def make(mode: bool):
    if backend is None:
        return None
    if mode:
        return backend.make()
    value = backend.empty()
    return fill(value)
ON = make(True)
OFF = make(False)
class Client:
    def select(self, check):
        if check:
            return ON
        return OFF
"""
    if variant == "other_callback":
        before = before.replace("self.make,", "other.make,")
    if variant == "one_value":
        after = after.replace("make(False)", "make(True)")
    if variant == "other_guard":
        after = after.replace("backend is", "other is")
    if variant == "changed_branch":
        after = after.replace("return OFF", "return ON")
    if variant == "edited":
        after = after.replace("fill(value)", "fill(other)")
    origin = commit({"module.py": before})
    commit({"module.py": after})
    rows, status = trace(root, "make")
    if variant != "match":
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert rows[1]["commit_id"] == origin and status["status"] == "partial"
    assert "Client.select" in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("variant", ["match", "shadow", "different_arg", "no_import", "other_exception", "ambiguous"])
def test_static_extraction_with_guard(project, variant):
    root, commit = project
    initial = """class Handler:
    @staticmethod
    def _parse(_text: str):
        if _text is not None:
            result = convert(_text)
            if result is not None:
                return format_value(result, strict=True)
        return None
    def read(self, raw):
        return self._parse(raw)
"""
    helper = """from contextlib import suppress
def parse_value(text: str):
    if text is not None:
        result = convert(text)
        if result is not None:
            with suppress(ValueError):
                return format_value(result, strict=True)
    return None
"""
    later = ("from utils import parse_value\nclass Handler:\n"
             "    def read(self, raw):\n        return parse_value(raw)\n")
    if variant == "shadow":
        later = later.replace("self, raw", "self, raw, parse_value")
    if variant == "different_arg":
        later = later.replace("parse_value(raw)", "parse_value(other)")
    if variant == "no_import":
        later = later.replace("utils", "other")
    if variant == "other_exception":
        helper = helper.replace("ValueError", "Exception")
    if variant == "ambiguous":
        helper += helper[helper.index("def "):].replace("parse_value", "parse_also")
    origin = commit({"module.py": initial})
    commit({"module.py": later, "utils.py": helper})
    rows, status = trace(root, "parse_value", "utils.py")
    if variant != "match":
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert rows[1]["commit_id"] == origin and status["status"] == "partial"
    assert "Handler.read" in rows[0]["lineage_evidence"] and "ValueError" in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("variant", ["match", "callback_changed", "wrong_caller", "shadow", "retained"])
def test_callback_moves_with_function(project, variant):
    root, commit = project
    before = """def check(val):
    return abs(val)
def build(value):
    item = read(value, strict=True, validate=True)
    return wrap(item, check)
class Client:
    def run(self, value):
        self.items = [build(value) for _ in range(2)]
"""
    after = """class Client:
    def check(self, val):
        return abs(val)
    def build(self, value):
        item = read(value, strict=True, validate=True)
        return wrap(item, self.check)
    def run(self, value):
        self.items = [self.build(value) for _ in range(2)]
"""
    if variant == "callback_changed":
        after = after.replace("abs(val)", "abs(-val)")
    if variant == "wrong_caller":
        after = after.replace("self.build(value)", "self.build(1)")
    if variant == "shadow":
        before = before.replace("run(self, value)", "run(self, value, build)")
    if variant == "retained":
        after += "def check(val):\n    return abs(val)\n"
    origin = commit({"module.py": before})
    commit({"module.py": after})
    rows, status = trace(root, "Client.build")
    if variant != "match":
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert rows[1]["commit_id"] == origin and status["status"] == "partial"
    assert "Client.run" in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("kind", ["static", "callback", "receiver", "unrelated", "retained"])
def test_edited_conversion_boundary(project, kind):
    root, commit = project
    old = ("class Parser:\n    @staticmethod\n    def _parse(_value: str):\n"
           "        parsed = read(_value)\n        return make(parsed, strict=True)\n")
    new = "def parse_date(value: str):\n    parsed = read(value)\n    return make(parsed, strict=False)\n"
    name = "parse_date"
    if kind in {"callback", "receiver"}:
        old = "def build(item):\n    data = read(item.value)\n    return make(data, check)\n"
        new = ("class Parser:\n    def build(self, item):\n        data = read(item.value)\n"
               "        return make(data, self.check)\n")
        name = "Parser.build"
        if kind == "receiver":
            new = new.replace("self, item", "self").replace("item.value", "self.value")
    if kind == "unrelated":
        new = "def parse_date(value: str):\n    return value.lower()\n"
    elif kind in {"callback", "receiver"}:
        old = old.replace("read(item.value)", "codec.read(item.value, strict=True)")
        new = new.replace("read(", "codec.read(").replace(".value)", ".value, strict=True)")
        old = old.replace("return make", "validate(data)\n    return make")
        new = new.replace("return make", "validate(data)\n        return make")
    else:
        old = old.replace("read(_value)", "codec.read(_value, mode='text')")
        new = new.replace("read(value)", "codec.read(value, mode='text')")
    commit({"module.py": old})
    commit({"module.py": (old if kind == "retained" else "") + new})
    rows, status = trace(root, name)
    assert status["status"] == ("complete" if kind in {"unrelated", "retained"} else "partial")
    assert len(rows) == 1 and not status.get("inferred") and "previous_name" not in rows[0]


@pytest.mark.parametrize("params", ["item, extra=None", "items", "item, /, *, mode"])
def test_changed_signature_rename_marks_boundary_without_attaching_history(project, params):
    root, commit = project
    old = ("class Report:\n    def prior(self, item):\n"
           "        groups = collections.defaultdict(list)\n        return groups[item]\n")
    commit({"module.py": old})
    new = (f"class Report:\n    def current(self, {params}):\n"
           "        groups = collections.defaultdict(list)\n        return dict(groups)\n")
    latest = commit({"module.py": new})
    rows, status = trace(root, "Report.current")
    assert status["status"] == "partial" and not status["has_more"]
    assert not status.get("inferred") and "predecessor" in status["detail"]
    row, = rows
    assert row["commit_id"] == latest and row["change"] == "added"
    assert "previous_name" not in row


@pytest.mark.parametrize("kind", ["docstring", "logging", "nested", "scope", "async", "retained"])
def test_changed_signature_does_not_taint_unrelated_additions(project, kind):
    root, commit = project
    shared = "    result = source.read(key)\n"
    if kind == "docstring":
        shared = '    """Use shared documentation."""\n'
    if kind == "logging":
        shared = "    logger.info('same')\n"
    if kind == "nested":
        shared = "    def inner():\n        result = source.read(key)\n"
    old = "def prior(key):\n" + shared + "    return old_api(key)\n"
    new = "def current(key, extra):\n" + shared + "    return new_api(extra)\n"
    if kind == "scope":
        old = "class Other:\n" + "".join("    " + line for line in old.splitlines(True))
    if kind == "async":
        old = "async " + old
    commit({"module.py": old})
    commit({"module.py": new + (old if kind == "retained" else "")})
    rows, status = trace(root)
    assert status["status"] == "complete" and len(rows) == 1


@pytest.mark.parametrize("signature", [
    "(x: int)", "(x) -> str", "(x: 'Widget') -> list[str]",
    "(x: str, /, *args: int, mode: bool = False, **kwargs: str) -> str",
])
@pytest.mark.parametrize("remove", [False, True])
def test_annotation_only_move_is_inferred_and_cannot_warn(project, signature, remove):
    root, commit = project
    bare = "(x, /, *args, mode = False, **kwargs)" if "*args" in signature else "(x)"
    before, after = (signature, bare) if remove else (bare, signature)
    old = f"def current{before}:\n    return max(x, 1)\n"
    new = f"def current{after}:\n    return max(x, 1)\n"
    keep = fn("unchanged", 4)
    first = commit({"source.py": keep + old.replace("max(x, 1)", "max(x, 0)")})
    fix = commit({"source.py": keep + old}, "fix: minimum")
    latest = commit({"source.py": keep, "module.py": new})
    rows, history = trace(root)
    assert [r["commit_id"] for r in rows] == [latest, fix, first]
    assert history["status"] == "partial" and history["inferred"]
    assert rows[0]["lineage"] == "inferred_annotation_move"
    assert rows[0]["previous_path"] == "source.py" and "annotation" in rows[0]["lineage_evidence"]
    assert all(r["inferred"] for r in rows)
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": "max(x, 1)", "new_string": "max(x, 0)"}}
    assert historical_fixes(event, include_related=True) == []


@pytest.mark.parametrize("change", [
    "default", "parameter", "positional", "order", "decorator", "docstring",
    "body", "nested", "stub", "copy", "duplicate", "split", "scope", "async",
])
def test_annotation_move_does_not_hide_other_changes(project, change):
    root, commit = project
    old = "def current(x, y=2):\n    return combine(x, y)\n"
    new = old.replace("(x, y=2)", "(x: int, y=2) -> int")
    if change == "default":
        new = new.replace("y=2", "y=3")
    elif change == "parameter":
        new = new.replace("y=2", "y=2, strict=True")
    elif change == "positional":
        new = new.replace("int,", "int, /,")
    elif change == "order":
        new = new.replace("x: int, y=2", "y, x: int=2")
    elif change == "decorator":
        new = "@memoize\n" + new
    elif change == "docstring":
        new = new.replace("return", '"doc"\n    return')
    elif change == "body":
        new = new.replace("combine", "other")
    elif change == "nested":
        old = old.replace("return", "def inner(a): return a\n    return")
        new = new.replace("return", "def inner(a: str): return a\n    return")
    elif change == "stub":
        old, new = (s.replace("return combine(x, y)", "pass") for s in (old, new))
    elif change == "scope":
        old = "class A:\n    " + old.replace("\n    ", "\n        ")
    elif change == "async":
        new = "async " + new
    files = {"source.py": old + fn("keep", 8)}
    changes = {"module.py": new}
    if change != "copy":
        changes["source.py"] = fn("keep", 8)
    if change == "duplicate":
        files["other.py"] = old
        changes["other.py"] = None
    if change == "split":
        changes["other.py"] = new
    commit(files)
    latest = commit(changes)
    rows, status = trace(root)
    assert [r["commit_id"] for r in rows] == [latest]
    assert "previous_path" not in rows[0] and not status.get("inferred")
    if change in ("duplicate", "split"):
        assert "Multiple" in status["detail"]


def test_rename_chain_and_earlier_fix(project):
    root, commit = project
    initial = commit({"module.py": fn("first", 0)})
    fix = commit({"module.py": fn("first")}, "fix: minimum")
    first = commit({"module.py": fn("intermediate")})
    last = commit({"module.py": fn("current")})
    rows, history = trace(root)
    assert history["status"] == "complete"
    assert [r["commit_id"] for r in rows] == [last, first, fix, initial]
    assert [r["change"] for r in rows] == ["renamed", "renamed", "modified", "added"]
    assert rows[0]["previous_name"] == "intermediate"
    assert rows[2]["name"] == "first"
    rows, history = trace(root, limit=1)
    assert len(rows) == 1 and history["has_more"]
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": "max(x, 1)", "new_string": "max(x, 0)"}}
    warning, = historical_fixes(event)
    assert warning["risk"] == "high" and warning["commit_id"] == fix
    assert warning["historical_name"] == "first"


def test_rename_across_files_in_review(project):
    import json
    root, commit = project
    old = commit({"source.py": fn("old") + fn("keep", 3), "module.py": fn("stay", 4)})
    commit({"source.py": fn("keep", 3), "module.py": fn("stay", 4) + fn("current")})
    graph = nx.DiGraph()
    graph.add_node("module.current", type="function", file="module.py")
    folder = root / "outputs/full/code"
    folder.mkdir(parents=True)
    (folder / "graph.json").write_text(json.dumps(nx.node_link_data(graph, edges="links")))
    packet = build_review_context(root, "module.current")
    latest, earlier = packet["changes"]
    assert latest["previous_path"] == "source.py" and latest["previous_name"] == "old"
    assert latest["change"] == "renamed" and latest["name"] == "current"
    assert latest["lineage_score"] == {
        "points": 6, "possible": 6,
        "components": {"structure": 4, "parameters": 2, "caller": 0, "import": 0},
    }
    assert earlier["commit_id"] == old and earlier["name"] == "old"


@pytest.mark.parametrize("role", ["getter", "setter"])
def test_property_pair_rename_preserves_accessor(project, role):
    root, commit = project
    text = ("class Item:\n    @property\n    def cost(self):\n        return self._amount\n"
            "    @cost.setter\n    def cost(self, x):\n        self._amount = max(0, x)\n")
    initial = commit({"module.py": text})
    commit({"module.py": text.replace("cost", "price")})
    rows, _ = trace(root, "Item.price", role=role)
    assert [r["change"] for r in rows] == ["renamed", "added"]
    assert rows[0]["previous_name"] == "Item.cost"
    assert rows[1]["commit_id"] == initial
    assert all(r["accessor"] == role for r in rows)


@pytest.mark.parametrize("original,updated", [
    (fn("old"), fn("old") + fn("current")),
    (fn("old") + fn("also"), fn("current")),
    (fn("old"), fn("new") + fn("current")),
    (fn("old"), fn("current", 9)),
    ("def old(): pass\n", "def current(): pass\n"),
    ("def old(): return None\n", "def current(): return None\n"),
])
def test_copy_ambiguity_or_stub_does_not_inherit(project, original, updated):
    root, commit = project
    commit({"module.py": original})
    new = commit({"module.py": updated})
    rows, _ = trace(root)
    assert [(r["commit_id"], r["change"]) for r in rows] == [(new, "added")]


BODY = """def current(text):
    value = text.strip().lower()
    if not value:
        return []
    chunks = value.split(",")
    return [part.strip() for part in chunks]
"""
EDITED = BODY.replace('split(",")', 'split(";")')


def test_rewritten_function_and_method_call_only_qualify_coverage(project):
    root, commit = project
    old = ("def prepare(values):\n    parts = list(values)\n    result = sorted(parts)\n"
           "    return list(reversed(result))\nclass View:\n    def run(self, x): return prepare(x)\n")
    new = ("class View:\n    def run(self, x): return self.build(x)\n"
           "    def build(self, values):\n        parts = list(values)\n        result = sorted(parts)\n"
           "        return self.finish(result)\n    def finish(self, seq): return list(reversed(seq))\n")
    commit({"module.py": old})
    commit({"module.py": new})
    rows, status = trace(root, "View.build")
    assert status["status"] == "partial" and not status.get("inferred")
    assert len(rows) == 1 and rows[0]["change"] == "added"


@pytest.mark.parametrize("direction", ["to_function", "to_method"])
@pytest.mark.parametrize("variant", [
    "direct", "copy", "new_arg", "no_caller", "different_argument", "constant",
    "wrong_object", "shadow", "two_targets", "body_edit", "decorator", "wrong_class",
])
def test_receiver_conversion(project, direction, variant):
    root, commit = project
    body = "return 42" if variant == "constant" else "return max(0, value)"
    method = f"    def clamp(self, value):\n        {body}\n"
    function = f"def normalize(value):\n    {body}\n"
    caller = "    def run(self, arg):\n        return self.clamp(arg)\n"
    updated = caller.replace("self.clamp(arg)", "normalize(arg)")
    if variant == "different_argument":
        updated = updated.replace("normalize(arg)", "normalize(other)")
    if variant == "wrong_object":
        caller = caller.replace("self.clamp", "other.clamp")
    if variant == "no_caller":
        caller = updated = "    pass\n"
    if variant == "shadow":
        updated = updated.replace("self, arg", "self, arg, normalize")
    if variant == "decorator":
        function = "@cache\n" + function
    if variant == "body_edit":
        function = function.replace("max(0", "max(5")
    if variant == "new_arg":
        function = function.replace("(value)", "(value, extra=None)")
    owner = "class Store:\n"
    if variant == "wrong_class":
        caller = "class Other:\n" + caller
        updated = "class Other:\n" + updated
        owner += "    pass\n"
    m = owner + method + caller
    f = function + owner + updated
    if direction == "to_function":
        before, after, target = m, f, "normalize"
        if variant == "copy":
            after = function + owner + method + updated
        if variant == "two_targets":
            after += function.replace("normalize", "extra")
    else:
        before, after, target = f, m, "Store.clamp"
        if variant == "copy":
            after += function
        if variant == "two_targets":
            after += method.replace("clamp", "extra")
    original = commit({"module.py": before})
    commit({"module.py": after})
    rows, status = trace(root, target)
    if variant != "direct":
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert rows[0]["lineage"] == "inferred_receiver_change"
    assert status["status"] == "partial" and rows[1]["commit_id"] == original
    assert all(r["inferred"] for r in rows) and "Store.run" in rows[0]["lineage_evidence"]


@pytest.mark.parametrize("variant", [
    "match", "unrelated", "wrong_expression", "wrong_argument", "forward", "unverified", "wrong_forward",
])
def test_receiver_and_caller_move_together(project, variant):
    root, commit = project
    old = ("class Store:\n    def trim(self, text): return text.strip()\n"
           "    def _process(self, arg):\n        data = arg.lower()\n"
           "        result = self.trim(data)\n        return result.upper()\n")
    new = ("def clean(text): return text.strip()\n"
           "def process(arg):\n    data = arg.lower()\n"
           "    result = clean(data)\n    return result.upper()\n")
    if variant == "unrelated":
        new = new.replace("process(arg)", "unrelated(arg)")
    if variant == "wrong_expression":
        new = new.replace("result = clean", "other = clean")
    if variant == "wrong_argument":
        new = new.replace("clean(data)", "clean(arg)")
    commit({"old.py": old})
    stub = None
    if variant in ("forward", "unverified", "wrong_forward"):
        stub = ("import module\nclass Store:\n    def _process(self, arg):\n"
                "        return module.process(arg)\n")
        if variant == "unverified":
            stub = stub.replace("import module", "import unrelated")
        if variant == "wrong_forward":
            stub = stub.replace("module.process(arg)", "module.process(other)")
    commit({"old.py": stub, "module.py": new})
    rows, status = trace(root, "clean")
    if variant in ("match", "forward"):
        assert len(rows) == 2 and status["inferred"] and "process" in rows[0]["lineage_evidence"]
    else:
        assert len(rows) == 1 and not status.get("inferred")


@pytest.mark.parametrize("variant", ["match", "conditional", "wrong_import", "unrelated_value", "different_option"])
def test_receiver_replaces_trailing_configuration(project, variant):
    root, commit = project
    shared = ("    items = sorted(values)\n    if not items:\n        return []\n"
              "    limit = len(items) - 1\n    result = [max(x, 0) for x in items]\n"
              "    if options.get('reverse', False):\n        result.reverse()\n    return result[:limit]\n")
    helper = "def sort_values(values, options):\n" + shared
    before = ("class View:\n    def run(self, x):\n        from old import sort_values\n"
              "        return sort_values(x, self.settings.mapping)\n")
    if variant == "wrong_import":
        before = before.replace("from old", "from unrelated")
    if variant == "conditional":
        before = before.replace("        from", "        if x:\n            from").replace(
            "        return", "            return")
    if variant == "unrelated_value":
        before = before.replace("self.settings.mapping", "x")
    method = shared.replace("options.get('reverse', False)", "self.settings.reverse")
    if variant == "different_option":
        method = method.replace("settings.reverse", "settings.hide")
    after = ("class View:\n    def run(self, x):\n        return self.sort(x)\n"
             "    def sort(self, values):\n" + "".join("    " + l for l in method.splitlines(True)))
    commit({"old.py": helper, "module.py": before})
    commit({"old.py": None, "module.py": after})
    rows, status = trace(root, "View.sort")
    if variant in ("match", "conditional"):
        assert len(rows) == 2 and status["inferred"] and rows[0]["previous_name"] == "sort_values"
    else:
        assert len(rows) == 1 and not status.get("inferred")


@pytest.mark.parametrize("variant", [
    "move", "local", "source_kept", "old_class_kept", "two_sources", "two_targets",
    "wrong_import", "unrelated", "no_witness", "different_base", "changed_method", "duplicate_import",
])
def test_class_rename_uses_siblings_and_imports(project, variant):
    root, commit = project
    body = ("class Old(Base):\n    def count(self): return len(self.items)\n"
            "    def close(self): return self.stream.close()\n")
    if variant == "local":
        body += "    def ready(self): return bool(self.items)\n"
    path = "module.py" if variant == "local" else "source.py"
    before = {path: body, "client.py": "from source import Old\n"}
    if variant == "two_sources":
        before["other.py"] = body.replace("Old", "Other")
    if variant == "local":
        before.pop("client.py")
    initial = commit(before)
    changed = body.replace("Old", "New")
    files = {path: None, "module.py": changed}
    if variant != "local":
        files["client.py"] = "from module import New\n"
    if variant == "source_kept":
        files[path] = body
    if variant == "old_class_kept":
        files[path] = "class Old(Base): pass\n"
    if variant == "two_sources":
        files["other.py"] = None
    if variant == "two_targets":
        files["extra.py"] = changed.replace("New", "Extra")
    if variant == "wrong_import":
        files["client.py"] = "from unrelated import New\n"
    if variant == "duplicate_import":
        files["client.py"] += "from other import New\n"
    if variant == "unrelated":
        files["module.py"] = changed.replace("self.stream.close()", "other()")
    if variant == "no_witness":
        files["client.py"] = ""
    if variant == "different_base":
        files["module.py"] = changed.replace("Base", "Mixin")
    if variant == "changed_method":
        files["module.py"] = changed.replace("self.items", "self.other")
    latest = commit(files)
    rows, history = trace(root, "New.count")
    if variant not in ("move", "local"):
        assert len(rows) == 1 and not history.get("inferred")
        return
    assert [r["commit_id"] for r in rows] == [latest, initial]
    assert rows[0]["lineage"] == "inferred_class_move"
    assert rows[0]["previous_name"] == "Old.count" and "close" in rows[0]["lineage_evidence"]
    assert history["status"] == "partial" and all(r["inferred"] for r in rows)
    graph = nx.DiGraph()
    graph.add_node("module.New", file="module.py", type="class")
    folder = root / "outputs/full/code"
    folder.mkdir(parents=True)
    (folder / "graph.json").write_text(json.dumps(nx.node_link_data(graph, edges="links")))
    packet = build_review_context(root, "module.New")
    assert packet["history"]["inferred"] and packet["changes"][0]["previous_name"] == "Old"
    assert packet["changes"][1]["commit_id"] == initial
    assert "error" in build_review_context(root, "module.New", accessor="getter")


def test_class_history_tracks_member_edits_and_skips_other_classes(project):
    root, commit = project
    text = "class C:\n    def f(self): return 1\n"
    first = commit({"module.py": text})
    edit = commit({"module.py": text.replace("1", "2")})
    commit({"module.py": text.replace("1", "2") + "\nclass Extra: pass\n"})
    graph = nx.DiGraph()
    graph.add_node("module.C", file="module.py", type="class")
    folder = root / "outputs/full/code"
    folder.mkdir(parents=True)
    (folder / "graph.json").write_text(json.dumps(nx.node_link_data(graph, edges="links")))
    packet = build_review_context(root, "module.C")
    assert [r["commit_id"] for r in packet["changes"]] == [edit, first]


def test_short_rename_and_annotations_only_qualify_coverage(project):
    root, commit = project
    commit({"module.py": "def prior(obj: Any) -> Any:\n    return (yield obj)\n"})
    commit({"module.py": "def current(obj: T) -> Iterator[T]:\n    return (yield obj)\n"})
    rows, history = trace(root)
    assert len(rows) == 1 and rows[0]["change"] == "added"
    assert history["status"] == "partial" and not history.get("inferred")


@pytest.mark.parametrize("kind", ["match", "retained", "wrong_module", "two_destinations", "shadow"])
def test_cross_file_method_to_function(project, kind):
    root, commit = project
    method = "class Buffer:\n    def size(self): return len(self.data)\n"
    caller = "def run(buf): return buf.size()\n"
    old = commit({"buffer.py": method, "reader.py": caller})
    target = "def size(value): return len(value.data)\n"
    updated = "from helpers import size\ndef run(buf): return size(buf)\n"
    files = {"buffer.py": "class Buffer: pass\n", "helpers.py": target, "reader.py": updated}
    if kind == "retained":
        files["buffer.py"] = method
    if kind == "wrong_module":
        files["reader.py"] = updated.replace("helpers", "other")
    if kind == "two_destinations":
        files["other.py"] = target
    if kind == "shadow":
        files["helpers.py"] += "size = other\n"
    commit(files)
    rows, history = trace(root, "size", "helpers.py")
    if kind != "match":
        assert len(rows) == 1 and not history.get("inferred")
        return
    assert history["inferred"] and rows[1]["commit_id"] == old
    assert rows[0]["previous_path"] == "buffer.py" and rows[0]["previous_name"] == "Buffer.size"


@pytest.mark.parametrize("kind", [
    "same_file", "relative", "wrong_module", "shadow", "no_call", "mismatched_call",
    "different_body", "copied", "second_source", "second_target", "property",
    "nested", "changed_default", "moved_caller", "wrong_guard", "different_receiver",
])
def test_method_becomes_function(project, kind):
    root, commit = project
    method = "    def count(self, factor=1):\n        return len(self.pending) * factor\n"
    old = "class Queue:\n" + method
    if kind == "property":
        old = "class Queue:\n    @property\n" + method
    if kind == "nested":
        old = "def factory():\n" + method
    if kind == "second_source":
        old += "class Rival:\n" + method
    new = ('def pending(q: Queue, factor=1) -> int:\n    """Size."""\n'
           '    assert isinstance(q, Queue)\n    return len(q.pending) * factor\n')
    if kind == "wrong_guard":
        new = new.replace("isinstance(q, Queue)", "isinstance(q, Other)")
    if kind == "different_body":
        new = new.replace("q.pending", "q.available")
    if kind == "changed_default":
        new = new.replace("factor=1", "factor=2")
    if kind == "second_target":
        new += new.replace("def pending", "def another")
    caller = "def read(job):\n    return job.count(3)\n"
    updated = "def read(job):\n    return pending(job, 3)\n"
    if kind == "mismatched_call":
        updated = updated.replace("job, 3", "job, 4")
    if kind == "different_receiver":
        updated = updated.replace("job, 3", "other, 3")
    if kind == "shadow":
        updated = updated.replace("read(job)", "read(job, pending)")
    if kind == "no_call":
        caller = updated = ""
    external = kind in ("relative", "wrong_module")
    source = "model.py" if kind == "moved_caller" else "module.py"
    initial = commit({source: old + ("" if external else caller), "reader.py": caller if external else ""})
    files = {source: old if kind == "copied" else "class Queue: pass\n"}
    files["module.py"] = files.get("module.py", "") + new
    if external:
        module = ".module" if kind == "relative" else "elsewhere"
        files["reader.py"] = f"from {module} import pending\n" + updated
    else:
        files["module.py"] += updated
    latest = commit(files)
    rows, history = trace(root, "pending")
    if kind not in ("same_file", "relative"):
        assert len(rows) == 1 and not history.get("inferred")
        assert rows[0]["change"] == "added"
        return
    row, earlier = rows
    assert [row["commit_id"], earlier["commit_id"]] == [latest, initial]
    assert row["lineage"] == "inferred_method_move" and row["previous_name"] == "Queue.count"
    assert "read" in row["lineage_evidence"]
    assert all(r["inferred"] for r in rows) and history["status"] == "partial"
    assert row["lineage_score"]["points"] == (10 if external else 9)
    assert row["lineage_score"]["components"]["caller"] == 3
    assert row["lineage_score"]["components"]["import"] == int(external)


@pytest.mark.parametrize("kind", ["lookup", "wrong_path", "changed_argument", "direct", "no_caller", "copy"])
def test_method_changes_owner(project, kind):
    root, commit = project
    direct = kind in ("direct", "no_caller")
    old = ("class Catalog:\n    def parts(self, name):\n"
           "        item = getattr(self.hooks, name)\n        return item.first + item.last\n")
    new = "class Hook:\n    def parts(self):\n        return self.first + self.last\n"
    before = "def run(obj):\n    return obj.parts('item')\n"
    after = "def run(obj):\n    return obj.hooks.item.parts()\n"
    if direct:
        old = new.replace("Hook", "Catalog")
        before = "def run():\n    return Catalog().parts()\n"
        after = before.replace("Catalog", "Hook") if kind == "direct" else before
    if kind == "wrong_path":
        after = after.replace("hooks.", "registry.")
    if kind == "changed_argument":
        before = before.replace("'item'", "'other'")
    first = commit({"module.py": old + before})
    commit({"module.py": new + after + (old if kind == "copy" else "")})
    rows, status = trace(root, "Hook.parts")
    if kind not in ("lookup", "direct"):
        assert len(rows) == 1 and not status.get("inferred")
        return
    assert len(rows) == 2 and rows[1]["commit_id"] == first
    assert rows[0]["previous_name"] == "Catalog.parts"
    assert rows[0]["lineage"] == "inferred_method_move" and "run" in rows[0]["lineage_evidence"]
    assert status["inferred"] and status["status"] == "partial"


@pytest.mark.parametrize("kind", [
    "return", "with", "wrong_import", "shadow", "changed_argument", "changed_caller",
    "no_import", "other_caller", "two_destinations", "two_sources", "copy", "different_signature",
    "new_decorator", "unrelated_body", "nested_call", "star_import", "rebound", "weak_body",
    "old_import", "old_shadow", "two_calls", "other_binding",
])
def test_moved_edited_rename_requires_verified_caller(project, kind):
    root, commit = project
    prior = BODY.replace("current", "prior")
    current = EDITED
    caller = "def process(text):\n    return prior(text)\n"
    if kind == "with":
        caller = "class Reader:\n    async def process(self, text):\n        with prior(text):\n            pass\n"
    if kind == "nested_call":
        caller = "def process(text):\n    def inner(): return prior(text)\n    return inner()\n"
    if kind == "weak_body":
        prior, current = fn("prior"), fn("current", 2)
    if kind == "old_import":
        prior = "from module import current\n" + prior
    if kind == "old_shadow":
        prior += "prior = other\n"
    if kind == "two_calls":
        caller += "    return prior(text)\n"
    if kind == "other_binding":
        current += "current = other\n"
    updated = caller.replace("prior", "current")
    imports = "from module import current\n"
    files, changes = {}, {}
    if kind == "wrong_import":
        imports = "from pkg.module import current\n"
    if kind == "no_import":
        imports = ""
    if kind == "star_import":
        imports += "from other import *\n"
    if kind == "shadow":
        caller, updated = (s.replace("process(text)", "process(text, current)") for s in (caller, updated))
    if kind == "rebound":
        imports += "current = plugin\n"
    if kind == "changed_argument":
        updated = updated.replace("current(text)", "current(text.strip())")
    if kind == "changed_caller":
        updated = updated.replace("return", "log(text)\n    return")
    if kind == "other_caller":
        updated = updated.replace("process", "other")
    if kind == "two_destinations":
        changes["another.py"] = current.replace("current", "sibling")
    if kind == "two_sources":
        files["second.py"], changes["second.py"] = prior.replace("prior", "sibling"), None
    if kind == "different_signature":
        current = current.replace("(text)", "(text, strict=True)")
    if kind == "new_decorator":
        current = "@memoize\n" + current
    if kind == "unrelated_body":
        current = "def current(text): return sorted(set(text))\n"
    fix = commit({**files, "old.py": prior + caller}, "fix: handle blank values")
    moved = commit({**changes, "module.py": current,
                    "old.py": imports + (prior if kind == "copy" else "") + updated})
    rows, history = trace(root)
    if kind not in ("return", "with"):
        assert len(rows) == 1 and rows[0]["change"] == "added"
        assert not history.get("inferred")
        return
    assert history["status"] == "partial" and history["inferred"]
    assert [r["commit_id"] for r in rows] == [moved, fix]
    assert rows[0]["lineage"] == "inferred_move_rename"
    assert rows[0]["lineage_score"]["points"] == 9
    assert rows[0]["lineage_score"]["components"]["import"] == 1
    assert rows[0]["previous_name"] == "prior" and rows[0]["previous_path"] == "old.py"
    assert "process" in rows[0]["lineage_evidence"] and "old.py" in rows[0]["lineage_evidence"]
    assert all(r["inferred"] for r in rows)
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": EDITED, "new_string": BODY}}
    assert historical_fixes(event, include_related=True) == []


@pytest.mark.parametrize("case", ["signature", "spacing", "move", "method", "different_scope"])
def test_edited_rename_boundary_without_verified_caller(project, case):
    root, commit = project
    name = "cur_rent" if case == "spacing" else "prior"
    old = BODY.replace("current", name)
    new = EDITED
    path = "old.py" if case in ("move", "method") else "module.py"
    if case in ("signature", "spacing"):
        new = new.replace("(text)", "(text: str, strict=False)")
        old, new = (s.replace("value = text.strip().lower()", "value = text")
                    for s in (old, new))
        new = new.replace("return [part.strip() for part in chunks]", "return sorted(chunks)")
        old = old.replace("return [part.strip() for part in chunks]", "return list(chunks)")
    if case in ("method", "different_scope"):
        old = "class Other:\n" + "".join("    " + l for l in BODY.replace(
            "(text)", "(self, text)").splitlines(True))
    commit({path: old})
    commit({path: None, "module.py": new})
    rows, status = trace(root)
    assert status["status"] == ("complete" if case == "different_scope" else "partial")
    assert len(rows) == 1 and rows[0]["change"] == "added" and not status.get("inferred")


@pytest.mark.parametrize("alias", ["same", "other", "none", "different_result"])
def test_constant_method_requires_class_alias_for_boundary(project, alias):
    root, commit = project
    body = "class Flag:\n    def prior(self): return False\n"
    if alias != "none":
        body += ("class Other:\n" if alias == "other" else "") + "    current = prior\n"
    commit({"module.py": body})
    commit({"module.py": f"class Flag:\n    def current(self): return {alias == 'different_result'}\n"})
    rows, status = trace(root, "Flag.current")
    assert status["status"] == ("partial" if alias == "same" else "complete")
    assert len(rows) == 1 and rows[0]["change"] == "added"


def test_edited_move_carries_uncertainty_and_cannot_raise_a_rollback(project):
    root, commit = project
    initial = commit({"old.py": BODY.replace("return []", "return None") + fn("keep", 5)})
    fix = commit({"old.py": BODY + fn("keep", 5)}, "fix: handle blanks")
    moved = commit({"old.py": fn("keep", 5), "module.py": EDITED})
    rows, status = trace(root)
    assert [r["commit_id"] for r in rows] == [moved, fix, initial]
    assert status["status"] == "partial" and status["inferred"]
    assert rows[0]["previous_path"] == "old.py"
    assert rows[0]["lineage"] == "inferred_move"
    assert .84 <= rows[0]["similarity"] <= 1
    assert all(row["inferred"] for row in rows)
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": EDITED, "new_string": BODY.replace("return []", "return None")}}
    assert historical_fixes(event, include_related=True) == []
    rows, status = trace(root, limit=1)
    assert len(rows) == 1 and status["has_more"] and status["inferred"]


@pytest.mark.parametrize("scenario", [
    "copy", "two_sources", "two_destinations", "competing_exact_source",
    "competing_exact_destination", "decorator", "async", "parameter", "literal",
    "nested_docstring", "stub", "scope", "accessor", "return_annotation",
])
def test_docstring_rename_rejects_lookalikes(project, scenario):
    from textwrap import indent

    root, commit = project
    old = 'def prior(x):\n    """Before."""\n    return max(x, 1)\n'
    new = old.replace("prior", "current").replace("Before", "After")
    name = "current"
    if scenario == "copy":
        new += old
    elif scenario in ("two_sources", "competing_exact_source"):
        other = new if scenario.startswith("competing") else old
        old += other.replace("prior", "other").replace("current", "other")
    elif scenario in ("two_destinations", "competing_exact_destination"):
        other = old if scenario.startswith("competing") else new
        new += other.replace("prior", "other").replace("current", "other")
    elif scenario == "decorator":
        new = "@cache\n" + new
    elif scenario == "async":
        new = "async " + new
    elif scenario == "parameter":
        new = new.replace("(x):", "(x=0):")
    elif scenario == "literal":
        old = old.replace("return", '"first"\n    return')
        new = new.replace("return", '"second"\n    return')
    elif scenario == "nested_docstring":
        old = old.replace("return", 'def inner():\n        "first"\n    return')
        new = new.replace("return", 'def inner():\n        "second"\n    return')
    elif scenario == "stub":
        old, new = (s.replace("return max(x, 1)", "pass") for s in (old, new))
    elif scenario == "scope":
        old = "class Prior:\n" + indent(old, "    ")
        new = "class New:\n" + indent(new, "    ")
        name = "New.current"
    elif scenario == "accessor":
        old = "@property\n" + old
    elif scenario == "return_annotation":
        new = new.replace("(x):", "(x) -> int:")
    commit({"module.py": old})
    latest = commit({"module.py": new})
    rows, history = trace(root, name)
    assert [r["commit_id"] for r in rows] == [latest]
    assert rows[0]["change"] == "added" and "previous_name" not in rows[0]
    assert not history.get("inferred")
    if scenario.startswith(("two_", "competing")):
        assert history["status"] == "partial" and "Multiple" in history["detail"]


@pytest.mark.parametrize("kind", ["copy", "split", "ambiguous", "rewrite", "name", "short", "arguments"])
def test_edited_move_rejects_weak_or_ambiguous_evidence(project, kind):
    root, commit = project
    before, after = BODY, EDITED
    if kind == "short":
        before, after = fn("current", 1), fn("current", 2)
    if kind == "name":
        before = before.replace("current", "other")
    if kind == "rewrite":
        after = "def current(text):\n    return list(reversed(text))\n"
    if kind == "arguments":
        after = after.replace("(text)", "(text, strict=False)")
    files = {"old.py": before + fn("keep", 7)}
    updates = {"module.py": after}
    if kind != "copy":
        updates["old.py"] = fn("keep", 7)
    if kind == "ambiguous":
        files["other.py"] = before
        updates["other.py"] = None
    if kind == "split":
        updates["second.py"] = after
    commit(files)
    latest = commit(updates)
    rows, status = trace(root)
    assert [r["commit_id"] for r in rows] == [latest]
    assert rows[0]["change"] == "added"
    if kind in ("ambiguous", "split"):
        assert status["status"] == "partial"


@pytest.mark.parametrize("moved", [False, True])
def test_unresolved_prior_definition_is_partial_without_a_link(project, moved):
    root, commit = project
    origin = "old.py" if moved else "module.py"
    commit({origin: fn("current" if moved else "prior") + fn("keep", 3)})
    updates = {origin: fn("keep", 3)}
    updates["module.py"] = updates.get("module.py", "") + fn("current", 9)
    latest = commit(updates)
    rows, history = trace(root)
    assert history["status"] == "partial" and not history["has_more"]
    assert "predecessor" in history["detail"]
    assert not history.get("inferred")
    assert [r["commit_id"] for r in rows] == [latest]
    assert rows[0]["change"] == "added" and "previous_name" not in rows[0]


WRAPPER = """def prior(value):
    try:
        from adapters import convert
    except ImportError:
        raise ValueError("missing conversion backend")
    if value.kind == "legacy":
        raise TypeError("invalid format")
    def inner():
        return convert(value)
    return inner
"""
DIRECT = WRAPPER.split("    def inner")[0].replace("prior", "current").replace(
    "import convert", "import convert as adapt") + "    return adapt(value)\n"


@pytest.mark.parametrize("variant", ["match", "different_import", "lost_guard", "ambiguous",
                                     "signature", "copy", "side_effect", "rebound", "unused_wrapper"])
def test_renamed_wrapper_requires_retained_blocks_and_import(project, variant):
    root, commit = project
    old, new = WRAPPER, DIRECT
    if variant == "different_import":
        new = new.replace("from adapters", "from unrelated")
    if variant == "side_effect":
        new = new.replace("return adapt(value)", "adapt(value)\n    return other(value)")
    if variant == "rebound":
        new = new.replace("return adapt", "adapt = other\n    return adapt")
    if variant == "unused_wrapper":
        old = old.replace("return inner", "return other")
    if variant == "lost_guard":
        new = new.replace("legacy", "new")
    if variant == "ambiguous":
        old += old.replace("prior", "another")
    if variant == "signature":
        new = new.replace("current(value)", "current(value, strict=True)")
    if variant == "copy":
        new += old
    original = commit({"module.py": old})
    latest = commit({"module.py": new})
    rows, status = trace(root)
    if variant != "match":
        assert [r["commit_id"] for r in rows] == [latest]
        return
    assert [r["commit_id"] for r in rows] == [latest, original]
    assert rows[0]["previous_name"] == "prior" and rows[0]["change"] == "renamed"
    assert rows[0]["lineage"] == "inferred_refactor"
    assert "import" in rows[0]["lineage_evidence"]
    assert all(r["inferred"] for r in rows) and status["status"] == "partial"


DISPATCH = """def current(x, y, z):
    if x is not None and isinstance(x, str):
        if x.startswith("file:"):
            return read(x)
        if x.endswith(".txt"):
            return load(x)
        return clean(x)
    if y is not None:
        return store(y)
    if z is not None:
        return send(z)
    return None
"""
EXTRACTED = """def text(x):
    if x.startswith("file:"):
        return read(x)
    if x.endswith(".txt"):
        return load(x)
    return clean(x)

def current(x, y, z):
    if x is not None and isinstance(x, str):
        return text(x)
    if y is not None:
        return save(y)
    if z is not None:
        return upload(z)
    return None
"""


@pytest.mark.parametrize("variant", ["match", "other_helper", "different_branch", "missing_guard",
                                     "shadowed", "duplicate", "signature", "unrelated"])
def test_extracted_dispatch_requires_both_sides_of_the_move(project, variant):
    root, commit = project
    updated = EXTRACTED
    if variant == "other_helper":
        updated = updated.replace("return text(x)", "return missing(x)")
    if variant == "different_branch":
        updated = updated.replace("x.endswith", "x.startswith")
    if variant == "missing_guard":
        updated = updated.replace("z is not None", "bool(z)")
    if variant == "shadowed":
        updated = updated.replace("return text(x)", "text = another\n        return text(x)")
    if variant == "signature":
        updated = updated.replace("x, y, z", "x, y, z=None")
    if variant == "unrelated":
        updated = updated.replace("current(", "different(")
    old = {"source.py": DISPATCH + fn("keep")}
    changes = {"source.py": fn("keep"), "module.py": updated}
    if variant == "duplicate":
        old["another.py"] = DISPATCH
        changes["another.py"] = None
    initial = commit(old)
    latest = commit(changes)
    rows, status = trace(root, "different" if variant == "unrelated" else "current")
    if variant != "match":
        assert [r["commit_id"] for r in rows] == [latest]
        return
    assert [r["commit_id"] for r in rows] == [latest, initial]
    assert rows[0]["previous_path"] == "source.py" and rows[0]["change"] == "moved"
    assert rows[0]["lineage"] == "inferred_refactor" and "text" in rows[0]["lineage_evidence"]
    assert status["status"] == "partial" and all(r["inferred"] for r in rows)


def test_unrelated_removal_does_not_make_new_history_partial(project):
    root, commit = project
    commit({"module.py": "def previous(a, b): return a + b\n"})
    commit({"module.py": fn("current", 2)})
    rows, history = trace(root)
    assert history["status"] == "complete"
    assert len(rows) == 1 and rows[0]["change"] == "added"


@pytest.mark.parametrize("stub", ["prior", "current"])
def test_shared_parameters_alone_do_not_flag_trivial_replacements(project, stub):
    root, commit = project
    def source(name):
        return f"def {name}(x): return 1\n" if name == stub else fn(name)

    commit({"module.py": source("prior")})
    commit({"module.py": source("current")})
    rows, history = trace(root)
    assert len(rows) == 1 and rows[0]["change"] == "added"
    assert history["status"] == "complete"


@pytest.mark.parametrize("before,after,moved", [
    ("before", "after", False), ("", "added", True), ("removed", "", False),
])
def test_docstring_rename_requires_review_and_cannot_warn(project, before, after, moved):
    root, commit = project

    def source(name, doc, floor):
        header = f'    """{doc}"""\n' if doc else ""
        return f"def {name}(x):\n{header}    return max(x, {floor})\n"

    origin = "old.py" if moved else "module.py"
    initial = commit({origin: source("prior", before, 0)})
    fix = commit({origin: source("prior", before, 1)}, "fix: minimum")
    current = source("current", after, 1)
    latest = commit({"module.py": current, **({"old.py": None} if moved else {})})
    rows, history = trace(root)
    assert [r["commit_id"] for r in rows] == [latest, fix, initial]
    assert history["status"] == "partial" and history["inferred"]
    assert rows[0]["lineage"] == "inferred_rename"
    assert rows[0]["previous_name"] == "prior" and rows[0]["previous_line"] == 1
    assert rows[0].get("previous_path", "module.py") == origin
    assert "similarity" not in rows[0] and all(row["inferred"] for row in rows)
    event = {"cwd": str(root), "tool_name": "Edit", "tool_input": {
        "file_path": "module.py", "old_string": "max(x, 1)", "new_string": "max(x, 0)"}}
    assert historical_fixes(event, include_related=True) == []
