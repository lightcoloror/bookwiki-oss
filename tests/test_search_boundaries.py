from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bookwiki import cli, web_retrieval
from bookwiki.core import BookWikiApp
from bookwiki.mcp_server import BookWikiToolServer
from bookwiki.paths import BookWikiPaths
from bookwiki.services.retrieval import DeterministicEvidenceRetriever, _overlap_counter, tokenize_text


@pytest.mark.parametrize("char", ["㐀", "\u4dbf", "𠀀", "\U0002a6df"])
def test_extension_characters_follow_the_same_word_boundaries_as_basic_han(char: str) -> None:
    assert tokenize_text(char) == [char]
    assert tokenize_text(f"图{char}书") == [f"图{char}", f"{char}书"]
    assert _overlap_counter({"图", char})(f"图{char} {char}图") == 0
    assert _overlap_counter({char})(f"{char} / {char}") == 1


def test_mixed_han_runs_keep_overlapping_bigrams_and_rank_actual_hits_first() -> None:
    cards = [{"id": "a", "quote": "图表"}, {"id": "b", "quote": "图㐀𠀀图㐀"}]
    hits = DeterministicEvidenceRetriever().search("图㐀𠀀", cards, limit=2)["hits"]
    assert [(h["id"], h["retrieval"]["query_overlap"]) for h in hits] == [("b", 2), ("a", 0)]


@pytest.mark.parametrize("term", ["a", "]", "-", "\\", "^"])
def test_raw_ascii_singletons_are_never_isolated_han(term: str) -> None:
    assert _overlap_counter({term})(term) == 0
    counter = _overlap_counter({term, "ab", "图"})
    assert counter(f"{term} ab 图") == 2
    assert counter(f"{term} 图书") == 0


def test_mixed_raw_metacharacters_cannot_create_a_character_range() -> None:
    counter = _overlap_counter({"!", "-", "]", "a", "图", "𠀀", "abc"})
    assert counter("! - ] 0 A a abc 图𠀀") == 1
    assert counter("abc ABC / 图 / 𠀀") == 3


def test_long_pair_initials_are_literal_even_for_raw_metacharacters() -> None:
    pairs = {f"{chr(0x4e00 + i)}字" for i in range(33)}
    assert _overlap_counter(pairs | {"^字"})("^字 一字") == 2
    counter = _overlap_counter(pairs | {"]字", "-字", "\\字", "^字", "!字"})
    assert counter(r"]字 -字 \字 ^字 !字 一字") == 6


def test_search_defaults_and_gold_review_candidate_counts(tmp_path: Path, monkeypatch, capsys) -> None:
    app = BookWikiApp(BookWikiPaths(data_dir=tmp_path))
    book = app.store.upsert_book("fixture", tmp_path / "book.md", "markdown", "ready")["id"]
    app.store.add_chunks(book, [{"id": f"c{i}", "ordinal": i} for i in range(1, 10)])
    app.store.add_evidence_cards([
        {"id": f"e{i}", "book_id": book, "chunk_id": f"c{i}", "quote": "索引"} for i in range(1, 10)
    ])
    monkeypatch.setattr(cli, "BookWikiApp", lambda: app)
    server = BookWikiToolServer(app)
    query = "索引"
    backend = "deterministic_v2"
    expected = app.search_evidence(query, backend=backend, limit=8)["evidence_ids"]
    assert len(expected) == 8
    for limit in (None, 8):
        argv = ["search-evidence", query, "--backend", backend]
        args = {"query": query, "backend": backend}
        if limit is not None:
            argv.extend(["--limit", str(limit)])
            args["limit"] = limit
        assert cli.main(argv) == 0
        cli_ids = json.loads(capsys.readouterr().out)["evidence_ids"]
        mcp_ids = server.call("bookwiki_search_evidence", args)["structuredContent"]["evidence_ids"]
        assert cli_ids == mcp_ids == expected[: (limit or 5)]

    case = {"query": query, "case_id": "sample", "status": "candidate"}
    monkeypatch.setattr(app, "retrieval_gold", lambda: {"cases": [case]})
    panel = web_retrieval.workbench_retrieval_view(
        app, {"gold_case_id": ["sample"], "gold_backend": [backend]}, "topic"
    )["gold_review_panel"]
    page = web_retrieval.gold_review_page(app, {"case_id": ["sample"], "backend": [backend]})
    for markup in (panel, page):
        assert re.findall(r"name='expected_evidence_ids' value='([^']*)'", markup) == expected
    assert app.search_evidence(query, backend=backend)["evidence_ids"] == expected[:5]
    assert app.retrieval_service.search(query, backend=backend)["evidence_ids"] == expected[:5]


def test_search_limit_is_discoverable_in_cli_help(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.build_parser().parse_args(["search-evidence", "--help"])
    assert exc.value.code == 0
    assert "default: 5" in capsys.readouterr().out.lower()


def test_search_limit_is_declared_in_mcp_schema(tmp_path: Path) -> None:
    app = BookWikiApp(BookWikiPaths(data_dir=tmp_path))
    tools = BookWikiToolServer(app).tool_specs()
    schema = next(tool["inputSchema"] for tool in tools if tool["name"] == "bookwiki_search_evidence")
    assert schema["properties"]["limit"]["default"] == 5
