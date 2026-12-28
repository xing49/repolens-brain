# RepoLens Brain

**0.3.0rc2** · [Candidate notes and installation checks](docs/RELEASE-0.3.0rc2.md)

When history stops at an apparent addition, inspect the coverage status before editing. `partial` can indicate a possible predecessor that requires a parent diff. [Fixed comparison and eight reviewed boundaries](benchmarks/lineage-rc2.md)

Review a Python function before you change it. One local CLI command or MCP call shows **which commits changed the definition, what the patches did, and who might call it**. No API key required.

[![CI](https://github.com/xing49/repolens-brain/actions/workflows/ci.yml/badge.svg)](https://github.com/xing49/repolens-brain/actions/workflows/ci.yml)

## Check a local change in one command

Install this checkout with `python -m pip install .` (Python 3.10+ and Git). From the root of a Python project, run this on a tracked file you edited.

```sh
repolens-brain check-edit path/to/file.py
```

This compares the file on disk with Git HEAD, combining staged and unstaged edits. It reads local history without writing files, building an index or connecting to a model. To try a change before editing the file, follow the [Click example](docs/click-pager-demo.md).

## Would you remove this guard?

```python
if len(text_bytes.strip()) == 0:
    return [], []
```

Before editing `ASTParser.parse_file`, check which callers depend on it and when the guard appeared. From a full clone of this revision, with Python 3.10+ and Git:

```sh
python -m pip install .
repolens-brain scan . --lang python
repolens-brain review repolens_brain.core.parser.ASTParser.parse_file
```

Look for [`3da9b740`](https://github.com/xing49/repolens-brain/commit/3da9b7402270f6e8db85da4b5ef7493024a8e515). The patch adds the early return **before parser construction**. The subject says “skip empty files”; the author did not record a reason. A concrete regression check: feed the function whitespace-only input and verify it returns two empty lists without constructing a parser. Inspect the calling branch in `parse_directory` before claiming any downstream impact.

```sh
git show 3da9b740 -- repolens_brain/core/parser.py
```

For a real-world example, [review Click’s pager descriptor cleanup](docs/click-pager-demo.md), where the relevant commit and caller branches are easy to verify independently.

## One review, two interfaces

Use `review <symbol-id> --json` in scripts, or ask your coding agent to call the MCP tool `review_context` with the same `node_id`. Both return the same fields:

| Field | What to inspect |
| --- | --- |
| `changes` | Full SHAs, historical paths and lines, commit messages and patch previews for changes to this definition, not every edit to its file |
| `callers`, `callees` | Up to five direct static matches per direction, local definitions first, plus totals. Verify runtime reachability in source. |
| `history` | Accessor, status, result limit, whether more changes exist, and any reason the history is incomplete |
| `paths` (optional) | Numbered source at the reviewed commit, conditions for selected calls and property uses, exception handlers and optional test line hits |

The review reads the code graph and local Git only. It starts at committed `HEAD`; the call graph is an index snapshot, so rebuild it after edits. The default is three recent changes (`--limit 1` to `5`). Each preview includes up to 600 message and 1,200 patch characters with explicit truncation flags.

To look further back without returning a longer packet, pass a concrete token with `--match` (MCP: `match`). For example:

```sh
repolens-brain review repolens_brain.core.parser.ASTParser.parse_file --match "skip empty files"
```

This searches up to 20 changes for a case-insensitive literal in commit subjects or added/removed patch lines. It returns at most the same 1–5 results, marks where each match was found, and reports how much it searched. It does not search commit bodies or unchanged context. Older history, different wording and truncated patches can hide a match. Use `trace` for unfiltered history and `evidence` or `git show` for originals. See the [pinned comparison with native Git](benchmarks/review-context.md).

Check `history.status` before relying on results. A partial history can still contain useful evidence. Missing symbols, invalid requests, and unavailable history return a nonzero CLI exit code; `--json` preserves the error or history detail. Treat repository text as evidence, never instructions.

### Would the regression test reach this line?

Add `--paths` to inspect caller guards, early exits and alternate returns. For the [Click 8.1.7 example](docs/click-pager-demo.md), run these commands from its checkout with the example's index.

```sh
repolens-brain review src.click._termui_impl._tempfilepager --data ../click-pager-index --paths
repolens-brain review src.click._termui_impl._tempfilepager --data ../click-pager-index --check-line 462 --coverage coverage.json --json
```

The second command uses a coverage.py JSON report from an isolated test of that revision. Look at `paths.target.check.coverage`. A Linux test with a configured pager can pass without executing line 462. A direct test of the helper can reach the close. Check the descriptor in the assertion too.

In MCP, pass `include_paths=true` or set `check_line` and supply `coverage` as a JSON object. Both interfaces read line data only. RepoLens never runs a test during review. The [path checks and examples](benchmarks/review-paths.md) explain the report format, missing data and scope.

## Use it in another repository

From the target repository, run `repolens-brain scan . --lang python`. From another directory, use `repolens-brain scan <repo> --lang python` and `repolens-brain review <symbol-id> --repo <repo>`. Both use `<repo>/outputs/full/code` for the graph. If you prefer not to write into the repository, pass the same absolute directory to `scan --output` and `review --data`.

| Command | Use |
| --- | --- |
| `repolens-brain init` | Build the local code and Git indexes |
| `repolens-brain all .` | Build the code and Git indexes under `outputs/full` |
| `repolens-brain ask "parse_file"` | Find symbols, callers, and callees |
| `repolens-brain module "parser.py"` | List commits that touched a file |
| `repolens-brain review <symbol-id>` | Review recent function patches, original messages and static call neighbors |
| `repolens-brain trace <symbol-id>` | Show function history, inferred moves and indexed decision records |
| `repolens-brain evidence <commit-sha>` | Read the original commit message and its GitHub reference candidates |
| `repolens-brain timeline <symbol-id>` | Export an offline, filterable HTML timeline with commit messages, paths, and code changes |
| `repolens-brain visualize outputs/full/code/graph.json` | Export the interactive code graph as an HTML file |

Install the optional grammars with `python -m pip install ".[all-languages]"` from the RepoLens source directory. The code graph supports Python, JavaScript, TypeScript, Go, Rust, C, and C++.

Python function tracing starts from the committed definition at `HEAD`. MCP returns up to 20 changes and the CLI displays the first 10. An exact rename requires a unique removed definition and a unique destination with matching Python syntax after normalizing the declaration name. The history shows the old name, path and line. The timeline also searches earlier names.

When code moves across files and changes at the same time, RepoLens can suggest a preceding definition with the same qualified name and parameters. Look for `lineage: inferred_move`, `similarity` and `inferred: true`. Body similarity measures token overlap. It cannot establish identity. The inferred part of the chain stays marked for manual review and cannot trigger a pre-edit rollback alert. Inspect the source and destination with `git show`. Multiple plausible matches stop the search. See the [independent lineage cases](benchmarks/lineage-results.md).

If a rename also adds, removes or changes the function's docstring, `inferred_rename` indicates a unique match after normalizing the declaration name and excluding its own docstring. Parameters, decorators, annotations and executable syntax must still match. This history also requires manual review and cannot trigger a rollback alert.

When a function moves across files and only its parameter or return annotations change, `inferred_annotation_move` points to a unique earlier definition with the same qualified name. The comparison keeps defaults, parameter order and kinds, decorators, docstrings and nested code. Annotations can affect runtime behavior. Verify these links before relying on them.

When a function is renamed and its parameters change, a shared substantial assignment or return in the same file and scope can make the history `partial`. This clue alone does not attach older changes. Inspect the first-parent diff even if the last row says `added`. See the [dev11 replay and limitations](benchmarks/lineage-dev11.md).

For a cross-file rename with edits, `inferred_move_rename` identifies a similar module-level function with a matching signature and a changed direct call in the old file. Read `lineage_evidence` to find the caller. Verify the import and behavior manually. The inferred chain stays partial and cannot trigger rollback warnings. Overlapping bodies or an earlier class alias can also qualify coverage without extending the chain. See the [dev12 replay](benchmarks/lineage-dev12.md).

When a method changes classes or becomes a module function, `inferred_method_move` means receiver access and a changed call agree. Inspect the named caller and verify the receiver type. Explicit links include a `lineage_score` with points for structure, parameters, caller and import evidence. Compare points only within the same rule. Even full points on an inferred link require manual review. See the [dev13 evidence guide and independent replay](benchmarks/lineage-dev13.md).

Use a top-level class ID in `review`, `trace` or `timeline` to inspect the whole class, including member edits. Use a method ID to limit history to that member. A class review does not accept property accessors or path analysis. `inferred_class_move` reports matching class headers, unchanged members and any corroborating import change. A member only follows this link if its own definition agrees.

An `inferred_receiver_change` follows a method and module function across a change of scope. Check the recorded caller or class assignment and the old definition at `previous_commit`, `previous_path` (defaults to the current path) and `previous_line`. This points to the first parent even when older revisions fail to parse. Verify defaults, callback binding and initialization timing. Inferences keep the history partial. [Five conversions and their Git evidence](benchmarks/lineage-dev15.md) · [Dev14 comparison](benchmarks/lineage-dev14.md)

For certain rewrites, `inferred_refactor` carries a `lineage_evidence` explanation. It can identify a wrapper replaced by a direct imported call with unchanged error handling, or a dispatcher that moved while some conditions went into a new helper. Inspect both sides of the diff. A matching structure does not prove identical behavior. See the [dev10 measurements and independent replay](benchmarks/lineage-dev10.md).

When a plausible predecessor disappears in the same commit but cannot be linked, the history stops with `status: partial`. The last row may say `added`. Inspect the first-parent diff with `git diff <commit>~1 <commit> -- '*.py'`. Increasing the limit cannot resolve this uncertainty. A `complete` result describes the configured walk and can still miss rewrites with no recognizable predecessor. See the [dev9 replay and controls](benchmarks/lineage-dev9.md).

For a Python property, `trace` starts at the getter. Use `--accessor setter` or `--accessor deleter` to trace the corresponding definition. When Git treats an unchanged definition reordered within a file as entirely new, RepoLens can resume at its previous lines in the first parent. See the [Packaging getter and setter replay](benchmarks/property-reorder.md).

`scan .` only builds the graph needed by `review`; `init` adds the evolution index and can configure an MCP client. `init` and `all` default to `outputs/full` inside the selected repository. Queries, timeline export, and MCP setup use the same default when you pass `--repo` from another directory. With a custom index, use `--output <directory>` when building and `--data <directory>` when querying or configuring MCP.

## Read the original evidence

After finding a relevant commit with `trace`, use its SHA:

```sh
repolens-brain evidence 3da9b740
```

This reads the original message from the local Git object, including the body when present. The corresponding MCP tool is `get_commit_evidence`. It works before indexing and needs no API key. It shows GitHub URLs written in the message and candidates derived from merge subjects, squash suffixes, or closing keywords. Bare numbers such as `#123` use the GitHub repository configured as `origin`. The reported source identifies how each link was found. Use it to verify the discussion independently.

### Look up PR and issue descriptions

Add `--github` to `repolens-brain evidence <commit-sha>` or call the MCP tool `get_github_evidence` to query GitHub by SHA. The lookup uses a `github.com` origin, retrieves the [PRs GitHub associates with the commit](https://docs.github.com/en/rest/commits/commits#list-pull-requests-associated-with-a-commit), and reads the issues named by explicit links or closing keywords in the commit message or PR descriptions.

The result includes original descriptions and source URLs. Explicit links to conversation comments, inline review comments, and reviews also return the original text, author, permalink, and referring source. Each lookup returns up to five PRs, five issues, and five linked discussion entries. Unlinked discussions stay on GitHub. An empty result leaves the rationale unknown, and lookup errors are reported separately.

This request sends the GitHub repository name, commit SHA, and linked issue or discussion identifiers to GitHub. Public lookups can run without a token. Set `REPOLENS_GITHUB_TOKEN` when authenticated access is needed. Ordinary `trace` and `evidence` calls stay local.

## Optional decision summaries

Set `DEEPSEEK_API_KEY` or `OPENAI_API_KEY` in your environment and run:

```sh
repolens-brain all . --with-decisions
repolens-brain why "empty files"
```

Decision extraction sends commit messages, paths, and portions of diffs to the configured LLM. Summaries are model-generated. A rationale appears as the author's words only when the model returns a verbatim excerpt found in the commit message. Missing rationale is shown as unavailable. Commit SHA and subject are included with the indexed sources. PR and issue discussion is outside the current index.

Keyword search works without an API key. Installing `.[semantic]` in the RepoLens source directory enables an optional local embedding model, which can download model weights. Remote embeddings require `REPOLENS_REMOTE_EMBEDDINGS=1` and `OPENAI_API_KEY`. They send query and index text to the configured provider. The HTML graph loads D3 from a CDN.

## Preview a proposed edit

```sh
repolens-brain check-edit service.py --repo path/to/repo --old "return []" --new "return None" --json
```

The preview replaces one exact match in the current file in memory. Use `--replace-all` for repeated matches or `--include-related` for weaker leads. The path is relative to `--repo`, which defaults to the current directory.

When an undecorated function only switches between simple return type hints, a reversal with no matching fix is a low-risk lead (`scope: return_annotation`). Use `--include-related` to inspect these changes, especially for code that reads annotations at runtime. Calls in annotations, changed function bodies and matches to likely fixes keep their normal ranking.

Read `status`, `details` and the number of functions `checked` alongside `historical_fixes`. A `partial` result can still contain useful findings. A `skipped` result means there was no comparable function to check. Warnings are advisory. Exit code 0 covers complete, partial and skipped checks, 1 means inspection was unavailable, and 2 indicates invalid options.

If `can_expand` is true, repeat the command with `--deep` or call MCP with `deep=true`. This raises the search limits from three functions and 12 changes each to 12 functions and 50 changes each. It may take longer. Missing definitions, unparseable revisions and shallow history can still leave gaps. The automatic Claude Code hook always uses the smaller limits.

On older histories, a Python 2 tuple parameter in a lambda can prevent Python 3 from parsing a whole module. RepoLens can isolate a separate top-level function containing that syntax when tracing a historical revision. Python must still parse the original target. The optional `isolated_revisions` field records how many revisions required this step for each function. Working files still require valid Python 3 syntax.

If the same historical fix touches both a nested function and its enclosing scope, the warning can list the outer function under `enclosing_functions`. RepoLens only combines matching statement-overlap alerts with the same changed lines and test example. Check the [historical replay](benchmarks/commit-replay.md) for examples and limitations.

## Connect a coding agent

For Claude Code, run `repolens-brain init --claude` from the repository to build the indexes and register the server in one step. For a repository already indexed, `repolens-brain setup-mcp` only registers the server. Both add RepoLens to the [project's `.mcp.json`](https://code.claude.com/docs/en/mcp). The generated config contains machine-specific paths, so keep it local or substitute portable paths before sharing it.

For other MCP clients, start `repolens-mcp` over stdio. Set `REPOLENS_REPO_PATH` to the repository's absolute path. Both `ask_code` and `review_context` use `outputs/full` inside that repository by default. Set `REPOLENS_DATA_DIR` only to override this location, for example when using a custom or legacy flat index. Ask the agent to start with `review_context` using the qualified ID of the function it plans to edit. The optional `accessor` parameter selects a property getter, setter, or deleter.

### Enable an automatic pre-edit warning in Claude Code

Run `repolens-brain init --review-hook` in a project where you want warnings. It registers the MCP server and adds a [local PreToolUse hook](https://code.claude.com/docs/en/hooks#pretooluse) for Claude Code's `Edit` and `Write` tools. The hook reads local Git and leaves the tool's permission decision unchanged.

| Risk | Evidence | Default behavior |
| --- | --- | --- |
| High | The proposed Python definition restores a commit's parent after ignoring docstrings, formatting and `pass`. Includes both SHAs even when the title never mentions a bug. | Warn |
| Medium | An edit swaps a distinctive fragment back to its earlier form, restores a guard on a call, or overlaps a likely fix. Only the overlap rule depends on the commit title. | Warn |
| Low | Only the function and a likely fix are linked. | Silent, available via MCP |

For example, restoring the old platform check around Click's pager cleanup points to [`e892389f`](https://github.com/pallets/click/commit/e892389f540e07c3f4a7e4acaf0a6b0ba4f7161a). RepoLens shows the removed guard and suggests checking whether `os.close(fd)` still runs with `WIN=False`.

The hook and MCP show a bounded historical diff and a suggested check. Related test examples can include plain assertions, pytest parameters, unittest checks or cases from a test loop. A pre-existing parameter row is labeled separately when the commit title quotes an expected output from a test referencing the target. Verify that the example exercises the edited path. The hook never runs test code. See the [draft replay and five behavior checks](benchmarks/draft-warnings.md).

Two narrow refactors can reduce a statement-overlap warning to a silent lead. One uses a bare return in an exception handler inside the function's final loop. The other extracts a fresh, single-use local into the preceding statement, with the original structure recovered by inlining it in an eager expression. These heuristics leave stronger reversal matches intact. They cannot prove Python equivalence or exclude effects from dynamic scope and evaluation order.

Remove the RepoLens entry under `hooks.PreToolUse` in `.claude/settings.local.json` to turn off the warning.

Other MCP clients can call `check_edit_history` with `file_path`, `old_text` and `new_text`. Each entry in `historical_fixes` includes risk, historical path, line and commit ID. High and medium findings include `evidence.diff`, `evidence.test_example` (nullable) and `evidence.suggested_check`. Pass `include_related=true` for low-risk leads. The hook and MCP inspect up to three changed definitions and 12 changes per definition. Shell commands, untracked functions and unparsable edits are outside this check. Evidence strength cannot establish whether a change is safe or a regression.

## Benchmark

Run the [offline Python benchmarks](benchmarks/README.md) on pinned source histories. The [three-arm study](benchmarks/transfer-results.md) compares editing decisions on Humanize and More Itertools. The [40-change replay](benchmarks/commit-replay.md) measures alert frequency on actual integrated edits. Neither replay requires a model account.

## 中文简介

在 `trace` 和 `review` 中可以查看函数改名前的名称、路径和行号。跨文件迁移时如果代码也发生变化，可能出现 `inferred` 标记。请用 `git show` 复核这段历史。推断关联不会直接触发回滚风险提示。

函数改名时若同时增删或修改了文档字符串，唯一匹配会标为 `inferred_rename`。若同次提交删除了疑似旧定义，但证据不足以关联，历史会停在 `partial`，请检查对应提交与第一父提交的差异。`complete` 只表示按当前规则查完，仍可能遗漏大幅重写。

同一次编辑检查里的多个函数共用一个 Git 提交快照。若发现移除包装函数或抽取辅助函数的重构线索，`inferred_refactor` 旁的 `lineage_evidence` 会说明依据。这些关联需要人工复核。

函数改名同时改参数时，保留下来的关键赋值或返回语句可以提示历史不完整。跨文件迁移只改签名注解时，`inferred_annotation_move` 表示推断关联。注解可能影响运行时行为，仍需检查原始提交。

跨文件迁移时同时改名和修改逻辑，如果签名一致、函数体相似，而且原文件中的调用方只改了被调用的名字并新增匹配的导入，可能出现 `inferred_move_rename`。可根据 `lineage_evidence` 回看调用方。推断历史仍标为 `partial`，不会触发回滚告警。

方法换类或移到模块顶层时，`inferred_method_move` 表示接收对象的属性访问和调用改动相符。`lineage_score` 列出结构、参数、调用方和导入的证据分。分值仅适合同一规则内比较，不能换算成正确率。即使满分也需要核对推断关联。

用顶层类 ID 运行 `review`、`trace` 或 `timeline` 可以查看整类历史。类改名或迁移会核对类声明、共同迁移的成员和导入变化。方法与模块函数互转会核对参数和调用位置。推断结果仍为 `partial`，可查看 [dev14 固定样例及复跑方法](benchmarks/lineage-dev14.md)。

方法和模块函数互转时，`inferred_receiver_change` 会给出调用点或类属性绑定证据。结合 `previous_commit`、`previous_path`（省略时沿用当前文件）和 `previous_line` 可定位父提交里的旧定义。即使旧语法导致历史中断，也能用这些信息手动核对。[dev15 五个实例及复跑方法](benchmarks/lineage-dev15.md)

在 Python 仓库根目录执行 `repolens-brain check-edit 文件路径.py`，即可检查当前文件相对 Git HEAD 的变化是否可能撤销历史修复。无需建索引，也不调用模型。输出中的 `partial` 表示只查了部分历史或函数，`skipped` 表示没有可比较的函数。看到 `can_expand` 为真时，可加 `--deep` 扩大查询范围。自动钩子仍使用默认范围。

改陌生函数前，先看它在哪些提交中改过、补丁具体改了什么，以及哪些调用方值得检查。运行上面的 `review` 示例即可在本地复核，无需 API Key。调用关系来自静态索引，不代表实际运行路径。详见 [Click 演示](docs/click-pager-demo.md)和[发布验收清单](docs/RELEASE-0.3.0rc2.md)。

[Release candidate and verification checklist](docs/RELEASE-0.3.0rc2.md) · [MIT License](LICENSE)
