# HistoryKG 期末现场操作与 5 分钟大白话讲稿（v13）

> **给主讲人 P4 的一句话定心丸**：你不需要背代码。现场只干三件事——**2 页 PPT 讲清痛点与数据（45 秒）→ 切工作台带老师亲手看图与查新题（3 分 45 秒）→ 讲清适用边界并亮出 Q&A 备用页（30 秒）**。

本稿对应已定稿的 **v13** 公开主线，仓库内同时支持 **`pallets/itsdangerous`**（4,067 实体 / 11,674 关系）与 **`pallets-eco/blinker`**（3,396 实体 / 5,958 关系 / 5 条官方 `Closes`）双仓一键联动；课程实名提交件与核验清单保存在仓外 `submission/current/` 目录。

---

## 一、演示机启动方式（两条路，优先用一键启动器）

### 方式 A：仓库内一键启动双仓工作台（演示机首选）

在工作区根目录执行：

```bash
repo/.venv/bin/python repo/tools/launch_demo.py --port 8517
```

如果你已经在 `repo/` 目录下，直接运行：

```bash
.venv/bin/python -m tools.launch_demo --port 8517
```

**这个启动器帮你自动做了什么（老师如果问环境怎么跑起来的，用大白话这么答）**：
1. 自动寻找本机可用的 JDK 21（会主动避开 macOS 的无效占位桩 `/usr/bin/java`）和 Neo4j 5.26。
2. 如果项目放在中文文件夹里（Neo4j 对中文路径敏感），启动器会自动在 `/tmp/historykg-demo` 下建一套纯英文软链接，把数据库安全拉起来。
3. 如果本机 `7687` 端口已经在跑 Neo4j，它会直接复用，不会误杀已有服务；最后一键把 `pallets/itsdangerous` 和 `pallets-eco/blinker` 两个仓库同时挂载到浏览器 `http://127.0.0.1:8517`。
4. 仅排查路径但不真启动时，可加 `--dry-run` 预检。

---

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

## 二、5 分钟课堂实机演示流程（逐段卡点 + 逐字参考词）

> **画面节奏**：前 45 秒只讲 **PPT 第 1 页和第 2 页**（第 3 页是 Q&A 备用页，开场直接跳过），0:45 准时切到 `http://127.0.0.1:8517` 浏览器工作台。

### 0:00–0:45 ｜ 2 页 PPT 极速开场（讲清“做什么 + 为什么信”）

- **第 1 页（约 20 秒）**：
  > “各位老师好，我是第九组 P4，负责方案设计、采集抽取与今天现场演示。普通大模型回答项目历史，经常靠记忆硬编 PR 号；只做文本检索，遇到跨讨论和代码补丁的链条又容易漏项。HistoryKG 把 GitHub 讨论、提交补丁、Python AST 静态结构和官方发布连成 Neo4j 图谱，再用五级证据链和离线零调用兜底把每一句话钉死到原文。”
- **第 2 页（约 25 秒）**：
  > “看右边的 Group G 同模型五路对比：同一批 8 道双仓题、同一个 DeepSeek 模型，纯大模型严格可核验得分是 **0 分**（5/8 题在编造）；单轮文本 3.5/24；单轮图谱 5.0/24；多步文本 Agent 升到 20.5/24；而我们的图谱 Agent 拿到满分 **24.0/24（100%）**，比多步文本高 **+14.6 个百分点**，还反向省了 **22.3% Token**。同时我们诚实报告：Stage 3 的 21 题单线程消融是 **55/57 对 52/57**（胜 2 平 19 负 0，其中只有 D/A12 是内容净胜、F/F2 是文本臂超时），小样本不夸大显著性。第 3 页留给 Q&A，下面我直接切到真实工作台。”

---

### 0:45–1:45 ｜ 零费用图谱浏览器三连看（展示图谱实体、AST 与官方关闭审计）

切到浏览器 `http://127.0.0.1:8517`，顶部仓库默认选中 **`pallets/itsdangerous`**，把工作台模式切到 **「交互图谱探查（0 费用）」**：

1. **第一看：`全图总览`**（约 15 秒）
   > “这一页完全不花模型调用、**0 次调用**，直接连本机 Neo4j 5.26。大家可以看到 ItsDangerous 的 4,067 个实体、11,674 条有向关系，右边按五级证据着了色：蓝色是官方 API、绿色是 Git 实证、紫色是 AST 静态、橙色是文本声称、灰色是 LLM 抽取。”
2. **第二看：`文件 AST 与演化`**（约 20 秒，选 `setup.py`）
   > “哪怕像 `setup.py` 这种后来已经被彻底删除的历史文件，图谱依然保留了它被哪些 PR 改过、最后在哪个 PR 被删除、里面曾定义过哪些静态节点。”
