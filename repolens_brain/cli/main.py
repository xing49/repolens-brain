"""CLI entry point for repolens-brain."""

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from repolens_brain import __version__
from repolens_brain.core.lang_profiles import PROFILES
from repolens_brain.core.llm_client import available as llm_available
from repolens_brain.pipelines.scan_pipeline import ScanPipeline
from repolens_brain.pipelines.build_evolution import EvolutionPipeline
from repolens_brain.pipelines.build_decisions import DecisionPipeline
from repolens_brain.core.query_engine import QueryEngine

app = typer.Typer(
    name="repolens-brain",
    help="Engineering Memory Graph System — structured memory for code repositories.",
)
console = Console()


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
    output: str = typer.Option("outputs", "--output", "-o", help="Output directory"),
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

    pipeline = ScanPipeline(repo, Path(output), language=None if lang == "auto" else lang)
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
    output: str = typer.Option("outputs", "--output", "-o", help="Output directory"),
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
    output: str = typer.Option("outputs", "--output", "-o", help="Output directory"),
    max_commits: int = typer.Option(20, "--max-commits", "-n", help="Max commits to analyze"),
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
        console.print("  Running in dry-run mode — no decisions will be extracted.")
        console.print()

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
    output: str = typer.Option("outputs", "--output", "-o", help="Output directory"),
    lang: str = typer.Option("auto", "--lang", "-l", help="Language to parse (auto, python, javascript, typescript, tsx, go, rust)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Run all three pipelines: code graph + evolution + decisions.

    Defaults to --lang auto which detects and parses all supported languages.
    """
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    if lang not in PROFILES and lang != "auto":
        console.print(f"[red]Error:[/red] unknown language '{lang}'. Available: auto, {', '.join(PROFILES)}")
        raise typer.Exit(code=1)

    repo = _check_path(repo_path)
    has_git = (repo / ".git").exists()
    has_llm = llm_available()

    console.print(f"[bold]Full analysis:[/bold] {repo}  [dim](lang: {lang})[/dim]")
    console.print(f"  Git: {'yes' if has_git else 'no'}, LLM: {'yes' if has_llm else 'no (set DEEPSEEK_API_KEY)'}")
    console.print()

    # 1/3: Code graph
    console.print("[bold]1/3 Code Graph...[/bold]")
    scan_pipe = ScanPipeline(repo, Path(output) / "code", language=None if lang == "auto" else lang)
    scan_stats = scan_pipe.run()
    console.print(f"  Nodes: {scan_stats['node_count']}, Edges: {scan_stats['edge_count']}")

    # 2/3: Evolution
    if has_git:
        console.print()
        console.print("[bold]2/3 Evolution...[/bold]")
        evo_pipe = EvolutionPipeline(repo, Path(output) / "evolution")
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
            dec_pipe = DecisionPipeline(repo, Path(output) / "decisions")
            dec_stats = dec_pipe.run()
            console.print(f"  Decisions extracted: {dec_stats['commits_analyzed']}")
        else:
            console.print("[yellow]  Skipped (no LLM API key configured)[/yellow]")
    else:
        console.print()
        console.print("[yellow]3/3 Decisions skipped (not a git repository)[/yellow]")

    console.print()
    console.print("[bold green]All pipelines complete.[/bold green]")
    console.print(f"  Output: [cyan]{output}[/cyan]")

    # Auto-configure MCP for zero-config Claude Code connection
    _setup_mcp(repo, Path(output))


def _gitignore_add(repo: Path, pattern: str) -> None:
    """Add *pattern* to the repo's .gitignore if not already present."""
    gi = repo / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if pattern not in lines:
        lines.append(pattern)
        gi.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _setup_mcp(repo: Path, data_dir: Path) -> None:
    """Generate .claude/mcp.json for zero-config Claude Code connection."""
    import json, sys

    mcp_config = {
        "mcpServers": {
            "repolens": {
                "command": sys.executable,
                "args": ["-u", "-m", "repolens_brain.mcp_server"],
                "env": {
                    "PYTHONUNBUFFERED": "1",
                    "REPOLENS_REPO_PATH": str(repo.resolve()),
                    "REPOLENS_DATA_DIR": str(data_dir.resolve()),
                },
            }
        }
    }

    claude_dir = repo / ".claude"
    claude_dir.mkdir(exist_ok=True)
    config_path = claude_dir / "mcp.json"

    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
            existing.get("mcpServers", {}).update(mcp_config["mcpServers"])
            config_path.write_text(
                json.dumps(existing, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except Exception:
            config_path.write_text(
                json.dumps(mcp_config, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
    else:
        config_path.write_text(
            json.dumps(mcp_config, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    # Ensure .claude/mcp.json is gitignored (contains local paths)
    _gitignore_add(repo, ".claude/mcp.json")

    console.print(f"  [dim]MCP config: [cyan]{config_path}[/cyan][/dim]")


def _load_query_engine(repo_path: str, data_dir: str) -> QueryEngine:
    """Load all three memory layers from persisted data."""
    repo = _check_path(repo_path, require_git=True)
    data = Path(data_dir)
    engine = QueryEngine(repo, data)
    engine.load_all()
    return engine


@app.command()
def ask(
    query: str = typer.Argument(..., help="Search query, e.g. 'order flow' or 'parser'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: str = typer.Option("outputs/full/code", "--data", "-d", help="Directory with graph.json"),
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
        return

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
    data_dir: str = typer.Option("outputs/full/code", "--data", "-d", help="Directory with graph.json"),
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
    data_dir: str = typer.Option("outputs/full/code", "--data", "-d", help="Directory with graph.json"),
):
    """Full cross-layer trace: function → commits → decisions → reasons.

    Traces a code entity through all three memory layers to show not just
    what it does, but when it changed and why.
    """
    from rich.panel import Panel
    from rich.box import ROUNDED

    engine = _load_query_engine(repo_path, data_dir)
    result = engine.trace_decision_chain(node_id)

    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        return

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
            console.print(f"  [bright_green]{d['title']}[/bright_green]")
            if d.get("reason"):
                console.print(f"    [bright_black]Why:[/bright_black] {d['reason']}")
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


@app.command()
def why(
    question: str = typer.Argument(..., help="Question, e.g. 'why was the parser refactored?'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: str = typer.Option("outputs/decisions", "--data", "-d", help="Directory with decisions.md"),
):
    """Query the decision memory: find engineering decisions matching a question."""
    from rich.panel import Panel
    from rich.text import Text
    from rich.box import ROUNDED, HEAVY

    repo = _check_path(repo_path, require_git=True)
    data = Path(data_dir)
    engine = QueryEngine(repo, data)
    engine._load_decisions()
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

        if m["reason"]:
            body_parts.append(f"[bright_black]Why[/bright_black]         [bright_green]{m['reason']}[/bright_green]")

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
def setup_mcp(
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: str = typer.Option("outputs/full", "--data", "-d", help="Path to RepoLens output directory"),
):
    """Generate .claude/mcp.json for zero-config Claude Code connection.

    After running this, Claude Code auto-discovers RepoLens when opening this repo.
    No manual settings.json editing needed — just run this once.
    """
    repo = _check_path(repo_path)
    data = Path(data_dir)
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
