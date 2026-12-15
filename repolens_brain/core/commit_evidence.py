"""Read commit evidence from Git and recognize references written into it."""

from pathlib import Path
import re

from git import Repo
from git.exc import BadName, BadObject, GitCommandError, InvalidGitRepositoryError, NoSuchPathError


_SHA = re.compile(r"[a-fA-F0-9]{7,40}")
_SLUG = r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+"
_NUMBER = r"[1-9][0-9]{0,9}"
_ORIGIN = re.compile(
    rf"(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)"
    rf"(?P<repo>{_SLUG}?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_GITHUB_URL = re.compile(
    rf"https?://github\.com/(?P<repo>{_SLUG})/(?P<kind>pull|issues)/(?P<number>{_NUMBER})"
    r"(?![a-zA-Z0-9_-])(?:/files)?(?P<fragment>#[a-zA-Z0-9_-]+)?",
    re.IGNORECASE,
)
_MERGE = re.compile(rf"^Merge pull request #(?P<number>{_NUMBER})(?![0-9])", re.IGNORECASE)
_SQUASH = re.compile(rf"\(#(?P<number>{_NUMBER})\)\s*$")
_CLOSING = re.compile(
    rf"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\s+"
    rf"(?:(?P<repo>{_SLUG}))?#(?P<number>{_NUMBER})(?![a-zA-Z0-9_-])",
    re.IGNORECASE,
)


def github_references(message: str, subject: str, repo_slug: str | None) -> list[dict]:
    references = {}

    def add(slug: str, route: str, number: str, source: str, fragment: str = "") -> None:
        url = f"https://github.com/{slug}/{route}/{number}{fragment}"
        references.setdefault(url.lower(), {"url": url, "source": source})

    for match in _GITHUB_URL.finditer(message):
        values = match.groupdict()
        add(values["repo"], values["kind"].lower(), values["number"], "explicit_url",
            values["fragment"] or "")
    if repo_slug:
        merge = _MERGE.match(subject)
        if merge:
            add(repo_slug, "pull", merge["number"], "merge_subject")
        squash = _SQUASH.search(subject)
        if squash:
            add(repo_slug, "pull", squash["number"], "subject_suffix")
    for match in _CLOSING.finditer(message):
        slug = match["repo"] or repo_slug
        if slug:
            add(slug, "issues", match["number"], "closing_reference")
    return list(references.values())


def get_commit_evidence(repo_path: Path, commit_id: str) -> dict:
    """Return the original local commit message and unverified GitHub references."""
    if _SHA.fullmatch(commit_id) is None:
        return {"error": "Provide a Git commit SHA or an unambiguous abbreviation of at least 7 hex characters."}

    try:
        with Repo(repo_path) as repo:
            commit = repo.commit(commit_id)
            if not commit.hexsha.startswith(commit_id.lower()):
                return {"error": "No commit object matches that SHA."}
            with repo.config_reader() as config:
                origin = config.get_value('remote "origin"', "url", "")
            message = commit.message
            subject, _, remaining = message.partition("\n")
            origin_match = _ORIGIN.fullmatch(origin)
            slug = origin_match["repo"] if origin_match else None
            return {
                "commit_id": commit.hexsha,
                "subject": subject,
                "message": message,
                "has_body": bool(remaining.strip()),
                "commit_url": f"https://github.com/{slug}/commit/{commit.hexsha}" if slug else None,
                "github_repository": slug,
                "references": github_references(message, subject, slug),
            }
    except (InvalidGitRepositoryError, NoSuchPathError):
        return {"error": "The configured path is not a Git repository."}
    except (BadName, BadObject, GitCommandError, ValueError):
        return {"error": "No unique commit object matches that SHA in the local repository."}
