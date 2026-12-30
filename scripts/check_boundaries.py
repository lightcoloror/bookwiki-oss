"""Check the long query on all cards and exercise rare characters on a separate copy."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from benchmark_search import BookWikiApp, ReferenceApp, cases, digest
from bookwiki.paths import BookWikiPaths
from bookwiki.services.retrieval import _overlap_counter, tokenize_text


# The old tokenizer drops the two extension ranges. In a mixed run it
# still finds the ordinary singleton 图 present on every twentieth card.
RARE_QUERIES = (
    ("㐀", 0, ["㐀"]),
    ("𠀀", 0, ["𠀀"]),
    ("图㐀𠀀", 1, ["图㐀", "㐀𠀀"]),
    ("㐀𠀀图", 1, ["㐀𠀀", "𠀀图"]),
)
TARGET = "e099-1000"


def crosscheck(db: Path) -> dict:
    query = next(case["query"] for case in cases() if case["case_id"] == "q26")
    terms = set(tokenize_text(query))
    count = _overlap_counter(terms)
    pairs = {term for term in terms if not term.isascii() and len(term) == 2}
    if len(pairs) <= 32:
        raise ValueError("The long query must exercise the large-bigram branch")
    checked = 0
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        for name, topic, quote, summary, locator, metadata in conn.execute(
            "SELECT id, topic, quote, interpretation, locator, metadata_json FROM evidence_cards"
        ):
            text = "\n".join((topic, quote, summary, locator, json.loads(metadata)["header_path"]))
            if count(text) != len(terms.intersection(tokenize_text(text))):
                raise ValueError(f"Incorrect token overlap for {name}")
            checked += 1
    if checked != 100_000:
        raise ValueError("Expected 100,000 generated cards")
    return {"compared": checked, "han_pairs": len(pairs), "ascii_terms": sum(t.isascii() for t in terms)}


def rare_probes(data: Path) -> list[dict]:
    # Positive and negative examples differ under the corrected tokenizer.
    # They intentionally live outside the speed/equivalence matrix.
    with closing(sqlite3.connect(data / "bookwiki.sqlite")) as conn, conn:
        changed = conn.execute(
            "UPDATE evidence_cards SET quote=quote || ? WHERE id=?",
            (" 㐀 / 𠀀 / 图㐀𠀀图", TARGET),
        ).rowcount
        if changed != 1:
            raise ValueError("Expected a unique generated target")
    paths = BookWikiPaths(data)
    # Isolate the scoring delta. Both adapters read this identical indexed copy.
    current, original = BookWikiApp(paths), ReferenceApp(paths)
    observations = []
    for i, (query, old_overlap, tokens) in enumerate(RARE_QUERIES):
        scope = [] if i < 2 else ["b099"]
        old, new = [
            app.search_evidence(query, book_ids=scope, backend="deterministic_v2", limit=1)["hits"][0]
            for app in (original, current)
        ]
        expected = len(tokens)
        if (old["retrieval"]["query_overlap"] != old_overlap or tokenize_text(query) != tokens
                or new["id"] != TARGET or new["retrieval"]["query_overlap"] != expected):
            raise ValueError(f"Rare-character regression for {query!r}")
        excluded = current.search_evidence(query, book_ids=["b001"], backend="deterministic_v2", limit=1)
        if excluded["hits"][0]["retrieval"]["query_overlap"] or TARGET in excluded["evidence_ids"]:
            raise ValueError("Rare hit escaped its book scope")
        observations.append({"query": query, "scope": scope or "global", "old_overlap": old_overlap,
                             "new_overlap": expected, "id": new["id"], "outside_scope_overlap": 0})
    return observations


def check(root: Path) -> dict:
    db = root / "synthetic.sqlite"
    manifest = json.loads((root / "manifest.json").read_bytes())
    if manifest["seed"] != 261228 or digest(db) != manifest["db_sha256"]:
        raise ValueError("Use the unmodified generated fixture")
    result = crosscheck(db)
    with tempfile.TemporaryDirectory(prefix="bookwiki-boundary-") as tmp:
        copy = Path(tmp) / "bookwiki.sqlite"
        shutil.copyfile(db, copy)
        result["rare_cases"] = rare_probes(copy.parent)
    if digest(db) != manifest["db_sha256"]:
        raise ValueError("The original fixture changed")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Output of the benchmark prepare step")
    print(json.dumps(check(parser.parse_args().root.resolve()), indent=2))
