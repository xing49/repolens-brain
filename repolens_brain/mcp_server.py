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
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from repolens_brain.core.query_engine import QueryEngine

_ENV_REPO = "REPOLENS_REPO_PATH"
_ENV_DATA = "REPOLENS_DATA_DIR"

mcp = FastMCP("repolens-brain")

# Simple cache — one engine per data_dir
_ENGINE: QueryEngine | None = None
_ENGINE_KEY: tuple[str, str] | None = None


def _get_engine() -> QueryEngine:
    """Get or create the QueryEngine, cached by repo + data dir."""
    global _ENGINE, _ENGINE_KEY
    rp = os.getenv(_ENV_REPO, str(Path.cwd()))
    dp = os.getenv(_ENV_DATA, rp)
    key = (rp, dp)
    if _ENGINE is not None and _ENGINE_KEY == key:
        return _ENGINE
    _ENGINE = QueryEngine(Path(rp), Path(dp)).load_all()
    _ENGINE_KEY = key
    return _ENGINE


@mcp.tool()
def ask_code(query: str) -> dict:
    """[local] Search the code structure graph for functions, classes, or files.

    Finds code entities matching the query and returns their callers and
    callees. Use this to understand how code is connected.

    Runs entirely locally — no data leaves the machine.
    """
    engine = _get_engine()
    result = engine.ask(query)
    if "error" in result:
        return {"error": result["error"]}
    return {
        "matches": result["matches"],
        "total_matches": result["total_matches"],
    }


@mcp.tool()
def ask_why(question: str) -> dict:
    """[local] Search engineering decisions to understand WHY code exists.

    Queries the decision memory extracted from git history — trade-offs,
    alternatives considered, and reasons behind architectural choices.

    Runs entirely locally — no data leaves the machine.
    """
    engine = _get_engine()
    engine._load_decisions()
    result = engine.why(question)
    return {"matches": result["matches"]}


@mcp.tool()
def get_module_history(module: str) -> dict:
    """[local] Get the git evolution timeline for a file or module.

    Shows every commit that touched matching files — when changes happened,
    what type they were, and the commit messages.

    Runs entirely locally — no data leaves the machine.
    """
    engine = _get_engine()
    result = engine.evolution(module)
    return {
        "matching_files": result["matching_files"],
        "total_files": result["total_files"],
        "commits": result["commits"],
    }


@mcp.tool()
def trace_call_chain(node_id: str, depth: int = 3) -> dict:
    """[local] Trace the call chain from a function through its callees.

    Follows CALLS edges in the code graph to show the full call tree
    starting from a specific function or class node.

    Runs entirely locally — no data leaves the machine.
    """
    engine = _get_engine()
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
def trace_decision_chain(node_id: str) -> dict:
    """[local] Full cross-layer trace: function -> commits -> decisions -> reasons.

    The signature "repository cognition graph" query. Given a code node,
    traces through all three memory layers to show not just what the code
    does, but when it changed, why those changes were made, and what
    trade-offs the team considered.

    Runs entirely locally — no data leaves the machine.
    """
    engine = _get_engine()
    return engine.trace_decision_chain(node_id)


def main():
    """Entry point for repolens-mcp console script."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
