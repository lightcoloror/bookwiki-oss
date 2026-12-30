"""Frozen pre-index reference. Used only by the comparison driver."""

from __future__ import annotations

import re
import time
from contextlib import closing
from typing import Any

from bookwiki.core import BookWikiApp
from bookwiki.db import TABLES, BookWikiStore


class ReferenceStore(BookWikiStore):
    schema = TABLES

    def evidence_corpus_state(self, book_ids: list[str] | None = None) -> dict[str, Any]:
        selected = sorted({str(item) for item in book_ids or [] if str(item)})
        params: list[Any] = []
        where = ""
        if selected:
            placeholders = ",".join("?" for _ in selected)
            where = f" WHERE book_id IN ({placeholders})"
            params.extend(selected)
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                f"""
                SELECT book_id, COUNT(*) AS card_count, MIN(created_at) AS min_created_at,
                       MAX(created_at) AS max_created_at, MIN(id) AS min_id, MAX(id) AS max_id
                FROM evidence_cards{where}
                GROUP BY book_id
                ORDER BY book_id
                """,
                params,
            ).fetchall()
        groups = [
            {
                "book_id": str(row["book_id"]),
                "card_count": int(row["card_count"]),
                "min_created_at": str(row["min_created_at"] or ""),
                "max_created_at": str(row["max_created_at"] or ""),
                "min_id": str(row["min_id"] or ""),
                "max_id": str(row["max_id"] or ""),
            }
            for row in rows
        ]
        return {
            "book_ids": selected or [item["book_id"] for item in groups],
            "card_count": sum(item["card_count"] for item in groups),
            "groups": groups,
        }


def _practice_card_score(card: dict[str, Any]) -> int:
    topic = str(card.get("topic") or "")
    quote = str(card.get("quote") or "")
    text = f"{topic}\n{quote}"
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
    score += sum(2 for keyword in practical_keywords if keyword.lower() in text.lower())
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
    score -= sum(4 for pattern in noisy_patterns if pattern in text.lower())
    if re.fullmatch(r"chapter\s+\d+", topic.strip(), flags=re.IGNORECASE):
        score -= 3
    if len(topic.strip()) <= 2:
        score -= 2
    return score


def _select_practice_cards(cards: list[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
    scored = [(card, _practice_card_score(card)) for card in cards]
    positive = [item for item in scored if item[1] > 0]
    candidates = positive or scored
    candidates.sort(key=lambda item: (-item[1], int(item[0].get("metadata", {}).get("ordinal") or 0), str(item[0].get("id") or "")))
    return [card for card, _score in candidates[:limit]]


def tokenize_text(value: str) -> list[str]:
    lowered = value.lower()
    terms = list(re.findall(r"[a-z0-9][a-z0-9_-]{1,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    for run in chinese_runs:
        if len(run) == 1:
            terms.append(run)
            continue
        terms.extend(run[index : index + 2] for index in range(len(run) - 1))
    return terms


def _terms(value: str) -> set[str]:
    return set(tokenize_text(value))


class DeterministicEvidenceRetriever:
    name = "deterministic_v2"

    def search(self, query: str, cards: list[dict[str, Any]], *, limit: int) -> dict[str, Any]:
        started = time.perf_counter()
        query_terms = _terms(query)
        scored = []
        for card in cards:
            metadata = card.get("metadata") or {}
            text = "\n".join(
                [
                    str(card.get("topic") or ""),
                    str(card.get("quote") or ""),
                    str(card.get("interpretation") or ""),
                    str(card.get("locator") or ""),
                    str(metadata.get("header_path") or ""),
                ]
            )
            card_terms = _terms(text)
            overlap = len(query_terms & card_terms)
            coverage = overlap / max(1, len(query_terms))
            importance = {"high": 3.0, "medium": 1.5, "low": 0.5}.get(str(metadata.get("importance") or "medium"), 1.0)
            role = 1.5 if str(metadata.get("role") or "") in {"core_concept", "case_or_example"} else 0.5
            quote_bonus = min(1.5, len(str(card.get("quote") or "")) / 240.0)
            score = coverage * 12.0 + overlap * 1.5 + importance + role + quote_bonus
            scored.append((score, int(metadata.get("ordinal") or 0), str(card.get("id") or ""), card, overlap))

        seed_ordinals: dict[str, list[int]] = {}
        for _score, ordinal, _id, card, overlap in sorted(scored, key=lambda item: (-item[0], item[1], item[2])):
            if overlap <= 0:
                continue
            book_id = str(card.get("book_id") or "")
            seeds = seed_ordinals.setdefault(book_id, [])
            if len(seeds) < 3:
                seeds.append(ordinal)
        adjacency_bonus: dict[str, float] = {}
        rescored = []
        for score, ordinal, evidence_id, card, overlap in scored:
            book_id = str(card.get("book_id") or "")
            bonus = 1.25 if overlap == 0 and any(abs(ordinal - seed) == 1 for seed in seed_ordinals.get(book_id, [])) else 0.0
            adjacency_bonus[evidence_id] = bonus
            rescored.append((score + bonus, ordinal, evidence_id, card, overlap))
        scored = sorted(rescored, key=lambda item: (-item[0], item[1], item[2]))

        selected: list[dict[str, Any]] = []
        seen_books: dict[str, int] = {}
        seen_topics: dict[str, int] = {}
        remaining = list(scored)
        while remaining and len(selected) < max(1, limit):
            best_index = 0
            best_adjusted = float("-inf")
            for index, (score, _ordinal, _id, card, _overlap) in enumerate(remaining):
                book_id = str(card.get("book_id") or "")
                topic = str(card.get("topic") or "")
                adjusted = score - seen_books.get(book_id, 0) * 0.7 - seen_topics.get(topic, 0) * 1.0
                if adjusted > best_adjusted:
                    best_adjusted = adjusted
                    best_index = index
            score, _ordinal, _id, card, overlap = remaining.pop(best_index)
            enriched = dict(card)
            enriched["retrieval"] = {
                "backend": self.name,
                "score": round(score, 4),
                "query_overlap": overlap,
                "query_term_count": len(query_terms),
                "adjacency_bonus": adjacency_bonus.get(str(card.get("id") or ""), 0.0),
            }
            selected.append(enriched)
            book_id = str(card.get("book_id") or "")
            topic = str(card.get("topic") or "")
            seen_books[book_id] = seen_books.get(book_id, 0) + 1
            seen_topics[topic] = seen_topics.get(topic, 0) + 1

        return {
            "backend": self.name,
            "query": query,
            "hits": selected,
            "hit_count": len(selected),
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "fallback_reason": "",
        }


class ReferenceApp(BookWikiApp):
    store_class = ReferenceStore
    retriever_class = DeterministicEvidenceRetriever
    selector = staticmethod(_select_practice_cards)
