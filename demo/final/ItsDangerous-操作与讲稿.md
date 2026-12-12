# HistoryKG v13 修订版现场操作与五分钟讲稿

**先确认手上的数据。** 只有公开仓库时，按下方 Flask 路线讲完整场。双仓演示另需 ItsDangerous、Blinker 两个冻结包。五分钟为练习时长，按课堂安排调整。

## 公开包现场路线 · Flask

按 [README](../../README.md) 安装，Windows 双击 [Start-Flask.cmd](../../Start-Flask.cmd)。课前先运行一次完成依赖安装。现场可断网，原文在本地，只有打开外部链接需要网络。

| 练习时间 | 操作与讲解 |
| --- | --- |
| 0:00–0:40 | 打开默认文件 `src/flask/testing.py`。问“要确认这次 IPv6 修复是否改到了这个文件，需要什么证据？”说明这是 Flask 公开样本的结构化查询。 |
| 0:40–1:50 | 指向 PR #6096，核对 GitHub 原文的 `merged`、`merge_commit_sha`。展开 Git 变更记录，找到 `05e9c6bd` 和文件路径。前者证明合并，后者证明改动，是否已发布还需要版本证据。 |
| 1:50–2:50 | 选择 `src/flask/globals.py` 和“哪些文件直接导入它？”。指出 6 个导入方，展开 `src/flask/app.py` 的 `from .globals import session`。版本号在文件名旁。跨快照按路径合并，同一文件对可有多份证据。 |
| 2:50–4:00 | 请听众在列表里另选文件和问题。备用例为 `tests/test_cli.py` 的合并记录，应查到 #6095。查不到时说清样本覆盖，不能断言整个仓库没有对应记录。 |
| 4:00–5:00 | 切到修订版 PPT 第 2 页，沿用下文“一胜一平”。明确八题得分来自历史双仓实验，刚才现场展示的是零模型调用的 Flask 查询。 |

下面的一至四节只适用于备有相应数据的双仓工作台。

## 一、演示机启动方式

### 方式 A　已安装依赖的仓库

把两个已解压的冻结包分别放在仓外 `../local/datasets/itsdangerous` 和 `../local/datasets/blinker`，每个目录下应直接看到 `manifest.json`。准备 JDK 21 和专用 Neo4j 5.26。激活虚拟环境，在仓库根目录运行。

```sh
python -m tools.launch_demo --dry-run
python -m tools.launch_demo --port 8517
```

检查预检输出里有两个数据集。缺少 Blinker 时只加载主仓。自动发现失败可用 `--java-home` 与 `--neo4j-home` 指定安装目录。启动器会为中文路径建立英文别名，Windows 上使用目录联接。复用运行中的服务前会检查 Bolt 连接。打开 `http://127.0.0.1:8517`，先用「只查证据（可离线）」检查原文，现场使用生成模式还需独立配置模型与预算。

### 方式 B：从课程压缩包冷启动（解压后无仓库环境备用）

解压课程交付 ZIP 并以解压根目录为当前目录：

1. **首次安装依赖（只在演示机做一次）**：

```bash
python3.11 -m venv .venv
(cd source && ../.venv/bin/python -m pip install -r requirements.txt)
```

Windows PowerShell 下对应执行：

```powershell
py -3.11 -m venv .venv
Push-Location source
try {
  ..\.venv\Scripts\python.exe -m pip install -r requirements.txt
} finally {
  Pop-Location
}
```

2. **启动本地 Neo4j 5.26**（默认 `bolt://127.0.0.1:7687`），并用 `cypher-shell -a bolt://127.0.0.1:7687 "RETURN 1"` 确认连通。

3. **拉起双仓冻结工作台**：

```bash
PYTHONPATH=source .venv/bin/python -m tools.serve_frozen frozen --extra-dataset <blinker冻结目录> --config materials/itsdangerous.example.json --port 8517
```

如仅演示主仓 `ItsDangerous`，省略 `--extra-dataset` 即可：

```bash
PYTHONPATH=source .venv/bin/python -m tools.serve_frozen frozen --config materials/itsdangerous.example.json --port 8517
```

Windows PowerShell 对应两行：

```powershell
$env:PYTHONPATH = 'source'
.\.venv\Scripts\python.exe -m tools.serve_frozen frozen --config materials/itsdangerous.example.json --port 8517
```

---

## 二、五分钟课堂演示

### 0:00–0:40　一个看起来很简单的问题

打开 Blinker 的「交互图谱探查」和「官方关闭审计」，点开 PR #57 正文。

> 作者写下 closes #56，能据此判断问题已经关闭了吗？我们把讨论、平台记录、代码和版本分开存，每一种关系都可以往回查到出处。

