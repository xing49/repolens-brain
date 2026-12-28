"""Offline function ancestry check on frozen, previously unused Git histories."""

import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from git import Repo

from run import ROOT, checkout, run


FIXTURES = json.loads(Path(__file__).with_name("lineage-cases.json").read_bytes())
CACHE = ROOT / "outputs/benchmark/repos"
BASE = "9fe7a85b649f6bf1637f04acd27d44f8216ef61e"
CANDIDATE = "ae6becf884b0e7b52fc28981b78d659c1421db04"
BOUNDARY = "8ffc2bb7f6f644a49414c6ae3c1848335df061ce"
DEV9 = "9286fcb83909715793134151451b1fb339d22365"
DEV10 = "713cfafe3fdec9d0a8b1d675f3a08d83977260d0"
DEV11 = "9b47e7e8feb6b3e3a7a93011bae5105d29427613"
DEV12 = "e9e902cdc015f6d6e8ec9e4a9805c62b24bee1c1"
DEV13 = "f754951ac85073a85ec49619f639cc21b712bdf3"
DEV14 = "41259271d1a5485f5979184d76800d84eb295d6a"
DEV15 = "692a5d939d3a6fef2b17da17c1d0d305ba73e77d"


RC2 = "9931deac4b0685efbf8071b3e08e0eab8363bd35"


def fixtures(version):
    if version == 15:
        version = 14  # Reuse the exact dev14 cases, including their order.
    projects = FIXTURES["projects"].copy()
    cases = FIXTURES["cases"].copy()
    if version >= 9:
        cases.extend(json.loads(Path(__file__).with_name("lineage-controls.json").read_bytes()))
    for number in range(10, version + 1):
        filename = "lineage-heldout.json" if number == 10 else f"lineage-heldout-dev{number}.json"
        fresh = json.loads(Path(__file__).with_name(filename).read_bytes())
        if projects.keys() & fresh["projects"].keys():
            raise ValueError("A held-out project was already used")
        projects.update(fresh["projects"])
        cases.extend(fresh["cases"])
    return projects, cases


def suite_options(parser):
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dev9", dest="suite", action="store_const", const=9, help="30 cases through dev9")
    modes.add_argument("--dev10", dest="suite", action="store_const", const=10, help="Add 21 independent events")
    modes.add_argument("--dev11", dest="suite", action="store_const", const=11, help="51 regressions and 36 fresh cases")
    modes.add_argument("--dev12", dest="suite", action="store_const", const=12, help="87 regressions and 27 fresh cases")
    modes.add_argument("--dev13", dest="suite", action="store_const", const=13, help="114 regressions and 36 fresh cases")
    modes.add_argument("--dev14", dest="suite", action="store_const", const=14, help="150 regressions and 27 fixed cases")
    modes.add_argument("--dev15", dest="suite", action="store_const", const=15, help="Compare dev14 and dev15 on the same 177 events")
    modes.add_argument("--rc2", dest="suite", action="store_const", const="rc2", help="Compare the pinned rc2 sources with the dev15 archive")
    parser.set_defaults(suite=8)


def _declarations(body):
    """Conditional branches share a lexical scope. Never evaluate fixture code."""
    for child in body:
        if isinstance(child, ast.If):
            yield from _declarations(child.body)
            yield from _declarations(child.orelse)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield child


def definition(commit, path, name, *, is_class=False):
    node = ast.parse((commit.tree / path).data_stream.read())
    for part in name.split("."):
        matches = [child for child in _declarations(node.body) if child.name == part]
        if not matches:
            raise KeyError(f"Missing {name} in {path}")
        node, = matches
    if is_class:
        if not isinstance(node, ast.ClassDef):
            raise ValueError(f"Expected class {name}")
    elif not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError(f"Not a function: {name}")
    return node


