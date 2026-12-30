"""Render a read-only ranking snapshot in memory."""

from __future__ import annotations

import html
from typing import Any

from .core import BookWikiApp

GOLD_REVIEW_LIMIT = 8


def gold_review_page(app: BookWikiApp, query: dict[str, list[str]]) -> str:
    cases = app.retrieval_gold()["cases"]
    case_id = (query.get("case_id") or query.get("gold_case_id") or [""])[0]
    backend = (query.get("backend") or query.get("gold_backend") or ["deterministic_v2"])[0]
    selected = next((case for case in cases if case["case_id"] == case_id), None)
    if not selected:
        raise ValueError("Unknown review case")
    result = app.search_evidence(
        selected["query"], book_ids=selected.get("book_ids", []), backend=backend,
        limit=GOLD_REVIEW_LIMIT, record_run=False,
    )
    rows = "".join(
        _gold_candidate_card(hit, rank=i, checked=False) for i, hit in enumerate(result["hits"], 1)
    )
    return (
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>BookWiki</title>"
        "<style>body{margin:2em auto;max-width:52em;padding:1em;font:1rem/1.6 system-ui}"
        ".candidate{display:block;border-top:1px solid #ccc;padding:1em 0}.quote{white-space:pre-wrap}"
        "small{color:#456}input{display:none}details{margin-top:.5em}</style>"
        f"<main><h1>{html.escape(selected['query'])}</h1><p>{html.escape(backend)}</p>{rows}</main></html>"
    )


def workbench_retrieval_view(app: BookWikiApp, query: dict[str, list[str]], topic: str) -> dict:
    return {"gold_review_panel": gold_review_page(app, query), "topic": topic}


def _gold_candidate_card(hit: dict[str, Any], *, rank: int, checked: bool) -> str:
    evidence_id = str(hit.get("id") or "")
    metadata = hit.get("metadata") or {}
    retrieval_data = hit.get("retrieval") or {}
    context = hit.get("retrieval_context") or {}
    locator = str(metadata.get("header_path") or hit.get("locator") or "")
    score = retrieval_data.get("score")
    context_text = str(context.get("text") or "")
    context_html = (
        f"<details><summary>展开章节上下文 · {html.escape(str(context.get('mode') or ''))}</summary><div class='quote'>{html.escape(context_text[:2400])}</div></details>"
        if context_text
        else ""
    )
    return (
        f"<label class='candidate'><input type='hidden' name='expected_evidence_ids' value='{html.escape(evidence_id)}' {'checked' if checked else ''}>"
        f"<span><h3>#{rank} <code>{html.escape(evidence_id)}</code> · {html.escape(str(hit.get('topic') or ''))}</h3>"
        f"<small>book={html.escape(str(hit.get('book_id') or ''))} · score={html.escape(str(score if score is not None else 'n/a'))} · {html.escape(locator)}</small>"
        f"<div class='quote'>{html.escape(str(hit.get('quote') or '')[:1200])}</div>{context_html}</span></label>"
    )
