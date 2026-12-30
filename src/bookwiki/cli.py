from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import BookWikiApp
from .paths import BookWikiPaths
from .services.retrieval import DEFAULT_SEARCH_LIMIT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Search a local BookWiki database")
    parser.add_argument("--data-dir", type=Path, help="Folder containing bookwiki.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)
    search_evidence = sub.add_parser("search-evidence", help="Search evidence cards through a selectable retrieval backend")
    search_evidence.add_argument("query")
    search_evidence.add_argument("--book-ids", nargs="*", default=[])
    search_evidence.add_argument("--backend", choices=["legacy", "deterministic_v2"], default="legacy")
    search_evidence.add_argument(
        "--limit", type=int, default=DEFAULT_SEARCH_LIMIT, help="Maximum evidence hits (default: %(default)s)"
    )
    return parser


def main(argv=None, *, app_factory=None) -> int:
    args = build_parser().parse_args(argv)
    factory = app_factory or BookWikiApp
    try:
        if args.data_dir is not None:
            if not (args.data_dir / "bookwiki.sqlite").is_file():
                raise ValueError("Missing bookwiki.sqlite in the specified directory")
            app = factory(BookWikiPaths(args.data_dir))
        else:
            app = factory()
        result = app.search_evidence(args.query, book_ids=args.book_ids, backend=args.backend, limit=args.limit)
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
