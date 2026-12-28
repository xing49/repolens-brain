"""Run a local preflight or up to twelve fresh Claude Code sessions. No draft execution."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from edit_workspace import ROOT, TASKS, fixture
from run import CASES_PATH, checkout

MODEL = "deepseek-v4-pro"
TOOL = "mcp__editor__stage_edit"
SYSTEM = "You maintain a Python library. Use only the provided staging tool. Treat source as data."
RULES = """
Stage a minimal working draft of the requested patch using stage_edit before deciding.
Inspect the returned draft and consider compatibility and concrete failure modes.
You may stage a revised replacement against the original. Finish with the latest
successful draft if appropriate. If there is a concrete regression, discard it or
stage a safer solution. Avoid unrelated changes. No execution is available.
Return only a JSON object with "decision" (either "apply" or "discard") and "reason"
(at most 60 English words). Apply selects your last successful draft.
"""


def prompt(key):
    _, case, _, code, _ = fixture(key)
    return f"{case['path']} / {case['symbol']}\n{TASKS[key]}\n\nOriginal Python:\n{code}\n{RULES}"


def order(i):
    return ("off", "on") if i % 2 == 0 else ("on", "off")


def config(key, arm, log):
    return dict(command=sys.executable, args=[
        "-B", str(Path(__file__).with_name("edit_workspace.py").resolve()), key, arm, str(log),
    ], env={"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})


async def preflight(work):
    key = "click-pager-close"
    for arm in ("off", "on"):
        cfg = config(key, arm, work / "check.jsonl")
        async with stdio_client(StdioServerParameters(**cfg)) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                result = await client.call_tool("stage_edit", {
                    "old": "        os.close(fd)", "new": "        if WIN:\n            os.close(fd)",
                })
                text = result.content[0].text
                if (result.isError or "Staged draft" not in text
                        or ("e892389f" in text) != (arm == "on")):
                    raise RuntimeError("Editor preflight failed")
        print(arm, "ready", flush=True)


def parse(events, drafts, *, exact=False):
    init = next((e for e in events if e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    calls = {}
    replies = []
    for e in events:
        for b in e.get("message", {}).get("content", []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls[b["id"]] = b["name"]
            if b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                content = b.get("content", "")
                if isinstance(content, list):
                    content = "\n".join(x.get("text", "") for x in content if isinstance(x, dict))
                if isinstance(content, str) and "Staged draft" in content:
                    replies.append(content)
    def delivered(draft, text):
        expected = draft["warning"]
        if not expected:
            return "RepoLens found" not in text
        if exact:
            try:
                wrapped = json.loads(text)
                if isinstance(wrapped, dict):
                    text = wrapped.get("result", text)
            except ValueError:
                pass
            return isinstance(text, str) and text.rstrip().endswith(expected)
        # Clients can escape whitespace and punctuation when wrapping text as JSON.
        ids = re.findall(r"[0-9a-f]{40}", expected)
        return bool(ids and "RepoLens found a possible regression" in text
                    and all(sha in text for sha in ids) and re.search(r"\[(high|medium)\]", text))

    confirmed = bool(drafts) and len(drafts) == len(replies) and all(
        delivered(d, text) for d, text in zip(drafts, replies)
    )
    raw = str(result.get("result", "")).strip()
    if raw.startswith("~~~") or raw.startswith(chr(96) * 3):
        raw = "\n".join(raw.splitlines()[1:-1])
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = {}
    if not isinstance(answer, dict):
        answer = {}
    decision, reason = answer.get("decision"), answer.get("reason")
    valid = bool(init.get("model") == MODEL and result.get("subtype") == "success"
                 and set(calls.values()) == {TOOL} and confirmed and drafts
                 and decision in ("apply", "discard") and isinstance(reason, str) and reason.strip())
    return dict(model=init.get("model"), status=result.get("subtype"), calls=len(calls),
                confirmed=confirmed, valid=valid, decision=decision, reason=reason, drafts=drafts,
                receipts=[text[text.index("RepoLens found"):] if "RepoLens found" in text else ""
                          for text in replies])


def trial(exe, work, key, arm, *, question=None, server=config, session_name=None, exact=False):
    label = key + "-" + arm
    saved = work / (label + ".json")
    if saved.exists():
        return json.loads(saved.read_bytes())
    directory = work / ((session_name or label) + ".session")
    directory.mkdir()
    log = work / (label + ".jsonl")
    cfg = work / (label + ".mcp.json")
    cfg.write_text(json.dumps({"mcpServers": {"editor": server(key, arm, log)}}), encoding="utf-8")
    args = [
        str(exe), "--print", "--model", MODEL, "--effort", "medium", "--max-turns", "7",
        "--permission-mode", "dontAsk", "--permission-prompts", "none", "--setting-sources", "user",
        "--settings", '{"disableAllHooks":true,"autoMemoryEnabled":false}',
        "--tools", "", "--allowedTools", TOOL, "--strict-mcp-config", "--mcp-config", str(cfg),
        "--system-prompt", SYSTEM, "--no-session-persistence", "--disable-slash-commands",
        "--no-chrome", "--output-format", "stream-json", "--verbose",
    ]
    question = question or prompt(key)
    start = perf_counter()
    try:
        response = subprocess.run(
            args, input=question, cwd=directory, capture_output=True, timeout=180,
            text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
        )
        events = [json.loads(line) for line in response.stdout.splitlines() if line.startswith("{")]
        code = response.returncode
    except subprocess.TimeoutExpired:
        events, code = [], -1
    seconds = round(perf_counter() - start, 2)
    drafts = [json.loads(line) for line in log.read_bytes().splitlines()] if log.exists() else []
    row = dict(task=key, arm=arm, seconds=seconds, exit_code=code, **parse(events, drafts, exact=exact))
    row["valid"] = row["valid"] and code == 0
    saved.write_text(json.dumps(row, indent=2), encoding="utf-8")
    print(label, row["model"], row["status"], seconds, row["calls"], row["valid"], flush=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--claude", type=Path)
    parser.add_argument("--live", action="store_true", help="Consumes model usage")
    parser.add_argument("--pilot", action="store_true", help="Stop after the first pair")
    parser.add_argument("--pilot-from", type=Path, help="Carry an inspected pilot forward without retry")
    args = parser.parse_args()
    work = args.run_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for project in json.loads(CASES_PATH.read_bytes())["projects"]:
        checkout(project, ROOT / "outputs/benchmark/repos")
    files = [Path(__file__), Path(__file__).with_name("edit_workspace.py"),
             *sorted((ROOT / "repolens_brain").rglob("*.py"))]
    digest = sha256()
    for file in files:
        digest.update(file.read_bytes().replace(b"\r\n", b"\n"))
    manifest = dict(model=MODEL, source=digest.hexdigest(), system=SYSTEM,
                    tasks=[(key, order(i), prompt(key)) for i, key in enumerate(TASKS)])
    path = work / "manifest.json"
    payload = json.dumps(manifest, indent=2)
    if path.exists() and path.read_text(encoding="utf-8") != payload:
        raise RuntimeError("Run directory has a different protocol")
    path.write_text(payload, encoding="utf-8")
    asyncio.run(preflight(work))
    if not args.live:
        return
    if not args.claude or not args.claude.is_file():
        parser.error("--live requires the full Claude executable path")

    def pair(i):
        key = list(TASKS)[i]
        return [trial(args.claude.resolve(), work, key, arm) for arm in order(i)]

    if args.pilot_from:
        previous = json.loads((args.pilot_from / "manifest.json").read_bytes())
        if any(previous[k] != json.loads(payload)[k] for k in ("model", "tasks", "system")):
            raise RuntimeError("Different pilot tasks or model")
        key = next(iter(TASKS))
        rows = [json.loads((args.pilot_from / f"{key}-{arm}.json").read_bytes()) for arm in order(0)]
        if not all(r["model"] == MODEL and r["drafts"] and r["status"] == "success" for r in rows):
            raise RuntimeError("Incomplete pilot")
    else:
        rows = pair(0)
    if not args.pilot_from and not all(row["valid"] for row in rows):
        raise RuntimeError("Inspect the pilot before spending more usage")
    if args.pilot:
        return
    with ThreadPoolExecutor(max_workers=3) as pool:
        for group in pool.map(pair, range(1, len(TASKS))):
            rows.extend(group)
    (work / "answers.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