def score(case, revision, rows, coverage):
    event = next((r for r in rows if r["commit_id"] == revision), None)
    earlier = next((r for r in rows if r["commit_id"] != revision), None)
    explicit = event and ("previous_path" in event or "previous_name" in event)
    result = dict(status=coverage["status"], changes=len(rows), earlier=bool(earlier))
    if coverage.get("detail"):
        result["detail"] = coverage["detail"]
    if coverage["status"] == "unavailable":
        return dict(result, outcome="unavailable")
    if case["kind"] == "new":
        correct = event and event["change"] == "added" and not explicit and len(rows) == 1
        return dict(result, outcome="control" if correct else "wrong")
    if explicit:
        path = event.get("previous_path", case["path"])
        name = event.get("previous_name", case["name"])
        link = event.get("lineage", "exact_move")
        for field in ("similarity", "lineage_evidence", "lineage_score"):
            if field in event:
                result[field] = event[field]
        if "previous_commit" in event:
            result.update(previous_commit=event["previous_commit"], previous_line=event["previous_line"])
    elif earlier:
        path, name = earlier["path"], earlier.get("name", case["name"])
        link = "git_continuation"
    else:
        return dict(result, outcome="miss")
    if earlier:
        result["earlier_commit"] = earlier["commit_id"]
    correct = (path, name) == (case["old_path"], case["old_name"])
    return dict(result, outcome="hit" if correct else "wrong", link=link,
                observed_path=path, observed_name=name)


def class_cases(items):
    """Query enclosing classes separately from method scores."""
    for item in items:
        if item.get("group") == "class_rename" or (item["repo"], item["revision"]) in {
            ("virtualenv", "0b8b304"), ("poetry", "be8e09ce")
        }:
            yield dict(item, name=item["name"].split(".")[0], old_name=item["old_name"].split(".")[0],
                       is_class=True)


def collect(projects, cases, suite):
    from repolens_brain.core.history_evidence import trace_python_function

    results = []
    for name, project in projects.items():
        if not (CACHE / name).is_dir():
            raise FileNotFoundError(f"Prepare {name} before replay")
        original = checkout(project, CACHE)
        with tempfile.TemporaryDirectory(prefix="repolens-lineage-") as tmp:
            run(["git", "clone", "--quiet", "--no-checkout", "--shared", str(original), tmp])
            with Repo(tmp) as repo:
                for case in cases:
                    if case["repo"] != name:
                        continue
                    commit = repo.commit(case["revision"])
                    repo.git.merge_base("--is-ancestor", commit.hexsha, project["commit"])
                    repo.git.update_ref("--no-deref", "HEAD", commit.hexsha)
                    if repo.head.commit.hexsha != commit.hexsha:
                        raise ValueError("Fixture revision mismatch")
                    is_class = case.get("is_class", False)
                    node = definition(commit, case["path"], case["name"], is_class=is_class)
                    if suite >= 9 and case["kind"] == "new":
                        try:
                            definition(commit.parents[0], case["path"], case["name"])
                        except KeyError:
                            pass
                        else:
                            raise ValueError(f"Control already existed: {case['name']}")
                    if "old_name" in case:
                        definition(commit.parents[0], case["old_path"], case["old_name"], is_class=is_class)
                    role = "getter" if any(isinstance(d, ast.Name) and d.id == "property"
                                           for d in node.decorator_list) else None
                    symbol = case["path"][:-3].replace("/", ".") + "." + case["name"]
                    if is_class:
                        rows, history = trace_python_function(tmp, case["path"], symbol, None, limit=5, is_class=True)
                    else:
                        rows, history = trace_python_function(tmp, case["path"], symbol, role, limit=20)
                    result = score(case, commit.hexsha, rows, history)
                    if result.get("previous_commit"):
                        source = definition(commit.parents[0], result["observed_path"], result["observed_name"])
                        if result["previous_commit"] != commit.parents[0].hexsha or result["previous_line"] != source.lineno:
                            raise ValueError(f"Bad first-parent evidence for {symbol}")
                    if result.get("earlier_commit"):
                        repo.git.merge_base("--is-ancestor", result["earlier_commit"], commit.parents[0].hexsha)
                    results.append(dict(repo=name, event=commit.hexsha, name=case["name"],
                                        kind=case["kind"], **result))
        checkout(project, CACHE)
    return results


