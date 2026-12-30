"""Assertions specific to the standalone retrieval distribution."""
from __future__ import annotations

import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

from bookwiki import cli
from bookwiki.core import BookWikiApp
from bookwiki.mcp_server import BookWikiToolServer, TOOL
from bookwiki.paths import BookWikiPaths
from bookwiki.services.retrieval import _overlap_counter, retrieval_metrics, tokenize_text
from bookwiki.web import BookWikiWeb


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(tmp_path):
    current = BookWikiApp(BookWikiPaths(tmp_path))
    for i, query in enumerate(("图", "图书", "𠀀"), 1):
        book = current.store.upsert_book("Example", Path(f"b{i}.md"), "markdown", "ready")["id"]
        current.store.add_chunks(book, [{"id": f"c{i}", "text": query, "ordinal": i}])
        current.store.add_evidence_cards([
            {"id": f"e{i}", "book_id": book, "chunk_id": f"c{i}",
             "topic": "<test>", "quote": f"<item> {query} Loop", "metadata": {"ordinal": i}},
        ])
    return current


@pytest.mark.parametrize(("q", "winner"), [("图", "map"), ("指南针", "compass"), ("𠀀", "index")])
def test_readme_demo_without_install(tmp_path, q, winner):
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / "scripts/demo.py"), q, "--limit", "1"],
        cwd=tmp_path, capture_output=True, check=True, timeout=30,
    )
    hit, = json.loads(result.stdout)
    assert hit["id"] == winner and hit["overlap"] > 0
    assert not list(tmp_path.iterdir())


def test_cli_chooses_only_requested_directory(app, tmp_path, capsys):
    assert cli.main(["--data-dir", str(tmp_path), "search-evidence", "图", "--backend", "deterministic_v2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["evidence_ids"][0] == "e1"
    missing = tmp_path / "missing"
    assert cli.main(["--data-dir", str(missing), "search-evidence", "x"]) == 2
    assert not missing.exists()


def test_scope_order_and_query_spelling_survive_cache(app):
    books = sorted(b["id"] for b in app.store.list_books())

    def query(q, scope):
        return app.search_evidence(q, backend="deterministic_v2", book_ids=scope)

    initial = query("Loop", books)
    initial["hits"][0]["metadata"]["ordinal"] = 100
    cached = query("Loop", books)
    assert cached["cache_hit"] and cached["hits"][0]["metadata"]["ordinal"] != 100
    assert query("LOOP", books)["query"] == "LOOP"
    assert query("Loop", books[::-1])["book_ids"] == books[::-1]
    assert query("Loop", books + books)["book_ids"] == books
    with pytest.raises(ValueError, match="not found"):
        query("Loop", ["unknown"])


@pytest.mark.parametrize("args", [
    {"query": ""}, {"query": "x", "limit": False}, {"query": "x", "limit": 0},
    {"query": "x", "backend": "unknown"}, {"query": "x", "book_ids": "wrong"},
    {"query": "x", "unexpected": True}, {"query": 10}, {},
])
def test_tool_declines_invalid_arguments(app, args):
    with pytest.raises(ValueError):
        BookWikiToolServer(app).call(TOOL, args)


def test_in_memory_adapters_show_the_same_escaped_hit(app, tmp_path):
    server = BookWikiToolServer(app)
    tool, = server.handle(json.dumps({"method": "tools/list", "id": 1}))["result"]["tools"]
    assert tool["name"] == TOOL
    params = {"name": TOOL, "arguments": {"query": "图", "backend": "deterministic_v2"}}
    response = server.handle(json.dumps({"method": "tools/call", "id": 2, "params": params}))["result"]
    assert response["structuredContent"] == json.loads(response["content"][0]["text"])
    assert response["structuredContent"]["evidence_ids"][0] == "e1"
    (tmp_path / "gold.json").write_text(json.dumps({"cases": [{"case_id": "q", "query": "图"}]}))
    page = BookWikiWeb(app)
    _, text, status = page.route("/retrieval-gold-review", {"case_id": ["q"]})
    assert status == 200 and "<item>" not in text and "&lt;item&gt;" in text
    assert "<test>" not in text and "&lt;test&gt;" in text
    assert page.route("/other", {})[2] == 404


def test_reference_overlap_matches_seeded_mixed_strings():
    rng = random.Random(17)
    alphabet = "𠀀㐀图书表 中XYZ129-_/参数.!?"
    for i in range(180):
        query = "".join(rng.choices(alphabet, k=1 + i % 47))
        text = "".join(rng.choices(alphabet, k=127))
        terms = set(tokenize_text(query))
        assert _overlap_counter(terms)(text) == len(terms.intersection(tokenize_text(text)))


def test_gold_metrics_count_only_approved_cases():
    metrics = retrieval_metrics([
        {"status": "candidate"},
        {"status": "approved", "expected_evidence_ids": ["hit"],
         "results": [{"id": "other"}, {"evidence_id": "hit", "chunk_id": "chunk", "locator": "line"}]},
    ], k=2)
    assert metrics["approved_case_count"] == metrics["candidate_case_count"] == 1
    assert metrics["mrr_at_k"] == metrics["evidence_trace_rate"] == 0.5
    assert metrics["recall_at_k"] == 1.0


def test_independent_reference_rejects_changed_score_or_order(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import benchmark_search as bench
    fixture = {"hits": [{"id": "a", "score": 1.5}, {"id": "b", "score": 0.25}]}
    control = bench.encode(fixture)
    import hashlib
    monkeypatch.setattr(bench, "PROJECT", ROOT)
    required = json.loads((ROOT / "scripts/expected.json").read_bytes())
    assert set(required) == {f"{b}-{case['case_id']}" for b in bench.BACKENDS for case in bench.cases()}
    reference_path = ROOT / "scripts/expected.json"
    original = Path.read_bytes
    synthetic = bench.encode({"fixture": hashlib.sha256(control).hexdigest()})
    monkeypatch.setattr(Path, "read_bytes", lambda p: synthetic if p == reference_path else original(p))
    bench.check_digest("fixture", control)
    fixture["hits"].reverse()
    with pytest.raises(ValueError, match="response differs"):
        bench.check_digest("fixture", bench.encode(fixture))
    fixture["hits"].reverse()
    fixture["hits"][0]["score"] = 1.51
    with pytest.raises(ValueError, match="response differs"):
        bench.check_digest("fixture", bench.encode(fixture))
