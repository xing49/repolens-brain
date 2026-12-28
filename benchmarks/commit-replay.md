# Advisory alerts on 40 integrated Python edits

Using the same four pinned projects, how often did a real source edit prompt a warning? These changes were chosen by history order and syntax before running the selector. They have no independent regression labels. An integrated change can contain a regression, and a useful historical warning can occur on a correct change.

## Sample and replay

Walk back from each pinned revision on the first-parent chain. Include merged PRs and compare each integration with its first parent. An initial attempt excluding merges stopped during sampling because Humanize had just eight non-merge entries under its source directory. No alerts had been inspected. The revised rule applies to every project.

Take the first ten eligible commits for each project. Look under `src/<project>/` or `more_itertools/`. Consider modified regular Python files at the same path, with word characters in package and module names. Choose the first path in alphabetical order with a changed AST for an existing unambiguous function or accessor. This includes docstring edits. Added or deleted functions alone do not qualify. A multi-file commit contributes one file, and a file can contain several changed functions.

For each sample, set HEAD in a disposable local clone to the first parent, write only the new file there and invoke the same HEAD comparison as `check-edit`. Verify each cited commit is an ancestor of that parent. No project code runs. Original repositories are checked for clean state and pinned revisions before and after the run.

## Baseline

The [dev3 run](commit-replay-dev3.json) on Windows with Python 3.12.4 examined 48 functions. It raised six alerts across four file edits. Three of the six came from Click's [typing update](https://github.com/pallets/click/commit/449d38f517845f39b0ffd4df64f90403933b0e0e). Two high-risk alerts and one partial reversal pointed to an earlier decorator typing change. All three functions replaced a return type alias with an explicit callable annotation while leaving their bodies intact.

| Project | Merges | Complete | Partial | Skipped | Alerted edits |
| --- | ---: | ---: | ---: | ---: | ---: |
| Click | 9 | 6 | 4 | 0 | 2 |
| Packaging | 0 | 7 | 3 | 0 | 2 |
| Humanize | 10 | 3 | 6 | 1 | 0 |
| More Itertools | 7 | 8 | 2 | 0 | 0 |
| Total | 26 | 24 | 15 | 1 | 4 |

The other three alerts all pointed to a statement touched by a likely fix.