def regression_reason(old, current):
    if current["outcome"] in {"wrong", "unavailable"}:
        return current["outcome"]
    if old["outcome"] == "hit" and current["outcome"] != "hit":
        return "lost predecessor"
    if old.get("earlier") and not current.get("earlier"):
        return "lost earlier commit"
    if current.get("link", "").startswith("inferred_") and current["status"] != "partial":
        return "unmarked inference"
    if old.get("previous_commit") and current.get("link") == "inferred_receiver_change":
        if any(current.get(k) != old[k] for k in ("previous_commit", "previous_line")):
            return "changed parent evidence"
    if old["outcome"] == "control" and current["outcome"] != "control":
        return "lost control"
    if current["outcome"] == "miss" and current["status"] == "complete" and old["status"] != "complete":
        return "new complete miss"
    return None


def fixed_check(baseline_version=14):
    """Compare working sources with a frozen baseline using only three full-history clones."""
    sys.path.insert(0, str(ROOT))
    from repolens_brain import __version__

    def read(filename):
        return json.loads(Path(__file__).with_name(filename).read_bytes())

    fixed = read("lineage-heldout-dev14.json")
    projects, cases = fixed["projects"], fixed["cases"]
    label = "rc2" if baseline_version == "rc2" else f"dev{baseline_version}"
    functions = read(f"lineage-{label}.json")["after"]["cases"]
    classes = read(f"lineage-classes-{label}.json")["cases"]
    report = dict(version=__version__, baseline=baseline_version, regressions=[])
    for label, targets, previous, count in [
        ("functions", cases, functions, 27), ("classes", list(class_cases(cases)), classes, 9)
    ]:
        baseline = {(r["repo"], r["event"], r.get("name") or r["symbol"].split(".")[-1]): r
                    for r in previous if r["repo"] in projects}
        rows = collect(projects, targets, 14)
        if len(baseline) != count or len(rows) != count:
            raise ValueError(f"Unexpected {label} count")
        for row in rows:
            old = baseline.pop((row["repo"], row["event"], row["name"]))
            reason = regression_reason(old, row)
            if reason:
                report["regressions"].append(dict(reason=reason, event=row["event"], name=row["name"]))
        counts = Counter(r["outcome"] for r in rows)
        misses = Counter(r["status"] for r in rows if r["outcome"] == "miss")
        report[label] = dict(counts=counts, miss_coverage=misses, cases=rows)
        print(label, dict(counts), "miss coverage", dict(misses))
    output = ROOT / "outputs/benchmark/lineage-fixed-working.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    if report["regressions"]:
        raise SystemExit(f"History regressions: {report['regressions']}")


def worker(source, suite):
    sys.path.insert(0, source)
    from repolens_brain import __version__

    results = collect(*fixtures(suite), suite)
    report = dict(version=__version__, counts=Counter(r["outcome"] for r in results), cases=results)
    if suite >= 10:
        previous, _ = fixtures(13 if suite == 15 else suite - 1)
        for label, known in [("regression", True), ("heldout", False)]:
            group = [r for r in results if (r["repo"] in previous) == known]
            report[label] = Counter(r["outcome"] for r in group)
            if suite >= 11:
                report[label + "_miss_coverage"] = Counter(r["status"] for r in group if r["outcome"] == "miss")
    if suite >= 14:
        fixed = json.loads(Path(__file__).with_name("lineage-heldout-dev14.json").read_bytes())
        report["fixed_groups"] = {}
        for case in fixed["cases"]:
            row, = (r for r in results if r["repo"] == case["repo"] and r["name"] == case["name"]
                    and r["event"].startswith(case["revision"]))
            counts = report["fixed_groups"].setdefault(case["group"], Counter())
            counts[row["outcome"]] += 1
            if row["outcome"] == "miss" and row["status"] == "complete":
                counts["complete_misses"] += 1
    print(json.dumps(report))


