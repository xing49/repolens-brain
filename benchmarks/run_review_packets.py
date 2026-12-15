"""Compare bounded Python review packets with local native Git on pinned fixtures."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import statistics
import sys
import tempfile
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from run import CASES_PATH, ROOT, call, checkout, function_range, git, ms, run


WINDOW = 3
SCAN = 20
PREVIEW = (600, 1200)
TERMS = {
    "click-completion-regex": "re.ASCII",
    "click-bash-warning": "RuntimeError",
    "click-pager-close": "close",
    "click-isolated-temp-dir": "temp_dir",
    "click-incomplete-argument": "ParameterSource",
    "click-atomic-open": "atomic",
    "packaging-prerelease-bounds": "prereleases",
    "packaging-epoch-padding": "epoch",
    "packaging-version-docstring": "docstring",
    "packaging-license-files": "License-File",
    "packaging-zip-sdist": ".zip",
    "packaging-wheel-exception": "InvalidVersion",
}


def git_results(repo, case, bounds, limit, term=None):
    first, last = bounds
    # Git computes the patch and original message together; no target SHA is passed.
    raw = git(
        repo, "log", "--patch", "--find-renames", "--no-color", "--no-ext-diff",
        "--no-textconv", "--no-relative", "--src-prefix=a/", "--dst-prefix=b/",
        f"-{SCAN if term else limit}", "--format=%x00%H%x00%B%x00",
        "-L", f"{first},{last}:{case['path']}", "HEAD",
    )
    rows = []
    records = raw.split("\0")
    for sha, message, patch in zip(records[1::3], records[2::3], records[3::3]):
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise ValueError("Unexpected git log record")
        patch = patch.strip()
        # Compare a literal against the same display-independent fields as the focused packet.
        if term and term.casefold() not in message.split("\n", 1)[0].casefold():
            if not any(
                term.casefold() in line[1:].casefold()
                for line in patch.splitlines()
                if line.startswith(("+", "-")) and not line.startswith(("+++ ", "--- "))
            ):
                continue
        new = re.search(r"^\+\+\+ b/(.+?)(?:\t.*)?$", patch, re.MULTILINE)
        rows.append({
            "commit_id": sha, "path": new.group(1) if new else None,
            "message": message[:PREVIEW[0]], "patch": patch[:PREVIEW[1]],
            "message_truncated": len(message) > PREVIEW[0], "patch_truncated": len(patch) > PREVIEW[1],
        })
        if len(rows) == limit:
            break
    return {"changes": rows}


def summarize(payload, case):
    changes = payload["changes"]
    expected_path = case.get("historical_path", case["path"])
    hit = next((row for row in changes if row["commit_id"] == case["commit"]), None)
    status = payload.get("history")
    probe = case.get("rationale_probe", {})
    return {
        "rank": changes.index(hit) + 1 if hit else None,
        "path": hit["path"] if hit else None,
        "sha_and_path": bool(hit and hit["path"] == expected_path),
        "original_message_excerpt_hit": (
            probe["phrase"].casefold() in hit["message"].casefold()
            if probe.get("location") == "commit_body" and hit else
            False if probe.get("location") == "commit_body" else None
        ),
        "preview_truncated": (
            hit["message_truncated"] or hit["patch_truncated"] if hit else None
        ),
        "result_count": len(changes),
        "returned_sources": [[row["commit_id"], row["path"]] for row in changes],
        "returned_json_bytes": len(json.dumps(payload, ensure_ascii=False).encode("utf-8")),
        "history": status,
    }


async def project_result(project, cache, args, env):
    repo = checkout(project, cache / "repos")
    with tempfile.TemporaryDirectory(prefix="review-packet-", dir=cache) as tmp:
        index = Path(tmp) / "index"
        out = index if args.setup == "init" else index / "code"
        start = perf_counter()
        run([
            sys.executable, "-c", "from repolens_brain.cli.main import app; app()",
            args.setup, str(repo), "--output", str(out), "--lang", "python",
        ], env=env)
        setup_ms = ms(start)
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "repolens_brain.mcp_server"], cwd=str(ROOT),
            env={**env, "REPOLENS_REPO_PATH": str(repo), "REPOLENS_DATA_DIR": str(index)},
        )
        start = perf_counter()
        with (Path(tmp) / "mcp.log").open("w", encoding="utf-8") as log:
            async with stdio_client(server, errlog=log) as (reader, writer):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=120)) as client:
                    await client.initialize()
                    connect_ms = ms(start)
                    rows = []
                    for case in project["cases"]:
                        bounds = function_range(
                            repo / case["path"], case["symbol"], property_getter=case.get("property_getter", False),
                        )
                        module = ".".join(Path(case["path"]).with_suffix("").parts)
                        node = module + "." + case["symbol"]
                        term = TERMS[case["id"]]
                        # Native grep is a separate breadth probe, not a caller oracle or part of query timing.
                        grep_start = perf_counter()
                        needle = case["symbol"].rsplit(".", 1)[-1]
                        grep = git(repo, "grep", "-n", "-w", "-F", "-e", needle, "HEAD", "--", "*.py")
                        grep_ms = ms(grep_start)
                        variants = [
                            ("git_3", "git", WINDOW, None), ("mcp_3", "mcp", WINDOW, None),
                            ("git_5", "git", 5, None), ("mcp_5", "mcp", 5, None),
                            ("git_20", "git", SCAN, None),
                        ]
                        if args.focus:
                            variants.extend([("git_focus", "git", WINDOW, term), ("mcp_focus", "mcp", WINDOW, term)])
                        result = {"id": case["id"], "target_sha": case["commit"],
                                  "target_path": case.get("historical_path", case["path"]),
                                  "head_line_range": bounds, "focus_term": term, "arms": {},
                                  "git_grep": {"needle": needle, "line_count": len(grep.splitlines()), "ms": grep_ms},
                                  "mcp_static_callers": None}
                        times = {label: [] for label, *_ in variants}
                        # Warm each variant, then alternate arm order to reduce order advantage.
                        for trial in range(args.repeats + 1):
                            for label, method, limit, match in (variants if trial % 2 else reversed(variants)):
                                start = perf_counter()
                                if method == "git":
                                    packet = git_results(repo, case, bounds, limit, match)
                                else:
                                    arguments = {"node_id": node, "limit": limit}
                                    if case.get("property_getter"):
                                        arguments["accessor"] = "getter"
                                    if match:
                                        arguments["match"] = match
                                    packet = await call(client, "review_context", arguments)
                                    if "error" in packet:
                                        raise RuntimeError(f"{case['id']}: {packet['error']}")
                                elapsed = ms(start)
                                if trial:
                                    times[label].append(elapsed)
                                result["arms"][label] = summarize(packet, case)
                                if label == "mcp_3":
                                    result["mcp_static_callers"] = packet["callers"]
                        for label, durations in times.items():
                            result["arms"][label]["warm_samples_ms"] = durations
                        rows.append(result)
                        print(case["id"], {k: v["rank"] for k, v in result["arms"].items()}, flush=True)
    if git(repo, "status", "--porcelain"):
        raise ValueError(f"Benchmark changed {project['repo']}.")
    return {"repo": project["repo"], "commit": project["commit"], "index_once_ms": setup_ms,
            "mcp_connect_once_ms": connect_ms, "cases": rows}


async def main(args):
    fixtures = json.loads(CASES_PATH.read_text(encoding="utf-8"))["projects"]
    cache = args.cache.resolve()
    env = {
        **os.environ, "PYTHONUTF8": "1", "OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": "",
        "REPOLENS_GITHUB_TOKEN": "", "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1",
        "REPOLENS_REMOTE_EMBEDDINGS": "0", "PYTHONDONTWRITEBYTECODE": "1",
    }
    # Checkout helper validates pins but can clone. This runner intentionally only uses local clones.
    for project in fixtures:
        if not (cache / "repos" / project["name"] / ".git").exists():
            raise ValueError("Missing local benchmark clones. Prepare them with benchmarks/run.py first.")
    projects = [await project_result(project, cache, args, env) for project in fixtures]
    arm_rows = {}
    for project in projects:
        for case in project["cases"]:
            for label, row in case["arms"].items():
                arm_rows.setdefault(label, []).append(row)
    summary = {
        label: {
            "sha_hits": sum(row["rank"] is not None for row in rows),
            "sha_and_path_hits": sum(row["sha_and_path"] for row in rows),
            "cases": len(rows),
            "median_of_case_medians_ms": round(statistics.median(
                statistics.median(row["warm_samples_ms"]) for row in rows
            ), 2),
            "median_returned_json_bytes": statistics.median(row["returned_json_bytes"] for row in rows),
        } for label, rows in arm_rows.items()
    }
    digest = hashlib.sha256()
    for path in sorted((ROOT / "repolens_brain").rglob("*.py")):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    report = {
        "schema_version": 1, "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": run(["git", "--version"]), "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}", "mcp_sdk": version("mcp"),
        "repolens_source_sha256": digest.hexdigest(), "repeats": args.repeats,
        "index_setup": args.setup,
        "summary": summary, "projects": projects,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--cache", type=Path, default=ROOT / "outputs" / "benchmark")
    command.add_argument("--output", type=Path, required=True)
    command.add_argument("--repeats", type=int, default=3)
    command.add_argument("--setup", choices=("scan", "init"), default="scan")
    command.add_argument("--focus", action="store_true", help="Include both literal-focus methods.")
    options = command.parse_args()
    if options.repeats < 1:
        command.error("--repeats must be at least 1")
    asyncio.run(main(options))
