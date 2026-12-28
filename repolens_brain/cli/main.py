"""CLI entry point for repolens-brain."""

import json
import logging
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from repolens_brain import __version__
from repolens_brain.core.commit_evidence import get_commit_evidence
from repolens_brain.core.github_evidence import get_github_evidence
from repolens_brain.core.lang_profiles import PROFILES
from repolens_brain.core.llm_client import available as llm_available
from repolens_brain.pipelines.scan_pipeline import ScanPipeline
from repolens_brain.pipelines.build_evolution import EvolutionPipeline
from repolens_brain.pipelines.build_decisions import DecisionPipeline
from repolens_brain.core.query_engine import QueryEngine

app = typer.Typer(
    name="repolens-brain",
    help="Review Python changes with Git evidence and explore code relationships.",
)
console = Console()
DEFAULT_INDEX = "outputs/full"


def _check_path(repo_path: str, require_git: bool = False) -> Path:
    repo = Path(repo_path)
    if not repo.exists():
        console.print(f"[red]Error:[/red] path not found: {repo_path}")
        raise typer.Exit(code=1)
    if not repo.is_dir():
        console.print(f"[red]Error:[/red] not a directory: {repo_path}")
        raise typer.Exit(code=1)
    if require_git and not (repo / ".git").exists():
        console.print(f"[red]Error:[/red] not a git repository: {repo_path}")
        raise typer.Exit(code=1)
    return repo


