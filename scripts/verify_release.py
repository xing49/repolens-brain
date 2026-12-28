"""Validate a wheel in a fresh environment, outside the source checkout."""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib import resources
from importlib.metadata import distributions, version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import venv
from zipfile import ZipFile


SELF_SYMBOL = "repolens_brain.core.parser.ASTParser.parse_file"
SELF_SHA = "3da9b7402270f6e8db85da4b5ef7493024a8e515"
CLICK_SYMBOL = "src.click._termui_impl._tempfilepager"
CLICK_PIN = "874ca2bc1c30d93a4ac6e36a15ed685eafe89097"
CLICK_SHA = "e892389f540e07c3f4a7e4acaf0a6b0ba4f7161a"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*command, cwd, env=None):
    process = subprocess.run(
        command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    if process.returncode:
        raise RuntimeError(f"Command failed ({process.returncode}): {command}\n{process.stdout}\n{process.stderr}")
    return process.stdout.strip()


def without_runtime_keys(environment):
    return {
        **environment, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "REPOLENS_SKIP_LOCAL_EMBEDDINGS": "1", "REPOLENS_REMOTE_EMBEDDINGS": "0",
        "OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": "", "REPOLENS_GITHUB_TOKEN": "",
    }


def tool(name):
    suffix = ".exe" if os.name == "nt" else ""
    return str(Path(sys.executable).with_name(name + suffix))


def history_checks(cli, repo, index, cwd, symbol):
    run(cli, "scan", str(repo), "--lang", "python", "--output", str(index), cwd=cwd)
    cmd = [cli, "review", symbol, "--repo", str(repo), "--data", str(index), "--json"]
    return cmd, json.loads(run(*cmd, cwd=cwd))


def require_change(packet, sha, path, added_line):
    row = next((row for row in packet["changes"] if row["commit_id"] == sha), None)
    check(row is not None, f"Expected change missing: {sha}")
    check(row["path"] == path, f"Historical path mismatch: {row['path']}")
    check(added_line in row["patch"].splitlines(), "Patch did not contain expected addition")
    check(packet["history"]["status"] != "unavailable", "History was not available")
    return row


async def check_mcp(repo, index, cwd, packet, focus):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=tool("repolens-mcp"), cwd=str(cwd),
        env=without_runtime_keys({
            "REPOLENS_REPO_PATH": str(repo), "REPOLENS_DATA_DIR": str(index),
        }),
    )
    with (cwd / "mcp.log").open("w", encoding="utf-8") as log:
        async with stdio_client(params, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=45)) as client:
                await client.initialize()
                for extra, expected in [({}, packet), ({"match": "skip empty files"}, focus)]:
                    reply = await client.call_tool("review_context", {"node_id": SELF_SYMBOL, **extra})
                    check(not reply.isError, f"Installed MCP review failed: {reply.content}")
                    payload = getattr(reply, "structuredContent", None) or json.loads(reply.content[0].text)
                    check(payload == expected, "Installed CLI and stdio MCP returned different evidence")


def require_venv_import(module_file, prefix, base_prefix):
    environment = Path(prefix).resolve(strict=True)
    check(not environment.samefile(base_prefix), "Expected a fresh virtual environment")
    imported = Path(module_file).resolve(strict=True)
    # Windows can give a temporary directory different spellings (e.g. an 8.3 alias).
    # Compare physical ancestors, not just path strings, without accepting outside imports.
    check(any(environment.samefile(parent) for parent in imported.parents),
          f"RepoLens did not import from the verification environment: {imported} (expected under {environment})")


