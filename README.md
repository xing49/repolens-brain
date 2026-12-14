# RepoLens Brain

Trace a Python function to the Git commits that changed it. Give your coding agent the commit evidence before it edits unfamiliar code.

[![CI](https://github.com/xing49/repolens-brain/actions/workflows/ci.yml/badge.svg)](https://github.com/xing49/repolens-brain/actions/workflows/ci.yml)

## Try it on RepoLens itself

Requires Python 3.10+ and Git. Use a full Git clone so the history is available.

```sh
git clone https://github.com/xing49/repolens-brain.git
cd repolens-brain
python -m pip install .
repolens-brain all . --lang python
repolens-brain trace repolens_brain.core.parser.ASTParser.parse_file
```

Look for `3da9b740` in **Verified Python function changes**. The commit added the early return in `parse_file` for empty input. RepoLens verifies the definition against the commit’s first parent and shows the line number in that revision. Inspect the source directly with `git show 3da9b740 -- repolens_brain/core/parser.py`. The commit describes the change and leaves the author's motivation unspecified.

## Use it in another repository

Run from the root of the repository you want to inspect.

| Command | Use |
| --- | --- |
| `repolens-brain all .` | Build the code and Git indexes under `outputs/full` |
| `repolens-brain ask "parse_file"` | Find symbols, callers, and callees |
| `repolens-brain module "parser.py"` | List commits that touched a file |
| `repolens-brain trace <symbol-id>` | Show verified function changes, file history, and any indexed decision records |
| `repolens-brain visualize outputs/full/code/graph.json` | Export the interactive code graph as an HTML file |

Install the optional grammars with `python -m pip install ".[all-languages]"` from the RepoLens source directory. The code graph supports Python, JavaScript, TypeScript, Go, Rust, C, and C++. Verified function changes currently cover Python definitions at the same path and qualified name. Renames, deletions, and cross-file moves can require separate Git inspection. File history is listed separately.

With a custom output directory, use `--output <directory>` when building and `--data <directory>` when querying or configuring MCP.

## Optional decision summaries

Set `DEEPSEEK_API_KEY` or `OPENAI_API_KEY` in your environment and run:

```sh
repolens-brain all . --with-decisions
repolens-brain why "empty files"
```

Decision extraction sends commit messages, paths, and portions of diffs to the configured LLM. Summaries are model-generated. A rationale appears as the author's words only when the model returns a verbatim excerpt found in the commit message. Missing rationale is shown as unavailable. Commit SHA and subject are included with the indexed sources. PR and issue discussion is outside the current index.

Keyword search works without an API key. Installing `.[semantic]` in the RepoLens source directory enables an optional local embedding model, which can download model weights. Remote embeddings require `REPOLENS_REMOTE_EMBEDDINGS=1` and `OPENAI_API_KEY`. They send query and index text to the configured provider. The HTML graph loads D3 from a CDN.

## Connect a coding agent

For Claude Code, run `repolens-brain setup-mcp` from the indexed repository. This adds RepoLens to the [project's `.mcp.json`](https://code.claude.com/docs/en/mcp). The generated config contains machine-specific paths, so keep it local or substitute portable paths before sharing it.

For other MCP clients, start `repolens-mcp` over stdio. Set `REPOLENS_REPO_PATH` to the repository's absolute path and `REPOLENS_DATA_DIR` to the index's absolute path. Ask the agent to call `trace_decision_chain` with the qualified ID of the function it plans to edit.

## 中文简介

RepoLens 从 Git 历史追溯 Python 函数具体在哪些提交中发生了变化，并通过 CLI 和 MCP 提供查询。初次体验只需运行上面的安装、索引和 `trace` 命令，无需 API Key。决策摘要可选开启，输出会标明提交来源和作者理由是否可查。

[MIT License](LICENSE)
