# Timing local function history in dev6

The largest measured improvement was on a synthetic file with many unrelated functions. On real changes, the typical end-to-end inspection improved less. All runs used Windows and Python 3.12.4. The baseline is the archived Python package from Git commit `a88f7f9`. The candidate is the local dev6 checkout.

## Forty integrated changes

The [timing runner](time_edits.py) times the same [40 first-parent edits](commit-replay.md) in deep mode. The clock covers `inspect_edit` including local Git and Python analysis. Fixture selection, temporary clone preparation, staging the file, process startup and comparison against archived outputs fall outside the timer. The runner launches a fresh worker per project and version. The order switches between projects. There is no model call or network request.

| Run | dev5 median | dev6 median | dev5 total | dev6 total |
| --- | ---: | ---: | ---: | ---: |
| [First run](edit-timings-dev6-first.json) | 534.81 ms | 502.97 ms | 30.83 s | 27.29 s |
| [Second run](edit-timings-dev6.json) | 538.66 ms | 528.84 ms | 30.84 s | 27.51 s |

An earlier default replay was finishing near the start of the first run. We repeated the comparison without running other tests alongside it. In the second run, 35 of 40 paired inspections were faster. Total measured time decreased by 10.8%. The median decreased by 1.8%. These are local observations on a fixed sample and include filesystem cache effects. They cannot predict latency on a new repository.

## One large module

The [controlled runner](time_large_module.py) creates a temporary repository with 1,000 unchanged neighboring functions and 16 revisions of one target. It times only a direct history lookup in a fresh Python process after imports, alternating the order across four pairs. All eight queries returned the exact same 16 commits in reverse chronological order with complete coverage.

The [raw timings](large-module-timings-dev6.json) show a median of 1,619.12 ms for dev5 and 671.82 ms for dev6. The lookup now builds comparison strings only for the requested qualified name and skips unrelated scopes during traversal. It still parses the module. This fixture emphasizes module size and does not represent a large multi-package repository.

## Reproduce

Use the four pinned clones from the [benchmark guide](README.md) and a Git checkout containing the baseline commit. Run from the repository root at the dev6 revision.

```sh
python benchmarks/replay_commits.py --deep
python benchmarks/time_edits.py
python benchmarks/time_large_module.py
```

Outputs are written under `outputs/benchmark/`. The real-change runner verifies each baseline result against the recorded dev5 deep sample and each candidate result against the first command's output. The entries in each timing array follow the same project order as the [recorded sample](commit-replay-dev5-deep.json).
