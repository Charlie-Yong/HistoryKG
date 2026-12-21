# 统一原文入口十二题公平对照实验（`equal-access-v1`）

**状态：已完成（2026-12-21）。** 两组（`kg_agent` vs `text_agent`）在完全相同的模型、提示主体、轮数上限、冻结数据与 GraphQL/Git 原文入口下完成 12 道全新零重合题（ItsDangerous 6 题 + Blinker 6 题，共 24 份隔离首答）的独立双盲评分与原文裁定。结构化汇总见 [summary.json](summary.json)。

## 实验配置与公平性预检

- **代码基线**：`56cbe67b2854b49382ca22891ee80c9c3164f22e`（已合入 PR #12 与 PR #13）
- **模型与参数**：`bailian/deepseek-v4.1-flash-1017`（`reasoning_effort="low"`，`max_steps=6`，`timeout_seconds=60`，`max_output_tokens=8192`，`query_mode="cypher_subgraph"`）
- **入口对等验证**：`tools.check_evidence_parity` 验证 Blinker 54 段 GraphQL 原文哈希两边完全一致（`equal: true`）；专项单测 `7 passed`
- **锁题与去重**：[build_lock.py](build_lock.py) 生成 12 题（双仓 6+6，满分 36），与 75 道历史题最大二元 Jaccard 为 **`0.2556`**，锁题 SHA-256 为 `d90dacee98059d3269882afcf6a1ddb1aa7ae01f89cca066ce11d3412399d28d`
- **隔离与预算**：24/24 `status=ok`、0 超时、0 报错、24/24 `isolation_ok=true`（0 缓存命中），合计 `1,386,653` tokens，实际账本费用 **`2.318345 元`**
- **双盲评分一致性**：两份独立盲评（随机 `EA-*` 编号、剥离组别与工具轨迹）逐点（72 点）完全一致 **69/72（95.83%）**，**Cohen's κ = `0.8393`**；3 处分歧（`EA-5cf06367`/`F2 p3`、`EA-95e023ae`/`H1 p2`、`EA-b1c0c9e9`/`H3 p1`）均在盲态下按冻结原文逐字裁定，原始双份评分在仓外完整保留。

## 主结果表（36 分制，24/24 均完成）

| 指标 | 图谱臂（`kg_agent`） | 文本臂（`text_agent`） | 差值 / 说明 |
| --- | ---: | ---: | --- |
| 总分 / 满分 | **34.5 / 36（95.83%）** | 28.5 / 36（79.17%） | **+6.0 分（+16.7 pp）** |
| 胜 / 平 / 负 | **3 / 8 / 1** | 1 / 8 / 3 | 胜全在历史演化 `H1–H3`；负在 `F2` |
| 中位单题耗时 | 16.74 s | **15.12 s** | 文本快 1.61 s（图谱在 `H2` 快 5.0×） |
| 平均查证步数 / 总请求数 | **3.33 步 / 40 次** | 4.08 步 / 49 次 | 图谱少 9 次模型请求 |
| 图谱触发题数 | **8 / 12** | 0 / 12 | `I3/C1/F1/F3` 未调关系工具 |
| 合计 Token 消耗 | **630,219** | 756,434 | **图谱节省 16.7% Token** |
| 实际账本费用（元） | **1.0625** | 1.2558 | **图谱节省 15.4% 费用** |
| Unicode 引文校验 | **87 / 87（100%）** | **74 / 74（100%）** | 0 悬空引用 |
| 超时 / 报错 | 0 / 0 | 0 / 0 | 两组均完成全部 12 题 |

## 分维度拆解（每类 3 题，满分 9 分）

| 维度 | `kg_agent` | `text_agent` | 核心发现与诚实边界 |
| --- | ---: | ---: | --- |
| **导入依赖（`I1–I3`）** | 9.0 / 9 | 9.0 / 9 | 三题全平；`I1` 图谱省 62% Token（30.2k vs 79.8k） |
| **历史演化（`H1–H3`）** | **9.0 / 9** | 2.5 / 9 | **净胜 +6.5 分**，全部 3 胜来自此维度（删文件、重命名、版本区间） |
| **关闭审计（`C1–C3`）** | 9.0 / 9 | 9.0 / 9 | **入口拉平后全部打平**，印证旧版 G7 确受原文入口差异影响 |
| **单点事实（`F1–F3`）** | 7.5 / 9 | **8.0 / 9** | `F2` 图谱漏写创建/更新时间边界（2.0 vs 2.5），说明单点题无优势 |

## 代表性胜局、平局与失分剖析

- **核心获益案例（`H1–H3` 多跳历史演化）**：
  - `H1`（`src/blinker/_saferef.py` 删除提交、父提交与 PR #144）：**3.0 vs 2.0**。文本臂仅在缺口说明中提到 `7e2c85ab` 而未引用 `base.sha` 或 `diff-tree` 原文，扣 1 分。
  - `H2`（`tests/test_symbol.py` 历史重命名）：**3.0 vs 0.0**。图谱臂 **9.5 s / 31.1k tokens** 定位 `tests/test_utilities.py → tests/test_symbol.py`（`R071`）与 PR #144；文本臂 7 步 / 47.3 s / 165.4k tokens 未检出重命名记录。
  - `H3`（Blinker `(1.8.0, 1.9.0]` 修改 `src/blinker/_utilities.py` 的全部已合并 PR）：**3.0 vs 0.5**。图谱臂完整枚举 PR #148 与 #150 并附版本包含与双补丁依据；文本臂遗漏两项 PR 误判为“没有”。
- **持平印证（`C1–C3` & `I1–I3`）**：当两边都能平等查询 GraphQL 官方记录后，关闭审计题三战全平（`9/9` vs `9/9`），直接回应了“旧版 G7 差距是否源自工具入口不均”的质疑——答案是**确实如此，但图谱在历史演化和多跳文件关系上仍具显著净收益**。
- **落后案例（`F2`）**：ItsDangerous PR #428 当前状态题中，`kg_agent` 得 **2.0/3**（遗漏 `created_at` / `updated_at` 时间边界），`text_agent` 得 **2.5/3**（含 `created_at` 缺 `updated_at`）。在简单单点状态题上图谱无准确率增益。

## 诚实边界与复现命令

本批样本为双仓 12 题（每类 3 题），仍属小样本方向性实证，不外推为统计显著的全面胜出；单题计时不含离线建图与前置采集成本。

```sh
python -m tools.check_evidence_parity ../local/datasets --action2
python -m evaluation.equal-access-v1.build_lock
python -m evaluation.equal-access-v1.run_equal_access --attempt run1 --neo4j bolt://127.0.0.1:17687 --timeout 60 --max-steps 6
python -m evaluation.equal-access-v1.summarize_equal_access --attempt run1
```
