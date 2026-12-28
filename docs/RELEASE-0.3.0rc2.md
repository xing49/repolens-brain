# RepoLens Brain 0.3.0rc2

Local release candidate for Python 3.10+ and Git. Try `python -m pip install .` from a checkout, then run `repolens-brain check-edit path/to/file.py` on a tracked edit. To inspect one definition, run `repolens-brain scan . --lang python` followed by `repolens-brain review package.module.Class.method --json`. These checks use local code and Git history. [Click walkthrough](click-pager-demo.md)

## Changes since rc1

- Review class and method history across scope changes. Inferences show changed callers or bindings, and method-to-function conversions carry the previous definition's commit and line.
- Check edits locally before a change. The CLI, MCP server and optional editor hook expose the same underlying evidence. Inspect `partial` walks in the parent diff. A definition added in Git may have a predecessor under a different name.
- The fixed comparison covers 114 transitions and 63 additions across 20 Python projects. Of the eight dev15 misses reported complete, two class renames now link to the previous method. The other six warn that coverage is partial. See `benchmarks/lineage-rc2.md` in the repository for the per-event replay, controls and remaining gaps.

## Limits

`complete` describes the bounded walk under the supported rules. Inferred links stay `partial`. Edited method bodies, changed descriptors, abstract hooks and multiple candidates can stop the walk. Verify receiver types, changed defaults and caller behavior in the parent diff. Historical Python 2 syntax can also interrupt inspection. Static callers are candidates for manual review.

## Local verification and publication

Use a clean checkout with full Git history. Use Python 3.10+ and Git. Build into a fresh directory. Dependencies install into an isolated environment. The installed checks run offline. Before tagging, confirm Windows and Linux CI on the exact revision, inspect the packaged public files and review the Click example. Reserve a fresh version for any changed public distribution. Publishing requires a separate maintainer action.

## Repeatable installed-artifact check

From the repository root, use Python 3.10+ and Git. Create and activate an isolated build venv first, then:

```sh
python -m pip install build twine
python -m build --outdir dist/candidate
python -m twine check --strict dist/candidate/*
python scripts/verify_release.py --wheel dist/candidate/repolens_brain-0.3.0rc2-py3-none-any.whl --sdist dist/candidate/repolens_brain-0.3.0rc2.tar.gz --report outputs/release-verification.json
```

On Windows shells that do not expand `*`, pass the wheel and the `.tar.gz` paths explicitly to Twine. By default, `build` creates the wheel from the source distribution. The source distribution only contains package code, selected public docs, release metadata, and the verifier. Full tests and the supplemental benchmark records live in the Git repository. The verifier checks that the source archive contains no unlisted files and its package bytes match the wheel. The verifier creates another venv with no system site-packages, installs the wheel and resolves dependencies from public PyPI, runs `pip check`, and launches the installed executables from a temporary directory. The source checkout is read-only to the verifier. Its CLI/MCP evidence requests use local files and Git; dependency downloads are a separate step. For an offline installation check, pass `--wheelhouse <directory>` containing every runtime dependency wheel. Give each check a new report filename.

Use `--demo-repo <path-to-pinned-Click>` to include the real-world demo in the same proof. The verifier also checks CLI/MCP parity, commit-message evidence, the packaged timeline asset, generated HTML, version metadata, and records the wheel checksum and resolved dependency versions. It does not publish artifacts or exercise optional remote integrations.
