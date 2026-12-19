# Recovering a property's history after a reorder

In [Packaging 24.2](https://github.com/pypa/packaging/tree/d8e3b31b734926ebbcaff654279f6855a73e052f), the getter and setter of `Specifier.prereleases` have the same qualified name. The [documentation reorganization](https://github.com/pypa/packaging/commit/4e393c9e270b0639515e244558d9ab4a0643e258) moved both definitions within `packaging/specifiers.py`. Git showed an insertion covering each entire definition, then stopped the line walk. RepoLens dev6 dropped the syntax-identical reorganization and reported complete history, even for the empty setter result.

| Query on the pinned checkout | Getter | Setter |
| --- | ---: | ---: |
| Native Git line commits | 3 | 1 |
| dev6 MCP definition changes | 1 | 0 |
| dev7 MCP definition changes | 7 | 3 |

The units differ. Git includes line changes and the reorganization. RepoLens compares Python syntax, omits layout-only edits and follows verified file moves. The original 12-case study checked whether a recent getter change was found. It did not test history depth for either accessor.

The new walk restarts at the parent's range when a single-parent insertion covers the full relocated definition and the same unambiguous name, accessor, path and Python syntax match at different lines. This example recovers the [older typing change](https://github.com/pypa/packaging/commit/ae891fd74d6dd4c6063bb04f2faeadaac6fc6313), crosses the [earlier move between files](https://github.com/pypa/packaging/commit/9270fb4ce5f4e050205573871ca13331e2d9599a) and reaches [the original implementation](https://github.com/pypa/packaging/commit/5ab95ca070eb3f273cb99045766ee8f444a0cc3e) in `packaging/version.py`. Moves combined with rewriting or renaming a function remain outside this rule.

## Reproduce

Use the full Packaging clone from the [benchmark guide](README.md), a RepoLens checkout containing dev6 commit `0728743`, and the dev7 sources. Run from the RepoLens root.

```sh
python benchmarks/check_property_reorder.py
```

The [runner](check_property_reorder.py) builds one temporary index, starts each MCP server separately and checks the definition and decorator at every returned dev7 line using `git show`. It writes `outputs/benchmark/property-reorder.json`. The [recorded results](property-reorder.json) contain all paths, line numbers and hashes. Reproduce the native line walks from inside the pinned Packaging clone.

```sh
git log --no-patch --format=%H -L 248,270:src/packaging/specifiers.py HEAD
git log --no-patch --format=%H -L 272,274:src/packaging/specifiers.py HEAD
git log --no-patch --format=%H -L 472,474:packaging/specifiers.py 7bfacde2899106bb268bb723fc0c5e2b0905d228
```

The third command starts at the setter location before the reorganization. Both the [dev6](git-history-dev6.json) and [dev7](git-history-dev7.json) runs also found all 12 original targets in Git and MCP. On dev7 the 12 [interface cases](interfaces-dev6.json) and the 40 [default](commit-replay-dev6.json) and [deep](commit-replay-dev6-deep.json) samples matched the archived dev6 case rows exactly.
