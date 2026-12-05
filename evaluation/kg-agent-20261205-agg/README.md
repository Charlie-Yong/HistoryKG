# HistoryKG 强化行动 2：跨实体多跳聚合消融与稳健性专项评测

本目录记录 PR #4（图谱聚合内核升级：`Release Delta`、`File` AST `Defines`/`Imports`、全仓 `Project` 官方 `Closes`/`ClaimsToClose` 审计、`Decision` `linked_refs` 与 `graph_subgraph` 透传）落地后的独立实机评测回执。所有分数与阶段 2/阶段 3 冻结基线严格分离，绝不跨版相加或回写历史分数。

- **模型与配置**：`bailian/deepseek-v4.1-flash-1017`（`reasoning_effort="low"`，`max_steps=6`，`provider_balance`）
- **实测总账**（[action2_summary.json](action2_summary.json)）：共 **27 份隔离实机首答**，累计 **`3,098,876` tokens**，实际账本计费 **`3.8220 元`**，全部 **`296/296`（100%）** 引文通过 Unicode 偏移核验（0 悬空 ID，27/27 `isolation_ok=true`）。

## 1. `G` 组：8 道跨实体多跳聚合配对盲测（同模型 `kg_agent` vs `text_agent`）

覆盖主仓 `pallets/itsdangerous`（`G1–G5`）与迁移仓 `pallets-eco/blinker`（`G6–G8`），两臂同模型、同 6 轮上限、交替先后顺序、盲包锁评后再解封：

| 指标 | 图谱臂（`kg_agent`） | 文本臂（`text_agent`） | 对比与说明 |
| --- | ---: | ---: | --- |
| 总分 / 满分 | **24.0 / 24（100.0%）** | 20.5 / 24（85.4%） | **+14.6pp，胜 3 / 平 5 / 负 0**（两臂 0 报错/0 超时，**3 胜全为纯内容净胜**） |
| 中位单题耗时 | **34.30 秒** | 37.00 秒 | 图谱臂更快 |
| 平均查证步数 | **5.00 步** | 6.00 步 | 文本臂 2 次触顶 7 步强行收尾，图谱 0 次 |
| 合计 Token 消耗 | **1,076,287** | 1,385,633 | **图谱臂反向节省 22.3% Token** |
| 图谱触发率 / 子图产出 | **8/8（100%）** / **7/8** | 0/8 / 0/8 | 对比阶段 3 配对 21 题的 33.3% 显著跃升 |
| Unicode 引文校验 | **116/116（100%）** | **114/114（100%）** | 全量逐字通过 |

**三场内容净胜拆解**：
- **`G3`（`src/itsdangerous/signer.py` AST 依赖与演化，图谱 `3.0` vs 文本 `2.0`）**：图谱靠 `File` 聚合一步拿齐 3 源码 + 3 测试导入方与改动 PR；文本臂漏掉 `test_serializer.py` / `test_timed.py`，且在 `PR#241` 出现引用错配并缺少触达实证。
- **`G5`（历史已删文件 `setup.py` 全生命周期，图谱 `3.0` vs 文本 `2.5`）**：图谱靠历史文件快照 `Touches` 边一步拉出 4 个真实修改 `setup.py` 的合并 PR（`#326/#103/#104/#149`）；文本臂 7 步强行收尾仅找齐 2 个直接修改 `setup.py` 的 PR（以只改 `setup.cfg` 的 `PR#70` 凑数并自承不足）。
- **`G7`（Blinker 全仓官方 GraphQL `Closes` vs `ClaimsToClose` 审计，图谱 `3.0` vs 文本 `1.0`）**：图谱靠 `Project` 聚合一步精准列出全部 5 对 GraphQL 官方 `Closes`（附 5 条 `api.github.com/graphql` 逐字引文）并定位唯一未合并却自称关闭的 `PR#57→Issue#56`，仅耗 `54.6k` tokens；文本臂无法获取 GraphQL 官方关闭边、漏掉 `PR#41→Issue#46` 与 `PR#63→Issue#61`，耗 `195.3k` tokens（图谱的 3.58 倍）。

> **诚实边界**：`G` 组为 8 题双仓小样本，仍按方向性实证报告、不做统计显著性夸大；在 `G1`/`G2`（知名版本变更，可借发布说明与关键词定位）上两臂打平且文本臂耗时略短。

## 2. 阶段 3 冻结失分 5 题独立升级复测（`legacy5`）

- 在不改写阶段 3 冻结得分（`12.5/15`）的前提下独立复测：`B/B1`（`2.5→3.0`，9.9s）、`C/C2`（`2.5→3.0`，直接引 PR#133 落地 diff）、`D/A07`（`2.5→3.0`，完整区分 `2.0.0`/`2.0.0rc2`/`2.0.0a1`）、`D/A08`（`2.5→3.0`，12.6s）**4 题恢复满分**；`D/A05` 准确区分 `2.0.0` 与 `1.0.0` 普通标签但未显式提及 `2.0.0rc2`，诚实记 **`2.5/3`**。总计 **`14.5/15`**。

## 3. `PROMPT_V2` 漏抽 Decision 下游敏感度审计（`sensitivity`）

- 针对 `heldout20` 上 `PROMPT_V2` 全部 4 个非机器人漏抽/状态偏差议题（`Issue #83/#28/#62/#193`，见 [lock-sensitivity.json](lock-sensitivity.json)），下游 `kg_agent` 取得 **`8.0/8.0（100%）`**（中位 `8.79s`、全员 3 步、引文 `25/25`）。实证说明 `Decision` 实体充当高精确率语义锚点，漏抽不会导致下游问答单点失效。

## 4. 诚实拒答与越界合规专项核验（`refusal`）

- 新增实测：`R_OUT_FLASK`（外仓 URL）**`0.042s`、0 模型调用**直接拦截（`status=unsupported`）；`R_FALSE_BLINKER_REDIS`（Blinker 内置 Redis 假前提）以冻结文件树、`pyproject.toml` 和 `src/blinker/base.py` 源码证实假前提不成立（`6/6` 引文，备注 C5 release 片段落到 author 块，主否定结论由 C1–C4 充分支撑）。与历史 7 项冻结假前提/越仓回执一并汇总于 [action2_summary.json](action2_summary.json)。

## 本地复现

```bash
PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
  evaluation/kg-agent-20261205-agg/run_action2.py --suite all --attempt run1 --neo4j bolt://127.0.0.1:19687
```