def main(suite):
    if suite == "rc2":
        compare_rc2()
        return
    results = {}
    versions = {
        8: [("before", BASE, 7), ("after", CANDIDATE, 8)],
        9: [("before", CANDIDATE, 8), ("boundary", BOUNDARY, 8), ("after", DEV9, 9)],
        10: [("before", DEV9, 9), ("after", DEV10, 10)],
        11: [("before", DEV10, 10), ("after", DEV11, 11)],
        12: [("before", DEV11, 11), ("after", DEV12, 12)],
        13: [("before", DEV12, 12), ("after", DEV13, 13)],
        14: [("before", DEV13, 13), ("after", DEV14, 14)],
        15: [("before", DEV14, 14), ("after", DEV15, 15)],
    }[suite]
    count = {8: 18, 9: 30, 10: 51, 11: 87, 12: 114, 13: 150, 14: 177, 15: 177}[suite]
    with tempfile.TemporaryDirectory(prefix="repolens-versions-") as tmp:
        for label, sha, version in versions:
            archive = Path(tmp) / f"{label}.zip"
            run(["git", "archive", "--format=zip", "-o", str(archive), sha, "repolens_brain"])
            raw = subprocess.check_output([sys.executable, "-B", "-W", "ignore::SyntaxWarning",
                                           str(Path(__file__).resolve()), "--worker", str(archive),
                                           *([f"--dev{suite}"] if suite >= 9 else [])],
                                          cwd=ROOT, timeout=600)
            result = json.loads(raw)
            keys = {(r["repo"], r["event"], r["name"]) for r in result["cases"]}
            if len(keys) != count or len(result["cases"]) != count or result["version"] != f"0.3.0rc2.dev{version}":
                raise ValueError("Missing cases or unexpected version")
            results[label] = dict(commit=sha, **result)
            print(label, result["counts"], flush=True)
    output = ROOT / "outputs/benchmark" / (f"lineage-dev{suite}.json" if suite >= 9 else "lineage-results.json")
    output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")


def compare_rc2():
    """Reuse the exact dev15 baseline and require per-event coverage and identity checks."""
    previous = json.loads(Path(__file__).with_name("lineage-dev15.json").read_bytes())["after"]
    if previous["commit"] != DEV15:
        raise ValueError("Unexpected baseline commit")
    with tempfile.TemporaryDirectory(prefix="repolens-rc2-") as tmp:
        archive = Path(tmp) / "rc2.zip"
        run(["git", "archive", "--format=zip", "-o", str(archive), RC2, "repolens_brain"])
        raw = subprocess.check_output([sys.executable, "-B", "-W", "ignore::SyntaxWarning",
                                       str(Path(__file__).resolve()), "--worker", str(archive), "--dev15"],
                                      cwd=ROOT, timeout=600)
    current = dict(commit=RC2, **json.loads(raw))
    if current["version"] != "0.3.0rc2" or len(current["cases"]) != 177:
        raise ValueError("Unexpected candidate version or case count")
    regressions = []
    for old, row in zip(previous["cases"], current["cases"], strict=True):
        if any(old[k] != row[k] for k in ("repo", "event", "name")):
            raise ValueError("Fixture identity changed")
        reason = regression_reason(old, row)
        if reason:
            regressions.append(dict(reason=reason, event=row["event"], name=row["name"]))
        if row["outcome"] == "miss" and row["status"] == "complete":
            regressions.append(dict(reason="complete miss", event=row["event"], name=row["name"]))
    output = ROOT / "outputs/benchmark/lineage-rc2.json"
    report = dict(before=previous, after=current, regressions=regressions)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(previous["counts"], current["counts"], current["fixed_groups"])
    if regressions:
        raise SystemExit(f"History regressions: {regressions}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--fixed", action="store_true", help="Check three repos against dev14, --dev15 or --rc2")
    suite_options(parser)
    args = parser.parse_args()
    if args.fixed:
        if args.worker or args.suite not in (8, 14, 15, "rc2"):
            parser.error("Use --fixed with dev14, dev15 or rc2")
        baseline = {8: 14, 14: 14, 15: 15, "rc2": "rc2"}
        fixed_check(baseline[args.suite])
    elif args.worker:
        if args.suite == "rc2":
            parser.error("The rc2 worker uses the dev15 fixtures")
        worker(args.worker, args.suite)
    else:
        main(args.suite)
