"""Compare an installed wheel's CLI, MCP and PreToolUse responses on 12 offline edits."""

import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from edit_workspace import fixture, replace
from repolens_brain.edit_hook import format_warnings
from run import checkout
from transfer_cases import CACHE, CASES, PROJECTS, fixture as transfer_fixture


def read(name):
    return json.loads(Path(__file__).with_name(name).read_bytes())


def examples():
    expected = {r["task"]: r for r in read("draft-warnings.json")["cases"]}
    for answer in read("edit-pair-answers.json"):
        if answer["arm"] == "on":
            key = answer["task"]
            row = expected[key]
            draft = answer["drafts"][-1]
            yield key, fixture(key), draft["old"], draft["new"], row["target"] if row["expected"] else None
    for key, case in CASES.items():
        yield key, transfer_fixture(key), case.old, case.new, case.target


def command(directory, env, *args, stdin=""):
    return subprocess.run(
        [sys.executable, "-B", *args], input=stdin, cwd=directory, env={**os.environ, **env},
        text=True, encoding="utf-8", capture_output=True, check=True, timeout=60,
    ).stdout


async def compare(client, directory, env, key, path, before, after, target):
    args = {"old_text": before, "new_text": after, "file_path": path}
    reply = await client.call_tool("check_edit_history", args)
    if reply.isError:
        raise RuntimeError(f"{key}: MCP error {reply.content}")
    data = getattr(reply, "structuredContent", None) or json.loads(reply.content[0].text)
    cli = command(
        directory, env, "-c", "from repolens_brain.cli.main import app; app()",
        "check-edit", path, "--repo", env["REPOLENS_REPO_PATH"],
        "--old", before, "--new", after, "--json",
    )
    if json.loads(cli) != data or data["status"] == "unavailable":
        raise ValueError(f"{key}: unavailable or inconsistent CLI and MCP inspection")
    findings = data["historical_fixes"]
    commits = [item["commit_id"] for item in findings]
    if commits != ([target] if target else []):
        raise ValueError(f"{key}: unexpected commits {commits}")
    event = {
        "cwd": env["REPOLENS_REPO_PATH"], "tool_name": "Edit",
        "tool_input": {"old_string": before, "new_string": after, "file_path": path},
    }
    output = command(directory, env, "-m", "repolens_brain.edit_hook", stdin=json.dumps(event))
    message = format_warnings(findings)
    expected = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}}
    if (json.loads(output) if output.strip() else None) != (expected if message else None):
        raise ValueError(f"{key}: unexpected advisory hook response")
    result = dict(task=key, status=data["status"], checked=data["checked"], commits=commits)
    if data.get("isolated_revisions"):
        result["isolated_revisions"] = data["isolated_revisions"]
    if data.get("can_expand"):
        deeper = await client.call_tool("check_edit_history", {**args, "deep": True})
        if deeper.isError:
            raise RuntimeError(f"{key}: MCP deep inspection failed")
        payload = getattr(deeper, "structuredContent", None) or json.loads(deeper.content[0].text)
        cli_deep = command(
            directory, env, "-c", "from repolens_brain.cli.main import app; app()",
            "check-edit", path, "--repo", env["REPOLENS_REPO_PATH"],
            "--old", before, "--new", after, "--json", "--deep",
        )
        if (json.loads(cli_deep) != payload or payload["can_expand"]
                or payload["status"] not in ("complete", "partial")):
            raise ValueError(f"{key}: inconsistent expanded lookup")
        if [item["commit_id"] for item in payload["historical_fixes"]] != commits:
            raise ValueError(f"{key}: unexpected expanded findings")
        result["deep_status"] = payload["status"]
    return result


async def run(directory):
    projects = read("cases.json")["projects"] + list(PROJECTS.values())
    repos = {}
    for project in projects:
        if not (CACHE / project["name"]).is_dir():
            raise FileNotFoundError(f"Prepare {project['name']} first. See benchmarks/README.md")
        repos[checkout(project, CACHE)] = []
    for key, (repo, case, _, original, _), old, new, target in examples():
        repos[repo].append((key, case["path"], original, replace(original, old, new), target))

    results = []
    for repo, rows in repos.items():
        env = {"PYTHONPATH": directory, "PYTHONUTF8": "1", "REPOLENS_REPO_PATH": str(repo)}
        params = StdioServerParameters(
            command=sys.executable, args=["-B", "-m", "repolens_brain.mcp_server"], cwd=directory, env=env,
        )
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=60)) as client:
                await client.initialize()
                for row in rows:
                    results.append(await compare(client, directory, env, *row))
    if len({r["task"] for r in results}) != 12 or len(results) != 12:
        raise ValueError("Expected 12 distinct edits")
    for project in projects:
        checkout(project, CACHE)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="repolens-interfaces-") as tmp:
        subprocess.run([
            sys.executable, "-m", "pip", "install", "--quiet", "--no-index", "--no-deps",
            "--target", tmp, str(args.wheel.resolve(strict=True)),
        ], check=True)
        if not (Path(tmp) / "repolens_brain" / "__init__.py").is_file():
            raise ValueError("Missing installed RepoLens package")
        print(json.dumps({"wheel": args.wheel.name, "cases": asyncio.run(run(tmp))}, indent=2))
