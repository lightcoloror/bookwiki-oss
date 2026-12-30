# Source and dependencies / 来源与依赖

The retrieval, scoring, SQLite and evaluation code is adapted from the
BookWiki contributors' retrieval project. The frozen reference contains
the original pre-index reader, full-token scoring and legacy selector.
The optimized edition adds three SQLite indexes, grouped statistics,
query-directed overlap counts and extension A/B Han handling. Both use
the same local request adapters and result schema.

The distribution uses the [Python standard library](https://docs.python.org/3/library/)
and its [sqlite3 module](https://docs.python.org/3/library/sqlite3.html).
The query design can be inspected with the
[SQLite query planner guide](https://sqlite.org/queryplanner.html).
[pytest](https://docs.pytest.org/) is only needed to run the tests.
Setuptools builds the optional installable package. These tools are installed
separately. No third-party implementation, model or dataset is bundled.

The query vocabulary and the generated cases are project fixtures.
The 54 expected digests come from normalized responses for those synthetic
inputs. No book text, database or original response file is distributed.
See the [license](LICENSE) for this source edition.

检索、评分、索引和评测逻辑来自 BookWiki 项目。保留的旧版实现用于复核排序与分数。
本仓只带生成器、查询和虚构数据的预期摘要。运行时使用 Python 标准库和 SQLite。
测试与构建工具需另行安装。仓内没有书库、笔记、模型、第三方实现或检索结果正文。
