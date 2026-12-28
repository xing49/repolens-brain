# Dev15 function and method history

**Dev15 recovered all five conversions in the fixed cohort.** Four had appeared complete at the point where dev14 lost the predecessor. The fifth already carried a partial warning. All five now expose a tentative link, parent commit, path and definition line. Four also lead to an earlier change. The Tornado walk stops when it reaches historical Python 2 exception syntax.

| Sample | Version | Correct predecessors | Misses labelled complete | Misses labelled partial | Additions kept separate |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier 17 projects | dev14 and dev15 | 64/93 | 4 | 25 | 57/57 |
| Three fixed projects | dev14 | 4/21 | 8 | 9 | 6/6 |
| Three fixed projects | dev15 | 9/21 | 4 | 8 | 6/6 |
| All 20 projects | dev14 | 68/114 | 12 | 34 | 63/63 |
| All 20 projects | dev15 | 73/114 | 8 | 33 | 63/63 |

The paired run used the exact labels committed at `378e923`. We used the three fixed repos during development. These figures measure regression on a selected set. The 68 prior hits kept the same path, qualified name and earlier commit. No incorrect predecessor was observed in the 177 cases. A hit requires the expected path and name across the boundary. The earlier-commit check measures how far the walk continued. [Comparison](lineage-dev15.json) · [Labels](lineage-heldout-dev14.json) · [Original report](lineage-dev14.md)

## Verify the four complete misses by identity

