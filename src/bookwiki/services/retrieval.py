from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections import OrderedDict
from copy import deepcopy
from typing import Any, Callable


DEFAULT_SEARCH_LIMIT = 5
TOKENIZER_VERSION = "bookwiki-terms-v1"
CONTEXT_VERSION = "bookwiki-hierarchical-context-v3"
_WORD_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")
_HAN_CHAR = r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002a6df]"
_HAN_RUN = re.compile(_HAN_CHAR + "+")


class DeterministicEvidenceRetriever:
    name = "deterministic_v2"

    def search(self, query: str, cards: list[dict[str, Any]], *, limit: int) -> dict[str, Any]:
        started = time.perf_counter()
        query_terms = _terms(query)
        count_overlap = _overlap_counter(query_terms)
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
            overlap = count_overlap(text)
            coverage = overlap / max(1, len(query_terms))
            importance = {"high": 3.0, "medium": 1.5, "low": 0.5}.get(str(metadata.get("importance") or "medium"), 1.0)
            role = 1.5 if str(metadata.get("role") or "") in {"core_concept", "case_or_example"} else 0.5
            quote_bonus = min(1.5, len(str(card.get("quote") or "")) / 240.0)
            score = coverage * 12.0 + overlap * 1.5 + importance + role + quote_bonus
            scored.append((score, int(metadata.get("ordinal") or 0), str(card.get("id") or ""), card, overlap))

        seed_ordinals: dict[str, list[int]] = {}
        matches = (item for item in scored if item[4] > 0)
        for _score, ordinal, _id, card, _overlap in sorted(matches, key=lambda item: (-item[0], item[1], item[2])):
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
        remaining = scored
        while remaining and len(selected) < max(1, limit):
            best_index = 0
            best_adjusted = float("-inf")
            for index, (score, _ordinal, _id, card, _overlap) in enumerate(remaining):
                # Scores descend and diversity only subtracts. A later tie
                # cannot displace the first maximum in the original scan.
                if score <= best_adjusted:
                    break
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


class RetrievalQueryCache:
    """Small process-local cache keyed by corpus fingerprint and query."""

    def __init__(self, *, max_size: int = 100, ttl_seconds: float = 300.0) -> None:
        self.max_size = max(1, int(max_size))
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self._items: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    def get(self, key: str) -> dict[str, Any] | None:
        item = self._items.get(key)
        if not item:
            return None
        created_at, value = item
        if self.ttl_seconds and time.monotonic() - created_at > self.ttl_seconds:
            del self._items[key]
            return None
        self._items.move_to_end(key)
        return deepcopy(value)

    def put(self, key: str, value: dict[str, Any]) -> None:
        self._items[key] = (time.monotonic(), deepcopy(value))
        self._items.move_to_end(key)
        while len(self._items) > self.max_size:
            self._items.popitem(last=False)

    def clear(self) -> None:
        self._items.clear()

    def stats(self) -> dict[str, Any]:
        return {"size": len(self._items), "max_size": self.max_size, "ttl_seconds": self.ttl_seconds}


