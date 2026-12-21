# HistoryKG v13 课程单仓包

本包用于复查并演示 GitHub 项目考古学家。冻结数据只有一套，目标仓库是
`pallets/itsdangerous`。工作台可以接受新问题，但答案范围限于包内冻结的讨论、
代码、提交、发布与证据回执。

## 包内结构

| 路径 | 用途 |
| --- | --- |
| `source/` | 工作台、图谱检索与便携启动程序 |
| `frozen/` | ItsDangerous 冻结数据及原文证据 |
| `materials/itsdangerous.example.json` | 单仓运行配置 |
| `materials/itsdangerous-replay.json` | 6 题录制回放 |
| `materials/` 下的 PPTX、PDF 与 Markdown | 课堂材料 |
| `evaluation/`、`evaluation-v2/` | 历史评测回执与汇总 |
| `PACKAGE.json`、`SHA256SUMS.json` | 包状态和文件校验值 |

## 环境

- Python 3.11。
- JDK 21 与 Neo4j 5.26。示例命令连接 `bolt://127.0.0.1:7687`。
- SQLite 由程序自动初始化，数据写入包内 `.local/itsdangerous-final/`。
- 「只查证据（可离线）」不需要模型凭据。默认智能模式使用本机 Codex 中转的百炼通道，
  需要事先准备可用的中转、凭据和余额。

如果 Neo4j 启用了认证，可在启动前设置环境变量，认证信息不要写入交付文件。

```sh
export HISTORYKG_NEO4J_USER=neo4j
export HISTORYKG_NEO4J_PASSWORD='本机密码'
```

Windows PowerShell 对应命令：

```powershell
$env:HISTORYKG_NEO4J_USER = 'neo4j'
$env:HISTORYKG_NEO4J_PASSWORD = '本机密码'
```

## 安装依赖

在解压根目录运行一次：

```sh
python3.11 -m venv .venv
(cd source && ../.venv/bin/python -m pip install -r requirements.txt)
```

Windows PowerShell 对应命令：

```powershell
py -3.11 -m venv .venv
cd source
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..
```

## 启动单仓工作台

先启动 Neo4j 5.26，确认 `bolt://127.0.0.1:7687` 可连接。然后在解压根目录运行：

```sh
PYTHONPATH=source .venv/bin/python -m tools.serve_frozen frozen \
  --config materials/itsdangerous.example.json --port 8517
```

示例配置已指定 7687 端口。使用其他本机端口时，在启动前运行
`export HISTORYKG_DEMO_BOLT_PORT=17687`（PowerShell 用 `$env:HISTORYKG_DEMO_BOLT_PORT = '17687'`），将数字替换成实际端口。

该命令会初始化 SQLite，把 `frozen/` 导入 Neo4j。服务就绪后在浏览器打开
`http://127.0.0.1:8517`。再次启动会重新核对并载入同一份冻结数据。

Windows PowerShell 对应命令：

```powershell
$env:PYTHONPATH = 'source'
.\.venv\Scripts\python.exe -m tools.serve_frozen frozen --config materials/itsdangerous.example.json --port 8517
```

页面中有三种模式：

- 「智能图谱查证（默认推荐）」由模型按题选工具。顶部全宽「直接回答」总览卡聚合结论与彩色角标 `[1][2]`，点击角标或图谱节点/边联动右侧「统一原文核验抽屉」；展开「查证轨迹」看每步工具与证据。点「AST 依赖演化」可在左侧「本次子图」核对导入方向。只返回原文或补丁时看「证据来源」。
- 「快速单轮回答」用于单轮对照。
- 「只查证据（可离线）」严格不调用模型，只查本机 Neo4j 与冻结原文。

现场新题可直接输入「想了解这个项目的哪段历史？」后点击「查询」。网络或模型通道不稳定时，
切换「只查证据（可离线）」再提交同一道题。页面没有命中时按证据缺口解释，不能据此断言
历史中一定不存在该记录。

### 单仓演示例题

查文件依赖时，打开「交互图谱探查（0 费用）」→「文件 AST 与演化」，选 `src/itsdangerous/signer.py`。在 AST 三栏依赖流图或「被源码模块导入 / 被测试模块导入」查看方向，在右侧统一的「导入语句与变更记录原文」抽屉核对它导入的 2 个模块、导入它的 6 个文件，以及同一 PR 的合并提交和文件变更行。此操作使用本地冻结数据，适合离线演示。

输入“PR #372 改动了哪些文件？”先查合并字段中的 `53efacdf`，再核对 `CHANGES.rst` 和 `pyproject.toml`。离线查询可展示文件路径。若要讲最低 Python 版本从 3.7 改到 3.8，请打开包内 `frozen/git-evidence.jsonl`，搜索该提交的 `first_parent_patch`，核对 `requires-python` 的减行与加行。Blinker 关闭审计需要另备双仓工作台。

## 录制回放

在第二个终端进入解压根目录，提前启动回放并打开 http://127.0.0.1:8518 。8517 留给现场查新题。

```sh
HISTORYKG_REPLAY_FILE=materials/itsdangerous-replay.json \
  PYTHONPATH=source .venv/bin/python -m streamlit run source/app/main.py \
  --server.address 127.0.0.1 --server.port 8518 --server.headless true
```

Windows PowerShell 对应命令：

```powershell
$env:HISTORYKG_REPLAY_FILE = 'materials/itsdangerous-replay.json'
$env:PYTHONPATH = 'source'
.\.venv\Scripts\python.exe -m streamlit run source/app/main.py --server.address 127.0.0.1 --server.port 8518 --server.headless true
```

该入口只展示 `itsdangerous-replay.json` 中已录制的 6 道题和原始响应，不启动图谱构建，
也不调用模型。讲解时应明确说明这是课前录制结果。要查现场新题，请回到单仓工作台。

## 课堂材料版本

下列页数与默认文件对应脱敏彩排。实名版使用另行确认的课程材料。包内素材使用稳定名称，便于原有 `SHA256SUMS.json` 和课程流程识别：

- `materials/ItsDangerous-期末汇报.pptx` 仓内默认模板为 `HistoryKG-答辩修订版.pptx`（共 3 页）；12 月 21 日候选/实名包可按需装入 8 页复旦蓝优化版 PPTX，收到包后请按 `PACKAGE.json` 与实际页数核对。
- `materials/ItsDangerous-技术报告.pdf` 默认装入 `HistoryKG-技术报告修订版.pdf`，共 11 页。
- `materials/ItsDangerous-技术报告.md` 是历史 Markdown 源稿，版式、页数和部分实验表述与修订版
  PDF 不完全一致。课堂陈述和页数核对以修订版 PDF 为准。

打包者若显式指定候选稿或旧版 PPTX、PDF，包内固定素材名仍会保持不变。收到包后应先核对文件标题、
页数和 `SHA256SUMS.json`，再决定课堂使用版本。历史分数、抽取口径和版本材料不得跨版相加。
`materials/ItsDangerous-LICENSE.txt` 保留目标仓库的许可原文。其他授权信息见 包内的 `source/THIRD_PARTY_NOTICES.md`。
