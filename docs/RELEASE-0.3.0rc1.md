# RepoLens Brain 0.3.0rc1

Local release candidate. This notice does not announce a public release.

## What is in this candidate

- Review a qualified Python function through one CLI command or MCP request. The response links actual definition changes to Git SHAs, file paths and patch previews, then lists direct static call candidates to verify in source.
- Look for a specific identifier or error string across up to 20 verified changes with `review --match`. The default remains the latest three changes. Both report what they could inspect and what was cut off.
- Inspect original commit messages, export an offline HTML timeline, or enable the opt-in Claude Code pre-edit warning. Optional GitHub and model integrations are not part of the offline demo.
- Start with `repolens-brain scan . --lang python` for review. Building an evolution index is no longer needed for this first step.

Try the [Click pager example](click-pager-demo.md). The [native Git comparison](../benchmarks/review-context.md) explains when Git is the better history lookup and why static call evidence is still useful around a code review. Neither run shows a coding agent completing reviews faster or with fewer mistakes.

## Maintainer release checklist

1. Review the source changes and the public demo assets. Do not package creds, local settings, private output, or test checkouts. Work from a clean tree with full Git history.
2. Build one candidate and use the installed-artifact check below. Use fresh output paths to avoid mixing wheels from earlier local builds. Do not reuse a version for a public artifact with different contents.
3. Require green CI on Windows and Linux, pass the scripted CLI/MCP gate, and independently walk through the short Click example. A passing local Windows run does not establish that Linux CI ran.
4. With explicit release approval, promote to `0.3.0` by changing `repolens_brain/__init__.py`; build and rerun the checks on that exact tree. Use the verified final artifacts and their SHA-256 checksums. Tagging and publication are separate maintainer actions.

## Repeatable installed-artifact check

From the repository root, use Python 3.10+ and Git. Create and activate an isolated build venv first, then:

```sh
python -m pip install build twine
python -m build --outdir dist/candidate
python -m twine check --strict dist/candidate/*
python scripts/verify_release.py --wheel dist/candidate/repolens_brain-0.3.0rc1-py3-none-any.whl --sdist dist/candidate/repolens_brain-0.3.0rc1.tar.gz --report outputs/release-verification.json
```

On Windows shells that do not expand `*`, pass the wheel and the `.tar.gz` paths explicitly to Twine. By default, `build` creates the wheel from the source distribution. The source distribution only contains package code, selected public docs, release metadata, and the verifier. Full tests and the supplemental benchmark records live in the Git repository. The verifier checks that the source archive contains no unlisted files and its package bytes match the wheel. The verifier creates another venv with no system site-packages, installs the wheel and resolves dependencies from public PyPI, runs `pip check`, and launches the installed executables from a temporary directory. The source checkout is read-only to the verifier. Its CLI/MCP evidence requests use local files and Git; dependency downloads are a separate step. For an offline installation check, pass `--wheelhouse <directory>` containing every runtime dependency wheel. Give each check a new report filename.

Use `--demo-repo <path-to-pinned-Click>` to include the real-world demo in the same proof. The verifier also checks CLI/MCP parity, commit-message evidence, the packaged timeline asset, generated HTML, version metadata, and records the wheel checksum and resolved dependency versions. It does not publish artifacts or exercise optional remote integrations.
