"""In-process tools/list and tools/call adapter. No server or network transport."""

from __future__ import annotations

import json

from .core import BookWikiApp
from .services.retrieval import DEFAULT_SEARCH_LIMIT

TOOL = "bookwiki_search_evidence"


class BookWikiToolServer:
    def __init__(self, app: BookWikiApp):
        self.app = app

    def tool_specs(self) -> list[dict]:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string"},
                "book_ids": {"type": "array", "items": {"type": "string"}},
                "backend": {"type": "string", "enum": ["legacy", "deterministic_v2"]},
                "limit": {"type": "integer", "minimum": 1, "default": DEFAULT_SEARCH_LIMIT},
            },
            "required": ["query"],
        }
        return [{"name": TOOL, "description": "Search local evidence", "inputSchema": schema}]

    def call(self, name: str, args: dict) -> dict:
        if name != TOOL:
            raise ValueError("Unknown tool")
        if not isinstance(args, dict) or args.keys() - {"query", "backend", "book_ids", "limit"}:
            raise ValueError("Invalid arguments")
        query, books = args.get("query"), args.get("book_ids", [])
        backend = args.get("backend", "legacy")
        if not isinstance(query, str) or not isinstance(books, list) or not all(isinstance(b, str) for b in books):
            raise ValueError("Expected a query string and a list of book IDs")
        if backend not in ("legacy", "deterministic_v2"):
            raise ValueError("Unsupported backend")
        result = self.app.search_evidence(
            query, book_ids=books, backend=backend, limit=args.get("limit", DEFAULT_SEARCH_LIMIT)
        )
        return {
            "structuredContent": result,
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, allow_nan=False)}],
        }

    def handle(self, line: str) -> dict:
        msg = json.loads(line)
        if msg["method"] == "tools/list":
            result = {"tools": self.tool_specs()}
        elif msg["method"] == "tools/call":
            params = msg["params"]
            result = self.call(params["name"], params["arguments"])
        else:
            raise ValueError("Unknown method")
        return {"jsonrpc": "2.0", "id": msg["id"], "result": result}
