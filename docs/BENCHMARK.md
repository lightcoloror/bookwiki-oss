# Reproduce the retrieval comparison / 复现检索对照

Run the following in one checkout, in order. Use a new local folder
with at least 1 GiB free. The complete three-round run can take hours.
For a quick check use the demo and the tests in the [README](../README.md).

```sh
python scripts/benchmark_search.py prepare benchmark
python scripts/check_boundaries.py benchmark
python scripts/benchmark_search.py run benchmark before
python scripts/benchmark_search.py run benchmark after
python scripts/benchmark_search.py compare benchmark before after
```

## What is compared

* The generator uses seed `261228` for 100 books × 1,000 invented
  cards. It creates the chunks, locators, timestamps and metadata
  locally. A manifest binds the database and query set to their digests.
* Both runs start with a fresh copy of the same unindexed database.
  [The reference](../scripts/reference.py) implements the original
  full-document tokenization, exhaustive selection, unindexed record reads
  and grouped statistics. The current path creates three indexes, folds
  the legacy text once, uses query-specific overlap counting and terminates
  the diversity scan once later candidates cannot win. Setup and index
  construction are timed separately.
* The 27 [fixed queries](../scripts/benchmark_search.py) include global
  search, restricted scopes, repeated IDs, single characters, mixed text,
  white space, an unrelated query and a long query. A separate probe
  checks the long query against full tokenization on **every card**.
  On a temporary copy it inserts rare Han characters into one card and
  tests positive and excluded scopes. Those four probes exercise an
  intentional tokenizer change. They have their own expectations and
  do not contribute to the equivalence or speed totals.
* A child process handles one first call and one repeat call. The CLI
  constructs an app on every invocation. The tool-call and HTML adapters
  reuse one app for the pair. Cold means first request in that process.
  It does not imply a cold OS file cache. Network transport, browser
  layout, process launch and index creation are outside request timing.
* For every response the driver checks the backend, scope, cache flag,
  number of results and unique IDs. It compares the complete normalized
  payload with [54 fixed SHA-256 digests](../scripts/expected.json)
  obtained from matching synthetic reference and optimized results.
  Only `latency_ms` and `cache_hit` are removed. The score, order, quote,
  locator, metadata and context are part of the comparison. The legacy
  score is null on both sides.
* The full matrix contains 3 rounds × 27 queries × 2 backends × 3 entry
  points × 2 phases = **972 paired responses** and **7,776 ordered hit
  pairs**. These are expected counts. An incomplete log, repeated row,
  changed result or inconsistent settings must fail the comparison.

## Reading timings

The nearest-rank P95 is item `ceil(0.95 × n)` after sorting elapsed
milliseconds. Report all 30 combinations of backend (two plus pooled),
entry (three plus pooled and persistent-only), and phase (two).
The comparison exits nonzero if **any** group's reduction is below 30%.
A passing result concerns this machine and this workload. Keep slower
groups, settings and unsuccessful runs when comparing results across
machines. Never combine timings across different source or fixture hashes.

The full logs stay in the chosen folder. Re-run with a new folder when an
input changes. Use `python -m pytest -q` for negative controls, including
changed rankings, altered scores, index leakage and a single slow group.

## 中文核验要点

先在全新的目录生成 100 本虚构书，每本 1,000 张卡。新旧版各取一份没有显式索引的
独立副本，再分别准备自身所需的索引。建索引的耗时单列。全套运行可能需要数小时。

每条请求先核对入口、后端、范围和缓存状态，再按完整响应比较内容、顺序、分数、定位
与上下文。规范化只去掉延迟与命中缓存的标志。历史合成数据有 54 个响应摘要。
长查询另与全分词逐卡核对。扩展区汉字在独立副本中测试，预期新旧结果会有变化，
不混入等价性统计。

完整矩阵应有 972 对响应和 7,776 对有序命中。冷请求是新进程里的第一次请求，
操作系统文件缓存未清空。重复 CLI 会新建应用，工具调用与 HTML 渲染复用应用。
按后端、入口、冷暖及汇总组列出 30 个 P95，任一组降幅不足 30% 即退出非零。
不能只看平均值。比较时请保留每次的原始记录、失败结果和机器环境。

## Verification run / 本次复验

Windows, Python 3.13.5, SQLite 3.49.1, seed `261228`. The two
runs used the same unindexed input and ran sequentially on a shared
workstation. Other offline jobs were running during part of the test.
These timings describe a local run. The P95 threshold is a regression
check. Results will vary on other machines.

All **972 response pairs** and **7,776 ordered hit pairs** matched,
including the 3,888 numeric scores and the 3,888 null legacy scores.
All 54 normalized response digests matched. The long-query check
compared 39 Han pairs and 41 ASCII terms against full tokenization for
each of 100,000 cards. Four extension-character probes detected the
intended improvement. Excluding the target book removed the match in
all four cases.

Schema and index setup took 0.304 ms for the reference and
419.412 ms for the current version. The reference had no explicit
indexes. The current version created three. In this run, each measured request finished sooner
on the current implementation than on the reference.
All 30 full-run P95 groups met the threshold. The smallest reduction was
82.52% for `legacy/all/warm`.

