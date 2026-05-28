"""Generate terminal demo output for README.

Renders the `brain why` experience as an SVG that can be embedded
directly in the README or converted to a GIF.
"""
import io
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.box import ROUNDED


def render_demo():
    """Render a demo of `brain why` showing decision memory retrieval."""
    # Use StringIO to avoid GBK encoding issues on Windows terminals
    buf = io.StringIO()
    console = Console(file=buf, width=80, record=True, force_terminal=True, color_system="truecolor")

    # Simulate the why command experience
    console.print()
    console.print("[bold white]$[/] [bold bright_cyan]brain why[/] [dim]\"skip empty files\"[/]")
    console.print()

    # Main question panel
    console.print(Panel(
        "[bold white]\"why do we skip empty files?\"[/bold white]",
        title="[bright_blue]Repository Memory[/]",
        subtitle="[dim]2 answers from 4 indexed decisions[/]",
        border_style="bright_blue",
        padding=(1, 2),
        box=ROUNDED,
    ))

    # Match 1
    header1 = Text.assemble(
        ("Match ", "dim"),
        ("#1", "bold white"),
        ("  relevance: ", "dim"),
        ("[bright_green]##########[/]"),
        (" 28", "dim"),
    )

    console.print(Panel(
        "\n".join([
            "[bold bright_cyan]Skip empty files to avoid AST parse failures[/bold bright_cyan]",
            "",
            "[dim]Context:[/dim]  ASTParser crashes when encountering empty source files,",
            "            causing CI pipeline failures",
            "",
            "[dim]Decision:[/dim] [white]Check file content length after stripping whitespace;[/white]",
            "            [white]if zero, return empty result immediately[/white]",
            "",
            "[dim]Why:[/dim]      [bright_green]Simple and efficient; avoids unnecessary parse overhead[/bright_green]",
            "            [bright_green]and potential errors without affecting normal processing[/bright_green]",
            "",
            "[dim]Trade-off:[/dim] [yellow]Robustness +  Performance +  Code complexity +[/yellow]",
            "",
            "[dim]Alternatives:[/dim] [italic]Check file size before parsing,[/]",
            "               [italic]Catch parse exceptions and skip,[/]",
            "               [italic]Modify parser to handle empty input[/]",
        ]),
        title=header1,
        border_style="dim bright_black",
        padding=(1, 2),
        box=ROUNDED,
    ))
    console.print()

    # Match 2
    header2 = Text.assemble(
        ("Match ", "dim"),
        ("#2", "bold white"),
        ("  relevance: ", "dim"),
        ("[green]######[/]"),
        (" 12", "dim"),
    )

    console.print(Panel(
        "\n".join([
            "[bold bright_cyan]Add incremental scanning to avoid full re-parses[/bold bright_cyan]",
            "",
            "[dim]Context:[/dim]  Full repository scans were taking too long on large codebases;",
            "            most files do not change between scans",
            "",
            "[dim]Decision:[/dim] [white]Track file hashes and HEAD commit in state.json;[/white]",
            "            [white]on subsequent scans, diff and only re-parse changed files[/white]",
            "",
            "[dim]Why:[/dim]      [bright_green]Git diff is the authoritative source of change;[/bright_green]",
            "            [bright_green]state.json is simple, portable, and dramatically reduces scan time[/bright_green]",
            "",
            "[dim]Trade-off:[/dim] [yellow]Scan speed + (10-100x)  State management complexity +[/yellow]",
        ]),
        title=header2,
        border_style="dim bright_black",
        padding=(1, 2),
        box=ROUNDED,
    ))
    console.print()

    # Footer
    console.print("[dim]4 decisions indexed  -  from 156 commits  -  across 12 files[/dim]")
    console.print()

    return console, buf


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", choices=["svg", "html", "text"], default="svg")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    console, buf = render_demo()

    # Print to stdout
    try:
        print(buf.getvalue())
    except UnicodeEncodeError:
        print(buf.getvalue().encode("ascii", errors="replace").decode("ascii"))

    if args.format == "svg":
        path = args.output or "outputs/demo.svg"
        console.save_svg(path, title="RepoLens - Repository Memory Demo")
        print(f"\nSaved SVG to {path}")
    elif args.format == "html":
        path = args.output or "outputs/demo.html"
        console.save_html(path)
        print(f"Saved HTML to {path}")
    else:
        path = args.output or "outputs/demo.txt"
        console.save_text(path)
        print(f"Saved text to {path}")
