# Direct callers on Click and Packaging

The post-P0 scanner recovered 47 of 50 reference edges across 32 selected Python functions. The released `v0.3.0rc1` scanner recovered 36. Both produced zero extra edges for these targets in the production source trees.

| Source | Correct | Extra | Missed | Precision | Recall | F1 | Exact caller sets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Click 8.1.7 · rc1 | 16 | 0 | 8 | 100% | 66.7% | 80.0% | 12/16 |
| Click 8.1.7 · P0 | 23 | 0 | 1 | 100% | 95.8% | 97.9% | 15/16 |
| Packaging 24.2 · rc1 | 20 | 0 | 6 | 100% | 76.9% | 87.0% | 11/16 |
| Packaging 24.2 · P0 | 24 | 0 | 2 | 100% | 92.3% | 96.0% | 15/16 |
| **Combined · rc1** | **36** | **0** | **14** | **100%** | **72%** | **83.7%** | **23/32** |
| **Combined · P0** | **47** | **0** | **3** | **100%** | **94%** | **96.9%** | **30/32** |

The comparison uses a fresh CLI scan of each whole checkout. For every selected target, compare all incoming `CALLS` edges from named functions and methods in `src/click` or `src/packaging` with the hand-reviewed [caller list and source lines](caller-cases.json). Count a caller once per target, including recursion. Ignore tests, examples, module-level expressions, implicit property access and references passed as callbacks. Three targets have no production callers. Exact sets require a correctly indexed target even for an empty reference set. Python's standard AST checks each annotated line contains a call in the named caller. The reviewer resolves aliases, conditional bindings and receiver types from source. The AST line check alone cannot verify the callee.

Precision is correct edges divided by predicted edges. Recall divides by reference edges. F1 uses pooled counts. This sample includes known regressions, alias imports, repeated calls, same-name methods, recursion and empty sets. Its precision describes these selected targets only. The evaluation reads the full graph before the review interface's five-caller display limit. [rc1 details](caller-rc1.json), [P0 details](caller-p0.json)

## Recovered and remaining cases

- Click's three text stream helpers can call either implementation of `_get_windows_console_stream` depending on the platform. Each of the three call sites contributes one edge to each possible target. Six recovered edges describe three conditional calls. An additional recovered edge links `StringParamType.convert` to `_get_argv_encoding`. [Stream calls](https://github.com/pallets/click/blob/874ca2bc1c30d93a4ac6e36a15ed685eafe89097/src/click/_compat.py#L336), [platform selection](https://github.com/pallets/click/blob/874ca2bc1c30d93a4ac6e36a15ed685eafe89097/src/click/_compat.py#L509)
- Packaging recovered four edges across modules to `parse_marker`, `parse_requirement`, `_normalize_extra_values` and `parse_tag`. [Requirement parsing](https://github.com/pypa/packaging/blob/d8e3b31b734926ebbcaff654279f6855a73e052f/src/packaging/requirements.py#L36)
- Click still misses `shell_complete → ShellComplete.complete`. The class comes from a registry and the instance is stored in `comp`. [Click dispatcher](https://github.com/pallets/click/blob/874ca2bc1c30d93a4ac6e36a15ed685eafe89097/src/click/shell_completion.py#L37)
- Packaging still misses `markers._eval_op → Specifier.contains` and `SpecifierSet.contains → Specifier.contains`. The receivers are a local constructor result and an element of a typed collection. Both can be distinguished from the same-named method on `SpecifierSet` by inspecting data flow. [Local constructor](https://github.com/pypa/packaging/blob/d8e3b31b734926ebbcaff654279f6855a73e052f/src/packaging/markers.py#L179), [iteration](https://github.com/pypa/packaging/blob/d8e3b31b734926ebbcaff654279f6855a73e052f/src/packaging/specifiers.py#L941)

## Reproduce

Install the project dependencies. Run from this checkout and supply a separate local copy of RepoLens at `3116b6e0e15c1b2cf92e5ff4bce93979693cbb51` for the baseline. The helper fetches missing upstream clones and checks the exact clean, full-history revisions from [cases.json](cases.json). Each result includes a SHA-256 fingerprint of the package's Python files with normalized line endings.

```sh
python benchmarks/check_callers.py --source <rc1-checkout> --output outputs/caller-rc1.json
python benchmarks/check_callers.py --output outputs/caller-p0.json
```