@app.command()
def scan(
    repo_path: str = typer.Argument(..., help="Path to the repository to scan"),
    output: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Graph directory (default: outputs/full/code in the scanned repository)",
    ),
    lang: str = typer.Option("auto", "--lang", "-l", help="Language to parse (auto, python, javascript, typescript, tsx, go, rust, c, cpp)"),
    incremental: bool = typer.Option(False, "--incremental", "-i", help="Only re-parse files changed since last scan"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Scan a codebase and build the engineering memory graph.

    Defaults to --lang auto which detects and parses all supported languages.
    Use --incremental to only re-analyze files changed since the last scan
    (requires git and a prior full scan in the same output directory).
    """
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    if lang not in PROFILES and lang != "auto":
        console.print(f"[red]Error:[/red] unknown language '{lang}'. Available: auto, {', '.join(PROFILES)}")
        raise typer.Exit(code=1)

    repo = _check_path(repo_path)
    mode = " [dim](incremental)[/dim]" if incremental else ""
    console.print(f"[bold]Scanning:[/bold] {repo}  [dim](lang: {lang})[/dim]{mode}")

    # An explicit --output remains relative to the invoking directory, like --data.
    if output is None:
        output = repo / DEFAULT_INDEX / "code"
    pipeline = ScanPipeline(repo, output, language=None if lang == "auto" else lang)
    stats = pipeline.run(incremental=incremental)

    console.print()
    console.print("[bold green]Scan complete.[/bold green]")
    console.print(f"  Output: [cyan]{output}[/cyan]")

    table = Table(title="Graph Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Nodes", str(stats["node_count"]))
    table.add_row("Edges", str(stats["edge_count"]))
    table.add_row("Orphan nodes", str(stats["orphan_nodes"]))
    table.add_row("Node types", str(stats["node_types"]))
    table.add_row("Edge types", str(stats["edge_types"]))
    console.print(table)


@app.command()
def evolution(
    repo_path: str = typer.Argument(..., help="Path to the git repository"),
    output: str = typer.Option(f"{DEFAULT_INDEX}/evolution", "--output", "-o", help="Output directory"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Extract git history and build the evolution timeline."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    repo = _check_path(repo_path, require_git=True)
    console.print(f"[bold]Extracting history:[/bold] {repo}")

    pipeline = EvolutionPipeline(repo, Path(output))
    stats = pipeline.run()

    console.print()
    console.print("[bold green]Evolution complete.[/bold green]")
    console.print(f"  Output: [cyan]{output}[/cyan]")

    table = Table(title="Evolution Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Total commits", str(stats["total_commits"]))
    table.add_row("Commit clusters", str(stats["clusters"]))
    table.add_row("Files touched", str(stats["files_touched"]))
    table.add_row("Top files", str(stats["top_files"]))
    console.print(table)


@app.command()
def decisions(
    repo_path: str = typer.Argument(..., help="Path to the git repository"),
    output: str = typer.Option(f"{DEFAULT_INDEX}/decisions", "--output", "-o", help="Output directory"),
    max_commits: int = typer.Option(20, "--max-commits", "-n", min=1, help="Max candidate commits to analyze"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Extract engineering decisions from commit history via LLM."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    repo = _check_path(repo_path, require_git=True)

    if not llm_available():
        console.print("[yellow]Warning:[/yellow] No LLM API key configured.")
        console.print("  Set [cyan]DEEPSEEK_API_KEY[/cyan] or [cyan]OPENAI_API_KEY[/cyan] environment variable.")
        raise typer.Exit(code=1)

    console.print(f"[bold]Extracting decisions:[/bold] {repo}")
    console.print(f"  Max commits: {max_commits}")

    pipeline = DecisionPipeline(repo, Path(output), max_commits=max_commits)
    stats = pipeline.run()

    console.print()
    console.print("[bold green]Decision extraction complete.[/bold green]")
    console.print(f"  Output: [cyan]{output}[/cyan]")

    table = Table(title="Decision Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Total commits", str(stats["total_commits"]))
    table.add_row("Decisions extracted", str(stats["commits_analyzed"]))
    table.add_row("LLM available", "yes" if stats["llm_available"] else "no")
    if stats["decisions"]:
        table.add_row("Decisions", ", ".join(stats["decisions"][:5]))
    console.print(table)


@app.command()
def all(
    repo_path: str = typer.Argument(..., help="Path to the repository"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Index directory (default: outputs/full in the repository)"),
    lang: str = typer.Option("auto", "--lang", "-l", help="Language to parse (auto, python, javascript, typescript, tsx, go, rust)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
    include_decisions: bool = typer.Option(False, "--with-decisions", help="Send commit messages and diffs to the configured LLM"),
):
    """Run all three pipelines: code graph + evolution + decisions.

    Defaults to --lang auto which detects and parses all supported languages.
    """
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    repo = _check_path(repo_path)
    _build_index(repo, output if output is not None else repo / DEFAULT_INDEX, lang, include_decisions)


def _build_index(repo: Path, output: Path, lang: str, include_decisions: bool = False) -> None:
    if lang not in PROFILES and lang != "auto":
        console.print(f"[red]Error:[/red] unknown language '{lang}'. Available: auto, {', '.join(PROFILES)}")
        raise typer.Exit(code=1)

    has_git = (repo / ".git").exists()
    has_llm = include_decisions and llm_available()
    if include_decisions and not has_llm:
        console.print("[red]Set DEEPSEEK_API_KEY or OPENAI_API_KEY to use --with-decisions.[/red]")
        raise typer.Exit(code=1)

    console.print(f"[bold]Full analysis:[/bold] {repo}  [dim](lang: {lang})[/dim]")
    console.print(f"  Git: {'yes' if has_git else 'no'}, LLM extraction: {'enabled' if has_llm else 'disabled'}")
    console.print()

    # 1/3: Code graph
    console.print("[bold]1/3 Code Graph...[/bold]")
    scan_pipe = ScanPipeline(repo, output / "code", language=None if lang == "auto" else lang)
    scan_stats = scan_pipe.run()
    console.print(f"  Nodes: {scan_stats['node_count']}, Edges: {scan_stats['edge_count']}")

    # 2/3: Evolution
    if has_git:
        console.print()
        console.print("[bold]2/3 Evolution...[/bold]")
        evo_pipe = EvolutionPipeline(repo, output / "evolution")
        evo_stats = evo_pipe.run()
        console.print(f"  Commits: {evo_stats['total_commits']}, Clusters: {evo_stats['clusters']}")
    else:
        console.print()
        console.print("[yellow]2/3 Evolution skipped (not a git repository)[/yellow]")

    # 3/3: Decisions
    if has_git:
        console.print()
        console.print("[bold]3/3 Decisions...[/bold]")
        if has_llm:
            dec_pipe = DecisionPipeline(repo, output / "decisions")
            dec_stats = dec_pipe.run()
            console.print(f"  Decisions extracted: {dec_stats['commits_analyzed']}")
        else:
            console.print("[yellow]  Skipped (enable with --with-decisions)[/yellow]")
    else:
        console.print()
        console.print("[yellow]3/3 Decisions skipped (not a git repository)[/yellow]")

    console.print()
    console.print("[bold green]All pipelines complete.[/bold green]")
    console.print(f"  Output: [cyan]{output}[/cyan]")


@app.command()
def init(
    repo_path: str = typer.Argument(".", help="Path to a Git repository"),
    output: str = typer.Option(DEFAULT_INDEX, "--output", "-o", help="Index directory relative to the repository"),
    lang: str = typer.Option("auto", "--lang", "-l", help="Language to index"),
    claude: bool = typer.Option(False, "--claude", help="Register the MCP server for Claude Code"),
    review_hook: bool = typer.Option(False, "--review-hook", help="Enable Claude Code's local pre-edit history warning"),
):
    """Build the local index and optionally configure Claude Code."""
    repo = _check_path(repo_path, require_git=True).resolve()
    data = (repo / output).resolve()
    _build_index(repo, data, lang)
    if claude or review_hook:
        _setup_mcp(repo, data)
    if review_hook:
        _setup_review_hook(repo)
    console.print("[green]RepoLens is ready.[/green]")


def _setup_review_hook(repo: Path) -> None:
    config_path = repo / ".claude" / "settings.local.json"
    entry = {
        "matcher": "Edit|Write",
        "hooks": [{
            "type": "command", "command": sys.executable,
            "args": ["-m", "repolens_brain.edit_hook"], "timeout": 15,
        }],
    }
    try:
        config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
        events = config.setdefault("hooks", {}).setdefault("PreToolUse", [])
        if not isinstance(events, list):
            raise ValueError("PreToolUse must be a list.")
        registered = next((
            hook for event in events
            if event.get("matcher") == entry["matcher"]
            for hook in event.get("hooks", [])
            if hook.get("type") == "command" and hook.get("args") == entry["hooks"][0]["args"]
        ), None)
        if registered is None:
            events.append(entry)
        else:
            registered["command"] = sys.executable
    except (ValueError, AttributeError, TypeError, UnicodeError):
        console.print(f"[red]Invalid Claude Code configuration in {config_path}.[/red]")
        raise typer.Exit(code=1)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    console.print(f"  [dim]Review hook: [cyan]{config_path}[/cyan][/dim]")


def _setup_mcp(repo: Path, data_dir: Path) -> None:
    """Add RepoLens to the project's Claude Code MCP configuration."""
    server = {
        "command": sys.executable,
        "args": ["-u", "-m", "repolens_brain.mcp_server"],
        "env": {
            "REPOLENS_REPO_PATH": str(repo.resolve()),
            "REPOLENS_DATA_DIR": str(data_dir.resolve()),
        },
    }
    config_path = repo / ".mcp.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
        config.setdefault("mcpServers", {})["repolens"] = server
    except (ValueError, AttributeError, TypeError, UnicodeError):
        console.print(f"[red]Invalid MCP configuration in {config_path}.[/red]")
        raise typer.Exit(code=1)
    config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    console.print(f"  [dim]MCP config: [cyan]{config_path}[/cyan][/dim]")


def _load_query_engine(repo_path: str, data_dir: Optional[Path]) -> QueryEngine:
    """Load all three memory layers from persisted data."""
    repo = _check_path(repo_path, require_git=True)
    data = data_dir if data_dir is not None else repo / DEFAULT_INDEX
    engine = QueryEngine(repo, data)
    engine.load_all()
    return engine


@app.command()
def ask(
    query: str = typer.Argument(..., help="Search query, e.g. 'order flow' or 'parser'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
    depth: int = typer.Option(3, "--depth", "-n", help="Call chain trace depth"),
):
    """Query the code graph: find functions/classes and trace call chains.
    When cross-layer bindings are available, also shows related engineering decisions."""
    from rich.panel import Panel
    from rich.box import ROUNDED

    engine = _load_query_engine(repo_path, data_dir)
    result = engine.ask(query)

    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(code=1)

    semantic_badge = " [bright_blue]semantic[/bright_blue]" if result.get("semantic") else ""
    console.print(f"[bold]Search:[/bold] '{query}' — {result['total_matches']} match(es){semantic_badge}")
    console.print()

    for m in result["matches"]:
        type_color = {"function": "cyan", "class": "yellow", "file": "green"}.get(m["type"], "white")
        score_str = f" [dim]({m.get('score', 0):.2f})[/dim]" if m.get("score") else ""
        console.print(f"  [{type_color}]{m['type']}[/{type_color}] [bold]{m['name']}[/bold]{score_str}")
        console.print(f"    ID: {m['id']}")
        console.print(f"    File: {m['file']}")
        if m["callers"]:
            console.print(f"    Called by: {', '.join(m['callers'][:5])}")
        if m["callees"]:
            console.print(f"    Calls: {', '.join(m['callees'][:5])}")

        # Show linked decisions
        if m.get("decisions"):
            console.print()
            for d in m["decisions"][:3]:
                console.print(f"    [bright_black]decision:[/bright_black] [bright_green]{d['title']}[/bright_green]")
                if d.get("commit_id"):
                    console.print(f"    [bright_black]commit:[/bright_black]   [dim]{d['commit_id']}[/dim]")

        console.print()

        # Trace call chain for the first match
        if m == result["matches"][0] and m["type"] in ("function", "class"):
            chain = engine.trace_call_chain(m["id"], depth=depth)
            if "error" not in chain:
                console.print("  [bold]Call chain:[/bold]")
                for node in sorted(chain["chain"], key=lambda n: n["depth"]):
                    indent = "    " * (node["depth"] + 1)
                    console.print(f"{indent}└─ [{type_color}]{node['name']}[/{type_color}]")
                console.print()

    # Summary of related decisions
    if result.get("related_decisions"):
        console.print("[bold]Related decisions:[/bold]")
        for d in result["related_decisions"][:5]:
            console.print(f"  [bright_black]→[/bright_black] [bright_green]{d['title']}[/bright_green]")
        console.print()


@app.command()
def module(
    query: str = typer.Argument(..., help="File or module name, e.g. 'parser' or 'graph_builder'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
):
    """Show the evolution timeline for a module (which commits touched it)."""
    engine = _load_query_engine(repo_path, data_dir)
    result = engine.evolution(query)

    console.print(f"[bold]Evolution:[/bold] '{query}' — {result['total_files']} matching file(s)")
    console.print()

    if result["matching_files"]:
        console.print("[bold]Matching files:[/bold]")
        for f in result["matching_files"]:
            console.print(f"  - {f}")
        console.print()

    if result["commits"]:
        table = Table(title=f"Change History")
        table.add_column("Date", style="cyan")
        table.add_column("Commit", style="dim")
        table.add_column("Type", style="yellow")
        table.add_column("Message", style="white")
        for c in result["commits"]:
            table.add_row(c["date"], c["commit_id"], c["type"], c["message"])
        console.print(table)
    else:
        console.print("[yellow]No commit history found for this module.[/yellow]")


@app.command()
def trace(
    node_id: str = typer.Argument(..., help="Fully qualified node ID, e.g. 'repolens_brain.core.parser.ASTParser'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
    accessor: str = typer.Option(None, "--accessor", help="Property getter, setter, or deleter"),
):
    """Full cross-layer trace: function → commits → decisions → reasons.

    Traces a code entity through all three memory layers to show not just
    what it does, but when it changed and why.
    """
    from rich.panel import Panel
    from rich.box import ROUNDED

    engine = _load_query_engine(repo_path, data_dir)
    result = engine.trace_decision_chain(node_id, accessor)

    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(code=1)

    node = result["node"]
    type_color = {"function": "cyan", "class": "yellow", "file": "green"}.get(node["type"], "white")

    console.print()
    console.print(Panel(
        f"[{type_color}]{node['type']}[/{type_color}] [bold white]{node['name']}[/bold white]\n"
        f"[dim]ID: {node['id']}[/dim]\n"
        f"[dim]File: {node['file']}[/dim]",
        title="Cross-layer Trace",
        border_style="bright_blue",
        box=ROUNDED,
    ))

    if result["symbol_changes"]:
        console.print()
        heading = "class" if node["type"] == "class" else "function"
        console.print(f"[bold]Python {heading} history:[/bold]")
        for c in result["symbol_changes"][:10]:
            location = f"{c['path']}:{c['line']}"
            if c.get("previous_path"):
                location = f"{c['previous_path']} → {location}"
            if c.get("previous_name") and c["previous_name"] != c["name"]:
                location += f" ({c['previous_name']} → {c['name']})"
            if c.get("inferred"):
                location += " (inferred history)"
            if c.get("lineage_evidence"):
                location += " " + c["lineage_evidence"]
            if score := c.get("lineage_score"):
                location += f" · evidence {score['points']}/{score['possible']} points"
            if "similarity" in c:
                location += f" · body similarity {c['similarity']:.1%}"
            console.print(
                f"  {c['commit_id'][:12]}  {c['change']} at {escape(location)}  {escape(c['message'])}"
            )
    history = result.get("symbol_history")
    if history and history.get("accessor"):
        console.print(f"  Property accessor: {history['accessor']}")
    if history and history.get("detail"):
        console.print(f"  [yellow]{escape(history['detail'])}[/yellow]")

    # Commits
    if result["commits"]:
        console.print()
        console.print("[bold]Commits touching this file:[/bold]")
        for c in result["commits"][:10]:
            type_style = {"feature": "green", "fix": "yellow", "refactor": "cyan"}.get(c["type"], "white")
            console.print(f"  [dim]{c['date']}[/dim] [{type_style}]{c['type']}[/{type_style}] [bright_black]{c['commit_id']}[/bright_black] {c['message']}")

    # Decisions from commits
    if result["decisions_from_commits"]:
        console.print()
        console.print("[bold]Decisions from these commits:[/bold]")
        for d in result["decisions_from_commits"]:
            console.print(f"  [bright_green]{escape(d['title'])}[/bright_green] ({d['commit_id']})")
            if d["rationale_status"] == "commit_quote":
                console.print(f"    Author's commit message: {escape(d['reason'])}")
            elif d.get("reason"):
                console.print(f"    Unverified rationale (older index): {escape(d['reason'])}")
            else:
                console.print("    Author's rationale unavailable.")
            if d.get("tradeoff"):
                console.print(f"    [bright_black]Trade-off:[/bright_black] [yellow]{d['tradeoff']}[/yellow]")
            console.print()

    # Direct decisions
    if result["direct_decisions"]:
        console.print()
        console.print("[bold]Directly linked decisions:[/bold]")
        for d in result["direct_decisions"]:
            console.print(f"  [bright_green]{d['title']}[/bright_green]")
            console.print()

    if not result["commits"] and not result["decisions_from_commits"] and not result["direct_decisions"]:
        console.print()
        console.print("[yellow]No cross-layer data found for this node.[/yellow]")
        console.print("Run [bold]repolens-brain all[/bold] to build all memory layers first.")

    console.print()


def _print_evidence_text(text: str) -> None:
    safe_text = "".join(
        char if char.isprintable() or char in "\n\t" else repr(char)[1:-1]
        for char in text
    )
    typer.echo(safe_text, nl=not safe_text.endswith("\n"))


@app.command("check-edit")
def check_edit(
    file_path: str = typer.Argument(..., help="Python file relative to --repo"),
    repo_path: Path = typer.Option(Path("."), "--repo", "-r", help="Git working directory"),
    old: Optional[str] = typer.Option(None, "--old", help="Exact text in the working file"),
    new: Optional[str] = typer.Option(None, "--new", help="Proposed replacement, including indentation"),
    replace_all: bool = typer.Option(False, "--replace-all", help="Replace every exact occurrence"),
    include_related: bool = typer.Option(False, "--include-related", help="Also list low-risk history leads"),
    deep: bool = typer.Option(False, "--deep", help="Inspect up to 12 functions and 50 changes each"),
    as_json: bool = typer.Option(False, "--json", help="Print the structured inspection result"),
):
    """Check a working file against HEAD, or preview --old and --new without editing it."""
    from repolens_brain.edit_hook import format_warnings, inspect_edit

    if (old is None) != (new is None) or (old is None and replace_all):
        message = "Use --old and --new together. --replace-all requires this pair."
        typer.echo(json.dumps({"error": message}) if as_json else message)
        raise typer.Exit(code=2)
    event = {
        "cwd": str(repo_path), "tool_name": "Edit",
        "tool_input": {"file_path": file_path, "old_string": old, "new_string": new,
                       "replace_all": replace_all},
    }
    report = inspect_edit(event, include_related=include_related, from_head=old is None, deep=deep)
    if as_json:
        typer.echo(json.dumps(report))
    else:
        mode = "HEAD to working file" if old is None else "Proposed replacement"
        _print_evidence_text(f"{mode} [{report['status']}] · {report['checked']} function(s) checked")
        for detail in report["details"]:
            _print_evidence_text(detail)
        for node_id, count in report.get("isolated_revisions", {}).items():
            _print_evidence_text(f"{node_id} · excluded unrelated Python 2 syntax in {count} revision(s).")
        if report["can_expand"]:
            _print_evidence_text("Run again with --deep to check more functions or older changes.")
        findings = report["historical_fixes"]
        message = format_warnings(findings)
        if message:
            _print_evidence_text(message)
        elif report["checked"] and report["status"] != "unavailable":
            _print_evidence_text("No warning in the inspected history. Verify behavior with tests.")
        for item in findings:
            if item["risk"] == "low":
                _print_evidence_text(f"[low] {item['node_id']} · {item['commit_id']}")
    if report["status"] == "unavailable":
        raise typer.Exit(code=1)


def _print_review_paths(paths: dict):
    _print_evidence_text(f"\nSource paths ({paths['status']})")
    if paths["status"] == "unavailable":
        _print_evidence_text(paths["detail"])
        return
    _print_evidence_text(f"Git {paths['revision']}\n{paths['scope']}")
    if paths.get("coverage_scope"):
        _print_evidence_text(paths["coverage_scope"])
    for row in [paths["target"], *paths["uses"]]:
        kind = paths["kind"] if "sites" in row else "target"
        _print_evidence_text(f"\n{kind} {row['id']}  ({row['file']}:{row['line']})")
        for op in row.get("operations", []):
            handlers = ", ".join(map(str, op["handlers"])) or "none"
            cleanup = ", ".join(map(str, op["cleanup"])) or "none"
            _print_evidence_text(
                f"  L{op['line']} {op['operation']}  (except: {handlers}, finally body: {cleanup})"
            )
        if row.get("operations_truncated"):
            _print_evidence_text("  [Operation preview truncated]")
        for site in ([row["check"]] if "check" in row else row.get("sites", [])):
            label = "Check" if "check" in row else "Site"
            _print_evidence_text(f"  {label} L{site['line']}")
            for guard in site.get("guards", []):
                suffix = "..." if guard.get("truncated") else ""
                _print_evidence_text(f"    L{guard['line']} {guard['condition']}{suffix} -> {guard['when']}")
            if site.get("guards_truncated"):
                _print_evidence_text("    [Earlier guards omitted]")
        if row.get("total_sites", 0) > len(row.get("sites", [])):
            _print_evidence_text("  [More sites omitted]")
        for line in row["lines"]:
            marker = ">" if line["line"] == row.get("check", {}).get("line") else " "
            status = f" [{line['coverage']}]" if "coverage" in line else ""
            suffix = "..." if line.get("truncated") else ""
            _print_evidence_text(f"{marker}{line['line']:5}{status}  {line['text']}{suffix}")
        if row["truncated"]:
            _print_evidence_text("  [Source preview truncated]")
    for name in paths["unresolved"]:
        _print_evidence_text(f"  Unresolved site: {name}")
    if paths["omitted_uses"]:
        _print_evidence_text(f"  Additional uses omitted: {paths['omitted_uses']}")


@app.command()
def review(
    node_id: str = typer.Argument(..., help="Qualified Python function, method or top-level class ID"),
    repo_path: Path = typer.Option(Path("."), "--repo", "-r", help="Git repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory"),
    accessor: Optional[str] = typer.Option(None, "--accessor", help="getter, setter, or deleter"),
    limit: int = typer.Option(3, "--limit", "-n", help="Recent symbol changes (1-5)"),
    as_json: bool = typer.Option(False, "--json", help="Emit one machine-readable JSON object"),
    match: Optional[str] = typer.Option(None, "--match", help="Find a literal in Git subjects or changed lines"),
    include_paths: bool = typer.Option(False, "--paths", help="Inspect HEAD guards, exits and fallbacks"),
    coverage_file: Optional[Path] = typer.Option(None, "--coverage", help="Coverage JSON from an isolated test"),
    check_line: Optional[int] = typer.Option(None, "--check-line", help="Highlight a target body line at HEAD"),
):
    """Review Git evidence for a Python function, method or top-level class locally."""
    from repolens_brain.core.review_context import build_review_context

    coverage = None
    if coverage_file is not None:
        try:
            coverage = json.loads(coverage_file.read_text(encoding="utf-8-sig"))
            if not isinstance(coverage, dict):
                raise ValueError
        except (OSError, ValueError, RecursionError):
            message = "Cannot read coverage JSON. Supply a valid coverage report."
            typer.echo(json.dumps({"error": message}) if as_json else message)
            raise typer.Exit(code=1)
    packet = build_review_context(
        repo_path, node_id, data_dir=data_dir, accessor=accessor, limit=limit, match=match,
        include_paths=include_paths, coverage=coverage, check_line=check_line,
    )
    if as_json:
        typer.echo(json.dumps(packet))
    if "error" in packet:
        if not as_json:
            _print_evidence_text(packet["error"])
        raise typer.Exit(code=1)
    history = packet["history"]
    if not as_json:
        _print_evidence_text(f"{node_id}  [{packet['node']['file']}]")
        _print_evidence_text(packet["scope"])
        for label in ("callers", "callees"):
            group = packet[label]
            rows = group["items"]
            _print_evidence_text(f"\nStatic {label} ({len(rows)}/{group['total']})")
            for row in rows:
                _print_evidence_text(f"  {row['id']}  ({row['file'] or 'unresolved'})")
        if paths := packet.get("paths"):
            _print_review_paths(paths)
        role = f" ({history['accessor']})" if history["accessor"] else ""
        _print_evidence_text(f"\nGit changes{role}: {history['status']}")
        if history.get("detail"):
            _print_evidence_text(history["detail"])
        if focus := packet.get("focus"):
            _print_evidence_text(
                f"Focus {focus['term']!r}: {focus['matching_changes_found']} match(es) "
                f"across {focus['verified_changes_searched']} verified change(s)."
            )
            if focus["search_incomplete"]:
                _print_evidence_text("Search may be incomplete. Inspect Git history for earlier or omitted evidence.")
            if focus.get("inferred_changes_searched"):
                _print_evidence_text(f"Also searched {focus['inferred_changes_searched']} inferred change(s).")
            if not focus["matching_changes_found"]:
                _print_evidence_text("No literal match. Try another token or inspect unfiltered history.")
        for row in packet["changes"]:
            if row.get("inferred"):
                _print_evidence_text("Inferred history. Verify the proposed connection in Git.")
            if row.get("lineage_evidence"):
                _print_evidence_text(row["lineage_evidence"])
            if score := row.get("lineage_score"):
                parts = ", ".join(f"{k} {v}" for k, v in score["components"].items())
                _print_evidence_text(f"Evidence {score['points']}/{score['possible']} points ({parts})")
            if "similarity" in row:
                _print_evidence_text(f"Body similarity {row['similarity']:.1%}")
            _print_evidence_text(
                f"\n{row['commit_id']}  {row['date']}  {row['change']}  {row['path']}:{row['line']}"
            )
            if row.get("previous_path"):
                _print_evidence_text(f"Moved from {row['previous_path']}")
            if row.get("previous_name") and row["previous_name"] != row["name"]:
                _print_evidence_text(f"Name: {row['previous_name']} → {row['name']}")
            _print_evidence_text(row["message"])
            _print_evidence_text(row["patch"])
            if row["message_truncated"] or row["patch_truncated"]:
                _print_evidence_text(f"[Preview incomplete. Inspect git show {row['commit_id']}]")
    if history["status"] == "unavailable":
        raise typer.Exit(code=1)


@app.command()
def evidence(
    commit_id: str = typer.Argument(..., help="Commit SHA from a history trace"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    github: bool = typer.Option(False, "--github", help="Fetch associated PR, issue, and cited comment evidence"),
):
    """Show a commit's original message and GitHub references."""
    repo = _check_path(repo_path, require_git=True)
    result = get_commit_evidence(repo, commit_id)
    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(code=1)

    typer.echo(f"Commit {result['commit_id']}")
    if result["commit_url"]:
        typer.echo(result["commit_url"])
    typer.echo()
    _print_evidence_text(result["message"])
    if result["references"]:
        typer.echo("\nGitHub references from the commit message")
        for reference in result["references"]:
            typer.echo(f"  {reference['url']} ({reference['source'].replace('_', ' ')})")

    if github:
        remote = get_github_evidence(repo, result["commit_id"])
        if "error" in remote:
            console.print(f"[red]{remote['error']}[/red]")
            raise typer.Exit(code=1)
        for kind, sources in [("Pull request", remote["pull_requests"]), ("Issue", remote["issues"])]:
            for source in sources:
                _print_evidence_text(f"\n{kind} {source['url']}\n{source['title']}")
                _print_evidence_text(source["body"])
        for source in remote["comments"]:
            kind = source["kind"].replace("_", " ").capitalize()
            author = source["author"] or "unknown author"
            _print_evidence_text(f"\n{kind} by {author} · {source['url']}")
            _print_evidence_text(source["body"])
        if remote["status"] == "unknown":
            typer.echo("\nNo associated PR or linked issue was found. Discussion evidence is unknown.")
        for error in remote["errors"]:
            status_code = f" (HTTP {error['status_code']})" if "status_code" in error else ""
            typer.echo(f"\n{error['message']}{status_code} {error['url']}", err=True)
        if remote["truncated"]:
            typer.echo("\nShowing up to five PRs, five issues, and five linked discussion entries.")
        if remote["status"] == "unavailable":
            raise typer.Exit(code=1)


@app.command()
def why(
    question: str = typer.Argument(..., help="Question, e.g. 'why was the parser refactored?'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
):
    """Query the decision memory: find engineering decisions matching a question."""
    from rich.panel import Panel
    from rich.text import Text
    from rich.box import ROUNDED, HEAVY

    engine = _load_query_engine(repo_path, data_dir)
    result = engine.why(question)

    if not result["matches"]:
        console.print()
        console.print(Panel(
            "[dim]No matching decisions found.[/dim]\n"
            "Run [bold]repolens-brain decisions[/bold] to build the decision memory first.",
            title="Repository Memory",
            border_style="yellow",
            box=ROUNDED,
        ))
        return

    # ── Header ───────────────────────────────────────────────────────────
    semantic_badge = " [bright_blue]semantic[/bright_blue]" if result.get("semantic") else ""
    console.print()
    console.print(Panel(
        f"[bold white]{question}[/bold white]",
        title=f"Repository Memory{semantic_badge}",
        subtitle=f"{len(result['matches'])} answer(s) from {len(engine.decisions)} indexed decisions",
        border_style="bright_blue",
        padding=(1, 2),
        box=HEAVY,
    ))

    # ── Matches ──────────────────────────────────────────────────────────
    max_score = max(m["score"] for m in result["matches"]) if result["matches"] else 1

    for i, m in enumerate(result["matches"], 1):
        # Normalised 0-1 for bar width
        norm = m["score"] / max(max_score, 1)
        bar_width = int(norm * 20)
        bar_empty = 20 - bar_width

        # Gradient bar: bright_blue → cyan → dim
        bar = ""
        if bar_width > 14:
            bar += f"[bright_blue]{'━' * (bar_width - 14)}[/]"
            bar += f"[cyan]{'━' * 7}[/]"
            bar += f"[bright_black]{'━' * 7}[/]"
        elif bar_width > 7:
            bar += f"[cyan]{'━' * (bar_width - 7)}[/]"
            bar += f"[bright_black]{'━' * 7}[/]"
        else:
            bar += f"[bright_black]{'━' * bar_width}[/]"
        bar += f"[bright_black]{'━' * bar_empty}[/]"

        header = Text.assemble(
            (f"#{i}", "bold bright_blue"),
            ("  ", ""),
            (bar, ""),
            (f" {m['score']}", "dim"),
        )

        body_parts = []

        if m["title"]:
            body_parts.append(f"[bold white]{m['title']}[/bold white]")

        if m["context"]:
            body_parts.append(f"[bright_black]Context[/bright_black]     {m['context']}")

        if m["choice"]:
            body_parts.append(f"[bright_black]Decision[/bright_black]    [white]{m['choice']}[/white]")

        for source in m["sources"]:
            body_parts.append(f"[bright_black]Commit[/bright_black]      {source['commit_id']} {escape(source['commit_subject'])}")
        if m["rationale_status"] == "commit_quote":
            body_parts.append(f"[bright_black]Author's words[/bright_black]  {escape(m['reason'])}")
        elif m["reason"]:
            body_parts.append(f"[bright_black]Unverified rationale[/bright_black]  {escape(m['reason'])}")
        else:
            body_parts.append("[dim]Author's rationale unavailable.[/dim]")

        if m["tradeoff"]:
            body_parts.append(f"[bright_black]Trade-off[/bright_black]   [yellow]{m['tradeoff']}[/yellow]")

        if m["alternatives"]:
            body_parts.append(f"[bright_black]Alternatives[/bright_black] [italic dim]{m['alternatives']}[/italic dim]")

        # Join with single newlines (no blank lines between fields)
        body = "\n".join(body_parts)

        console.print(Panel(
            body,
            title=header,
            border_style="bright_black",
            padding=(1, 2),
            box=ROUNDED,
        ))

    # ── Footer ───────────────────────────────────────────────────────────
    console.print(
        f"  [bright_black]{len(engine.decisions)} decisions indexed[/bright_black]"
        f"  [dim]—[/dim]"
        f"  [bright_black]from {len(engine.events)} commits[/bright_black]"
        f"  [dim]—[/dim]"
        f"  [bright_black]across {len(engine.file_to_commits)} files[/bright_black]"
    )
    console.print()


@app.command()
def visualize(
    graph_json: str = typer.Argument(..., help="Path to graph.json"),
    output: str = typer.Option("graph.html", "--output", "-o", help="Output HTML file"),
    title: str = typer.Option("", "--title", "-t", help="Page title (defaults to parent dir name)"),
):
    """Generate an interactive D3.js visualization from an existing graph.json."""
    gpath = Path(graph_json)
    if not gpath.exists():
        console.print(f"[red]Error:[/red] file not found: {graph_json}")
        raise typer.Exit(code=1)

    out = Path(output)
    from repolens_brain.core.visualizer import generate_html as gen
    gen(gpath, out, title=title or None)
    console.print(f"[bold green]Visualization:[/bold green] [cyan]{out}[/cyan]")


@app.command()
def timeline(
    node_id: str = typer.Argument(..., help="Qualified Python function, method or top-level class ID"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="HTML file (default: timeline.html in the index)"),
    accessor: str = typer.Option(None, "--accessor", help="Property getter, setter, or deleter"),
):
    """Export a standalone Python history timeline with inference labels."""
    engine = _load_query_engine(repo_path, data_dir)
    result = engine.trace_decision_chain(node_id, accessor, include_patch=True)
    if "error" in result or result.get("symbol_history") is None:
        console.print(escape(result.get("error", "Timeline requires a Python function, method or top-level class.")))
        raise typer.Exit(code=1)

    from repolens_brain.core.timeline import write_timeline

    output = output if output is not None else engine.data_dir / "timeline.html"
    write_timeline(engine.repo_path, result, output)
    console.print(f"[green]Timeline written to[/green] {escape(str(output.resolve()))}")


@app.command()
def setup_mcp(
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: Optional[Path] = typer.Option(None, "--data", "-d", help="Index directory (default: outputs/full in the repository)"),
):
    """Register RepoLens in the project's Claude Code .mcp.json."""
    repo = _check_path(repo_path)
    data = data_dir if data_dir is not None else repo / DEFAULT_INDEX
    _setup_mcp(repo, data)
    console.print()
    console.print("[bold green]MCP configured.[/bold green]")
    console.print(f"  Repo: [dim]{repo.resolve()}[/dim]")
    console.print(f"  Data: [dim]{data.resolve()}[/dim]")
    console.print()
    console.print("[dim]Claude Code will auto-discover RepoLens when opening this repo.[/dim]")


@app.command()
def version():
    """Print the version."""
    console.print(f"repolens-brain v{__version__}")
