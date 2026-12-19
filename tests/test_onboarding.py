"""Tests for project onboarding and local pre-edit warnings."""

import asyncio
from datetime import timedelta
import json
import subprocess
import sys
from pathlib import Path

import pytest
from git import Actor, Repo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.edit_hook import historical_fixes, review_hook_message


@pytest.fixture
def project(tmp_path):
    author = Actor("Test Author", "test@example.invalid")
    file = tmp_path / "service.py"
    with Repo.init(tmp_path) as repo:
        file.write_text("def handler():\n    return None\n", encoding="utf-8")
        repo.index.add(["service.py"])
        repo.index.commit("Add handler", author=author, committer=author)
        file.write_text("def handler():\n    return []\n", encoding="utf-8")
        repo.index.add(["service.py"])
        fix = repo.index.commit("fix: return an iterable from handler", author=author, committer=author)
    return tmp_path, file, fix.hexsha


def test_init_builds_an_index_without_writing_agent_settings_by_default(project):
    repo, _, _ = project
    result = CliRunner().invoke(app, ["init", str(repo), "--lang", "python"])
    assert result.exit_code == 0, result.output
    assert (repo / "outputs/full/code/graph.json").is_file()
    assert (repo / "outputs/full/evolution/evolution_cache.json").is_file()
    assert not (repo / ".mcp.json").exists()
    assert not (repo / ".claude").exists()


