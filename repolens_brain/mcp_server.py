"""MCP Server — connect Claude Code / Cursor to RepoLens memory.

Exposes the three-layer memory (Space/Time/Meaning) as MCP tools that
AI coding agents can call directly.

Privacy: All queries run entirely locally. Code graph, git history, and
decision data are read from local files — nothing is sent to any external
API during queries. The only network call is during `repolens-brain decisions`
(one-time batch extraction of decisions from commit diffs via LLM API).

Usage:
    repolens-mcp                          # uses env vars
    REPOLENS_REPO_PATH=/repo repolens-mcp  # explicit repo
    python -m repolens_brain.mcp_server    # module form
"""

import os
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Context

from repolens_brain.core.query_engine import QueryEngine

_ENV_REPO = "REPOLENS_REPO_PATH"
_ENV_DATA = "REPOLENS_DATA_DIR"


@dataclass
class _State:
    repo_path: Path
    data_dir: Path
    engine: QueryEngine | None = None


@asynccontextmanager
async def lifespan(server: FastMCP) -> AsyncIterator[_State]:
    repo = os.getenv(_ENV_REPO, "")
    data = os.getenv(_ENV_DATA, "")
    if repo:
        state = _State(
            repo_path=Path(repo).resolve(),
            data_dir=Path(data).resolve() if data else Path(repo).resolve(),
        )
    else:
        state = _State(repo_path=Path.cwd(), data_dir=Path.cwd())
    yield state


def _get_engine(ctx: Context, repo_path: str, data_dir: str) -> QueryEngine:
    """Load the QueryEngine, reusing cached instance when paths match."""
    state: _State = ctx.request_context.lifespan_context

    rp = Path(repo_path).resolve() if repo_path else state.repo_path
    dp = Path(data_dir).resolve() if data_dir else state.data_dir

    if state.engine is not None and state.repo_path == rp and state.data_dir == dp:
        return state.engine

    state.repo_path = rp
    state.data_dir = dp
    state.engine = QueryEngine(rp, dp).load_all()
    return state.engine


mcp = FastMCP("repolens-brain", lifespan=lifespan)


@mcp.tool()
def ask_code(
    ctx: Context,
    query: str,
    repo_path: str = "",
    data_dir: str = ""
) -> dict:
    """[local] Search the code structure graph for functions, classes, or files.

    Finds code entities matching the query and returns their callers and
    callees. Use this to understand how code is connected — who calls
    what, import relationships, and the structural layout.

    Runs entirely locally — no data leaves the machine.

    Args:
        query: Search term — function name, class name, or keyword
        repo_path: Path to the repository (uses REPOLENS_REPO_PATH env if empty)
        data_dir: Path to scan output with graph.json (uses REPOLENS_DATA_DIR env if empty)
    """
    engine = _get_engine(ctx, repo_path, data_dir)
    result = engine.ask(query)
    if "error" in result:
        return {"error": result["error"]}
    return {
        "matches": result["matches"],
        "total_matches": result["total_matches"],
    }


@mcp.tool()
def ask_why(
    ctx: Context,
    question: str,
    repo_path: str = "",
    data_dir: str = "",
) -> dict:
    """[local] Search engineering decisions to understand WHY code exists.

    Queries the decision memory extracted from git history — trade-offs,
    alternatives considered, and reasons behind architectural choices.

    Runs entirely locally — no data leaves the machine.

    Args:
        question: Natural language question, e.g. "why was the parser refactored?"
        repo_path: Path to the repository (uses REPOLENS_REPO_PATH env if empty)
        data_dir: Path to decisions output with decisions.md
    """
    engine = _get_engine(ctx, repo_path, data_dir)
    engine._load_decisions()
    result = engine.why(question)
    return {
        "matches": result["matches"],
    }


@mcp.tool()
def get_module_history(
    ctx: Context,
    module: str,
    repo_path: str = "",
    data_dir: str = "",
) -> dict:
    """[local] Get the git evolution timeline for a file or module.

    Shows every commit that touched matching files — when changes happened,
    what type they were (feature/fix/refactor), and the commit messages.

    Runs entirely locally — no data leaves the machine.

    Args:
        module: File or module name to look up, e.g. "parser" or "graph_builder"
        repo_path: Path to the repository (uses REPOLENS_REPO_PATH env if empty)
        data_dir: Path to scan output directory
    """
    engine = _get_engine(ctx, repo_path, data_dir)
    result = engine.evolution(module)
    return {
        "matching_files": result["matching_files"],
        "total_files": result["total_files"],
        "commits": result["commits"],
    }


@mcp.tool()
def trace_call_chain(
    ctx: Context,
    node_id: str,
    depth: int = 3,
    repo_path: str = "",
    data_dir: str = "",
) -> dict:
    """[local] Trace the call chain from a function through its callees.

    Follows CALLS edges in the code graph to show the full call tree
    starting from a specific function or class node.

    Runs entirely locally — no data leaves the machine.

    Args:
        node_id: Fully qualified node ID, e.g. "pkg.module.func_name"
        depth: How many levels deep to trace (default 3, max 5)
        repo_path: Path to the repository (uses REPOLENS_REPO_PATH env if empty)
        data_dir: Path to scan output with graph.json
    """
    engine = _get_engine(ctx, repo_path, data_dir)
    depth = min(depth, 5)
    result = engine.trace_call_chain(node_id, depth=depth)
    if "error" in result:
        return {"error": result["error"]}
    return {
        "root": result["root"],
        "depth": result["depth"],
        "chain": result["chain"],
    }


@mcp.tool()
def trace_decision_chain(
    ctx: Context,
    node_id: str,
    repo_path: str = "",
    data_dir: str = "",
) -> dict:
    """[local] Full cross-layer trace: function -> commits -> decisions -> reasons.

    The signature "repository cognition graph" query. Given a code node,
    traces through all three memory layers to show not just what the code
    does, but when it changed, why those changes were made, and what
    trade-offs the team considered.

    Runs entirely locally — no data leaves the machine.

    Args:
        node_id: Fully qualified node ID, e.g. "pkg.module.func_name"
        repo_path: Path to the repository (uses REPOLENS_REPO_PATH env if empty)
        data_dir: Path to scan output with graph.json, bindings.json, decisions.md
    """
    engine = _get_engine(ctx, repo_path, data_dir)
    result = engine.trace_decision_chain(node_id)
    return result


def main():
    """Entry point for repolens-mcp console script."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