3. **第三看：顶部切到 `pallets-eco/blinker` → `官方关闭审计`**（约 25 秒）
   > “为了证明没对 ItsDangerous 过拟合，我们**零改代码**迁移了第二个仓库 Blinker（3,396 实体、5,958 关系）。大家看这张 2×3 零交叉官方关闭审计图：左边蓝色实线是 GitHub GraphQL 官方确认的 `Closes`（全仓捕获 5 条），右边橙色虚线是 PR 正文里作者自己写的 `ClaimsToClose`。系统直接揪出 **PR #57**：作者正文声称关闭 Issue #56，但官方没有 `Closes` 边且 PR 未合并——这就是文本声称绝不能冒充官方关闭的原因。”

---

### 1:45–3:30 ｜ 现场新题多步查证（`图谱查证问答`，默认 `kg_agent`）

把顶部仓库切回 **`pallets/itsdangerous`**，模式切到 **「图谱查证问答」**，保持默认 **「智能图谱查证（默认推荐）」**：

- **先请老师出题**（优先接老师临时点题；如果老师让先演示，就点/输入备用题）：
  - **备用题 1（推荐）**：`为什么弃用 __version__？后来由哪个 PR 实施？`（实机约 **8.8 秒**、3 步、命中 `PR #371`）
  - **备用题 2**：`src/itsdangerous/signer.py 的 AST 导入依赖有哪些（它导入谁、谁导入它），哪些 PR 改过它？`
- **结果出来后按顺序指给老师看 4 个地方**：
  1. **顶部六项遥测条**：读出模式、总耗时、查证步数、Neo4j 路径数、逐字引文数、本次模型调用次数。
  2. **左侧结论卡片 + 五级证据徽章**：点开一条核心引文，念出 `[官方API]`/`[Git实证]`/`[LLM抽取]` 徽章和 Unicode 区间 `[start, end)`，说明“系统每一句结论都绑定了原文字符区间，不能瞎编”。
  3. **展开「查证轨迹（图谱导航过程）」**：指给老师看模型调用了哪些本地只读工具——「搜图谱目录」「沿 Neo4j 查关系」「精读完整原文」「核验 Git 版本与补丁」。
  4. **右侧 2D 交互关系图**：指出 `Issue → PullRequest → Commit → File → Release` 的连接路径。

---

### 3:30–4:30 ｜ 安全拦截与离线断网兜底（双实证演示）

1. **外仓 URL 越界拦截（约 20 秒）**：
   点击示例按钮 **「越仓拦截」**（或输入 `https://github.com/pallets/flask/pull/5000 这个 PR 改了什么？`）：
   > “如果有人故意拿不在冻结清单里的 Flask PR 来问，系统在进入大模型之前就会识别出仓界不匹配，**0.04 秒、0 次模型调用**直接友好拒答，绝不把别的仓库混进来张冠李戴。”
2. **离线「只查证据（可离线）」兜底（约 40 秒）**：
   把查询模式单选框切到 **「只查证据（可离线）」**，输入或点击 **`PR #372 改了哪些文件？哪个正式版包含？`**（或 `PR #250`）：
   > “万一现场断网或者模型接口欠费超时，我立刻切到‘只查证据（可离线）’。大约 **0.85 到 1.4 秒**返回结果，页面醒目标注 **0 次模型调用**。它不靠大模型总结，直接把 Neo4j 关系链、官方 `merged` 状态、Git 补丁和冻结原文端到端摆出来，由主讲人照着原文读结论。”

---

### 4:30–5:00 ｜ 适用边界总结与四档救场收尾

切回 PPT **第 3 页（Q&A 备用页）**收尾：

> “最后汇报适用边界：HistoryKG 最适合需要跨讨论、官方关闭、提交补丁、AST 结构和正式版的多跳可审计问题；如果只查一个局部函数的静态实现，直接读代码或轻量单轮更快更省。现场如果遇到波动，我们按**四档救场顺序**应对，欢迎各位老师追问，第 3 页已备好五级证据、抽取容错和 10 倍扩展的全部原始数据。”

---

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

1. 用 `repo/.venv/bin/python repo/tools/launch_demo.py --port 8517` 确认 Neo4j（`7687`）和工作台（`8517`）在真实教室电脑和投影下能正常打开、字体无方框乱码。
2. 提前把浏览器标签页停在 `http://127.0.0.1:8517`，先点一次 `交互图谱探查（0 费用）` 验证缓存热身；测试一遍离线模式 `PR #372` 和外仓 Flask URL 拦截。
3. 提醒自己：本机 Headless Chrome 验收（287 passed）只是课前保障，教室大屏点选和校园网必须在进教室后亲自跑通一遍。
