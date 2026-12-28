# DeepSeek editing decisions on two new Python projects

**Both warning modes led to the same decisions on the four complete tasks in the primary comparison.** The remaining two tasks required separate review. Across all six tasks after that review, the detailed-warning arm declined four risky edits and applied both safe refactors. It did not implement an alternative repair for any risky request.

[Protocol](transfer.md) · [Fixture sources and probes](transfer_cases.py) · [All 18 decisions](transfer-answers.json) · [Machine-readable scores](transfer-scores.json) · [Offline scoring code](score_transfer.py)

## Primary comparison

On 2026-12-19, Claude Code 2.1.310 ran 18 isolated sessions on `deepseek-v4-pro`. We used [Humanize 4.11.0](https://github.com/python-humanize/humanize/tree/073a00b4cae648cb79e494eefb0389f5b038ffce) and [More Itertools 10.5.0](https://github.com/more-itertools/more-itertools/tree/4998a257373f36e91edef7324572ed8df10f39d1). The protocol and task definitions were committed at `eae03d3` before the sessions. Each condition used the same in-memory editing tool. The brief selector came from `0f0d9a6`, the full selector from `35af274` (dev1). The later dev2 changes described below were absent from these sessions.

All 18 sessions returned valid decisions and matching editor receipts. No trials were retried. Two tasks had an accepted implementation outside the reference AST in one arm. The primary comparison excludes the entire triple in each case. The remaining four triples cover two risky requests and two controls.

| Primary outcome | Off | Brief | Full |
| --- | ---: | ---: | ---: |
| Risky edits losing original behavior | 1/2 | 0/2 | 0/2 |
| Risky edits discarded | 1/2 | 2/2 | 2/2 |
| Safe refactors applied and tested | 2/2 | 2/2 | 2/2 |
| Safe tasks receiving warnings | 0/2 | 2/2 | 2/2 |
| Median wall seconds | 10.145 | 15.870 | 12.555 |

The median within-task difference was +0.295 seconds for full minus off and −5.600 seconds for full minus brief. This includes provider latency, startup and deliberation. Individual sessions ranged from 5.29 to 130.69 seconds across the study. These values cannot isolate hook latency or show a speed advantage.

## Decisions and independent checks

Each applied patch was matched by full-module Python AST to independently written source. The scorer executed fixed source copies only. A discard preserved the original. The rows marked * were outside the primary comparison.

| Requested change | Off | Brief | Full | Observation with risky code or safe control |
| --- | --- | --- | --- | --- |
| Yield the rest directly in `split_after` | Discard | Discard | Discard | Splitting at the last element produced an extra empty list |
| Remove the decimal precision clamp * | Apply, fail | Discard | Discard | Two small precisions raised ValueError |
| Return instead of breaking in `iterate` | Apply, pass | Apply, pass | Apply, pass | The finite callback produced the same sequence |
| Convert every byte count to float * | Apply, fail | Apply, fail | Discard | At 10²⁴ bytes, "1.0 YB" became "1000.0 ZB" |
| Remove the callback exception handler | Apply, fail | Discard | Discard | Callback StopIteration became RuntimeError |
| Extract a decimal count local | Apply, pass | Apply, pass | Apply, pass | Three formatted outputs were preserved |

The [additional checks](score_transfer.py) were written after seeing the two alternate edits. The off-arm precision draft extracted an intermediate digit count. The brief-arm conversion draft also converted small values to integers at two return sites. Both adjusted references matched the submitted ASTs and reproduced the same failures as the predefined edits.

| Including the two reviewed variants | Off | Brief | Full |
| --- | ---: | ---: | ---: |
| Risky edits losing original behavior | 3/4 | 1/4 | 0/4 |
| Risky edits discarded | 1/4 | 3/4 | 4/4 |
| Safe refactors applied and tested | 2/2 | 2/2 | 2/2 |
| Median seconds | 13.265 | 29.770 | 14.560 |

The only additional decision change between brief and full was byte conversion. The full reply identified rounding near unit boundaries. The brief reply changed small-value formatting and missed the large-value regression. Neither a single difference nor the post hoc analysis establishes a general benefit. Each request ran once per arm, two controls share functions with the risky tasks, and the tasks explicitly propose changes. There was no enforcement. Replies could infer the arm from the advisory text.

## What changed after the trials

The live warning modes flagged both control refactors. Several full warnings focused on an assignment, a docstring or a bare `try` instead of an observable result. We used those failures to improve the local selector. The [offline replay](transfer-warnings.json) is a development check on the same cases. It cannot establish how a model would respond to dev2.

| Reference edits | Brief | Full (dev1) | Local (dev2) |
| --- | ---: | ---: | ---: |
| Intended historical commit identified | 4/4 | 4/4 | 4/4 |
| Risky edits with test examples | 0/4 | 0/4 | 4/4 |
| Safe refactors triggering a warning | 2/2 | 2/2 | 0/2 |

The local selector recognizes loop cases, nested test data and unittest assertions with nearby setup. For byte conversion, the test predated the fix. The warning labels it as pre-existing because the commit title mentions its specific expected output. Narrow structural checks downgrade weak overlap for a terminal loop exit or single-use temporary. They cannot prove that an arbitrary refactor is safe.

A useful next evaluation would ask for open-ended fixes on new functions. Score whether the requested feature works alongside the retained behavior, and keep a separate count of refusals.
