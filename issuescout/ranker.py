"""Corpus-trained text retrieval for GitHub issue drafts."""

import re
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
URL = re.compile(r"https?://[^\s>]+", re.IGNORECASE)
ISSUE_REFERENCE = re.compile(r"(?<!\w)#\d+\b")
DUPLICATE_LINE = re.compile(r"^\s*(?:[-*>]\s*)?duplicate(?:\s+of)?\s+(?:#|https?://).*$", re.I | re.M)
MARKDOWN_LINK = re.compile(r"!?\[([^\[\]\n]*)\]\(https?://[^\s)]+\)", re.I)
INLINE_TAG = re.compile(r"</?(?:kbd|code|strong|em|b|i|br|sub|sup)\s*/?>", re.I)
SPACE = re.compile(r"\s+")
COMMON = frozenset("the a an and to of in on for is it this that was are were with at from as be by i you we have has or issue bug".split())


@dataclass(frozen=True, slots=True)
class Issue:
    number: int
    title: str
    body: str = ""
    url: str = ""
    state: str = "open"
    created_at: str = ""
    updated_at: str = ""


def clean_text(text: str, limit: int) -> str:
    text = HTML_COMMENT.sub(" ", text)
    text = DUPLICATE_LINE.sub(" ", text)
    text = URL.sub(" ", text)
    text = ISSUE_REFERENCE.sub(" ", text)
    return SPACE.sub(" ", text).strip()[:limit]


def issue_text(title: str, body: str) -> str:
    title = clean_text(title, 350)
    return f"{title} {title} {title} {clean_text(body, 3000)}".strip()


class IssueIndex:
    def __init__(self, issues: list[Issue]):
        self.issues = sorted({issue.number: issue for issue in issues}.values(), key=lambda issue: -issue.number)
        if not self.issues:
            raise ValueError("The issue index is empty")
        texts = [issue_text(issue.title, issue.body) for issue in self.issues]
        self.word = TfidfVectorizer(
            token_pattern=r"(?u)\b\w[\w+.-]*\w\b|\b\w\b", ngram_range=(1, 2),
            sublinear_tf=True, max_features=80_000, dtype=np.float32,
        )
        if not any(re.search(r"\w", text) for text in texts):
            raise ValueError("The index has no searchable issue text")
        self.word_matrix = self.word.fit_transform(texts)
        self.feature_names = self.word.get_feature_names_out()

    @cached_property
    def character_index(self):
        vectorizer = TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
            max_features=60_000, dtype=np.float32,
        )
        matrix = vectorizer.fit_transform(issue_text(issue.title, issue.body) for issue in self.issues)
        return vectorizer, matrix

    def search(self, title: str, body: str = "", limit: int = 5, *, before: str | None = None,
               exclude: int | None = None, strategy: str = "word") -> list[dict]:
        if strategy not in {"word", "hybrid"}:
            raise ValueError("Expected the 'word' or 'hybrid' search strategy")
        if not 1 <= limit <= 100:
            raise ValueError("Result limit must be between 1 and 100")
        query = issue_text(title, body)
        if not query:
            return []
        word_query = self.word.transform([query])
        word_scores = (self.word_matrix @ word_query.T).toarray().ravel()
        scores = word_scores
        if strategy == "hybrid":
            vectorizer, matrix = self.character_index
            char_query = vectorizer.transform([query])
            char_scores = (matrix @ char_query.T).toarray().ravel()
            scores = 0.6 * word_scores + 0.4 * char_scores
        positions = np.flatnonzero(scores > 0)
        if before is not None or exclude is not None:
            positions = np.array([
                i for i in positions
                if self.issues[i].number != exclude
                and (before is None or (self.issues[i].created_at and self.issues[i].created_at < before))
            ], dtype=int)
        ranked = positions[np.argsort(-scores[positions], kind="stable")[:limit]]
        results = []
        for i in ranked:
            issue = self.issues[i]
            overlap = self.word_matrix.getrow(i).multiply(word_query).tocoo()
            weights = np.argsort(-overlap.data, kind="stable")
            terms = []
            for j in weights:
                term = str(self.feature_names[overlap.col[j]])
                if any(word not in COMMON for word in term.split()) and not any(term in prior for prior in terms):
                    terms.append(term)
                if len(terms) == 4:
                    break
            results.append({
                "number": issue.number, "title": issue.title, "url": issue.url, "state": issue.state,
                "score": min(1.0, float(scores[i])), "matched_terms": terms,
                "snippet": snippet_for(issue.body, terms),
            })
        return results


def snippet_for(body: str, terms: list[str]) -> str:
    body = MARKDOWN_LINK.sub(r"\1", body)
    body = INLINE_TAG.sub("", body)
    text = clean_text(body, 3000)
    if len(text) <= 220:
        return text
    lower = text.lower()
    hit = next((position for term in terms if (position := lower.find(term)) >= 0), 0)
    start = max(0, hit - 45)
    end = start + 220
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")
