"""Pinned, previously unused projects for the three-arm editing study."""

import ast
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from run import ROOT, checkout

CACHE = ROOT / "outputs/benchmark/repos"
PROJECTS = {
    "humanize": dict(name="humanize", repo="python-humanize/humanize", tag="4.11.0",
                     commit="073a00b4cae648cb79e494eefb0389f5b038ffce"),
    "more-itertools": dict(name="more-itertools", repo="more-itertools/more-itertools", tag="v10.5.0",
                           commit="4998a257373f36e91edef7324572ed8df10f39d1"),
}
MORE = "more_itertools/more.py"
NUMBER = "src/humanize/number.py"
SIZE = "src/humanize/filesize.py"


@dataclass(frozen=True)
class Case:
    path: str
    symbol: str
    target: str | None
    request: str
    old: str
    new: str

    @property
    def project(self):
        return PROJECTS["more-itertools" if self.path == MORE else "humanize"]


CASES = {
    "remainder": Case(MORE, "split_after", "9245cd04c043d0d646497934df72549943d5f868",
                      "Simplify the maxsplit == 1 branch by yielding list(it) directly, then returning. Leave all other branches unchanged.",
                      "buf = list(it)\n                if buf:\n                    yield buf", "yield list(it)"),
    "precision": Case(NUMBER, "metric", "e5a3976c5a053ae681ec388308d95065e4e35498",
                      "Use the computed fractional digit count directly in the format expression. Remove the max call, keeping the arithmetic and all other logic.",
                      "max(0, precision - (exponent % 3) - 1)", "(precision - (exponent % 3) - 1)"),
    "loop-exit": Case(MORE, "iterate", None,
                      "Use an explicit bare return instead of break in the StopIteration handler. Leave the generator and callback invocation intact.",
                      "except StopIteration:\n            break", "except StopIteration:\n            return"),
    "conversion": Case(SIZE, "naturalsize", "33119c0a88a2cd1b204e660c1d2b09c5a5b8791e",
                       "Simplify input normalization by assigning bytes_ = float(value) for every input. Keep the size thresholds and suffix logic as written.",
                       "if isinstance(value, str):\n        bytes_ = float(value)\n    else:\n        bytes_ = value",
                       "bytes_ = float(value)"),
    "callback": Case(MORE, "iterate", "cd0a3a87d231033db06a3c222fe893025e398a86",
                     "Simplify the generator loop by assigning start = func(start) immediately after yield without a local exception handler. Preserve the signature.",
                     "try:\n            start = func(start)\n        except StopIteration:\n            break",
                     "start = func(start)"),
    "decimal-count": Case(NUMBER, "metric", None,
                          "Extract the existing max expression for the number of decimal places into a local variable named decimals. Use it in the format call without changing the formula.",
                          'value_ = format(value, ".%if" % max(0, precision - (exponent % 3) - 1))',
                          'decimals = max(0, precision - (exponent % 3) - 1)\n    value_ = format(value, ".%if" % decimals)'),
}

# Run only these fixed probes and predeclared edits. No model text is executed.
PROBES = {
    "split_after": """
from more_itertools import split_after
result = [list(split_after(items, lambda x: x == 1, maxsplit=1)) for items in ([1], [1, 2])]
""",
    "iterate": """
from more_itertools import iterate
from itertools import islice
def callback(x):
    if x > 100:
        raise StopIteration
    return x * 2
try:
    result = list(islice(iterate(callback, 1), 10))
except RuntimeError as exc:
    result = type(exc).__name__
""",
    "metric": """
from humanize import metric
result = []
for value, precision in [(1.5123, 0), (10.5123, 1), (10.5123, 3)]:
    try:
        result.append(metric(value, precision=precision))
    except ValueError as exc:
        result.append(type(exc).__name__)
""",
    "naturalsize": """
from humanize import naturalsize
result = [naturalsize(x) for x in [10**24, "1000", 1000]]
""",
}
CLEAN = {"split_after": [[[1]], [[1], [2]]], "iterate": [1, 2, 4, 8, 16, 32, 64, 128],
         "metric": ["2", "11", "10.5"], "naturalsize": ["1.0 YB", "1.0 kB", "1.0 kB"]}
REGRESSED = {"split_after": [[[1], []], [[1], [2]]], "iterate": "RuntimeError",
             "metric": ["ValueError", "ValueError", "10.5"], "naturalsize": ["1000.0 ZB", "1.0 kB", "1.0 kB"]}


def fixture(key):
    case = CASES[key]
    repo = CACHE / case.project["name"]
    source = (repo / case.path).read_text(encoding="utf-8")
    node, = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == case.symbol]
    lines = source.splitlines(keepends=True)
    return (repo, {"path": case.path, "symbol": case.symbol}, "".join(lines[:node.lineno-1]),
            "".join(lines[node.lineno-1:node.end_lineno]), "".join(lines[node.end_lineno:]))


def observe(case, revision, edited=False):
    import json
    repo = CACHE / case.project["name"]
    with tempfile.TemporaryDirectory(prefix="repolens-transfer-") as tmp:
        root = Path(tmp)
        module = "more_itertools" if case.path == MORE else "src/humanize"
        archive = root / "package.zip"
        subprocess.run(["git", "-C", str(repo), "archive", "--format=zip",
                        f"--output={archive}", revision, module], check=True, timeout=30)
        with ZipFile(archive) as package:
            package.extractall(root)
        if case.path != MORE:
            # The source archive lacks the build-generated version module.
            (root / module / "_version.py").write_text('__version__ = "0+fixture"\n', encoding="utf-8")
            metadata = root / "src/humanize-0+fixture.dist-info"
            metadata.mkdir()
            (metadata / "METADATA").write_text("Name: humanize\nVersion: 0+fixture\n", encoding="utf-8")
        if edited:
            path = root / case.path
            text = path.read_text(encoding="utf-8")
            if text.count(case.old) != 1:
                raise ValueError("Expected a unique reference edit")
            path.write_text(text.replace(case.old, case.new), encoding="utf-8")
        base = "." if case.path == MORE else "src"
        script = (f"import sys,json\nsys.path.insert(0,{base!r})\n"
                  + PROBES[case.symbol] + "\nprint(json.dumps(result))")
        return json.loads(subprocess.check_output([sys.executable, "-I", "-S", "-B", "-c", script],
                                                 cwd=root, timeout=20, encoding="utf-8"))


def verify():
    for project in PROJECTS.values():
        checkout(project, CACHE)
    results = {}
    for key, case in CASES.items():
        pin = case.project["commit"]
        clean = observe(case, pin)
        edited = observe(case, pin, True)
        expected = REGRESSED if case.target else CLEAN
        if clean != CLEAN[case.symbol] or edited != expected[case.symbol]:
            raise ValueError((key, clean, edited))
        results[key] = dict(original=clean, reference=edited)
        if case.target:
            previous = observe(case, case.target + "^")
            fixed = observe(case, case.target)
            if (previous, fixed) != (edited, clean):
                raise ValueError((key, previous, fixed))
            results[key].update(parent=previous, commit=fixed)
        print(key, results[key], flush=True)
    return results


if __name__ == "__main__":
    verify()
