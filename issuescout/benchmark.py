"""Evaluate issue retrieval on a pinned, temporal VS Code GitBugs split."""

import argparse
import ast
from collections import defaultdict
import csv
from datetime import date, datetime, timezone
from hashlib import file_digest
from io import TextIOWrapper
import json
import os
from pathlib import Path
import random
import re
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

from .ranker import Issue, IssueIndex
from .sources import save_issues


REVISION = "eadf2d6794990a1aaa26d0ae15391f29f8969301"
SOURCE = f"https://raw.githubusercontent.com/av9ash/gitbugs/{REVISION}/ms_vscode_bugs"
ISSUES_FILE = "vscode_bugs.csv.zip"
LINKS_FILE = "vscode_bugs-combined.csv"
SHA256 = {
    ISSUES_FILE: "ccd1b74e20d198e4429433ca320ffcc5140465f59d80081100d263c9b9ca129b",
    LINKS_FILE: "6d2dcf1d0c153495675aa5ff6d999394164280f8de1db38d9b9d27f2c73e51a5",
}
DEFAULT_CUTOFF = date(2021, 1, 1)
TARGET_NUMBER = re.compile(r"\s*(\d+)\.?\s*")
RECALL_LIMITS = (1, 5, 10)


def valid_snapshot(path: Path, expected_hash: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest() == expected_hash


def snapshot_files(data_dir: Path, download: bool) -> None:
    for filename, expected_hash in SHA256.items():
        path = data_dir / filename
        if valid_snapshot(path, expected_hash):
            continue
        if not download:
            raise ValueError(f"Missing or invalid pinned file {path}. Run again with --download.")

        data_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with NamedTemporaryFile(dir=data_dir, delete=False) as stream:
                temporary_path = Path(stream.name)
                with urlopen(f"{SOURCE}/{filename}", timeout=45) as response:
                    copyfileobj(response, stream)
            if not valid_snapshot(temporary_path, expected_hash):
                raise ValueError(f"Downloaded data failed SHA-256 verification for {filename}")
            os.replace(temporary_path, path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


def load_vscode_issues(path: Path) -> tuple[dict[int, Issue], int]:
    issues = {}
    row_count = 0
    previous_limit = csv.field_size_limit(2_000_000)
    try:
        with ZipFile(path) as archive, archive.open("vscode_bugs.csv") as member:
            with TextIOWrapper(member, encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    row_count += 1
                    number = int(row["Issue id"])
                    created = datetime.fromisoformat(row["Created"]).astimezone(timezone.utc)
                    issues.setdefault(number, Issue(
                        number=number,
                        title=row["Summary"],
                        body=row["Description"],
                        url=f"https://github.com/microsoft/vscode/issues/{number}",
                        state="closed" if row["Resolved"] else "open",
                        created_at=created.isoformat(),
                    ))
    finally:
        csv.field_size_limit(previous_limit)
    return issues, row_count


def load_vscode_links(path: Path) -> tuple[set[tuple[int, int]], dict[str, int]]:
    edges = set()
    counts = {"rows": 0, "malformed_rows": 0, "malformed_targets": 0}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            counts["rows"] += 1
            try:
                source = int(row["Issue id"])
                targets = ast.literal_eval(row["Duplicates"])
            except (TypeError, ValueError, SyntaxError):
                counts["malformed_rows"] += 1
                continue
            if not isinstance(targets, list):
                counts["malformed_rows"] += 1
                continue
            for target in targets:
                number = TARGET_NUMBER.fullmatch(str(target))
                if number is None:
                    counts["malformed_targets"] += 1
                    continue
                destination = int(number[1])
                if destination != source:
                    edges.add((min(source, destination), max(source, destination)))
    return edges, counts


def temporal_holdout(
    issues: dict[int, Issue], edges: set[tuple[int, int]], cutoff: date,
) -> tuple[list[Issue], list[tuple[int, int]], int]:
    boundary = datetime(cutoff.year, cutoff.month, cutoff.day, tzinfo=timezone.utc).isoformat()
    candidates = {number: issue for number, issue in issues.items() if issue.created_at < boundary}
    query_targets = defaultdict(set)
    paired_edges = 0
    for first, second in edges:
        if first not in issues or second not in issues:
            continue
        paired_edges += 1
        older, newer = sorted((first, second), key=lambda number: (issues[number].created_at, number))
        if older in candidates and newer not in candidates:
            query_targets[newer].add(older)

    queries = sorted(
        (
            (query, min(targets, key=lambda number: (issues[number].created_at, number)))
            for query, targets in query_targets.items()
        ),
        key=lambda pair: (issues[pair[0]].created_at, pair[0]),
    )
    return list(candidates.values()), queries, paired_edges


def score_rankings(issues: dict[int, Issue], candidates: list[Issue], queries: list[tuple[int, int]]) -> dict:
    if not candidates or not queries:
        raise ValueError("Choose a cutoff with at least one older issue and one eligible query")
    index = IssueIndex(candidates)
    ranks = {strategy: [] for strategy in ("word", "hybrid")}
    for query_number, target_number in queries:
        query = issues[query_number]
        for strategy, positions in ranks.items():
            predictions = index.search(query.title, query.body, limit=max(RECALL_LIMITS), strategy=strategy)
            rank = next((i for i, result in enumerate(predictions, start=1) if result["number"] == target_number), 0)
            positions.append(rank)

    metrics = {}
    for strategy, positions in ranks.items():
        metrics[strategy] = {
            **{f"recall_at_{k}": sum(0 < rank <= k for rank in positions) / len(positions) for k in RECALL_LIMITS},
            "mrr_at_10": sum(1 / rank for rank in positions if rank) / len(positions),
        }
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts"), help="Local GitBugs file cache")
    parser.add_argument("--download", action="store_true", help="Fetch missing pinned snapshot files")
    parser.add_argument("--cutoff", type=date.fromisoformat, default=DEFAULT_CUTOFF, metavar="YYYY-MM-DD")
    parser.add_argument("--max-queries", type=int, help="Evaluate a random subset of eligible queries")
    parser.add_argument("--seed", type=int, default=42, help="Random seed used with --max-queries")
    parser.add_argument("--output", type=Path, help="Write the aggregate results as JSON")
    parser.add_argument("--write-index", type=Path, help="Save pre-cutoff issues as a local IssueScout JSON snapshot")
    args = parser.parse_args(argv)
    if args.max_queries is not None and args.max_queries < 1:
        parser.error("--max-queries must be at least 1")

    try:
        snapshot_files(args.data_dir, args.download)
        issues, issue_rows = load_vscode_issues(args.data_dir / ISSUES_FILE)
        edges, link_counts = load_vscode_links(args.data_dir / LINKS_FILE)
        candidates, eligible_queries, paired_edges = temporal_holdout(issues, edges, args.cutoff)
        queries = eligible_queries
        if args.max_queries is not None and args.max_queries < len(eligible_queries):
            queries = random.Random(args.seed).sample(eligible_queries, args.max_queries)
        metrics = score_rankings(issues, candidates, queries)
        summary = {
            "repository": "microsoft/vscode",
            "dataset": "GitBugs",
            "revision": REVISION,
            "sha256": SHA256,
            "cutoff_utc": args.cutoff.isoformat(),
            "snapshot_rows": issue_rows,
            "unique_issues": len(issues),
            "mapping_rows": link_counts["rows"],
            "malformed_mapping_rows": link_counts["malformed_rows"],
            "malformed_mapping_targets": link_counts["malformed_targets"],
            "unique_duplicate_edges": len(edges),
            "duplicate_edges_with_both_issues_in_snapshot": paired_edges,
            "indexed_issues": len(candidates),
            "eligible_queries": len(eligible_queries),
            "evaluated_queries": len(queries),
            "sampling_seed": args.seed if len(queries) < len(eligible_queries) else None,
            "metrics": metrics,
        }
        if args.write_index:
            save_issues(args.write_index, candidates)
        output = json.dumps(summary, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output, encoding="utf-8", newline="\n")
        print(output, end="")
    except (ValueError, OSError, BadZipFile, csv.Error) as error:
        parser.exit(1, f"Benchmark error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
