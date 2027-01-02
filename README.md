# BookWiki retrieval

[简体中文](README.zh-CN.md) · [Benchmark protocol](docs/BENCHMARK.md) · [License](LICENSE) · [More Tools](https://tuyujia.com.cn/acan/tools.html#repos)

Search evidence cards in SQLite. Inspect the result order, score, source
locator and nearby context. This small offline edition includes a reference
implementation and a fixed-seed experiment for checking whether an
optimization changes the answers.

## 30-Second Problem

Once local reading notes or evidence cards grow past tens of thousands of rows, naive SQLite search hits two traps:

1. **Slow queries & missed CJK rare characters**: full-scan tokenization runs on every call, while single Han characters or Extension A/B characters drop out.
2. **Unverified speedups**: after adding indexes or early stopping, it is hard to prove that rankings, scores, and neighbor contexts stayed identical.

BookWiki offers an offline reproducible SQLite evidence-card search with a **fixed-seed benchmark protocol**: lock 54 canonical response digests first to prove exact parity, then enforce P95 latency reduction thresholds.

## Architecture

```mermaid
flowchart LR
    A["Query + Book Scope (CLI / MCP / HTML Adapters)"] --> B["3 Explicit SQLite Indexes"]
    B --> C["Tokenization (ASCII Lower + Han Bigrams / Single / Ext A-B)"]
    C --> D["Ranking Backend (deterministic_v2 / legacy)"]
    D --> E["Diversity Early-Stop + Source Locator & Neighbors"]
    E --> F["Benchmark Gate (SHA-256 Digests + 30 P95 Groups)"]
```

## 1-Line Quickstart

> Zero install, zero external dependencies; the temporary database cleans itself up on exit. Verifies standalone `"图"` and CJK Extension B `"𠀀"`.

```sh
git clone https://github.com/lightcoloror/bookwiki-oss.git && cd bookwiki-oss && python scripts/demo.py "图" --limit 1 && python scripts/demo.py "𠀀" --limit 1
```

## Verified Benchmark Results

Environment: Windows, Python 3.13.5, SQLite 3.49.1, fixed seed `261228` (**100 books × 1,000 cards = 100,000 synthetic evidence cards**).

- **Unit tests**: `pytest` **51 passed / 0 failed / 0 skipped** (3.92s).
- **Parity check**: 3 rounds × 27 queries × 2 backends × 3 entrypoints × cold/warm = **972 response pairs / 7,776 ordered hit pairs 100% identical** (3,888 numeric + 3,888 `legacy` null scores), **54/54 canonical SHA-256 digests** matched; 4 rare-character probes (`㐀`, `𠀀`, etc.) verified.
- **P95 latency reduction**: **30/30 groups passed (threshold >= 30%)**. Smallest drop across all 30 groups is **82.52%** (`legacy/all/warm`). For reference, `deterministic_v2/mcp` warm calls dropped **116.428 → 12.775 ms (-89.03%)**. One-time index build took **419.412 ms** (unindexed reference: 0.304 ms).

| Backend | Surface | Cold P95 (old → new) | Warm P95 (old → new) |
| --- | --- | --- | --- |
| `deterministic_v2` | `cli` (n=81) | 14,172.712 → 2,468.504 ms (-82.58%) | 15,959.396 → 2,497.477 ms (-84.35%) |
| `deterministic_v2` | `mcp` (n=81) | 13,799.387 → 2,380.154 ms (-82.75%) | 116.428 → 12.775 ms (-89.03%) |
| `deterministic_v2` | `web` (n=81) | 14,664.936 → 2,340.644 ms (-84.04%) | 125.755 → 12.894 ms (-89.75%) |
| `all` | `persistent` (n=324) | 14,171.846 → 2,254.459 ms (-84.09%) | 134.870 → 12.706 ms (-90.58%) |

> Boundary: cold means first call in a fresh process (OS file cache not purged) on a shared developer machine, using synthetic cards only. Select `deterministic_v2` explicitly for query-dependent ranking (`legacy` returns `null` scores).

## Scope & Fit

- **Good fit**: local, zero-service, explainable SQLite evidence-card search across Chinese/English text with reproducible parity and P95 benchmarking.
- **Not a fit**: semantic vector search, distributed multi-node indexing, or heavy in-place-mutating online services.

## Search a generated database

```sh
python -m pip install .
python scripts/benchmark_search.py prepare demo
python -c "import shutil; shutil.copyfile('demo/synthetic.sqlite', 'demo/bookwiki.sqlite')"
python -m bookwiki.cli --data-dir demo search-evidence "数据索引" --backend deterministic_v2 --book-ids b007 --limit 2
```

Use a **new** directory for `prepare`. Keep the original `synthetic.sqlite`
untouched for verification. The CLI opens the working copy and creates
missing indexes. The optional installed command is `bookwiki-search`.
Omitting `--data-dir` uses `BOOKWIKI_DEMO_DATA` or `.bookwiki-demo`.

* `deterministic_v2` combines term overlap, metadata, neighboring evidence
  and diversity. English words are lowercased. Han runs use overlapping
  pairs, including extension A and B, or the single character for a
  one-character run. Results may contain zero-overlap cards. Inspect
  `query_overlap` before treating a ranked item as a match.
* `legacy` is the compatibility default. It ranks by card features,
  independently of the query, and returns a null score. Use
  `deterministic_v2` for query-dependent ranking.
* The ordinary limit is five. The in-memory review page requests eight.
  The MCP-style tool handler and HTML page adapter are local functions.
  No service, model, network account or external knowledge store is needed.
* The in-process cache assumes an append-only corpus. Reopen the application
  after updating existing rows in place. For a new database, use the
  fixture generator or the store API shown in [the demo](scripts/demo.py).

## Verify

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/check_boundaries.py demo
```

[Run the full experiment](docs/BENCHMARK.md) to compare three entry
points, two ranking methods and both cold and repeat calls on 100,000
generated cards. The repository includes the queries and expected response
digests. No library, notes, database or model files are included.

See [MIT license](LICENSE) and [source and dependency notices](THIRD_PARTY_NOTICES.md).

## About the Author

By [Bingcan (Lucas) Huang](https://tuyujia.com.cn/acan/) · [Other Tools](https://tuyujia.com.cn/acan/tools.html) · [CV](https://tuyujia.com.cn/acan/cv/index.html)