def inner(args):
    import repolens_brain

    cwd = Path.cwd()
    require_venv_import(repolens_brain.__file__, sys.prefix, sys.base_prefix)
    actual = version("repolens-brain")
    check(actual == repolens_brain.__version__ == args.version, "Distribution/runtime version mismatch")
    cli = tool("repolens-brain")
    check(args.version in run(cli, "version", cwd=cwd), "CLI version does not match installed metadata")
    check(resources.files("repolens_brain.core").joinpath("timeline.html").is_file(), "Missing timeline asset")

    index = cwd / "self-index"
    cmd, packet = history_checks(cli, args.repo, index, cwd, SELF_SYMBOL)
    change = require_change(packet, SELF_SHA, "repolens_brain/core/parser.py", "+            return [], []")
    focus = json.loads(run(*cmd, "--match", "skip empty files", cwd=cwd))
    require_change(focus, SELF_SHA, change["path"], "+            return [], []")
    check(0 < focus["focus"]["verified_changes_searched"] <= 20, "Invalid focus scan size")
    caller = "repolens_brain.core.parser.ASTParser.parse_directory"
    check(caller in {row["id"] for row in packet["callers"]["items"]}, "Expected static caller missing")
    original = run(cli, "evidence", SELF_SHA, "--repo", str(args.repo), cwd=cwd)
    check("feat: skip empty files in ASTParser" in original, "Original message missing")

    timeline = cwd / "self-timeline.html"
    run(cli, "timeline", SELF_SYMBOL, "--repo", str(args.repo), "--data", str(index),
        "--output", str(timeline), cwd=cwd)
    check(SELF_SHA in timeline.read_text(encoding="utf-8"), "Timeline does not contain the verified change")
    asyncio.run(check_mcp(args.repo, index, cwd, packet, focus))

    demo = None
    if args.demo_repo:
        check(run("git", "-C", str(args.demo_repo), "rev-parse", "HEAD", cwd=cwd) == CLICK_PIN,
              "Click demo repository must be at the exact 8.1.7 commit")
        status = ["git", "--no-optional-locks", "-C", str(args.demo_repo), "status", "--porcelain"]
        check(not run(*status, cwd=cwd), "Click demo worktree must be clean")
        preview_command = [
            cli, "check-edit", "src/click/_termui_impl.py", "--repo", str(args.demo_repo),
            "--old", "        os.close(fd)", "--new", "        if WIN: os.close(fd)", "--json",
        ]
        preview = json.loads(run(*preview_command, cwd=cwd))
        check(preview["checked"] == 1 and preview["status"] in ("complete", "partial"),
              "Click preview did not check the pager function")
        check(any(item["commit_id"] == CLICK_SHA and item["risk"] == "high"
                  for item in preview["historical_fixes"]), "Missing Click guard reversal warning")
        check(preview["can_expand"], "Expected an expandable Click preview at the default limit")
        expanded = json.loads(run(*preview_command, "--deep", cwd=cwd))
        check(not expanded["can_expand"] and expanded["status"] in ("complete", "partial")
              and expanded["historical_fixes"] == preview["historical_fixes"],
              "Expanded Click preview failed to retain the guard reversal")
        check(not run(*status, cwd=cwd), "Preview changed the Click worktree")
        _, click_packet = history_checks(cli, args.demo_repo, cwd / "click-index", cwd, CLICK_SYMBOL)
        row = require_change(click_packet, CLICK_SHA, "src/click/_termui_impl.py", "+        os.close(fd)")
        check("src.click._termui_impl.pager" in {r["id"] for r in click_packet["callers"]["items"]},
              "Click demo is missing the static caller")
        check(not run(*status, cwd=cwd), "Verification unexpectedly modified the demo worktree")
        demo = {"head": CLICK_PIN, "packet": click_packet, "commit": row["commit_id"],
                "preview": preview, "deep_status": expanded["status"]}

    print(json.dumps({
        "version": actual,
        "python": platform.python_version(), "platform": f"{platform.system()} {platform.machine()}",
        "git": run("git", "--version", cwd=cwd),
        "isolated_import": True, "offline_queries": True,
        "checks": ["pip check", "wheel version", "CLI scan/review/focus/evidence/timeline", "MCP stdio parity"],
        "self_demo": {"commit": SELF_SHA, "caller": caller, "patch": change["patch"]},
        "click_demo": demo,
        "versions": dict(sorted((item.metadata["Name"], item.version) for item in distributions())),
    }, ensure_ascii=True))


def wheel_version(wheel):
    from email.parser import BytesParser

    with ZipFile(wheel) as archive:
        metadata = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        check(len(metadata) == 1, "Expected one wheel METADATA entry")
        values = BytesParser().parsebytes(archive.read(metadata[0]))
    check(values["Name"].replace("_", "-").lower() == "repolens-brain", "Not a RepoLens Brain wheel")
    return values["Version"]


def check_sdist(sdist, wheel, expected):
    """Read archive entries without extracting them and enforce the public manifest."""
    import tarfile
    from email.parser import BytesParser
    from pathlib import PurePosixPath

    included = {
        "LICENSE", "PKG-INFO", "README.md", "pyproject.toml", "scripts/verify_release.py",
        "docs/click-pager-demo.md", "docs/RELEASE-0.3.0rc2.md", "benchmarks/review-context.md",
    }
    # Hatchling can add the public VCS ignore rules to the sdist automatically.
    allowed = included | {".gitignore"}
    with tarfile.open(sdist, mode="r:gz") as archive, ZipFile(wheel) as installed:
        files = {}
        roots = set()
        for entry in archive.getmembers():
            path = PurePosixPath(entry.name)
            check(not path.is_absolute() and ".." not in path.parts, "Unsafe source archive path")
            if entry.isdir():
                continue
            check(entry.isfile() and len(path.parts) >= 2, "Unexpected source archive entry")
            roots.add(path.parts[0])
            name = PurePosixPath(*path.parts[1:]).as_posix()
            check(name not in files and (name in allowed or name.startswith("repolens_brain/")),
                  f"Unexpected file in source archive: {name}")
            stream = archive.extractfile(entry)
            check(stream is not None, f"Cannot read source archive: {name}")
            files[name] = stream.read()
        check(len(roots) == 1 and included <= files.keys(), "Incomplete source archive manifest")
        metadata = BytesParser().parsebytes(files["PKG-INFO"])
        check(metadata["Version"] == expected, "Candidate wheel and source versions differ")
        wheel_source = {name for name in installed.namelist() if name.startswith("repolens_brain/")}
        sdist_source = {name for name in files if name.startswith("repolens_brain/")}
        check(wheel_source == sdist_source, "Wheel and source archive package manifests differ")
        check(all(installed.read(name) == files[name] for name in wheel_source),
              "Wheel package content differs from the source archive")
    return {"filename": sdist.name, "sha256": sha256(sdist.read_bytes()).hexdigest(), "files": len(files)}


