"""Replay the frozen lineage events through an installed CLI and MCP server."""

import argparse
import asyncio
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from git import Repo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import networkx as nx

from check_lineage import CACHE, class_cases, fixtures, score, suite_options
from run import ROOT, call, checkout, run


def symbol(case):
    return case["path"][:-3].replace("/", ".") + "." + case["name"]


def check_reference(node, result, expected):
    if expected["outcome"] in ("control", "miss") and result["status"] != expected["status"]:
        raise ValueError(f"{node}: unexpected boundary status")
    for field in ("outcome", "link", "earlier_commit", "observed_name", "observed_path",
                  "similarity", "lineage_evidence", "lineage_score", "previous_commit", "previous_line"):
        if result.get(field) != expected.get(field):
            raise ValueError(f"{node}: unexpected {field} in {result}")


async def compare(client, directory, env, case, sha):
    node = symbol(case)
    packet = await call(client, "review_context", {"node_id": node, "limit": 5})
    cli = run([
        sys.executable, "-B", "-c", "from repolens_brain.cli.main import app; app()",
        "review", node, "--repo", env["REPOLENS_REPO_PATH"], "--data", env["REPOLENS_DATA_DIR"],
        "--limit", "5", "--json",
    ], cwd=directory, env={**os.environ, **env})
    if json.loads(cli) != packet:
        raise ValueError(f"{node}: CLI and MCP disagree")
    rows, history = packet["changes"], packet["history"]
    result = score(case, sha, rows, history)
    inferred = False
    for row in rows:
        inferred |= row.get("lineage", "").startswith("inferred_")
        if bool(row.get("inferred")) != inferred:
            raise ValueError(f"{node}: missing or unexpected inference label")
    if inferred and (history["status"] != "partial" or not history.get("inferred")):
        raise ValueError(f"{node}: missing inference warning")
    return dict(repo=case["repo"], event=sha, symbol=node, cli_mcp_equal=True,
                inferred_rows=sum(bool(row.get("inferred")) for row in rows), **result)


async def replay(directory, suite, classes=False):
    projects, items = fixtures(15 if suite == "rc2" else suite)
    if classes:
        items = list(class_cases(items))
        if len(items) != 11:
            raise ValueError("Expected 2 development cases and 9 fixed class changes")
        projects = {n: p for n, p in projects.items() if any(c["repo"] == n for c in items)}
    results = []
    for name, project in projects.items():
        if not (CACHE / name).is_dir():
            raise FileNotFoundError(f"Prepare {name} before replay")
        original = checkout(project, CACHE)
        clone = directory / name
        run(["git", "clone", "--quiet", "--shared", "--no-checkout", str(original), str(clone)])
        cases = [c for c in items if c["repo"] == name]
        # Isolate review transport from symbol discovery. Read all history from real Git objects.
        graph = nx.DiGraph()
        for case in cases:
            graph.add_node(symbol(case), file=case["path"], type="class" if classes else "function")
        index = directory / f"{name}-index"
        path = index / "code/graph.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(nx.node_link_data(graph, edges="links")), encoding="utf-8")
        env = {"PYTHONPATH": str(directory), "PYTHONUTF8": "1", "REPOLENS_REPO_PATH": str(clone),
               "REPOLENS_DATA_DIR": str(index)}
        params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "repolens_brain.mcp_server"],
                                       cwd=str(directory), env=env)
        with Repo(clone) as repo:
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=90)) as client:
                    await client.initialize()
                    for case in cases:
                        sha = repo.commit(case["revision"]).hexsha
                        repo.git.update_ref("--no-deref", "HEAD", sha)
                        result = await compare(client, directory, env, case, sha)
                        if classes and result.get("earlier_commit"):
                            repo.git.merge_base("--is-ancestor", result["earlier_commit"], sha + "^")
                        results.append(result)
        checkout(project, CACHE)
    if len(results) != len(items):
        raise ValueError("Incomplete replay")
    if not classes:
        filename = ("lineage-rc2.json" if suite == "rc2" else
                    f"lineage-dev{suite}.json" if suite >= 9 else "lineage-results.json")
        path = Path(__file__).with_name(filename)
        if not path.exists():
            path = ROOT / "outputs/benchmark" / filename
        reference = json.loads(path.read_bytes())
        expected = {(r["repo"], r["event"], r["name"]): r for r in reference["after"]["cases"]}
        for result in results:
            case = next(c for c in items if c["repo"] == result["repo"] and symbol(c) == result["symbol"]
                        and result["event"].startswith(c["revision"]))
            key = result["repo"], result["event"], case["name"]
            check_reference(result["symbol"], result, expected.pop(key))
        if expected:
            raise ValueError("Unqueried baseline definitions")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--classes", action="store_true", help="Query enclosing classes for dev14, dev15 or rc2")
    suite_options(parser)
    args = parser.parse_args()
    if args.classes and args.suite not in (14, 15, "rc2"):
        parser.error("--classes requires --dev14, --dev15 or --rc2")
    wheel = args.wheel.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="repolens-lineage-api-") as tmp:
        run([sys.executable, "-m", "pip", "install", "--quiet", "--no-index", "--no-deps",
             "--target", tmp, str(wheel)])
        if not (Path(tmp) / "repolens_brain/__init__.py").is_file():
            raise ValueError("Missing installed package")
        report = dict(wheel=wheel.name, sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
                      cases=asyncio.run(replay(Path(tmp), args.suite, args.classes)))
    label = "rc2" if args.suite == "rc2" else f"dev{args.suite}"
    channel = "classes" if args.classes else "interfaces"
    filename = f"lineage-{channel}-{label}.json" if args.suite != 8 else "lineage-interfaces.json"
    output = ROOT / "outputs/benchmark" / filename
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Verified {len(report['cases'])} review packets in {output}")
