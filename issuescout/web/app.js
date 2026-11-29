"use strict";

const $ = (id) => document.getElementById(id);
const form = $("issue-form");
const titleInput = $("title");
const submit = $("search");
const feedback = $("feedback");
const resultList = $("result-list");
const resultCount = $("result-count");
const scoreNote = $("score-note");
let searching = false;

function issueLink(url, title) {
  let destination;
  try {
    destination = new URL(url);
  } catch {
    return document.createTextNode(title);
  }
  if (destination.protocol !== "https:") return document.createTextNode(title);

  const link = document.createElement("a");
  link.href = destination.href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = title;
  return link;
}

function renderResult(issue) {
  const row = $("result-template").content.firstElementChild.cloneNode(true);
  row.querySelector(".issue-number").textContent = "#" + issue.number;
  const state = row.querySelector(".issue-state");
  state.textContent = issue.state;
  state.dataset.state = issue.state;
  const score = row.querySelector(".issue-score");
  score.hidden = !Number.isFinite(issue.score);
  if (!score.hidden) {
    score.textContent = "Similarity " + issue.score.toFixed(3);
  }
  row.querySelector(".issue-title").append(issueLink(issue.url, issue.title));
  const snippet = row.querySelector(".issue-snippet");
  snippet.textContent = issue.snippet;
  snippet.hidden = !issue.snippet;

  const terms = row.querySelector(".term-list");
  for (const term of issue.matched_terms) {
    const chip = document.createElement("li");
    chip.textContent = term;
    terms.append(chip);
  }
  terms.hidden = terms.children.length === 0;
  return row;
}

function showFeedback(message, kind = "") {
  feedback.textContent = message;
  feedback.dataset.kind = kind;
  feedback.classList.toggle("is-summary", kind === "summary");
}

function showResults(results) {
  const hasMatches = results.length > 0;
  resultList.replaceChildren(...results.map(renderResult));
  resultList.hidden = !hasMatches;
  resultCount.hidden = !hasMatches;
  scoreNote.hidden = !hasMatches;
  if (!hasMatches) {
    showFeedback("No matching issues found. Try an error message or a more specific term.");
    return;
  }
  const countLabel = results.length === 1 ? "1 match" : results.length + " matches";
  resultCount.textContent = countLabel;
  showFeedback(countLabel + " found.", "summary");
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error("HTTP " + response.status);
  return response.json();
}

async function loadIndexInfo() {
  const status = $("index-status");
  try {
    const info = await requestJson("/api/info");
    const count = new Intl.NumberFormat().format(info.issue_count);
    const unit = info.issue_count === 1 ? " indexed issue" : " indexed issues";
    status.textContent = info.repository + " · " + count + unit;
    if (info.source) status.title = "Index source " + info.source;
  } catch {
    status.textContent = "Repository index unavailable";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (searching) return;

  const title = titleInput.value.trim();
  if (!title) {
    titleInput.setCustomValidity("Enter a title for your issue draft.");
    titleInput.reportValidity();
    return;
  }

  searching = true;
  submit.disabled = true;
  resultList.hidden = true;
  resultCount.hidden = true;
  scoreNote.hidden = true;
  showFeedback("Searching the local index…");
  try {
    const payload = await requestJson("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, body: $("body").value.trim(), limit: 5 }),
    });
    showResults(payload.results);
  } catch {
    showFeedback("Search failed. Check that the local server is running, then try again.", "error");
  } finally {
    searching = false;
    submit.disabled = false;
  }
});

titleInput.addEventListener("input", () => titleInput.setCustomValidity(""));
submit.disabled = false;
loadIndexInfo();
