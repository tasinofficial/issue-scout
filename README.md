# IssueScout

**Find related GitHub issues before you file a new one.** IssueScout searches a repository’s open and closed issues from a draft title and description. It returns ranked links with snippets and shared terms so contributors can check whether the bug is already tracked.

## Try it on a real repository

Use Python 3.11 or newer. Run these commands from the project directory.

```sh
python -m pip install -e .
issuescout sync microsoft/vscode --limit 500
issuescout serve
```

Open [IssueScout on localhost](http://127.0.0.1:8765/) and paste a draft. You can also run the same search from a terminal or pass a Markdown draft with `--body-file`.

```sh
issuescout search "Terminal focus disappears when switching editor groups" --json
```

`sync` reads GitHub’s API and stores a local snapshot under `artifacts/`. Search and the browser app use that snapshot and can run offline. Drafts go only to the local server. An optional `GH_TOKEN` or `GITHUB_TOKEN` can raise the API limit. Existing `gh` CLI exports also work when passed with `--index`.

```sh
mkdir -p artifacts
gh issue list --repo microsoft/vscode --state all --limit 1000 \
  --json number,title,body,url,state,createdAt,updatedAt > artifacts/issues.json
issuescout serve --index artifacts/issues.json
```

Use a separate snapshot file for each repository because issue numbers are repository-scoped. Repeat `sync` to refresh a snapshot.

## Ranking

IssueScout learns term weights from the indexed issues with TF-IDF. It ranks by word and phrase similarity, gives titles extra weight, and shows shared terms so a contributor can judge each result. The CLI also supports `--strategy hybrid`, which blends word and character n-gram similarities to catch some spelling and punctuation variants.

Similarity scores rank candidates. They should be read alongside the issue text. A capped or outdated index can miss the matching report, and unrelated issues can share boilerplate or stack traces. GitHub changes only when someone follows a result link and acts there.

## Historical benchmark

On 36 known duplicate reports from GitBugs, IssueScout searched 19,034 older VS Code reports. Word search found 12 known matches in its top five (33.3%). The hybrid found 10 (27.8%). The app defaults to word search based on this comparison. This benchmark describes one slice of one project, and many duplicates still require manual search. [Method and reproduction](BENCHMARK.md) · [Raw metrics](benchmarks/vscode.json)

The older macOS “Put Back” report ranked first when replaying a duplicate title. Use the benchmark snapshot to reproduce this example. [Duplicate #135113](https://github.com/microsoft/vscode/issues/135113) · [Retrieved issue #86964](https://github.com/microsoft/vscode/issues/86964)

```sh
python -m issuescout.benchmark --download --write-index artifacts/vscode-before-2021.json
issuescout search 'No "Put Back" option for file/folder which was deleted by VS Code (macOS version)' --index artifacts/vscode-before-2021.json
```

## Tests

```sh
python -m unittest discover -s tests -v
```

The code is available under the [MIT License](LICENSE). Downloaded issue snapshots stay local in `artifacts/` and retain their original terms.
