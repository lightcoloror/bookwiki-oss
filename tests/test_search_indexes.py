from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from bookwiki.core import BookWikiApp, _practice_card_score
from bookwiki.db import BookWikiStore
from bookwiki.paths import BookWikiPaths
from bookwiki.services.retrieval import DeterministicEvidenceRetriever, tokenize_text


def test_existing_database_retains_order_limits_and_scope(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite"
    store = BookWikiStore(path)
    books = [store.upsert_book(t, tmp_path / t, "markdown", "ready")["id"] for t in ("a", "b", "empty")]
    for i, book in enumerate(books[:2]):
        store.add_chunks(book, [{"id": f"c{i}{j}", "ordinal": j} for j in (3, 1, 2)])
        store.add_evidence_cards([
            {"id": f"{letter}{i}", "book_id": book, "chunk_id": f"c{i}{j}"}
            for j, letter in enumerate("zam", 1)
        ])
    with closing(store.connect()) as conn, conn:
        # Simulate an existing, unindexed database. ID extrema are not date extrema.
        for name in ("idx_chunks_book_ordinal", "idx_evidence_cards_book_created_id", "idx_evidence_cards_book_id"):
            conn.execute(f"DROP INDEX IF EXISTS {name}")
        conn.execute("UPDATE evidence_cards SET created_at = CASE WHEN id LIKE 'a%' THEN '2020' ELSE '2019' END")
    old = store.list_evidence_cards(books[0])
    assert [c["id"] for c in old] == ["m0", "z0", "a0"]
    upgraded = BookWikiStore(path)
    reopened = BookWikiStore(path)
    with closing(reopened.connect()) as conn:
        indexes = {
            (table, tuple(r[0] for r in conn.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index,))))
            for table, index in conn.execute("SELECT tbl_name, name FROM sqlite_master WHERE type='index'")
        }
    assert {
        ("chunks", ("book_id", "ordinal")),
        ("evidence_cards", ("book_id", "created_at", "id")),
        ("evidence_cards", ("book_id", "id")),
    } <= indexes
    assert upgraded.list_evidence_cards(books[0], limit=2) == old[:2]
    assert reopened.list_evidence_cards(books[0], limit=0) == []
    assert [c["ordinal"] for c in reopened.list_chunks(books[0], limit=2)] == [1, 2]
    groups = [
        {"book_id": b, "card_count": 3, "min_created_at": "2019", "max_created_at": "2020",
         "min_id": f"a{i}", "max_id": f"z{i}"}
        for i, b in enumerate(books[:2])
    ]
    expected = {"book_ids": sorted(books[:2]), "card_count": 6, "groups": sorted(groups, key=lambda g: g["book_id"])}
    assert upgraded.evidence_corpus_state() == reopened.evidence_corpus_state([]) == expected
    assert reopened.evidence_corpus_state([books[2], books[0], books[0], ""]) == {
        "book_ids": sorted([books[0], books[2]]), "card_count": 3, "groups": groups[:1],
    }
    assert reopened.evidence_corpus_state(["missing"]) == {"book_ids": ["missing"], "card_count": 0, "groups": []}


def test_cached_search_sees_committed_insert_from_another_store(tmp_path: Path) -> None:
    app = BookWikiApp(BookWikiPaths(data_dir=tmp_path))
    book = app.store.upsert_book("demo", tmp_path / "demo", "markdown", "ready")["id"]
    app.store.add_chunks(book, [{"id": "c1", "ordinal": 1}, {"id": "c2", "ordinal": 2}])
    app.store.add_evidence_cards([{"id": "old", "book_id": book, "chunk_id": "c1", "quote": "普通材料"}])

    def search():
        return app.search_evidence("查找", backend="deterministic_v2", limit=1, record_run=False)

    first = search()
    assert search()["cache_hit"] is True
    BookWikiStore(app.store.db_path).add_evidence_cards([
        {"id": "new", "book_id": book, "chunk_id": "c2", "quote": "查找"}
    ])
    updated = search()
    assert updated["cache_hit"] is False
    assert updated["evidence_ids"] == ["new"]
    assert updated["source_lineage"]["corpus_fingerprint"] != first["source_lineage"]["corpus_fingerprint"]


@pytest.mark.parametrize("query", [
    "查找 查找", "AB_CD re-use 40", "中文 abc", "文", "查找 图", "Üñ Îç 🚀",
    "计划书 计划", "a - b", " ".join(f"word{i}" for i in range(80)),
])
def test_overlap_matches_the_public_tokenizer(query: str) -> None:
    texts = ("中文文档", "查找查找", "文", "计划书计划", "找 图", "AB_CD RE-USE 40",
             "other-abc ab_cd2 _re-use word21", "word21 word21 word22", "中\n文 abc", "🚀")
    cards = [{"id": str(i), "quote": text} for i, text in enumerate(texts)]
    result = DeterministicEvidenceRetriever().search(query, cards, limit=len(cards))
    assert len(result["hits"]) == len(cards)
    expected = set(tokenize_text(query))
    for hit in result["hits"]:
        assert hit["retrieval"]["query_overlap"] == len(expected.intersection(tokenize_text(hit["quote"])))
        assert hit["retrieval"]["query_term_count"] == len(expected)


def test_diversity_penalties_keep_stable_ties_and_can_skip_runners_up() -> None:
    cards = [
        {"id": name, "topic": topic, "book_id": book, "quote": "match", "metadata": {"ordinal": 1}}
        for name, topic, book in [("c", "Y", "B"), ("b", "X", "A"), ("a", "X", "A"), ("d", "X", "B")]
    ]
    hits = DeterministicEvidenceRetriever().search("match", cards, limit=4)["hits"]
    assert [hit["id"] for hit in hits] == ["a", "c", "b", "d"]


def test_legacy_keywords_and_noise_remain_case_insensitive() -> None:
    assert _practice_card_score({"topic": "GOAL", "quote": "Focus feedback"}) == 6
    assert _practice_card_score({"topic": "Goal", "quote": "COPYRIGHT WWW."}) == -6


@pytest.mark.parametrize(
    "query",
    ["图", " ".join(f"word{i}" for i in range(80)), " ".join(f"图{chr(0x4e00 + i)}" for i in range(80))],
    ids=["isolated-cjk", "long-ascii", "long-cjk"],
)
def test_overlap_skips_document_tokenization(monkeypatch, query: str) -> None:
    from bookwiki.services import retrieval

    document = "流程图 图 图片 图一图丁图丂 word21"
    expected = len(set(tokenize_text(query)) & set(tokenize_text(document)))
    counter = retrieval._overlap_counter(set(tokenize_text(query)))

    def reject_document_tokenization(_text):
        pytest.fail("document overlap fell back to the full tokenizer")

    monkeypatch.setattr(retrieval, "_terms", reject_document_tokenization)
    assert counter(document) == expected
