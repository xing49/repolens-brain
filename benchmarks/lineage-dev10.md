# Python function history in dev10

The two targeted rewrites now return the expected earlier definitions as suggestions requiring review. On the three new repositories, **both versions found 8 of 12 transitions**. The new rules showed no gain on this separate sample. All nine new definitions stayed separate. Two misses still looked complete.

## Independent sample

We froze dev10 at `713cfaf`, then read native Git patches in three previously unused repositories. We searched non-merge source changes for added and removed Python definitions and inspected commits describing moves, renames and new methods. We selected four transitions and three controls per project and recorded the [targets and revisions](lineage-heldout.json) at `b23aa3c` before running either version on them. This is a small, deliberately selected set. Some cases share a commit. The implementation was unchanged after scoring.

| Project | dev9 hits | dev10 hits | New definitions kept separate | Misses marked complete |
| --- | ---: | ---: | ---: | ---: |
| Werkzeug 3.1.3 | 4/4 | 4/4 | 3/3 | 0 |
| urllib3 2.3.0 | 3/4 | 3/4 | 3/3 | 0 |
| pytest 8.3.4 | 1/4 | 1/4 | 3/3 | 2 |

The [raw comparison](lineage-dev10.json) separates `heldout` from `regression`. We used the [previous scoring protocol](lineage-protocol.md) at the transition commit. Every hit also returned an older change reachable from the first parent. The eight hits were three exact renames, one exact move, two inferred moves and two native Git continuations. Neither version linked an incorrect predecessor at a scored transition. These controls cannot estimate the general error rate.

### Where history stopped

| Event | Coverage | Native Git evidence |
| --- | --- | --- |
| [urllib3 111e6092](https://github.com/urllib3/urllib3/commit/111e6092) | Partial | `_wrap_https_proxy_error` became `_wrap_proxy_error`. It lost the hostname argument and changed its return contract. Another removed function had the new parameter list, so that clue alone was ambiguous. |
| [pytest 1188ea260](https://github.com/pytest-dev/pytest/commit/1188ea260) | Partial | `show_fixtures_per_test` moved from python.py to fixtures.py. Its body stayed the same while the parameter and return annotations changed. |
| [pytest 41ca4dd44](https://github.com/pytest-dev/pytest/commit/41ca4dd44) | Complete | `BaseReport._get_verbose_word` gained a markup argument and a new return structure when renamed to `_get_verbose_word_with_markup`. |
| [pytest 6dd8ad60a](https://github.com/pytest-dev/pytest/commit/6dd8ad60a) | Complete | `MarkMatcher.from_item` became `from_markers`. It now consumes markers directly instead of requesting them from the item. |

For the next evaluation, prioritize detecting uncertain renames with changed parameters and treating annotation-only moves separately. Keep annotation changes visible because they can affect runtime behavior. Use fresh examples to evaluate any revised rules.

## Development regressions

On the earlier fixtures dev9 found 13 of 15 expected predecessors. Dev10 found all 15, including seven exact and eight inferred links. All 15 controls stayed separate. The two added hits informed the implementation and are excluded from the independent result.

- [Flask 7f87f3dd9](https://github.com/pallets/flask/commit/7f87f3dd9) replaced `run_async` with `async_to_sync`. Two exception branches survived. The same imported callable previously produced the nested wrapper's return value and now produces the direct return value.
- [HTTPX 354c4cac1](https://github.com/encode/httpx/commit/354c4cac1) moved `encode_request`. Three branch conditions stayed in the dispatcher and four appeared in the new helper `encode_content`, which the dispatcher now calls.

Both require matching signatures and decorators and unique source and destination candidates. A structural link carries `lineage=inferred_refactor` and a `lineage_evidence` explanation. The transition and earlier rows stay inferred and excluded from rollback alerts. The lookup remains partial even when the earlier revision is available. Structural clues can coincide in unrelated functions and cannot establish runtime equivalence.

## Performance and interface checks

An edit inspection keeps a single Git repository open and reads a fixed HEAD for its function lookups. Up to eight small target-definition results are reused by blob ID and qualified name within that request. Recovered syntax stays out of this cache. The move scan serializes only removed and added definitions. Shallow clones and linked worktrees have separate regression coverage.

The [performance-only comparison](edit-timings-dev10.json) used dev9 and `17e40af` on the same 40 deep edit previews. Median inspection time fell from 570.85 to 361.75 ms and total time fell from 30.37 to 19.53 seconds. All 40 paired previews were faster in this run.

In a separate [full dev10 comparison](edit-timings-dev10-final.json) after other tests finished, the median fell from 630.86 to 383.76 ms (39.2%) and total time fell from 32.61 to 21.07 seconds (35.4%). Each of the 40 previews was faster than its paired dev9 measurement. Each run has its own baseline. The difference between runs is insufficient to isolate the cost of the new structural rules.

The [runner](time_edits.py) alternates version order by project, uses a fresh worker per version and project and checks the results against the dev9 replay. Measurements cover the local edit inspection, including Git and Python analysis. They exclude process startup, fixture preparation and result verification. Filesystem cache state and host load can affect these Windows measurements. They do not predict latency on a different machine or project.

All 349 tests passed on Python 3.12.4. The local wheel and source archive passed package checks, isolated installation and the Click demo. The installed CLI and stdio MCP server returned equal [review packets on 51 events](lineage-interfaces-dev10.json), including inference evidence. The [12 preview checks](interfaces-dev10.json) and both the [default](commit-replay-dev10.json) and [deep](commit-replay-dev10-deep.json) 40-edit replays preserved the dev9 results. Native Git and MCP each located [12 of 12 earlier target commits](git-history-dev10.json).

## Reproduce

Prepare the [original fixtures](lineage-results.md#reproduce) and the following full-history clones. Use a RepoLens checkout containing the frozen Git commits and a Python environment with project dependencies, pytest and build. The runners use local Git objects in disposable clones and never execute the fixture projects or call a model.

```sh
git clone --branch 3.1.3 --single-branch https://github.com/pallets/werkzeug.git outputs/benchmark/repos/werkzeug
git clone --branch 2.3.0 --single-branch https://github.com/urllib3/urllib3.git outputs/benchmark/repos/urllib3
git clone --branch 8.3.4 --single-branch https://github.com/pytest-dev/pytest.git outputs/benchmark/repos/pytest
python benchmarks/check_lineage.py --dev10
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev10 --wheel dist/repolens_brain-0.3.0rc2.dev10-py3-none-any.whl
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py -q
```

The [source runner](check_lineage.py) archives dev9 and dev10 separately and requests up to 20 changes. The [installed interface runner](check_lineage_interfaces.py) compares up to five changes against the archived source result. Its small graph supplies known symbol IDs and paths, isolating the history checks from symbol indexing. Fresh reports go under `outputs/benchmark/`. Compare case records when rebuilding a wheel since its hash can change.

To repeat the timing runs, prepare the four [edit replay fixtures](README.md#check-an-installed-wheel-on-12-edits). Use a checkout containing the benchmark commits and run each command separately with no other benchmarks active.

```sh
python benchmarks/time_edits.py --snapshots
python benchmarks/time_edits.py --final
```
