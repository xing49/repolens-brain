# Local pre-edit warnings on Click and Packaging

The same 18 in-memory Python edits were passed through the default warning selector in [the baseline](edit-warnings-before.json) and [the revised implementation](edit-warnings-after.json). The fixtures use full histories at the [pinned revisions](cases.json).

The [paired editing study](edit-pair-results.md) checks what happened when a model authored the replacements and decided whether to apply them.

| Check | Before | After |
| --- | ---: | ---: |
| Logic restorations identifying the intended commit with parent evidence | 3/5 | 5/5 |
| Docstring-only restoration producing a warning | 1/1 | 0/1 |
| Trailing `pass` producing a warning | 5/6 | 0/6 |
| Unrelated local assignment producing a warning | 5/6 | 0/6 |

In Click's `_tempfilepager`, the previous warning pointed to `9f620f72`. The revised warning identifies `e892389f`, which made descriptor cleanup unconditional. The incomplete-argument change at `e79c2b47` previously produced no warning. Neither title was classified as a fix. Both proposed definitions match their respective parent definitions, so the new warnings describe restored logic and leave the rationale open.

## How to reproduce

Prepare the two clean full-history repositories using the [benchmark setup](README.md). From this checkout, run the same script against a separate baseline checkout and the current source. The default output stays under `outputs/`.

```sh
git clone --no-hardlinks . outputs/benchmark/baseline
git -C outputs/benchmark/baseline checkout --detach 02f9db7
python benchmarks/check_edit_warnings.py --source outputs/benchmark/baseline --output outputs/benchmark/before.json
python benchmarks/check_edit_warnings.py --output outputs/benchmark/after.json
```

For each of the [six selected changes](change-review-results.json), the runner replaces only the target definition with its version from the first parent. Five are executable changes and one is a docstring correction. It also appends `pass` and an unrelated assignment separately to each original definition. The runner compiles each preview, sends a simulated `Write` event to the local selector, then records its evidence. The expected commit is used to make and score the proposal. The hook receives only the path, working directory and proposed text.

To verify the labels independently, run `python benchmarks/review_regressions.py`. This executes the [behavioral probes](review_regressions.py) on the original commits and their first parents in temporary directories. The [recorded observations](change-review-regressions.json) include a change from leaving a descriptor open to closing it on a simulated non-Windows system. The docstring correction preserved the string value `1.0a5` on both sides.

These are selected regression fixtures. Some appended statements are unreachable. They test exact reversions and simple noise, with no independent estimate of everyday precision, behavior under partial rewrites or model-assisted review quality. Medium-risk matching uses statement counts and can confuse repeated statements in different branches. The hook can also miss renamed functions, incomplete history, and changes beyond its search limit. Use the cited diff and a focused test to decide if a warning matters.
