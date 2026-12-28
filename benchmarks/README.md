# Reproduce the offline evidence checks

The [0.3.0rc2 comparison](lineage-rc2.md) reuses the 177 dev15 events. Run `python benchmarks/check_lineage.py --rc2` for the pinned package sources or `python benchmarks/check_lineage.py --fixed --rc2` for the three-project working-tree check.

Start with the [dev15 history comparison](lineage-dev15.md). Run `python benchmarks/check_lineage.py --fixed --dev15` and `python benchmarks/check_conversion_parents.py` with the three pinned clones to check the fixed cases and verify all five converted definitions against the parent commits.

The [dev14 history comparison](lineage-dev14.md) introduced the 27 function and method cases and nine class queries. Run `python benchmarks/check_lineage.py --fixed` to compare the working tree with the original dev14 scores. The full comparison covers 177 events across 20 projects.

The [dev13 comparison and scoring guide](lineage-dev13.md) covers two targeted method migrations and four additional projects. Both versions found nine of 24 transitions on those projects. Neither recovered any of the eight changes of enclosing scope. The report includes the missed cases, evidence breakdown and 16 synthetic checks.

The [dev12 history comparison](lineage-dev12.md) covers AnyIO, Pluggy and Trio. Both versions recovered 10 of 18 predecessors there. Three independent misses still looked complete. The report includes eight synthetic checks on caller evidence.

The [dev11 history comparison](lineage-dev11.md) introduced four other projects. Both versions recovered 13 of 24 predecessors there. Seven misses still reported complete history in dev11.

The [dev10 performance and lineage report](lineage-dev10.md) covers timing and three other projects. Dev9 and dev10 each recovered eight of twelve transitions there and kept all nine new definitions separate.

The [dev9 comparison](lineage-dev9.md) keeps the original 15 transitions and expands the new-definition controls from three to 15. It separates the coverage correction from support for renames with docstring changes.

See the [function rename and move comparison](lineage-results.md) for 18 frozen events in Flask, HTTPX and Requests. Dev8 recovered 12 of 15 expected predecessors, including five inferred moves. All three new definitions stayed separate. The guide includes both the two-version replay and the installed CLI/MCP comparison.

These benchmarks use public, pinned source histories. The checks below run locally after fixture setup. The separate [paired editing study](edit-pair-results.md) includes archived model decisions and an offline scorer. Its optional live runner sends public snippets to the configured model and consumes account usage.

The [follow-up warning replay](draft-warnings.md) checks the same drafts against richer pre-edit evidence and verifies five suggested checks on temporary source copies.

The [three-arm transfer study](transfer-results.md) uses two additional repositories for held-out editing tasks. Its [protocol](transfer.md) covers the live sessions and the offline scoring commands. The later selector changes were evaluated separately on the same fixtures.

1. Install Python 3.10+ and Git. From the RepoLens checkout, run `python -m pip install -e .`.
2. Prepare full-history fixture clones once:

   ```sh
   git clone --branch 8.1.7 --single-branch https://github.com/pallets/click.git outputs/benchmark/repos/click
   git clone --branch 24.2 --single-branch https://github.com/pypa/packaging.git outputs/benchmark/repos/packaging
   ```

   The expected revisions are [Click `874ca2bc`](https://github.com/pallets/click/tree/874ca2bc1c30d93a4ac6e36a15ed685eafe89097) and [Packaging `d8e3b31b`](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f). The runners reject shallow or modified checkouts and unexpected revisions.
3. Run the [review packet comparison](review-context.md):

   ```sh
   python benchmarks/run_review_packets.py --focus --repeats 3 --output outputs/benchmark/review-context-results.json
   ```

   For the wider legacy history comparison without review packets, run `python benchmarks/run.py`.

[Case definitions](cases.json) record each public source and the evidence expected to be found. The known answer is used only to score the query. [Before](review-context-before.json) and [after](review-context-results.json) contain per-case sources and timings for the recorded comparison. The runner writes fresh reports under `outputs/` so the recorded public examples are not overwritten.


See [direct caller accuracy](caller-accuracy.md) for the 32 selected targets, [review paths](review-paths.md) for ten isolated line-trace scenarios and [edit warnings](edit-warnings.md) for 18 pre-edit previews. The original model sessions are outside this offline suite.

## Check an installed wheel on 12 edits

Use the Click and Packaging clones above and the two extra [transfer study clones](transfer.md#replay-the-recorded-study). Install the project dependencies and build a wheel from the same checkout with `python -m build`. Run the following from the repository root, substituting the wheel filename for other versions.

```sh
python benchmarks/check_interfaces.py --wheel dist/repolens_brain-0.3.0rc2.dev15-py3-none-any.whl
```

The runner installs the wheel in a temporary directory without downloading dependencies. It uses the current interpreter's dependencies and runs the CLI, stdio MCP server and advisory hook in separate processes. The first six edits are the last drafts from the warning arm in [the paired trials](edit-pair-answers.json). The other six are [fixed reference edits](transfer_cases.py). The runner never executes drafts or contacts a model.

For every edit the CLI and MCP must return identical JSON, including coverage information. The hook must emit only the expected advisory text or stay silent. The expected commit IDs come from the task definitions. The source checkout supplies the reference formatter for the hook. The runner checks each pinned clone before and after the comparison.

The [Windows dev3 replay](interfaces-dev3.json) and [dev4 rerun](interfaces-dev4.json) passed all 12 comparisons with the same coverage and commit IDs. All nine risky edits pointed to the expected historical change. Neither refactor nor the docstring edit generated an alert. Seven inspections were complete, four were partial and the docstring edit was skipped. These selected examples check consistency across interfaces. They do not measure accuracy on new repositories.

The [dev5 run](interfaces-dev5.json) repeats the CLI and MCP checks with expanded limits whenever the default response has `can_expand=true`. The Click pager and Humanize conversion previews became complete and kept the expected commits. The other two partial previews involve More Itertools' `iterate`. A Python 2 tuple parameter in a lambda elsewhere in an old module prevents Python 3 from parsing the file. Neither preview suggests that searching further would fix that gap.

In the [dev6 run](interfaces-dev6.json), both `iterate` previews completed after isolating the unrelated function in three historical revisions. The 12 default inspections now include nine complete, two partial and one skipped. The two expandable inspections completed on retry. Commit IDs, inspection counts and the silence of the three controls were unchanged.

The [dev8 wheel](interfaces-dev8.json) and [dev9 wheel](interfaces-dev9.json) reproduced the dev6 results for all 12 edits, including the two deep retries.

## Measure alerts on historical changes

The [first-parent replay](commit-replay.md) samples 40 actual changes from the same four projects, including merged PRs. Each inspection uses the source change as input and queries Git at its first parent. It requires the four local fixture clones and uses no model.

See the [paired timing runs](edit-timings.md) for end-to-end local inspections on those 40 changes and the separate controlled lookup in a file with 1,000 unrelated functions.

## Check a property after a same-file move

The [Packaging case](property-reorder.md) checks getter and setter history independently. Run `python benchmarks/check_property_reorder.py` after preparing the Packaging fixture. The original twelve target commits were still found by both Git and MCP on [dev6](git-history-dev6.json) and [dev7](git-history-dev7.json). These single-repeat runs used the working sources before the corresponding commits and are for correctness only.
