"""CLI entry point for repolens-brain."""

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from repolens_brain import __version__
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
    repo_path: str = typer.Argument(..., help="Path to the Python repository to scan"),
    output: str = typer.Option("outputs", "--output", "-o", help="Output directory"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Scan a Python codebase and build the engineering memory graph."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    repo = _check_path(repo_path)
    console.print(f"[bold]Scanning:[/bold] {repo}")

    pipeline = ScanPipeline(repo, Path(output))
    stats = pipeline.run()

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
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show debug logs"),
):
    """Run all three pipelines: code graph + evolution + decisions."""
    if verbose:
        logging.basicConfig(level=logging.DEBUG)
    else:
        logging.basicConfig(level=logging.WARNING)

    repo = _check_path(repo_path)
    has_git = (repo / ".git").exists()
    has_llm = llm_available()

    console.print(f"[bold]Full analysis:[/bold] {repo}")
    console.print(f"  Git: {'yes' if has_git else 'no'}, LLM: {'yes' if has_llm else 'no (set DEEPSEEK_API_KEY)'}")
    console.print()

    # 1/3: Code graph
    console.print("[bold]1/3 Code Graph...[/bold]")
    scan_pipe = ScanPipeline(repo, Path(output) / "code")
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
    """Query the code graph: find functions/classes and trace call chains."""
    engine = _load_query_engine(repo_path, data_dir)
    result = engine.ask(query)

    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        return

    console.print(f"[bold]Search:[/bold] '{query}' — {result['total_matches']} match(es)")
    console.print()

    for m in result["matches"]:
        type_color = {"function": "cyan", "class": "yellow", "file": "green"}.get(m["type"], "white")
        console.print(f"  [{type_color}]{m['type']}[/{type_color}] [bold]{m['name']}[/bold]")
        console.print(f"    ID: {m['id']}")
        console.print(f"    File: {m['file']}")
        if m["callers"]:
            console.print(f"    Called by: {', '.join(m['callers'][:5])}")
        if m["callees"]:
            console.print(f"    Calls: {', '.join(m['callees'][:5])}")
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
def why(
    question: str = typer.Argument(..., help="Question, e.g. 'why was the parser refactored?'"),
    repo_path: str = typer.Option(".", "--repo", "-r", help="Path to the repository"),
    data_dir: str = typer.Option("outputs/decisions", "--data", "-d", help="Directory with decisions.md"),
):
    """Query the decision memory: find engineering decisions matching a question."""
    repo = _check_path(repo_path, require_git=True)
    data = Path(data_dir)
    engine = QueryEngine(repo, data)
    engine._load_decisions()
    result = engine.why(question)

    console.print(f"[bold]Why:[/bold] '{question}' — {len(result['matches'])} match(es)")
    console.print()

    if not result["matches"]:
        console.print("[yellow]No matching decisions found. Run 'decisions' first.[/yellow]")
        return

    for i, m in enumerate(result["matches"], 1):
        score_bar = "█" * min(m["score"], 10)
        console.print(f"[bold]Match {i}[/bold] (score: {m['score']}) {score_bar}")
        console.print(f"  [bold cyan]{m['title']}[/bold cyan]")
        if m["context"]:
            console.print(f"  Context: {m['context']}")
        if m["choice"]:
            console.print(f"  Choice: {m['choice']}")
        if m["alternatives"]:
            console.print(f"  Alternatives: {m['alternatives']}")
        if m["reason"]:
            console.print(f"  Reason: {m['reason']}")
        if m["tradeoff"]:
            console.print(f"  Tradeoff: {m['tradeoff']}")
        console.print()


@app.command()
def version():
    """Print the version."""
    console.print(f"repolens-brain v{__version__}")
