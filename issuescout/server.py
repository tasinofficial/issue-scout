"""Serve IssueScout and its search API on the loopback interface."""

import json
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from .ranker import IssueIndex

STATIC = {"/": ("index.html", "text/html"), "/styles.css": ("styles.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}


class SearchHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, index: IssueIndex, repository: str, source: str, **kwargs):
        self.index = index
        self.info = {"repository": repository, "issue_count": len(index.issues), "source": source}
        super().__init__(*args, **kwargs)

    def log_message(self, _format, *_args):
        pass

    def respond(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json_response(self, status: int, data: dict) -> None:
        self.respond(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")

    def local_request(self) -> bool:
        port = self.server.server_port
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        if host in allowed_hosts and (origin is None or origin == f"http://{host}"):
            return True
        self.json_response(403, {"error": "Use the local URL printed by IssueScout"})
        return False

    def do_GET(self):
        if not self.local_request():
            return
        if self.path == "/api/info":
            self.json_response(200, self.info)
        elif self.path in STATIC:
            filename, mime = STATIC[self.path]
            self.respond(200, files("issuescout").joinpath("web", filename).read_bytes(), mime)
        else:
            self.json_response(404, {"error": "Page not found"})

    def do_POST(self):
        if not self.local_request():
            return
        if self.path != "/api/search":
            self.json_response(404, {"error": "Page not found"})
            return
        if self.headers.get_content_type() != "application/json":
            self.json_response(415, {"error": "Expected a JSON draft"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 64_000:
                raise ValueError
            draft = json.loads(self.rfile.read(length))
            if not isinstance(draft, dict):
                raise ValueError
            title, body, limit = draft.get("title", ""), draft.get("body", ""), draft.get("limit", 5)
            if not isinstance(title, str) or not isinstance(body, str) or type(limit) is not int:
                raise ValueError
            if not (title.strip() or body.strip()) or len(title) > 350 or len(body) > 12_000:
                raise ValueError
            results = self.index.search(title, body, limit=limit)
        except (UnicodeError, ValueError):
            self.json_response(400, {"error": "Enter a title or description within the form limits"})
            return
        self.json_response(200, {"results": results})


def make_server(index: IssueIndex, repository: str, source: str, port: int) -> ThreadingHTTPServer:
    handler = partial(SearchHandler, index=index, repository=repository, source=source)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)
