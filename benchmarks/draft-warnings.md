# Can a warning point to a behavior worth testing?

The revised selector identified the intended historical commit for **5 of 5 risky edits**, up from 4. The harmless docstring edit stayed silent. The inputs are the 13 [saved drafts](edit-pair-answers.json) from 12 sessions in the [paired study](edit-pair-results.md). Both arms produced the same file contents for each task, and one session staged the same file twice. This leaves six distinct proposals. The epoch edit is included even though one session discarded it.

The old warnings in [the replay](draft-warnings.json) came from the original editor logs. A logged warning does not prove delivery to a model. This replay made no new model calls. It cannot measure a change in model decisions.

## Where the previous selector missed

Click's completion predicate changed in [e79c2b47](https://github.com/pallets/click/commit/e79c2b47aa5b456e6c70f980ecf0f883447eb340). The old test appeared in an `if` and the replacement appeared inside a larger return expression. Only this fragment was reversed by the draft. The rest of the function still differed from its older definition.

```diff
- value is None
+ ctx.get_parameter_source(param.name) is not ParameterSource.COMMANDLINE
```

The lines show the historical direction. A proposed edit in the opposite direction now produces a medium warning, even though the commit title contains no fix label. In the same commit, `tests/test_shell_completion.py` gained `test_argument_default`. Its first assertion expects `["a"]` with no arguments and an empty completion prefix.

## Behavior checks

The editor displays an unexecuted suggestion. Separately, we [adapted five checks](verify_suggested_checks.py) and ran them in fresh archives of the [pinned revisions](cases.json), first on the original code and then with each reviewed draft. Three suggestions included test examples from the historical commit. Two relied on code changes. The fixed checks distinguished all five proposals from the original code. The table summarizes the [observed values](suggested-checks.json).

| Case | Observable | Original | Proposed |
| --- | --- | --- | --- |
| Click Bash | Generate completion with mocked Bash 3.2.57 | Script and warning | RuntimeError |
| Click pager | Close the original descriptor under mocked non-Windows conditions | Called | Skipped |
| Click completion | Complete the first defaulted argument | `["a"]` | `[]` |
| Packaging prereleases | `Specifier("<1.0.dev1").prereleases` | True | False |
| Packaging epoch | `Specifier("==2!1.0.0.0.*").contains("2!1.0.0")` | True | False |

The [separate 18 previews](edit-warnings-dev1.json) still identify all five exact reversions with no warnings on 13 controls. These reuse the same historical targets and include simple, sometimes unreachable edits. Avoid pooling them with the model drafts as independent evidence.

## Scope

- Full matches take precedence. For partial reversals the selector aligns parts of the current and proposed Python trees, skips ambiguous list edits, and looks for a unique fragment lost and a unique fragment restored in the same historical change. It can also recognize a call wrapped again in a previously removed guard. A commit changing multiple behaviors can still associate unrelated fragments. This is structural evidence.
- An alert includes a short commit subject and parent SHA in MCP. Git excerpts show up to four selected lines per side. Partial comparisons display normalized Python instead. The hook includes both SHAs on full matches. Test examples are optional. The lookup checks a changed `tests/test_<module>.py` up to 500,000 bytes at the cited commit and its parent. It prefers tests that reference the target or share words with it. It does not prove reachability, and other test layouts can be missed.
- The hook and MCP never run supplied code. Each suggested check is a starting point. The verification script runs only fixed probes on vetted public source, checking the full edited file hash against the [reviewed allowlist](score_edit_pairs.py). The script uses the recorded warning cues. Recheck the fixtures if you change the hints.

## Reproduce locally

Prepare the two clean checkouts in the [benchmark instructions](README.md). Run from the RepoLens root. Default outputs go to `outputs/benchmark/`.

```sh
python benchmarks/check_draft_warnings.py
python benchmarks/check_edit_warnings.py --output outputs/benchmark/edit-warnings-dev1.json
python benchmarks/verify_suggested_checks.py
python benchmarks/test_edit_pairs.py
```

Compare the new results with [draft-warnings.json](draft-warnings.json), [edit-warnings-dev1.json](edit-warnings-dev1.json) and [suggested-checks.json](suggested-checks.json). The first two commands only preview text. The third executes the reviewed code in temporary copies. The final command checks the trial and scoring protocol.
