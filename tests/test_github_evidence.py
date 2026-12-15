"""Exercise GitHub evidence without contacting GitHub from the test suite."""

from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest
from git import Actor, Repo
from typer.testing import CliRunner

from repolens_brain.cli.main import app
from repolens_brain.core import github_evidence


@pytest.fixture
def repository(tmp_path):
    author = Actor("Test Author", "test@example.invalid")
    with Repo.init(tmp_path) as repo:
        repo.create_remote("origin", "https://github.com/pypa/packaging.git")
        sha = repo.index.commit("Correct prerelease bounds (#999)\n", author=author, committer=author).hexsha
    return tmp_path, sha


PR_URL = "https://github.com/pypa/packaging/pull/794"
ISSUE_URL = "https://github.com/pypa/packaging/issues/788"


def test_associated_pr_and_referenced_issue_include_original_text(repository, monkeypatch):
    path, sha = repository
    endpoints = []

    def get_json(endpoint):
        endpoints.append(endpoint)
        return {
            f"/repos/pypa/packaging/commits/{sha}/pulls?per_page=6": [
                {
                    "html_url": PR_URL,
                    "title": "Fix prerelease detection",
                    "body": f"Fixes #788. See {ISSUE_URL}#issuecomment-6.",
                },
            ],
            "/repos/pypa/packaging/issues/788": {
                "title": "Valid prerelease is excluded",
                "body": "The bound should include the preceding prerelease.",
            },
            "/repos/pypa/packaging/issues/comments/6": {
                "html_url": ISSUE_URL + "#issuecomment-6",
                "body": "This also affects prereleases with an exclusive bound.",
                "user": {"login": "maintainer"},
            },
        }[endpoint]

    monkeypatch.setattr(github_evidence, "_get_json", get_json)
    result = github_evidence.get_github_evidence(path, sha[:8])

    assert result["status"] == "found"
    assert result["commit_id"] == sha
    assert result["pull_requests"] == [{
        "url": PR_URL,
        "title": "Fix prerelease detection",
        "body": f"Fixes #788. See {ISSUE_URL}#issuecomment-6.",
    }]
    assert result["issues"] == [{
        "url": ISSUE_URL,
        "title": "Valid prerelease is excluded",
        "body": "The bound should include the preceding prerelease.",
        "referenced_by": [PR_URL],
    }]
    assert result["comments"] == [{
        "url": ISSUE_URL + "#issuecomment-6",
        "kind": "conversation_comment",
        "author": "maintainer",
        "body": "This also affects prereleases with an exclusive bound.",
        "referenced_by": [PR_URL],
    }]
    assert len(endpoints) == 3


def test_no_associated_pr_does_not_promote_the_commit_subject_guess(repository, monkeypatch):
    path, sha = repository
    monkeypatch.setattr(github_evidence, "_get_json", lambda endpoint: [])
    result = github_evidence.get_github_evidence(path, sha)
    assert result["status"] == "unknown"
    assert result["pull_requests"] == []
    assert result["issues"] == []
    assert result["errors"] == []


def test_issue_lookup_failure_keeps_available_pr_evidence(repository, monkeypatch):
    path, sha = repository

    def get_json(endpoint):
        if "/issues/" in endpoint:
            raise HTTPError("https://api.github.com" + endpoint, 404, "Not found", None, None)
        return [{"html_url": PR_URL, "title": "Fix", "body": "Fixes #788."}]

    monkeypatch.setattr(github_evidence, "_get_json", get_json)
    result = github_evidence.get_github_evidence(path, sha)
    assert result["status"] == "partial"
    assert len(result["pull_requests"]) == 1
    assert result["errors"][0]["status_code"] == 404


def test_rate_limit_is_an_unavailable_lookup(repository, monkeypatch):
    path, sha = repository

    def get_json(endpoint):
        raise HTTPError(
            "https://api.github.com" + endpoint, 403, "Forbidden",
            {"X-RateLimit-Remaining": "0"}, None,
        )

    monkeypatch.setattr(github_evidence, "_get_json", get_json)
    remote = github_evidence.get_github_evidence(path, sha)
    assert remote["status"] == "unavailable"
    assert remote["errors"][0]["message"] == "GitHub rate limit reached."


def test_cli_uses_github_only_when_requested(repository, monkeypatch):
    path, sha = repository
    calls = []

    def get_json(endpoint):
        calls.append(endpoint)
        raise URLError("Offline")

    monkeypatch.setattr(github_evidence, "_get_json", get_json)
    args = ["evidence", sha, "--repo", str(path)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert calls == []
    online = CliRunner().invoke(app, args + ["--github"])
    assert online.exit_code == 1
    assert "GitHub could not be reached" in online.output
    assert len(calls) == 1


def test_redirect_does_not_forward_credentials_to_another_host():
    req = Request("https://api.github.com/", headers={"Authorization": "Bearer example"})
    redirected = github_evidence._GitHubRedirects().redirect_request(
        req, None, 302, "Found", {}, "https://example.invalid/",
    )
    assert redirected is None


def test_inline_and_review_links_require_the_matching_permalink(repository, monkeypatch):
    path, sha = repository
    inline = PR_URL + "#discussion_r41"
    review = PR_URL + "#pullrequestreview-62"

    def get_json(endpoint):
        return {
            f"/repos/pypa/packaging/commits/{sha}/pulls?per_page=6": [
                {"html_url": PR_URL, "body": f"{PR_URL}/files#discussion_r41 and {review}"},
            ],
            "/repos/pypa/packaging/pulls/comments/41": {"html_url": inline, "body": "Keep this check."},
            "/repos/pypa/packaging/pulls/794/reviews/62": {
                "html_url": "https://github.com/pypa/packaging/pull/999#pullrequestreview-62",
                "body": "Review belongs to a different pull request.",
            },
        }[endpoint]

    monkeypatch.setattr(github_evidence, "_get_json", get_json)
    result = github_evidence.get_github_evidence(path, sha)
    assert result["status"] == "partial"
    assert [(item["url"], item["kind"]) for item in result["comments"]] == [(inline, "review_comment")]
    assert [item["url"] for item in result["errors"]] == [review]
