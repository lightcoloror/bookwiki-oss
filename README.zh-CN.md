# BookWiki 证据检索

[English](README.md) · [基准测试](docs/BENCHMARK.md) · [许可证](LICENSE) · [更多开源工具](https://tuyujia.com.cn/acan/tools.html#repos)

从 SQLite 证据卡中查找片段，查看结果顺序、评分、原文位置与相邻上下文。仓内保留
提速前的检索算法和固定种子生成器，方便检查提速会不会改变答案。

## 30 秒看懂痛点

本地读书笔记或证据卡攒到几万张以后，用 SQLite 做检索常踩两个坑：

1. **查得慢、生僻字漏召回**：每次查询都做全量分词与遍历，单字或 CJK 扩展 A/B 区汉字容易搜不到。
2. **优化完不敢信结果**：改完索引或早停逻辑，速度上去了，但排序、分数和上下文到底变没变，靠感觉看不出来。

BookWiki 提供可离线复现的 SQLite 证据卡检索与**固定种子基准对照协议**：先锁死 54 个规范化响应摘要，确认答案与分数逐位一致，再验收 P95 延迟降幅。

## 架构流程

```mermaid
flowchart LR
    A["查询词 + 书目范围 (CLI / MCP / HTML 适配器)"] --> B["SQLite 3 个显式索引"]
    B --> C["分词切分 (ASCII 小写 + 汉字双字/单字/扩展区)"]
    C --> D["排序后端 (deterministic_v2 / legacy)"]
    D --> E["多样性早停选择 + 原文定位与相邻上下文"]
    E --> F["基准核对 (SHA-256 摘要 + 30 组 P95 门槛)"]
```

## 1 行上手命令

> 零安装零依赖，临时库退出即清理。依次验证独立单字 `"图"` 与扩展 B 区汉字 `"𠀀"` 命中。

```sh
git clone https://github.com/lightcoloror/bookwiki-oss.git && cd bookwiki-oss && python scripts/demo.py "图" --limit 1 && python scripts/demo.py "𠀀" --limit 1
```

## 真实实测数据

环境：Windows、Python 3.13.5、SQLite 3.49.1、固定种子 `261228`（**100 本书 × 1,000 张 = 100,000 张**合成证据卡）。

- **单元测试**：`pytest` **51 通过 / 0 失败 / 0 跳过**（3.92 秒）。
- **等价性硬核验**：3 轮 × 27 固定查询 × 2 后端 × 3 入口 × 冷/暖相位 = **972 对响应、7,776 对有序命中 100% 一致**（含 3,888 对数值分 + 3,888 对 `legacy` 空分），**54 个规范化 SHA-256 摘要**全匹配；另 4 个扩展区生僻字探针（`㐀`、`𠀀` 等）均按预期检出改进。
- **P95 延迟降幅**：**30/30 分组全部达标（门槛 ≥30%）**。30 组中降幅最小的是 **82.52%**（`legacy/all/warm`）；另举一组，`deterministic_v2/mcp` 暖查询从 **116.428 降至 12.775 ms（-89.03%）**。建 3 个索引耗时单列 **419.412 ms**（参考版无显式索引 0.304 ms）。

| 后端 | 入口 | 冷请求 P95（旧 → 新） | 暖请求 P95（旧 → 新） |
| --- | --- | --- | --- |
| `deterministic_v2` | `cli`（n=81） | 14,172.712 → 2,468.504 ms（-82.58%） | 15,959.396 → 2,497.477 ms（-84.35%） |
| `deterministic_v2` | `mcp`（n=81） | 13,799.387 → 2,380.154 ms（-82.75%） | 116.428 → 12.775 ms（-89.03%） |
| `deterministic_v2` | `web`（n=81） | 14,664.936 → 2,340.644 ms（-84.04%） | 125.755 → 12.894 ms（-89.75%） |
| `all` | `persistent`（n=324） | 14,171.846 → 2,254.459 ms（-84.09%） | 134.870 → 12.706 ms（-90.58%） |

> 边界说明：冷请求指新进程内首次调用（未清空 OS 文件缓存）；测于共享负载开发机；只用合成数据，不包含任何个人书库、笔记或模型。按问题找证据请显式指定 `deterministic_v2`（默认 `legacy` 仅按卡片属性排序，分数为 `null`）。

## 适用场景

- **适用**：需要纯本地、零外部服务、可解释定位的 SQLite 中文/英文混合证据卡检索；想用固定摘要和 P95 门槛验证检索优化不改答案。
- **不适用**：语义向量检索、跨机器分布式索引、原地频繁覆写记录却不重开进程缓存的在线服务。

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

## 作者

[黄炳灿 Lucas](https://tuyujia.com.cn/acan/) · [更多开源工具](https://tuyujia.com.cn/acan/tools.html) · [个人简历](https://tuyujia.com.cn/acan/cv/index.html)
