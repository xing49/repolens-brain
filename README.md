# RepoLens

> **Give AI coding agents long-term memory for your codebase.**

[![Demo](outputs/demo.svg)](https://github.com/repolens/repolens-brain) [![CI](https://github.com/repolens/repolens-brain/actions/workflows/ci.yml/badge.svg)](https://github.com/repolens/repolens-brain/actions/workflows/ci.yml)

---

## The problem

AI coding tools (Cursor, Claude Code, Copilot) can read your files. But they have **zero memory** between sessions. Every time you start a conversation, they've forgotten everything about your codebase — what the architecture looks like, how it evolved, and *why* every decision was made.

## What RepoLens does

RepoLens gives your repository a **persistent memory** that AI agents can query.

```
Without RepoLens           →  AI sees files.
With RepoLens              →  AI understands architecture, history, and decisions.
```

---

## Demo

Ask your repository *why* something exists:

```
$ brain why "skip empty files"
```

```
+----------------------------- Repository Memory ------------------------------+
|                                                                              |
|  "why do we skip empty files?"                                               |
|                                                                              |
+--------------------- 2 answers from 4 indexed decisions ---------------------+

+------------ Match #1  relevance: ########## 28 ------------------------------+
|                                                                              |
|  Skip empty files to avoid AST parse failures                                |
|                                                                              |
|  Context:  ASTParser crashes when encountering empty source files,           |
|              causing CI pipeline failures                                    |
|                                                                              |
|  Decision: Check file content length after stripping whitespace;             |
|              if zero, return empty result immediately                        |
|                                                                              |
|  Why:      Simple and efficient; avoids unnecessary parse overhead           |
|              and potential errors without affecting normal processing        |
|                                                                              |
|  Trade-off: Robustness +  Performance +  Code complexity +                   |
|                                                                              |
|  Alternatives: Check file size before parsing,                               |
|                 Catch parse exceptions and skip,                             |
|                 Modify parser to handle empty input                          |
+------------------------------------------------------------------------------+

+------------------ Match #2  relevance: ###### 12 ----------------------------+
|                                                                              |
|  Add incremental scanning to avoid full re-parses                            |
|                                                                              |
|  Context:  Full repository scans were taking too long on large codebases;    |
|              most files do not change between scans                          |
|                                                                              |
|  Decision: Track file hashes and HEAD commit in state.json;                  |
|              on subsequent scans, diff and only re-parse changed files       |
|                                                                              |
|  Why:      Git diff is the authoritative source of change;                   |
|              state.json is simple, portable, and dramatically reduces        |
|              scan time                                                        |
|                                                                              |
|  Trade-off: Scan speed + (10-100x)  State management complexity +            |
+------------------------------------------------------------------------------+

4 decisions indexed  -  from 156 commits  -  across 12 files
```

This isn't grep. This is the repository **remembering why code exists**.

---

## Three layers of memory

```
Your codebase
    │
    ├─ Space Memory   →  What does the code look like?
    │   Code graph from AST parsing (7 languages)
    │
    ├─ Time Memory    →  How did it get this way?
    │   Git history analysis + commit clustering
    │
    └─ Meaning Memory →  Why was each decision made?
        LLM extracts engineering rationale from commits
```

**The layers are linked.** A single function traces back through its entire history to the original decision that created it:

```
function parse_file
  └─ modified in commit 3da9b74 (2025-03-14)
    └─ because: "skip empty files to avoid AST parse failures in CI"
```

---

## Quick start

```bash
# Install with Python support
pip install -e .

# Add other languages as needed
pip install -e ".[go,rust,javascript,typescript,c,cpp]"

# Set your LLM API key (for the "why" layer)
export DEEPSEEK_API_KEY="sk-your-key"

# Build memory for any repo
repolens-brain all /path/to/repo --output outputs/memory

# Ask it anything
brain why "why was the auth module refactored?"
brain ask "payment processing"
brain module "auth.py"
```

---

## Commands

| Command | Does |
|---------|------|
| `brain why "question"` | Search decisions — "why does this code exist?" |
| `brain ask "query"` | Search code graph + trace call chains |
| `brain module "name"` | Evolution timeline for any file or module |
| `brain scan <repo> -l <lang>` | Build code memory (7 languages supported) |
| `brain evolution <repo>` | Build time memory from git history |
| `brain decisions <repo>` | Extract decision memory via LLM |
| `brain all <repo>` | Build all three layers |
| `brain visualize <graph.json>` | Interactive D3 force graph in browser |

**Languages:** Python, JavaScript, TypeScript, Go, Rust, C, C++

---

## Why now

2026 is the year AI coding agents went mainstream. But every agent shares one crippling limitation: **no long-term memory**.

RepoLens is the memory layer those agents are missing. An agent connected to RepoLens can:
- Understand *why* existing code was written that way
- Know what decisions the team has already debated and ruled out
- Onboard new developers by answering "why?" questions instantly
- Stop suggesting patterns the team already rejected

---

## Roadmap

| Priority | Item | Status |
|----------|------|--------|
| S | `why` — LLM-powered decision search | done |
| S | Three-layer memory (space + time + meaning) | done |
| S | Multi-language support (7 languages) | done |
| S | Incremental scanning (git-diff aware) | done |
| A | MCP server — connect Claude Code / Cursor to repo memory | done |
| A | VSCode extension — hover any function, see its full history | done |
| A | Repository memory timeline visualization | planned |
| B | PR review integration — "what decisions does this PR change?" | planned |

---

*Built for the AI-native development era. Your codebase deserves a memory.*
