"""Compare production CALLS edges with manually reviewed, pinned Python call sites."""

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from run import CASES_PATH, ROOT, checkout, git, run


def verify_witnesses(repo, name, targets):
    """Use Python's AST to verify caller locations independently of the graph."""
    sites = {}
    definitions = set()

    def visit(node, scope):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope += "." + node.name
            definitions.add(scope)
        if isinstance(node, ast.Call):
            sites.setdefault(scope, set()).add(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    for source in (repo / "src" / name).glob("*.py"):
        visit(ast.parse(source.read_bytes()), source.stem)
    for target, callers in targets.items():
        if target not in definitions:
            raise ValueError(f"Unknown target {target}")
        for caller, lines in callers.items():
            if not lines or not set(lines) <= sites.get(caller, set()):
                raise ValueError(f"Missing source witness for {caller} -> {target}")


def metrics(rows):
    tp = sum(len(row["correct"]) for row in rows)
    fp = sum(len(row["extra"]) for row in rows)
    fn = sum(len(row["missed"]) for row in rows)
    return {
        "targets": len(rows), "true_positive": tp, "false_positive": fp, "false_negative": fn,
        "exact_sets": sum(row["indexed"] and not row["extra"] and not row["missed"] for row in rows),
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "f1": round(2 * tp / (2 * tp + fp + fn), 4) if 2 * tp + fp + fn else None,
    }


def measure(source, repo, name, targets):
    with tempfile.TemporaryDirectory(prefix="caller-index-") as directory:
        env = {**os.environ, "PYTHONPATH": str(source), "PYTHONUTF8": "1"}
        run([sys.executable, "-c", "from repolens_brain.cli.main import app; app()",
             "scan", str(repo), "--output", directory, "--lang", "python"], cwd=source, env=env)
        data = json.loads((Path(directory) / "graph.json").read_text(encoding="utf-8"))
    prefix = f"src.{name}."
    functions = {n["id"] for n in data["nodes"] if n["type"] == "function"}
    calls = {target: set() for target in targets}
    for edge in data["links"]:
        caller = edge["source"]
        if edge["type"] != "CALLS" or caller not in functions or not caller.startswith(prefix):
            continue
        target = edge["target"]
        if target.startswith(prefix) and target[len(prefix):] in calls:
            calls[target[len(prefix):]].add(caller[len(prefix):])
    rows = []
    for target, expected in targets.items():
        found = calls[target]
        rows.append({
            "target": target, "indexed": prefix + target in functions,
            "correct": sorted(found & expected.keys()), "missed": sorted(expected.keys() - found),
            "extra": sorted(found - expected.keys()),
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    if not (source / "repolens_brain" / "__init__.py").is_file():
        parser.error("--source must point to a RepoLens source checkout")
    targets = json.loads(Path(__file__).with_name("caller-cases.json").read_text(encoding="utf-8"))
    pins = json.loads(CASES_PATH.read_text(encoding="utf-8"))["projects"]
    projects = {}
    digest = hashlib.sha256()
    for file in sorted((source / "repolens_brain").rglob("*.py")):
        digest.update(file.relative_to(source).as_posix().encode() + b"\0")
        digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    for project in pins:
        name = project["name"]
        repo = checkout(project, ROOT / "outputs/benchmark/repos")
        verify_witnesses(repo, name, targets[name])
        rows = measure(source, repo, name, targets[name])
        if git(repo, "status", "--porcelain") or git(repo, "rev-parse", "HEAD") != project["commit"]:
            raise RuntimeError("Checkout changed")
        projects[name] = {"revision": project["commit"], "metrics": metrics(rows), "cases": rows}
        print(name, metrics(rows))
    overall = metrics([row for result in projects.values() for row in result["cases"]])
    print("combined", overall)
    result = {"python_source_sha256": digest.hexdigest(), "metrics": overall, "projects": projects}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
