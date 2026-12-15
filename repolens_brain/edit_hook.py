"""Claude Code hook that adds local evidence before editing Python functions."""

import json
from pathlib import Path, PurePosixPath
import sys
import tokenize

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from repolens_brain.core.history_evidence import python_definitions, trace_python_function


def _proposed_text(tool: str, data: dict, original: str) -> str | None:
    if tool == "Write":
        return data.get("content") if isinstance(data.get("content"), str) else None
    before, after = data.get("old_string"), data.get("new_string")
    if not isinstance(before, str) or not before or not isinstance(after, str):
        return None
    count = original.count(before)
    replace_all = data.get("replace_all") is True
    if count == 0 or (count > 1 and not replace_all):
        return None
    return original.replace(before, after, -1 if replace_all else 1)


def historical_fixes(event: dict) -> list[dict]:
    """Find historical fixes and exact matches to their pre-fix definitions."""
    tool = event.get("tool_name")
    data = event.get("tool_input")
    cwd = event.get("cwd")
    if tool not in ("Edit", "Write") or not isinstance(data, dict) or not isinstance(cwd, str):
        return []
    target = data.get("file_path")
    if not isinstance(target, str) or not target.endswith(".py"):
        return []
    try:
        with Repo(cwd, search_parent_directories=True) as repo:
            worktree = repo.working_tree_dir
        if worktree is None:
            return []
        root = Path(worktree).resolve()
        path = (Path(cwd) / target).resolve()
        relative = path.relative_to(root).as_posix()
        if not path.is_file() or path.stat().st_size > 2_000_000:
            return []
        with tokenize.open(path) as stream:
            original = stream.read()
        proposed = _proposed_text(tool, data, original)
        if proposed is None or proposed == original or len(proposed) > 2_000_000:
            return []
        before, after = python_definitions(original), python_definitions(proposed)
    except (InvalidGitRepositoryError, NoSuchPathError, GitCommandError, OSError,
            SyntaxError, ValueError, UnicodeError):
        return []

    changed = [
        key for key, definition in before.items()
        if key not in after or definition.syntax != after[key].syntax
    ]
    changed.sort(key=lambda key: before[key].last_line - before[key].first_line)
    module = ".".join(PurePosixPath(relative).with_suffix("").parts)
    findings = []
    for name, role in changed[:3]:
        definition = after.get((name, role))
        changes, _ = trace_python_function(
            root, relative, f"{module}.{name}", role, limit=12,
            proposed_syntax=definition.syntax if definition else None,
        )
        fixes = [row for row in changes if row["type"] == "fix"]
        fix = next((row for row in fixes if row.get("matches_parent_definition")), None)
        if fix is None and fixes:
            fix = fixes[0]
        if fix:
            finding = {
                "path": relative, "node_id": f"{module}.{name}", "accessor": role,
                "commit_id": fix["commit_id"], "historical_path": fix["path"],
                "historical_line": fix["line"],
                "match": "historical_fix",
            }
            if parent_sha := fix.get("matches_parent_definition"):
                finding.update(match="restores_pre_fix_definition", before_commit_id=parent_sha)
            findings.append(finding)
    return findings


def review_hook_message(event: dict) -> str | None:
    findings = historical_fixes(event)
    if findings:
        warnings = []
        for item in findings:
            line = f"- {item['path']!r} · {item['node_id']} · fix {item['commit_id']}"
            if item["match"] == "restores_pre_fix_definition":
                line += (
                    " · Proposed definition matches the version before this fix "
                    f"({item['before_commit_id']}). Check for a regression."
                )
            warnings.append(line)
        return (
            "RepoLens found historical fixes touching this edit's Python functions. "
            "Read the commit evidence and check the original behavior before changing it. "
            "These commits are leads to investigate.\n" + "\n".join(warnings)
        )
    return None


def main():
    """Return advisory context without changing the tool's permission decision."""
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return
    text = review_hook_message(event) if isinstance(event, dict) else None
    if text:
        print(json.dumps({
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text},
        }))


if __name__ == "__main__":
    main()
