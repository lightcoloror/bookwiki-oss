"""Reproducible offline 100k-card comparison. No bridge, listener, or external corpus.

Run prepare ROOT, run ROOT before, run ROOT after, then compare ROOT before after.
The three-round matrix requires the same source tree for both implementations.
Each child checks the original complete response digest before recording latency.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timedelta
import sqlite3
from statistics import median
import hashlib
import html
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import time
from typing import Any

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

from bookwiki import cli
from bookwiki.core import BookWikiApp
from bookwiki.db import SCHEMA, TABLES, BookWikiStore
from reference import ReferenceApp
from bookwiki.mcp_server import BookWikiToolServer
from bookwiki.web import BookWikiWeb


ENTRIES = ("cli", "mcp", "web")
BACKENDS = ("deterministic_v2", "legacy")
ROUNDS = 3
MIN_P95_REDUCTION = 30
LIMIT = 8  # Gold review's public request size.
TOPICS = (
    "项目计划", "仓储管理", "流程改进", "风险评估", "质量复盘", "沟通反馈",
    "目标设定", "学习方法", "任务分解", "阅读笔记", "测试设计", "用户调研",
    "成本核算", "日志分析", "数据索引", "习惯养成", "会议纪要", "行动选择",
    "资源分配", "版本控制", "需求分析", "信息检索", "系统设计", "写作练习",
)
ACTIONS = ("对照样本", "记录变化", "寻找反例", "拆分步骤", "核验结果", "调整计划", "交叉检查")
TAGS = ("feedback", "goal", "decision", "focus", "choice", "key_result", "read-only", "action")
DEV = ("计划复盘", "版本 交叉检查", "feedback goal", "index-test")
HOLDOUT = (
    "阅读笔记 如何记录变化", "拆分步骤与任务分解", "选择行动 核验结果", "测试设计 寻找反例",
    "数据索引 质量复盘", "仓储管理与资源分配", "项目计划 调整计划", "用户调研 反馈",
    "流程改进 交叉检查", "成本核算 对照样本", "目标设定 习惯养成", "会议纪要 沟通",
    "风险评估 Decision", "信息检索 read-only", "KEY_RESULT action", "日志分析 v17",
    "goal goal choice", "  学习方法   focus  ", "雨燕穿越星河", "图",
    "写作练习与反馈", "样本反例 v03", "沟通与目标 choice", "系统设计 复盘",
    "书", "表",
    # q26 needs >32 distinct Han bigrams to exercise pair_starts, regardless of ASCII word count.
    " ".join(("数据索引", *TOPICS[:12], "feedback", *(f"word{i}" for i in range(40)))),
)


def encode(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cases() -> list[dict[str, Any]]:
    if set(DEV) & set(HOLDOUT) or len(set(HOLDOUT)) != len(HOLDOUT):
        raise ValueError("Query splits must be disjoint and unique")
    scopes = (["b007"], ["b012", "b032"], ["b042", "b002", "b042"], ["b021", "b074", "b019"])
    return [
        {"case_id": f"q{i:02}", "status": "candidate", "query": query,
         "book_ids": scopes[i - 20] if 20 <= i < 24 else []}
        for i, query in enumerate(HOLDOUT)
    ]


def prepare(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=False)
    db = root / "synthetic.sqlite"
    store = BookWikiStore(db)
    rng = random.Random(261228)
    epoch = datetime.fromisoformat("2026-01-01T00:00:00+00:00")
    with contextlib.closing(store.connect()) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for group in range(100):
            book = f"b{group:03}"
            stamp = (epoch + timedelta(days=group)).isoformat()
            conn.execute("INSERT INTO books VALUES(?,?,?,?,?,?,?,?)",
                         (book, f"合成册 {book}", f"synthetic/{book}.md", "markdown", "ready", stamp, stamp, "{}"))
            chunks, cards = [], []
            for ordinal in range(1, 1001):
                suffix = f"{group:03}-{ordinal:04}"
                created_at = (epoch + timedelta(seconds=(group * 1000 + ordinal) * 7919 % 100_003)).isoformat()
                heading, action, tag = rng.choice(TOPICS), rng.choice(ACTIONS), rng.choice(TAGS)
                section = f"/单元{(ordinal - 1) // 6:03}/"
                quote = (f"{heading}的练习记录，先{action}，再检查{rng.choice(TOPICS)}。"
                         f"记录版本 v{rng.randrange(30):02}，标签 {tag}。"
                         "将每个步骤写入工作表，保留初始条件、完成时间和判断依据，遇到偏差时回到原始记录。")
                if ordinal % 20 == 0:
                    quote += " 图 / 书 / 表。"
                text = f"{quote}\n合成片段 {suffix}。"
                locator = f"{book}.md:L{ordinal * 3}"
                meta = {"ordinal": ordinal, "importance": rng.choice(("high", "medium", "low")),
                        "role": rng.choice(("core_concept", "case_or_example", "detail")),
                        "header_path": section + heading + "/", "parent_header_path": section}
                chunks.append(("c" + suffix, book, ordinal, heading, locator, text, len(text),
                               len(text) // 2, hashlib.sha256(text.encode()).hexdigest(), created_at))
                cards.append(("e" + suffix, book, "c" + suffix, "source_quote", heading, quote,
                              f"{action}，比较{rng.choice(TOPICS)}的具体条件。", locator, "draft",
                              created_at, encode(meta).decode()))
            conn.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?)", chunks)
            conn.executemany("INSERT INTO evidence_cards VALUES(?,?,?,?,?,?,?,?,?,?,?)", cards)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Invalid synthetic fixture")
        indexes = conn.execute(
            "SELECT name, sql FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL ORDER BY name"
        ).fetchall()
        for index in indexes:
            name = index["name"].replace('"', '""')
            conn.execute(f'DROP INDEX "{name}"')
    counts = store.counts()
    if counts["evidence_cards"] != 100_000 or counts["chunks"] != 100_000:
        raise RuntimeError(counts)
    (root / "gold.json").write_bytes(encode({"schema_version": 1, "cases": cases()}))
    manifest = {"counts": counts, "seed": 261228, "development": DEV,
                "index_ddl": [index["sql"] for index in indexes], "db_sha256": digest(db), "queries_sha256": digest(root / "gold.json")}
    (root / "manifest.json").write_bytes(encode(manifest))
    print(manifest)


def activate(data: Path) -> None:
    os.environ["BOOKWIKI_DEMO_DATA"] = str(data)


def source_digest() -> str:
    inputs = sorted((PROJECT / "src" / "bookwiki").rglob("*.py"))
    inputs += [Path(__file__).resolve(), PROJECT / "scripts/reference.py", PROJECT / "scripts/expected.json"]
    return hashlib.sha256(encode({p.relative_to(PROJECT).as_posix(): digest(p) for p in inputs})).hexdigest()


def setup(root: Path, folder: Path, *, baseline: bool = False) -> None:
    schema = TABLES if baseline else SCHEMA
    app_class = ReferenceApp if baseline else BookWikiApp
    manifest = json.loads((root / "manifest.json").read_bytes())
    if (manifest["db_sha256"] != digest(root / "synthetic.sqlite")
            or manifest["queries_sha256"] != digest(root / "gold.json")
            or json.loads((root / "gold.json").read_bytes())["cases"] != cases()):
        raise ValueError("Fixture or query set changed")
    folder.mkdir(exist_ok=False)
    data = folder / "data"
    data.mkdir()
    shutil.copyfile(root / "synthetic.sqlite", data / "bookwiki.sqlite")
    # The fixture records the indexes removed at preparation time. Replaying
    # those could silently add the candidate's indexes to an older baseline.
    with contextlib.closing(sqlite3.connect(data / "bookwiki.sqlite")) as conn:
        start = time.perf_counter_ns()
        with conn:
            conn.executescript(f"BEGIN;\n{schema}\nCOMMIT;")
        index_build_ms = (time.perf_counter_ns() - start) / 1e6
        index_ddl = [row[0] for row in conn.execute(
            "SELECT sql FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL ORDER BY name"
        )]
    activate(data)
    start = time.perf_counter_ns()
    app = app_class()
    setup_ms = (time.perf_counter_ns() - start) / 1e6
    gold = app._retrieval_gold_path().resolve()
    if not gold.is_relative_to(data):
        raise ValueError("Gold path must be inside scratch data")
    gold.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / "gold.json", gold)
    if app.store.counts() != manifest["counts"]:
        raise RuntimeError("Row counts changed during migration")
    details = {"fixture": manifest, "baseline": baseline, "setup_ms": setup_ms,
               "index_build_ms": index_build_ms, "index_ddl": index_ddl,
               "db_bytes": app.store.db_path.stat().st_size, "driver_sha256": source_digest(),
               "rounds": ROUNDS, "entries": ENTRIES, "backends": BACKENDS, "limit": LIMIT}
    (folder / "setup.json").write_bytes(encode(details))
    print(details, flush=True)


class ObserveResponse:
    """Capture the full response that the production page projects to HTML."""

    last: dict[str, Any] | None = None

    def search_evidence(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.last = super().search_evidence(*args, **kwargs)
        return self.last


class ObservedWebApp(ObserveResponse, BookWikiApp):
    pass


class ObservedReferenceApp(ObserveResponse, ReferenceApp):
    pass


def request(entry: str, backend: str, case: dict[str, Any], previous: Any, *, baseline: bool = False) -> tuple[Any, dict, float]:
    app_class = ReferenceApp if baseline else BookWikiApp
    web_class = ObservedReferenceApp if baseline else ObservedWebApp
    query, books = case["query"], case["book_ids"]
    if entry == "cli":
        argv = ["search-evidence", query, "--book-ids", *books, "--backend", backend, "--limit", str(LIMIT)]
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            start = time.perf_counter_ns()
            rc = cli.main(argv, app_factory=app_class)  # A real invocation constructs a new app even on repeat.
            elapsed = time.perf_counter_ns() - start
        if rc:
            raise RuntimeError(f"CLI returned {rc}")
        result = json.loads(buffer.getvalue())
    elif entry == "mcp":
        line = json.dumps({"method": "tools/call", "id": 1, "params": {
            "name": "bookwiki_search_evidence",
            "arguments": {"query": query, "book_ids": books, "backend": backend, "limit": LIMIT},
        }})
        start = time.perf_counter_ns()
        previous = previous or BookWikiToolServer(app_class())
        response = previous.handle(line)
        elapsed = time.perf_counter_ns() - start
        result = response["result"]["structuredContent"]
        if encode(result) != encode(json.loads(response["result"]["content"][0]["text"])):
            raise RuntimeError("MCP JSON differs from structured content")
    else:
        params = {"case_id": [case["case_id"]], "backend": [backend]}
        start = time.perf_counter_ns()
        previous = previous or BookWikiWeb(web_class())
        previous.app.last = None
        _, page, status = previous.route("/retrieval-gold-review", params)
        elapsed = time.perf_counter_ns() - start
        result = previous.app.last
        displayed = re.findall(r"name='expected_evidence_ids' value='([^']*)'", page)
        if status != 200 or not result or list(map(html.unescape, displayed)) != result["evidence_ids"]:
            raise RuntimeError("Web failed to render the ordered evidence IDs")
        for hit in result["hits"]:
            if f"<div class='quote'>{html.escape(hit['quote'][:1200])}</div>" not in page:
                raise RuntimeError("Web omitted a quote")
    return previous, result, elapsed / 1e6


def check_digest(label: str, reference: bytes) -> None:
    expected = json.loads((PROJECT / "scripts/expected.json").read_bytes())
    if hashlib.sha256(reference).hexdigest() != expected[label]:
        raise ValueError(f"Original response differs for {label}")


def pair(folder: Path, backend: str, index: int, entry: str) -> None:
    if not (folder / "data" / "bookwiki.sqlite").is_file() or not (folder / "setup.json").is_file():
        raise ValueError("Expected a prepared synthetic run")
    activate(folder / "data")
    settings = json.loads((folder / "setup.json").read_bytes())
    if source_digest() != settings["driver_sha256"]:
        raise ValueError("Benchmark source changed")
    case = cases()[index]
    previous = None
    rows = []
    for phase in ("cold", "warm"):
        previous, result, ms = request(entry, backend, case, previous, baseline=settings["baseline"])
        hits = result["hits"]
        expected_cache = phase == "warm" and entry != "cli"
        if (result["backend"] != backend or result["requested_backend"] != backend or result["fallback_reason"]
                or result["query"] != case["query"].strip() or result["cache_hit"] is not expected_cache
                or result["hit_count"] != len(hits) or len(hits) != LIMIT
                or [hit["id"] for hit in hits] != result["evidence_ids"]
                or len(set(result["evidence_ids"])) != LIMIT
                or result["source_lineage"]["evidence_card_count"] != (len(set(case["book_ids"])) * 1000 or 100_000)):
            raise RuntimeError(f"Unexpected {phase} response for {entry}/{backend}/{index}")
        # Validate the cache flag above. Timings are measurements, never part of the golden hits.
        payload = {k: v for k, v in result.items() if k not in ("latency_ms", "cache_hit")}
        reference = encode(payload)
        golden = folder / f"{backend}-{case['case_id']}.json"
        check_digest(golden.stem, reference)
        if not golden.exists():
            golden.write_bytes(reference)
        if golden.read_bytes() != reference:
            raise RuntimeError(f"Full ordered payload mismatch at {entry}/{backend}/{index}/{phase}")
        rows.append({"case": case["case_id"], "entry": entry, "phase": phase, "backend": backend,
                     "ms": ms, "cache_hit": result["cache_hit"], "cards": result["source_lineage"]["evidence_card_count"],
                     "sha256": hashlib.sha256(reference).hexdigest()})
    print(json.dumps(rows))


def schedule():
    for round_id in range(1, ROUNDS + 1):
        jobs = [(backend, i, entry) for backend in BACKENDS for i in range(len(HOLDOUT)) for entry in ENTRIES]
        random.Random(20261228 + round_id).shuffle(jobs)
        for backend, index, entry in jobs:
            yield round_id, backend, index, entry


def run(root: Path, name: str) -> None:
    if name not in {"before", "after"}:
        raise ValueError("Expected before or after")
    folder = root / name
    setup(root, folder, baseline=name == "before")
    with (folder / "timings.jsonl").open("xb") as log:
        for n, (round_id, backend, index, entry) in enumerate(schedule(), 1):
            command = [sys.executable, "-B", str(Path(__file__).resolve()), "_pair", str(folder),
                       backend, str(index), entry]
            output = subprocess.check_output(command, timeout=300)
            rows = json.loads(output)
            for row in rows:
                log.write(encode({"round": round_id, **row}) + b"\n")
            log.flush()
            print(n, round_id, backend, index, entry, *(round(r["ms"], 2) for r in rows), flush=True)


def read_run(folder: Path) -> dict[tuple, dict]:
    rows = [json.loads(line) for line in (folder / "timings.jsonl").read_bytes().splitlines()]
    expected = {(r, b, f"q{i:02}", e, p) for r, b, i, e in schedule() for p in ("cold", "warm")}
    result = {}
    for row in rows:
        key = tuple(row[k] for k in ("round", "backend", "case", "entry", "phase"))
        if key in result or key not in expected or not 0 < row["ms"] < math.inf:
            raise ValueError(f"Invalid or duplicate row {key}")
        if row["sha256"] != digest(folder / f"{key[1]}-{key[2]}.json"):
            raise ValueError(f"Payload mismatch {key}")
        result[key] = row
    if result.keys() != expected:
        raise ValueError(f"Incomplete run, missing {len(expected - result.keys())} responses")
    return result


def percentile(rows: list[float], quantile: float = 0.95) -> float:
    return sorted(rows)[math.ceil(len(rows) * quantile) - 1]


def compare(root: Path, before: str, after: str) -> None:
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", n) for n in (before, after)):
        raise ValueError("Expected two simple run names")
    old, new = root / before, root / after
    a, b = (json.loads((folder / "setup.json").read_bytes()) for folder in (old, new))
    if not a["baseline"] or b["baseline"]:
        raise ValueError("Expected an unindexed reference and an indexed candidate")
    for key in ("fixture", "driver_sha256", "entries", "backends", "limit", "rounds"):
        if a[key] != b[key]:
            raise ValueError(f"Changed {key}")
    baseline, candidate = read_run(old), read_run(new)
    for backend in BACKENDS:
        for case in cases():
            filename = f"{backend}-{case['case_id']}.json"
            check_digest(Path(filename).stem, (old / filename).read_bytes())
            if (old / filename).read_bytes() != (new / filename).read_bytes():
                raise ValueError(f"Ordered result changed for {filename}")
    for key, row in baseline.items():
        if any(row[k] != candidate[key][k] for k in row if k != "ms"):
            raise ValueError(f"Invalid pair {key}")
    print(f"Matched {len(baseline)} responses, {len(baseline) * LIMIT} ordered hits")
    print(f"SQLite schema and index setup: {a['index_build_ms']:.3f} -> {b['index_build_ms']:.3f} ms")
    singles = {case["case_id"] for case in cases() if len(case["query"].strip()) == 1}
    for backend in BACKENDS:
        for phase in ("cold", "warm"):
            keys = [key for key in baseline if key[1] == backend and key[4] == phase and key[2] in singles]
            print(backend, phase, "single-character", len(keys))
            for label, data in (("before", baseline), ("after", candidate)):
                samples = [data[key]["ms"] for key in keys]
                q19 = median(data[key]["ms"] for key in keys if key[2] == "q19")
                print(f"  {label}: q19 median {q19:.3f}, p95 {percentile(samples):.3f}, "
                      f"p99 {percentile(samples, 0.99):.3f} ms")
    failures = []
    groups = []
    for backend in (*BACKENDS, "all"):
        for entry in (*ENTRIES, "all", "persistent"):
            for phase in ("cold", "warm"):
                keys = [k for k in baseline if backend in ("all", k[1]) and k[4] == phase
                        and (entry in ("all", k[3]) or (entry == "persistent" and k[3] != "cli"))]
                x, y = (percentile([data[k]["ms"] for k in keys]) for data in (baseline, candidate))
                reduction = 100 * (1 - y / x)
                print(backend, entry, phase, len(keys), f"{x:.3f} -> {y:.3f} ms, {reduction:.2f}%")
                groups.append(dict(backend=backend, entry=entry, phase=phase, n=len(keys),
                                   before_ms=x, after_ms=y, reduction_percent=reduction))
                if reduction < MIN_P95_REDUCTION:
                    failures.append(f"{backend}/{entry}/{phase} ({reduction:.2f}%)")
    print(json.dumps({"response_pairs": len(baseline), "ordered_hits": len(baseline) * LIMIT,
                      "groups": groups, "failures": failures}, ensure_ascii=False))
    if failures:
        raise SystemExit(f"p95 reduction below {MIN_P95_REDUCTION}% in " + ", ".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "run", "compare", "_pair"))
    parser.add_argument("root", type=Path)
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    root = options.root.resolve()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if options.action == "prepare":
        prepare(root)
    elif options.action == "_pair":
        backend, index, entry = options.args
        pair(root, backend, int(index), entry)
    elif options.action == "run":
        run(root, *options.args)
    else:
        compare(root, *options.args)
