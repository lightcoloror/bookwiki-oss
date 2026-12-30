from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any


TABLES = """
CREATE TABLE IF NOT EXISTS books (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  source_path TEXT NOT NULL,
  source_kind TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS chunks (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL,
  heading TEXT NOT NULL,
  locator TEXT NOT NULL,
  text TEXT NOT NULL,
  char_count INTEGER NOT NULL,
  token_estimate INTEGER NOT NULL,
  source_hash TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY(book_id) REFERENCES books(id)
);

CREATE TABLE IF NOT EXISTS evidence_cards (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL,
  chunk_id TEXT NOT NULL,
  card_type TEXT NOT NULL,
  topic TEXT NOT NULL,
  quote TEXT NOT NULL,
  interpretation TEXT NOT NULL,
  locator TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  FOREIGN KEY(book_id) REFERENCES books(id),
  FOREIGN KEY(chunk_id) REFERENCES chunks(id)
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_chunks_book_ordinal ON chunks(book_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_evidence_cards_book_created_id ON evidence_cards(book_id, created_at, id);
CREATE INDEX IF NOT EXISTS idx_evidence_cards_book_id ON evidence_cards(book_id, id);
"""
SCHEMA = TABLES + INDEXES


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class BookWikiStore:
    schema = SCHEMA

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with closing(self.connect()) as conn, conn:
            conn.executescript(self.schema)

    def upsert_book(self, title: str, source_path: Path, source_kind: str, status: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        book_id = new_id("book")
        timestamp = now_iso()
        row = {
            "id": book_id,
            "title": title,
            "source_path": str(source_path),
            "source_kind": source_kind,
            "status": status,
            "created_at": timestamp,
            "updated_at": timestamp,
            "metadata_json": json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
        }
        with closing(self.connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO books (id, title, source_path, source_kind, status, created_at, updated_at, metadata_json)
                VALUES (:id, :title, :source_path, :source_kind, :status, :created_at, :updated_at, :metadata_json)
                """,
                row,
            )
        return self._decode_book(row)

    def add_chunks(self, book_id: str, chunks: list[dict[str, Any]]) -> None:
        timestamp = now_iso()
        rows = [
            {
                "id": chunk.get("id") or new_id("chunk"),
                "book_id": book_id,
                "ordinal": int(chunk["ordinal"]),
                "heading": str(chunk.get("heading") or ""),
                "locator": str(chunk.get("locator") or ""),
                "text": str(chunk.get("text") or ""),
                "char_count": int(chunk.get("char_count") or len(str(chunk.get("text") or ""))),
                "token_estimate": int(chunk.get("token_estimate") or max(1, len(str(chunk.get("text") or "")) // 4)),
                "source_hash": str(chunk.get("source_hash") or ""),
                "created_at": timestamp,
            }
            for chunk in chunks
        ]
        with closing(self.connect()) as conn, conn:
            conn.executemany(
                """
                INSERT INTO chunks (id, book_id, ordinal, heading, locator, text, char_count, token_estimate, source_hash, created_at)
                VALUES (:id, :book_id, :ordinal, :heading, :locator, :text, :char_count, :token_estimate, :source_hash, :created_at)
                """,
                rows,
            )

    def add_evidence_cards(self, cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
        timestamp = now_iso()
        rows = []
        for card in cards:
            row = {
                "id": card.get("id") or new_id("evidence"),
                "book_id": str(card["book_id"]),
                "chunk_id": str(card["chunk_id"]),
                "card_type": str(card.get("card_type") or "source_quote"),
                "topic": str(card.get("topic") or ""),
                "quote": str(card.get("quote") or ""),
                "interpretation": str(card.get("interpretation") or ""),
                "locator": str(card.get("locator") or ""),
                "status": str(card.get("status") or "draft"),
                "created_at": timestamp,
                "metadata_json": json.dumps(card.get("metadata") or {}, ensure_ascii=False, sort_keys=True),
            }
            rows.append(row)
        with closing(self.connect()) as conn, conn:
            conn.executemany(
                """
                INSERT INTO evidence_cards (id, book_id, chunk_id, card_type, topic, quote, interpretation, locator, status, created_at, metadata_json)
                VALUES (:id, :book_id, :chunk_id, :card_type, :topic, :quote, :interpretation, :locator, :status, :created_at, :metadata_json)
                """,
                rows,
            )
        return [self._decode_evidence_card(row) for row in rows]

    def list_evidence_cards(self, book_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM evidence_cards WHERE book_id = ? ORDER BY created_at, id LIMIT ?",
                (book_id, int(limit)),
            ).fetchall()
        return [self._decode_evidence_card(dict(row)) for row in rows]

    def evidence_corpus_state(self, book_ids: list[str] | None = None) -> dict[str, Any]:
        selected = sorted({str(item) for item in book_ids or [] if str(item)})
        params: list[Any] = []
        where = ""
        if selected:
            placeholders = ",".join("?" for _ in selected)
            where = f" WHERE book_id IN ({placeholders})"
            params.extend(selected)
        # This runs even on cache hits. Count narrow index entries, then seek each
        # extreme independently (ID order need not match creation order). Keep
        # these reads in one SQLite snapshot so the fingerprint is consistent.
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                f"""
                WITH counts AS (
                    SELECT book_id, COUNT(*) AS card_count
                    FROM evidence_cards{where}
                    GROUP BY book_id
                )
                SELECT c.book_id, c.card_count,
                       (SELECT MIN(created_at) FROM evidence_cards WHERE book_id = c.book_id) AS min_created_at,
                       (SELECT MAX(created_at) FROM evidence_cards WHERE book_id = c.book_id) AS max_created_at,
                       (SELECT MIN(id) FROM evidence_cards WHERE book_id = c.book_id) AS min_id,
                       (SELECT MAX(id) FROM evidence_cards WHERE book_id = c.book_id) AS max_id
                FROM counts AS c
                ORDER BY c.book_id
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

    def list_books(self) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn, conn:
            rows = conn.execute("SELECT * FROM books ORDER BY created_at DESC").fetchall()
        return [self._decode_book(dict(row)) for row in rows]

    def get_book(self, book_id: str) -> dict[str, Any] | None:
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        return self._decode_book(dict(row)) if row else None

    def list_chunks(self, book_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM chunks WHERE book_id = ? ORDER BY ordinal LIMIT ?",
                (book_id, int(limit)),
            ).fetchall()
        return [dict(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with closing(self.connect()) as conn, conn:
            return {
                "books": int(conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]),
                "chunks": int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]),
                "evidence_cards": int(conn.execute("SELECT COUNT(*) FROM evidence_cards").fetchone()[0]),
            }

    @staticmethod
    def _decode_book(row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row["metadata"] = json.loads(row.pop("metadata_json", "{}") or "{}")
        return row

    @staticmethod
    def _decode_evidence_card(row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row["metadata"] = json.loads(row.pop("metadata_json", "{}") or "{}")
        return row