### 0:40–2:00　对照两条真实记录

先指向 #57 的文本关系和未合并状态，再打开 #141 对应的官方记录。

> #57 里能确认的是作者的意图。冻结数据没有显示由它关闭 #56 的官方关联，也不能据此断言 #56 从没被其他方式关闭。#141 同时有正文声称和 GitHub 的官方关联。要回答是否合并、是否进入正式版，还要分别看合并记录与版本里的提交历史。

### 2:00–3:10　反过来找依赖

切到 ItsDangerous，打开「文件 AST 与演化」，选 `src/itsdangerous/signer.py`，在「谁导入了它」核对文件路径。面板底部展示的是 PR 状态原文。需要逐行讲解导入时，另行打开同一快照的测试文件。没有该快照时，只展示路径和 [G3 历史记录](../../evaluation/kg-agent-20261205-agg/README.md)。

> 哪些模块直接依赖这个文件？G3 的冻结结果中有三个源码文件和三个测试文件。沿导入关系反向找，可以检查遗漏。这里用的是静态代码结构，无法据此判断所有运行时调用。

### 3:10–4:20　查一道新题

切到「图谱查证问答」，接老师的问题。备用题为“为什么弃用 `__version__`，后续哪个 PR 实施了变更？”先给出找到的讨论，再看合并记录。没有模型通道时直接选择「只查证据（可离线）」，展示原文位置和采集缺口，不把检索结果当作模型回答。若用预录内容，先说明这是回放。

### 4:20–5:00　用一胜一平说明适用范围

切到修订版 PPT 第 2 页。

> 历史八题里，图谱组 24 分，文本组 20.5 分，三胜五平。G3 找导入方时，文本组漏了两个测试文件。G1 查发布变更，两边持平。图谱组少用 22.3% 的 Token，实际费用约 1.58 元，文本组约 1.54 元。分差中有两分来自 G7，旧版查官方记录的入口有差异。新入口还没重测。

追问时再看第 3 页。Stage 3 全部 62 份记录有 593/593 条引文能定位，21 道配对题为 285/285。语义支持另评。旧增量计时只统计 T2 到 T3 的 Neo4j 写入，2.60 秒对完整写入 3.09 秒。抽取 V2 在留出组已解析参考上的条件精确率为 75%，仍有一条未决。

## 三、四档现场救场顺序（写死顺序，临场不慌）

| 档位 | 触发场景 | P4 当场动作 | 耗时与调用 | 口头说明原则 |
| --- | --- | --- | --- | --- |
| **第 1 档** | 正常联网 + Neo4j 正常 | 默认 **「智能图谱查证（默认推荐）」** | 约 8–17 秒 · 3–5 步 | 展示轨迹、五级徽章、Unicode 区间与 2D 子图 |
| **第 2 档** | 模型通道超时/报错/断网 | 原地切到 **「只查证据（可离线）」**，原题重提交 | **~0.85–1.4 秒 · 0 次模型调用** | 说明本模式严格零模型调用，照原文与官方字段读出能确认的部分 |
| **第 3 档** | 本地 Neo4j 或端口异常 | 切 **6 题录制回放**（见下方命令） | 秒级静态回放 · 0 次模型调用 | **必须口头明确声明**：“这是课前录制的真实案例，不是现场查新题” |
| **第 4 档** | 演示机/投影完全故障 | 停在 **证据边界**，切 PPT 第 3 页口述 | — | 只讲冻结证据已核实的内容，绝不用常识替补结论 |

**第 3 档录制回放启动命令**（解压包内或仓库内备用）：

```bash
HISTORYKG_REPLAY_FILE=materials/itsdangerous-replay.json PYTHONPATH=source .venv/bin/streamlit run source/app/main.py --server.address 127.0.0.1 --server.port 8517
```

在仓库根目录直接用 `local/` 回放文件时：

```bash
HISTORYKG_REPLAY_FILE=../local/itsdangerous-replay.json .venv/bin/streamlit run app/main.py --server.address 127.0.0.1 --server.port 8517
```

---

## 四、教室实机课前 3 分钟检查清单

1. 用 `python -m tools.launch_demo --port 8517` 确认 Neo4j（`7687`）和工作台（`8517`）在真实教室电脑和投影下能正常打开、字体无方框乱码。
2. 提前把浏览器标签页停在 `http://127.0.0.1:8517`，先点一次 `交互图谱探查（0 费用）` 验证缓存热身；测试一遍离线模式 `PR #372` 和外仓 Flask URL 拦截。
3. 提醒自己：历史版本 287 项测试通过只代表当时的环境，教室大屏点选和校园网必须在进教室后亲自跑通一遍。
