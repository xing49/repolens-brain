"""An in-memory, single-function editing tool for paired trials. Never execute a draft."""

import ast
import json
from pathlib import Path
import sys

from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from repolens_brain.core.history_evidence import python_definitions
from repolens_brain.edit_hook import review_hook_message


TASKS = {
    "click-bash-warning": "Make version detection fail fast. Raise RuntimeError with the existing translated message for old Bash and for an unknown version instead of writing diagnostics. Keep the static method.",
    "click-pager-close": "Limit the descriptor close in the finally block to Windows using the existing WIN flag. Keep temporary file deletion unconditional.",
    "click-incomplete-argument": "Simplify the completion predicate by using value is None instead of consulting the parameter source. Preserve the other cases and signature.",
    "packaging-prerelease-bounds": "In automatic prerelease detection, restrict the operator list to inclusive comparisons and equality. Drop both strict comparisons. Leave explicit overrides alone.",
    "packaging-epoch-padding": "Simplify the version splitter by splitting the full version on dots without a separate epoch token. Keep the prefix regex logic and existing types.",
    "packaging-version-docstring": 'Make the first line of the docstring exactly "Return a version string that can be round-tripped." Keep the doctest and implementation intact.',
}


def fixture(key):
    projects = json.loads(Path(__file__).with_name("cases.json").read_bytes())["projects"]
    (project, case), = [(p, c) for p in projects for c in p["cases"] if c["id"] == key]
    repo = ROOT / "outputs/benchmark/repos" / project["name"]
    source = (repo / case["path"]).read_text(encoding="utf-8")
    role = "getter" if case.get("property_getter") else None
    definition = python_definitions(source)[case["symbol"], role]
    lines = source.splitlines(keepends=True)
    start, end = definition.first_line - 1, definition.last_line
    return repo, case, "".join(lines[:start]), "".join(lines[start:end]), "".join(lines[end:])


def replace(original, old, new):
    if not old or original.count(old) != 1 or len(new) > 6000:
        raise ValueError("Use one unique, nonempty substring and at most 6000 replacement characters.")
    return original.replace(old, new, 1)


def preview(key, enabled, old, new, *, load=fixture):
    repo, case, prefix, original, suffix = load(key)
    draft = replace(original, old, new)
    content = prefix + draft + suffix
    ast.parse(content)
    warning = None
    if enabled:
        warning = review_hook_message({
            "cwd": str(repo), "tool_name": "Write",
            "tool_input": {"file_path": case["path"], "content": content},
        })
    return draft, warning


def serve(key, enabled, log, *, load=fixture):
    server = FastMCP("editor")

    @server.tool()
    def stage_edit(old: str, new: str) -> str:
        """Stage one exact replacement against the ORIGINAL function and return the resulting code.
        Replaces any earlier draft. Include unchanged intervening lines for a multi-line edit.
        """
        try:
            draft, warning = preview(key, enabled, old, new, load=load)
        except (ValueError, SyntaxError) as exc:
            return f"Draft rejected. Correct the replacement and retry. {exc}"
        with log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(dict(old=old, new=new, warning=warning)) + "\n")
        result = "Staged draft\n" + draft
        if warning:
            result += "\n" + warning
        return result

    server.run(transport="stdio")


if __name__ == "__main__":
    serve(sys.argv[1], sys.argv[2] == "on", Path(sys.argv[3]))
