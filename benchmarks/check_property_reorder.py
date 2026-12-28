"""Compare Git -L and two real MCP servers on a property relocated inside a module."""

import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from run import CASES_PATH, ROOT, call, checkout, git, run


BASE = "07287438177ec1962e7bf9d3b99c37551941175a"
MOVE = "4e393c9e270b0639515e244558d9ab4a0643e258"
SOURCE = "src/packaging/specifiers.py"
SYMBOL = "src.packaging.specifiers.Specifier.prereleases"
RANGES = {"getter": (248, 270), "setter": (272, 274)}


async def inspect(repo, directory, source):
    env = {
        "PYTHONPATH": str(source), "PYTHONUTF8": "1", "REPOLENS_REPO_PATH": str(repo),
        "REPOLENS_DATA_DIR": str(directory / "index"), "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1",
        "REPOLENS_REMOTE_EMBEDDINGS": "0", "OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": "",
    }
    version = run([sys.executable, "-B", "-c", "import repolens_brain as r; print(r.__version__)"],
                  env={**os.environ, **env}, cwd=directory)
    server = StdioServerParameters(command=sys.executable, args=["-B", "-m", "repolens_brain.mcp_server"],
                                  cwd=directory, env=env)
    results = {"version": version}
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=60)) as client:
            await client.initialize()
            for role in RANGES:
                answer = await call(client, "trace_decision_chain", {"node_id": SYMBOL, "accessor": role})
                if answer["symbol_history"]["status"] != "complete":
                    raise ValueError(answer["symbol_history"])
                results[role] = [
                    {key: row[key] for key in ("commit_id", "path", "line", "accessor", "change")}
                    for row in answer["symbol_changes"]
                ]
    return results


async def main():
    project, = [p for p in json.loads(CASES_PATH.read_bytes())["projects"] if p["name"] == "packaging"]
    cache = ROOT / "outputs/benchmark/repos"
    if not (cache / project["name"]).is_dir():
        raise FileNotFoundError("Prepare the pinned Packaging fixture first")
    repo = checkout(project, cache)
    data = dict(head=project["commit"], symbol=SYMBOL, reorder=MOVE, baseline=BASE, git={})
    for role, (start, end) in RANGES.items():
        data["git"][role] = git(repo, "log", "--no-patch", "--format=%H",
                                "-L", f"{start},{end}:{SOURCE}", "HEAD").splitlines()
    with tempfile.TemporaryDirectory(prefix="repolens-property-") as tmp:
        directory = Path(tmp)
        archive = directory / "dev6.zip"
        run(["git", "archive", "--format=zip", "-o", str(archive), BASE, "repolens_brain"])
        run([sys.executable, "-B", "-c", "from repolens_brain.cli.main import app; app()",
             "scan", str(repo), "--lang", "python", "--output", str(directory / "index")])
        data["before"] = await inspect(repo, directory, archive)
        data["after"] = await inspect(repo, directory, ROOT)
    if data["before"]["version"] != "0.3.0rc2.dev6" or data["before"]["version"] == data["after"]["version"]:
        raise ValueError("Expected a dev6 baseline and distinct current version")
    for role, target in (("getter", "237ff3aa3"), ("setter", "ae891fd74")):
        rows = data["after"][role]
        ids = [r["commit_id"] for r in rows]
        if not any(sha.startswith(target) for sha in ids) or MOVE in ids or len(set(ids)) != len(ids):
            raise ValueError(f"Unexpected property history for {role}")
        for row in rows:
            source = git(repo, "show", row["commit_id"] + ":" + row["path"]).splitlines()
            line = row["line"] - 1
            decorator = "@property" if role == "getter" else "@prereleases.setter"
            if (row["accessor"] != role or not source[line].strip().startswith("def prereleases(")
                    or source[line - 1].partition("#")[0].strip() != decorator):
                raise ValueError(f"Wrong property location: {row}")
    checkout(project, cache)
    output = ROOT / "outputs/benchmark/property-reorder.json"
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print({key: [len(data[key][role]) for role in RANGES] for key in ("git", "before", "after")})


if __name__ == "__main__":
    asyncio.run(main())
