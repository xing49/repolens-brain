# Dev14 class and method history

Across 20 projects dev14 found **68 of 114 expected predecessors**, up from 62. All 63 newly added definitions stayed separate. Eight of the 17 misses on the three new projects still reported complete history. All five method and module function conversions there were missed. The next priority is to flag uncertain boundaries on these conversions and collect evidence from the parent diff before suggesting a link.

| Sample | Version | Correct predecessor | Partial misses | Complete misses | Additions kept separate |
| --- | --- | ---: | ---: | ---: | ---: |
| Previous 17 projects | dev13 | 60/93 | 25 | 8 | 57/57 |
| Previous 17 projects | dev14 | 64/93 | 25 | 4 | 57/57 |
| Three new projects | dev13 | 2/21 | 8 | 11 | 6/6 |
| Three new projects | dev14 | 4/21 | 9 | 8 | 6/6 |

The paired run used dev13 at `f754951` and dev14 at `4125927`. The first 150 baseline records match the dev13 archive. A hit requires the expected parent path and qualified name. All 68 hits returned an earlier ancestor, including 35 exact links, five Git continuations and 28 inferences. Each previous hit retained its immediate predecessor and earlier commit. No wrong link was observed in these 177 cases. One Requests addition now reports partial coverage. Pluggy's `TagTracer._format_message` returns three changes, up from two, and flags the possible class migration. [Both versions and case details](lineage-dev14.json) · [Previous archive](lineage-dev13.json)

## Fixed cohort

After freezing the code, we searched native Git patches for class and function declaration changes and checked the first parent and resulting definitions. We selected nine commits per project from Tornado, Astroid and aiohttp and committed the labels at `378e923` before scoring. The selection emphasizes class changes and conversions. Only this first run was independent of development. Future runs on these repos measure regressions. [Frozen revisions, paths, names and controls](lineage-heldout-dev14.json)

| Transition | dev13 hits | dev14 hits | Misses marked complete, dev13 → dev14 |
| --- | ---: | ---: | ---: |
| Method on a renamed class | 0/9 | 2/9 | 6 → 3 |
| Method ↔ module function | 0/5 | 0/5 | 4 → 4 |
| Other moves and renames | 2/7 | 2/7 | 1 → 1 |

Each project contributed two additions. Both versions kept all six separate. Tornado recovered two of seven predecessors in dev14, Astroid and aiohttp one each. These are selected examples. A `complete` walk can still stop at a rewrite. For example, aiohttp converted the static method `TCPConnector._make_ssl_context` at `446ed9ef` and moved `BaseRequest._http_date` into `parse_http_date` at `984b300f`. Both transitions looked like new definitions in dev14.

### Querying the class itself

The installed CLI and MCP returned equal review packets for all 11 class IDs. Virtualenv's `XonshActivator` reached `XonoshActivator` at `2d4718106` and Poetry's `RepositoryPool` reached `Pool` at `b144f02d6`. These two development examples informed the implementation.

The nine new class queries found two predecessors, Tornado's `Multi` and aiohttp's `WebServer`. Three misses reported partial coverage and four reported complete coverage. Those four cases involved a changed constructor in `HTTPClientError`, changed member definitions in `_ApplicationRouter`, a changed header in `UninferableBase` and a renamed base in `StreamWriter`. These queries reuse the nine class commits in the table and have a separate denominator. [Class queries and evidence](lineage-classes-dev14.json)

## Using the evidence

- Use a top-level class ID for edits to any member. For a class rename, dev14 checks matching headers and at least two identical nontrivial methods with a corresponding import change. Within one file, three matching methods can suffice. Multiple sources or destinations block inference. The selected member also has to match for a method query. [Class rules](../repolens_brain/core/class_lineage.py)
- A method with unused `self` can match a module function when the signature, executable body and changed caller agree. Wheel's `a082b9d` also moves the caller. Pydantic's `9bcb120c` uses a narrow mapping-to-attribute rule. Verify runtime defaults and binding. Pydantic's `07e2b729` still stops at the recursive rewrite and now reports partial coverage. [Receiver rules](../repolens_brain/core/receiver_conversion.py)
- Inferred rows keep partial coverage. Points measure evidence within a rule. Inspect the old definition and call site before treating a link as identity. Check the first-parent diff on an unexpected addition, including those marked complete.

## Other checks

The installed wheel produced matching CLI and MCP review packets for all 177 function and method events. Both interfaces agreed with the source scores. The runner supplies known symbols in a minimal graph and a five-change limit. It measures history and transport with discovery held fixed. The caller experiment retained four original links and rejected 16 altered cases. [Installed history](lineage-interfaces-dev14.json) · [Caller controls](lineage-callers-dev14.json)

The Git and MCP comparison found all 12 targets in both tools with one timing sample per case. On 40 historical edits both depths reproduced the dev13 case records and raised three alerts. Default and deep inspection returned 22 and 29 complete results respectively. The installed CLI, MCP and hook also passed the 12 edit previews. [Git comparison](git-history-dev14.json) · [Default edits](commit-replay-dev14.json) · [Deep edits](commit-replay-dev14-deep.json) · [Installed previews](interfaces-dev14.json)

## Reproduce

Use Python with project dependencies, pytest, build and Git. Prepare these three full-history clones in a RepoLens checkout. Use dedicated clean clones at the pinned tags.

```sh
git clone --branch v6.4.2 --single-branch https://github.com/tornadoweb/tornado.git outputs/benchmark/repos/tornado
git clone --branch v3.3.8 --single-branch https://github.com/pylint-dev/astroid.git outputs/benchmark/repos/astroid
git clone --branch v3.11.11 --single-branch https://github.com/aio-libs/aiohttp.git outputs/benchmark/repos/aiohttp
python benchmarks/check_lineage.py --fixed
```

The working-tree check runs 27 function and method cases and nine enclosing class queries. It writes `outputs/benchmark/lineage-fixed-working.json` and exits with an error on a lost hit, a lost addition control, a wrong or unavailable result, or a newly complete miss. Known complete misses stay visible in the report. [Comparison script](check_lineage.py)

For the full comparison prepare the other 17 clones and the two archived RepoLens commits. Run from the repository root at dev14. [Earlier setup](lineage-dev13.md#reproduce)

```sh
python benchmarks/check_lineage.py --dev14
python benchmarks/check_lineage_callers.py --methods
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev14 --wheel dist/repolens_brain-0.3.0rc2.dev14-py3-none-any.whl
python benchmarks/check_lineage_interfaces.py --dev14 --classes --wheel dist/repolens_brain-0.3.0rc2.dev14-py3-none-any.whl
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py benchmarks/test_fixed_lineage.py -q
```

The runner archives each version and requests up to 20 changes per function. The class queries use a five-change limit in both runners. Compare case records under `outputs/benchmark/` since rebuilding can change the wheel hash. [Installed runner](check_lineage_interfaces.py) · [Edit preview setup](README.md#check-an-installed-wheel-on-12-edits)
