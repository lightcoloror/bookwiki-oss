from __future__ import annotations

from typing import Any, Callable

from . import retrieval


class EvidenceRetrievalService:
    """The two local ranking strategies share the same reader and cache."""

    def __init__(self, store, chunks_for_book: Callable, legacy_selector: Callable, retriever) -> None:
        self.store = store
        self.chunks_for_book = chunks_for_book
        self.legacy_selector = legacy_selector
        self.deterministic_retriever = retriever
        self.cache = retrieval.RetrievalQueryCache()

    def search(
        self,
        query: str,
        *,
        book_ids: list[str] | None = None,
        backend: str | None = None,
        limit: int = retrieval.DEFAULT_SEARCH_LIMIT,
    ) -> dict[str, Any]:
        clean_query = query.strip()
        if not clean_query:
            raise ValueError("query is required")
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer")
        requested_backend = (backend or "legacy").strip().lower()
        if requested_backend not in {"legacy", "deterministic_v2"}:
            raise ValueError(f"Unsupported retrieval backend: {requested_backend}")

        selected_books = self.books(book_ids)
        selected_book_ids = [str(book["id"]) for book in selected_books]
        corpus_state = self.store.evidence_corpus_state(selected_book_ids)
        evidence_books = {str(item.get("book_id") or "") for item in corpus_state.get("groups") or []}
        books_without_evidence = [book_id for book_id in selected_book_ids if book_id not in evidence_books]
        cache_key = retrieval.retrieval_cache_key(
            backend=requested_backend,
            query=clean_query,
            limit=max(1, limit),
            corpus_state={**corpus_state, "ordered_scope": selected_book_ids},
        )
        cached = self.cache.get(cache_key)
        if cached is not None:
            cached["cache_hit"] = True
            cached["latency_ms"] = 0.0
            return cached

        cards = self.cards_for_books(selected_books)
        if requested_backend == "legacy":
            hits = self.legacy_selector(cards, limit=max(1, limit))
            for card in hits:
                card["retrieval"] = {"backend": "legacy", "score": None}
            result = {"backend": "legacy", "query": clean_query, "hits": hits, "hit_count": len(hits), "latency_ms": 0.0, "fallback_reason": ""}
        else:
            result = self._deterministic_search(clean_query, cards, limit)

        result["requested_backend"] = requested_backend
        result["provider"] = str(result.get("backend") or requested_backend)
        result["tool_version"] = "bookwiki-retrieval-v2"
        result["evaluation_version"] = "retrieval-eval-v1"
        result["book_ids"] = selected_book_ids
        result["books_without_evidence"] = books_without_evidence
        result["evidence_ids"] = [str(card.get("id") or "") for card in result["hits"]]
        result["cache_hit"] = False
        result["cache"] = self.cache.stats()
        result["source_lineage"] = {
            "book_ids": selected_book_ids,
            "evidence_card_count": int(corpus_state.get("card_count") or 0),
            "corpus_fingerprint": retrieval.corpus_state_fingerprint(corpus_state),
        }
        if not result.get("fallback_reason"):
            self.cache.put(cache_key, result)
        return result

    def books(self, book_ids: list[str] | None) -> list[dict[str, Any]]:
        if not book_ids:
            return self.store.list_books()
        books = []
        for book_id in dict.fromkeys(book_ids):
            book = self.store.get_book(book_id)
            if not book:
                raise ValueError(f"Book not found: {book_id}")
            books.append(book)
        return books

    def cards_for_books(self, books: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cards = []
        for book in books:
            chunks = {str(item.get("id") or ""): item for item in self.chunks_for_book(book, limit=-1)}
            for stored in self.store.list_evidence_cards(str(book["id"]), limit=-1):
                card = dict(stored)
                chunk = chunks.get(str(card.get("chunk_id") or "")) or {}
                card["_chunk_context"] = {
                    "ordinal": int(chunk.get("ordinal") or (card.get("metadata") or {}).get("ordinal") or 0),
                    "heading": str(chunk.get("heading") or card.get("topic") or ""),
                    "text": str(chunk.get("text") or card.get("quote") or ""),
                }
                cards.append(card)
        return cards

    def _deterministic_search(self, query: str, cards: list[dict[str, Any]], limit: int) -> dict[str, Any]:
        result = self.deterministic_retriever.search(query, cards, limit=max(1, limit))
        return self._expand_context(result, cards)

    def _expand_context(self, result: dict[str, Any], cards: list[dict[str, Any]]) -> dict[str, Any]:
        result["hits"] = retrieval.expand_retrieval_context(
            result["hits"],
            cards,
        )
        result["context_expansion"] = retrieval.context_expansion_summary(result["hits"])
        return result
