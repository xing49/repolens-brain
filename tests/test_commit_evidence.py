"""Exercise local commit evidence without relying on an index or API key."""

import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys

from git import Actor, Repo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.core.commit_evidence import get_commit_evidence


AUTHOR = Actor("Test Author", "test@example.invalid")


def test_evidence_retains_the_message_and_labels_reference_sources(tmp_path):
    message = (
        "Use a local cache (#12)\n\n"
        "Avoid rebuilding the same index. Fixes #34.\n"
        "See https://github.com/example/other/issues/56#issuecomment-6\n"
        "Also see https://github.com/example/project/pull/12\n"
    )
    with Repo.init(tmp_path) as repo:
        repo.create_remote("origin", "git@github.com:example/project.git")
        commit = repo.index.commit(message, author=AUTHOR, committer=AUTHOR)
    evidence = get_commit_evidence(tmp_path, commit.hexsha[:8])
    assert evidence["commit_id"] == commit.hexsha
    assert evidence["subject"] == "Use a local cache (#12)"
    assert evidence["message"] == message
    assert evidence["has_body"] is True
    assert evidence["commit_url"] == f"https://github.com/example/project/commit/{commit.hexsha}"
    assert evidence["references"] == [
        {"url": "https://github.com/example/other/issues/56#issuecomment-6", "source": "explicit_url"},
        {"url": "https://github.com/example/project/pull/12", "source": "explicit_url"},
        {"url": "https://github.com/example/project/issues/34", "source": "closing_reference"},
    ]


def test_subject_reference_is_a_candidate_and_does_not_invent_rationale(tmp_path):
    with Repo.init(tmp_path) as repo:
        repo.create_remote("origin", "https://github.com/example/project.git")
        commit = repo.index.commit("Mechanical change (#12)\n", author=AUTHOR, committer=AUTHOR)
    evidence = get_commit_evidence(tmp_path, commit.hexsha)
    assert evidence["has_body"] is False
    assert evidence["references"] == [
        {"url": "https://github.com/example/project/pull/12", "source": "subject_suffix"}
    ]
    assert get_commit_evidence(tmp_path, "HEAD")["error"]
    assert get_commit_evidence(tmp_path, "abcdef123456")["error"]


def test_cli_prints_original_commit_message_without_an_index(tmp_path):
    with Repo.init(tmp_path) as repo:
        commit = repo.index.commit("Local change\n\nPreserve [data].\n", author=AUTHOR, committer=AUTHOR)
    result = CliRunner().invoke(app, ["evidence", commit.hexsha[:8], "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Preserve [data]." in result.output


def test_mcp_reads_commit_evidence_over_stdio_without_an_index(tmp_path):
    with Repo.init(tmp_path) as repo:
        commit = repo.index.commit("Local change\n\nExplain the choice.\n", author=AUTHOR, committer=AUTHOR)

    async def call():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "repolens_brain.mcp_server"],
            cwd=str(Path(__file__).resolve().parents[1]),
            env={"REPOLENS_REPO_PATH": str(tmp_path)},
        )
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=10)) as client:
                await client.initialize()
                reply = await client.call_tool("get_commit_evidence", {"commit_id": commit.hexsha})
                assert not reply.isError, reply
                payload = getattr(reply, "structuredContent", None) or json.loads(reply.content[0].text)
                assert payload["message"].endswith("Explain the choice.\n")
                assert payload["commit_url"] is None
                assert payload["references"] == []

    asyncio.run(call())
