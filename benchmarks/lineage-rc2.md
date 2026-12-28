# RepoLens Brain 0.3.0rc2 history replay

**All eight known misses previously labelled complete now report partial coverage.** Two Tornado renames also returned the correct predecessor. Six still need a parent diff. A complete walk elsewhere means the configured rules reached their stopping point. It can still miss an unfamiliar rewrite.

| Pinned comparison | dev15 | 0.3.0rc2 |
| --- | ---: | ---: |
| Correct predecessor | 73/114 | 75/114 |
| Miss with complete coverage | 8 | 0 |
| Miss with partial coverage | 33 | 39 |
| Additions kept separate | 63/63 | 63/63 |
| Wrong predecessor | 0 | 0 |

The replay uses the same 177 labelled events from 20 projects. We used the misses during development. Treat these as regression results. All 73 previous hits retained their expected predecessor and earlier revision. The controls kept the same coverage labels, including one partial result. The benchmark reuses the frozen dev15 records at `692a5d9` and reads candidate code from `9931dea` via Git archive. The check compares each repository, event and qualified name. It rejects complete misses, lost links, lost earlier commits, changed receiver parent evidence and bad controls. [Paired evidence](lineage-rc2.json) · [Previous comparison](lineage-dev15.md)

## The eight original boundaries

Every entry in this table was a complete miss in dev15. Both new links are tentative and retain partial status. Look up the event in the pinned project to inspect the diff with `git diff <event>^ <event> -- '*.py'`.

| Repo | Event | Query | rc2 | Evidence or reason to stop |
| --- | --- | --- | --- | --- |
| virtualenv | `63e80ff9c` | `CPythonmacOsFramework.desired_mach_o_image_path` | Unresolved | hook changed from class method to abstract instance method |
| poetry | `2234d714b` | `Config.installer_max_workers` | Unresolved | static helper became a property on another class |
| poetry | `cf213245d` | `Solver._progress` | Unresolved | context manager moved and receiver access changed |
| wheel | `59976ab29` | `bdist_wheel.license_paths` | Unresolved | method became a property with expanded lookup logic |
| tornado | `55c440d6e` | `HTTPClientError.__init__` | Linked | class changed, with a compatibility alias |
| tornado | `1d8c0617d` | `_ApplicationRouter.process_rule` | Linked | class changed, with consistent super and constructor calls |
| tornado | `2a157f414` | `WebSocketProtocol13.periodic_ping` | Unresolved | heartbeat moved between classes with body edits |
| astroid | `eb711d20a` | `UninferableBase.__getattribute__` | Unresolved | class header changed alongside a singleton binding |

For the Tornado cases the class header, members and explicit class references agree. One rename also preserves the old name as an alias. The comparison only normalizes the owner in direct constructor calls or the first argument of `super(Owner, self)`. It rejects ambiguous candidates, shadowed names and stale references. [Class implementation](../repolens_brain/core/class_lineage.py)

For the six uncertain cases the walk stops at the addition. Scope, decorators, caller changes and substantial shared statements can justify a warning. Those clues alone never produce an inferred link. One earlier Starlette hit also became partial at an older boundary. [Method boundary checks](../repolens_brain/core/function_lineage.py) · [Positive and negative tests](../tests/test_lineage.py)

## Reproduction

On Windows with Python 3.12 the 551 local tests passed. The wheel built from the source archive passed strict metadata checks and an isolated installation with the Click walkthrough. The TypeScript extension compiled in a clean copy. Confirm the hosted Linux and Windows jobs on the revision you intend to tag. [Build hashes and local checks](rc2-validation.json)

Prepare the 20 pinned repositories and a full RepoLens checkout with the candidate commit. Use the [dev15 setup](lineage-dev15.md#reproduce) and its earlier setup links. The source runner writes the paired JSON to `outputs/benchmark/lineage-rc2.json`. The installed runner compares the wheel with the checked-in archive. For working copies, `--fixed --rc2` needs only the three dev14 clones. The second command checks the five method conversions already recovered in dev15 against actual parent locations.

```sh
python benchmarks/check_lineage.py --fixed --rc2
python benchmarks/check_conversion_parents.py
python benchmarks/check_lineage.py --rc2
python -m build --outdir dist/candidate
python benchmarks/check_lineage_interfaces.py --rc2 --wheel dist/candidate/repolens_brain-0.3.0rc2-py3-none-any.whl
python benchmarks/check_lineage_interfaces.py --rc2 --classes --wheel dist/candidate/repolens_brain-0.3.0rc2-py3-none-any.whl
python -m pytest tests benchmarks/test_fixed_lineage.py benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py -q
```

The fixed three-project method set went from 9/21 to 11/21 hits, preserving all six additions. The enclosing class replay recovered 6 of 11 definitions, including the two development examples. All five class misses are partial. Nine class queries reuse events from the fixed comparison. [Class evidence](lineage-classes-rc2.json)

The installed runner checks real Git objects and known symbols. All 177 CLI and MCP review responses matched. Both interfaces carried the same path, name, evidence and coverage warning for the new links. The 12 edit previews cover the installed hook as well. [Installed review](lineage-interfaces-rc2.json) · [Preview results](interfaces-rc2.json) · [Candidate checklist](../docs/RELEASE-0.3.0rc2.md)
