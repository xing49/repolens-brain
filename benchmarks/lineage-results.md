# Following a function through a rename or move

On 15 selected Python transitions, dev8 returned the expected predecessor and an earlier change in **12 cases**, up from **5** in dev7. Seven dev8 links were exact syntax matches under the matching rules. Five were suggestions requiring manual review. Neither version attached earlier history to the three new definitions. All 36 lookups returned a result and no observed link pointed at a different predecessor.

The [protocol](lineage-protocol.md) and [cases](lineage-cases.json) were frozen in `d3d61b3` after the implementation and before scoring. We selected events by reading native Git diffs in three repositories outside the earlier fixtures. Some events share a commit. The [raw comparison](lineage-results.json) records the full revisions, observed paths, names, first earlier commits and coverage. The case counts describe this challenge set only. Three controls give little information about the rate of false associations in general.

| Repository | dev7 hits | dev8 exact renames | dev8 exact moves | dev8 inferred moves | dev8 misses | New definitions kept separate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Flask | 1/5 | 1 | 1 | 2 | 1 | 1/1 |
| HTTPX | 2/5 | 2 | 1 | 1 | 1 | 1/1 |
| Requests | 2/5 | 1 | 1 | 2 | 1 | 1/1 |

The four new exact renames include HTTPX's [move of `format_form_param` to `_format_form_param`](https://github.com/encode/httpx/commit/6212e8fa3). Three other new links were inferred. Two of the five inferred links, HTTPX's `DigestAuth.__call__` and Requests' `information`, already worked through Git's own file continuation in dev7. Dev8 explicitly marks these transitions as uncertain.

For Flask's `get_root_path` and Requests' `create_cookie`, only the docstring changed in the moved definition. Both receive a similarity of 1.0 because the comparison omits the docstring. Token similarity cannot establish identity.

## Three misses

| Event | What broke the chain |
| --- | --- |
| [Flask 7f87f3dd9](https://github.com/pallets/flask/commit/7f87f3dd9) | `run_async` became `async_to_sync` with changed logic. |
| [HTTPX 354c4cac1](https://github.com/encode/httpx/commit/354c4cac1) | `encode_request` moved with a substantial rewrite. |
| [Requests aa1461b68](https://github.com/psf/requests/commit/aa1461b68) | `HTTPAdapter._get_connection` became `get_connection_with_tls_context`. The frozen case calls this a rewrite. Inspection shows the other change was to the docstring. Exact rename matching still includes it. |

All three misses returned one addition with `status=complete`. This status describes the walk under the current matching rules. It cannot rule out an older name. The next narrowly testable improvement is to try docstring-only changes during renames as **inferred** links, with fresh controls for lookalike methods and ambiguous destinations. The recorded versions and classifications remain fixed.

## Installed interfaces and regression checks

The [original Click and Packaging comparison](git-history-dev8.json) still found all 12 target commits through both native Git and RepoLens MCP. This single-repeat run checks correctness only.

The [installed wheel replay](lineage-interfaces.json) compared the full JSON from CLI `review` and stdio MCP `review_context` on all 18 events at a limit of five. Every packet agreed. The first link and earlier revision agreed with the 20-change source run. The check also verifies that inferred rows stay marked through older changes and that an inferred chain yields partial coverage. A minimal graph supplies the fixture symbol IDs and paths. Git supplies the history. This isolates transport and reporting from indexing and caller discovery.

On [12 edit previews](interfaces-dev8.json), CLI and MCP agreed with the expected findings and the hook emitted the expected advisory text or stayed silent. Two previews finished on expanded lookup. The [40-edit replay](commit-replay.md) retained all alert decisions. The Windows run used Python 3.12.4 and Git 2.53.0.windows.2. The project and benchmark suite passed 307 tests. Local wheel and source archive checks passed, including an isolated installation, dependency check and Click demo.

## Reproduce

Use a RepoLens checkout containing both implementation commits (`9fe7a85` and `ae6becf`), with project dependencies installed. Prepare full-history fixture clones once from the repository root.

```sh
git clone --branch 3.1.0 --single-branch https://github.com/pallets/flask.git outputs/benchmark/repos/flask
git clone --branch 0.28.1 --single-branch https://github.com/encode/httpx.git outputs/benchmark/repos/httpx
git clone --branch v2.32.3 --single-branch https://github.com/psf/requests.git outputs/benchmark/repos/requests
python benchmarks/check_lineage.py
```

The [source runner](check_lineage.py) imports each version from a separate Git archive in a fresh process. It checks clean, pinned histories, uses temporary shared clones and verifies both declarations with Python's AST. Each lookup starts at the event commit. An older result must be reachable from the first parent. Compare `outputs/benchmark/lineage-results.json` with the archived JSON.

For the [interface runner](check_lineage_interfaces.py), build the dev8 wheel from this checkout with the Python `build` package installed. Keep the archived source results in place as the expected output.

```sh
python -m build --wheel
python benchmarks/check_lineage_interfaces.py --wheel dist/repolens_brain-0.3.0rc2.dev8-py3-none-any.whl
```

The runner installs just the wheel into a temporary directory using the current interpreter's dependencies. It writes `outputs/benchmark/lineage-interfaces.json`. A rebuilt wheel may have a different SHA-256. Compare the case records. Neither replay runs code from the fixture repositories or contacts a model.
