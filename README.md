# HistoryKG 期末项目（v13 图谱赋能 Agent）

HistoryKG 是复旦《知识图谱概念与技术》2026 秋第九组的「GitHub 项目考古学家」系统。它将开源仓库中分散在 Issue、PR、评审评论、Git 提交、代码快照与正式发布里的演化事实构建为 **9 类实体、14 类有向关系、五级证据分层** 的显式知识图谱（Neo4j 5.26 + SQLite FTS5）。

## 第一次运行

**先试公开演示。** Windows 安装 Python 3.11.5 或更高的 3.11 补丁版本后，解压整个项目并双击 [Start-Flask.cmd](Start-Flask.cmd)。首次配置会在项目下创建 `.venv` 并联网安装依赖。随后可断网查询，无需密钥或 Neo4j。若浏览器未自动打开，访问终端显示的本机地址。按 Ctrl+C 停止服务。

也可以在项目根目录用 Python 3.11 创建并激活虚拟环境，依次运行

```sh
python -m pip install -r requirements.txt pypdf
python -m tools.verify_public_demo
python -m streamlit run app/public_demo.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

第二条命令核对两包共 333 和 741 条证据的原文区间，从 `src/flask/testing.py` 找到 [PR #6096](https://github.com/pallets/flask/pull/6096) 和合并提交 `05e9c6bd`。第三条命令打开交互页面，可换成 `tests/test_cli.py` 查 PR，或选 `src/flask/globals.py` 查导入方。图和原文均取自 Flask 扩展包，外部链接仅供联网复核。该页面用内存图和 SQLite 支持三类文件问题，不提供自由文本生成或双仓切换。

拿到 ItsDangerous 课程 ZIP 时，从解压根目录的 [README](demo/final/HistoryKG-随包说明.md) 启动单仓工作台。脱敏打包默认收录修订版 PPTX 和 PDF，包内沿用原文件名。现场查新题需要 Neo4j，六题录制回放可在 8518 独立打开。单仓按[示例](demo/final/HistoryKG-随包说明.md#单仓演示例题)核实 PR #372 的文件改动。

复查历史切片可运行 `python -m pytest -q tests/test_temporal_slice.py`。详见[修订与验收记录](docs/revision-checks.md)和[新对照实验设计](evaluation/equal-access-v1/README.md)。

复用双仓实验数据前，运行 `python -m tools.check_evidence_parity ../local/datasets --action2` 核对历史数据指纹和 Blinker 官方原文。若只需复查抽取失败，见[补跑检查](docs/revision-checks.md#抽取失败补跑)。

## Charlie-Yong/HistoryKG（v13 脱敏主线）

**`Charlie-Yong/HistoryKG` 是代码与文档的唯一公开主仓，`main` 从 v13（图谱赋能 LLM 自主查证）起步**，保留前期 HistoryKG v2 全部历史冻结基线实验（主仓库 `pallets/itsdangerous`：4,067 实体 / 11,674 关系；跨仓零改代码迁移验证 `pallets-eco/blinker`：3,396 实体 / 5,958 关系 / 5 条官方 `Closes`）。

- **架构升级**：将本地 Neo4j 5.26 图谱、SQLite FTS5 标题/全文索引、完整冻结讨论与便携冻结 Git 核验回执（`git-evidence.jsonl`，含正式版/预发布/历史标签核验及第一父提交逐行补丁）封装为 5 个只读本地工具，允许开启低思考档的 LLM 多步按需查证与自我纠偏；工作台透明呈现「查证轨迹（图谱导航过程）」、五级证据卡片、`evidence_pool` Unicode 区间校验与 Neo4j 2D 关系路径图，同时保留「快速单轮回答」、「只查证据（可离线）」及零模型调用的「交互图谱探查（0 费用）」（含 Blinker 2×3 零交叉官方 `Closes` vs `ClaimsToClose` 审计）。
- **核心实测结果（各冻结基线独立报告、不跨版混算）**：
  - **Group G 同模型五路对照（8 题双仓 / 24 分，`bailian/deepseek-v4.1-flash-1017`）**：严格可核验得分从纯大模型 **`0.0/24`**（无引文纯事实 3.5/24，5/8 题编造）→ 单轮文本 **`3.5/24`** → 单轮图谱 **`5.0/24`** → 多步文本 Agent **`20.5/24`** 跃升至图谱 Agent **`24.0/24 (100%)`**，相对多步文本净胜 **`+14.6pp`**（胜 3 / 平 5 / 负 0），Token 少 22.3%，账单为 1.5824 元对 1.5437 元。G7 占 3.5 分差距中的 2 分，旧版两组查找官方原文的入口有差异。
  - **Action 2 专项审计**：`heldout20` 全部 4 个非机器人漏抽/偏差议题下游灵敏度 **`8.0/8.0 (100%)`**（中位 `8.79s`）；独立升级复测 **`14.5/15`**；外仓 Flask URL **`0.042s / 0 调用`** 直接拒答；
  - **Stage 3 基线与 21 题消融**：同资料 5 题（A）`13/13`；两套无编号盲测（B / C）均达 `14.5/15`（离线 4 题均 `4/4` 且 0 调用）；严苛 12 题（D）`30.5/32`；Blinker 8 题（E）`17.5/18`；修后新 4 题（F）`11.5/12`。21 题配对消融（A+D+F）图谱 `55/57` vs 文本 `52/57`（胜 2 平 19 负 0，配对题 285/285 条引文通过原文区间核验，Stage 3 全部 62 份记录为 593/593，语义支持另评。仅 `D/A12` 为内容净胜、`F/F2` 为文本臂第 7 步超时，小样本不做统计显著性宣称）。

| 要做的事 | 打开 |
| --- | --- |
| 核对精简 3 页答辩 PPT | [答辩修订版](demo/final/HistoryKG-答辩修订版.pptx) · [原版 PPT](demo/final/ItsDangerous-期末汇报.pptx)（预览见 `demo/final/previews/slide-01.png`–`slide-03.png`） |
| 读 ACL 双栏技术报告 | [技术报告修订版](output/pdf/HistoryKG-技术报告修订版.pdf) · [原版 PDF](output/pdf/ItsDangerous-技术报告.pdf) · [LaTeX 源码](reports/tex/main.tex) · [历史 Markdown 源稿](reports/itsdangerous_final.md) |
| 一键启动工作台与练讲稿 | [v13 安装与五分钟讲稿](demo/final/ItsDangerous-操作与讲稿.md) · [答辩追问应答小抄](demo/final/答辩追问应答小抄.md) · `tools/launch_demo.py` |
| 核对新版与历史实验 | [Group G 与 Action 2 汇总](evaluation/kg-agent-20261205-agg/README.md) · [Stage 3 评测汇总](evaluation/kg-agent-20261205/README.md) · [v2 历史实验汇总](evaluation/itsdangerous-v2-20261126/README.md) · [评测总索引](evaluation/README.md) |
| 查版本与课程核对清单 | [材料说明](demo/final/材料说明.md) · [截至 12 月 5 日的课程要求与期末改进清单](deliveries/review/2026-11-20-课程要求与期末改进清单.md) |

## 开发与测试（Python 3.11）

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pypdf
.venv/bin/python -m pytest -q
```

