"""Generate publication-quality report and defense figures from verified experiment JSONs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
V2_DIR = ROOT / "evaluation/itsdangerous-v2-20261126"
V1_DIR = ROOT / "evaluation/itsdangerous-final-20261121"
S3_DIR = ROOT / "evaluation/kg-agent-20261205"
AGG_DIR = ROOT / "evaluation/kg-agent-20261205-agg"
FIG_DIR = ROOT / "reports/figures"
DEMO_FIG_DIR = ROOT / "demo/final/figures"
FONT_PATH = "/System/Library/Fonts/STHeiti Medium.ttc"


def setup_fonts() -> None:
    if Path(FONT_PATH).exists():
        font_manager.fontManager.addfont(FONT_PATH)
        prop = font_manager.FontProperties(fname=FONT_PATH)
        plt.rcParams["font.sans-serif"] = [
            prop.get_name(), "PingFang SC", "Heiti TC", "DejaVu Sans",
        ]
    else:
        plt.rcParams["font.sans-serif"] = [
            "PingFang SC", "STHeiti", "Arial Unicode MS", "DejaVu Sans",
        ]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "white"
    plt.rcParams["axes.facecolor"] = "#FAFBFD"
    plt.rcParams["axes.edgecolor"] = "#CBD5E1"
    plt.rcParams["axes.linewidth"] = 0.9


def load_data() -> dict:
    return {
        "scaling": json.loads((V2_DIR / "scaling-benchmark.json").read_text(encoding="utf-8")),
        "incremental": json.loads(
            (V2_DIR / "incremental-summary.json").read_text(encoding="utf-8")
        ),
        "extraction": json.loads(
            (V2_DIR / "extraction-v2-summary.json").read_text(encoding="utf-8")
        ),
        "pareto": json.loads((V2_DIR / "qa-pareto-summary.json").read_text(encoding="utf-8")),
        "unseen": json.loads((V2_DIR / "qa-unseen-summary.json").read_text(encoding="utf-8")),
        "blinker": json.loads((V2_DIR / "blinker-generalization.json").read_text(encoding="utf-8")),
        "followup": json.loads(
            (V2_DIR / "same-corpus-followup-20261204.json").read_text(encoding="utf-8")
        ),
        "qa_v1": json.loads((V1_DIR / "qa-summary.json").read_text(encoding="utf-8")),
        "stage3": json.loads((S3_DIR / "stage3_summary.json").read_text(encoding="utf-8")),
        "five_way": json.loads((AGG_DIR / "five_way_summary.json").read_text(encoding="utf-8")),
        "action2": json.loads((AGG_DIR / "action2_summary.json").read_text(encoding="utf-8")),
    }


def _round_card(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fc: str,
    ec: str,
    lw: float = 1.3,
    rounding: float = 0.012,
    zorder: int = 2,
):
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0.0,rounding_size={rounding}",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def _box(ax, x, y, w, h, title, body, fc="#EFF6FF", ec="#2563EB", title_color="#1E3A8A"):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.012,rounding_size=0.018",
        facecolor=fc, edgecolor=ec, linewidth=1.6,
    )
    ax.add_patch(patch)
    ax.text(x + w / 2, y + h - 0.032, title, ha="center", va="top",
            fontsize=10.5, fontweight="bold", color=title_color)
    ax.text(x + w / 2, y + h / 2 - 0.018, body, ha="center", va="center",
            fontsize=8.6, color="#334155", linespacing=1.32)


def _layer_band(
    ax,
    *,
    y: float,
    h: float,
    tag: str,
    title: str,
    sub: str,
    accent: str,
    band_fc: str,
    band_ec: str,
    tag_color: str,
) -> None:
    _round_card(ax, 0.015, y, 0.970, h, fc=band_fc, ec=band_ec, lw=1.4, rounding=0.014, zorder=1)
    _round_card(
        ax, 0.024, y + 0.011, 0.160, h - 0.022,
        fc=accent, ec=accent, lw=1.0, rounding=0.012, zorder=2,
    )
    cx = 0.024 + 0.080
    cy = y + h / 2
    ax.text(cx, cy + h * 0.25, tag, ha="center", va="center",
            fontsize=9.5, fontweight="bold", color=tag_color, zorder=3)
    ax.text(cx, cy - 0.002, title, ha="center", va="center",
            fontsize=11.4, fontweight="bold", color="white", linespacing=1.28, zorder=3)
    ax.text(cx, cy - h * 0.29, sub, ha="center", va="center",
            fontsize=8.2, color=tag_color, zorder=3)


def draw_fig1_architecture(data: dict) -> None:
    sc10 = data["scaling"]["scales"]["10x"]
    inc3 = data["incremental"]["stages"]["T3_delta"]
    bl = data["blinker"]
    b_ents = sum(bl["entity_counts"].values())
    b_rels = sum(bl["relation_counts"].values())
    a2 = data["action2"]
    g_kg = a2["group_G_paired_ablation"]["kg_agent"]
    refusal = next(
        item for item in a2["honest_refusal_matrix"]["live_runs"]
        if item["id"] == "R_OUT_FLASK"
    )

    fig, ax = plt.subplots(figsize=(12.4, 8.2), dpi=250)
    fig.patch.set_facecolor("white")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    ax.text(
        0.5, 0.976,
        "HistoryKG v13 四层可追溯知识图谱问答架构",
        ha="center", va="top", fontsize=16.5, fontweight="bold", color="#0C3930",
    )
    ax.text(
        0.5, 0.940,
        "只读采集与静态分析 → Neo4j 5.26 + FTS5 混合存储 → "
        "5 工具聚合查证内核 → 交互式 2D 工作台",
        ha="center", va="top", fontsize=10.2, color="#475569",
    )

    # Layer 1: Read-only Collection & Static Analysis
    y1, h1 = 0.728, 0.178
    _layer_band(
        ax, y=y1, h=h1, tag="Layer 1", title="只读采集与\n静态分析",
        sub="零执行目标仓代码", accent="#175CD3",
        band_fc="#F4F8FF", band_ec="#93C5FD", tag_color="#DBEAFE",
    )
    l1_cards = [
        (
            0.198, "GitHub 官方元数据",
            "• REST + 只读 GraphQL 分页采集\n"
            "• 权威 Closes / MergedAs / Release\n"
            "• C5 SHA-256 与 LF 文本冻结锚定",
        ),
        (
            0.462, "本地 Git 与 Python AST",
            "• Git bare clone + git-evidence.jsonl\n"
            "• Python ast 静态解析类 / 函数 / 导入\n"
            "• Unicode 偏移绑定（不运行目标代码）",
        ),
        (
            0.726, "双仓零改代码迁移基线",
            f"• ItsDangerous：4,067 实体 / 11,674 关系\n"
            f"• Blinker：{b_ents:,} 实体 / {b_rels:,} 关系\n"
            f"• 捕获 {bl['closes_edges']} 条官方 Closes 与双仓全文池",
        ),
    ]
    for cx, ctitle, cbody in l1_cards:
        _round_card(ax, cx, y1 + 0.011, 0.249, h1 - 0.022,
                    fc="white", ec="#60A5FA", lw=1.2, rounding=0.010, zorder=2)
        ax.text(cx + 0.012, y1 + h1 - 0.024, ctitle, ha="left", va="top",
                fontsize=9.8, fontweight="bold", color="#1E3A8A", zorder=3)
        ax.text(cx + 0.012, y1 + h1 - 0.056, cbody, ha="left", va="top",
                fontsize=8.3, color="#334155", linespacing=1.42, zorder=3)

    # Layer 2: Hybrid Storage & 5-Tier Contract
    y2, h2 = 0.490, 0.212
    _layer_band(
        ax, y=y2, h=h2, tag="Layer 2", title="双索引存储与\n五级契约",
        sub="Contract 1.4.2", accent="#0F766E",
        band_fc="#F0FDFA", band_ec="#5EEAD4", tag_color="#CCFBF1",
    )
    # Top schema strip (wrapped cleanly on 2 lines so nothing overflows)
    _round_card(ax, 0.198, y2 + 0.091, 0.777, 0.110,
                fc="white", ec="#14B8A6", lw=1.2, rounding=0.010, zorder=2)
    ax.text(
        0.210, y2 + 0.191,
        f"Neo4j 5.26 显式图谱（9 类实体 / 14 类有向关系 · apply_delta 增量写入 "
        f"{inc3['delta_ms'] / 1000:.2f}s vs 重建 {inc3['full_rebuild_ms'] / 1000:.2f}s = "
        f"{inc3['speedup_vs_full_rebuild']}×）",
        ha="left", va="top", fontsize=9.4, fontweight="bold", color="#0C3930", zorder=3,
    )
    ax.text(
        0.210, y2 + 0.163,
        "9 实体：Project · Release · Issue · PullRequest · Commit · "
        "File · Function · Developer · Decision",
        ha="left", va="top", fontsize=8.0, color="#0F172A", zorder=3,
    )
    ax.text(
        0.210, y2 + 0.139,
        "14 关系：HasRelease · Closes · ClaimsToClose · MergedAs · Authored · "
        "Merged · Touches\n"
        "              Defines · ReachableIn · MentionsPR · ChangesTo · "
        "Imports · ABOUT · EVIDENCED_BY",
        ha="left", va="top", fontsize=7.95, color="#334155", linespacing=1.32, zorder=3,
    )
    # Bottom 2 cards in Layer 2
    _round_card(ax, 0.198, y2 + 0.010, 0.305, 0.072,
                fc="white", ec="#14B8A6", lw=1.2, rounding=0.010, zorder=2)
    ax.text(0.210, y2 + 0.073, "SQLite FTS5 + 便携 git-evidence.jsonl",
            ha="left", va="top", fontsize=9.1, fontweight="bold", color="#0F766E", zorder=3)
    ax.text(0.210, y2 + 0.047,
            "• 标题/全文 trigram 倒排 + 离线直读\n• 正式版/预发布/补丁回执免 bare clone",
            ha="left", va="top", fontsize=7.85, color="#334155", linespacing=1.30, zorder=3)

    _round_card(ax, 0.515, y2 + 0.010, 0.460, 0.072,
                fc="white", ec="#D97706", lw=1.2, rounding=0.010, zorder=2)
    ax.text(0.527, y2 + 0.073, "五级可信度与语义铁律（严格禁止混用）",
            ha="left", va="top", fontsize=9.1, fontweight="bold", color="#B45309", zorder=3)
    ax.text(0.527, y2 + 0.047,
            "[官方API] > [Git实证] > [AST静态] > [文本声称] > [LLM抽取]\n"
            "ClaimsToClose ≠ Closes ≠ MergedAs ≠ ReachableIn；Defines ≠ 本次改动",
            ha="left", va="top", fontsize=7.85, color="#334155", linespacing=1.30, zorder=3)

    # Layer 3: 5-Tool Graph Aggregation Kernel
    y3, h3 = 0.246, 0.218
    _layer_band(
        ax, y=y3, h=h3, tag="Layer 3", title="5 工具图谱\n聚合查证内核",
        sub="GraphToolbox", accent="#6941C6",
        band_fc="#F9F5FF", band_ec="#C4B5FD", tag_color="#EDE9FE",
    )
    tools = [
        ("search_graph", "搜图谱目录", "FTS5 + 别名召回\n候选实体与线索"),
        ("inspect_graph_entity", "沿 Neo4j 查关系", "Release Delta /\nFile AST / 审计"),
        ("read_source", "精读完整原文", "讨论/源码分页读\n返回 passage_id"),
        ("check_git_evidence", "核验 Git 实证", "正式版 / 预发布\n与逐行补丁 diff"),
        ("list_project_inventory", "盘点项目清单", "版本 / 文件树 /\n全局决策总账"),
    ]
    tw = 0.1474
    tgap = 0.010
    for idx, (t_id, t_cn, t_desc) in enumerate(tools):
        tx = 0.198 + idx * (tw + tgap)
        _round_card(ax, tx, y3 + 0.095, tw, 0.112,
                    fc="white", ec="#8B5CF6", lw=1.2, rounding=0.010, zorder=2)
        _round_card(ax, tx + 0.007, y3 + 0.173, tw - 0.014, 0.026,
                    fc="#EDE9FE", ec="#C4B5FD", lw=0.8, rounding=0.006, zorder=3)
        ax.text(tx + tw / 2, y3 + 0.186, t_id, ha="center", va="center",
                fontsize=7.3 if len(t_id) > 16 else 8.0, fontweight="bold",
                color="#4C1D95", zorder=4)
        ax.text(tx + tw / 2, y3 + 0.153, t_cn, ha="center", va="center",
                fontsize=9.1, fontweight="bold", color="#0F172A", zorder=3)
        ax.text(tx + tw / 2, y3 + 0.118, t_desc, ha="center", va="center",
                fontsize=7.8, color="#475569", linespacing=1.30, zorder=3)

    _round_card(ax, 0.198, y3 + 0.011, 0.777, 0.074,
                fc="white", ec="#6941C6", lw=1.2, rounding=0.010, zorder=2)
    ax.text(0.210, y3 + 0.074, "硬性查证护栏与按需扩展性能",
            ha="left", va="top", fontsize=9.2, fontweight="bold", color="#4C1D95", zorder=3)
    ax.text(
        0.210, y3 + 0.047,
        f"• evidence_pool 逐字偏移绑定：Group G {g_kg['valid_citations']}/"
        f"{g_kg['checked_citations']}（100% 实证，0 悬空 ID），Stage 3 593/593（100%）\n"
        f"• 外仓拦截 {refusal['wall_seconds']:.3f}s / 0 调用直接拒答（unsupported）  ·  "
        f"10× 克隆按需 cypher_subgraph P50 {sc10['cypher_subgraph']['overall_p50_ms'] / 1000:.2f}s "
        f"vs 全量 {sc10['snapshot']['overall_p50_ms'] / 1000:.2f}s（{sc10['speedup_p50']:.2f}×）",
        ha="left", va="top", fontsize=7.95, color="#334155", linespacing=1.34, zorder=3,
    )

    # Layer 4: Interactive 2D Workbench
    y4, h4 = 0.022, 0.194
    _layer_band(
        ax, y=y4, h=h4, tag="Layer 4", title="交互式 2D\n工作台与模式",
        sub="3 档模式 + 0 费用", accent="#0C3930",
        band_fc="#F8FAFC", band_ec="#64748B", tag_color="#A7F3D0",
    )
    _round_card(ax, 0.198, y4 + 0.011, 0.381, h4 - 0.022,
                fc="white", ec="#0F766E", lw=1.2, rounding=0.010, zorder=2)
    ax.text(0.210, y4 + h4 - 0.024, "图谱查证问答（3 档模式一键切换）",
            ha="left", va="top", fontsize=9.8, fontweight="bold", color="#0C3930", zorder=3)
    ax.text(
        0.210, y4 + h4 - 0.056,
        f"• 智能图谱查证（默认多步）：Group G {g_kg['score']:.0f}/{g_kg['maximum']} (100%)\n"
        "• 快速单轮回答：按需 Cypher 子图单轮直答（公共 6 题 3.40s）\n"
        "• 只查证据（可离线）：0 模型调用直读冻结档案（~1.3s 兜底）",
        ha="left", va="top", fontsize=8.15, color="#334155", linespacing=1.42, zorder=3,
    )

    _round_card(ax, 0.594, y4 + 0.011, 0.381, h4 - 0.022,
                fc="white", ec="#D97706", lw=1.2, rounding=0.010, zorder=2)
    ax.text(0.606, y4 + h4 - 0.024, "交互图谱探查（0 费用浏览器 · 双仓切换）",
            ha="left", va="top", fontsize=9.8, fontweight="bold", color="#B45309", zorder=3)
    ax.text(
        0.606, y4 + h4 - 0.056,
        "• 2×3 零交叉官方关闭审计：Closes 蓝实线 vs ClaimsToClose 橙虚线\n"
        "• 2D 力导向关系子图：节点类型筛选 + 查证轨迹回放\n"
        "• 五级证据徽章卡片：点击直达冻结原文高亮偏移片段",
        ha="left", va="top", fontsize=8.15, color="#334155", linespacing=1.42, zorder=3,
    )

    # Vertical inter-layer flow arrows
    arrow_tops = [y1, y2, y3]
    arrow_bottoms = [y2 + h2, y3 + h3, y4 + h4]
    for idx in range(len(arrow_tops)):
        top_y = arrow_tops[idx]
        bot_y = arrow_bottoms[idx]
        for ax_x in (0.35, 0.58, 0.82):
            ax.annotate(
                "",
                xy=(ax_x, bot_y + 0.002),
                xytext=(ax_x, top_y - 0.002),
                arrowprops=dict(arrowstyle="-|>,head_width=0.35,head_length=0.5",
                                lw=1.8, color="#475569"),
                zorder=5,
            )

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    for out_path in (
        FIG_DIR / "fig1_architecture.png",
        DEMO_FIG_DIR / "fig1_architecture.png",
    ):
        fig.savefig(out_path, dpi=250, bbox_inches="tight", pad_inches=0.12)
    plt.close(fig)


def draw_fig_five_way_group_g(data: dict) -> None:
    fw = data["five_way"]
    a2 = data["action2"]
    arms_order = fw["arms_ordered"]
    arms = fw["arms"]
    max_score = fw["max_score"]

    g_ablation = a2["group_G_paired_ablation"]
    win_cnt = len(g_ablation["win"])
    tie_cnt = len(g_ablation["tie"])
    loss_cnt = len(g_ablation["loss"])
    tok_save = g_ablation["token_savings_pct"]

    labels = [
        "① bare_llm\n纯大模型",
        "② single_text\n单轮文本",
        "③ single_kg\n单轮图谱",
        "④ text_agent\n多步文本",
        "⑤ kg_agent\n图谱 Agent",
    ]
    strict_scores = [arms[k]["strict_score"] for k in arms_order]
    strict_pcts = [arms[k]["strict_pct"] for k in arms_order]
    tokens_k = [arms[k]["total_tokens"] / 1000.0 for k in arms_order]
    medians = [arms[k]["median_seconds"] for k in arms_order]
    cny_list = [arms[k]["total_cny"] for k in arms_order]

    colors = ["#CBD5E1", "#94A3B8", "#6941C6", "#D97706", "#0F766E"]
    edge_colors = ["#64748B", "#475569", "#4C1D95", "#92400E", "#0C3930"]

    fig = plt.figure(figsize=(11.4, 5.2), dpi=260)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 2, width_ratios=[1.28, 1.0], wspace=0.28)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])

    # Panel A: Strict Score Progression + bare_llm factual no-cite reference
    x = list(range(len(arms_order)))
    bars = ax1.bar(
        x, strict_scores, width=0.58,
        color=colors, edgecolor=edge_colors, linewidth=1.3, zorder=3,
    )
    bars[-1].set_linewidth(2.1)

    # bare_llm factual_no_cite translucent hatched reference bar
    bare = arms["bare_llm"]
    bare_factual = bare["factual_no_cite_score"]
    ax1.bar(
        [0], [bare_factual], width=0.58,
        facecolor="#FEE2E2", edgecolor="#DC2626",
        hatch="///", linestyle="--", linewidth=1.3, zorder=2,
    )
    ax1.axhline(bare_factual, color="#DC2626", linestyle=":", linewidth=1.1, alpha=0.7, zorder=1)
    ax1.axhline(max_score, color="#0C3930", linestyle="--", linewidth=1.0, alpha=0.45, zorder=1)

    ax1.text(
        0, bare_factual + 0.55,
        f"严格 {bare['strict_score']:.1f}/{max_score}\n"
        f"无引文纯事实 {bare_factual:.1f}/{max_score}\n"
        f"({bare['hallucination_questions']}/8 题编造)",
        ha="center", va="bottom", fontsize=7.8, fontweight="bold", color="#B91C1C",
    )

    for i in range(1, len(arms_order)):
        val = strict_scores[i]
        pct = strict_pcts[i]
        extra = ""
        if arms_order[i] == "single_kg_rag":
            extra = "\nG4 +1.5"
        txt_col = "#0C3930" if i == len(arms_order) - 1 else "#0F172A"
        ax1.text(
            i, val + 0.45,
            f"{val:.1f}/{max_score}\n({pct:.1f}%){extra}",
            ha="center", va="bottom",
            fontsize=8.6 if i == len(arms_order) - 1 else 8.2,
            fontweight="bold" if i >= 3 else "normal",
            color=txt_col,
        )

    # Callout comparing text_agent vs kg_agent (kept clear of 24.0/24 label)
    delta_pp = strict_pcts[4] - strict_pcts[3]
    ax1.annotate(
        f"+{delta_pp:.1f} pp\n(胜 {win_cnt}/平 {tie_cnt}/负 {loss_cnt})",
        xy=(3.70, 23.2), xytext=(2.18, 24.8),
        ha="center", va="center", fontsize=8.4, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.32", fc="#CCFBF1", ec="#0F766E", lw=1.2),
        arrowprops=dict(arrowstyle="-|>,head_width=0.3,head_length=0.5",
                        lw=1.4, color="#0F766E", connectionstyle="arc3,rad=-0.10"),
        zorder=5,
    )

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.4)
    ax1.set_xlim(-0.62, 4.55)
    ax1.set_ylim(0, 29.8)
    ax1.set_yticks([0, 6, 12, 18, 24])
    ax1.set_yticklabels(["0 (0%)", "6 (25%)", "12 (50%)", "18 (75%)", "24 (100%)"], fontsize=8.4)
    ax1.set_ylabel("严格可核验得分（满分 24）", fontsize=9.8, fontweight="bold", color="#0F172A")
    ax1.set_title("A. 严格可核验得分阶梯", fontsize=11.5, fontweight="bold", color="#0F172A", pad=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)

    # Panel B: Token Efficiency & Median Latency
    y_pos = list(range(len(arms_order)))
    ax2.barh(
        y_pos, tokens_k, height=0.56,
        color=colors, edgecolor=edge_colors, linewidth=1.3, zorder=3,
    )
    ax2.invert_yaxis()

    for i in range(len(arms_order)):
        tk = tokens_k[i]
        med = medians[i]
        cny = cny_list[i]
        step_note = ""
        if arms_order[i] == "text_agent":
            step_note = " · 6步"
        elif arms_order[i] == "kg_agent":
            step_note = " · 5步"
        if i == 4:
            # Put kg_agent label inside the wide teal bar so right side stays clear
            ax2.text(
                tk * 0.50, i,
                f"{tk:,.1f}k ({med:.2f}s{step_note} · ¥{cny:.2f})",
                ha="center", va="center",
                fontsize=8.2, fontweight="bold", color="white", zorder=4,
            )
        else:
            ax2.text(
                tk + 28, i,
                f"{tk:,.1f}k\n({med:.2f}s{step_note} · ¥{cny:.2f})",
                ha="left", va="center",
                fontsize=8.0 if i == 3 else 7.9,
                fontweight="bold" if i == 3 else "normal",
                color="#1E293B",
            )

    saved_k = tokens_k[3] - tokens_k[4]
    ax2.annotate(
        f"Token -{tok_save:.1f}% (-{saved_k:.1f}k)\n中位耗时 37.00s → 34.30s",
        xy=(tokens_k[4] + 15, 4.0), xytext=(1560, 4.0),
        ha="center", va="center", fontsize=8.3, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.35", fc="#ECFDF5", ec="#0F766E", lw=1.2),
        arrowprops=dict(arrowstyle="-|>,head_width=0.3,head_length=0.5",
                        lw=1.4, color="#0F766E"),
        zorder=5,
    )

    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(
        ["① bare_llm", "② single_text", "③ single_kg", "④ text_agent", "⑤ kg_agent"],
        fontsize=8.6,
    )
    ax2.set_xlim(0, 2060)
    ax2.set_xlabel(
        "8 题合计 Token 消耗（k tokens）",
        fontsize=9.8, fontweight="bold", color="#0F172A",
    )
    ax2.set_title("B. 合计 Token 效率与延迟对照", fontsize=11.5, fontweight="bold",
                  color="#0F172A", pad=8)
    ax2.grid(axis="x", linestyle="--", alpha=0.4, zorder=0)

    fig.suptitle(
        f"Group G 同模型五路对照（8 题双仓 · {fw['model']}）",
        fontsize=13.8, fontweight="bold", color="#0C3930", y=0.985,
    )
    fig.text(
        0.5, 0.922,
        "ItsDangerous (G1–G5) + Blinker (G6–G8) · 满分 24 · "
        "逐字引文校验：② 30/30 · ③ 405/405 · ④ 114/114 · ⑤ 116/116 (100%)",
        ha="center", va="top", fontsize=8.8, color="#475569",
    )

    DEMO_FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.82, bottom=0.14)
    fig.savefig(
        DEMO_FIG_DIR / "fig_five_way_group_g.png",
        dpi=260, bbox_inches="tight", pad_inches=0.14,
    )
    plt.close(fig)


def draw_fig2_schema_and_evidence(data: dict) -> None:
    blinker = data["blinker"]
    b_ents = sum(blinker["entity_counts"].values())
    b_rels = sum(blinker["relation_counts"].values())
    b_closes = blinker["closes_edges"]

    fig = plt.figure(figsize=(14.4, 7.6), dpi=250)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 2, width_ratios=[1.22, 1.0], wspace=0.06)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])

    # Left: Exact 9 entity types & 14 directed relations (Contract 1.4.2)
    ax1.set_xlim(0, 1)
    ax1.set_ylim(0, 1)
    ax1.axis("off")
    ax1.set_title(
        "A. Schema 契约（9 类实体 · 14 类有向关系 · 按五级证据着色）",
        fontsize=11.8, fontweight="bold", color="#0C3930", pad=8,
    )

    # Exact 9 ENTITY_TYPES + dashed SourceDocument container for EVIDENCED_BY
    node_specs = {
        "Developer": (0.14, 0.86, 0.19, 0.095, "#EEF2FF", "#175CD3", "开发者"),
        "PullRequest": (0.48, 0.86, 0.21, 0.095, "#EFF6FF", "#175CD3", "PR 请求"),
        "Issue": (0.83, 0.86, 0.19, 0.095, "#FFF7ED", "#D97706", "议题"),
        "Project": (0.14, 0.60, 0.19, 0.095, "#F1F5F9", "#475569", "项目"),
        "Release": (0.48, 0.60, 0.20, 0.095, "#EFF6FF", "#175CD3", "发布版本"),
        "Commit": (0.83, 0.60, 0.19, 0.095, "#ECFDF5", "#0F766E", "提交"),
        "Decision": (0.155, 0.31, 0.20, 0.095, "#F8FAFC", "#64748B", "决策记录"),
        "File": (0.54, 0.31, 0.19, 0.095, "#ECFDF5", "#0F766E", "源码文件"),
        "Function": (0.84, 0.31, 0.19, 0.095, "#F5F3FF", "#6941C6", "函数/方法"),
    }
    for name, (cx, cy, w, h, fc, ec, sub) in node_specs.items():
        _round_card(
            ax1, cx - w / 2, cy - h / 2, w, h,
            fc=fc, ec=ec, lw=1.6, rounding=0.014, zorder=3,
        )
        ax1.text(
            cx, cy + 0.013, name, ha="center", va="center",
            fontsize=9.4, fontweight="bold", color="#0F172A", zorder=4,
        )
        ax1.text(
            cx, cy - 0.022, sub, ha="center", va="center",
            fontsize=7.6, color="#475569", zorder=4,
        )

    # SourceDocument container (dashed, explicitly marked outside 9 ENTITY_TYPES)
    sd_x, sd_y, sd_w, sd_h = 0.040, 0.055, 0.230, 0.095
    sd_patch = FancyBboxPatch(
        (sd_x, sd_y), sd_w, sd_h,
        boxstyle="round,pad=0.0,rounding_size=0.012",
        facecolor="#F8FAFC", edgecolor="#64748B",
        linewidth=1.3, linestyle="--", zorder=3,
    )
    ax1.add_patch(sd_patch)
    ax1.text(
        sd_x + sd_w / 2, sd_y + sd_h * 0.64, "SourceDocument",
        ha="center", va="center", fontsize=8.8, fontweight="bold", color="#334155", zorder=4,
    )
    ax1.text(
        sd_x + sd_w / 2, sd_y + sd_h * 0.28, "冻结原文容器（非 9 类实体）",
        ha="center", va="center", fontsize=7.2, color="#64748B", zorder=4,
    )

    c_api, c_git, c_ast, c_txt, c_llm = (
        "#175CD3", "#0F766E", "#6941C6", "#D97706", "#64748B"
    )

    def _arrow(x1, y1, x2, y2, lbl, col, ls="-", rad=0.0, lx=None, ly=None):
        ax1.annotate(
            "", xy=(x2, y2), xytext=(x1, y1),
            arrowprops=dict(
                arrowstyle="-|>,head_width=0.28,head_length=0.45",
                lw=1.55, color=col, linestyle=ls,
                connectionstyle=f"arc3,rad={rad}",
            ),
            zorder=2,
        )
        if lbl:
            tx = (x1 + x2) / 2 if lx is None else lx
            ty = (y1 + y2) / 2 if ly is None else ly
            ax1.text(
                tx, ty, lbl, ha="center", va="center",
                fontsize=7.3, fontweight="bold", color=col,
                bbox=dict(boxstyle="round,pad=0.14", fc="white", ec=col, lw=0.6, alpha=0.95),
                zorder=5,
            )

    _arrow(0.238, 0.875, 0.372, 0.875, "Authored / Merged", c_api,
           rad=-0.10, lx=0.305, ly=0.935)
    _arrow(0.588, 0.880, 0.732, 0.880, "Closes (官方API)", c_api,
           rad=-0.16, lx=0.660, ly=0.950)
    _arrow(0.588, 0.840, 0.732, 0.840, "ClaimsToClose", c_txt,
           ls="--", rad=0.16, lx=0.660, ly=0.775)
    _arrow(0.560, 0.812, 0.775, 0.650, "MergedAs", c_api,
           rad=-0.10, lx=0.695, ly=0.728)
    _arrow(0.238, 0.600, 0.377, 0.600, "HasRelease", c_api, lx=0.308, ly=0.635)
    _arrow(0.480, 0.650, 0.480, 0.810, "MentionsPR", c_txt,
           ls="--", lx=0.435, ly=0.730)
    _arrow(0.732, 0.600, 0.583, 0.600, "ReachableIn", c_git, lx=0.658, ly=0.635)
    _arrow(0.795, 0.550, 0.595, 0.360, "Touches", c_git,
           rad=-0.08, lx=0.720, ly=0.455)
    _arrow(0.638, 0.310, 0.742, 0.310, "Defines", c_ast, lx=0.690, ly=0.352)
    _arrow(0.505, 0.260, 0.575, 0.260, "ChangesTo", c_git,
           rad=1.15, lx=0.540, ly=0.155)
    _arrow(0.505, 0.360, 0.575, 0.360, "Imports", c_ast,
           rad=-1.05, lx=0.540, ly=0.460)
    _arrow(0.148, 0.360, 0.140, 0.550, "ABOUT", c_llm, ls=":", lx=0.098, ly=0.455)
    _arrow(0.220, 0.360, 0.435, 0.812, "", c_llm, ls=":", rad=-0.12)
    _arrow(0.260, 0.310, 0.442, 0.310, "", c_llm, ls=":")
    ax1.text(
        0.340, 0.412, "ABOUT → Project / Issue /\nPullRequest / File",
        ha="center", va="center", fontsize=6.9, fontweight="bold", color=c_llm,
        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec=c_llm, lw=0.6, alpha=0.95),
        zorder=5,
    )
    _arrow(0.155, 0.260, 0.155, 0.153, "EVIDENCED_BY", c_llm,
           ls=":", lx=0.245, ly=0.205)

    # Bottom 14-relation completeness footer (clearly separated from SourceDocument)
    _round_card(ax1, 0.305, 0.035, 0.670, 0.095, fc="#F8FAFC", ec="#CBD5E1", lw=1.0, rounding=0.01)
    ax1.text(
        0.640, 0.082,
        "14 类有向关系全集（Contract 1.4.2）\n"
        "HasRelease · Closes · ClaimsToClose · MergedAs · Authored · Merged · Touches\n"
        "Defines · ReachableIn · MentionsPR · ChangesTo · Imports · ABOUT · EVIDENCED_BY",
        ha="center", va="center", fontsize=6.7, color="#334155", linespacing=1.34, zorder=4,
    )

    # Right: 5-tier evidence levels + Dual-repo counts + Concrete chain contrast
    ax2.set_xlim(0, 1)
    ax2.set_ylim(0, 1)
    ax2.axis("off")
    ax2.set_title(
        "B. 五级证据强度分层、双仓规模与实证链对照",
        fontsize=11.8, fontweight="bold", color="#0C3930", pad=8,
    )

    tiers = [
        ("[1] 官方API", "Closes · MergedAs · HasRelease · Authored · Merged",
         "#EFF6FF", "#175CD3", 0.89),
        ("[2] Git实证", "Touches · ReachableIn · ChangesTo（commit / tag 可达）",
         "#ECFDF5", "#0F766E", 0.805),
        ("[3] AST静态", "Defines · Imports（Python ast 静态解析，零代码执行）",
         "#F5F3FF", "#6941C6", 0.720),
        ("[4] 文本声称", "ClaimsToClose · MentionsPR（正则线索，须核验合并）",
         "#FFF7ED", "#D97706", 0.635),
        ("[5] LLM抽取", "ABOUT · EVIDENCED_BY（Unicode 偏移锚定，导航捷径）",
         "#F8FAFC", "#64748B", 0.550),
    ]
    for tag, desc, fc, ec, ty in tiers:
        _round_card(ax2, 0.02, ty, 0.96, 0.070, fc=fc, ec=ec, lw=1.2, rounding=0.01, zorder=2)
        ax2.text(0.04, ty + 0.035, tag, ha="left", va="center",
                 fontsize=8.6, fontweight="bold", color=ec, zorder=3)
        ax2.text(0.24, ty + 0.035, desc, ha="left", va="center",
                 fontsize=7.75, color="#1E293B", zorder=3)

    _round_card(ax2, 0.02, 0.415, 0.96, 0.112,
                fc="#F0FDFA", ec="#0F766E", lw=1.2, rounding=0.01, zorder=2)
    ax2.text(0.04, 0.508, "双仓冻结基线（互不混算 · 零代码迁移）",
             ha="left", va="top", fontsize=9.0, fontweight="bold", color="#0C3930", zorder=3)
    ax2.text(
        0.04, 0.470,
        f"• pallets/itsdangerous：4,067 实体 / 11,674 关系（ClaimsToClose=32, Closes=0）\n"
        f"• pallets-eco/blinker：{b_ents:,} 实体 / {b_rels:,} 关系"
        f"（Closes={b_closes} 官方确认, ClaimsToClose=5）",
        ha="left", va="top", fontsize=7.85, color="#1E293B", linespacing=1.42, zorder=3,
    )

    _round_card(ax2, 0.02, 0.145, 0.96, 0.250,
                fc="#FFFFFF", ec="#334155", lw=1.2, rounding=0.01, zorder=2)
    ax2.text(0.04, 0.376, "双仓真实多跳证据链对照（拒绝仅凭文本臆断）",
             ha="left", va="top", fontsize=9.0, fontweight="bold", color="#0F172A", zorder=3)
    ax2.text(
        0.04, 0.338,
        "① ItsDangerous（simplejson 移除链）：\n"
        "   Decision -[ABOUT]-> Issue #146 <-[ClaimsToClose]- PR #152 (已合并)\n"
        "   PR #152 -[MergedAs]-> Commit(981ade6e) -[Touches]-> _json.py\n"
        "   Commit(981ade6e) -[ReachableIn]-> Release(2.0.0)\n"
        "② Blinker（官方 vs 文本对比链）：\n"
        "   PR #141 (merged=True) -[Closes + ClaimsToClose]-> Issue #128\n"
        "   PR #57 (merged=False) -[ClaimsToClose]-> Issue #56（无 Closes 边！）",
        ha="left", va="top", fontsize=7.65, color="#334155", linespacing=1.36, zorder=3,
    )

    _round_card(ax2, 0.02, 0.032, 0.96, 0.092,
                fc="#FEF2F2", ec="#DC2626", lw=1.3, rounding=0.01, zorder=2)
    ax2.text(
        0.50, 0.078,
        "语义铁律：ClaimsToClose ≠ Closes ≠ MergedAs ≠ ReachableIn\n"
        "Defines（静态 AST 定义）≠ 当前 PR 逐行改动（须用 Touches + Git 补丁核验）",
        ha="center", va="center", fontsize=8.0, fontweight="bold", color="#991B1B",
        linespacing=1.38, zorder=3,
    )

    fig.suptitle(
        "HistoryKG 知识图谱 Schema 契约（1.4.2）、五级证据分层与双仓证据链",
        fontsize=14.2, fontweight="bold", color="#0C3930", y=0.985,
    )
    fig.subplots_adjust(left=0.02, right=0.98, top=0.89, bottom=0.03)
    fig.savefig(
        FIG_DIR / "fig2_schema_and_evidence_chain.png",
        dpi=250, bbox_inches="tight", pad_inches=0.14,
    )
    plt.close(fig)


def draw_fig3_extraction(data: dict) -> None:
    ext = data["extraction"]
    o1, o2 = ext["orig30"]["v1"], ext["orig30"]["v2"]
    h1, h2 = ext["heldout20"]["v1"], ext["heldout20"]["v2"]
    o_sh1 = ext["orig30"]["coverage_audit"]["shared_success"]["v1"]
    o_sh2 = ext["orig30"]["coverage_audit"]["shared_success"]["v2"]
    sens = data["action2"]["decision_fn_sensitivity"]

    def cond(arm: dict) -> list[float]:
        tp, fp, fn = arm["tp"], arm["fp"], arm["fn"]
        p = tp / (tp + fp)
        r = tp / (tp + fn)
        f1 = 2 * tp / (2 * tp + fp + fn)
        rat = arm["rationale_covered"] / arm["rationale_eligible"]
        return [p * 100, r * 100, f1 * 100, rat * 100]

    o1_vals = [
        o1["precision"] * 100, o1["recall"] * 100, o1["f1"] * 100, o1["rationale_coverage"] * 100,
    ]
    o2_vals = [
        o2["precision"] * 100, o2["recall"] * 100, o2["f1"] * 100, o2["rationale_coverage"] * 100,
    ]
    h1_vals = cond(h1)
    h2_vals = cond(h2)

    fig = plt.figure(figsize=(15.4, 5.8), dpi=250)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.15, 1.05], wspace=0.24)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])
    ax3 = fig.add_subplot(grid[0, 2])

    labels = ["Precision", "Recall", "F1", "Rationale"]
    x = list(range(len(labels)))
    w = 0.34

    # Panel A: orig30 PROMPT_V1 -> V2
    b1 = ax1.bar([i - w / 2 for i in x], o1_vals, w, label="PROMPT_V1",
                 color="#94A3B8", edgecolor="#475569", lw=1.0, zorder=3)
    b2 = ax1.bar([i + w / 2 for i in x], o2_vals, w, label="PROMPT_V2",
                 color="#175CD3", edgecolor="#1E3A8A", lw=1.1, zorder=3)
    for bar in b1:
        v = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, v + 1.4, f"{v:.1f}%",
                 ha="center", va="bottom", fontsize=7.8, color="#475569")
    for bar in b2:
        v = bar.get_height()
        ax1.text(bar.get_x() + bar.get_width() / 2, v + 1.4, f"{v:.1f}%",
                 ha="center", va="bottom", fontsize=8.1, fontweight="bold", color="#1E3A8A")

    ax1.text(
        0.5, 0.96,
        f"bot_bump: 8 → 0  |  总 FP: 15 → 5\n"
        f"共成功 26 单元: P {o_sh1['precision']*100:.1f}%→{o_sh2['precision']*100:.1f}% · "
        f"R {o_sh1['recall']*100:.1f}%→{o_sh2['recall']*100:.1f}%",
        transform=ax1.transAxes, ha="center", va="top",
        fontsize=7.6, color="#0C3930", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.30", fc="#EFF6FF", ec="#93C5FD", lw=1.0),
    )
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=9.0)
    ax1.set_ylim(0, 96)
    ax1.set_ylabel("百分比 (%)", fontsize=9.5, fontweight="bold")
    ax1.set_title("A. orig30 抽取跃迁（30 单元 / 18 参考）",
                  fontsize=10.8, fontweight="bold", color="#0F172A", pad=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax1.legend(loc="upper right", bbox_to_anchor=(1.0, 0.78), fontsize=8.0, frameon=True)

    # Panel B: heldout20 conditional metrics + prominent footnote
    b3 = ax2.bar([i - w / 2 for i in x], h1_vals, w, label="PROMPT_V1*",
                 color="#CBD5E1", edgecolor="#64748B", hatch="//", lw=1.0, zorder=3)
    b4 = ax2.bar([i + w / 2 for i in x], h2_vals, w, label="PROMPT_V2*",
                 color="#0F766E", edgecolor="#0C3930", hatch="//", lw=1.1, zorder=3)
    for bar in b3:
        v = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, v + 1.4, f"{v:.1f}%",
                 ha="center", va="bottom", fontsize=7.8, color="#475569")
    for bar in b4:
        v = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, v + 1.4, f"{v:.1f}%",
                 ha="center", va="bottom", fontsize=8.1, fontweight="bold", color="#0C3930")

    ax2.text(
        0.5, 0.96,
        "bot_bump: 6 → 0  |  总 FP: 8 → 3  |  覆盖 18/20 → 20/20\n"
        "*仅限 14 条已解析参考，因 1 条未决参考总体 recall=null",
        transform=ax2.transAxes, ha="center", va="top",
        fontsize=7.5, color="#991B1B", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.30", fc="#FEF2F2", ec="#FCA5A5", lw=1.0),
    )
    ax2.set_xticks(x)
    ax2.set_xticklabels(["Precision*", "Recall*", "F1*", "Rationale*"], fontsize=9.0)
    ax2.set_ylim(0, 102)
    ax2.set_ylabel("条件百分比* (%)", fontsize=9.5, fontweight="bold")
    ax2.set_title("B. heldout20 条件评估（20 单元 / 14+1 参考）",
                  fontsize=10.8, fontweight="bold", color="#0F172A", pad=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax2.legend(loc="upper right", bbox_to_anchor=(1.0, 0.78), fontsize=8.0, frameon=True)

    # Panel C: 8/8 (100%) Downstream FN Sensitivity (lock-sensitivity.json)
    fn_rows = sens["per_question"]
    issue_labels = [
        "FN1: Issue #83\n(状态偏差)",
        "FN2: Issue #28\n(v1/v2 漏抽)",
        "FN3: Issue #62\n(v1/v2 漏抽)",
        "FN4: Issue #193\n(v1/v2 漏抽)",
    ]
    y_pos = list(range(len(fn_rows)))
    scores = [row["score"] for row in fn_rows]
    ax3.barh(
        y_pos, scores, height=0.52,
        color="#0F766E", edgecolor="#0C3930", lw=1.2, zorder=3,
    )
    ax3.set_ylim(4.45, -0.55)
    for i, row in enumerate(fn_rows):
        ax3.text(
            0.12, i,
            f"2.0/2.0 (100%) · {row['wall_seconds']:.2f}s · {row['steps']}步 · "
            f"{row['valid_citations']}/{row['checked_citations']} 引文",
            ha="left", va="center", fontsize=7.8, fontweight="bold", color="white", zorder=4,
        )
    ax3.set_yticks(y_pos)
    ax3.set_yticklabels(issue_labels, fontsize=8.4, fontweight="bold", color="#0F172A")
    ax3.set_xlim(0, 2.25)
    ax3.set_xticks([0, 1, 2])
    ax3.set_xticklabels(["0", "1.0", "2.0 (满分)"], fontsize=8.5)
    ax3.set_xlabel("下游 kg_agent 查证得分（每题满分 2.0）", fontsize=9.3, fontweight="bold")
    ax3.set_title("C. 下游 FN 敏感性审计（8.0 / 8.0 = 100%）",
                  fontsize=10.8, fontweight="bold", color="#0C3930", pad=8)
    ax3.grid(axis="x", linestyle="--", alpha=0.4, zorder=0)
    ax3.text(
        0.5, 0.03,
        f"总分 {sens['score']:.1f}/{sens['maximum']} (100%) · 中位 {sens['median_s']:.2f}s · "
        f"全员 3 步 · 25/25 逐字引文\nDecision 为高精确率导航捷径，非单点故障",
        transform=ax3.transAxes, ha="center", va="bottom",
        fontsize=7.55, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.28", fc="#ECFDF5", ec="#0F766E", lw=1.0),
    )

    fig.suptitle(
        "Decision 抽取演化（PROMPT_V1 → V2）与下游漏抽鲁棒性实证",
        fontsize=13.8, fontweight="bold", color="#0C3930", y=0.99,
    )
    fig.subplots_adjust(left=0.055, right=0.985, top=0.84, bottom=0.14)
    fig.savefig(FIG_DIR / "fig3_extraction_v2.png", dpi=250, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def draw_fig4_qa_pareto_and_unseen(data: dict) -> None:
    pareto = data["pareto"]
    unseen = data["unseen"]
    followup = data["followup"]

    fig = plt.figure(figsize=(15.6, 5.7), dpi=250)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 3, width_ratios=[1.18, 1.25, 0.72], wspace=0.25)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])
    ax3 = fig.add_subplot(grid[0, 2])

    # Panel A: Pareto Frontier (common 6 questions, max 17)
    fb = pareto["frozen_baselines"]
    vp = pareto["v2_pareto_arms"]
    e_valid = pareto["codex_e_audit"]["valid_prose_4"]
    e_all = pareto["codex_e_audit"]["all_6"]

    def _pct(arm: dict) -> float:
        return arm["score"] / arm["max"] * 100

    points = [
        ("O 纯大模型\n2.0/17", fb["O"]["median_seconds"], _pct(fb["O"]),
         "#94A3B8", "o", (10, -2), "left"),
        ("A_v1 纯文本\n9.5/17", fb["A"]["median_seconds"], _pct(fb["A"]),
         "#64748B", "s", (10, -6), "left"),
        ("B_v1 深度思考\n14.0/17", fb["B"]["median_seconds"], _pct(fb["B"]),
         "#175CD3", "o", (8, -22), "left"),
        ("C 双检索\n14.0/17", fb["C"]["median_seconds"], _pct(fb["C"]),
         "#6941C6", "^", (-10, 12), "right"),
        ("D 双证据极重\n17.0/17", fb["D"]["median_seconds"], _pct(fb["D"]),
         "#4338CA", "D", (-10, 12), "right"),
        ("Codex E (全部6题)\n10.5/17", fb["E"]["median_seconds"], _pct(e_all),
         "#D97706", "X", (-12, -18), "right"),
        ("Codex E (有效4题)\n10.5/11", e_valid["median_seconds"], _pct(e_valid),
         "#B45309", "P", (-14, -14), "right"),
        ("B_v2_fast_low\n17.0/17", vp["B_v2_fast_low"]["median_seconds"],
         _pct(vp["B_v2_fast_low"]), "#0F766E", "s", (10, 12), "left"),
        ("B_v2_fast_nothink\n17.0/17", vp["B_v2_fast_nothink"]["median_seconds"],
         _pct(vp["B_v2_fast_nothink"]), "#0C3930", "*", (-6, 14), "center"),
    ]
    ax1.plot(
        [fb["E"]["median_seconds"], e_valid["median_seconds"]],
        [_pct(e_all), _pct(e_valid)],
        linestyle=":", color="#D97706", linewidth=1.4, zorder=3,
    )
    for name, lat, acc, col, marker, offset, ha_align in points:
        sz = 230 if marker == "*" else 82
        lat_str = f"{lat:.2f}s" if lat < 10 else f"{lat:.1f}s"
        ax1.scatter(
            [lat], [acc], color=col, marker=marker, s=sz,
            zorder=5, edgecolors="white", linewidth=0.9,
        )
        is_best = "B_v2_fast_nothink" in name
        ax1.annotate(
            f"{name} ({lat_str})",
            xy=(lat, acc), xytext=offset, textcoords="offset points", ha=ha_align,
            fontsize=7.25, fontweight="bold" if "B_v2_fast" in name else "normal",
            color="#0C3930" if is_best else "#1E293B",
            arrowprops=dict(arrowstyle="-", lw=0.7, color="#94A3B8"),
            zorder=6,
        )

    p_x = [
        vp["B_v2_fast_nothink"]["median_seconds"],
        vp["B_v2_fast_low"]["median_seconds"],
        fb["D"]["median_seconds"],
    ]
    ax1.plot(
        p_x, [100.0, 100.0, 100.0], linestyle="--", color="#0F766E",
        linewidth=1.5, alpha=0.8, label="100% 准确率 Pareto 最优线", zorder=4,
    )
    ax1.set_xscale("log")
    ax1.set_xlim(1.5, 480)
    ax1.set_ylim(0, 124)
    ax1.set_xlabel("单题中位延迟（秒，对数坐标）", fontsize=9.5, fontweight="bold")
    ax1.set_ylabel("公共 6 题准确率（满分 17）", fontsize=9.5, fontweight="bold")
    ax1.set_title("A. 公共 6 题延迟-准确率 Pareto 前沿", fontsize=10.8, fontweight="bold", pad=8)
    ax1.grid(True, which="both", linestyle="--", alpha=0.35)
    ax1.legend(loc="lower right", fontsize=8.0, frameon=True)

    # Panel B: Sealed Unseen 8Q (U1-U8, max 22)
    u_arms = unseen["results"]
    qids = [r["id"] for r in u_arms["B_v2_fast"]["per_question"]]
    x = list(range(len(qids)))
    w = 0.26
    arm_specs = [
        ("A_v2", "A_v2 纯文本", "#94A3B8"),
        ("B_v2_fast", "B_v2_fast 图谱快问", "#175CD3"),
        ("B_v2_deep", "B_v2_deep 图谱深思", "#0F766E"),
    ]
    for idx, (arm_key, lbl, col) in enumerate(arm_specs):
        arm = u_arms[arm_key]
        pcts = [r["score"] / r["max"] * 100 for r in arm["per_question"]]
        if arm_key == "B_v2_fast":
            uncached_s = arm["median_seconds_without_answer_cache"]
            legend = (
                f"{lbl} ({arm['score']:.0f}/{arm['max']} · "
                f"混合 {arm['median_seconds']:.2f}s / 未缓存6题 {uncached_s:.2f}s)"
            )
        else:
            legend = f"{lbl} ({arm['score']:.1f}/{arm['max']} · {arm['median_seconds']:.2f}s)"
        ax2.bar([i + (idx - 1) * w for i in x], pcts, w, label=legend, color=col, zorder=3)

    ax2.set_xticks(x)
    ax2.set_xticklabels([
        "U1\n决策理由", "U2\n拒收边界", "U3\nPR改动", "U4\nPR改动2",
        "U5\n发布日", "U6\n标签归属", "U7\n源码顺序", "U8\n假前提",
    ], fontsize=7.9)
    ax2.set_ylim(0, 144)
    ax2.set_ylabel("单题得分率（%）", fontsize=9.5, fontweight="bold")
    ax2.set_title("B. 未见 8 题 U1–U8（满分 22）", fontsize=10.8, fontweight="bold", pad=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax2.legend(loc="upper right", fontsize=7.3, frameon=True)

    # Panel C: Same-corpus 5Q (max 13)
    f_arms = followup["arms"]
    f_keys = ["A", "B", "Codex"]
    f_names = ["A\n纯文本", "B\n图谱快问", "Codex CLI\n(gpt-6.2-sol)"]
    f_scores = [f_arms[k]["points"] for k in f_keys]
    f_meds = [f_arms[k]["median_seconds"] for k in f_keys]
    f_cols = ["#94A3B8", "#175CD3", "#D97706"]
    f_max = followup["max_points"]
    bars = ax3.bar(
        range(3), [s / f_max * 100 for s in f_scores], width=0.54,
        color=f_cols, edgecolor=["#475569", "#1E3A8A", "#92400E"], lw=1.1, zorder=3,
    )
    for idx, bar in enumerate(bars):
        pct = bar.get_height()
        ax3.text(
            bar.get_x() + bar.get_width() / 2, pct + 2.5,
            f"{f_scores[idx]}/{f_max}\n({pct:.1f}%)\n{f_meds[idx]:.2f}s",
            ha="center", va="bottom", fontsize=7.9, fontweight="bold", color="#0F172A",
        )
    ax3.set_xticks(range(3))
    ax3.set_xticklabels(f_names, fontsize=8.3)
    ax3.set_ylim(0, 128)
    ax3.set_ylabel("总分率（满分 13）", fontsize=9.5, fontweight="bold")
    ax3.set_title("C. 同资料 5 题对照", fontsize=10.8, fontweight="bold", pad=8)
    ax3.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)

    fig.suptitle(
        "问答延迟-准确率 Pareto 前沿、未见 8 题（U1–U8）与同资料 5 题对照",
        fontsize=13.8, fontweight="bold", color="#0C3930", y=0.99,
    )
    fig.subplots_adjust(left=0.055, right=0.985, top=0.84, bottom=0.14)
    fig.savefig(
        FIG_DIR / "fig4_qa_pareto_and_unseen.png",
        dpi=250, bbox_inches="tight", pad_inches=0.15,
    )
    plt.close(fig)


def draw_fig5_scaling_incremental_blinker(data: dict) -> None:
    sc = data["scaling"]["scales"]
    inc = data["incremental"]["stages"]
    bl_root = data["blinker"]
    bl = bl_root["qa_results"]
    s3_e = data["stage3"]["groups"]["E"]["kg_agent"]

    fig = plt.figure(figsize=(15.4, 5.5), dpi=250)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 3, width_ratios=[1.0, 1.0, 1.12], wspace=0.25)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])
    ax3 = fig.add_subplot(grid[0, 2])

    # Panel A: 1x/5x/10x scaling
    labels = ["1x\n(4,067/11,674)", "5x\n(20,335/58,370)", "10x\n(40,670/116,740)"]
    scale_keys = ("1x", "5x", "10x")
    snap_p50 = [sc[k]["snapshot"]["overall_p50_ms"] / 1000 for k in scale_keys]
    cyp_p50 = [sc[k]["cypher_subgraph"]["overall_p50_ms"] / 1000 for k in scale_keys]
    x = [0, 1, 2]
    ax1.plot(x, snap_p50, "-o", color="#DC2626", lw=2.3, ms=7.5,
             label="全量 snapshot P50", zorder=4)
    ax1.plot(x, cyp_p50, "-s", color="#175CD3", lw=2.3, ms=7.5,
             label="按需 cypher_subgraph P50", zorder=4)
    for i, k in enumerate(scale_keys):
        sv, cv = snap_p50[i], cyp_p50[i]
        ax1.annotate(
            f"{sv:.2f}s", xy=(i, sv),
            xytext=(-8 if i == 1 else 0, 8), textcoords="offset points",
            ha="right" if i == 1 else "center", va="bottom",
            fontsize=8.3, color="#991B1B", fontweight="bold",
        )
        ax1.annotate(
            f"{cv:.2f}s ({sc[k]['speedup_p50']:.2f}×)", xy=(i, cv),
            xytext=(6 if i == 0 else 0, -14 if i == 0 else 8), textcoords="offset points",
            ha="left" if i == 0 else "center", va="top" if i == 0 else "bottom",
            fontsize=8.2, color="#175CD3", fontweight="bold",
        )
    ax1.text(
        0.96, 0.44,
        f"10× P50 提速 {sc['10x']['speedup_p50']:.2f}×\n"
        f"P95 提速 {sc['10x']['speedup_p95']:.2f}×",
        transform=ax1.transAxes, ha="right", va="center",
        fontsize=8.2, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.30", fc="#ECFDF5", ec="#0F766E", lw=1.1),
    )
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8.3)
    ax1.set_xlim(-0.32, 2.35)
    ax1.set_ylim(-2.5, max(snap_p50) * 1.18)
    ax1.set_ylabel("检索 P50 延迟（秒）", fontsize=9.5, fontweight="bold")
    ax1.set_title("A. Neo4j 5.26 1x/5x/10x 扩展压测", fontsize=10.8, fontweight="bold", pad=8)
    ax1.grid(True, linestyle="--", alpha=0.4)
    ax1.legend(loc="upper left", fontsize=8.0, frameon=True)

    # Panel B: T1->T2->T3 Incremental vs Full Rebuild
    t_labels = ["T1 初始\n(≤2018-10)", "T2 增量\n(≤2021-05)", "T3 全历史\n(2026-11)"]
    ents = [
        inc["T1_initial"]["entities"],
        inc["T2_delta"]["entities"],
        inc["T3_delta"]["entities"],
    ]
    rels = [
        inc["T1_initial"]["relations"],
        inc["T2_delta"]["relations"],
        inc["T3_delta"]["relations"],
    ]
    lat_bar_x = [0, 1, 2]
    ax2.bar([i - 0.18 for i in lat_bar_x], ents, 0.34, label="实体数", color="#0F766E", zorder=3)
    ax2.bar([i + 0.18 for i in lat_bar_x], rels, 0.34, label="关系数", color="#6941C6", zorder=3)
    for i in range(len(ents)):
        ax2.text(i - 0.18, ents[i] + 220, f"{ents[i]:,}", ha="center",
                 fontsize=7.8, color="#0C3930", fontweight="bold")
        ax2.text(i + 0.18, rels[i] + 220, f"{rels[i]:,}", ha="center",
                 fontsize=7.8, color="#4C1D95", fontweight="bold")
    t3d = inc["T3_delta"]["delta_ms"] / 1000
    t3f = inc["T3_delta"]["full_rebuild_ms"] / 1000
    eq = inc["T3_delta"]["equivalence"]["fingerprint_equal"]
    ax2.text(
        0.5, 0.80,
        f"Neo4j 写层 apply_delta {t3d:.2f}s vs 全量 {t3f:.2f}s\n"
        f"提速 {inc['T3_delta']['speedup_vs_full_rebuild']}× · "
        f"fingerprint_equal={str(eq).lower()}",
        transform=ax2.transAxes, ha="center", va="top",
        fontsize=7.7, fontweight="bold", color="#1E3A8A",
        bbox=dict(boxstyle="round,pad=0.30", fc="#EFF6FF", ec="#175CD3", lw=1.0),
    )
    ax2.set_xticks(lat_bar_x)
    ax2.set_xticklabels(t_labels, fontsize=8.4)
    ax2.set_ylim(0, max(rels) * 1.32)
    ax2.set_ylabel("图谱对象数", fontsize=9.5, fontweight="bold")
    ax2.set_title("B. 时序增量写入与指纹等价验证", fontsize=10.8, fontweight="bold", pad=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax2.legend(loc="upper left", fontsize=8.0, frameon=True)

    # Panel C: Blinker zero-code-change transfer
    bl_qids = [r["id"] for r in bl["B_v2_fast"]["per_question"]]
    bx = list(range(len(bl_qids)))
    a_pct = [r["score"] / r["max"] * 100 for r in bl["A_v2"]["per_question"]]
    b_pct = [r["score"] / r["max"] * 100 for r in bl["B_v2_fast"]["per_question"]]
    ax3.bar(
        [i - 0.18 for i in bx], a_pct, 0.35,
        label=f"A_v2 ({bl['A_v2']['score']}/{bl['A_v2']['max']})", color="#94A3B8", zorder=3,
    )
    ax3.bar(
        [i + 0.18 for i in bx], b_pct, 0.35,
        label=f"B_v2_fast ({bl['B_v2_fast']['score']}/{bl['B_v2_fast']['max']})",
        color="#0F766E", zorder=3,
    )
    ax3.text(
        0.5, 0.97,
        f"Stage 3 E 组（8 题）kg_agent {s3_e['score']}/{s3_e['maximum']} (97.2%)\n"
        f"0 行代码改写 · 真实捕获 {bl_root['closes_edges']} 条 GraphQL Closes",
        transform=ax3.transAxes, ha="center", va="top",
        fontsize=7.55, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.28", fc="#ECFDF5", ec="#0F766E", lw=1.0),
    )
    ax3.set_xticks(bx)
    ax3.set_xticklabels([
        "BL1\n发布日", "BL2\nCloses链", "BL3\n版本",
        "BL4\nSignal源码", "BL5\n决定原因", "BL6\n假前提",
    ], fontsize=7.9)
    ax3.set_ylim(0, 148)
    ax3.set_ylabel("得分率（%）", fontsize=9.5, fontweight="bold")
    ax3.set_title("C. pallets-eco/blinker 零改代码迁移", fontsize=10.8, fontweight="bold", pad=8)
    ax3.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax3.legend(
        loc="upper center", bbox_to_anchor=(0.5, 0.82),
        ncol=2, fontsize=7.8, frameon=True,
    )

    fig.suptitle(
        "Neo4j 规模扩展压测、时序增量写入与 Blinker 跨仓零代码迁移",
        fontsize=13.8, fontweight="bold", color="#0C3930", y=0.99,
    )
    fig.subplots_adjust(left=0.055, right=0.985, top=0.84, bottom=0.14)
    fig.savefig(
        FIG_DIR / "fig5_generalization_evolution.png",
        dpi=250, bbox_inches="tight", pad_inches=0.15,
    )
    plt.close(fig)


def draw_fig7_kg_agent_evolution(data: dict) -> None:
    fw = data["five_way"]
    a2 = data["action2"]
    s3 = data["stage3"]

    arms_order = fw["arms_ordered"]
    arms = fw["arms"]
    max_g = fw["max_score"]
    g_ablation = a2["group_G_paired_ablation"]
    tok_save = g_ablation["token_savings_pct"]

    fig = plt.figure(figsize=(15.6, 5.8), dpi=250)
    fig.patch.set_facecolor("white")
    grid = fig.add_gridspec(1, 3, width_ratios=[1.25, 0.95, 1.05], wspace=0.25)
    ax1 = fig.add_subplot(grid[0, 0])
    ax2 = fig.add_subplot(grid[0, 1])
    ax3 = fig.add_subplot(grid[0, 2])

    # Panel A: Group G 5-way same-model comparison
    g_labels = [
        "① bare\n纯模型", "② text\n单轮文本", "③ kg\n单轮图谱",
        "④ text\n多步文本", "⑤ kg\n图谱Agent",
    ]
    g_scores = [arms[k]["strict_score"] for k in arms_order]
    g_pcts = [arms[k]["strict_pct"] for k in arms_order]
    g_cols = ["#CBD5E1", "#94A3B8", "#6941C6", "#D97706", "#0F766E"]
    g_edges = ["#64748B", "#475569", "#4C1D95", "#92400E", "#0C3930"]

    x_g = list(range(len(arms_order)))
    bars1 = ax1.bar(x_g, g_scores, width=0.58, color=g_cols, edgecolor=g_edges, lw=1.2, zorder=3)
    bars1[-1].set_linewidth(2.0)

    bare_factual = arms["bare_llm"]["factual_no_cite_score"]
    ax1.bar([0], [bare_factual], width=0.58, facecolor="#FEE2E2", edgecolor="#DC2626",
            hatch="///", linestyle="--", lw=1.2, zorder=2)
    ax1.axhline(bare_factual, color="#DC2626", linestyle=":", lw=1.0, alpha=0.7, zorder=1)
    ax1.text(
        0, bare_factual + 0.5,
        f"严格 0.0\n无引文 {bare_factual:.1f}/24\n(5/8 编造)",
        ha="center", va="bottom", fontsize=7.4, fontweight="bold", color="#B91C1C",
    )
    for i in range(1, len(arms_order)):
        v = g_scores[i]
        ax1.text(
            i, v + 0.45, f"{v:.1f}/{max_g}\n({g_pcts[i]:.1f}%)",
            ha="center", va="bottom",
            fontsize=8.0 if i == 4 else 7.6,
            fontweight="bold" if i >= 3 else "normal",
            color="#0C3930" if i == 4 else "#0F172A",
        )
    ax1.annotate(
        f"+{g_pcts[4] - g_pcts[3]:.1f} pp (胜3/平5/负0)\nToken -{tok_save:.1f}%",
        xy=(3.72, 23.2), xytext=(2.15, 25.0),
        ha="center", va="center", fontsize=7.8, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.30", fc="#CCFBF1", ec="#0F766E", lw=1.1),
        arrowprops=dict(arrowstyle="-|>,head_width=0.28,head_length=0.45",
                        lw=1.3, color="#0F766E", connectionstyle="arc3,rad=-0.10"),
        zorder=5,
    )
    ax1.set_xticks(x_g)
    ax1.set_xticklabels(g_labels, fontsize=8.0)
    ax1.set_ylim(0, 30.0)
    ax1.set_yticks([0, 6, 12, 18, 24])
    ax1.set_ylabel("严格可核验得分（满分 24）", fontsize=9.3, fontweight="bold")
    ax1.set_title("A. Group G 同模型五路对照（8 题）", fontsize=10.6, fontweight="bold", pad=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)

    # Panel B: Stage 3 21-question A+D+F paired ablation
    adf = s3["ablation"]["ADF"]
    s3_groups = s3["groups"]
    cats_b = ["A (5题)\n13分", "D (12题)\n32分", "F (4题)\n12分", "A+D+F\n(21题/57分)"]
    kg_b = [
        s3_groups["A"]["kg_agent"]["score"] / s3_groups["A"]["kg_agent"]["maximum"] * 100,
        s3_groups["D"]["kg_agent"]["score"] / s3_groups["D"]["kg_agent"]["maximum"] * 100,
        s3_groups["F"]["kg_agent"]["score"] / s3_groups["F"]["kg_agent"]["maximum"] * 100,
        adf["kg_agent"]["score"] / adf["kg_agent"]["maximum"] * 100,
    ]
    tx_b = [
        s3_groups["A"]["text_agent"]["score"] / s3_groups["A"]["text_agent"]["maximum"] * 100,
        s3_groups["D"]["text_agent"]["score"] / s3_groups["D"]["text_agent"]["maximum"] * 100,
        s3_groups["F"]["text_agent"]["score"] / s3_groups["F"]["text_agent"]["maximum"] * 100,
        adf["text_agent"]["score"] / adf["text_agent"]["maximum"] * 100,
    ]
    kg_raw = ["13/13", "30.5/32", "11.5/12", "55/57"]
    tx_raw = ["13/13", "30/32", "9/12", "52/57"]
    xb = list(range(len(cats_b)))
    wb = 0.34
    b_tx = ax2.bar(
        [i - wb / 2 for i in xb], tx_b, wb,
        label="text_agent", color="#D97706", edgecolor="#92400E", lw=1.0, zorder=3,
    )
    b_kg = ax2.bar(
        [i + wb / 2 for i in xb], kg_b, wb,
        label="kg_agent", color="#0F766E", edgecolor="#0C3930", lw=1.0, zorder=3,
    )
    for i in range(len(xb)):
        ax2.text(
            b_tx[i].get_x() + b_tx[i].get_width() / 2 - 0.02, tx_b[i] + 1.5, tx_raw[i],
            ha="center", va="bottom", fontsize=7.2, color="#92400E", fontweight="bold",
        )
        ax2.text(
            b_kg[i].get_x() + b_kg[i].get_width() / 2 + 0.02, kg_b[i] + 1.5, kg_raw[i],
            ha="center", va="bottom", fontsize=7.2, color="#0C3930", fontweight="bold",
        )
    ax2.text(
        0.5, 0.975,
        "21 题配对：55/57 vs 52/57 (胜2/平19/负0)\n"
        "D/A12 内容净胜 +0.5 · F/F2 文本超时 · 小样本边界",
        transform=ax2.transAxes, ha="center", va="top",
        fontsize=7.15, color="#1E293B", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.26", fc="#FFFBEB", ec="#D97706", lw=1.0),
    )
    ax2.set_xticks(xb)
    ax2.set_xticklabels(cats_b, fontsize=8.0)
    ax2.set_ylim(0, 140)
    ax2.set_yticks([0, 25, 50, 75, 100])
    ax2.set_ylabel("得分率（%）", fontsize=9.3, fontweight="bold")
    ax2.set_title("B. Stage 3 A+D+F 21 题配对消融", fontsize=10.6, fontweight="bold", pad=8)
    ax2.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)
    ax2.legend(
        loc="upper center", bbox_to_anchor=(0.5, 0.825),
        ncol=2, fontsize=7.6, frameon=True,
    )

    # Panel C: Stage 2 -> Stage 3 -> Action 2 legacy5 progression
    leg = a2["legacy5_recheck"]
    c_labels = [
        "Stage 2\nB+C (30分)", "Stage 3\nB+C (30分)",
        "Stage 2\nD (32分)", "Stage 3\nD (32分)",
        "Stage 3\nlegacy5冻结", "Action 2\nlegacy5复测",
    ]
    c_vals = [
        (13 + 11) / 30 * 100,
        (14.5 + 14.5) / 30 * 100,
        26 / 32 * 100,
        30.5 / 32 * 100,
        leg["stage3_frozen_score"] / leg["maximum"] * 100,
        leg["post_upgrade_score"] / leg["maximum"] * 100,
    ]
    c_raw = ["24/30", "29/30", "26/32", "30.5/32", "12.5/15", "14.5/15"]
    c_cols = ["#93C5FD", "#175CD3", "#93C5FD", "#175CD3", "#CBD5E1", "#0F766E"]
    c_eds = ["#2563EB", "#1E3A8A", "#2563EB", "#1E3A8A", "#64748B", "#0C3930"]
    bars3 = ax3.bar(range(6), c_vals, width=0.58, color=c_cols, edgecolor=c_eds, lw=1.1, zorder=3)
    for i, bar in enumerate(bars3):
        v = bar.get_height()
        ax3.text(
            bar.get_x() + bar.get_width() / 2, v + 1.5,
            f"{c_raw[i]}\n({v:.1f}%)", ha="center", va="bottom",
            fontsize=7.2, fontweight="bold", color="#0C3930" if i == 5 else "#0F172A",
        )
    ax3.text(
        0.5, 0.975,
        "legacy5 独立复测 12.5/15 → 14.5/15（不回写历史）\n"
        "恢复 B/B1, C/C2, D/A07, D/A08；D/A05 仍记 2.5/3",
        transform=ax3.transAxes, ha="center", va="top",
        fontsize=7.15, fontweight="bold", color="#0C3930",
        bbox=dict(boxstyle="round,pad=0.26", fc="#ECFDF5", ec="#0F766E", lw=1.0),
    )
    ax3.set_xticks(range(6))
    ax3.set_xticklabels(c_labels, fontsize=7.3)
    ax3.set_ylim(0, 140)
    ax3.set_yticks([0, 25, 50, 75, 100])
    ax3.set_ylabel("得分率（%）", fontsize=9.3, fontweight="bold")
    ax3.set_title("C. Stage 2 → Stage 3 → legacy5 演化", fontsize=10.6, fontweight="bold", pad=8)
    ax3.grid(axis="y", linestyle="--", alpha=0.4, zorder=0)

    fig.suptitle(
        "图谱 Agent 五路实证（Group G）、21 题配对边界与跨阶段演进",
        fontsize=13.8, fontweight="bold", color="#0C3930", y=0.99,
    )
    fig.subplots_adjust(left=0.055, right=0.985, top=0.84, bottom=0.14)
    fig.savefig(
        FIG_DIR / "fig7_kg_agent_evolution.png",
        dpi=250, bbox_inches="tight", pad_inches=0.15,
    )
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate HistoryKG report and defense figures.")
    parser.add_argument(
        "--only",
        choices=("all", "stage1", "stage2"),
        default="all",
        help="Generate only Stage 1 PPTX figures, Stage 2 report figures, or all.",
    )
    args = parser.parse_args()

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_FIG_DIR.mkdir(parents=True, exist_ok=True)
    setup_fonts()
    data = load_data()

    if args.only in ("all", "stage1"):
        draw_fig1_architecture(data)
        draw_fig_five_way_group_g(data)
    if args.only in ("all", "stage2"):
        draw_fig2_schema_and_evidence(data)
        draw_fig3_extraction(data)
        draw_fig4_qa_pareto_and_unseen(data)
        draw_fig5_scaling_incremental_blinker(data)
        draw_fig7_kg_agent_evolution(data)

    print(
        "STAGE1_FIGURES=",
        [
            str((FIG_DIR / "fig1_architecture.png").relative_to(ROOT)),
            str((DEMO_FIG_DIR / "fig1_architecture.png").relative_to(ROOT)),
            str((DEMO_FIG_DIR / "fig_five_way_group_g.png").relative_to(ROOT)),
        ],
    )
    if args.only in ("all", "stage2"):
        print("QA_V1_TOTALS=", json.dumps(
            {k: v["all"] for k, v in data["qa_v1"]["totals"].items()}, ensure_ascii=False
        ))
    print("GENERATED_FIGURES=", sorted(p.name for p in FIG_DIR.glob("fig*.png")))


if __name__ == "__main__":
    main()
