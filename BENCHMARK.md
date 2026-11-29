# VS Code retrieval benchmark

The benchmark replays duplicate reports against an older VS Code issue index. It compares word TF‑IDF with a blend of word and character TF‑IDF. Both rankings use the same text preprocessing, candidates, and queries. [Measured results](benchmarks/vscode.json)

## Reproduce

From the project directory with IssueScout installed, run:

```bash
python -m issuescout.benchmark --download --output benchmarks/vscode.json
```

The command verifies the SHA‑256 digest of each source file. Files are cached in the gitignored `artifacts/` directory. Use `--cutoff YYYY-MM-DD` to move the split or `--max-queries N --seed 42` to evaluate a reproducible subset. The default evaluates every eligible query.

The recorded run used Python 3.11.5, NumPy 2.4.3, SciPy 1.17.0, and scikit-learn 1.9.1.

To save the older issue snapshot for local search, add `--write-index artifacts/vscode-before-2021.json`. The snapshot includes issue bodies. Keep it in `artifacts/` for local use.

## Split and metrics

- The index contains issues created before January 1, 2021 UTC. Both vectorizers fit on these issues only. This cutoff had the most eligible queries among the calendar-year starts from 2019 through 2024, counted before ranking.
- Each held-out query is an issue created on or after the cutoff with a direct duplicate link to an indexed issue. The oldest directly linked indexed issue is the designated target when there are multiple links.
- Recall@1, @5, and @10 measure the share of queries that retrieve the designated target within the first 1, 5, or 10 results. MRR@10 averages the reciprocal rank, assigning zero to queries whose target is absent from the top 10.

The dataset supplies report snapshots and duplicate links. The mapping file has 9,238 rows, but only 371 distinct linked pairs have both endpoints in the 32,828-issue snapshot. The split retains 36 eligible queries against 19,034 older issues. These scores describe retrieval on that repository and duplicate subset. Estimating false-positive rates would require additional queries with no known duplicate. Snapshot text can contain edits made after creation, even though candidate eligibility is based on creation date.

## Data source

Avinash Patil, Siru Tao, and Aryan Jadon, *GitBugs: Bug Reports for Duplicate Detection, Retrieval Augmented Generation, Triage, and More*. The VS Code files are distributed separately by the dataset publishers under CC BY 4.0. The downloaded reports are outside the IssueScout source distribution. [Paper](https://arxiv.org/abs/2504.09651) · [Pinned dataset files](https://github.com/av9ash/gitbugs/tree/eadf2d6794990a1aaa26d0ae15391f29f8969301/ms_vscode_bugs) · [Dataset license](https://creativecommons.org/licenses/by/4.0/)
