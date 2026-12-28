# Python function history on ten repositories

Dev11 recovered one more predecessor on the existing cases. On four new projects **both versions recovered 13 of 24**. Dev11 marked one additional missed transition as partial there. A complete walk still missed seven real predecessors.

| Sample | Version | Correct predecessor | Misses marked partial | Misses marked complete | New definitions kept separate |
| --- | --- | ---: | ---: | ---: | ---: |
| Six earlier projects | dev10 | 23/27 | 2 | 2 | 24/24 |
| Six earlier projects | dev11 | 24/27 | 3 | 0 | 24/24 |
| Four fresh projects | dev10 | 13/24 | 3 | 8 | 12/12 |
| Four fresh projects | dev11 | 13/24 | 4 | 7 | 12/12 |

The [paired replay](lineage-dev11.json) compares `713cfaf` with `9b47e7e`. The first 51 baseline records match [dev10](lineage-dev10.json) exactly. A hit requires the expected old path and qualified name via an explicit link or Git history continuing into an earlier revision. All 37 dev11 hits returned an earlier commit. They include 18 exact links, three Git continuations and 16 inferences that require review. Each addition returned just its own event. Neither version linked an incorrect predecessor in this sample.

## Where the changes helped

- In pytest [1188ea2](https://github.com/pytest-dev/pytest/commit/1188ea2608b8d52891e6d2b68024b075535ba2c7), `show_fixtures_per_test` moved with changed signature annotations. Dev11 reaches `7eea1681` in `src/_pytest/python.py`. The unique match preserves the qualified name, property role, defaults, decorators, docstring and executable syntax. The history stays partial because annotations can matter at runtime. The inferred rows cannot trigger a rollback warning.
- In pytest `41ca4dd` and `6dd8ad6`, the renamed methods `BaseReport._get_verbose_word_with_markup` and `MarkMatcher.from_markers` also changed parameters. A surviving assignment now signals a possible predecessor. Both stop with partial coverage. The same rule helped Black at `fb5e5d2`. None of these three status changes counts as a recovered predecessor.
- The third remaining regression miss is urllib3's `_wrap_proxy_error` at `111e609`. It stayed partial.

## Independent sample

The [new cases](lineage-heldout-dev11.json) were frozen at `aa28de6` after the implementation was fixed and before running the comparison. Native Git history and first-parent diffs supplied the labels. We selected six transitions and three additions per project, covering 12 renames, eight moves and four moves with name or scope changes. Three Jinja cases share a commit, so 36 cases represent 34 commits. These selected cases do not estimate population accuracy. The new sample produced no independent hit for the annotation rule.

| Project | Hits in each version | dev11 misses marked partial | dev11 misses marked complete | Correct additions |
| --- | ---: | ---: | ---: | ---: |
| Jinja | 3/6 | 0 | 3 | 3/3 |
| attrs | 5/6 | 1 | 0 | 3/3 |
| Black | 1/6 | 3 | 2 | 3/3 |
| Starlette | 4/6 | 0 | 2 | 3/3 |

### All eleven independent misses

| Project and commit | Current definition | dev11 | Change visible in the parent diff |
| --- | --- | --- | --- |
| Jinja `be15556` | `_environment_config_check` | complete | Renamed, annotated and rewrote assertions |
| Jinja `788d8bc` | `dual_filter` | complete | Renamed parameters and reworked dispatch |
| Jinja `148a191` | `Undefined.__bool__` | complete | Renamed a constant-returning method from `__nonzero__` |
| attrs `05e930c` | `pipe` | partial | Renamed the nested converter and changed documentation |
| Black `8d9d18c` | `validate_cell` | partial | Moved and changed magic command parsing |
| Black `f4b644b` | `fstring_to_string` | complete | Moved, renamed and added line number handling |
| Black `d919746` | `_parse_single_version` | partial | Wrapped parsing in a warning context |
| Black `fb5e5d2` | `_prefer_split_rhs_oop_over_rhs` | partial | Added an argument and changed the decision logic |
| Black `2593af2` | `_path_is_ignored` | complete | Changed path parameters and path construction |
| Starlette `7349c60` | `collapse_excgroups` | complete | Moved, renamed and added a feature check |
| Starlette `e99738b` | `_lookup_exception_handler` | complete | Moved a method to module scope and passed the handler mapping explicitly |

Three of the seven complete misses involve a file change together with a name or scope change. A useful next test is whether a preserved distinctive statement plus a matching call-site change can flag these transitions. Include unrelated deletions, copied helpers and multiple destinations as controls before allowing any new links.

## Verification

All 380 tests passed on Windows with Python 3.12.4. The host environment emitted a Requests dependency warning. The wheel and source archive passed strict package checks. A clean installation passed dependency checks and the Click demo. The installed CLI and stdio MCP server returned [identical review packets on all 87 cases](lineage-interfaces-dev11.json), including inference evidence.

The [12 edit previews](interfaces-dev11.json) and the [default](commit-replay-dev11.json) and [deep](commit-replay-dev11-deep.json) replays of 40 real edits matched dev10 case by case. Each replay triggered three historical fix warnings. [Native Git and MCP](git-history-dev11.json) each found all 12 target commits in Click and Packaging. The single timing repeat is only a correctness check.

## Reproduce

Use a full RepoLens checkout containing the pinned commits, Python project dependencies, pytest and build. Prepare the three [original clones](lineage-results.md#reproduce) and the three [dev10 clones](lineage-dev10.md#reproduce), then run these commands from the repository root at dev11.

```sh
git clone --branch 3.1.5 --single-branch https://github.com/pallets/jinja.git outputs/benchmark/repos/jinja
git clone --branch 24.3.0 --single-branch https://github.com/python-attrs/attrs.git outputs/benchmark/repos/attrs
git clone --branch 24.10.0 --single-branch https://github.com/psf/black.git outputs/benchmark/repos/black
git clone --branch 0.41.3 --single-branch https://github.com/encode/starlette.git outputs/benchmark/repos/starlette
python benchmarks/check_lineage.py --dev11
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev11 --wheel dist/repolens_brain-0.3.0rc2.dev11-py3-none-any.whl
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py -q
```

The [source replay](check_lineage.py) requests up to 20 changes per case from archived code in temporary clones. The [interface replay](check_lineage_interfaces.py) uses up to five changes and a minimal graph with known symbols. It tests history and transport, excluding discovery and call graph accuracy. Both runs use local Git data without executing fixture code or calling a model. Compare the case records under `outputs/benchmark/` with the checked-in results. Wheel hashes can differ after a rebuild. The [other checks](README.md#check-an-installed-wheel-on-12-edits) use separate fixture clones.