def test_scan_then_review_from_outside_uses_target_index(project, monkeypatch):
    repo, _, fix = project
    caller = repo.parent / "scan-caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    runner = CliRunner()

    scan = runner.invoke(app, ["scan", str(repo), "--lang", "python"])
    assert scan.exit_code == 0, scan.output
    assert (repo / "outputs/full/code/graph.json").is_file()
    assert not (caller / "outputs").exists()
    result = runner.invoke(app, ["review", "service.handler", "--repo", str(repo), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["changes"][0]["commit_id"] == fix


def test_explicit_scan_output_stays_relative_to_caller(project, monkeypatch):
    repo, _, fix = project
    caller = repo.parent / "custom-caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    runner = CliRunner()

    scan = runner.invoke(app, ["scan", str(repo), "--lang", "python", "--output", "my-index"])
    assert scan.exit_code == 0, scan.output
    assert (caller / "my-index/graph.json").is_file()
    assert not (repo / "outputs").exists()
    result = runner.invoke(app, [
        "review", "service.handler", "--repo", str(repo), "--data", "my-index", "--json",
    ])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["changes"][0]["commit_id"] == fix


def test_repo_flag_finds_the_target_index_from_another_directory(project, monkeypatch):
    repo, _, fix = project
    elsewhere = repo / "nested"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    runner = CliRunner()
    build = runner.invoke(app, ["all", str(repo), "--lang", "python"])
    assert build.exit_code == 0, build.output
    assert (repo / "outputs/full/code/graph.json").exists()
    assert not (elsewhere / "outputs").exists()

    trace = runner.invoke(app, ["trace", "service.handler", "--repo", str(repo)])
    assert trace.exit_code == 0, trace.output
    assert fix[:12] in trace.output

    timeline = runner.invoke(app, ["timeline", "service.handler", "--repo", str(repo)])
    assert timeline.exit_code == 0, timeline.output
    assert (repo / "outputs/full/timeline.html").exists()

    mcp = runner.invoke(app, ["setup-mcp", "--repo", str(repo)])
    assert mcp.exit_code == 0, mcp.output
    config = json.loads((repo / ".mcp.json").read_text(encoding="utf-8"))
    assert config["mcpServers"]["repolens"]["env"]["REPOLENS_DATA_DIR"] == str(repo / "outputs/full")


def test_init_merges_agent_settings_and_avoids_duplicate_hooks(project):
    repo, _, _ = project
    mcp = repo / ".mcp.json"
    mcp.write_text('{"mcpServers":{"other":{"command":"example"}}}', encoding="utf-8")
    settings = repo / ".claude/settings.local.json"
    settings.parent.mkdir()
    other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "example"}]}
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [other]}}), encoding="utf-8")
    args = ["init", str(repo), "--output", "index", "--review-hook"]
    for _ in range(2):
        result = CliRunner().invoke(app, args)
        assert result.exit_code == 0, result.output
    servers = json.loads(mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert servers["other"]["command"] == "example"
    assert servers["repolens"]["env"]["REPOLENS_DATA_DIR"] == str(repo / "index")
    hooks = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    assert hooks[0] == other
    assert len(hooks) == 2
    assert hooks[1]["hooks"][0]["args"] == ["-m", "repolens_brain.edit_hook"]


def test_pre_tool_use_returns_a_commit_without_overriding_permissions(project):
    repo, file, fix = project
    event = {
        "cwd": str(repo), "tool_name": "Edit", "hook_event_name": "PreToolUse",
        "tool_input": {"file_path": str(file), "old_string": "return []", "new_string": "return None"},
    }
    result = subprocess.run(
        [sys.executable, "-m", "repolens_brain.edit_hook"], cwd=Path(__file__).resolve().parents[1],
        input=json.dumps(event), capture_output=True, text=True, timeout=20, check=True,
    )
    context = json.loads(result.stdout)["hookSpecificOutput"]
    assert context["hookEventName"] == "PreToolUse"
    assert "handler" in context["additionalContext"]
    assert fix in context["additionalContext"]
    assert "matches the version before this fix" in context["additionalContext"]
    assert "permissionDecision" not in context
    assert file.read_text(encoding="utf-8").endswith("return []\n")


def test_hook_skips_edits_outside_the_repository(project, tmp_path):
    repo, _, _ = project
    event = {
        "cwd": str(repo), "tool_name": "Write",
        "tool_input": {"file_path": str(tmp_path.parent / "outside.py"), "content": "x=1"},
    }
    assert review_hook_message(event) is None


def test_mcp_edit_check_reads_local_history_without_a_code_index(project):
    repo, file, fix = project

    async def call():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "repolens_brain.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]), env={"REPOLENS_REPO_PATH": str(repo)},
        )
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=10)) as client:
                await client.initialize()
                answer = await client.call_tool("check_edit_history", {
                    "file_path": file.name, "old_text": "return []", "new_text": "return None",
                })
                assert not answer.isError
                payload = getattr(answer, "structuredContent", None) or json.loads(answer.content[0].text)
                cli = CliRunner().invoke(app, [
                    "check-edit", file.name, "--repo", str(repo), "--old", "return []",
                    "--new", "return None", "--json",
                ])
                assert cli.exit_code == 0, cli.output
                assert json.loads(cli.output) == payload
                assert payload["can_expand"] is False
                expanded = await client.call_tool("check_edit_history", {
                    "file_path": file.name, "old_text": "return []", "new_text": "return None",
                    "deep": True,
                })
                assert not expanded.isError
                assert (getattr(expanded, "structuredContent", None)
                        or json.loads(expanded.content[0].text)) == payload
                assert payload["historical_fixes"][0]["commit_id"] == fix
                assert payload["historical_fixes"][0]["historical_path"] == "service.py"
                assert payload["historical_fixes"][0]["match"] == "restores_pre_fix_definition"
                assert payload["historical_fixes"][0]["risk"] == "high"
                evidence = payload["historical_fixes"][0]["evidence"]
                assert evidence["parent_commit_id"] == payload["historical_fixes"][0]["before_commit_id"]
                assert evidence["diff"]["before"] == ["return None"]
                assert evidence["diff"]["after"] == ["return []"]
                assert "[]" in evidence["suggested_check"]
                for related in (False, True):
                    answer = await client.call_tool("check_edit_history", {
                        "file_path": file.name, "old_text": "return []",
                        "new_text": "value = 1\n    return []", "include_related": related,
                    })
                    assert not answer.isError
                    payload = getattr(answer, "structuredContent", None) or json.loads(answer.content[0].text)
                    assert [item["risk"] for item in payload["historical_fixes"]] == (
                        ["low"] if related else []
                    )

    asyncio.run(call())
    assert file.read_text(encoding="utf-8").endswith("return []\n")


def test_edit_touching_a_fix_can_be_distinct_from_restoring_it(project):
    repo, file, fix = project
    event = {
        "cwd": str(repo), "tool_name": "Edit",
        "tool_input": {"file_path": str(file), "old_string": "return []", "new_string": "return [1]"},
    }
    evidence = historical_fixes(event)
    assert evidence[0]["commit_id"] == fix
    assert evidence[0]["match"] == "historical_fix"
    assert evidence[0]["risk"] == "medium"
    assert "before_commit_id" not in evidence[0]


def test_check_edit_compares_working_file_to_head_without_touching_index(project):
    repo, path, fix = project
    proposed = "def handler():\n    return None\n"
    path.write_text(proposed, encoding="utf-8")
    with Repo(repo) as checkout:
        checkout.index.add([path.name])
        index_before = checkout.git.write_tree()
    result = CliRunner().invoke(app, ["check-edit", path.name, "--repo", str(repo)])
    assert result.exit_code == 0, result.output
    assert "[high]" in result.output and fix in result.output
    assert "Suggested check" in result.output
    assert path.read_text(encoding="utf-8") == proposed
    with Repo(repo) as checkout:
        assert checkout.git.write_tree() == index_before
        assert checkout.head.commit.hexsha == fix
    assert not (repo / "outputs").exists()


