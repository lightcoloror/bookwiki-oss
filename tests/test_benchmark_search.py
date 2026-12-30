from contextlib import closing
from pathlib import Path

import pytest

from bookwiki.services.retrieval import _overlap_counter, tokenize_text


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import benchmark_search
    return benchmark_search


def test_q26_exercises_long_han_pairs_and_ascii_words(bench) -> None:
    query = next(case["query"] for case in bench.cases() if case["case_id"] == "q26")
    terms = set(tokenize_text(query))
    assert len({t for t in terms if not t.isascii() and len(t) == 2}) > 32
    assert {"数据", "据索", "索引", "feedback", "word39"} <= terms
    count = _overlap_counter(terms)
    assert count("数据索引 数据索引 FEEDBACK word391") == 4
    assert count(query) == len(terms)


def test_setup_uses_the_measured_revision_indexes(bench, tmp_path, monkeypatch) -> None:
    # A fixture prepared on a newer checkout must not lend its indexes to the baseline.
    monkeypatch.setenv("BOOKWIKI_DEMO_DATA", str(tmp_path))
    db = tmp_path / "synthetic.sqlite"
    store = bench.BookWikiStore(db)
    with closing(store.connect()) as conn, conn:
        conn.execute("DROP INDEX idx_chunks_book_ordinal")
    gold = tmp_path / "gold.json"
    gold.write_bytes(bench.encode({"cases": bench.cases()}))
    manifest = dict(db_sha256=bench.digest(db), queries_sha256=bench.digest(gold), counts=store.counts(),
                    index_ddl=["CREATE INDEX fixture_only ON chunks(heading)"])
    (tmp_path / "manifest.json").write_bytes(bench.encode(manifest))
    bench.setup(tmp_path, tmp_path / "before")
    with closing(bench.sqlite3.connect(tmp_path / "before" / "data" / "bookwiki.sqlite")) as conn:
        indexes = {row[1] for row in conn.execute("PRAGMA index_list('chunks')")}
    assert "idx_chunks_book_ordinal" in indexes
    assert "fixture_only" not in indexes


def test_p95_requires_thirty_percent_in_every_group(bench, tmp_path, monkeypatch) -> None:
    # Of 20 samples, one outlier leaves p95 unchanged. Two breach just one
    # group while every pooled p95 still meets the target.
    # Isolate the timing gate. The tiny fake payload has its own reference.
    monkeypatch.setattr(bench, "check_digest", lambda key, data: None if data == b"{}" else pytest.fail(key))
    monkeypatch.setattr(bench, "cases", lambda: [{"case_id": "q19", "query": "图"}])
    monkeypatch.setattr(bench, "schedule", lambda: (
        (r, backend, 19, entry) for r in range(1, 21) for backend in bench.BACKENDS for entry in bench.ENTRIES
    ))
    setup = dict(fixture={}, driver_sha256="same", entries=bench.ENTRIES, backends=bench.BACKENDS,
                 rounds=20, limit=bench.LIMIT, index_build_ms=0)
    for label, ms, outliers in (("before", 100, 0), ("exact", 70, 1), ("slow", 70, 2)):
        folder = tmp_path / label
        folder.mkdir()
        (folder / "setup.json").write_bytes(bench.encode({**setup, "baseline": label == "before"}))
        with (folder / "timings.jsonl").open("wb") as out:
            for run, backend, _, entry in bench.schedule():
                payload = folder / f"{backend}-q19.json"
                payload.write_bytes(b"{}")
                for phase in ("cold", "warm"):
                    slow = run <= outliers and (backend, entry, phase) == ("legacy", "web", "warm")
                    row = dict(round=run, backend=backend, entry=entry, phase=phase, case="q19",
                               ms=70.01 if slow else ms, sha256=bench.digest(payload))
                    out.write(bench.encode(row) + b"\n")
    bench.compare(tmp_path, "before", "exact")
    with pytest.raises(SystemExit, match="p95.*30%.*legacy/web/warm"):
        bench.compare(tmp_path, "before", "slow")
