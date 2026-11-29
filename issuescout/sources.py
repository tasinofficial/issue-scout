"""Read public GitHub issues and persist local issue snapshots."""

import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .ranker import Issue


REPOSITORY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")


def fetch_github(repository: str, limit: int) -> list[Issue]:
    """Fetch up to `limit` public issues in descending creation order."""
    if not REPOSITORY_PATTERN.fullmatch(repository) or repository.split("/")[1] in {".", ".."}:
        raise ValueError("Repository must be a GitHub owner/name, such as microsoft/vscode")
    if type(limit) is not int or not 1 <= limit <= 10_000:
        raise ValueError("GitHub issue limit must be an integer between 1 and 10000")

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "issue-scout",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    issues: list[Issue] = []
    seen_numbers: set[int] = set()
    page = 1
    while len(issues) < limit:
        query = urlencode({"state": "all", "sort": "created", "direction": "desc", "per_page": 100, "page": page})
        request = Request(f"https://api.github.com/repos/{repository}/issues?{query}", headers=headers)
        if token:
            request.add_unredirected_header("Authorization", f"Bearer {token}")

        try:
            with urlopen(request, timeout=20) as response:
                records = json.load(response)
                has_next_page = 'rel="next"' in response.headers.get("Link", "")
        except HTTPError as error:
            with error:
                retry_after = error.headers.get("Retry-After")
                exhausted = error.headers.get("X-RateLimit-Remaining") == "0"
                if error.code == 403 and not retry_after and not exhausted:
                    exhausted = b"rate limit" in error.read(4096).lower()
                if error.code == 429 or (error.code == 403 and (exhausted or retry_after)):
                    raise RuntimeError(
                        "GitHub API rate limit reached. Retry later or set GH_TOKEN or GITHUB_TOKEN."
                    ) from error
                if error.code == 404:
                    raise RuntimeError(f"GitHub repository {repository} was not found or is inaccessible") from error
                if error.code == 401:
                    raise RuntimeError("GitHub rejected authentication. Check or unset GH_TOKEN or GITHUB_TOKEN.") from error
                raise RuntimeError(f"GitHub API returned HTTP {error.code} for {repository}") from error
        except (URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not connect to the GitHub API for {repository}: {error}") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise RuntimeError(f"GitHub API returned invalid JSON for {repository}") from error

        if not isinstance(records, list):
            raise RuntimeError(f"GitHub API returned an unexpected issue response for {repository}")
        for record in records:
            if isinstance(record, dict) and "pull_request" in record:
                continue
            try:
                issue = _parse_issue(record)
            except ValueError as error:
                raise RuntimeError(f"Invalid issue returned by GitHub for {repository}: {error}") from error
            if issue.number not in seen_numbers:
                issues.append(issue)
                seen_numbers.add(issue.number)
                if len(issues) == limit:
                    return issues
        if not records or not has_next_page:
            break
        page += 1
    return issues


def load_issues(path: Path) -> list[Issue]:
    """Load an Issue Scout snapshot or a `gh issue list --json` array."""
    path = Path(path)
    try:
        with path.open(encoding="utf-8-sig") as source:
            records = json.load(source)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"Invalid issue JSON in {path}: {error}") from error
    if not isinstance(records, list):
        raise ValueError(f"Issue snapshot must contain a JSON array: {path}")

    issues = []
    for index, record in enumerate(records, start=1):
        try:
            issues.append(_parse_issue(record))
        except ValueError as error:
            raise ValueError(f"Invalid issue at row {index} in {path}: {error}") from error
    return issues


def save_issues(path: Path, issues: list[Issue]) -> None:
    """Write a complete UTF-8 snapshot before replacing any existing file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            json.dump([asdict(issue) for issue in issues], stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _parse_issue(record: object) -> Issue:
    if not isinstance(record, dict):
        raise ValueError("Expected an issue object")
    number = record.get("number")
    title = record.get("title")
    if type(number) is not int or number < 1:
        raise ValueError("Issue number must be a positive integer")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Issue title must be a nonempty string")

    def optional_text(key: str, alias: str | None = None, default: str = "") -> str:
        value = record.get(key)
        if value is None and alias is not None:
            value = record.get(alias)
        if value is None:
            return default
        if not isinstance(value, str):
            raise ValueError(f"Issue {key} must be a string")
        return value

    return Issue(
        number=number,
        title=title,
        body=optional_text("body"),
        url=optional_text("html_url", "url"),
        state=optional_text("state", default="open").lower(),
        created_at=optional_text("created_at", "createdAt"),
        updated_at=optional_text("updated_at", "updatedAt"),
    )
