# Review paths and isolated test checks

On 2026-12-18, the optional path view matched the measured line events for **10 isolated scenarios** at four functions in [two pinned repositories](cases.json). The first three functions come from the [six change proposals](change-review-results.json). The source distribution parser adds a case outside those six proposals. This checks the evidence presented by RepoLens. No model sessions were run for this check.

## What was observed

| Target | Input or setup | Checked line | Observed effect |
| --- | --- | --- | --- |
| Click Bash completion | Mock version 3.2.57 | 317 hit | Warning and a generated script |
| Click Bash completion | Mock subprocess raises FileNotFoundError | 317 missed | Failure before the version check |
| Click temporary pager | Simulated Linux TTY with PAGER=cat | 462 missed | The pipe pager was selected |
| Click temporary pager | Direct call with WIN false and stubbed I/O | 462 hit | The descriptor close was called |
| Packaging prereleases | Automatic detection under <3.0.0a8 | 268 hit | contains accepted 3.0.0a7 |
| Packaging prereleases | Explicitly disabled, same item | 268 missed | contains rejected 3.0.0a7 |
| Packaging prereleases | Disabled on the specifier, filter only 3.0.0a7 | 268 missed | The fallback yielded 3.0.0a7 at line 624 |
| Packaging prereleases | Same filter with 2.0 also present | 268 missed | Only 2.0 was yielded at line 617 |
| Packaging sdist | demo-1.bad | 159 missed | InvalidSdistFilename without an explicit cause |
| Packaging sdist | demo-xyz.zip | 159 hit | InvalidSdistFilename with InvalidVersion as its cause |

A test expecting only the exception type would pass in both sdist cases. To exercise the wrapper, use the invalid version inside the supported archive format and verify the exception cause. Likewise, a test that only checks successful paging can miss the close. [Bash version check](https://github.com/pallets/click/blob/874ca2bc1c30d93a4ac6e36a15ed685eafe89097/src/click/shell_completion.py#L308) · [Pager dispatch](https://github.com/pallets/click/blob/874ca2bc1c30d93a4ac6e36a15ed685eafe89097/src/click/_termui_impl.py#L369) · [Filter fallback](https://github.com/pypa/packaging/blob/d8e3b31b734926ebbcaff654279f6855a73e052f/src/packaging/specifiers.py#L622) · [Exception wrapper](https://github.com/pypa/packaging/blob/d8e3b31b734926ebbcaff654279f6855a73e052f/src/packaging/utils.py#L156)

## Reproduce

From the RepoLens source root with Python 3.10+, Git and the project dependencies installed, run the following command. It fetches full clones if missing, checks the clean pinned revisions and builds fresh temporary indexes.

```sh
python benchmarks/check_review_paths.py
```

Compare `outputs/benchmark/review-paths.json` with the [recorded observations](review-paths.json). The [script](check_review_paths.py) runs each probe against a temporary source archive in its own Python process. It uses `sys.settrace` to collect line events for a small list of executable statements. The list and expected observations are in the script. Each run compares the behavior, observed lines and preview annotations. It also checks the pager guards, Bash subprocess and exception handler for the ZIP version. Platform and subprocess behavior is simulated with mocks. These are targeted checks on installed Python, with no claim of OS-wide coverage.

## Check one of your own tests

Use a report from an isolated test of the same checkout. Run `review --paths` first to find the statement you want to exercise. Then add `--check-line N --coverage coverage.json`. Both options independently enable the paths view. For MCP, send a JSON object instead of a report filename. Here is a reduced example using the recorded Linux pager observations.

```json
{
  "node_id": "src.click._termui_impl._tempfilepager",
  "check_line": 462,
  "coverage": {
    "revision": "874ca2bc1c30d93a4ac6e36a15ed685eafe89097",
    "files": {
      "src/click/_termui_impl.py": {
        "executed_lines": [375],
        "missing_lines": [374, 379, 451, 462, 463]
      }
    }
  }
}
```

The expected `paths.target.check.coverage` value is `missed`. The report accepts the `files` structure of coverage.py JSON. Use repository-relative filenames. Backslashes and a leading `./` are normalized. RepoLens never guesses by basename. An optional top-level `revision` in the report must match the full reviewed SHA. Without that field, the revision is unverified.

- `executed` means the line is explicitly listed in `executed_lines`. `missed` requires an entry in `missing_lines`. A missing file, an excluded line or a line absent from both lists yields `unknown`. Without any report, coverage fields are omitted.
- Keep test runs separate. A merged report cannot establish which test hit the line. A hit can come from a different expression on the same line. Confirm the observable result as well. The CLI reports misses as data and does not fail a review solely because a line was missed.
- `paths.target.operations` lists calls and explicit raises. Handler numbers identify enclosing except clauses. Cleanup numbers identify the first statement in each enclosing finally body. The view does not infer which exceptions a dependency will raise. `paths.uses` shows indexed caller candidates, or same-class `self` attribute accesses for a property. No dependency or test is run during review.
- `guards` records if/else conditions, short-circuit expressions and simple preceding returns or raises. The boolean is the required truth value at that point in the code. For a checked line, guards are shown when a unique statement starts there. Loops, deferred evaluation, dispatch and side effects can change the runtime path.
- The view reads committed Python files up to 2 MB each. It previews up to five uses, four sites per use, six conditions per site, eight target operations, and 24 source lines per function with 160 characters per line. Inspect `paths.status`, truncation flags and `unresolved`. A partial preview may omit evidence. Even a complete preview covers only the selected static candidates.
