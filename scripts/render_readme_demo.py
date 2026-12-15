#!/usr/bin/env python3
"""Render the README's selected Click terminal output (Pillow, DejaVu fonts).

Rebuild from a Linux checkout with the published v0.3.0rc1 CLI installed:
  python scripts/render_readme_demo.py --cli /path/to/repolens-brain \
      --click /path/to/click-8.1.7 --output docs/media/click-pager.gif

No GitHub/LLM requests are made. Only selected lines appear in the GIF; it is a
rendered transcript, not a real-time recording. Pass --frames to keep PNGs.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap

from PIL import Image, ImageDraw, ImageFont

PIN = "874ca2bc1c30d93a4ac6e36a15ed685eafe89097"
FIX = "e892389f540e07c3f4a7e4acaf0a6b0ba4f7161a"
SYMBOL = "src.click._termui_impl._tempfilepager"
FILE = "src/click/_termui_impl.py"
CALLER = "src.click._termui_impl.pager"
PATCH = ("     finally:", "-        if WIN:", "-            os.close(fd)", "+        os.close(fd)")
DURATIONS = (5500, 7500, 5500, 7500)
W, H = 768, 460
BG = "#111827"
BODY = "#0c1322"
WHITE = "#f1f5f9"
DIM = "#aebdd3"
ACCENT = "#77dfed"
RED, GREEN = "#ff9ca8", "#86efb4"

ENV = {
    key: value for key, value in os.environ.items()
    if key not in {"OPENAI_API_KEY", "DEEPSEEK_API_KEY", "REPOLENS_GITHUB_TOKEN", "NO_COLOR"}
}
ENV.update(TERM="xterm-256color", COLUMNS="96", FORCE_COLOR="1", GIT_PAGER="cat",
           REPOLENS_SKIP_LOCAL_EMBEDDINGS="1", REPOLENS_REMOTE_EMBEDDINGS="0")


def run(*command, cwd):
    result = subprocess.run(command, cwd=cwd, env=ENV, check=True,
                            capture_output=True, encoding="utf-8", timeout=120)
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", result.stdout)


def require(value, error):
    if not value:
        raise SystemExit(error)
    return value


def collect(cli, click):
    status = ("git", "--no-optional-locks", "status", "--porcelain")
    require(run("git", "rev-parse", "HEAD", cwd=click).strip() == PIN, "Wrong Click revision")
    require(run("git", "rev-parse", "--is-shallow-repository", cwd=click).strip() == "false",
            "A full-history Click clone is required")
    require(not run(*status, cwd=click).strip(), "Click clone must be clean")
    require(run(cli, "version", cwd=click).strip() == "repolens-brain v0.3.0rc1",
            "Use the released v0.3.0rc1 CLI")
    with tempfile.TemporaryDirectory(prefix="repolens-readme-") as scratch:
        work = Path(scratch)
        (work / "click").symlink_to(click, target_is_directory=True)
        scanned = run(cli, "scan", "./click", "--lang", "python", "--output", "./click-index", cwd=work)
        review = (cli, "review", SYMBOL, "--repo", "./click", "--data", "./click-index")
        out = run(*review, cwd=work).splitlines()
        packet = json.loads(run(*review, "--json", cwd=work))
        git_cmd = ("git", "-C", "click", "show", "--format=%h", FIX[:8], "--", FILE)
        native = run(*git_cmd, cwd=work).splitlines()
    require(not run(*status, cwd=click).strip(), "Verification modified the Click clone")
    change = require(next((r for r in packet["changes"] if r["commit_id"] == FIX), None),
                     "Expected Click change missing")
    require(packet["node"]["id"] == SYMBOL and packet["node"]["file"] == FILE,
            "Unexpected symbol")
    require(packet["callers"]["total"] == 1 and packet["callers"]["items"][0]["id"] == CALLER,
            "Unexpected static caller")
    for line in PATCH:
        require(line in change["patch"].splitlines() and line in out and line in native,
                "Expected patch line differs between RepoLens and Git")
    symbol_line = next(line for line in out if line.startswith(SYMBOL + "  "))
    caller_line = next(line for line in out if line.startswith("  " + CALLER + "  "))
    heading = next(line for line in out if line.startswith("Static callers ("))
    fix_line = next(line for line in out if line.startswith(FIX + "  "))
    subject = change["message"].strip()
    require(subject in out, "Missing original subject")
    short_git = require(next((line for line in native if re.fullmatch("[a-f0-9]{7,40}", line)), None),
                        "Missing original Git identifier")
    require(FIX.startswith(short_git), "Wrong Git object")
    completion = next(line for line in scanned.splitlines() if line.strip() == "Scan complete.")
    output = next(line.strip() for line in scanned.splitlines() if line.strip().startswith("Output:"))
    return {
        "symbol": symbol_line.split("  ", 1), "caller": caller_line.split("  (", 1),
        "heading": heading, "sha": fix_line.split()[0], "subject": subject,
        "git": short_git, "scan": [completion, output],
    }


def line(text, color=WHITE):
    return (text, color)


def scenes(capture):
    title, location = capture["symbol"]
    caller, caller_path = capture["caller"]
    change = [line(text, RED if text.startswith("-") else GREEN if text.startswith("+") else DIM)
              for text in PATCH]
    return (
        ("Should the close be Windows-only?", "FUNCTION",
         [line(capture["scan"][0], DIM), line(capture["scan"][1], DIM), line(""),
          line("$ repolens-brain review \\", ACCENT), line(f"  {SYMBOL} \\", ACCENT),
          line("  --repo ./click --data ./click-index", ACCENT), line(""),
          line(title), line(location, DIM)]),
        ("Read the historical patch", "PATCH",
         [line(capture["sha"], ACCENT),
          *[line(chunk) for chunk in textwrap.wrap(capture["subject"], width=43)],
          line(""), *change]),
        ("Find a caller to inspect", "CALLER",
         [line(capture["heading"], ACCENT), line(""), line(caller),
          line("  (" + caller_path, DIM), line(""),
          line("Static match, not a runtime trace.", DIM)]),
        ("Verify it with Git", "GIT",
         [line("$ git -C click show --format=%h \\", ACCENT),
          line(f"  {FIX[:8]} -- {FILE}", ACCENT), line(""),
          line(capture["git"], DIM), line(""), *change]),
    )


def render(entries, fonts):
    directory = Path(fonts)
    sans = ImageFont.truetype(str(directory / "DejaVuSans.ttf"), 17)
    title_font = ImageFont.truetype(str(directory / "DejaVuSans-Bold.ttf"), 30)
    code = ImageFont.truetype(str(directory / "DejaVuSansMono.ttf"), 24)
    canvas = []
    labels = [entry[1] for entry in entries]
    for active, (title, _, rows) in enumerate(entries):
        frame = Image.new("RGB", (W, H), BG)
        draw = ImageDraw.Draw(frame)
        draw.text((28, 18), "REPOLENS BRAIN / CLICK 8.1.7", font=sans, fill=ACCENT)
        draw.text((28, 45), title, font=title_font, fill=WHITE)
        draw.rounded_rectangle((18, 96, W-18, 403), radius=15, fill=BODY, outline="#30425a", width=2)
        for index, (content, color) in enumerate(rows):
            x, y = 37, 112 + index * 30
            require(x + draw.textlength(content, font=code) < W-32,
                    f"Terminal line overflows: {content}")
            if content.startswith(("-", "+")):
                draw.rounded_rectangle((26, y-1, W-26, y+27), radius=5,
                                       fill="#351d2b" if content.startswith("-") else "#15302d")
            draw.text((x, y), content, font=code, fill=color)
        for index, label in enumerate(labels):
            x = 28 + index * 175
            color = ACCENT if index == active else DIM
            draw.rounded_rectangle((x, 420, x+147, 422), 1, fill=color)
            draw.text((x, 430), f"0{index + 1} / {label}", font=sans, fill=color)
        canvas.append(frame)
    return canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--click", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fonts", type=Path, default=Path("/usr/share/fonts/truetype/dejavu"))
    parser.add_argument("--frames", type=Path, help="Optional directory for review stills")
    args = parser.parse_args()
    # Do not resolve a console script symlink to Python outside its environment.
    capture = collect(str(args.cli.absolute()), args.click.resolve(strict=True))
    frames = render(scenes(capture), args.fonts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # No looping: a reader can continue down the README without repeated animation.
    frames[0].save(args.output, save_all=True, append_images=frames[1:],
                   duration=DURATIONS, optimize=True, disposal=1)
    if args.frames:
        args.frames.mkdir(parents=True, exist_ok=True)
        for i, frame in enumerate(frames, 1):
            frame.save(args.frames / f"frame-{i}.png")
    print(f"Verified {SYMBOL}: {FIX}, static caller {CALLER}, Git {capture['git']}.")


if __name__ == "__main__":
    main()
