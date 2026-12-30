"""Search three invented cards entirely inside a temporary directory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bookwiki.core import BookWikiApp
from bookwiki.paths import BookWikiPaths


CARDS = [
    ("compass", "方向", "读图前先把指南针放平。"),
    ("map", "图例", "图 上的蓝色虚线表示步行路线。"),
    ("index", "生僻字", "核对字表里的独立标记 𠀀 和字对图㐀。"),
]


def demo(query: str, limit: int) -> list[dict]:
    with TemporaryDirectory(prefix="bookwiki-demo-") as folder:
        root = Path(folder)
        app = BookWikiApp(BookWikiPaths(root))
        book = app.store.upsert_book("虚构手册", Path("example.md"), "markdown", "ready")["id"]
        chunks, cards = [], []
        for i, (name, title, quote) in enumerate(CARDS, 1):
            chunk_id = f"c{i}"
            chunks.append({"id": chunk_id, "ordinal": i, "heading": title, "text": quote})
            cards.append({"id": name, "book_id": book, "chunk_id": chunk_id, "topic": title,
                          "quote": quote, "locator": f"example.md:L{i}", "metadata": {"ordinal": i}})
        app.store.add_chunks(book, chunks)
        app.store.add_evidence_cards(cards)
        hits = app.search_evidence(query, backend="deterministic_v2", limit=limit)["hits"]
        return [dict(id=h["id"], score=h["retrieval"]["score"], overlap=h["retrieval"]["query_overlap"],
                     quote=h["quote"]) for h in hits]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="图")
    parser.add_argument("--limit", type=int, default=3)
    options = parser.parse_args()
    if options.limit < 1 or not options.query.strip():
        parser.error("Use a nonempty query and a positive limit")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(demo(options.query, options.limit), ensure_ascii=False, indent=2))
