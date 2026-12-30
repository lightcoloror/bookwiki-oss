# BookWiki retrieval

[简体中文](README.zh-CN.md) · [Benchmark protocol](docs/BENCHMARK.md) · [License](LICENSE)

Search evidence cards in SQLite. Inspect the result order, score, source
locator and nearby context. This small offline edition includes a reference
implementation and a fixed-seed experiment for checking whether an
optimization changes the answers.

## Try a query

Use Python 3.11+ with SQLite support. From a source checkout, run the
demo with no installation or configuration.

```sh
python scripts/demo.py "图" --limit 1
python scripts/demo.py "𠀀" --limit 1
```

The first query returns `map`. The isolated character 图 counts in
“图 上的蓝色虚线” and is part of a longer span in “图例”. The second query
returns `index`. The three invented cards live in a temporary database
that closes after each run.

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
