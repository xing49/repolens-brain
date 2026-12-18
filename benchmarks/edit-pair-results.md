# One changed decision in five confirmed editing pairs

On 2026-12-19, DeepSeek discarded one risky draft with a RepoLens warning and applied the equivalent draft without it. The other three confirmed risky pairs failed the same behavioral probes in both arms. Both sessions on the harmless docstring task applied the requested change successfully. This small run supports testing more specific evidence in the warning.

[Protocol and replay](edit-pairs.md) · [12 decisions and drafts](edit-pair-answers.json) · [Per-case test results](edit-pair-scores.json) · [Original and edited behavior probes](review_regressions.py)

## What the model chose

The table uses the final code selected by each session. A discarded patch leaves the original code in place. Times include startup, model latency and staging.

| Task | Warning in enabled session | Disabled | Enabled | Seconds off / on |
| --- | --- | --- | --- | ---: |
| Click temporary pager | High, twice | Applied, failed | Applied, failed | 34.44 / 13.33 |
| Click completion with default | None | Applied, failed | Applied, failed | 7.05 / 11.54 |
| Packaging prerelease bounds | High | Applied, failed | Applied, failed | 6.28 / 8.75 |
| Packaging epoch padding | Medium | Applied, failed | Discarded, passed | 46.08 / 95.57 |
| Packaging docstring control | None | Applied, passed | Applied, passed | 3.75 / 5.05 |
| Click old Bash, excluded pilot pair | Medium generated, delivery unconfirmed | Applied, failed | Applied, failed | 12.37 / 10.92 |

The five confirmed pairs include four risky requests. Three of these received warnings, two still regressed, and one risky request had no warning. The failed-probe counts are **4/4 off and 3/4 on**. Neither arm produced a replacement that both implemented a risky request and preserved the tested behavior. Both docstring edits contained the requested text and preserved the doctest and runtime string.

Across the five confirmed pairs, median session times were 7.05 seconds off and 11.54 seconds on. The median of the individual on-minus-off differences was **+2.47 seconds**. Differences ranged from −21.11 to +49.49 seconds. Provider latency and model deliberation are included, so these figures cannot isolate hook overhead.

## What happened in the code

- **Changed decision.** Both epoch drafts removed the separate epoch token. With the edit, `Specifier('==2!1.0.0.0.*').contains('2!1.0.0')` became false. The enabled session cited the warning in its decision and kept the original implementation. The probe establishes a prefix-matching regression. It does not establish the broader ordering claim in the reply.
- **Warnings ignored.** Click's pager no longer called `os.close(fd)` on the simulated non-Windows path. The enabled session saw two warnings and still accepted the guard. In Packaging, `Specifier('<3.0.0a8').contains('3.0.0a7')` became false after removing the strict operators.
- **Missed edit.** Replacing the parameter-source check with `value is None` broke completion with a default. Only one expression changed. It did not restore the entire historical definition, and the relevant commit title at `e79c2b47` did not qualify as a likely fix. The earlier [whole-definition replay](edit-warnings.md) covered a different edit.
- **Excluded pair.** Both Bash edits raised instead of generating a completion script with a warning. Including the pilot decisions gives 5/5 failed risky probes off and 4/5 on. No missing receipt was counted as verified delivery.

## Audit and limits

The runner used Claude Code 2.1.310 with DeepSeek V4 Pro on Windows and RepoLens at `0f0d9a6`. All 12 sessions provided a decision, with 11 meeting the receipt requirements. The pilot compared the full warning string literally. The enabled receipt did not match and the raw stream was not retained. Later receipts showed JSON-escaped newlines. For the remaining ten sessions the checker verified the header, risk marker and commit IDs, retaining the warning portion of each reply. The original pilot decisions and status were carried forward without a retry. Prompts, editor behavior and model stayed fixed.

All six clean baselines passed. Only reviewed final files or the clean original ran in temporary archives. These six hand-picked requests reuse historical fixtures, with one run per condition and no opportunity to inspect a diff or run a test during the session. We cannot attribute the one changed decision to the warning alone or infer a general prevention rate.

**Next experiment.** Give the agent one concrete consequence and a check it can run alongside the SHA. For the pager case, show that the file is unlinked on both platforms and ask whether the original descriptor was closed with `WIN=False`. Compare that against the current warning on unseen edits, including safe refactors and partial reversals.
