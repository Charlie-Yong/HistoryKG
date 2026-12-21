# HistoryKG · GitHub 项目考古学家

**哪个 PR 改过 `src/flask/testing.py`？怎么确认它已经合并？**

HistoryKG 把 GitHub 讨论、合并记录、Git 提交、源码和发布标签连成知识图谱。你可以从文件反查 PR，也可以从一句“已修复”追到实际改动，再核对哪个版本包含这次提交。

[运行公开示例](#运行公开示例) · [图谱查证](#图谱怎样帮助查证) · [对照实验](#对照实验) · [完整工作台](#运行完整工作台) · [技术报告](output/pdf/HistoryKG-技术报告修订版.pdf) · [答辩幻灯片](demo/final/HistoryKG-答辩修订版.pptx)

在公开的 Flask 样本中，答案是 **PR #6096**。图中的两条箭头各有一份证据。

```mermaid
flowchart LR
    P["Flask PR #6096"] -->|MergedAs · 合并为| C["提交 05e9c6bd"]
    C -->|Touches · 修改了| F["src/flask/testing.py"]
```

1. 在 GitHub 的合并记录中核对 `merged: true` 和 `merge_commit_sha`，确认 PR 已合并并找到对应提交。[查看 PR #6096](https://github.com/pallets/flask/pull/6096)
2. 在该提交的 Git 变更记录中找到 `src/flask/testing.py`，确认这次提交改过该文件。[查看提交 05e9c6bd](https://github.com/pallets/flask/commit/05e9c6bd630ecf4ec0ec884b1fc7901663737bc7)

要判断某个正式版是否包含这次改动，还得检查从版本标签能否追溯到该提交（`ReachableIn`）。公开样本只覆盖部分合并和导入记录。

## 运行公开示例

下载并解压仓库，或用 Git 克隆到本机。仓库自带 Flask 样本，覆盖 14 条文件路径。页面使用内存图和 SQLite，首次安装依赖需要联网，之后可离线查询，无需模型密钥或 Neo4j。

**Windows** 安装 Python 3.11.5 或更高的 3.11 补丁版本，双击 [Start-Flask.cmd](Start-Flask.cmd)。脚本会创建虚拟环境、安装依赖并启动页面。

**macOS / Linux** 在仓库根目录运行以下命令。

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt pypdf
python -m tools.verify_public_demo
python -m streamlit run app/public_demo.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

手动使用 Windows PowerShell 时，将前两行换成 `py -3.11 -m venv .venv` 和 `.\.venv\Scripts\Activate.ps1`。验证命令会检查基础包的 333 条和扩展包的 741 条证据能否按字符位置还原，并核对 PR #6096 的合并提交。

打开终端显示的本机地址。在「选择文件」和「想查什么？」中试试下列组合。按 Ctrl+C 停止服务。

| 选择文件 | 想查什么？ | 可以核对的结果 |
| --- | --- | --- |
| `src/flask/testing.py` | 哪些已合并的 PR 修改过它？ | 默认显示 PR #6096，展开「Git 变更记录」查看文件路径。 |
| `tests/test_cli.py` | 哪些已合并的 PR 修改过它？ | PR #6095，右侧可查合并字段。 |
| `src/flask/globals.py` | 哪些文件直接导入它？ | 6 个导入方，展开 `src/flask/app.py` 可读到 `from .globals import session`。 |

还可以反向选择「它直接导入哪些文件？」。导入关系来自 Python 源码的静态解析，跨快照按路径去重。文件名旁的提交号标明原文版本。判断运行时哪些代码实际执行，需要另外的运行记录。[公开示例源码](app/public_demo.py) · [全部 42 种组合的测试](tests/test_public_demo.py)

## 图谱怎样帮助查证

完整工作台用 Neo4j 保存 **9 类实体和 14 类有向关系**，用 SQLite FTS5 检索讨论原文。系统把证据分为五级，依次是 GitHub 官方记录、Git 记录、源码静态解析、作者在正文中的声称和模型抽取的内容。

模型可以调用五个只读工具，按问题选择下一步。界面的「查证轨迹」记录了每次调用。

| 工具 | 用途 |
| --- | --- |
| `search_graph` | 用名称、编号或关键词找候选文件、PR 和议题。 |
| `inspect_graph_entity` | 沿关系查上下游，汇总导入方、相关提交和版本变化。 |
| `read_source` | 打开讨论、评审或代码原文，核对引文的上下文。 |
| `check_git_evidence` | 查 Git 变更、补丁和版本标签，确认具体改动与版本归属。 |
| `list_project_inventory` | 列出文件、版本和决策，检查是否漏项，也能读取冻结的 GitHub 官方记录。 |

**例一 · 哪些文件依赖 `signer.py`？** 在 ItsDangerous 工作台打开「交互图谱探查（0 费用）」→「文件 AST 与演化」，选择 `src/itsdangerous/signer.py`。沿导入箭头反向查，可以找到直接导入它的 3 个源码文件和 3 个测试文件。沿箭头正向查，则能看到它导入的 2 个模块。展开「导入语句原文」即可检查每条关系。

**例二 · PR 里写了关闭 Issue，GitHub 是否有对应记录？** 在 Blinker 的「官方关闭审计」中，PR #57 的正文提到关闭 #56（`ClaimsToClose`），冻结数据只支持作者的意图。PR #141 对 #128 同时有正文和 GitHub 官方关闭关联（`Closes`）。是否合并、是否进入正式版还要分别查证。

**如何看出这次问答用到了图谱？** 打开「查证轨迹」，看「沿 Neo4j 查关系」的调用次数。工具可以逐条返回路径，也可以一次返回一组相连的节点和关系。复验 `signer.py` 时，路径列表为空，界面显示「子图关系」30 条。打开「本次子图」可核对 8 条导入、9 条合并、9 条文件变更和 4 条其他关系。只查补丁时，工具可以直接核对 Git 记录。[查证与原文复验](docs/revision-checks.md#图谱查证与原文复验) · [工具实现](historykg/query/agent_tools.py) · [调用流程](historykg/query/agent.py)

## 对照实验

历史实验 Group G 选取了 ItsDangerous 和 Blinker 的 **8 道跨实体问题**。五种方法使用同一模型 `bailian/deepseek-v4.1-flash-1017`。每题 3 分，严格评分要求答案附有可核对的原文。

| 方法 | 严格得分（满分 24） |
| --- | ---: |
| 纯大模型 | 0 |
| 单轮文本检索（RAG） | 3.5 |
| 单轮图谱检索 | 5 |
| 多步文本 Agent | 20.5 |
| 多步图谱 Agent | **24** |

纯大模型没有引文，只核事实可得 3.5 分。在两个多步 Agent 的对照中，图谱组 3 题得分更高、5 题持平。查 `signer.py` 的导入方时，文本组漏了 `test_serializer.py` 和 `test_timed.py`。查版本变更的 G1 题，两组得分相同。

这组题里，图谱组少用 22.3% 的 Token，实际费用为 1.5824 元，文本组为 1.5437 元。3.5 分差距中有 2 分来自 G7，旧版两组查找官方原文的入口有差异。样本和工具条件限制了结论的适用范围。[五路对照与逐题分析](evaluation/kg-agent-20261205-agg/README.md) · [原始汇总](evaluation/kg-agent-20261205-agg/five_way_summary.json) · [十二题公平入口对照结果](evaluation/equal-access-v1/README.md)

**2026-12-21 新增：统一原文入口的 12 题双盲对照（`equal-access-v1`）。** 拉平两组对 GraphQL 与 Git 原文的访问入口后，在双仓 12 道全新零重合题（满分 36，24 份隔离首答、0 超时、双人盲评一致率 95.83%、κ = 0.8393）上，图谱组得分 **34.5/36**，文本组 **28.5/36**（胜 3 / 平 8 / 负 1），节省 **16.7% Token** 和 **15.4% 费用**（1.06 元 vs 1.26 元）。其中：关闭审计（`C1–C3`）与静态导入（`I1–I3`）全部打平（各 9/9）；历史演化（`H1–H3`，删文件、重命名、版本区间）图谱净胜 **+6.5 分**（9.0 vs 2.5）；单点状态题 `F2` 图谱少答时间戳落后 0.5 分。结果证实了旧版 G7 确受入口差异影响，同时表明图谱关系导航在跨版本/文件历史演化题上具有稳定增益。

以下各轮实验使用独立题集或版本。

| 实验 | 结果与限制 |
| --- | --- |
| [21 题配对测试](evaluation/kg-agent-20261205/stage3_summary.json) | 多步图谱组 55/57，文本组 52/57。19 题持平，1 题内容相差 0.5 分，另 1 题文本组超时，相差 2.5 分。 |
| [同资料 5 题与通用 Agent 对照](evaluation/itsdangerous-v2-20261126/same-corpus-followup-20261204.json) | 12 月 4 日单轮文本组 7/13，单轮图谱组 11/13，中位耗时 7.91 秒。可查本地 Git 的 Codex 为 13/13、61.80 秒。模型与工具条件不同，采集和建图耗时另计。 |
| [知识抽取留出集](evaluation/itsdangerous-v2-20261126/README.md) | 20 个讨论单元中，按 14 条已解析参考计算，v1 到 v2 的误报从 8 条降至 3 条，漏报均为 5 条，条件精确率从 52.9% 升至 75.0%。另有 1 条参考待判。 |
| [12 月 17 日工作台复验](docs/revision-checks.md#图谱查证与原文复验) | 末轮 5 题共调用工具 18 次，92 条引文均可在原文中定位。定位成功只验证出处，推论是否成立还需核对内容。 |

## 运行完整工作台

**拿到 ItsDangerous 课程 ZIP** 时，请按解压根目录的 [随包说明](demo/final/HistoryKG-随包说明.md) 启动。8517 端口用于现场查询，可用 PR #372 核对 `CHANGES.rst` 和 `pyproject.toml` 的改动。8518 端口可独立回放 6 道预录问题。

**启动双仓工作台** 需要另备 JDK 21、Neo4j 5.26 和两套仓外冻结数据。下表按各自的冻结快照统计。

| 仓库 | 默认数据目录 | 实体 | 关系 |
| --- | --- | ---: | ---: |
| `pallets/itsdangerous` | `../local/datasets/itsdangerous` | 4,067 | 11,674 |
| `pallets-eco/blinker` | `../local/datasets/blinker` | 3,396 | 5,958 |

每套数据需包含清单 `manifest.json`、原文、图谱与 Git 查证记录 `git-evidence.jsonl`。在已激活的 Python 环境中检查启动计划，再启动工作台。仅准备主仓数据时，启动器会加载 ItsDangerous 单仓。

```sh
python -m tools.launch_demo --dry-run
python -m tools.launch_demo --port 8517
```

打开 `http://127.0.0.1:8517`，选择「只查证据（可离线）」或「交互图谱探查（0 费用）」即可查询本机数据。生成式问答还需配置模型通道和预算。复用历史双仓实验前，可用 `python -m tools.check_evidence_parity ../local/datasets --action2` 核对数据指纹与官方原文。[操作说明](demo/final/ItsDangerous-操作与讲稿.md) · [采集新仓库](docs/collector.md) · [图谱检索](docs/graph_query.md) · [流水线接口](docs/public_interfaces.md)

## 开发与项目资料

在已安装依赖的虚拟环境中运行 `python -m pytest -q`。部分集成测试依赖独立的 PostgreSQL、Neo4j 和冻结数据，缺少对应环境时会跳过。安装带 XeLaTeX 和 BibTeX 的 TeX Live 后，可用 `python reports/build_pdf.py` 编译技术报告。

- **项目代码**　[采集与问答](historykg/) · [工作台](app/) · [启动与验证工具](tools/) · [测试](tests/) · [公开数据](repro/) · [贡献与 PR 检查](AGENTS.md)
- **实验记录**　[评测索引](evaluation/README.md) · [阶段三评测](evaluation/kg-agent-20261205/README.md) · [修订与验收记录](docs/revision-checks.md)
- **课程材料**　[技术报告 PDF](output/pdf/HistoryKG-技术报告修订版.pdf) · [LaTeX 源码](reports/tex/main.tex) · [3 页答辩 PPT](demo/final/HistoryKG-答辩修订版.pptx) · [讲稿](demo/final/ItsDangerous-操作与讲稿.md) · [追问与回答](demo/final/答辩追问应答小抄.md) · [版本说明](demo/final/材料说明.md)

HistoryKG 是复旦《知识图谱概念与技术》2026 秋第九组的课程项目。本仓库维护 v13 修订版代码与脱敏材料。早期开发和协作记录见[原始贡献历史](https://github.com/Charlie-Yong/relore-kg-archaeologist/tree/486448b77e7905c670e049418923d9e51c2cecb2)。
