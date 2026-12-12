# HistoryKG 修订验收记录

2026-12-12，基于 `0195e19`。第一轮检查在 Windows、Python 3.11.5、JDK 21、Neo4j Community 5.26 和 PostgreSQL 16.4 下进行。保留 v13 及更早的题单、首答、评分和计时。新版报告及答辩文件单独命名。

## 第四至六轮 · 公开版交付验收

### 现场可换题

用 Windows、Python 3.11.5 和独立虚拟环境从解压目录安装。运行 `python -m tools.verify_public_demo` 核实基础包 333 条、扩展包 741 条证据，并命中 #6096 与 `05e9c6bd`。用 [Windows 启动脚本](../Start-Flask.cmd)打开 [Flask 页面](../app/public_demo.py)，Edge 浏览器只允许本机页面请求。首次访问约 3.2 秒显示默认图。此数值来自一次本机测试，不含安装、服务启动或人工讲解。

- [交互回归](../tests/test_public_demo.py)遍历 14 条文件路径与 3 类问题。42 个组合中 25 个有关系及原文，17 个显示样本未覆盖。8 个文件有合并记录。导入关系从两端分别查询得到相同的 25 条带版本记录，按路径去重为 22 对。
- 演示时可从 `src/flask/testing.py` 切换到 `tests/test_cli.py`，核对 PR #6095 的合并状态和 Git 变更记录。查询 `src/flask/globals.py` 的导入方，应显示 6 个文件及对应源码。文件名旁标出快照版本。
- [操作与讲稿](../demo/final/ItsDangerous-操作与讲稿.md)将公开样本和历史双仓分开。本次验证覆盖本地结构化查询。没有调用付费模型、重跑原双仓工作台、进行教室投影或真人计时彩排。

### 历史成绩复算

从两个历史汇总文件按题求和，保留原始扣分和失败记录。没有重新生成答案或给原始引文重新评分。

| 记录 | 复算与解释 |
| --- | --- |
| [Group G](../evaluation/kg-agent-20261205-agg/five_way_summary.json) | 24/24 对 20.5/24，G3、G5、G7 分别多得 1、0.5、2 分。G7 的原文入口有差异，单列这道题后仍相差 1.5 分。两组新入口下的分差未知。 |
| [Stage 3](../evaluation/kg-agent-20261205/stage3_summary.json) | 21 题 55/57 对 52/57。单列文本侧超时的 F2，余下 20 题为 52.5/54 对 52/54。全部 62 份记录的引文定位合计 593/593，其中配对题 285/285。BL6 错引发布标签，F2 缺少提案正文，见[备答材料](../demo/final/答辩追问应答小抄.md)。 |
| [抽取留出组](../evaluation/itsdangerous-v2-20261126/extraction-v2-summary.json) | 已解析参考中，两版正确数均为 9，漏项均为 5，误报从 8 降至 3。V2 条件精确率 9/12，仍有 1 条未决。 |

### 交付检查

仓库运行 `python -m pytest -q -rs` 为 **302 通过、0 失败、71 跳过**。跳过原因与第二轮相同。解压包为 **301 通过、0 失败、72 跳过**。解压目录没有 Git 元数据，另跳过旧版打包器对文件跟踪状态的检查，文件存在性仍会核对。两处 Ruff 均通过。报告与课件使用文件名带“修订版”的 11 页 PDF 和 3 页 PPTX。

课程实名材料和互评由组内在仓外核对。普通隐私检查不包含私有成员名单匹配。Git 提交前仍须按[仓库规则](../AGENTS.md)完成带名单的严格扫描。

## 第三轮复查

关闭审计先按 PR 与 Issue 配对去重，计算全图统计，再按 PR 号、Issue 号排序，每页最多展示 12 对。相同配对的官方关联、文本声称和证据在同一页。没有官方采集记录时，页面不计算两类记录的差集。合并状态未知时单独列出数量。

用公开 PR 正文提取的 37 对文本声称和对应合并状态构造最小图，离线回放查询与图形整理。ItsDangerous 的明细从 25 对补全到 32 对，三页分别展示 12、12、8 对，未合并统计从 12 对修正到 17 对，三页一致。Blinker 的 5 对中有 1 对未合并，结果保持不变。两仓合计展示 37 条关系，无遗漏、重复或缺失端点。回放不含原始冻结库的官方关闭边，未调用模型或重评历史答案。

全套测试 **300 通过、0 失败、71 跳过**。跳过原因与第二轮相同。单独复测关闭审计可运行

```sh
python -m pytest -q tests/test_agent_tools.py tests/test_app.py -k "closure_audit or audit_paging or project_audit"
```

## 第二轮复查

同一分支，2026-12-12。在 Windows 默认临时目录运行 `python -m pytest -q -rs`，**292 通过、0 失败、71 跳过**。本轮未启动数据库服务。其中 32 项依赖原始 ItsDangerous 冻结回归环境，39 项需要隔离的 Neo4j、PostgreSQL 或配套测试环境。下方第一轮的 319 项通过包含实库结果，不能合并计数。

- 原始双仓的预期文件哈希位于 [Action 2 回执](../evaluation/kg-agent-20261205-agg/action2_summary.json)。两份历史锁题文件已核对通过。原始双仓文件缺失，无法核对其实际哈希。拿到原包后，执行 [双仓检查](../evaluation/equal-access-v1/README.md)。
- 构造 23 条 Issue，验证跨三页检索，强制两组同时在第一页停止时检查失败。用模拟响应通过两组问答循环，核对最终引文来自相同原文、相同字符区间。该测试不评估真实模型的问答能力。
- 来源筛选改为逐行读取。在公开 Flask 扩展包的 370 行 `sources.jsonl` 上，用 Python 3.11.5 的 `tracemalloc` 分别测量筛选 GraphQL URL 时的 Python 内存分配峰值。各执行三次，每次前清理垃圾并重启跟踪。中位数从 21.44 MiB 降至 15.25 MiB。这个样本没有 GraphQL 响应，数据仅适用于筛选步骤。
- 深层中文目录使用 Windows 长路径访问模型缓存。在模拟响应下，第一次写入记录，第二次命中缓存，合计只有一次模拟请求。私有任务和生产任务按实际目录及任务类型分别核验。