- Click [changed how the option class is passed](https://github.com/pallets/click/commit/d3530d7fe6141fccb532d1ac211f1c13af6d063b). An earlier fix addressed repeated use of a custom option class. The new code no longer pops the class from the shared attributes.
- Packaging [added iOS tags](https://github.com/pypa/packaging/commit/eefade3de224a64117e14ddd91e5ab05289c6975). The macOS function changed an annotation and a cast's type argument. This appears to be a weak lead about macOS SDK handling.
- Packaging [refactored version normalization](https://github.com/pypa/packaging/commit/680c31aa25d24f71f897717f84e3dac434a8c063). The history suggests checking that the option to keep trailing zeros still works through the new dispatch.

## After adjusting the ranking

The [dev4 replay](commit-replay-dev4.json) uses the same 40 integrations. Every sampled path, parent, checked count and coverage status matched the baseline. Only Click's typing change had a different set of warnings.

| Default output | dev3 | dev4 |
| --- | ---: | ---: |
| File edits with at least one alert | 4/40 | 3/40 |
| High-risk alerts | 2 | 0 |
| Medium-risk alerts | 4 | 3 |
| Functions inspected | 48 | 48 |

For an undecorated function, replacing a simple return hint alone now produces a low-risk lead when no likely fix matches. Use `--include-related` to see it. Decorators, calls inside a hint, edits to the body and reversals of a matching fix retain the original ranking. This is a review priority decision. Python code may evaluate, inspect or depend on annotations.

The same examples motivated and tested this change. The sample cannot establish a false-positive rate or recall. Fifteen inspections had incomplete coverage and one was skipped. The weaker iOS cast lead is still visible. A cast is a function call, so the simple return annotation rule leaves it alone.

## Expanding the search in dev5

We ran all 40 changes twice on the same pins and first parents. The [default run](commit-replay-dev5.json) retained dev4's findings, coverage and function counts. The [expanded run](commit-replay-dev5-deep.json) raised the per-file inspection limit from three to 12 functions and the per-function history limit from 12 to 50 changes.

| Inspection | Default | Expanded |
| --- | ---: | ---: |
| Complete file checks | 24 | 33 |
| Partial file checks | 15 | 6 |
| Skipped file checks | 1 | 1 |
| Functions checked | 48 | 52 |
| File edits with at least one alert | 3 | 3 |
| Individual alerts | 3 | 4 |

Of ten default checks with `can_expand=true`, nine became complete. The tenth still had a missing definition. All 30 remaining checks gave identical results. The extra alert was on Click's `option` function. The default inspection had already reported the same [historical change](https://github.com/pallets/click/commit/a17b544788256d59baae0352a90bdb9af2b8ed34) inside its nested `decorator` function. Count this as one affected edit.

Of the six remaining partial checks, four involve added or renamed definitions, one has a missing counterpart, and one involves Python 2 syntax in a historical module. The skipped edit had no comparable change in function logic. A complete check means the configured history walk finished for the selected definitions. It gives no guarantee about runtime behavior.

## Isolating unrelated syntax and grouping alerts in dev6

The [default](commit-replay-dev6.json) and [deep](commit-replay-dev6-deep.json) runs kept every sampled path, commit, parent and checked count. Only two file edits changed results.

| Mode | Complete | Partial | Skipped | Alerted edits | Individual alerts |
| --- | ---: | ---: | ---: | ---: | ---: |
| dev5 default | 24 | 15 | 1 | 3 | 3 |
| dev6 default | 25 | 14 | 1 | 3 | 3 |
| dev5 deep | 33 | 6 | 1 | 3 | 4 |
| dev6 deep | 34 | 5 | 1 | 3 | 3 |

- More Itertools changed `ilen` at `8256ce36`. An unrelated Python 2 tuple lambda in `collate` blocked parsing in four historical revisions. Tree-sitter identified the unrelated top-level function. Python parsed the remaining source, preserving the target's line numbers. The preview records the count in `isolated_revisions`. Unresolved syntax inside the target and ambiguous targets remain incomplete.
- Click changed `option` at `d3530d7f`. In deep mode, `option.decorator` and its enclosing function cited the same fix. The two alerts shared the same changed lines and test evidence. The nested alert now includes the enclosing function and its historical line 156. Independent edits, other scopes and truncated patches remain separate.

The five remaining partial deep checks involve new, renamed or missing counterparts. Coverage measures how much history could be checked. Correctness of an integrated change still requires behavioral evidence. See [query timings](edit-timings.md) for the cost of these inspections.

## Following edited moves in dev8

The dev8 [default run](commit-replay-dev8.json) kept 25 complete, 14 partial and one skipped. The [deep run](commit-replay-dev8-deep.json) returned 33 complete, six partial and one skipped. All 40 sampled commits and all alert records matched dev6 in both modes. Three edits each raised one alert.

The deep check for Click's `Option.__init__` at `c77966e0` now reports partial coverage. The walk reached a possible edited move at `0ed40c88`. Earlier history along that link requires manual review and is excluded from warnings. The already partial `open_stream` case at `af1e8d44` also reports an ambiguous definition. See the [independent lineage comparison](lineage-results.md) for the new matching rules and their limits.

## Uncertain history and docstring changes in dev9

All 40 edits retained the dev8 alert records in both modes. Three edits each raised one alert. The [default run](commit-replay-dev9.json) had 23 complete, 16 partial and one skipped. The [deep run](commit-replay-dev9-deep.json) had 30 complete, nine partial and one skipped.

Two More Itertools edits now report partial coverage in both modes. At `a2f4c88`, `cyclic_permutations` became `circular_shifts` and its examples changed. In deep mode, one Humanize edit also became partial. At `b80c81e`, `digestable` became `fractional` with revised documentation. Native Git patches confirm both earlier names. These observations come from the existing replay and are excluded from the [30-event comparison](lineage-dev9.md).

The already partial Packaging check at `eefade3d` now reports unresolved boundaries for two functions. At `41b0ad53`, several private functions disappeared as the public tags API changed. The coverage warning alone does not establish any particular link.

## Reproduce

Prepare all four full clones as described in the [benchmark guide](README.md). Run the commands from the repository root at `f27b353` for the baseline or on the dev4 checkout for the updated ranking. The [runner](replay_commits.py) writes `outputs/benchmark/commit-replay.json`. Python may emit syntax warnings while parsing old revisions.

```sh
python benchmarks/test_replay_commits.py
python benchmarks/replay_commits.py
```

On dev5, also run `python benchmarks/replay_commits.py --deep`. This writes `outputs/benchmark/commit-replay-deep.json` without replacing the default report. Both modes read only local clones. Use `repolens-brain check-edit path/to/file.py --deep` for an individual working file.
