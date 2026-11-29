"""Command-line entry point for IssueScout."""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .ranker import IssueIndex
from .server import make_server
from .sources import fetch_github, load_issues, save_issues


def main() -> int:
    parser = argparse.ArgumentParser(description="Find likely duplicates for a GitHub issue draft.")
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="cache recent GitHub issues with read-only API requests")
    sync.add_argument("repository", help="GitHub repository as OWNER/NAME")
    sync.add_argument("--limit", type=int, default=500, help="number of recent issues to cache (default: 500)")
    sync.add_argument("--output", type=Path, default=Path("artifacts/issues.json"))

    search = commands.add_parser("search", help="find likely duplicates in a local issue snapshot")
    search.add_argument("title", help="draft title")
    description = search.add_mutually_exclusive_group()
    description.add_argument("--body", default="", help="draft description")
    description.add_argument("--body-file", type=Path, help="file containing the draft description")
    search.add_argument("--index", type=Path, default=Path("artifacts/issues.json"))
    search.add_argument("--limit", type=int, default=5)
    search.add_argument("--strategy", choices=("word", "hybrid"), default="word")
    search.add_argument("--json", action="store_true", help="print machine-readable results")

    serve = commands.add_parser("serve", help="open the local search interface")
    serve.add_argument("--index", type=Path, default=Path("artifacts/issues.json"))
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    try:
        if args.command == "sync":
            issues = fetch_github(args.repository, args.limit)
            if not issues:
                raise ValueError("The repository returned no issues")
            save_issues(args.output, issues)
            print(f"Saved {len(issues):,} issues from {args.repository} to {args.output}")
            return 0

        index = IssueIndex(load_issues(args.index))
        if args.command == "serve":
            repository = repository_name(index)
            with make_server(index, repository, args.index.name, args.port) as server:
                print(f"IssueScout is ready at http://127.0.0.1:{server.server_port}/", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0

        body = args.body_file.read_text(encoding="utf-8") if args.body_file else args.body
        results = index.search(args.title, body, limit=args.limit, strategy=args.strategy)
        if args.json:
            print(json.dumps(results, indent=2))
        elif results:
            for rank, result in enumerate(results, start=1):
                print(f"{rank}. #{result['number']} {result['title']} [{result['score']:.3f}]")
                if result["url"]:
                    print(f"   {result['url']}")
                if result["matched_terms"]:
                    print(f"   Shared terms: {', '.join(result['matched_terms'])}")
        else:
            print("No similar issues found in this snapshot.")
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"issuescout: {error}", file=sys.stderr)
        return 1


def repository_name(index: IssueIndex) -> str:
    for issue in index.issues:
        url = urlsplit(issue.url)
        parts = url.path.strip("/").split("/")
        if url.hostname == "github.com" and len(parts) == 4 and parts[2] == "issues":
            return "/".join(parts[:2])
    return "Local issue snapshot"


if __name__ == "__main__":
    raise SystemExit(main())
