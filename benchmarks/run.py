"""Run the pinned Python history comparison using Git and RepoLens MCP."""

import argparse
import ast
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = Path(__file__).with_name("cases.json")
LIMIT = 20


def run(command, *, env=None, cwd=ROOT):
    completed = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    if completed.returncode:
        raise RuntimeError(f"{command!r} failed ({completed.returncode})\n{completed.stderr}")
    return completed.stdout.rstrip()


def git(repo, *args):
    return run(["git", "-C", str(repo), *args])


def checkout(project, root):
    path = root / project["name"]
    if not path.exists():
        root.mkdir(parents=True, exist_ok=True)
        run([
            "git", "-c", "advice.detachedHead=false", "clone", "--quiet",
            "--single-branch", "--branch", project["tag"],
            f"https://github.com/{project['repo']}.git", str(path),
        ])
    if git(path, "rev-parse", "HEAD") != project["commit"]:
        raise ValueError(f"{path} must be checked out at {project['commit']}")
    if git(path, "rev-parse", "--is-shallow-repository") != "false":
        raise ValueError(f"{path} needs full history. Use git fetch --unshallow.")
    if git(path, "status", "--porcelain"):
        raise ValueError(f"{path} must be a clean checkout.")
    return path


def function_range(source_file, symbol, *, property_getter=False):
    """Locate the same supplied symbol without using RepoLens's index."""
    node = ast.parse(source_file.read_bytes(), filename=str(source_file))
    parts = symbol.split(".")
    for i, part in enumerate(parts):
        matches = [
            child for child in getattr(node, "body", [])
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and child.name == part
        ]
        if property_getter and i == len(parts) - 1:
            matches = [
                candidate for candidate in matches
                if any(
                    isinstance(decorator, ast.Name) and decorator.id == "property"
                    for decorator in candidate.decorator_list
                )
            ]
        if len(matches) != 1:
            raise ValueError(f"Expected one definition of {symbol} in {source_file}")
        node = matches[0]
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError(f"{symbol} is not a function")
    start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    return start, node.end_lineno


def rank(commit, observed):
    return next((i for i, sha in enumerate(observed, 1) if sha and commit.startswith(sha)), None)


def ms(start):
    return round((perf_counter() - start) * 1000, 2)


async def call(client, tool, arguments):
    response = await client.call_tool(tool, arguments)
    if response.isError:
        details = [getattr(item, "text", "") for item in response.content]
        raise RuntimeError(f"{tool} failed: {details}")
    payload = getattr(response, "structuredContent", None)
    return payload if payload is not None else json.loads(response.content[0].text)


def result_for_git(repo, case, line_range):
    first, last = line_range
    return git(
        repo, "log", "--no-patch", "--format=%H", f"-{LIMIT}",
        "-L", f"{first},{last}:{case['path']}", "HEAD",
    ).splitlines()


def check_rationale(case, git_message, trace, why):
    probe = case.get("rationale_probe")
    if probe is None:
        return None
    location = probe["location"]
    if location == "not_stated_in_commit":
        return {"location": location, "mcp_returned_reason": bool(
            any(match.get("reason") for match in why["matches"])
        )}
    phrase = probe["phrase"].casefold()
    target = case["commit"]
    mcp_evidence = [
        row["message"] for row in trace["symbol_changes"]
        if target.startswith(row["commit_id"])
    ]
    mcp_evidence.extend(
        row.get("reason", "") for row in trace["decisions_from_commits"]
        if target.startswith(row["commit_id"])
    )
    return {
        "location": location,
        "git_full_message_contains_clue": bool(git_message and phrase in git_message.casefold()),
        "mcp_trace_contains_clue": any(phrase in evidence.casefold() for evidence in mcp_evidence),
    }


