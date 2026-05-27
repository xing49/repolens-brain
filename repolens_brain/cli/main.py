"""CLI entry point for repolens-brain."""

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from repolens_brain import __version__
from repolens_brain.pipelines.scan_pipeline import ScanPipeline

app = typer.Typer(
    name="repolens-brain",
    help="Engineering Memory Graph System — structured memory for code repositories.",
)
console = Console()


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

    repo = Path(repo_path)
    if not repo.exists():
        console.print(f"[red]Error:[/red] path not found: {repo_path}")
        raise typer.Exit(code=1)
    if not repo.is_dir():
        console.print(f"[red]Error:[/red] not a directory: {repo_path}")
        raise typer.Exit(code=1)

    console.print(f"[bold]Scanning:[/bold] {repo}")

    pipeline = ScanPipeline(repo, Path(output))
    stats = pipeline.run()

    # Pretty-print results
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
def version():
    """Print the version."""
    console.print(f"repolens-brain v{__version__}")
