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


@app.command()
def version():
    """Print the version."""
    console.print(f"repolens-brain v{__version__}")
