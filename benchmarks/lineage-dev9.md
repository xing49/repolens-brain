# How dev9 reports uncertain Python history

On the [15 known transitions](lineage-cases.json), dev9 found the expected predecessor and an older change in 13 cases. The remaining two walks stopped with partial coverage. All 15 new definitions stayed separate. We compared the [same 30 events](lineage-dev9.json) at three commits to isolate the effect of changing the status from the effect of following more renames.

| Source | Exact links | Inferred links | Misses marked complete | Misses marked partial | New definitions with no link |
| --- | ---: | ---: | ---: | ---: | ---: |
| dev8 · `ae6becf` | 7 | 5 | 3 | 0 | 15/15 |
| Coverage fix only · `8ffc2bb` | 7 | 5 | 0 | 3 | 15/15 |
| dev9 · `9286fcb` | 7 | 6 | 0 | 2 | 15/15 |

Every control yielded a single addition and complete coverage. No lookup was unavailable and no returned predecessor at the scored transition had a different name or path from the reference. The intermediate commit still reports the dev8 package version. The first 18 baseline results reproduce the [previous study](lineage-results.md).

## What the status tells a reviewer

- A removed definition with the same qualified name and accessor can indicate a move. In the same file, a removal with the same enclosing scope, accessor, sync/async kind and parameters can indicate a rename. The rename check requires substantive code on both sides. If matching fails despite these clues, the walk stops at an addition, returns `partial` and recommends checking the parent diff. This alone never adds earlier changes. Unrelated deletions can also share those clues.
- A unique rename that changes the declaration's own docstring can now yield `lineage=inferred_rename`. The check compares Python syntax after normalizing the name and dropping just that leading docstring. It preserves annotations, nested strings, decorators and executable statements. A matching property setter or deleter reference follows the renamed property. Both the source and destination must be unique. The inferred transition and earlier rows carry `inferred=true` and cannot trigger a pre-edit rollback warning.
- Coverage and identity are separate. Eleven of the 13 hits have partial coverage somewhere in their history. A complete search may still miss a rewrite if the removed definition leaves no recognizable clues.

[Requests aa1461b68](https://github.com/psf/requests/commit/aa1461b68) is the additional hit. The chain reaches `HTTPAdapter._get_connection` and earlier commit `a94e9b53` from `HTTPAdapter.get_connection_with_tls_context`. The old benchmark category remains `rewrite`. The executable syntax survived the rename. [Flask 7f87f3dd9](https://github.com/pallets/flask/commit/7f87f3dd9) changed logic while renaming `run_async` to `async_to_sync`. [HTTPX 354c4cac1](https://github.com/encode/httpx/commit/354c4cac1) rewrote `encode_request` during a move. Both still need inspection.

## Controls and limits

We kept the [original protocol](lineage-protocol.md) and added [12 controls](lineage-controls.json), four per repository, frozen at `f0ccc78` before the expanded replay. They include a new HTTPX method with a matching implementation still present on another class, related callbacks introduced together in Flask and a Requests serialization hook added amid moves and removals. We read native Git changes to select additions. The runner checks each target at the event and checks that its qualified name was absent from that path on the first parent.

These are selected regressions. The original misses informed the new rules, some events share commits, and all three repositories were already known. Zero incorrect links on these controls cannot establish a population error rate. The [14 additional synthetic cases](../tests/test_lineage.py) exercise copies, splits, multiple sources, competition with exact matches, scope and accessor changes, stubs, literals, nested docstrings, decorators and signature changes. They are excluded from the table.

The first implementation flagged four newly added constant-return functions as uncertain when an unrelated no-argument function disappeared. An existing edit-preview regression caught this after the first expanded replay. We excluded trivial replacements from the weak rename check, added two tests for either side of the replacement and reran the comparison with the final code.

## Interface and regression checks

On Windows with Python 3.12.4 and Git 2.53.0, the [installed wheel](lineage-interfaces-dev9.json) returned equal CLI and MCP review packets on all 30 events. Both unresolved rewrites retained partial coverage. We checked the inference labels on the transition and every older returned row. The wheel and source archive passed local package checks. The isolated wheel install passed dependency validation, the Click demo and CLI/MCP checks.

Native Git and RepoLens MCP each found [12 of 12 earlier target commits](git-history-dev9.json) in Click and Packaging. The [12 edit previews](interfaces-dev9.json) matched dev8, including the two expanded retries and expected advisory hook behavior. The [40-edit replay](commit-replay.md#uncertain-history-and-docstring-changes-in-dev9) retained the same alerts in both modes. Two default and three deep checks became partial after finding older inferred history.

## Reproduce

Use the same [full Flask, HTTPX and Requests clones](lineage-results.md#reproduce), an environment with the project dependencies, pytest and build, and a checkout containing the three commits above. Run from the RepoLens root.

```sh
python -m pytest tests/test_lineage.py -q
python benchmarks/check_lineage.py --dev9
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev9 --wheel dist/repolens_brain-0.3.0rc2.dev9-py3-none-any.whl
```

The [source replay](check_lineage.py) uses a separate Git archive per version and a limit of 20 changes. The [interface replay](check_lineage_interfaces.py) uses the archived dev9 results as the reference and a five-change limit. A minimal graph supplies the known paths and names. This check covers history and interface behavior independently of symbol discovery. The runners write under `outputs/benchmark`. Omit `--dev9` and supply the dev8 wheel to repeat the earlier comparison. Neither replay calls a model or runs code from the three projects.
