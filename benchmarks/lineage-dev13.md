# Dev13 method history and evidence scoring

**The new rules recovered two earlier method migrations and no additional predecessors on four fresh projects.** Both versions found nine of 24 transitions on the fresh sample. None of its eight changes of enclosing scope linked. One additional miss on these projects now reports partial coverage.

| Sample | Version | Correct predecessor | Misses marked partial | Misses marked complete | Additions kept separate |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier 13 projects | dev12 | 49/69 | 17 | 3 | 45/45 |
| Earlier 13 projects | dev13 | 51/69 | 18 | 0 | 45/45 |
| Four fresh projects | dev12 | 9/24 | 6 | 9 | 12/12 |
| Four fresh projects | dev13 | 9/24 | 7 | 8 | 12/12 |

The [paired comparison](lineage-dev13.json) uses dev12 at `e9e902c` and dev13 at `f754951`. The first 114 baseline records match the [dev12 archive](lineage-dev12.json) exactly. A hit requires the expected old path and qualified name through an explicit link or Git continuation. All 58 earlier hits retained their expected names, paths and earlier commits. The 60 dev13 hits include 34 exact links, five Git continuations and 21 inferences. All returned an earlier commit. Each of the 57 additions returned only its own event. No incorrect predecessor was observed in this sample.

## Independent replay

After freezing the implementation, we inspected native Git patches and first-parent definitions in four other projects. We searched up to 1,250 non-merge source commits per project for changed Python declarations. We selected 24 transitions and 12 additions across 36 distinct commits, then froze [the expected answers](lineage-heldout-dev13.json) at `b8b2bb6` before scoring. The set includes short methods, class renames, changed decorators and an abstract declaration. It is a targeted stress test. Its hit fraction cannot establish general accuracy or be directly compared to a different sample.

| Project | Hits in each version | dev13 partial misses | dev13 complete misses | Additions kept separate |
| --- | ---: | ---: | ---: | ---: |
| Virtualenv | 1/4 | 1 | 2 | 3/3 |
| Poetry | 2/8 | 4 | 2 | 3/3 |
| Pydantic | 2/6 | 2 | 2 | 3/3 |
| Wheel | 4/6 | 0 | 2 | 3/3 |

By fixture category, the versions each recovered four of 11 same-file transitions, five of six file moves retaining the qualified name and none of seven moves with name or scope changes. For the separate scope analysis, compare the prefixes before the last dot of the old and new qualified names, using an empty prefix for module functions. Among the eight scope changes, two misses were partial and six appeared complete. Both versions found nine of the other 16 transitions. These scope categories were calculated after the replay for diagnosis.

### Eight independent misses that still looked complete

| Project and event | Current symbol | Change visible in the patch |
| --- | --- | --- |
| Virtualenv `63e80ff` | `CPythonmacOsFramework.desired_mach_o_image_path` | A class method became an abstract instance method. Both declarations raise `NotImplementedError`. |
| Virtualenv `0b8b304` | `XonshActivator.templates` | The class and file were renamed together. The generator uses no receiver attributes. |
| Poetry `2234d714` | `Config.installer_max_workers` | A static method moved to a property on a different class. |
| Poetry `cf213245` | `Solver._progress` | The method changed owner, name and implementation. |
| Pydantic `07e2b729` | `GenerateJsonSchema.sort` | A module function became a method with a recursive helper. |
| Pydantic `9bcb120c` | `GenerateSchema._enum_schema` | An enum schema builder moved into a class and changed parameters. |
| Wheel `59976ab` | `bdist_wheel.license_paths` | A getter for one file became a property handling multiple paths. |
| Wheel `a082b9d` | `requires_to_requires_dist` | An unused `self` parameter disappeared in the move to a module function. |

The other seven independent misses are partial. Only Poetry's `RepositoryPool.has_default` at `be8e09ce` changed from complete to partial. The remaining six were already partial in dev12.

| Project | Event | Current symbol |
| --- | --- | --- |
| Virtualenv | `7928094` | `PythonInfo.find_exe_based_of` |
| Poetry | `36ca3271` | `ArtifactCache.get_cached_archive_for_link` |
| Poetry | `55127c89` | `Factory.create_pool` |
| Poetry | `f57cdc31` | `EnvManager.get_python_version` |
| Pydantic | `12f89bee` | `can_be_positional` |
| Pydantic | `28ab4f3c` | `count_positional_required_params` |

Coverage also became partial at deeper boundaries for Pluggy's `TagTracer._format_message` and Poetry's `CachedRepository.get_release_info`. Their scored predecessors stayed correct.

The next evaluation should distinguish class renames from moves of individual methods. In a class rename the method calls can remain untouched. A separate test should use class-level imports and moves of sibling methods, with copied classes and shared mixins as negative controls.

## Interpreting the evidence

An explicit link in `review` or `review_context` now has a `lineage_score` object. Its `points` sum the four `components`. The `possible` total depends on which checks apply. These points express support under one rule. They are uncalibrated and cannot rank links from different rules or estimate probability.

