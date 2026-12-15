"""Find GitHub descriptions that are traceable to a local commit."""

import json
import os
from pathlib import Path
import re
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from repolens_brain.core.commit_evidence import _GITHUB_URL, get_commit_evidence, github_references


_LIMIT = 5
_COMMENT = re.compile(r"#(issuecomment-|discussion_r|pullrequestreview-)([1-9][0-9]{0,18})")


class _GitHubRedirects(HTTPRedirectHandler):
    """Keep requests and credentials on the GitHub API host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc.lower() != "api.github.com":
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get_json(endpoint: str):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "RepoLens-Brain"}
    token = os.getenv("REPOLENS_GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(f"https://api.github.com{endpoint}", headers=headers)
    handlers = [_GitHubRedirects()]
    if sys.platform == "win32":
        import truststore

        # Use the Windows certificate store for this connection only.
        handlers.append(HTTPSHandler(context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)))
    with build_opener(*handlers).open(request, timeout=8) as response:
        return json.load(response)


def _description(payload: dict, url: str) -> dict:
    return {"url": url, "title": payload.get("title") or "", "body": payload.get("body") or ""}


def _comment_endpoint(match: re.Match, fragment: re.Match) -> tuple[str, str] | None:
    prefix, number = fragment.groups()
    repo = match["repo"]
    if prefix == "issuecomment-":
        return f"/repos/{repo}/issues/comments/{number}", "conversation_comment"
    if match["kind"].lower() == "pull":
        if prefix == "discussion_r":
            return f"/repos/{repo}/pulls/comments/{number}", "review_comment"
        return f"/repos/{repo}/pulls/{match['number']}/reviews/{number}", "review"
    return None


def get_github_evidence(repo_path: Path, commit_id: str) -> dict:
    """Look up associated PRs and directly referenced issues by canonical SHA."""
    local = get_commit_evidence(repo_path, commit_id)
    if "error" in local:
        return local
    slug = local["github_repository"]
    if not slug:
        return {"error": "Set a github.com origin to look up associated pull requests."}

    sha = local["commit_id"]
    commit_url = local["commit_url"]
    errors = []
    pulls = []
    issues = []
    comments = []
    issue_targets = {}
    comment_targets = {}

    def fetch(endpoint: str, url: str, expected: type):
        try:
            payload = _get_json(endpoint)
        except HTTPError as exc:
            headers = exc.headers or {}
            limited = exc.code == 429 or (
                exc.code == 403 and (headers.get("X-RateLimit-Remaining") == "0" or "Retry-After" in headers)
            )
            message = "GitHub rate limit reached." if limited else "GitHub rejected the lookup."
            errors.append({"url": url, "status_code": exc.code, "message": message})
            exc.close()
            return None
        except (URLError, OSError, ValueError):
            errors.append({"url": url, "message": "GitHub could not be reached or returned unreadable data."})
            return None
        if not isinstance(payload, expected):
            errors.append({"url": url, "message": "GitHub returned an unexpected response."})
            return None
        return payload

    def collect_links(references: list[dict], source: str, *, include_issues: bool = True) -> None:
        for ref in references:
            match = _GITHUB_URL.fullmatch(ref["url"])
            if match is None:
                continue
            owner_repo, number = match["repo"], match["number"]
            route = match["kind"].lower()
            anchor = _COMMENT.fullmatch(match["fragment"] or "")
            if anchor and (destination := _comment_endpoint(match, anchor)):
                url = f"https://github.com/{owner_repo}/{route}/{number}{match['fragment']}"
                target = comment_targets.setdefault(url.lower(), {
                    "url": url, "endpoint": destination[0], "kind": destination[1], "sources": [],
                })
                if source not in target["sources"]:
                    target["sources"].append(source)
            if route != "issues" or not include_issues:
                continue
            key = (owner_repo.lower(), number)
            target = issue_targets.setdefault(key, {"repo": owner_repo, "number": number, "sources": []})
            if source not in target["sources"]:
                target["sources"].append(source)

    associated = fetch(f"/repos/{slug}/commits/{sha}/pulls?per_page={_LIMIT + 1}", commit_url, list)
    if associated is None:
        associated = []
    collect_links(local["references"], commit_url)
    for payload in associated[:_LIMIT]:
        raw_url = payload.get("html_url", "") if isinstance(payload, dict) else ""
        source = _GITHUB_URL.fullmatch(raw_url or "")
        if source is None or source["kind"].lower() != "pull":
            errors.append({"url": commit_url, "message": "An associated PR lacked a usable GitHub URL."})
            continue
        pr_slug = source["repo"]
        url = f"https://github.com/{pr_slug}/pull/{source['number']}"
        item = _description(payload, url)
        pulls.append(item)
        collect_links(github_references(item["body"], "", pr_slug), url)

    for target in list(issue_targets.values())[:_LIMIT]:
        issue_path = f"{target['repo']}/issues/{target['number']}"
        url = f"https://github.com/{issue_path}"
        payload = fetch(f"/repos/{issue_path}", url, dict)
        # GitHub's issues endpoint also returns pull requests for PR numbers.
        if payload is not None and "pull_request" not in payload:
            item = _description(payload, url)
            issues.append({**item, "referenced_by": target["sources"]})
            collect_links(github_references(item["body"], "", target["repo"]), url, include_issues=False)

    for target in list(comment_targets.values())[:_LIMIT]:
        url = target["url"]
        payload = fetch(target["endpoint"], url, dict)
        if payload is None:
            continue
        source_url = payload.get("html_url")
        source = _GITHUB_URL.fullmatch(source_url or "")
        if source is not None:
            canonical = (
                f"https://github.com/{source['repo']}/{source['kind']}/"
                f"{source['number']}{source['fragment'] or ''}"
            )
        else:
            canonical = ""
        if canonical.lower() != url.lower():
            errors.append({"url": url, "message": "GitHub returned a different comment permalink."})
            continue
        user = payload.get("user") or {}
        comments.append({
            "url": url, "kind": target["kind"], "author": user.get("login"),
            "body": payload.get("body") or "", "referenced_by": target["sources"],
        })

    truncated = any(len(group) > _LIMIT for group in (associated, issue_targets, comment_targets))
    has_evidence = bool(pulls or issues or comments)
    if errors:
        status = "partial" if has_evidence else "unavailable"
    elif truncated:
        status = "partial"
    else:
        status = "found" if has_evidence else "unknown"

    return {
        "commit_id": sha, "commit_url": commit_url, "status": status,
        "pull_requests": pulls, "issues": issues, "comments": comments,
        "errors": errors, "truncated": truncated,
    }
