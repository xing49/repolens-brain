# Reproduce the offline evidence checks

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
