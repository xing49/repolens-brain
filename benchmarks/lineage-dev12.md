# Dev12 Python history across 13 repositories

Dev12 recovered two edited cross-file renames on the ten earlier repositories. All 12 remaining misses there now say `partial`. The three fresh repositories showed **no increase in recovered predecessors**. Three of their eight misses still looked complete.

| Sample | Version | Correct predecessor | Misses marked partial | Misses marked complete | Additions kept separate |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier projects | dev11 | 37/51 | 7 | 7 | 36/36 |
| Earlier projects | dev12 | 39/51 | 12 | 0 | 36/36 |
| Fresh projects | dev11 | 10/18 | 4 | 4 | 9/9 |
| Fresh projects | dev12 | 10/18 | 5 | 3 | 9/9 |

The [paired replay](lineage-dev12.json) compared `9b47e7e` and `e9e902c`. The first 87 baseline records reproduced the [dev11 results](lineage-dev11.json) exactly. A hit requires the expected prior path and qualified name, either in a link or in earlier history reached through Git. All 49 dev12 hits returned an earlier commit. There were 27 exact matches, three Git continuations and 19 inferences requiring review. All 45 additions returned only the addition event with complete coverage. No incorrect links were observed in this selected sample.

## What happened to the seven complete misses

| Git event | Current symbol | dev12 evidence |
| --- | --- | --- |
| [Black f4b644b](https://github.com/psf/black/commit/f4b644b82f64d5aa2b8959277c9eb9ebcb16affe) | `fstring_to_string` | Reached `551ede28` through the changed call in `LineGenerator.visit_fstring` |
| [Starlette 7349c60](https://github.com/encode/starlette/commit/7349c60a813972b902a7be6daa7b9916668201ab) | `collapse_excgroups` | Reached `1a71441e` through the changed context manager in `BaseHTTPMiddleware.__call__` |
| Jinja `be15556` | `_environment_config_check` | Retained comparisons despite changed assertions and annotations |
| Jinja `788d8bc` | `dual_filter` | Similar name and overlapping wrapper implementation |
| Jinja `148a191` | `Undefined.__bool__` | Previous class explicitly assigned the alias to `__nonzero__` |
| Black `2593af2` | `_path_is_ignored` | Retained calls despite new parameters and path construction |
| Starlette `e99738b` | `_lookup_exception_handler` | Method became a module function and gained a mapping parameter |

The first two links are marked `inferred_move_rename`. Their older changes stay inferred and cannot trigger rollback warnings. The other five stop at the addition event with partial coverage. A constant return alone is insufficient even for that warning.

One other coverage status changed in the regression set. Werkzeug's `_to_str` still reaches `_to_unicode` at `9777c082`. The deeper walk now warns of a possible predecessor there. Its parent contains `to_unicode` in `_compat.py`. This older boundary is outside the scored transition.

## How caller evidence is checked

The new link applies to module-level functions with matching signatures and decorators. The executable body comparison requires at least 18 tokens, 75% token similarity and two shared local syntax fragments. A retained caller in the old file must be identical after replacing just the callee name. A new absolute import must identify the destination. Multiple plausible sources or destinations prevent the link. The [implementation](../repolens_brain/core/function_lineage.py) uses syntax only. Dynamic imports, runtime rebinding and equivalent behavior cannot be established statically.

The [caller experiment](lineage-callers-dev12.json) repeated the two real transitions using temporary Git clones. Each original linked. Changing the import, adding a call argument, rebinding the imported name or copying the destination to a second file stopped the link. All eight synthetic variants stayed partial. They test the evidence requirements and are excluded from the 114 real events.

## Independent check

We inspected native Git patches before scoring either version. We searched non-merge source changes with added or deleted Python declarations, checked the first parent and selected six transitions and three additions per project. The [27 cases](lineage-heldout-dev12.json) cover 27 distinct commits, including ten same-file renames, five moves and three moves with name or scope changes. The implementation was frozen at `e9e902c` and the answers at `a48b5e1`. The fixture checker follows module-level conditional branches to locate two Trio definitions without executing them. The selected cases cannot establish population accuracy.

| Project | Hits in each version | dev12 partial misses | dev12 complete misses | Additions kept separate |
| --- | ---: | ---: | ---: | ---: |
| AnyIO | 3/6 | 3 | 0 | 3/3 |
| Pluggy | 4/6 | 1 | 1 | 3/3 |
| Trio | 3/6 | 1 | 2 | 3/3 |

AnyIO's `convert_ipv6_sockaddr` at `a740ebe` changed from complete to partial after a move, rename and rewrite. The four other partial misses were AnyIO's `CancelScope._restart_cancellation_in_parent` and `claim_worker_thread`, Pluggy's `PluginManager.add_hookspecs` and Trio's `run_sync_in_thread`. Pluggy's `_raise_wrapfail` provided a fresh successful example of the dev11 annotation rule. No fresh transition was recovered by the new caller rule.

Three misses still require manual inspection.

- [Pluggy 163ff50](https://github.com/pytest-dev/pluggy/commit/163ff505cd8c69810d287708b6e248bab3249993) moved `get_hookimpl` between classes. The old receiver resolved the hook by name and the new receiver already is the hook.
- [Trio c16003f0](https://github.com/python-trio/trio/commit/c16003f08285d0b5b3b5b16d5bdc4f00b1e3cd52) moved `SignalReceiver._pending_signal_count` to the module as `get_pending_signal_count`. The receiver became a parameter and gained a type check.
- [Trio 55964ad8](https://github.com/python-trio/trio/commit/55964ad8687405e9bb31f5057cc5d639233def11) renamed a short generator to `_real_async_yield`, changed annotations and retained the old name through a cast.

The first two cases suggest testing whether the receiver of an attribute access became an explicit argument or a different class instance. A coverage warning would be appropriate while more than one old definition remains plausible.

## Verification and reproduction

All 411 tests passed on Windows with Python 3.12.4. The host emitted a Requests dependency warning. The wheel and source archive passed strict checks. An isolated install passed dependency checks and the Click demo. The installed CLI and stdio MCP server returned [identical review packets for all 114 events](lineage-interfaces-dev12.json), including inference evidence. Both the [default](commit-replay-dev12.json) and [deep](commit-replay-dev12-deep.json) 40-edit replays matched dev11 case by case, as did the [12 preview checks](interfaces-dev12.json). [Git and MCP](git-history-dev12.json) each located all 12 reference commits. The single timing repeat was for correctness only.

Use a full RepoLens checkout with both pinned revisions, project dependencies, pytest and build. Prepare the ten clones in the [dev11 setup](lineage-dev11.md#reproduce) including its linked prerequisites. Then run these commands from the project root at dev12.

```sh
git clone --branch 4.8.0 --single-branch https://github.com/agronholm/anyio.git outputs/benchmark/repos/anyio
git clone --branch 1.5.0 --single-branch https://github.com/pytest-dev/pluggy.git outputs/benchmark/repos/pluggy
git clone --branch v0.28.0 --single-branch https://github.com/python-trio/trio.git outputs/benchmark/repos/trio
python benchmarks/check_lineage.py --dev12
python benchmarks/check_lineage_callers.py
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev12 --wheel dist/repolens_brain-0.3.0rc2.dev12-py3-none-any.whl
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py -q
```

The [source comparison](check_lineage.py) requests up to 20 changes from archived versions. The [caller check](check_lineage_callers.py) runs the current checkout against Black and Starlette. The [installed interface check](check_lineage_interfaces.py) uses a five-change limit and a minimal graph of known symbols, isolating history from symbol discovery. Results go under `outputs/benchmark/`. Compare case records when rebuilding since wheel hashes can vary. The [other checks](README.md#check-an-installed-wheel-on-12-edits) require separate fixture clones.