### P95 by group / 分组结果

Each cell gives reference → current in milliseconds, then the reduction.
`n` counts paired responses per phase. `persistent` pools MCP and web.

| Backend / 后端 | Entry / 入口 | n | Cold / 首次 (ms) | Warm / 重复 (ms) |
|---|---|---:|---:|---:|
| deterministic_v2 | cli | 81 | 14172.712 → 2468.504 (82.58%) | 15959.396 → 2497.477 (84.35%) |
| deterministic_v2 | mcp | 81 | 13799.387 → 2380.154 (82.75%) | 116.428 → 12.775 (89.03%) |
| deterministic_v2 | web | 81 | 14664.936 → 2340.644 (84.04%) | 125.755 → 12.894 (89.75%) |
| deterministic_v2 | all | 243 | 14664.936 → 2409.720 (83.57%) | 13194.369 → 2277.762 (82.74%) |
| deterministic_v2 | persistent | 162 | 14664.936 → 2379.229 (83.78%) | 122.255 → 12.894 (89.45%) |
| legacy | cli | 81 | 13572.012 → 2118.734 (84.39%) | 13728.055 → 2160.379 (84.26%) |
| legacy | mcp | 81 | 13931.470 → 2135.538 (84.67%) | 254.272 → 12.438 (95.11%) |
| legacy | web | 81 | 12980.483 → 2119.182 (83.67%) | 131.232 → 12.321 (90.61%) |
| legacy | all | 243 | 13572.012 → 2129.773 (84.31%) | 11963.043 → 2091.187 (82.52%) |
| legacy | persistent | 162 | 13463.698 → 2129.773 (84.18%) | 186.374 → 12.407 (93.34%) |
| all | cli | 162 | 13803.601 → 2309.685 (83.27%) | 15254.945 → 2353.923 (84.57%) |
| all | mcp | 162 | 13931.470 → 2248.782 (83.86%) | 154.321 → 12.718 (91.76%) |
| all | web | 162 | 14182.970 → 2287.849 (83.87%) | 129.147 → 12.515 (90.31%) |
| all | all | 486 | 14171.846 → 2265.599 (84.01%) | 12892.301 → 2205.935 (82.89%) |
| all | persistent | 324 | 14171.846 → 2254.459 (84.09%) | 134.870 → 12.706 (90.58%) |

### Single-character queries / 单字查询

Each row pools the three single-character queries over all three
entries and rounds, for 27 paired samples per phase. With this sample
size, the nearest-rank P99 is the largest observed duration.

| Backend / 后端 | Phase / 阶段 | P95 (ms) | P99 (ms) |
|---|---|---:|---:|
| deterministic_v2 | cold | 15536.616 → 2225.931 | 15908.657 → 2254.459 |
| deterministic_v2 | warm | 16009.371 → 2061.251 | 16773.025 → 2109.511 |
| legacy | cold | 14892.987 → 2118.734 | 22158.520 → 2309.685 |
| legacy | warm | 10464.139 → 2078.643 | 12880.453 → 2233.626 |

单字查询每组只有 27 对样本。按上述取位方法，P99 就是组内最大耗时。
表中包括每次重建应用的 CLI 入口，所以重复请求的尾部延迟仍受 CLI 影响。

### Sensitivity to the number of rounds / 样本量复核

For comparison, the smaller protocol keeps rounds one and two plus
all 27 cases for `deterministic_v2/mcp` in round three. The warm P95
for that path went from 116.428 to 12.775 ms in that subset (89.03% lower). These are
subsets of the same measurements. They do not add independent runs.

| Subset / 范围 | Pairs / 响应对 | Hits / 有序命中对 | Groups under 30% / 未达标组 | Smallest reduction / 最小降幅 |
|---|---:|---:|---:|---|
| Round 1 | 324 | 2592 | 0 | deterministic_v2/cli/cold (81.79%) |
| Rounds 1–2 | 648 | 5184 | 0 | deterministic_v2/cli/cold (82.57%) |
| Two rounds plus one MCP subset | 702 | 5616 | 0 | deterministic_v2/cli/cold (82.57%) |
| Rounds 1–3 | 972 | 7776 | 0 | legacy/all/warm (82.52%) |

本次在同一台有其他离线任务的电脑上，先运行参考版，再运行当前版本。完整三轮的
972 对响应、7,776 对有序命中均一致，含 3,888 对数值分数和 3,888 对空分数。
30 个分组的 P95 均达到原定门槛，最小降幅 82.52%。本次逐对比较中，
当前版本耗时也均低于参考版。表中各行用毫秒表示参考版和当前版的 P95，
括号内为降幅。建索引和启动进程的时间另计。

最后一张表用同一批记录分别计算首轮、前两轮、以往的 702 对响应范围和完整三轮。
不同子集有重叠，不能相加。生僻字的 4 个正例与对应的范围排除测试单独核验。
跨 SQLite 版本生成时，文件头可能变化。两次计时须使用同一个生成文件的独立副本。