async def evaluate_project(project, cache, repeats, env, repolens_root):
    repo = checkout(project, cache / "repos")
    order = git(repo, "rev-list", "HEAD").splitlines()
    positions = {commit: i for i, commit in enumerate(order, 1)}
    rows = []
    with tempfile.TemporaryDirectory(prefix=f"{project['name']}-", dir=cache) as tmp:
        index = Path(tmp) / "index"
        start = perf_counter()
        run([
            sys.executable, "-c", "from repolens_brain.cli.main import app; app()",
            "all", str(repo), "--lang", "python", "--output", str(index),
        ], env=env, cwd=repolens_root)
        index_ms = ms(start)
        cached = json.loads((index / "evolution" / "evolution_cache.json").read_text(encoding="utf-8"))
        cached_ids = [event["commit_id"] for event in cached]
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "repolens_brain.mcp_server"], cwd=str(repolens_root),
            env={**env, "REPOLENS_REPO_PATH": str(repo), "REPOLENS_DATA_DIR": str(index)},
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=90)) as client:
                await client.initialize()
                for case in project["cases"]:
                    target = case["commit"]
                    lines = function_range(
                        repo / case["path"], case["symbol"],
                        property_getter=case.get("property_getter", False),
                    )
                    module = ".".join(Path(case["path"]).with_suffix("").parts)
                    arguments = {"node_id": f"{module}.{case['symbol']}"}

                    # Warm the same query once on both sides. Capture the initial
                    # MCP engine load separately on the first case in each repo.
                    result_for_git(repo, case, lines)
                    start = perf_counter()
                    trace = await call(client, "trace_decision_chain", arguments)
                    if not rows:
                        first_mcp_trace_ms = ms(start)
                    if "error" in trace:
                        raise RuntimeError(f"{case['id']}: {trace['error']}")

                    git_times = []
                    mcp_times = []
                    for _ in range(repeats):
                        start = perf_counter()
                        git_history = result_for_git(repo, case, lines)
                        git_times.append(ms(start))
                        start = perf_counter()
                        trace = await call(client, "trace_decision_chain", arguments)
                        mcp_times.append(ms(start))

                    git_rank = rank(target, git_history)
                    git_message = git(repo, "show", "-s", "--format=%B", target) if git_rank else None
                    why = await call(client, "ask_why", {"question": case["question"]})
                    symbols = trace["symbol_changes"]
                    mcp_rank = rank(target, [item["commit_id"] for item in symbols])
                    mcp_hit = symbols[mcp_rank - 1] if mcp_rank else {}
                    follow_hit = None
                    if "historical_path" in case:
                        history = git(repo, "log", "--follow", "--format=%H", "--", case["path"])
                        follow_hit = target in history.splitlines()
                    rows.append({
                        "id": case["id"],
                        "line_range": lines,
                        "target_rev_list_position": positions[target],
                        "target_in_repolens_index": rank(target, cached_ids) is not None,
                        "git_target_rank": git_rank,
                        "git_returned_commits": len(git_history),
                        "git_first_five_commits": git_history[:5],
                        "git_median_ms": round(statistics.median(git_times), 2),
                        "git_follow_file_contains_target": follow_hit,
                        "mcp_target_rank": mcp_rank,
                        "mcp_target_line_in_commit": mcp_hit.get("line"),
                        "mcp_target_path_in_commit": mcp_hit.get("path"),
                        "mcp_target_accessor": mcp_hit.get("accessor"),
                        "mcp_symbol_history": trace.get("symbol_history"),
                        "mcp_returned_symbol_changes": len(symbols),
                        "mcp_first_five_commits": [item["commit_id"] for item in symbols[:5]],
                        "mcp_target_in_file_results": rank(
                            target, [item["commit_id"] for item in trace["commits"]]
                        ) is not None,
                        "mcp_median_ms": round(statistics.median(mcp_times), 2),
                        "mcp_why_matches": len(why["matches"]),
                        "rationale_probe": check_rationale(case, git_message, trace, why),
                    })
                    print(f"{case['id']}: Git rank {git_rank}, MCP rank {mcp_rank}", flush=True)
    return {
        "repo": project["repo"],
        "tag": project["tag"],
        "commit": project["commit"],
        "reachable_commits": len(order),
        "indexed_commits": len(cached),
        "index_ms": index_ms,
        "first_mcp_trace_ms": first_mcp_trace_ms,
        "cases": rows,
    }


async def main(args):
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if cases.get("schema_version") != 1:
        raise ValueError("Unsupported benchmark fixture schema")
    cache = args.cache.resolve()
    repolens_root = args.repolens_root.resolve()
    if not (repolens_root / "repolens_brain" / "mcp_server.py").is_file():
        raise ValueError(f"{repolens_root} is missing the RepoLens MCP server.")
    cache.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ, "PYTHONUTF8": "1", "OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": "",
        "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1", "REPOLENS_REMOTE_EMBEDDINGS": "0",
    }
    projects = []
    for project in cases["projects"]:
        projects.append(await evaluate_project(project, cache, args.repeats, env, repolens_root))
    rows = [row for project in projects for row in project["cases"]]
    source = hashlib.sha256()
    source_files = sorted((repolens_root / "repolens_brain").rglob("*.py"))
    for path in [repolens_root / "pyproject.toml", *source_files]:
        source.update(path.relative_to(repolens_root).as_posix().encode())
        source.update(b"\0")
        source.update(hashlib.sha256(path.read_bytes()).digest())
    report = {
        "schema_version": 1,
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": {
            "git": run(["git", "--version"]),
            "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.machine()}",
            "mcp": version("mcp"),
            "repolens_commit": git(repolens_root, "rev-parse", "HEAD"),
            "repolens_version": run(
                [sys.executable, "-c", "from repolens_brain import __version__; print(__version__)"],
                cwd=repolens_root,
            ),
            "repolens_source_sha256": source.hexdigest(),
            "repolens_source_dirty": bool(git(
                repolens_root, "status", "--porcelain", "--", "repolens_brain", "pyproject.toml"
            )),
        },
        "repeats": args.repeats,
        "result_limit": LIMIT,
        "summary": {
            "cases": len(rows),
            "git_hits": sum(row["git_target_rank"] is not None for row in rows),
            "mcp_hits": sum(row["mcp_target_rank"] is not None for row in rows),
            "git_median_of_case_medians_ms": round(statistics.median(
                row["git_median_ms"] for row in rows
            ), 2),
            "mcp_median_of_case_medians_ms": round(statistics.median(
                row["mcp_median_ms"] for row in rows
            ), 2),
        },
        "projects": projects,
    }
    output = args.output or cache / "results.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Results saved to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "outputs" / "benchmark")
    parser.add_argument("--output", type=Path, help="Write the report to this JSON file")
    parser.add_argument("--repolens-root", type=Path, default=ROOT, help="RepoLens source checkout to run")
    parser.add_argument("--repeats", type=int, default=3)
    opts = parser.parse_args()
    if opts.repeats < 1:
        parser.error("--repeats must be at least 1")
    asyncio.run(main(opts))
