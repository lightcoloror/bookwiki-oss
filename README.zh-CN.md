# BookWiki 证据检索

[English](README.md) · [基准测试](docs/BENCHMARK.md) · [许可证](LICENSE)

从 SQLite 证据卡中查找片段，查看结果顺序、评分、原文位置与相邻上下文。仓内保留
提速前的检索算法和固定种子生成器，方便检查提速会不会改变答案。

## 先试两个词

使用带 SQLite 的 Python 3.11 或更高版本。在仓库根目录直接运行，无须安装依赖。

```sh
python scripts/demo.py "图" --limit 1
python scripts/demo.py "𠀀" --limit 1
```

第一个查询返回 `map`。“图 上的蓝色虚线”里有一个独立的“图”，“图例”按字对处理。
第二个查询返回 `index`。演示把三张虚构卡片写入临时数据库，退出时自动清理。

## 在 10 万张虚构卡中检索

```sh
python -m pip install .
python scripts/benchmark_search.py prepare demo
python -c "import shutil; shutil.copyfile('demo/synthetic.sqlite', 'demo/bookwiki.sqlite')"
python -m bookwiki.cli --data-dir demo search-evidence "数据索引" --backend deterministic_v2 --book-ids b007 --limit 2
```

`prepare` 需要一个新目录。保留 `synthetic.sqlite` 原样，命令行只在工作副本中补建索引。
安装后也可以用 `bookwiki-search`。省略 `--data-dir` 时先读 `BOOKWIKI_DEMO_DATA`，
没有设置时使用 `.bookwiki-demo`。

* 按问题找证据，请显式选择 `deterministic_v2`。它综合词项重合、卡片属性、相邻位置与
  结果多样性排序。英文转小写，连续汉字按相邻字对切分，支持扩展 A、B 区和独立单字。
  即使没有词项重合也可能返回卡片，请核对 `query_overlap`。
* 默认的 `legacy` 用于兼容旧流程，只按卡片属性排序，返回的分数为 `null`。
* 一般检索默认取 5 条，审阅页明确取 8 条。MCP 风格工具调用和网页渲染都在进程内完成。
  本仓无需启动服务、配置模型或接入外部知识库。
* 进程缓存按追加数据设计。原地修改已有行后请重开应用。新建库可参考
  [演示代码](scripts/demo.py)中的写入方法。

## 复核

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/check_boundaries.py demo
```

[完整实验](docs/BENCHMARK.md)在同一份 10 万卡语料上比较三个入口、两种排序方式和
首次及重复请求。查询和预期响应摘要随仓提供。书库、笔记、数据库和模型文件均不随仓分发。

见 [MIT 许可证](LICENSE)和[来源与依赖说明](THIRD_PARTY_NOTICES.md)。