def corpus_state_fingerprint(corpus_state: dict[str, Any]) -> str:
    payload = {
        "book_ids": sorted(str(item) for item in corpus_state.get("book_ids") or []),
        "card_count": int(corpus_state.get("card_count") or 0),
        "groups": corpus_state.get("groups") or [],
        "tokenizer_version": TOKENIZER_VERSION,
        "context_version": CONTEXT_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def retrieval_cache_key(*, backend: str, query: str, limit: int, corpus_state: dict[str, Any]) -> str:
    payload = {
        "backend": backend,
        "query": query.strip(),
        "ordered_scope": corpus_state.get("ordered_scope", []),
        "limit": max(1, int(limit)),
        "fingerprint": corpus_state_fingerprint(corpus_state),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def expand_retrieval_context(
    hits: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    *,
    parent_merge_threshold: float = 0.5,
    adjacent_window: int = 1,
    max_context_members: int = 8,
) -> list[dict[str, Any]]:
    """Attach parent-section or adjacent evidence context without replacing hit IDs."""

    groups: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        groups.setdefault(_context_group_key(card), []).append(card)
    for members in groups.values():
        members.sort(key=lambda item: (int((item.get("metadata") or {}).get("ordinal") or 0), str(item.get("id") or "")))
    hit_groups: dict[str, int] = {}
    for hit in hits:
        key = _context_group_key(hit)
        hit_groups[key] = hit_groups.get(key, 0) + 1
    expanded = []
    for hit in hits:
        item = deepcopy(hit)
        key = _context_group_key(item)
        members = groups.get(key) or [item]
        ratio = hit_groups.get(key, 0) / max(1, len(members))
        ordinal = int((item.get("metadata") or {}).get("ordinal") or 0)
        if len(members) > 1 and ratio > float(parent_merge_threshold):
            selected = members[: max(1, max_context_members)]
            mode = "parent_merge"
        else:
            selected = [
                member
                for member in members
                if abs(int((member.get("metadata") or {}).get("ordinal") or 0) - ordinal) <= max(0, adjacent_window)
            ][: max(1, max_context_members)]
            mode = "adjacent_window" if len(selected) > 1 else "single"
        context_texts = [_context_member_text(member) for member in selected]
        item["retrieval_context"] = {
            "schema_version": 1,
            "mode": mode,
            "group_key": key,
            "matched_ratio": round(ratio, 4),
            "parent_merge_threshold": float(parent_merge_threshold),
            "evidence_ids": [str(member.get("id") or "") for member in selected],
            "chunk_ids": [str(member.get("chunk_id") or "") for member in selected],
            "text": "\n\n".join(text for text in context_texts if text),
        }
        item.setdefault("retrieval", {})["context_mode"] = mode
        expanded.append(item)
    return expanded


def context_expansion_summary(hits: list[dict[str, Any]]) -> dict[str, Any]:
    modes: dict[str, int] = {}
    expanded_ids: set[str] = set()
    for hit in hits:
        context = hit.get("retrieval_context") or {}
        mode = str(context.get("mode") or "none")
        modes[mode] = modes.get(mode, 0) + 1
        expanded_ids.update(str(item) for item in context.get("evidence_ids") or [] if str(item))
    return {"hit_count": len(hits), "modes": modes, "expanded_evidence_count": len(expanded_ids)}


def retrieval_metrics(cases: list[dict[str, Any]], *, k: int = 5) -> dict[str, Any]:
    approved = [case for case in cases if str(case.get("status") or "") == "approved"]
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    traceable = 0
    retrieved_count = 0
    source_coverages: list[float] = []
    adjacent_hits = 0
    latencies = []
    for case in approved:
        expected = [str(item) for item in case.get("expected_evidence_ids") or [] if str(item)]
        results = list(case.get("results") or [])[: max(1, k)]
        result_ids = [str(item.get("evidence_id") or item.get("id") or "") for item in results]
        expected_set = set(expected)
        recalls.append(len(expected_set.intersection(result_ids)) / max(1, len(expected_set)))
        rank = next((index + 1 for index, evidence_id in enumerate(result_ids) if evidence_id in expected_set), 0)
        reciprocal_ranks.append(1.0 / rank if rank else 0.0)
        for item in results:
            retrieved_count += 1
            if item.get("chunk_id") and item.get("locator") and item.get("evidence_id"):
                traceable += 1
        expected_books = {str(item) for item in case.get("expected_book_ids") or [] if str(item)}
        result_books = {str(item.get("book_id") or "") for item in results if str(item.get("book_id") or "")}
        source_coverages.append(len(expected_books.intersection(result_books)) / max(1, len(expected_books)) if expected_books else 1.0)
        if any(bool(item.get("adjacent_to_expected")) for item in results):
            adjacent_hits += 1
        latencies.append(float(case.get("latency_ms") or 0.0))
    return {
        "schema_version": 1,
        "approved_case_count": len(approved),
        "candidate_case_count": len(cases) - len(approved),
        "k": max(1, k),
        "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 4),
        "mrr_at_k": round(sum(reciprocal_ranks) / max(1, len(reciprocal_ranks)), 4),
        "evidence_trace_rate": round(traceable / max(1, retrieved_count), 4),
        "source_coverage": round(sum(source_coverages) / max(1, len(source_coverages)), 4),
        "adjacent_hit_rate": round(adjacent_hits / max(1, len(approved)), 4),
        "p95_latency_ms": round(_percentile(latencies, 0.95), 3),
    }


def tokenize_text(value: str) -> list[str]:
    lowered = value.lower()
    terms = _WORD_PATTERN.findall(lowered)
    for run in _HAN_RUN.findall(lowered):
        if len(run) == 1:
            terms.append(run)
            continue
        terms.extend(run[index : index + 2] for index in range(len(run) - 1))
    return terms


def _terms(value: str) -> set[str]:
    return set(tokenize_text(value))


def _overlap_counter(query_terms: set[str]) -> Callable[[str], int]:
    words = {term for term in query_terms if term.isascii()}
    singletons = {term for term in query_terms - words if len(term) == 1}
    bigrams = query_terms - words - singletons
    isolated = None
    if singletons:
        chars = re.escape("".join(sorted(singletons)))
        # Check both neighbours after matching a candidate, so unrelated text is skipped cheaply.
        isolated = re.compile(rf"[{chars}](?<!{_HAN_CHAR}{{2}})(?!{_HAN_CHAR})")

    pair_starts = None
    if len(bigrams) > 32:
        # Index the first characters of queried pairs. Advancing one
        # character at a time preserves overlapping bigrams.
        initials = re.escape("".join(sorted({pair[0] for pair in bigrams})))
        pair_starts = re.compile(f"[{initials}]")

    def count(text: str) -> int:
        if pair_starts is None:
            pairs = sum(term in text for term in bigrams)
        else:
            matches = {text[m.start():m.start() + 2] for m in pair_starts.finditer(text)}
            pairs = len(bigrams.intersection(matches))
        singles = len(set(isolated.findall(text))) if isolated else 0
        word_count = len(words.intersection(_WORD_PATTERN.findall(text.lower()))) if words else 0
        return pairs + singles + word_count

    return count


def _context_group_key(card: dict[str, Any]) -> str:
    metadata = card.get("metadata") or {}
    parent = str(metadata.get("parent_header_path") or "")
    header = str(metadata.get("header_path") or "")
    path = parent if parent not in {"", "/"} else header
    return f"{card.get('book_id', '')}:{path or card.get('chunk_id', '')}"


def _context_member_text(card: dict[str, Any]) -> str:
    chunk_context = card.get("_chunk_context") or {}
    heading = str(chunk_context.get("heading") or card.get("topic") or "").strip()
    text = str(chunk_context.get("text") or card.get("quote") or "").strip()
    if heading and text:
        return f"### {heading}\n{text}"
    return text or heading


def _percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(len(ordered) * ratio) - 1))
    return ordered[index]