## 抽取失败补跑

只适用于保有完整模型缓存、原始配置与 `p4/result.json` 的抽取目录。确认使用原批次的讨论编号、提示版本、分块和模型配置。省略 `unit_ids` 表示全部讨论，空数组、重复编号和未知编号会报错。已有明确批次的结果目录会拒绝换一批编号覆盖。

以下代码只统计可恢复的分块，不调用模型。示例目录包含原先传给抽取函数的配置副本 `extract-config.json`。如果指定了独立缓存目录，配置的 `output_root` 应指向原位置。

```python
from pathlib import Path
from historykg.extract.recovery import recover_extraction
from historykg.io import read_json

root = Path("../local/extraction-run")
cfg = read_json(root / "extract-config.json")
print(recover_extraction(root, config=cfg)["plan"])
```

需要正式补跑时，给同一函数传入原来的 `budget` 对象。函数检查请求 ID 与原账本路径，只将超时、网络错误、限流和临时服务错误交给原网关。格式或引文错误保留为失败。结果另存到 `.local/recovery/<批次>/p4`，原 `p4` 文件保留，模型缓存与账本会更新。缺少缓存、请求变化或原任务未完成时应先核对输入。

合成回归含一次成功、一次超时和一次格式错误。补跑仅新增一次模拟请求，保留两个成功讨论的决定，格式错误仍列为失败。未用付费模型重测历史题。

## 第一轮可重复的检查

在项目根目录，激活已安装依赖的虚拟环境后运行。

```sh
python -m tools.verify_public_demo
python -m pytest -q tests/test_temporal_slice.py tests/test_launch_demo.py tests/test_extract.py
python -m pytest -q tests/test_agent_tools.py -k "graphql or parity"
```

| 检查 | 本轮观察 |
| --- | --- |
| 公开冻结包 | [验证脚本](../tools/verify_public_demo.py)固定两包 SHA-256。基础包 333/333、扩展包 741/741 条证据可按字符区间还原。 |
| 文件到提交 | SQLite 与内存图从 `src/flask/testing.py` 查到 PR #6096 和合并提交 `05e9c6bd630ecf4ec0ec884b1fc7901663737bc7`。 |
| 实际工作台 | 在中文数据目录启动隔离的 Neo4j，用 Flask 扩展包和 Streamlit AppTest 提交“PR #6096 修改了哪些文件？”。离线模式返回来源链接与字符区间，未生成模型费用账本。 |
| 历史边界 | Flask #6133 在 2026-08-11 20:17:28 UTC 尚不存在。20:18:00 不再能读到未来合并信息。20:19:14 起可见合并，后一秒仍可见。 |
| 增量写入 | 在独立 Neo4j 中从合并前更新到合并时，再更新到完整快照，两次数据库指纹均与对应目标一致。没有重新测量旧版双仓性能。 |
| 抽取 | 以合成输入验证 UTF-8 超长分块、原文位置、空输入、预算阻断和失败分类。新配置示例显式指定 V2，未指定版本仍按 V1 选择提示。尚未实测召回变化。 |
| 对照实验 | [共同入口检查与十二题模板](../evaluation/equal-access-v1/README.md)已用合成 Issue 核对两组读取结果。真实双仓数据、独立锁题和模型预算未就绪，新增成绩为空。 |

基础包 ID 为 `dataset:810db3718867788c5acb0fa437cdbf62bc0f99cd8e7435e9261471225f5cd00c`，扩展包为 `p2_p3_real_014e28d89e1f`。本轮未用模型重新抽取。原双仓独立 Git 回执哈希及主图全部决定对应的提示版本在本机未核实。

## 新目录验收

将 Git 暂存区导出到新目录，使用同一 Python 虚拟环境依次运行上方三条命令。公开查询返回预期提交，回归测试分别通过 29 项和 2 项。此处包含隔离 Neo4j 测试，无该实例时会跳过增量写入项。新目录使用现有依赖，尚未验证全新系统安装。

## 复核范围

- 历史切片限于[增量实验入口](../evaluation/itsdangerous-v2-20261126/eval_incremental.py)。缺少旧文本或状态历史时保留未知或排除记录。改写过的 API 片段标记为派生证据并重算标识。回放结果可能缺项，不能据此证明历史上没有该记录。
- 在 Windows 上为 pytest 指定一个全新、短路径的临时目录。需要实库时，仅向测试进程提供独立测试实例的 `P2_TEST_NEO4J_URI`、`P2_TEST_DATABASE_URL`、`HISTORYKG_TEST_POSTGRES_URL`，并将 `P2_REAL_P3_DATASET_DIR` 指向解压的 Flask 扩展包。运行 `python -m pytest -q -rs`。本机另设 `PGCONNECT_TIMEOUT=4`，限制不可达数据库的连接等待。
- 本轮 **319 通过、0 失败、32 跳过**。跳过项全部依赖 `HISTORYKG_REGRESSION_CONFIG` 指向原始 ItsDangerous 冻结回归环境。旧版 287 项全通过和本轮的环境、用例数不同。
- [五分钟讲稿](../demo/final/ItsDangerous-操作与讲稿.md)按时间段编排。尚未进行双仓实机切换、教室投影或独立人员计时彩排。
