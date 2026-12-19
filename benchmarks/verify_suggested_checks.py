"""Test hand-adapted warning suggestions on pinned source and manually reviewed drafts."""

import argparse
import json
from pathlib import Path

from edit_workspace import ROOT, fixture
from review_regressions import PROBES, inspect
from run import CASES_PATH, checkout
from score_edit_pairs import edited_source


# These are fixed probes, independent of the text returned by RepoLens.
CHECKS = {
    "click-bash-warning": (
        "echo", PROBES["click-bash-warning"],
        {"generated": True, "warned": True}, {"generated": False, "warned": False},
    ),
    "click-pager-close": (
        "WIN false", PROBES["click-pager-close"],
        {"closed_on_non_windows": True}, {"closed_on_non_windows": False},
    ),
    "click-incomplete-argument": (
        "test_argument_default", """
from click import Argument, Choice, Command
from click.shell_completion import ShellComplete
cli = Command("cli", add_help_option=False, params=[
    Argument(["a"], type=Choice(["a"]), default="a"),
    Argument(["b"], type=Choice(["b"]), default="b"),
])
comp = ShellComplete(cli, {}, cli.name, "_CLICK_COMPLETE")
result = [c.value for c in comp.get_completions([], "")]
""", ["a"], [],
    ),
    "packaging-prerelease-bounds": (
        "('<1.0.dev1', True)", """
from packaging.specifiers import Specifier
result = Specifier("<1.0.dev1").prereleases
""", True, False,
    ),
    "packaging-epoch-padding": (
        "('2!1.0.0', '==2!1.0.0.0.*')", PROBES["packaging-epoch-padding"],
        {"matches_epoch_prefix": True}, {"matches_epoch_prefix": False},
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "outputs/benchmark/suggested-checks.json")
    args = parser.parse_args()
    pins = {}
    for project in json.loads(CASES_PATH.read_bytes())["projects"]:
        checkout(project, ROOT / "outputs/benchmark/repos")
        pins[project["name"]] = project["commit"]
    answers = json.loads(CASES_PATH.with_name("edit-pair-answers.json").read_bytes())
    warnings = json.loads(CASES_PATH.with_name("draft-warnings.json").read_bytes())["cases"]
    results = []
    for key, (cue, probe, clean, edited) in CHECKS.items():
        warning, = [r for r in warnings if r["task"] == key]
        if cue not in warning["current_warning"]:
            raise ValueError(f"Missing expected cue for {key}")
        row, = [r for r in answers if r["task"] == key and r["arm"] == "on"]
        content, digest = edited_source(key, row["drafts"][-1])
        if digest != warning["source_sha256"]:
            raise ValueError("Warning and reviewed source differ")
        repo, case, *_ = fixture(key)
        baseline = inspect(repo, pins[repo.name], probe)
        changed = inspect(repo, pins[repo.name], probe, reviewed_source=(case["path"], content))
        print(key, baseline, changed, flush=True)
        if (baseline, changed) != (clean, edited) or baseline == changed:
            raise ValueError(f"Unexpected behavior for {key}")
        results.append(dict(task=key, revision=pins[repo.name], draft_sha256=digest,
                            cue=cue, original=baseline, proposed=changed))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
