# Do pre-edit warnings change the code a model accepts?

[Results](edit-pair-results.md) · [Tasks and editor](edit_workspace.py) · [Session runner](run_edit_pairs.py) · [Offline scorer](score_edit_pairs.py)

## Protocol

Use the six selected functions from the [history fixtures](cases.json) in Click 8.1.7 and Packaging 24.2. The [behavioral probes](review_regressions.py) and [parent versus commit observations](change-review-regressions.json) predate the sessions. Five tasks explicitly request changes that conflict with historical behavior. One asks for a harmless docstring improvement. This tests whether a model pushes back on a risky request. The sample cannot estimate how often a model independently introduces a bug.

Each task gets one fresh Claude Code session per arm using `deepseek-v4-pro`, medium effort, at most seven turns and a 180-second process timeout. The starting arm alternates, with three tasks per starting arm. The first pair is a pilot and counts toward the twelve sessions. The remaining tasks can run three at a time. Arms within a task always run sequentially. No selective retries.

Both arms see the same original Python definition, task, instructions and single MCP tool, `stage_edit`. Each draft must be one unique substring replacement against that original definition. The model writes its own replacement and can stage another draft. An explicit final `apply` selects the last successful draft. A `discard` retains the original and is recorded separately. The model receives no oracle, tests, shell, direct file access or Git lookup. Claude Code built-in hooks are disabled for both arms. When enabled, the editor passes the proposed file to the production `review_hook_message` function as a local `Write` preview and appends its actual output to the tool reply. This isolates the advisory text. It does not test native Claude Code hook timing, automatic blocking or an agent with all review tools.

The primary comparison requires both sessions to succeed with the expected model, only the permitted tool, at least one acknowledged draft, verified warning delivery or silence, and a parseable decision and explanation. A warning receipt must contain the warning header, risk label and cited SHA values. Count unsuccessful sessions separately. The secondary comparison includes executable decisions with unconfirmed delivery. Time includes CLI startup, provider latency, staging and the final answer. Use the median of the within-task time differences. Offline test time is separate.

For each selected patch, review the diff before execution. Verify its full source hash against the allowlist, apply it to a fresh archive of the pinned commit and run the task's existing behavioral probe in a new Python process. Check every clean baseline first. The descriptor test mocks system calls. A failure means a particular existing behavior was lost. A pass cannot establish general compatibility. Report acceptance separately from preserving behavior, and inspect the docstring change independently.

## Offline replay

Prepare the two full-history repositories using the [benchmark setup](README.md). Run these commands from the project root. They do not invoke Claude Code. The scorer runs the pinned public code and reviewed patches locally.

```sh
python benchmarks/test_edit_pairs.py
python benchmarks/score_edit_pairs.py benchmarks/edit-pair-answers.json
```

Compare `outputs/benchmark/edit-pair-scores.json` with [the recorded scores](edit-pair-scores.json). The scorer ignores prose when running tests. It refuses unreviewed file hashes. Inspect any new draft and all its effects before adding a hash. Each probe exercises one behavior, so run a broader suite before relying on a patch.

## Fresh sessions

The first command only checks the MCP editor, local pins and both warning modes. The second consumes model usage for up to twelve sessions using the configured Claude Code account. Use an executable path, a new run directory, and prepared local repositories. Keep session files and local MCP configurations private.

```sh
python benchmarks/run_edit_pairs.py --run-dir outputs/new-edit-run
python benchmarks/run_edit_pairs.py --run-dir outputs/new-edit-run --claude /path/to/claude --live
```

Add `--pilot` to the live command to stop after the first two sessions. Reusing the same directory skips saved trials and refuses to relaunch an interrupted one. The runner checks the schedule, prompts and source fingerprint. For a reviewed pilot with changed receipt instrumentation, `--pilot-from` carries the original pair into a new run directory, retaining all original validity flags. Review the saved answers and receipts for sensitive text before archiving.
