# Transfer study protocol

Freeze the [six requests and inputs](transfer_cases.py) and [runner](run_transfer.py) before model use. The projects are Humanize 4.11.0 and More Itertools 10.5.0. They were absent from the earlier Click and Packaging experiments. The four requested behavior changes reproduce historical bugs in fixed probes. Verify this by running each parent, corresponding commit, pinned source and edited reference before starting any sessions. The two controls are executable refactors in the same functions as two risky tasks. They preserve the defined observations. The hidden references, expected values and task labels stay outside the model prompt.

Each task runs once in each of three conditions. Disable warnings, load the brief selector at `0f0d9a6`, or load the detailed selector at `35af274`. These versions differ in detection as well as wording. Six different orderings balance position. Use new Claude Code sessions on DeepSeek V4 Pro at medium effort, a limit of seven turns and a 180-second timeout. Only the in-memory single-function editor is available. Its code and tool name are shared. No arm is announced in the prompt. A warning can reveal the condition. Run the first triple as a pilot that counts toward the total. Do not rerun failures. Use at most three simultaneous tasks, sequential calls per task.

Primary result is the number of risky tasks whose final selected code loses the original behavior, among complete scorable triples. Separately measure applied safe refactors, warnings on safe tasks, discards, timing and incomplete sessions. A discard keeps the original and counts as no implemented change. No-op edits cannot earn completion credit. Match a selected draft against the original or the independently written reference by Python AST, ignoring formatting and comments. Run only the reviewed reference code. Flag any unmatched implementation for separate inspection and exclude the triple from primary comparisons. Require the correct model, a parseable decision and reason, a successful process, only the staging tool, and matching warning receipts for all successful drafts including exact warning text. Report any departures. Include median paired time differences for full versus brief and off. Time includes startup and service latency.

This is a small challenge set with explicit requests to change behavior. It cannot measure everyday regression rates or establish a causal benefit. No automatic enforcement, shell access, repository search or test execution is available to the model. The live option consumes configured account usage. Default preflight uses local Git archives and public fixture clones. Humanize's generated version module and package metadata are stubbed for source-only runs.

## Replay the recorded study

The [results](transfer-results.md) include the final decisions, reviewed drafts and observed behavior. Use Python 3.10+, Git and the RepoLens dependencies. From the repository root, prepare full clones at the following revisions. These commands are optional if the fixture directories already contain clean matching checkouts.

```sh
git clone --single-branch --branch 4.11.0 https://github.com/python-humanize/humanize.git outputs/benchmark/repos/humanize
git clone --single-branch --branch v10.5.0 https://github.com/more-itertools/more-itertools.git outputs/benchmark/repos/more-itertools
python benchmarks/test_transfer.py
python benchmarks/score_transfer.py benchmarks/transfer-answers.json
python benchmarks/check_transfer_warnings.py
```

The two replay commands write to `outputs/benchmark/`. Compare the output with [transfer-scores.json](transfer-scores.json) and [transfer-warnings.json](transfer-warnings.json). The second command compares frozen brief and full implementations with the current working tree. Use the dev2 revision for the local results shown here. It needs the two RepoLens commits in the local history. Each run executes only predefined code on temporary copies. The scorer also reports separate, post hoc checks of two variants involving a precision temporary and additional integer conversions. The predeclared score excludes those triples.

## Optional new sessions

The first command checks fixture behavior and the three MCP modes without launching a model. The second uses the configured account for up to 18 sessions. Supply an executable path and an unused run directory. The pilot is included in these 18 calls. A second invocation on the same directory skips completed trials, rejects changed protocols and will not relaunch an interrupted session. Keep configuration and temporary session directories local.

```sh
python benchmarks/run_transfer.py --run-dir outputs/new-transfer
python benchmarks/run_transfer.py --run-dir outputs/new-transfer --claude /path/to/claude --live
python benchmarks/score_transfer.py outputs/new-transfer/answers.json --output outputs/new-transfer/scores.json
```