| Project | Parent definition → current definition | dev14 miss status | First parent | Transition | Earlier change returned |
| --- | --- | --- | --- | --- | --- |
| tornado | `_curl_create` → `CurlAsyncHTTPClient._curl_create` | complete | [9e5430d6fa L264](https://github.com/tornadoweb/tornado/blob/9e5430d6fa177e8bab1c225ac52e71e1697ae16f/tornado/curl_httpclient.py#L264) | [05c933de](https://github.com/tornadoweb/tornado/commit/05c933dea1e0a8c73cedaaf4a491d3f85c4741ef) | No |
| astroid | `_populate_context_lookup` → `Call._populate_context_lookup` | partial | [6ccc9341a8 L1204](https://github.com/pylint-dev/astroid/blob/6ccc9341a855294981476ec29655d420f020f652/astroid/inference.py#L1204) | [082774ad](https://github.com/pylint-dev/astroid/commit/082774ad6cc672836b47258f73014067c79235ac) | Yes |
| astroid | `_has_underlying_object` → `EmptyNode.has_underlying_object` | complete | [396c5e16c1 L70](https://github.com/pylint-dev/astroid/blob/396c5e16c168c93912a547a2eec0f46d7f4ed846/astroid/raw_building.py#L70) | [f26dbe41](https://github.com/pylint-dev/astroid/commit/f26dbe419ac15a87ed65e9b55ed15d3d8100b608) | Yes |
| aiohttp | `TCPConnector._make_ssl_context` → `_make_ssl_context` | complete | [aca99bc3c7 L986](https://github.com/aio-libs/aiohttp/blob/aca99bc3c73eb6b2ae1eccd7ef76bbe1df96e3f5/aiohttp/connector.py#L986) | [446ed9ef](https://github.com/aio-libs/aiohttp/commit/446ed9ef7112c269edf728c01ea7dbfc0df96a50) | Yes |
| aiohttp | `BaseRequest._http_date` → `parse_http_date` | complete | [ca2a24dff6 L483](https://github.com/aio-libs/aiohttp/blob/ca2a24dff65a92ead2b796570c1d20ea16f1e993/aiohttp/web_request.py#L483) | [984b300f](https://github.com/aio-libs/aiohttp/commit/984b300fd4f87c4a8d33a4250556636bc2e7beb4) | Yes |

All five results report `partial`. The parent audit reads both Git trees, checks that the old definition disappeared and the new one appeared, and checks the source location against the first parent. For an earlier change it also checks ancestry. The old path defaults to the event path when `previous_path` is absent. [Parent locations, full hashes and caller evidence](lineage-parents-dev15.json) · [Audit script](check_conversion_parents.py)

Try the Tornado case from the pinned Tornado clone. The parent file parses and contains the helper. An older revision at `9b944aa25` contains Python 2 exception syntax. The parent ID remains usable even though the earlier history stops there.

```sh
git show 9e5430d6fa17:tornado/curl_httpclient.py
git diff 9e5430d6fa17 05c933dea1e0 -- tornado/curl_httpclient.py
```

## What changed during replay

| Source snapshot | Conversion hits | Original four still missed as complete | Original partial miss recovered |
| --- | ---: | ---: | ---: |
| dev14 | 0/5 | 4 | 0 |
| Coverage checks at `b589021` | 0/5 | 1 | 0 |
| Caller checks at `eccd92b` | 4/5 | 1 | 1 |
| Final source at `692a5d9` | 5/5 | 0 | 1 |

The first pass bounded three cases using syntax and scope changes. The fourth complete miss involved a function installed by class attribute assignment. The first caller pass recovered a different Astroid example that was already partial. Counting transitions alone hid this error. The final check joins on project, full commit and qualified name and verifies the four original complete misses individually. The intermediate snapshots contain the fixed results observed during development. [Coverage pass](lineage-boundaries-dev15.json) · [Caller pass](lineage-calls-dev15.json)

- Tornado moved the helper and its callback into one class. The old callback body must agree and the surrounding statement must preserve the call arguments.
- Astroid moved a registered caller and converted its first argument to the instance. The old class assignment, annotations, destination types and changed call corroborate that transition. A separate registration became a declared method. That case uses the old binding and an identity check against a relocated sentinel. The sentinel must be created in a changed module and imported by both edited files.
- aiohttp moved a static date parser and added a `ValueError` guard. The direct import and redirected request property preserve the arguments. A second static factory gained a guard and moved from executor dispatch to eager constants. The check compares both boolean inputs and the corresponding return branches. Review initialization timing and error handling before editing.

All five use `inferred_receiver_change`. The points describe syntax, parameter and call or binding evidence. Runtime equivalence still needs review. Ambiguous destinations, missing bindings, changed arguments and unsupported edits can stop the walk. [Rules](../repolens_brain/core/conversion_edits.py) · [Positive and negative tests](../tests/test_lineage.py)

The three fixed projects still have 12 missed function or method transitions. Three of the four complete misses involve renamed classes. The fourth involves a method changing classes. The nine enclosing class queries still recover two predecessors with four complete misses and three partial misses. These queries reuse commits in the method sample. [Class packets](lineage-classes-dev15.json)

## Reproduce

Use a checkout containing the pinned commits, project dependencies, Git and Python. For the fixed set prepare the three full-history clones listed in the [dev14 setup](lineage-dev14.md#reproduce). Run from the repository root.

```sh
python benchmarks/check_lineage.py --fixed
python benchmarks/check_conversion_parents.py
python benchmarks/check_lineage.py --fixed --dev15
```

The first command compares working code with dev14. The second checks all five first-parent locations and writes `outputs/benchmark/lineage-parents-working.json`. The third protects the new links, earlier rows and partial status against future regressions. The working report is `outputs/benchmark/lineage-fixed-working.json`. To reproduce intermediate snapshots, run the fixed comparison at the corresponding commits with the same three clones.

For the 20-project run prepare all clones from the linked setup. The runner archives both pinned source trees. The installed runner uses a known-symbol graph with real Git history and asks for five changes. The source check requests 20 changes for functions and five for classes. Compare records in `outputs/benchmark/` since rebuilding can change wheel hashes.

```sh
python benchmarks/check_lineage.py --dev15
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --dev15 --wheel dist/repolens_brain-0.3.0rc2.dev15-py3-none-any.whl
python benchmarks/check_lineage_interfaces.py --dev15 --classes --wheel dist/repolens_brain-0.3.0rc2.dev15-py3-none-any.whl
python benchmarks/check_lineage_callers.py --methods
python -m pytest tests benchmarks/test_edit_pairs.py benchmarks/test_transfer.py benchmarks/test_replay_commits.py benchmarks/test_fixed_lineage.py -q
```

## Additional checks

The local test run passed 545 checks across the project and benchmark suites. The source distribution and wheel passed strict metadata checks. An isolated installation passed dependency validation, the Click demo and CLI/MCP parity. Use the [local verification script](../scripts/verify_release.py) with the rebuilt wheel and source distribution to check a new environment.

Both query interfaces returned equal review packets for the 177 functions and methods and the 11 class queries. The separate 20 caller checks retained four original links and rejected 16 altered examples. The 12 installation previews matched across the CLI, MCP and hook. [History packets](lineage-interfaces-dev15.json) · [Callers](lineage-callers-dev15.json) · [Edit previews](interfaces-dev15.json)

Both depths reproduced all 40 historical edit records from dev14, including three alerts per run. The Git and MCP comparison retrieved all 12 target commits, using one timing sample per query. [Default](commit-replay-dev15.json) · [Deep](commit-replay-dev15-deep.json) · [Git comparison](git-history-dev15.json)
