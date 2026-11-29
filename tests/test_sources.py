import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from issuescout.ranker import Issue
from issuescout.sources import fetch_github, load_issues, save_issues


class IssueResponse(io.BytesIO):
    def __init__(self, records, has_next=False):
        super().__init__(json.dumps(records).encode("utf-8"))
        self.headers = {"Link": '<https://api.github.com/repositories/1/issues?page=2>; rel="next"'} if has_next else {}


class GitHubSourceTests(unittest.TestCase):
    def test_paginates_deduplicates_filters_pull_requests_and_stops_at_limit(self):
        first = IssueResponse([
            {"number": 9, "title": "A pull request", "pull_request": {}},
            {"number": 8, "title": "Editor crashes", "body": None, "html_url": "https://github.com/org/repo/issues/8"},
        ], has_next=True)
        second = IssueResponse([
            {"number": 8, "title": "Editor crashes"},
            {"number": 7, "title": "Window flickers", "state": "closed"},
            {"number": 6, "title": "Unused result"},
        ], has_next=True)

        with patch.dict(os.environ, clear=True), patch("issuescout.sources.urlopen", side_effect=[first, second]) as opener:
            issues = fetch_github("org/repo", 2)

        self.assertEqual([issue.number for issue in issues], [8, 7])
        self.assertEqual(issues[0].body, "")
        self.assertEqual(issues[0].url, "https://github.com/org/repo/issues/8")
        self.assertEqual(issues[1].state, "closed")
        self.assertEqual(opener.call_count, 2)
        for page, call in enumerate(opener.call_args_list, start=1):
            request = call.args[0]
            url = urlsplit(request.full_url)
            query = parse_qs(url.query)
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(url.netloc, "api.github.com")
            self.assertEqual(url.path, "/repos/org/repo/issues")
            self.assertEqual(query["page"], [str(page)])
            self.assertEqual(query["state"], ["all"])
            self.assertIsNone(request.get_header("Authorization"))

    def test_final_page_and_token_priority(self):
        response = IssueResponse([{"number": 3, "title": "Missing menu"}])
        tokens = {"GH_TOKEN": "first-token", "GITHUB_TOKEN": "second-token"}
        with patch.dict(os.environ, tokens, clear=True), patch("issuescout.sources.urlopen", return_value=response) as opener:
            issues = fetch_github("org/repo", 20)

        self.assertEqual([issue.number for issue in issues], [3])
        opener.assert_called_once()
        request = opener.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer first-token")
        self.assertNotIn("Authorization", request.headers)

    def test_validates_repository_and_limit_before_any_request(self):
        for repository, limit in [
            ("https://github.com/org/repo", 10), ("org/..", 10), ("org/foo?state=all", 10),
            ("org/repo", 0), ("org/repo", 10_001), ("org/repo", True),
        ]:
            with self.subTest(repository=repository, limit=limit):
                with patch("issuescout.sources.urlopen") as opener:
                    with self.assertRaises(ValueError):
                        fetch_github(repository, limit)
                opener.assert_not_called()

    def test_explains_rate_limits_and_connectivity_failures(self):
        for code, headers, body in [
            (403, {"X-RateLimit-Remaining": "0"}, b""),
            (403, {}, b'{"message": "You have exceeded a secondary rate limit"}'),
            (429, {"Retry-After": "60"}, b""),
        ]:
            with self.subTest(code=code, headers=headers):
                error = HTTPError("https://api.github.com", code, "error", headers, io.BytesIO(body))
                with patch("issuescout.sources.urlopen", side_effect=error):
                    with self.assertRaisesRegex(RuntimeError, "rate limit.*GH_TOKEN"):
                        fetch_github("org/repo", 1)
        with patch("issuescout.sources.urlopen", side_effect=URLError("offline")):
            with self.assertRaisesRegex(RuntimeError, "Could not connect.*org/repo"):
                fetch_github("org/repo", 1)


class SnapshotTests(unittest.TestCase):
    def test_native_roundtrip_preserves_unicode_and_metadata(self):
        issues = [Issue(12, "বাংলা input", "Line 1\nLine 2", "https://github.com/org/repo/issues/12", "closed", "2024-04-01", "2024-04-02")]
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "index" / "issues.json"
            save_issues(snapshot, issues)
            self.assertEqual(load_issues(snapshot), issues)
            self.assertIn("বাংলা input", snapshot.read_text(encoding="utf-8"))
            self.assertEqual(list(snapshot.parent.iterdir()), [snapshot])

    def test_loads_gh_cli_fields_and_applies_defaults(self):
        records = [
            {
                "number": 11, "title": "Screen dimming", "state": "OPEN", "body": None,
                "createdAt": "2024-04-01T00:00:00Z", "updatedAt": "2024-04-03T00:00:00Z",
                "url": "https://github.com/org/repo/issues/11",
            },
            {"number": 2, "title": "Sparse example"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "gh.json"
            snapshot.write_text(json.dumps(records), encoding="utf-8-sig")
            first, second = load_issues(snapshot)

        self.assertEqual(first.state, "open")
        self.assertEqual(first.body, "")
        self.assertEqual(first.created_at, records[0]["createdAt"])
        self.assertEqual(first.updated_at, records[0]["updatedAt"])
        self.assertEqual(first.url, records[0]["url"])
        self.assertEqual(second, Issue(2, "Sparse example"))

    def test_rejects_invalid_snapshot_with_row_context(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "invalid.json"
            snapshot.write_text('[{"number": 1, "title": "Valid"}, {"number": 2}]', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "row 2.*title"):
                load_issues(snapshot)
            snapshot.write_text('{"number": 1, "title": "Wrong shape"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "JSON array"):
                load_issues(snapshot)

    def test_failed_replacement_preserves_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "issues.json"
            previous = [Issue(1, "Previous")]
            save_issues(snapshot, previous)
            with patch("issuescout.sources.os.replace", side_effect=OSError("disk error")):
                with self.assertRaisesRegex(OSError, "disk error"):
                    save_issues(snapshot, [Issue(2, "Updated")])

            self.assertEqual(load_issues(snapshot), previous)
            self.assertEqual(list(snapshot.parent.iterdir()), [snapshot])


if __name__ == "__main__":
    unittest.main()