def outer(args):
    root = args.repo.resolve()
    wheel = args.wheel.resolve()
    check(wheel.is_file(), f"Wheel not found: {wheel}")
    version_expected = wheel_version(wheel)
    source_report = check_sdist(args.sdist.resolve(), wheel, version_expected) if args.sdist else None
    check(run("git", "-C", str(root), "rev-parse", "--is-shallow-repository", cwd=root) == "false",
          "Verification needs a full-history RepoLens Git clone")
    run("git", "-C", str(root), "cat-file", "-e", SELF_SHA + "^{commit}", cwd=root)
    if args.wheelhouse:
        check(args.wheelhouse.is_dir(), "Wheelhouse directory missing")
    if args.report:
        check(not args.report.exists(), f"Use a new JSON report path: {args.report}")

    with tempfile.TemporaryDirectory(prefix="repolens-release-") as temporary:
        tmp = Path(temporary)
        env_dir = tmp / "venv"
        venv.EnvBuilder(with_pip=True, system_site_packages=False).create(env_dir)
        scripts = "Scripts" if os.name == "nt" else "bin"
        python = str(env_dir / scripts / ("python.exe" if os.name == "nt" else "python"))
        # Public PyPI by default, or an explicit local wheelhouse. Ignore machine pip configuration.
        env = without_runtime_keys({k: v for k, v in os.environ.items()
                                    if not k.startswith(("PIP_", "PYTHONPATH", "PYTHONHOME"))})
        env["PIP_CONFIG_FILE"] = os.devnull
        install = [
            python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
            "--no-cache-dir", "--retries", "1", "--timeout", "15", "--only-binary=:all:",
        ]
        if args.wheelhouse:
            install += ["--no-index", "--find-links", str(args.wheelhouse.resolve())]
        else:
            install += ["--index-url", "https://pypi.org/simple"]
        print("Resolving runtime dependencies and installing the candidate wheel...", flush=True)
        run(*install, str(wheel), cwd=tmp, env=env)
        run(python, "-I", "-m", "pip", "--isolated", "check", cwd=tmp, env=env)
        worker = [
            python, "-I", str(Path(__file__).resolve()), "_inner",
            "--repo", str(root), "--version", version_expected,
        ]
        if args.demo_repo:
            worker += ["--demo-repo", str(args.demo_repo.resolve())]
        print("Checking installed CLI, offline evidence, and real MCP stdio...", flush=True)
        value = json.loads(run(*worker, cwd=tmp, env=env))
    value.update(
        run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        wheel=wheel.name, wheel_sha256=sha256(wheel.read_bytes()).hexdigest(), sdist=source_report,
        dependency_source="local wheelhouse" if args.wheelhouse else "public PyPI",
    )
    payload = json.dumps(value, ensure_ascii=True, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        # Refuse stale evidence replacement; give each verification a new path.
        with args.report.open("x", encoding="utf-8", newline="\n") as result:
            result.write(payload)
    print(payload, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] == ["_inner"]:
        parser.add_argument("--repo", type=Path, required=True)
        parser.add_argument("--version", required=True)
        parser.add_argument("--demo-repo", type=Path)
        inner(parser.parse_args(sys.argv[2:]))
    else:
        parser.add_argument("--wheel", type=Path, required=True)
        parser.add_argument("--sdist", type=Path, help="Also audit the matching public source archive")
        parser.add_argument("--repo", type=Path, default=Path.cwd())
        parser.add_argument("--wheelhouse", type=Path, help="Use only local dependency wheels")
        parser.add_argument("--demo-repo", type=Path, help="Also check the pinned local Click clone")
        parser.add_argument("--report", type=Path, help="Write a new JSON report to this path")
        outer(parser.parse_args())
