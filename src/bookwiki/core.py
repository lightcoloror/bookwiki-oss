from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .db import BookWikiStore
from .paths import BookWikiPaths
from .services import retrieval
from .services.retrieval_application import EvidenceRetrievalService


def _enrich_chunks_with_hierarchy(book: dict[str, Any], chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hierarchy = dict(book.get("metadata", {}).get("chunk_hierarchy") or {})
    by_ordinal = dict(hierarchy.get("by_ordinal") or {})
    enriched: list[dict[str, Any]] = []
    for chunk in chunks:
        row = dict(chunk)
        metadata = dict(by_ordinal.get(str(int(row.get("ordinal") or 0))) or {})
        if metadata:
            row.update(metadata)
            row["metadata"] = metadata
        else:
            row["metadata"] = {}
        enriched.append(row)
    return enriched


def _select_practice_cards(cards: list[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
    scored = [(card, _practice_card_score(card)) for card in cards]
    positive = [item for item in scored if item[1] > 0]
    candidates = positive or scored
    candidates.sort(key=lambda item: (-item[1], int(item[0].get("metadata", {}).get("ordinal") or 0), str(item[0].get("id") or "")))
    return [card for card, _score in candidates[:limit]]


def _practice_card_score(card: dict[str, Any]) -> int:
    topic = str(card.get("topic") or "")
    quote = str(card.get("quote") or "")
    text = f"{topic}\n{quote}".lower()
    score = 0
    importance = str(card.get("metadata", {}).get("importance") or "")
    role = str(card.get("metadata", {}).get("role") or "")
    if importance == "high":
        score += 6
    elif importance == "medium":
        score += 3
    if role in {"core_concept", "case_or_example"}:
        score += 3
    practical_keywords = [
        "客户",
        "反馈",
        "行动",
        "原则",
        "判断",
        "选择",
        "目标",
        "习惯",
        "要事",
        "沟通",
        "理赔",
        "文案",
        "朋友圈",
        "复盘",
        "plan",
        "goal",
        "objective",
        "key result",
        "focus",
        "choice",
        "customer",
        "feedback",
        "action",
        "decision",
    ]
    score += sum(2 for keyword in practical_keywords if keyword in text)
    if 80 <= len(quote) <= 1200:
        score += 2
    if len(quote) > 1200:
        score -= 1
    noisy_patterns = [
        "contents",
        "table of contents",
        "copyright",
        "all rights reserved",
        "click",
        "http://",
        "https://",
        "www.",
        "isbn",
        "acknowledg",
        "references",
    ]
    score -= sum(4 for pattern in noisy_patterns if pattern in text)
    if re.fullmatch(r"chapter\s+\d+", topic.strip(), flags=re.IGNORECASE):
        score -= 3
    if len(topic.strip()) <= 2:
        score -= 2
    return score


class BookWikiApp:
    store_class = BookWikiStore
    retriever_class = retrieval.DeterministicEvidenceRetriever
    selector = staticmethod(_select_practice_cards)

    def __init__(self, paths: BookWikiPaths | None = None) -> None:
        self.paths = paths or BookWikiPaths.default()
        self.store = self.store_class(self.paths.data_dir / "bookwiki.sqlite")
        self.retrieval_service = EvidenceRetrievalService(
            self.store, self._chunks_for_book, self.selector, self.retriever_class()
        )

    def _retrieval_gold_path(self) -> Path:
        return self.paths.data_dir / "gold.json"

    def retrieval_gold(self) -> dict[str, Any]:
        return json.loads(self._retrieval_gold_path().read_bytes())

    def _chunks_for_book(self, book: dict[str, Any], *, limit: int = 50) -> list[dict[str, Any]]:
        chunks = self.store.list_chunks(book["id"], limit=limit)
        return _enrich_chunks_with_hierarchy(book, chunks)

    def search_evidence(
        self,
        query: str,
        *,
        book_ids: list[str] | None = None,
        backend: str = "",
        limit: int = retrieval.DEFAULT_SEARCH_LIMIT,
        record_run: bool = False,
    ) -> dict[str, Any]:
        if record_run:
            raise ValueError("This edition does not persist search history")
        return self.retrieval_service.search(
            query,
            book_ids=book_ids,
            backend=backend,
            limit=limit,
        )