| Component | Available points | What earns them |
| --- | ---: | --- |
| Structure | 4 | Equal syntax after permitted normalization earns four. A recognized edited move or structural refactor earns three. |
| Parameters | 2 | Matching parameters after any supported receiver substitution earn two. An annotation-only move earns one. |
| Caller | 3 | A retained caller replaces the call in a matching local expression context. |
| Import | 1 | A direct import identifies the destination when the caller needs one. |

Existing definition-based rules use six available points. Method migrations and edited cross-file renames need at least nine points, with ten available when import evidence participates. Ambiguity still stops the walk. Neither nine out of nine nor ten out of ten proves runtime identity. Only compare points within the same rule. An inferred chain stays `partial` and cannot produce a rollback warning.

The [receiver matcher](../repolens_brain/core/method_lineage.py) checks direct, undecorated instance methods. It supports changes of a constructed receiver, shifting a registry lookup into the caller, or passing the receiver as the first argument to a module function. It requires matching receiver access, remaining parameters and body after limited normalization. Runtime types, dynamic dispatch, arbitrary aliases, wrappers and inheritance are outside these checks. A class declaration can change without a single method line changing, so the Git range query also follows the class header.

### Earlier misses

- [Pluggy 163ff50](https://github.com/pytest-dev/pluggy/commit/163ff505cd8c69810d287708b6e248bab3249993) moved `PluginManager.get_hookimpl` to `_HookCaller`. The caller selects the hook directly using the former string argument. The link earns 9/9 points.
- [Trio c16003f0](https://github.com/python-trio/trio/commit/c16003f08285d0b5b3b5b16d5bdc4f00b1e3cd52) converted `SignalReceiver._pending_signal_count` to `get_pending_signal_count`. A test passes the receiver into the new function and imports it from the corresponding module. The link earns 10/10 points.
- [Trio 55964ad8](https://github.com/python-trio/trio/commit/55964ad8687405e9bb31f5057cc5d639233def11) renamed a short generator and edited signature annotations. The preserved body now signals partial coverage. No predecessor was attached.

The [caller experiment](lineage-callers-dev13.json) checked four real transitions and 16 synthetic variants in temporary clones. All four originals linked. The variants changed evidence such as a receiver, lookup key or import, retained the old caller or duplicated the destination. All 16 stopped with partial coverage. They are excluded from the 150 real cases.

## Verification

All 439 tests passed on Windows with Python 3.12.4. The host emitted a Requests dependency warning. The wheel and source archive passed strict checks. An isolated installation passed dependency checks, CLI and MCP checks and the Click demo. The [installed CLI and MCP comparison](lineage-interfaces-dev13.json) checks all 150 packets for equality, including score components and inference labels. The [12 edit previews](interfaces-dev13.json) matched dev12. [Git and MCP](git-history-dev13.json) each located all 12 reference commits in a single correctness run.

The [default](commit-replay-dev13.json) and [deep](commit-replay-dev13-deep.json) replays each preserved all three alerts on 40 real edits. One coverage status changed in both runs. Packaging edit `9c66f5c` reached a constructor moved from `_IndividualSpecifier` into `Specifier` at [237ff3a](https://github.com/pypa/packaging/commit/237ff3aa348486cf835a980592af3a59fccd6101). The class hierarchy changed without a matching caller change, so dev13 stops with partial coverage. The two replays now report 22 and 29 complete inspections respectively.

## Reproduce

Use a full RepoLens checkout with the two pinned commits, Python project dependencies, pytest and build. Prepare the 13 full-history clones in the [dev12 setup](lineage-dev12.md#reproduce) and its linked prerequisites. From the repository root at dev13 run the following commands.

```sh
git clone --branch 20.28.0 --single-branch https://github.com/pypa/virtualenv.git outputs/benchmark/repos/virtualenv
git clone --branch 1.8.5 --single-branch https://github.com/python-poetry/poetry.git outputs/benchmark/repos/poetry
git clone --branch v2.10.4 --single-branch https://github.com/pydantic/pydantic.git outputs/benchmark/repos/pydantic
git clone --branch 0.45.1 --single-branch https://github.com/pypa/wheel.git outputs/benchmark/repos/wheel
python benchmarks/check_lineage.py --dev13
python benchmarks/check_lineage_callers.py --methods
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev13 --wheel dist/repolens_brain-0.3.0rc2.dev13-py3-none-any.whl
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py -q
```

The [source comparison](check_lineage.py) requests up to 20 changes from each archived version. The [caller experiment](check_lineage_callers.py) uses working sources. The [installed interface runner](check_lineage_interfaces.py) uses known symbols in a minimal graph and a five-change limit. This isolates history and transport from indexing and call graph accuracy. Compare case records in `outputs/benchmark/` since rebuilding may change the wheel hash. The [edit replay](README.md#check-an-installed-wheel-on-12-edits) uses separate fixture clones.
