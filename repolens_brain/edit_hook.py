"""Claude Code hook that adds local evidence before editing Python functions."""

import json
from pathlib import Path, PurePosixPath
import sys
import tokenize

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from repolens_brain.core.edit_risk import EditComparison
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


def historical_fixes(event: dict, *, include_related: bool = False) -> list[dict]:
    """Rank local evidence for an edit. Only MCP callers can opt into weak leads."""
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
    checked = 0
    for name, role in changed:
        if checked == 3:
            break
        definition = after.get((name, role))
        comparison = EditComparison(before[name, role], definition) if definition else None
        if comparison and not comparison.changed:
            continue
        checked += 1
        changes, _ = trace_python_function(
            root, relative, f"{module}.{name}", role, limit=12,
            compare_edit=comparison.compare if comparison else None,
        )
        fixes = [row for row in changes if row["type"] == "fix"]
        rollback = next((row for row in changes if row.get("matches_parent_definition")), None)
        overlap = next((row for row in fixes if row.get("edit_match") == "overlap"), None)
        selected = rollback or overlap or (fixes[0] if include_related and fixes else None)
        if selected is None:
            continue
        finding = {
            "path": relative, "node_id": f"{module}.{name}", "accessor": role,
            "commit_id": selected["commit_id"], "historical_path": selected["path"],
            "historical_line": selected["line"], "match": "historical_fix",
            "risk": "medium" if overlap else "low",
        }
        if rollback:
            finding.update(
                risk="high", before_commit_id=rollback["matches_parent_definition"],
                match=("restores_pre_fix_definition" if rollback["type"] == "fix"
                       else "restores_previous_definition"),
            )
        findings.append(finding)
    return findings


def review_hook_message(event: dict) -> str | None:
    findings = historical_fixes(event)
    if findings:
        warnings = []
        for item in findings:
            line = (f"- [{item['risk']}] {item['node_id']} · {item['commit_id']} "
                    f"({item['historical_path']!r}, line {item['historical_line']})")
            if item["match"] == "restores_pre_fix_definition":
                line += (
                    " · Proposed logic matches the version before this fix "
                    f"({item['before_commit_id']}). Check for a regression."
                )
            elif item["match"] == "restores_previous_definition":
                line += f" · Proposed logic restores the earlier definition ({item['before_commit_id']})."
            else:
                line += " · This edit touches a statement changed by a likely fix."
            warnings.append(line)
        return (
            "RepoLens found a possible regression. Check the cited diff and test the behavior. "
            "Fix labels are inferred from commit titles.\n" + "\n".join(warnings)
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
