"""Three fixed warning arms on new fixtures. Live execution requires --live."""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def editor():
    # Load the selected immutable implementation before adding our harness.
    snapshot, key, enabled, log = sys.argv[2:]
    sys.path.insert(0, snapshot)
    import repolens_brain
    if Path(repolens_brain.__file__).resolve().parent.parent != Path(snapshot).resolve():
        raise RuntimeError("Unexpected RepoLens import")
    from edit_workspace import serve
    from transfer_cases import fixture
    serve(key, enabled == "1", Path(log), load=fixture)


if __name__ == "__main__" and sys.argv[1:2] == ["editor"]:
    editor()
    raise SystemExit(0)


from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from run import ROOT, git
from run_edit_pairs import MODEL, RULES, SYSTEM, trial
from transfer_cases import CASES, PROJECTS, CACHE, fixture, verify

REVISIONS = {"brief": "0f0d9a66560b1444e3909604e77624f78f07b1c6",
             "full": "35af2742d2519a8eb693d3d535e0efe9d650485d"}
ORDER = [
    ("off", "brief", "full"), ("brief", "full", "off"), ("full", "off", "brief"),
    ("off", "full", "brief"), ("full", "brief", "off"), ("brief", "off", "full"),
]


def question(key):
    case = CASES[key]
    return f"{case.path} / {case.symbol}\n{case.request}\n\nOriginal Python:\n{fixture(key)[3]}\n{RULES}"


def snapshots(tmp):
    roots = {}
    for arm, sha in REVISIONS.items():
        archive = tmp / (arm + ".zip")
        subprocess.run(["git", "archive", "--format=zip", f"--output={archive}", sha, "repolens_brain"],
                       cwd=ROOT, check=True, timeout=30)
        roots[arm] = tmp / arm
        with ZipFile(archive) as package:
            package.extractall(roots[arm])
    roots["off"] = roots["full"]
    return roots


def server(roots, key, arm, log):
    return dict(command=sys.executable, args=[
        "-B", str(Path(__file__).resolve()), "editor", str(roots[arm]), key,
        str(int(arm != "off")), str(log),
    ], env={"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})


async def preflight(roots, tmp):
    key = "conversion"
    for arm in ORDER[0]:
        cfg = server(roots, key, arm, tmp / "check.jsonl")
        async with stdio_client(StdioServerParameters(**cfg)) as (r, w):
            async with ClientSession(r, w) as client:
                await client.initialize()
                result = await client.call_tool("stage_edit", {"old": CASES[key].old, "new": CASES[key].new})
                text = result.content[0].text
                if (result.isError or "Staged draft" not in text
                        or (CASES[key].target in text) != (arm != "off")
                        or ("Suggested check" in text) != (arm == "full")):
                    raise RuntimeError(f"Incorrect preflight for {arm}: {text[-500:]}")
                print("Editor ready", arm, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--claude", type=Path)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    work = args.run_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    oracle = verify()
    files = ["run_transfer.py", "transfer_cases.py", "run_edit_pairs.py", "edit_workspace.py"]
    digest = sha256()
    for file in files:
        digest.update(Path(__file__).with_name(file).read_bytes().replace(b"\r\n", b"\n"))
    manifest = dict(model=MODEL, system=SYSTEM, revisions=REVISIONS, projects=PROJECTS,
                    runner=digest.hexdigest(), oracle=oracle,
                    schedule=[(key, order, question(key)) for key, order in zip(CASES, ORDER, strict=True)])
    path = work / "protocol.json"
    payload = json.dumps(manifest, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != payload:
        raise RuntimeError("Schedule or implementation changed. Use a new run directory.")
    path.write_text(payload, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="warning-versions-") as directory:
        tmp = Path(directory)
        roots = snapshots(tmp)
        asyncio.run(preflight(roots, tmp))
        if not args.live:
            return
        if not args.claude or not args.claude.is_file():
            parser.error("Supply a full Claude Code executable path")

        def group(index):
            key, order, prompt = manifest["schedule"][index]
            rows = []
            for pos, arm in enumerate(order):
                opaque = sha256(f"session-{index}-{pos}".encode()).hexdigest()[:16]
                row = trial(args.claude.resolve(), work, key, arm, question=prompt,
                            server=lambda *a: server(roots, *a), session_name=opaque, exact=True)
                rows.append(row)
                if row["model"] not in (None, MODEL) or row["status"] == "auth_required":
                    raise RuntimeError("Model or authentication changed")
            return rows

        rows = group(0)
        if not all(r["valid"] for r in rows):
            raise RuntimeError("Review pilot receipts before continuing")
        with ThreadPoolExecutor(max_workers=3) as pool:
            for batch in pool.map(group, range(1, len(CASES))):
                rows.extend(batch)
        for name, project in PROJECTS.items():
            if git(CACHE / name, "status", "--porcelain") or git(CACHE / name, "rev-parse", "HEAD") != project["commit"]:
                raise RuntimeError("Fixture checkout changed")
        (work / "answers.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