@pytest.mark.parametrize("options,code", [
    (["--old", "return []"], 2),
    (["--replace-all"], 2),
    (["--old", "missing", "--new", "return []"], 1),
    (["--old", "return []", "--new", "if :"], 1),
])
def test_check_edit_rejects_bad_previews_as_json(project, options, code):
    repo, path, _ = project
    result = CliRunner().invoke(app, ["check-edit", path.name, "--repo", str(repo), "--json", *options])
    assert result.exit_code == code
    payload = json.loads(result.output)
    assert "error" in payload or payload["status"] == "unavailable"


def test_check_edit_distinguishes_unchanged_from_untracked_and_outside(project, tmp_path):
    repo, path, _ = project
    untracked = repo / "pending.py"
    untracked.write_text("def pending(): pass\n", encoding="utf-8")
    for target, status in [(path, "skipped"), (untracked, "unavailable"),
                           (tmp_path.parent / "outside.py", "unavailable")]:
        result = CliRunner().invoke(app, ["check-edit", str(target), "--repo", str(repo), "--json"])
        assert result.exit_code == int(status == "unavailable"), result.output
        payload = json.loads(result.output)
        assert payload["status"] == status and payload["checked"] == 0
        assert payload["can_expand"] is False
        assert payload["details"] and payload["historical_fixes"] == []


def test_check_edit_requires_explicit_replace_all(project):
    repo, path, _ = project
    path.write_text("# return []\ndef handler():\n    return []\n", encoding="utf-8")
    args = ["check-edit", path.name, "--repo", str(repo), "--old", "return []",
            "--new", "return None", "--json"]
    assert CliRunner().invoke(app, args).exit_code == 1
    result = CliRunner().invoke(app, args + ["--replace-all"])
    assert result.exit_code == 0
    assert json.loads(result.output)["historical_fixes"][0]["risk"] == "high"


def test_check_edit_limits_replace_all_before_expansion(project):
    repo, path, _ = project
    path.write_text("#" + "x" * 2001, encoding="utf-8")
    result = CliRunner().invoke(app, [
        "check-edit", path.name, "--repo", str(repo), "--old", "x", "--new", "y" * 1000,
        "--replace-all", "--json",
    ])
    assert result.exit_code == 1
    assert "preview limit" in json.loads(result.output)["details"][0]


@pytest.mark.parametrize("prefix,old_hint,subject,old_result,quiet", [
    ("", "t.Callable[[T], T]", "simplify typing", "[]", True),
    ("", "list", "fix: restore correct type", "[]", False),
    ("@register\n", "list", "simplify typing", "[]", False),
    ("", "factory()", "simplify typing", "[]", False),
    ("", "list", "simplify typing", "None", False),
])
def test_return_hint_reversal_keeps_runtime_and_fix_evidence(
    project, prefix, old_hint, subject, old_result, quiet,
):
    repo, path, _ = project
    actor = Actor("Test", "test@example.invalid")
    original = f"{prefix}def handler() -> {old_hint}:\n    return {old_result}\n"
    changed = f"{prefix}def handler() -> Alias[T]:\n    return []\n"
    with Repo(repo) as checkout:
        for text, title in [(original, "introduce types"), (changed, subject)]:
            path.write_text(text, encoding="utf-8")
            checkout.index.add([path.name])
            commit = checkout.index.commit(title, author=actor, committer=actor)
    event = {"cwd": str(repo), "tool_name": "Write",
             "tool_input": {"file_path": path.name, "content": original}}
    assert (review_hook_message(event) is None) == quiet
    finding, = historical_fixes(event, include_related=True)
    assert finding["commit_id"] == commit.hexsha
    assert finding["risk"] == ("low" if quiet else "high")
    if quiet:
        assert finding["scope"] == "return_annotation"
        assert "evidence" not in finding