双仓工作台需要仓外冻结包 `../local/datasets/itsdangerous` 和 `../local/datasets/blinker`，以及 JDK 21 和 Neo4j 5.26。公开克隆不含这两个数据包。仅有主仓时启动器会加载单仓。先用 `python -m tools.launch_demo --dry-run` 检查路径，核对附加数据集后再启动。

```sh
.venv/bin/python -m tools.launch_demo --port 8517
```

重新编译 ACL 双栏 XeLaTeX 技术报告（需 TeX Live `xelatex` + `bibtex`）：

```sh
.venv/bin/python reports/build_pdf.py
```

Windows PowerShell 对应使用 `py -3.11 -m venv .venv`，再运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt pypdf` 和 `.\.venv\Scripts\python.exe -m pytest -q`。从脱敏彩排包冷启动工作台见[单仓随包说明](demo/final/HistoryKG-随包说明.md)。从公开仓库 URL 建图需要自行配置采集、Neo4j 5.26 和模型通道。[采集器说明](docs/collector.md) · [图谱检索说明](docs/graph_query.md) · [流水线接口](docs/public_interfaces.md)

## 规范开发与 PR 提交流程

从最新 `main` 切主题分支，暂存改动并通过 pytest、ruff 和带私有名单的隐私扫描，再用 Conventional Commit 提交。推分支开 PR，两项必需 CI 通过并经用户确认后 Squash Merge。[检查命令与本机 hook](AGENTS.md)

## 目录结构

| 目录 | 用途 |
| --- | --- |
| `historykg/`、`app/` | 采集、知识抽取、Neo4j/SQLite 图谱检索、5 工具查证引擎（`agent_tools.py`/`agent.py`）与三档 + 0 费用探查 Streamlit 工作台。 |
| `tools/`、`config/` | 双仓一键启动器（`launch_demo.py`）、便携启动（`serve_frozen.py`）、冻结 Git 回执生成（`freeze_git_evidence.py`）、打包器与隐私扫描。 |
| `demo/final/`、`reports/`、`output/pdf/` | v13 脱敏版 3 页答辩 PPT、ACL 双栏 XeLaTeX 技术报告（`reports/tex/`、`reports/build_pdf.py`）、高清图表（`fig1`–`fig8`）、5 分钟大白话讲稿与追问小抄。 |
| `evaluation/` | `kg-agent-20261205-agg`（Group G 五路对照与 Action 2 审计）、`kg-agent-20261205`（Stage 2/3 与 21 题消融）、`itsdangerous-v2-20261126` 与 `itsdangerous-final-20261121` 独立基线。 |
| `tests/`、`fixtures/`、`repro/` | 自动化回归测试、合成数据与旧版重建资源。v13 历史回归为 287 通过、0 跳过。修订版结果见验收记录。 |

本仓库保留完整脱敏代码与材料；成员真实姓名、学号与组内互评仅保存在仓外本地课程实名提交版，绝不纳入本仓库。早期协作规划、六人分工记录、期中材料与 Flask 基线可按原公开仓追溯：[原始提交和成员贡献历史](https://github.com/Charlie-Yong/relore-kg-archaeologist/tree/486448b77e7905c670e049418923d9e51c2cecb2)。
