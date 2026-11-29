import json
import unittest
from http.client import HTTPConnection
from threading import Thread

from issuescout.ranker import Issue, IssueIndex, issue_text, snippet_for
from issuescout.server import make_server


def fixture_index():
    return IssueIndex([
        Issue(10, "Integrated terminal loses focus", "Switching the editor group blurs the terminal.",
              "https://github.com/example/editor/issues/10", "closed", "2022-01-01T00:00:00Z"),
        Issue(11, "Syntax highlighting ignores YAML aliases", "YAML parser regression.",
              created_at="2022-01-02T00:00:00Z"),
        Issue(12, "Integrated terminal loses focus", "Switching the editor group blurs the terminal.",
              created_at="2022-01-03T00:00:00Z"),
    ])


class RankerTests(unittest.TestCase):
    def test_relevant_issue_ranks_above_unrelated_issue(self):
        result = fixture_index().search("Terminal losing focus", "When switching groups", exclude=12)[0]
        self.assertEqual(result["number"], 10)
        self.assertIn("terminal", " ".join(result["matched_terms"]))
        self.assertLessEqual(result["score"], 1)

    def test_future_and_self_are_excluded(self):
        index = fixture_index()
        results = index.search("Integrated terminal loses focus", before="2022-01-03T00:00:00Z")
        self.assertEqual(results[0]["number"], 10)
        self.assertNotIn(12, [result["number"] for result in results])

    def test_reference_and_template_are_removed(self):
        text = issue_text("Terminal #421", "<!-- reporter template -->\nDuplicate of #42\nhttps://example.org/a\nFocus disappears")
        self.assertEqual(text, "Terminal Terminal Terminal Focus disappears")

    def test_snippets_preserve_visible_text_without_markup(self):
        text = snippet_for("Click <kbd>Put Back</kbd>. See [screenshot](https://example.org/a.png).", ["put back"])
        self.assertEqual(text, "Click Put Back. See screenshot.")


class SearchApiTests(unittest.TestCase):
    def setUp(self):
        self.server = make_server(fixture_index(), "example/editor", "issues.json", 0)
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.connection.close)

    def test_browser_flow(self):
        self.connection.request("GET", "/")
        page = self.connection.getresponse()
        self.assertEqual(page.status, 200)
        self.assertIn(b"IssueScout", page.read())
        self.connection.request("GET", "/api/info")
        info = self.connection.getresponse()
        self.assertEqual(json.loads(info.read())["issue_count"], 3)

        draft = json.dumps({"title": "Terminal loses focus", "body": "", "limit": 1})
        self.connection.request("POST", "/api/search", draft, {"Content-Type": "application/json"})
        response = self.connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(len(json.loads(response.read())["results"]), 1)

    def test_cross_origin_and_invalid_drafts_are_rejected(self):
        self.connection.request("GET", "/api/info", headers={"Origin": "https://example.org"})
        response = self.connection.getresponse()
        self.assertEqual(response.status, 403)
        response.read()
        self.connection.request("POST", "/api/search", "{}", {"Content-Type": "application/json"})
        response = self.connection.getresponse()
        self.assertEqual(response.status, 400)
        response.read()