def test_check_edit_reports_skipped_history_after_limit(project):
    repo, path, _ = project
    source = "".join(f"def fn{i}():\n    return 1\n" for i in range(4))
    path.write_text(source, encoding="utf-8")
    actor = Actor("Test", "test@example.invalid")
    with Repo(repo) as checkout:
        checkout.index.add([path.name])
        checkout.index.commit("add four functions", author=actor, committer=actor)
    path.write_text(source.replace("return 1", "return 2"), encoding="utf-8")
    result = CliRunner().invoke(app, ["check-edit", path.name, "--repo", str(repo), "--json"])
    payload = json.loads(result.output)
    assert payload["status"] == "partial" and payload["checked"] == 3
    assert payload["can_expand"] is True
    assert any("three changed functions" in detail for detail in payload["details"])
    result = CliRunner().invoke(app, ["check-edit", path.name, "--repo", str(repo), "--json", "--deep"])
    expanded = json.loads(result.output)
    assert expanded["status"] == "complete" and expanded["checked"] == 4
    assert expanded["can_expand"] is False


def test_deep_preview_can_recover_a_fix_beyond_the_hook_window(project):
    repo, path, fix = project
    actor = Actor("Test", "test@example.invalid")
    with Repo(repo) as checkout:
        for index in range(12):
            path.write_text(f"def handler():\n    return [{index}]\n", encoding="utf-8")
            checkout.index.add([path.name])
            checkout.index.commit(f"adjust value {index}", author=actor, committer=actor)
    args = ["check-edit", path.name, "--repo", str(repo), "--old", "return [11]", "--new", "return None"]
    normal = CliRunner().invoke(app, args)
    assert normal.exit_code == 0 and "--deep" in normal.output and fix not in normal.output
    expanded = CliRunner().invoke(app, [*args, "--deep", "--json"])
    report = json.loads(expanded.output)
    assert report["status"] == "complete" and not report["can_expand"]
    assert report["historical_fixes"][0]["commit_id"] == fix
    assert report["historical_fixes"][0]["risk"] == "high"
    event = {"cwd": str(repo), "tool_name": "Edit", "deep": True, "tool_input": {
        "file_path": path.name, "old_string": "return [11]", "new_string": "return None", "deep": True,
    }}
    assert review_hook_message(event) is None


def test_deep_preview_still_caps_functions(project):
    repo, path, _ = project
    actor = Actor("Test", "test@example.invalid")
    text = "".join(f"def fn{i}():\n    return 1\n" for i in range(13))
    path.write_text(text, encoding="utf-8")
    with Repo(repo) as checkout:
        checkout.index.add([path.name])
        checkout.index.commit("add functions", author=actor, committer=actor)
    path.write_text(text.replace("return 1", "return 2"), encoding="utf-8")
    result = CliRunner().invoke(app, ["check-edit", path.name, "--repo", str(repo), "--json", "--deep"])
    report = json.loads(result.output)
    assert report["status"] == "partial" and report["checked"] == 12
    assert report["can_expand"] is False
    assert "twelve changed functions" in report["details"][0]


@pytest.mark.parametrize("prefix", ["pass", '"""Updated help"""', "label = 1", "# note"])
def test_edit_ignores_unrelated_changes(project, prefix):
    repo, file, _ = project
    event = {
        "cwd": str(repo), "tool_name": "Write",
        "tool_input": {"file_path": file.name, "content": f"def handler():\n    {prefix}\n    return []\n"},
    }
    assert review_hook_message(event) is None


def test_unlabelled_rollback_beats_a_more_recent_fix(project):
    root, file, parent = project
    author = Actor("Test Author", "test@example.invalid")
    with Repo(root) as repo:
        for value, subject in (("()", "Return immutable default"), ("(1,)", "fix: populate default")):
            file.write_text(f"def handler():\n    return {value}\n", encoding="utf-8")
            repo.index.add([file.name])
            commit = repo.index.commit(subject, author=author, committer=author)
        target = commit.parents[0].hexsha
    event = {
        "cwd": str(root), "tool_name": "Edit",
        "tool_input": {"file_path": file.name, "old_string": "return (1,)", "new_string": "return []"},
    }
    finding, = historical_fixes(event)
    assert finding["risk"] == "high"
    assert finding["match"] == "restores_previous_definition"
    assert (finding["commit_id"], finding["before_commit_id"]) == (target, parent)
    assert "restores the earlier definition" in review_hook_message(event)


def test_docstring_commit_is_never_a_rollback_target(project):
    root, file, _ = project
    author = Actor("Test Author", "test@example.invalid")
    with Repo(root) as repo:
        file.write_text('def handler():\n    """Help"""\n    return []\n', encoding="utf-8")
        repo.index.add([file.name])
        repo.index.commit("fix typo in help", author=author, committer=author)
    file.write_text("def handler():\n    return [1]\n", encoding="utf-8")
    event = {
        "cwd": str(root), "tool_name": "Edit",
        "tool_input": {"file_path": file.name, "old_string": "[1]", "new_string": "[]"},
    }
    assert historical_fixes(event) == []
