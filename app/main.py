"""Run from repository root: python -m streamlit run app/main.py."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from html import escape
from pathlib import Path

import streamlit as st
from pydantic import ValidationError

from app import backend
from app.answer_components import (
    evidence_tier_bar_html,
    render_direct_answer_card,
    render_evidence_drawer,
)
from app.explorer import show_explorer
from app.graph_canvas import normalize_subgraph, render_graph_cockpit
from app.visuals import (
    RELATION_LEVELS,
    RELATION_NAMES,
    TOOL_LABELS,
    ab_comparison_chart,
    build_direct_answer_summary,
    build_evidence_catalog,
    chain_chart,
    duration_text,
    evidence_badge_text,
    focus_lookup_paths,
    format_claim_markdown,
    label,
    mode_label,
    ordered_paths,
    path_evidence,
    relation_evidence_levels,
    source_kind_label,
    split_gaps,
    timeline_rail_chart,
    tool_argument_text,
)
from historykg.contracts import STAGES, BuildJob_v1, QueryResult_v1

STAGE_NAMES = dict(zip(STAGES, ["发现仓库", "采集讨论", "分析代码与版本", "抽取决定与理由",
                              "校验原文和关系", "建立检索与图谱"], strict=True))
STATUS_NAMES = {"queued": "等待构建", "running": "正在构建", "ready": "已就绪",
                "partial": "部分资料可查询", "failed": "构建失败", "unsupported": "暂不支持",
                "blocked": "构建暂停"}
WORKSPACE_MODES = ["图谱查证问答", "交互图谱探查（0 费用）"]

WORKBENCH_CSS = """<style>
.stApp {
    background-color: #F8F9FB !important;
}
header[data-testid="stHeader"] {
    background-color: rgba(248, 249, 251, 0.92) !important;
    backdrop-filter: blur(6px);
}
[data-testid="stMainBlockContainer"],
.block-container {
    padding-top: 3.6rem !important;
    padding-bottom: 2.0rem !important;
    padding-left: 1.6rem !important;
    padding-right: 1.6rem !important;
    max-width: 1460px !important;
}
.hk-topbar {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 11px;
    padding: 9px 14px;
    margin-bottom: 10px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
}
.hk-brand {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 9px;
}
.hk-brand-title {
    font-size: 1.25rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: #0F172A;
}
.hk-brand-sub {
    font-size: 0.84rem;
    color: #475569;
    font-weight: 500;
}
.hk-brand-badge {
    font-size: 0.72rem;
    font-weight: 700;
    color: #175CD3;
    background: #EFF6FF;
    border: 1px solid #BFDBFE;
    padding: 2px 8px;
    border-radius: 999px;
}
.hk-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    padding: 7px 12px;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    margin: 4px 0 10px 0;
}
.hk-pill {
    display: inline-block;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 700;
}
.hk-pill-teal {
    background: #E7F8F5;
    color: #087A6B;
    border: 1px solid #B5E6DD;
}
.hk-pill-blue {
    background: #EFF6FF;
    color: #175CD3;
    border: 1px solid #BFDBFE;
}
.hk-strip-text {
    font-size: 0.84rem;
    color: #334155;
    font-variant-numeric: tabular-nums;
}
.hk-qbar {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 10px 14px;
    margin-bottom: 10px;
}
.hk-qlabel {
    font-size: 0.74rem;
    font-weight: 700;
    color: #64748B;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 3px;
}
.hk-qtext {
    font-size: 1.04rem;
    font-weight: 700;
    color: #0F172A;
    line-height: 1.4;
}
[data-testid="stMetric"] {
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
    padding: 8px 10px !important;
    overflow: hidden;
    font-variant-numeric: tabular-nums;
}
[data-testid="stMetricValue"] p {
    font-size: 1.1rem !important;
    line-height: 1.25 !important;
    white-space: nowrap !important;
    color: #0F172A !important;
    font-variant-numeric: tabular-nums !important;
}
[data-testid="stMetricValue"] .stMarkdownEllipsis {
    overflow: visible !important;
}
[data-testid="stMetricLabel"] p {
    font-size: 0.75rem !important;
    font-weight: 600 !important;
    color: #64748B !important;
}
[data-testid="stMetricDelta"] {
    font-size: 0.72rem !important;
}
</style>"""

PROJECTOR_CSS = """<style>
[data-testid="stMainBlockContainer"],
.block-container {
    max-width: 1640px !important;
}
.hk-brand-title { font-size: 1.48rem !important; }
.hk-brand-sub { font-size: 0.96rem !important; }
.hk-qtext { font-size: 1.24rem !important; }
.stMarkdown p, .stMarkdown li { font-size: 1.08rem !important; line-height: 1.6 !important; }
[data-testid="stMetricValue"] p { font-size: 1.32rem !important; }
[data-testid="stMetricLabel"] p { font-size: 0.88rem !important; }
[data-testid="stCaptionContainer"] p { font-size: 0.9rem !important; }
code, pre { font-size: 0.96rem !important; }
</style>"""


def show_gaps(
    gaps,
    *,
    instance,
    full_history=False,
    expanded=False,
    skip_strings=False,
    hide_json=False,
):
    """Display coverage gaps with accurate summed counts and Chinese labels."""
    info = split_gaps(gaps, full_history=full_history)
    reasons = info["reason_totals"]
    names = info["reason_names"]
    strings = [] if skip_strings else info["substantive"]
    if not reasons and not strings:
        return
    total_count = info["total_dict_items"] + len(strings)
    title = (
        f"全仓冻结覆盖缺口（共 {total_count:,} 项）"
        if skip_strings and reasons
        else f"覆盖缺口与限制（共 {total_count:,} 项）"
    )
    with st.expander(title, expanded=expanded):
        for reason, count in reasons.items():
            st.write(f"{names.get(reason, reason)}：{count:,} 项")
        for gap in strings:
            st.write(format_claim_markdown(gap))
        if reasons and not hide_json:
            details = info["dict_gaps"]
            with st.expander("逐项缺口详情", key=f"{instance}gaps", on_change="rerun") as panel:
                if panel is not None and panel.open:
                    if len(details) > 50:
                        reason = st.selectbox(
                            "按原因筛选", [None, *sorted(reasons)],
                            format_func=lambda r: names.get(r, r) if r else "全部",
                            key=f"{instance}gap-filter",
                        )
                        visible = [g for g in details if reason is None
                                   or g.get("reason", "其他记录") == reason]
                        st.caption(f"显示前 {min(50, len(visible))} 项，共 {len(visible)} 项")
                        st.download_button(
                            "下载全部缺口记录", json.dumps(details, ensure_ascii=False),
                            file_name="historykg-gaps.json", mime="application/json",
                            key=f"{instance}gap-download", on_click="ignore",
                        )
                        details = visible[:50]
                    st.json(details, expanded=False)


def show_git_checks(checks, evidence_by_id, evidence_index, relation_levels):
    if not checks:
        return []
    cited = []
    with st.expander(f"候选提交的 Git 核验（{len(checks)} 项）", expanded=True):
        st.caption("逐项核对正式版包含关系与实际补丁；下面是冻结 Git 输出中的原文。")
        for number, check in enumerate(checks, 1):
            evidence_id = check["evidence_id"]
            item = evidence_by_id.get(evidence_id)
            if item is None:
                st.caption(f"核验 {number:02d}：{check.get('summary') or '证据不可用'}")
                continue
            cited.append(evidence_id)
            badge = evidence_badge_text(item, relation_levels) or "[Git实证]"
            st.markdown(f"**核验 {number:02d} · {badge}**")
            st.caption(check.get("summary") or "冻结 Git 核验")
            quote = item.get("quote") or ""
            language = "diff" if "diff --git " in quote else "text"
            with st.expander(
                f"展开逐行补丁 / 正式版核验原文 · 证据 {evidence_index[evidence_id]}",
                expanded=number == 1,
            ):
                st.code(quote, language=language, line_numbers=True, wrap_lines=False)
                st.caption(
                    f"逐字区间 [{item['start']}, {item['end']}) · Unicode 字符"
                )
                if item.get("url"):
                    st.link_button("打开 GitHub 原始来源", item["url"])
    return cited


def show_investigation_trace(value):
    trace = value.get("investigation_trace") or []
    if not trace:
        return
    tool_rounds = sum(bool(row.get("tool_calls")) for row in trace)
    calls = [call for row in trace for call in row.get("tool_calls") or []]
    counts = Counter(call.get("tool", "") for call in calls)
    failures = Counter(call.get("tool", "") for call in calls if call.get("error"))
    if calls:
        labels = []
        for name, count in counts.items():
            lbl = f"{TOOL_LABELS.get(name, name)} × {count}"
            if failures[name]:
                lbl += f"（{failures[name]} 次报错）"
            labels.append(f'<span class="hk-strip-text">{escape(lbl)}</span>')
        st.markdown(
            '<div class="hk-strip"><span class="hk-pill hk-pill-teal">'
            f'工具调用 {len(calls)} 次</span>{"".join(labels)}</div>',
            unsafe_allow_html=True,
        )
    with st.expander(
        f"查证轨迹 · {len(trace)} 步 / {tool_rounds} 轮工具",
        expanded=False,
    ):
        st.caption(
            "每轮可调用多个工具。下方按各次返回计数，"
            "画布合并同名引用、补齐关系两端，并按起点、关系和终点去重。"
        )
        for row in trace:
            step = row.get("step", "?")
            title = row.get("thought_summary") or (
                "整理并逐字核验答案" if not row.get("tool_calls") else "继续查证"
            )
            with st.container(border=True):
                st.markdown(f"**第 {step} 步** · {title}")
                step_calls = row.get("tool_calls") or []
                if not step_calls:
                    st.caption("本轮未调用工具，仅整理已读证据。")
                for call in step_calls:
                    tool = escape(call.get("tool", ""))
                    args = tool_argument_text(tool, call.get("args") or {})
                    st.markdown(
                        f"`{TOOL_LABELS.get(tool, tool)}` · `{tool}`  "
                        f"<span style='color:#64748B'>{escape(args)}</span>",
                        unsafe_allow_html=True,
                    )
                    tool_bits = [f"工具耗时 {duration_text(call.get('duration_ms'))}"]
                    aggregate = (call.get("args") or {}).get("view") == "aggregate"
                    if call.get("graph_nodes") or call.get("graph_edges"):
                        tool_bits.append(
                            f"子图 {call.get('graph_nodes', 0)} 点/{call.get('graph_edges', 0)} 边"
                        )
                    elif aggregate and "graph_edges" not in call:
                        tool_bits.append(f"聚合关系 {call.get('paths', 0)} 条")
                    elif call.get("entities"):
                        noun = "候选实体" if tool == "search_graph" else "实体"
                        tool_bits.append(f"{noun} {call['entities']}")
                    if call.get("path_count"):
                        tool_bits.append(f"路径 {call['path_count']} 条")
                    elif ("path_count" not in call and not aggregate and call.get("paths")
                          and not call.get("graph_edges")):
                        tool_bits.append(f"路径 {call['paths']} 条")
                    if call.get("passages"):
                        tool_bits.append(f"可见原文 {call['passages']}")
                    if call.get("output_status") == "row_too_large_for_batch":
                        tool_bits.append("单条记录超出本轮上限，已跳过")
                    elif call.get("output_status") == "retry_in_solo_continuation":
                        tool_bits.append("本轮空间不足，需单独续查")
                    elif call.get("has_more"):
                        tool_bits.append("还有下一页")
                    if call.get("error"):
                        tool_bits.append(f"错误：{call['error']}")
                    st.caption(" · ".join(tool_bits))
                st.caption(
                    f"新增冻结原文 {row.get('new_evidence', 0)} 段"
                    f" · 单步总耗时 {duration_text(row.get('duration_ms'))}"
                )


def displayed_evidence_ids(value):
    ids = {eid for claim in value["claims"] for eid in claim.get("evidence_ids", [])}
    ids.update(value.get("lookup_evidence_ids") or [])
    mode = (value["query"].get("filters") or {}).get("answer_mode")
    if not ids and not value["claims"] and mode in {"evidence", "evidence_only"}:
        ids.update(item["evidence_id"] for item in value["evidence"][:8])
    return ids


def show_telemetry(value, subgraph, *, evidence_only, instance="live"):
    filters = value["query"].get("filters") or {}
    requested_mode = filters.get("answer_mode")
    display_mode = mode_label(requested_mode, replay=instance.startswith("replay-"))
    trace = value.get("investigation_trace") or []
    if trace:
        steps = len(trace)
    elif requested_mode == "fast":
        steps = 1
    else:
        steps = 0
    cited = displayed_evidence_ids(value)
    usage = value.get("usage") or {}
    calls = 0 if evidence_only else int(
        usage.get("new_requests", usage.get("actual_requests", 0)) or 0
    )
    total = (value.get("timings_ms") or {}).get("total")
    if total is None and trace:
        total = sum(float(row.get("duration_ms") or 0) for row in trace)
    paths = value.get("paths") or []
    sg_nodes = subgraph["nodes"]
    sg_edges = subgraph["edges"]

    columns = st.columns([1.95, 0.9, 0.85, 1.3, 1.2, 1.55], gap="small")
    columns[0].metric("当前模式", display_mode)
    columns[1].metric("总耗时", duration_text(total))
    columns[2].metric("查证步数", f"{steps} 步")
    if paths:
        columns[3].metric("Neo4j 关系路径", f"{len(paths)} 条")
    elif sg_edges:
        columns[3].metric("子图关系", f"{len(sg_edges)} 条", f"{len(sg_nodes)} 个实体",
                          delta_color="off", delta_arrow="off")
    elif sg_nodes:
        columns[3].metric("子图实体", f"{len(sg_nodes)} 个", "未返回关系",
                          delta_color="off", delta_arrow="off")
    else:
        columns[3].metric("关系图", "未返回关系")
    columns[4].metric("逐字校验引文", f"{len(cited)} 条")
    if evidence_only:
        columns[5].metric("新增模型调用", "0 次模型调用",
                          "离线严格零调用", delta_color="off", delta_arrow="off")
    else:
        columns[5].metric("新增模型调用", f"{calls} 次")
    if evidence_only:
        st.caption(
            "离线「只查证据」：0 次模型调用；仅查本机 Neo4j 与冻结原文，未访问模型网关。"
        )


def evidence_links(ids, evidence_index, anchor_prefix):
    return "、".join(
        f"[证据 {evidence_index[eid]}](#{anchor_prefix}evidence-{evidence_index[eid]})"
        for eid in dict.fromkeys(ids) if eid in evidence_index
    )


def show_relation_examples(subgraph, anchor_prefix):
    edges = subgraph["edges"]
    counts = Counter(edge["type"] for edge in edges)
    selected = st.pills(
        "按关系类型查看实例", list(counts), default=next(iter(counts)),
        format_func=lambda kind: f"{RELATION_NAMES.get(kind, kind)} {counts[kind]}",
        key=f"{anchor_prefix}relation-type", label_visibility="collapsed",
    )
    if not selected:
        return
    examples = [edge for edge in edges if edge["type"] == selected]
    names = {
        node["key"]: node["title"] if node["type"] == "File" else node["short"]
        for node in subgraph["nodes"]
    }
    with st.container(horizontal=True, vertical_alignment="center"):
        st.badge(examples[0]["trust_tier"], color="blue")
        st.caption(f"{selected} · 图中 {len(examples)} 条")
    first = examples[0]
    if selected == "Imports":
        reverse = next((edge for edge in examples if edge["to"] == first["from"]), None)
        if reverse:
            examples = [first, reverse]
    for edge in examples[:2]:
        st.text(f"{names[edge['from']]} → {edge['cn_name']} → {names[edge['to']]}")


def _apply_answer_cite(cite, anchor_prefix: str, total_evidence: int):
    if not isinstance(cite, dict):
        return
    ts_key = f"{anchor_prefix}last-cite-ts"
    ts = cite.get("_ts")
    if ts is not None and st.session_state.get(ts_key) == ts:
        return
    if ts is not None:
        st.session_state[ts_key] = ts
    num = int(cite.get("num") or 0)
    if 1 <= num <= total_evidence:
        st.session_state[f"{anchor_prefix}active-ev"] = num
        st.session_state.pop(f"{anchor_prefix}graph-focus", None)
        st.session_state.pop(f"{anchor_prefix}graph-edge", None)


def _consume_answer_cite(ans_res, anchor_prefix: str, total_evidence: int):
    if ans_res is None:
        return
    _apply_answer_cite(getattr(ans_res, "cite", None), anchor_prefix, total_evidence)


def _make_cite_callback(comp_key: str, anchor_prefix: str, total_evidence: int):
    def _cb():
        state = st.session_state.get(comp_key)
        cite = state.get("cite") if isinstance(state, dict) else getattr(state, "cite", None)
        _apply_answer_cite(cite, anchor_prefix, total_evidence)
    return _cb


def _apply_graph_selection(sel, anchor_prefix: str, total_evidence: int):
    if not isinstance(sel, dict):
        return
    ts_key = f"{anchor_prefix}last-graph-ts"
    ts = sel.get("_ts")
    if ts is not None and st.session_state.get(ts_key) == ts:
        return
    if ts is not None:
        st.session_state[ts_key] = ts
    if sel.get("layout"):
        st.session_state[f"{anchor_prefix}graph-layout"] = sel["layout"]
    focus_key = f"{anchor_prefix}graph-focus"
    edge_key = f"{anchor_prefix}graph-edge"
    active_key = f"{anchor_prefix}active-ev"
    kind = sel.get("kind")
    if kind == "clear" or not sel.get("ref"):
        st.session_state.pop(focus_key, None)
        st.session_state.pop(edge_key, None)
        return
    nums = [n for n in (sel.get("evidence_numbers") or ()) if 1 <= n <= total_evidence]
    if kind == "edge":
        label_txt = f"{sel.get('edge_from')} → {sel.get('edge_type')} → {sel.get('edge_to')}"
        ek = sel.get("edge_key") or (
            f"{sel.get('edge_from')}|{sel.get('edge_type')}|{sel.get('edge_to')}"
        )
        st.session_state[edge_key] = ek
    else:
        label_txt = str(sel.get("ref"))
        st.session_state.pop(edge_key, None)
    st.session_state[focus_key] = {
        "ref": sel.get("ref"),
        "label": label_txt,
        "evidence_numbers": nums,
    }
    if nums:
        st.session_state[active_key] = nums[0]


def _consume_graph_selection(graph_res, anchor_prefix: str, total_evidence: int):
    if graph_res is None:
        return
    _apply_graph_selection(getattr(graph_res, "selection", None), anchor_prefix, total_evidence)


def _make_graph_callback(comp_key: str, anchor_prefix: str, total_evidence: int):
    def _cb():
        state = st.session_state.get(comp_key)
        sel = (
            state.get("selection")
            if isinstance(state, dict)
            else getattr(state, "selection", None)
        )
        _apply_graph_selection(sel, anchor_prefix, total_evidence)
    return _cb


def _render_evidence_jump_pills(nums: list[int], anchor_prefix: str, key_suffix: str):
    """Interactive drawer jump pills (replaces dead `#anchor` links for paths & timeline)."""
    unique = list(dict.fromkeys(nums))[:12]
    if not unique:
        return
    pills_key = f"{anchor_prefix}{key_suffix}"

    def _jump():
        val = st.session_state.get(pills_key)
        if val is not None:
            st.session_state[f"{anchor_prefix}active-ev"] = int(val)
            st.session_state.pop(f"{anchor_prefix}graph-focus", None)
            st.session_state.pop(f"{anchor_prefix}graph-edge", None)

    st.pills(
        "点击直达抽屉原文",
        unique,
        default=None,
        format_func=lambda n: f"核验 [{n}]",
        key=pills_key,
        on_change=_jump,
        label_visibility="collapsed",
    )


def show_relation_card(
    value,
    subgraph,
    catalog_info,
    anchor_prefix,
    *,
    projector_mode: bool = False,
):
    kind = value["query"].get("kind")
    paths = value["paths"]
    title = (
        "文件依赖图"
        if kind == "dependencies"
        else "版本变化关系"
        if kind == "compare"
        else "Neo4j 关系路径图"
    )
    evidence_index = catalog_info["evidence_index"]
    total_ev = len(catalog_info["catalog"])
    if not paths and not (subgraph["nodes"] or subgraph["edges"]):
        return []

    st.subheader(title if paths else "本次交互知识图谱")
    if subgraph["nodes"] or subgraph["edges"]:
        saved_focus = st.session_state.get(f"{anchor_prefix}graph-focus")
        saved_edge = st.session_state.get(f"{anchor_prefix}graph-edge")
        selected_ref = (
            saved_focus.get("ref")
            if isinstance(saved_focus, dict) and not saved_edge
            else None
        )
        saved_layout = st.session_state.get(f"{anchor_prefix}graph-layout")
        graph_key = f"{anchor_prefix}graph-cockpit"
        graph_res = render_graph_cockpit(
            subgraph,
            key=graph_key,
            title=title if paths else "本次子图",
            height=530,
            selected_ref=selected_ref,
            selected_edge_key=saved_edge,
            entity_evidence_map=catalog_info["entity_to_evidence"],
            evidence_index=evidence_index,
            default_layout=saved_layout,
            projector_mode=projector_mode,
            on_selection_change=_make_graph_callback(graph_key, anchor_prefix, total_ev),
        )
        _consume_graph_selection(graph_res, anchor_prefix, total_ev)
        if subgraph["edges"]:
            show_relation_examples(subgraph, anchor_prefix)

    if not paths:
        if subgraph["edges"]:
            with st.expander(
                f"展开子图关系明细（{subgraph['edge_count']} 条）", expanded=False
            ):
                st.table([
                    {
                        "起点": format_claim_markdown(edge["from"]),
                        "关系": f"{edge['cn_name']} ({edge['type']})",
                        "终点": format_claim_markdown(edge["to"]),
                        "证据层级": edge["trust_tier"],
                    }
                    for edge in subgraph["edges"]
                ])
        return []

    index = 0
    if len(paths) > 1:
        index = st.selectbox(
            "选择关系链",
            range(len(paths)),
            format_func=lambda i: (
                f"关系链 {i + 1} · {len(paths[i].get('relation_ids', []))} 条关系"
            ),
            key=f"{anchor_prefix}path",
        )
    path = paths[index]
    if value["claims"]:
        related = path_evidence(path)
        cited = {eid for claim in value["claims"] for eid in claim.get("evidence_ids", [])}
        by_id = {item["evidence_id"]: item["source_id"] for item in value["evidence"]}
        if related & cited:
            st.caption("这条链包含答案直接引用的证据。")
        elif {by_id[e] for e in related if e in by_id} & {by_id[e] for e in cited if e in by_id}:
            st.caption("这条链与答案引用了同一份原文，引用段落可能不同。")
        else:
            st.caption("这条链展示已知关联。答案依据请点击顶部的 [N] 角标核验。")
    chart = chain_chart(path)
    if chart is not None:
        with st.expander("线性路径视图（Altair）", expanded=False):
            st.altair_chart(chart, width="stretch", theme=None,
                            key=f"{anchor_prefix}chain-{index}", alt="知识图谱关系链")
    entities = {entity["id"]: entity for entity in path.get("entities", [])}
    all_evidence = []
    rel_nums: list[int] = []
    for relation in path.get("relations", []):
        left, right = relation["from_id"], relation["to_id"]
        rel_kind = relation["type"]
        rel_cn = RELATION_NAMES.get(rel_kind, rel_kind)
        st.write(
            f"{label(entities.get(left, {}), left)} → **{rel_cn}**"
            f" → {label(entities.get(right, {}), right)}"
        )
        strength = RELATION_LEVELS.get(rel_kind, "图谱关系")
        nums = [
            evidence_index[eid]
            for eid in dict.fromkeys(relation.get("evidence_ids", []))
            if eid in evidence_index
        ]
        rel_nums.extend(nums)
        cite_txt = "、".join(f"证据 [{n}]" for n in nums)
        st.markdown(
            f"`{rel_kind}` · [{strength}] · {cite_txt}"
            if cite_txt else f"`{rel_kind}` · [{strength}]"
        )
        all_evidence.extend(relation.get("evidence_ids", []))
    if rel_nums:
        _render_evidence_jump_pills(rel_nums, anchor_prefix, f"path-jump-{index}")
    if not path.get("relations"):
        st.caption("这条旧记录仅提供实体顺序，未提供关系方向和名称。")
        st.write(" · ".join(label(entities.get(e, {}), e) for e in path.get("entity_ids", [])))
    return all_evidence


def show_timeline(value, evidence_index, anchor_prefix):
    timeline = sorted(value.get("timeline", []),
                      key=lambda event: (event.get("occurred_at") or "", event["id"]))
    if not timeline:
        return []
    st.subheader("项目演化时间线")
    st.caption(f"按事件时间排序 · {len(timeline)} 个事件")
    entities = {e["id"]: e for path in value["paths"] for e in path.get("entities", [])}
    entities.update({e["id"]: e for e in value.get("timeline_entities", [])})
    tl_chart = timeline_rail_chart(timeline, entities)
    if tl_chart is not None:
        st.altair_chart(tl_chart, width="stretch", theme=None,
                        key=f"{anchor_prefix}timeline-chart")
    page_size = 12
    page = 0
    if len(timeline) > page_size:
        page = st.selectbox("事件区间", range((len(timeline) + page_size - 1) // page_size),
                            format_func=lambda p: f"{p * page_size + 1}–"
                            f"{min((p + 1) * page_size, len(timeline))} / {len(timeline)}",
                            key=f"{anchor_prefix}timeline-page")
    events = timeline[page * page_size:(page + 1) * page_size]
    rows = []
    ids = []
    tl_nums: list[int] = []
    for event in events:
        left, right = event["from_id"], event["to_id"]
        ids.extend(event["evidence_ids"])
        ev_nums = [evidence_index[eid] for eid in event["evidence_ids"] if eid in evidence_index]
        tl_nums.extend(ev_nums)
        rows.append({
            "时间": event["occurred_at"], "事件类型": event["type"],
            "起点": label(entities.get(left, {}), left),
            "终点": label(entities.get(right, {}), right),
            "证据": "、".join(str(n) for n in ev_nums),
        })
    st.table(rows)
    if tl_nums:
        _render_evidence_jump_pills(tl_nums, anchor_prefix, f"tl-jump-{page}")
    return ids


def show_result(
    result,
    *,
    instance="live",
    full_history=False,
    repo=None,
    projector_mode: bool = False,
):
    value = QueryResult_v1.model_validate(result).model_dump(mode="json")
    anchor_prefix = hashlib.sha256(json.dumps(
        [instance, value["dataset_id"], value["query"], value.get("run_id")],
        sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16] + "-"
    status = value["status"]
    query_filters = value["query"].get("filters") or {}
    evidence_only = query_filters.get("answer_mode") in {"evidence", "evidence_only"}
    if evidence_only:
        value["paths"] = focus_lookup_paths(
            value["paths"], value["query"], focus_ids=value.get("focus_seed_ids") or ()
        )
    value["paths"] = ordered_paths(value["paths"], value["claims"], value["evidence"])
    subgraph = normalize_subgraph(value.get("graph_subgraph"), value["paths"])

    # Bug #1 fixed: unified deduplicated answer-first 1..N evidence catalog.
    catalog_info = build_evidence_catalog(value, value["paths"])
    catalog = catalog_info["catalog"]
    evidence_index = catalog_info["evidence_index"]
    evidence_by_id = catalog_info["evidence_by_id"]

    # Bug #2 fixed: include graph_subgraph so kg_agent AST code citations get [AST静态].
    relation_levels = relation_evidence_levels(
        value.get("paths", []), subgraph=subgraph, evidence=catalog,
    )

    has_graph = bool(value["paths"] or subgraph["nodes"])
    has_timeline = bool(value.get("timeline"))
    has_visual = has_graph or has_timeline

    # Question banner (plain escaped text, never raw markdown backticks inside HTML)
    q_text = str(value["query"].get("question") or "查询结果")
    st.markdown(
        '<div class="hk-qbar">'
        '<div class="hk-qlabel">当前查证问题</div>'
        f'<div class="hk-qtext">{escape(q_text)}</div>'
        '</div>',
        unsafe_allow_html=True,
    )
    query_exp = value.get("query_expansion") or {}
    expanded_terms = query_exp.get("terms") or []
    code_symbols = query_exp.get("code_symbols") or []
    intent_labels = {
        "membership": "正式版包含核查",
        "change": "改动与合并核查",
        "decision": "设计决策追溯",
        "release": "版本发布查询",
        "code": "源码符号定位",
    }
    intent_text = intent_labels.get(query_exp.get("intent"))
    understand_parts = []
    if intent_text:
        understand_parts.append(f"意图：{intent_text}")
    if expanded_terms:
        understand_parts.append("补充英文词：" + "、".join(expanded_terms))
    if code_symbols:
        understand_parts.append("代码符号：" + "、".join(code_symbols))
    if understand_parts:
        st.caption("检索理解（不改原问题）：" + " · ".join(understand_parts))

    # Status / external refusal / error notices
    external = any(
        isinstance(gap, dict) and gap.get("reason") == "external_project"
        for gap in value.get("gaps", [])
    ) and status == "unsupported"
    err_code = (value.get("error") or {}).get("code") or ""
    auth_or_config_err = err_code in {
        "provider_balance_exhausted",
        "provider_auth_failed",
        "missing_deepseek_api_key",
        "missing_api_key",
    } or str(err_code).startswith("http_4")
    status_text = {
        "ok": "已找到可核对的记录" if evidence_only else "查询已返回",
        "empty": "本次数据范围未返回可支持答案的记录",
        "unsupported": (
            "超出冻结仓库范围，已停止查证"
            if external else "当前资料或功能暂不支持这次请求"
        ),
        "error": (
            "在线模型未就绪（可填写左侧 API Key 或切换「只查证据（可离线）」）"
            if auth_or_config_err else "查询服务失败"
        ),
    }[status]
    if status == "error" and auth_or_config_err:
        st.warning(status_text)
    elif status != "ok" or external:
        {"ok": st.success, "empty": st.info, "unsupported": st.warning, "error": st.error}[
            status
        ](status_text)
    else:
        st.success(status_text)

    if external:
        # Bug #5 fixed: report the actual covered repo instead of hardcoding itsdangerous.
        covered_repo = repo or value.get("dataset_id") or "当前冻结仓库"
        st.warning(
            f"当前冻结数据只覆盖 {covered_repo}。其他仓库无法核验，"
            "为避免编造，本次不输出猜测性结论。"
        )
    if value["error"]:
        err_msg = str(value["error"].get("message") or "")
        err_type = str(value["error"].get("type") or "")
        if err_code == "provider_balance_exhausted":
            st.warning("模型接口余额不足。本次查询已暂停。")
        elif err_code in {
            "provider_auth_failed",
            "missing_deepseek_api_key",
            "missing_api_key",
        }:
            st.warning(
                "尚未填写或未通过校验的模型 API Key。"
                "请在左侧边栏「模型接口与 API Key」填写可用凭据后重试。"
            )
        elif str(err_code).startswith("http_4"):
            st.warning(
                f"模型接口拒绝请求（{err_code}）。"
                "请检查左侧边栏 API Key、模型名称或接口地址（通常以 /v1 结尾）后重试。"
            )
        elif "neo4j" in err_msg.lower() or err_type in {"ServiceUnavailable", "AuthError"}:
            st.warning(
                "无法连接 Neo4j 图数据库。请确认 Neo4j 已启动，"
                "并通过 HISTORYKG_PROJECT_CONFIG、HISTORYKG_DEMO_BOLT_PORT 或 "
                "HISTORYKG_NEO4J_URI 配置连接地址（推荐使用 tools.serve_frozen 启动）。"
            )
        else:
            st.caption("请稍后重试，或检查检索、图数据库和模型配置。")
        if not evidence_only:
            st.info("也可直接将上方「查询模式」切换为「只查证据（可离线）」免 Key 查证。")

    # TOP FULL-WIDTH DIRECT ANSWER CARD (Decision 2 & Decision 4)
    summary = build_direct_answer_summary(
        value, subgraph, catalog_info, relation_levels, evidence_only=evidence_only,
    )
    ans_key = f"{anchor_prefix}direct-answer"
    active_ev = int(st.session_state.get(f"{anchor_prefix}active-ev") or 1)
    ans_res = render_direct_answer_card(
        summary,
        status=status,
        status_text=status_text,
        key=ans_key,
        active_evidence=active_ev,
        evidence_only=evidence_only,
        projector_mode=projector_mode,
        on_cite_change=_make_cite_callback(ans_key, anchor_prefix, len(catalog)),
    )
    _consume_answer_cite(ans_res, anchor_prefix, len(catalog))

    # COMPACT TELEMETRY STRIP (secondary position below Direct Answer)
    show_telemetry(value, subgraph, evidence_only=evidence_only, instance=instance)
    timings = value.get("timings_ms") or {}
    details = []
    retrieval = {"cypher_subgraph": "Cypher 按需子图", "snapshot": "全图快照"}
    if value.get("query_mode") in retrieval:
        details.append(retrieval[value["query_mode"]])
    if timings.get("retrieve_graph") is not None:
        details.append(f"图谱检索 {timings['retrieve_graph']:.0f} ms")
    if timings.get("expand_ms") is not None:
        details.append(f"前置理解 {timings['expand_ms']:.0f} ms")
    if timings.get("answer_ms") is not None:
        details.append(f"模型问答 {timings['answer_ms']:.0f} ms")
    if details:
        st.caption(" · ".join(details))

    # WIDE VISUAL COCKPIT BELOW (65% Visual + 35% Evidence Drawer; full-width if no visual)
    if has_visual:
        vis_col, drawer_col = st.columns([6.5, 3.5], gap="medium")
        with vis_col, st.container(border=True):
            st.markdown(f'<a id="{anchor_prefix}visual"></a>', unsafe_allow_html=True)
            if has_timeline and has_graph:
                tab_g, tab_t = st.tabs(["交互知识图谱", "项目演化时间轨"])
                with tab_g:
                    show_relation_card(
                        value, subgraph, catalog_info, anchor_prefix,
                        projector_mode=projector_mode,
                    )
                with tab_t:
                    show_timeline(value, evidence_index, anchor_prefix)
            elif has_timeline:
                show_timeline(value, evidence_index, anchor_prefix)
            else:
                show_relation_card(
                    value, subgraph, catalog_info, anchor_prefix,
                    projector_mode=projector_mode,
                )
            show_git_checks(
                value.get("git_checks") or [], evidence_by_id, evidence_index, relation_levels,
            )
        with drawer_col:
            render_evidence_drawer(
                catalog,
                relation_levels,
                state_prefix=anchor_prefix,
                anchor_prefix=anchor_prefix,
                heading="原文查证抽屉" if evidence_only else "统一原文核验抽屉",
                focus_context=st.session_state.get(f"{anchor_prefix}graph-focus"),
                projector_mode=projector_mode,
            )
            tier_html = evidence_tier_bar_html(catalog, relation_levels)
            if tier_html:
                st.markdown(tier_html, unsafe_allow_html=True)
            if value.get("investigation_trace"):
                show_investigation_trace(value)
    else:
        # Release full width automatically when no graph/timeline exists.
        if value.get("git_checks"):
            show_git_checks(
                value.get("git_checks") or [], evidence_by_id, evidence_index, relation_levels,
            )
        if catalog:
            render_evidence_drawer(
                catalog,
                relation_levels,
                state_prefix=anchor_prefix,
                anchor_prefix=anchor_prefix,
                heading="原文查证抽屉" if evidence_only else "统一原文核验抽屉",
                wide_mode=True,
                projector_mode=projector_mode,
            )
        else:
            cited = displayed_evidence_ids(value)
            sources = Counter(source_kind_label(e) for e in value["evidence"]
                              if e["evidence_id"] in cited)
            if sources:
                st.caption(
                    "证据来源：" + " · ".join(f"{k} {cnt} 段" for k, cnt in sources.items())
                )
        if value.get("investigation_trace"):
            show_investigation_trace(value)

    # Bottom folded full-repo coverage gaps (substantive strings already shown in Direct Answer)
    show_gaps(
        value["gaps"],
        instance=anchor_prefix,
        full_history=full_history,
        expanded=False,
        skip_strings=True,
        hide_json=projector_mode,
    )
    if not projector_mode:
        with st.expander("本次查询详情", key=f"{anchor_prefix}details", on_change="rerun") as panel:
            if panel is not None and panel.open:
                st.download_button(
                    "下载完整查询记录", json.dumps(value, ensure_ascii=False),
                    mime="application/json", file_name="historykg-query.json",
                    key=f"{anchor_prefix}query-download", on_click="ignore",
                )
                st.json({**value, "gaps": value["gaps"][:50]}, expanded=False)


def show_ab_summary(kg_result, text_result):
    """Show side-by-side telemetry table + grouped bar chart for live A/B comparison."""
    def _stats(res):
        usage = res.get("usage") or {}
        tok = int(usage.get("prompt_tokens", 0) or 0) + int(usage.get("completion_tokens", 0) or 0)
        sg = res.get("graph_subgraph") or {}
        trace = res.get("investigation_trace") or []
        cited = {
            eid for c in res.get("claims", []) for eid in c.get("evidence_ids", [])
        }
        return {
            "耗时": duration_text((res.get("timings_ms") or {}).get("total")),
            "步数": f"{len(trace)} 步",
            "子图规模": f"{len(sg.get('nodes') or [])} 实体 / {len(sg.get('edges') or [])} 关系",
            "逐字引文": f"{len(cited)} 条",
            "Token": f"{tok:,}" if tok else "未记录",
        }

    st.divider()
    st.subheader("同题双臂现场对照（图谱臂 vs 文本对照臂）")
    kg_s, tx_s = _stats(kg_result), _stats(text_result)
    chart = ab_comparison_chart(kg_result, text_result)
    if chart is not None:
        st.altair_chart(chart, width="stretch", theme=None)
    st.table([
        {"对照臂": "图谱臂（kg_agent · 含 Neo4j）", **kg_s},
        {"对照臂": "文本对照臂（text_agent · 无图谱）", **tx_s},
    ])


def show_job(job):
    job = BuildJob_v1.model_validate(job).model_dump(mode="json")
    status, stage = job["status"], job["stage"]
    st.subheader(f"{job['repo']} · {STATUS_NAMES[status]}")
    st.write(f"当前阶段：{STAGE_NAMES[stage]}")
    completed = job.get("completed_stages", [])
    if completed:
        st.write("已完成：" + " → ".join(STAGE_NAMES[s] for s in completed))
    if status in {"ready", "partial"}:
        st.success("已有可查询数据。回答受下列已采范围限制。")
    elif status in {"failed", "blocked"}:
        st.error("尚未发布可查询数据。" if status == "failed"
                 else "当前任务暂停，尚未发布可查询数据。")
    elif status == "unsupported":
        st.warning("当前仅支持可读取的公开 GitHub Python 仓库。")
    else:
        st.info("任务仍在运行；页面只读取进度，刷新不会重新启动构建。")
    if job["coverage"]:
        st.markdown("**实际覆盖**")
        coverage = job["coverage"]
        labels = {"sources": "冻结来源", "complete_units": "完整讨论", "file_snapshots": "文件快照"}
        for column, (key, title) in zip(st.columns(3), labels.items(), strict=True):
            column.metric(title, coverage.get(key, "未汇总"))
        st.caption("覆盖本次自动限定的资料范围；同一文件的不同提交分别计为快照。")
        time_range = coverage.get("time_range", {})
        if time_range:
            st.caption(f"已采记录时间：{time_range.get('earliest') or '未知'} 至 "
                       f"{time_range.get('latest') or '未知'}")
        with st.expander("覆盖清单与采集上限"):
            st.json(coverage, expanded=False)
    if job["counts"]:
        with st.expander("阶段产出记录"):
            st.json(job["counts"], expanded=True)
    show_gaps(job["gaps"], instance=f"{job['job_id']}-",
              full_history=job["profile_version"] == "full_history_v1")
    if job["error"]:
        error = job["error"]
        message = error.get("message")
        if not message and error.get("code") == "stage_blocked":
            stage_name = STAGE_NAMES.get(error.get("stage"), error.get("stage") or "当前")
            message = (
                f"{stage_name}阶段已暂停"
                "（请检查侧边栏 API Key、接口余额或服务配置后点击「继续构建」）。"
            )
        st.error(message or error.get("code") or "后端返回了构建错误。")
    with st.expander("任务详情（诊断）"):
        # Local paths and backend connection configuration are not sent to the UI.
        st.json({k: job[k] for k in ("job_id", "dataset_id", "profile_version", "status",
                 "stage", "created_at", "updated_at", "usage", "resume_from")}, expanded=False)
    return status in {"ready", "partial"} and bool(job["dataset_id"])


def _replay_case_label(idx: int, response: dict) -> str:
    q = str((response.get("query") or {}).get("question") or "").strip()
    short = q[:11] + ("…" if len(q) > 11 else "") if q else f"示例 {idx + 1}"
    return f"案例 {idx + 1} · {short}"


def question_form(job, *, projector_mode: bool = False):
    its_core_examples = [
        ("为什么去掉 simplejson？", "决策原因"),
        ("PR #372 改了哪些文件？哪个正式版包含？", "改动追溯"),
        ("2.0.1 是哪天出的？", "版本发布"),
        ("为什么移除了 OAuth token 认证？", "假前提拒答"),
    ]
    its_agg_examples = [
        (
            "src/itsdangerous/signer.py 的 AST 导入依赖有哪些（它导入谁、谁导入它），"
            "哪些 PR 改过它？",
            "AST 依赖演化",
        ),
        (
            "历史上已经删除的 setup.py 在被移除前经历过哪些重要合并 PR，最终由哪个 PR 删除？",
            "已删文件周期",
        ),
        (
            "对比 2.2.0 与 2.1.2 两个正式版本，2.2.0 新增了哪些关键 PR 与核心改动？",
            "版本增量总账",
        ),
        (
            "https://github.com/pallets/flask/pull/5000 这个 PR 改了什么？",
            "越仓拦截",
        ),
    ]
    blinker_examples = [
        (
            "盘点 blinker 全仓 GitHub GraphQL 官方确认的 Closes 边与文本声称的 ClaimsToClose 边，"
            "指出差异及是否存在未合并却自称关闭的 PR？",
            "官方 Closes 审计",
        ),
        (
            "对比 1.9.0 与 1.8.2 两个正式版本，1.9.0 新增了哪些关键 PR 与主要变更？",
            "版本增量总账",
        ),
        (
            "src/blinker/base.py 在 AST 里导入了哪些模块、被哪些模块导入，近期哪些 PR 改过它？",
            "核心文件依赖",
        ),
        (
            "blinker 是否内置支持 Redis Pub/Sub 跨进程分布式信号广播？请给出冻结仓证据。",
            "Redis 假前提",
        ),
    ]

    answer_mode = st.radio(
        "查询模式",
        ["kg_agent", "fast", "evidence_only"],
        format_func={
            "kg_agent": "智能图谱查证（默认推荐）",
            "fast": "快速单轮回答",
            "evidence_only": "只查证据（可离线）",
        }.__getitem__,
        horizontal=True,
        key=f"{job['dataset_id']}-answer-mode",
        help=(
            "默认模式：沿 Neo4j 显式图谱导航并适度思考，按需精读完整原文与冻结 Git 补丁；"
            "快速模式保留单轮极速对照；只查证据严格零模型调用。"
        ),
    )
    with st.form("question_form"):
        question = st.text_input("想了解这个项目的哪段历史？", placeholder="用自然语言提问")
        submitted = st.form_submit_button("查询")

    kind = "search"
    compare_text = False
    if not projector_mode:
        with st.expander("查看已有时间线、依赖或版本关系"):
            kind = st.selectbox(
                "查询方式",
                ["search", "trace", "timeline", "dependencies", "compare"],
                format_func=lambda k: {
                    "search": "问答",
                    "trace": "关系追溯",
                    "timeline": "时间线",
                    "dependencies": "文件依赖",
                    "compare": "已采版本比较",
                }[k],
                key=f"{job['dataset_id']}-query-kind",
            )
            compare_text = st.checkbox(
                "同时运行文本对照臂（A/B 现场对比，仅智能图谱模式生效）",
                value=False,
                key=f"{job['dataset_id']}-ab-compare",
                help="对同一问题再跑一次无图谱 text_agent 对照臂，用于课堂现场直观比较。",
            )
    else:
        kind = st.session_state.get(f"{job['dataset_id']}-query-kind", "search")
        compare_text = bool(st.session_state.get(f"{job['dataset_id']}-ab-compare", False))

    chosen_question = None
    if submitted and question.strip():
        chosen_question = question.strip()
    if job.get("repo") == "pallets/itsdangerous":
        st.caption("讲稿核心演示题（点击即查）：")
        cols = st.columns(len(its_core_examples))
        for idx, (col, (ex_q, tag)) in enumerate(zip(cols, its_core_examples, strict=True)):
            if col.button(tag, key=f"demo-ex-{idx}", help=ex_q, width="stretch"):
                chosen_question = ex_q
        st.caption("图谱跨实体聚合与合规边界亮点题：")
        agg_cols = st.columns(len(its_agg_examples))
        for idx, (col, (ex_q, tag)) in enumerate(zip(agg_cols, its_agg_examples, strict=True)):
            if col.button(tag, key=f"demo-agg-{idx}", help=ex_q, width="stretch"):
                chosen_question = ex_q
    elif job.get("repo") == "pallets-eco/blinker":
        st.caption("Blinker 跨仓零代码迁移亮点题（点击即查）：")
        cols = st.columns(len(blinker_examples))
        for idx, (col, (ex_q, tag)) in enumerate(zip(cols, blinker_examples, strict=True)):
            if col.button(tag, key=f"demo-blinker-{idx}", help=ex_q, width="stretch"):
                chosen_question = ex_q

    if chosen_question:
        run_ab = compare_text and answer_mode == "kg_agent"
        spinner = (
            "正在同题运行图谱臂 + 文本对照臂，用于现场对比…"
            if run_ab
            else "沿 Neo4j 图谱逐步查证，并逐字核对冻结原文…"
            if answer_mode == "kg_agent"
            else "检索本机冻结证据并核对原文…"
        )
        with st.spinner(spinner):
            try:
                override = _current_llm_override()
                ask_kwargs = {"answer_mode": answer_mode}
                if override is not None:
                    ask_kwargs["llm_override"] = override
                result = backend.ask(job["dataset_id"], chosen_question, kind, **ask_kwargs)
                st.session_state["answer"] = (job["dataset_id"], result)
                if run_ab:
                    tx_kwargs = {"answer_mode": "text_agent"}
                    if override is not None:
                        tx_kwargs["llm_override"] = override
                    tx = backend.ask(job["dataset_id"], chosen_question, kind, **tx_kwargs)
                    st.session_state["ab_text_answer"] = (job["dataset_id"], tx)
                else:
                    st.session_state.pop("ab_text_answer", None)
            except ValueError as exc:
                st.warning(str(exc))
                st.session_state.pop("answer", None)
                st.session_state.pop("ab_text_answer", None)
            except Exception:
                st.error("查询调用失败，请由安装者检查服务连接或模型 API Key。")
                st.session_state.pop("answer", None)
                st.session_state.pop("ab_text_answer", None)

    saved = st.session_state.get("answer")
    if saved and saved[0] == job["dataset_id"]:
        ab_saved = st.session_state.get("ab_text_answer")
        full = job["profile_version"] == "full_history_v1"
        if ab_saved and ab_saved[0] == job["dataset_id"]:
            show_ab_summary(saved[1], ab_saved[1])
            tab_kg, tab_tx = st.tabs(["图谱臂结果（kg_agent）", "文本对照臂结果（text_agent）"])
            with tab_kg:
                show_result(
                    saved[1], instance="live-kg", full_history=full, repo=job.get("repo"),
                    projector_mode=projector_mode,
                )
            with tab_tx:
                show_result(
                    ab_saved[1], instance="live-tx", full_history=full, repo=job.get("repo"),
                    projector_mode=projector_mode,
                )
        else:
            show_result(
                saved[1], full_history=full, repo=job.get("repo"),
                projector_mode=projector_mode,
            )


def show_workspace(dataset, *, projector_mode: bool = False):
    """Switch cleanly between Q&A workbench (default) and zero-LLM Graph Explorer."""
    mode = st.segmented_control(
        "工作台模式",
        WORKSPACE_MODES,
        default=WORKSPACE_MODES[0],
        label_visibility="collapsed",
        key=f"{dataset['dataset_id']}-workspace-mode",
    ) or WORKSPACE_MODES[0]
    if mode == WORKSPACE_MODES[1]:
        show_explorer(dataset, projector_mode=projector_mode)
    else:
        question_form(dataset, projector_mode=projector_mode)


def _read_manifest_dataset(directory: str) -> dict:
    manifest = json.loads((Path(directory) / "manifest.json").read_text(encoding="utf-8"))
    return {
        "dataset_id": manifest["dataset_id"],
        "profile_version": manifest["profile_version"],
        "repo": manifest["repo"],
        "retrieved_at": manifest.get("retrieved_at"),
        "source_count": len(manifest["sources"]),
    }


NEW_REPO_OPTION = "+ 导入新仓库"
_LLM_WIDGET_SHADOW_KEYS = (
    ("llm-provider-preset", "_saved-llm-provider-preset"),
    ("llm-api-key", "_saved-llm-api-key"),
    ("llm-model-id", "_saved-llm-model-id"),
    ("llm-base-url", "_saved-llm-base-url"),
)


def _llm_state(widget_key: str, shadow_key: str, default: str = "") -> str:
    if widget_key in st.session_state:
        return str(st.session_state.get(widget_key) or "")
    if shadow_key in st.session_state:
        return str(st.session_state.get(shadow_key) or "")
    return default


def _current_llm_override() -> dict | None:
    """Return active session-scoped LLM provider override, or None to use local default config."""
    preset = (
        _llm_state("llm-provider-preset", "_saved-llm-provider-preset")
        or backend.DEFAULT_PROVIDER_PRESET
    )
    api_key = _llm_state("llm-api-key", "_saved-llm-api-key").strip()
    if preset == backend.LOCAL_DEFAULT_PRESET or not api_key:
        return None
    defaults = backend.LLM_PROVIDER_PRESETS.get(preset, {})
    return {
        "preset": preset,
        "api_key": api_key,
        "model_id": (
            _llm_state("llm-model-id", "_saved-llm-model-id") or defaults.get("model_id") or ""
        ).strip(),
        "base_url": (
            _llm_state("llm-base-url", "_saved-llm-base-url") or defaults.get("base_url") or ""
        ).strip(),
    }


def _render_llm_settings(*, projector_mode: bool = False):
    """Render sidebar session-only API provider & key selector (defaulting to DeepSeek)."""
    if projector_mode:
        # Snapshot widget values into non-widget shadow keys before unmounting the sidebar,
        # so toggling projector mode never discards the user's session API key.
        for widget_key, shadow_key in _LLM_WIDGET_SHADOW_KEYS:
            if widget_key in st.session_state:
                st.session_state[shadow_key] = st.session_state[widget_key]
        return
    presets = list(backend.LLM_PROVIDER_PRESETS.keys())
    for widget_key, shadow_key in _LLM_WIDGET_SHADOW_KEYS:
        if widget_key not in st.session_state and shadow_key in st.session_state:
            st.session_state[widget_key] = st.session_state[shadow_key]
    if "llm-provider-preset" not in st.session_state:
        st.session_state["llm-provider-preset"] = backend.DEFAULT_PROVIDER_PRESET
    prev_preset = st.session_state.get("_llm-prev-preset")
    cur_preset = st.session_state["llm-provider-preset"]
    if prev_preset != cur_preset:
        defaults = backend.LLM_PROVIDER_PRESETS.get(cur_preset, {})
        st.session_state["llm-model-id"] = defaults.get("model_id", "")
        st.session_state["llm-base-url"] = defaults.get("base_url", "")
        if prev_preset is not None:
            st.session_state["llm-api-key"] = ""
        st.session_state["_llm-prev-preset"] = cur_preset

    with st.sidebar:
        st.markdown("### 模型接口与 API Key")
        selected_preset = st.selectbox(
            "模型服务商",
            presets,
            key="llm-provider-preset",
            help="默认选中 DeepSeek；切换服务商会自动清空已填 Key 以防串用。",
        )
        defaults = backend.LLM_PROVIDER_PRESETS.get(selected_preset, {})
        if selected_preset != st.session_state.get("_llm-prev-preset"):
            st.session_state["llm-model-id"] = defaults.get("model_id", "")
            st.session_state["llm-base-url"] = defaults.get("base_url", "")
            st.session_state["llm-api-key"] = ""
            st.session_state["_llm-prev-preset"] = selected_preset
        disabled_fields = selected_preset == backend.LOCAL_DEFAULT_PRESET
        st.text_input(
            "API Key",
            type="password",
            key="llm-api-key",
            placeholder=defaults.get("placeholder", "输入 API Key"),
            disabled=disabled_fields,
            help="仅保存在当前浏览器会话内存中，绝不写入配置文件或硬盘。",
        )
        st.text_input(
            "模型名称",
            key="llm-model-id",
            placeholder=defaults.get("model_id") or "例如 deepseek-chat",
            disabled=disabled_fields,
        )
        if not disabled_fields:
            st.text_input(
                "接口地址（Base URL）",
                key="llm-base-url",
                placeholder="https://api.deepseek.com/v1（通常以 /v1 结尾）",
                help="支持任意 OpenAI 兼容接口（末尾通常带 /v1，自动拼接 /chat/completions）。",
            )
        for widget_key, shadow_key in _LLM_WIDGET_SHADOW_KEYS:
            if widget_key in st.session_state:
                st.session_state[shadow_key] = st.session_state[widget_key]
        active_key = str(st.session_state.get("llm-api-key") or "").strip()
        active_model = str(st.session_state.get("llm-model-id") or "").strip()
        if selected_preset == backend.LOCAL_DEFAULT_PRESET or not active_key:
            st.caption("当前状态：未填 Key，离线模式可直查；在线问答请填写 API Key。")
        else:
            st.success(f"已启用：{selected_preset} / {active_model or '未填模型'}")
        st.caption("密钥仅在当前会话内存中生效，不写入磁盘或缓存。")


def _render_new_repository_panel():
    """Render URL input form and live build tracker for importing a new GitHub Python repository."""
    existing = st.query_params.get("job")
    if not existing and "job_id" not in st.session_state:
        existing = os.environ.get("HISTORYKG_DEMO_JOB_ID")
    if existing and existing != st.session_state.get("job_id"):
        st.session_state["job_id"] = existing
        st.session_state.pop("answer", None)
    st.subheader("导入新 GitHub 仓库")
    st.caption(
        "输入公开 GitHub Python 仓库链接，系统将只读采集讨论、官方 API、"
        "Git 历史与静态 AST 依赖并构建图谱。"
        "中小仓库完整构建通常需 10–40 分钟，完成后可直接在本页问答与探查。"
    )
    with st.form("repository_form"):
        url = st.text_input("仓库链接", placeholder="https://github.com/owner/repository")
        submitted = st.form_submit_button("开始整理")
    if submitted:
        try:
            override = _current_llm_override()
            job = (
                backend.start(url.strip(), llm_override=override)
                if override is not None
                else backend.start(url.strip())
            )
            st.session_state["job_id"] = job["job_id"]
            st.query_params["job"] = job["job_id"]
            st.session_state.pop("answer", None)
        except (ValueError, ValidationError) as exc:
            msg = str(exc) if "接口地址" in str(exc) or "模型名称" in str(exc) else (
                "暂不支持此输入，请填写公开 GitHub Python 仓库链接。"
            )
            st.warning(msg)
        except Exception:
            st.error("构建服务暂不可用，请由安装者检查配置。")
    current_job()


def show_frozen_dataset(directory, *, projector_mode: bool = False):
    dirs = [directory]
    extra = os.environ.get("HISTORYKG_EXTRA_DATASET_DIRS", "")
    for item in extra.split(os.pathsep):
        cleaned = item.strip()
        if cleaned and cleaned not in dirs:
            dirs.append(cleaned)
    datasets = []
    for path in dirs:
        try:
            datasets.append(_read_manifest_dataset(path))
        except (OSError, ValueError, KeyError, TypeError):
            if path == directory:
                st.error("无法读取冻结数据的清单。请检查演示数据的位置。")
                return
    by_repo = {d["repo"]: d for d in datasets}
    repo_options = [*by_repo.keys(), NEW_REPO_OPTION]
    selected_repo = st.segmented_control(
        "切换仓库或导入新仓库",
        repo_options,
        default=datasets[0]["repo"],
        key="active-demo-repo",
    ) or datasets[0]["repo"]

    if selected_repo == NEW_REPO_OPTION:
        _render_new_repository_panel()
        return

    active = by_repo.get(selected_repo, datasets[0])
    st.subheader(active["repo"])
    frozen_at = active.get("retrieved_at")
    scope = (
        f"冻结于 {frozen_at[:10]} · {active['source_count']:,} 条来源"
        if frozen_at
        else f"{active['source_count']:,} 条冻结来源"
    )
    st.caption(scope)
    show_workspace(active, projector_mode=projector_mode)


@st.fragment(run_every="3s")
def current_job():
    job_id = st.session_state.get("job_id")
    if not job_id:
        return
    try:
        job = backend.get(job_id)
    except Exception:
        st.error("无法读取当前构建任务。请由安装者检查任务目录与服务配置。")
        return
    ready = show_job(job)
    if job["status"] in {"blocked", "failed"}:
        if st.button("继续构建", help="从后端已保存的阶段继续，不重新采集已完成资料。"):
            try:
                override = _current_llm_override()
                if override is not None:
                    backend.resume(job_id, llm_override=override)
                else:
                    backend.resume(job_id)
                st.rerun(scope="fragment")
            except Exception:
                st.error("恢复失败，请由安装者检查后端配置。")
    if ready:
        show_workspace(job, projector_mode=bool(st.session_state.get("projector-mode", False)))


def main():
    st.set_page_config(page_title="项目历史知识图谱", page_icon="🔎", layout="wide")
    st.markdown(WORKBENCH_CSS, unsafe_allow_html=True)

    # Compact two-row academic top header with Classroom Projector Mode switch.
    h_left, h_right = st.columns([5.2, 1.4], vertical_alignment="center")
    with h_left:
        st.markdown(
            '<div class="hk-topbar">'
            '<div class="hk-brand">'
            '<span class="hk-brand-title">HistoryKG</span>'
            '<span class="hk-brand-sub">'
            '开源项目演化知识图谱工作台 · 9 类实体 · 14 类有向关系</span>'
            '<span class="hk-brand-badge">五级证据 · 逐字 Unicode 核验</span>'
            '</div></div>',
            unsafe_allow_html=True,
        )
    with h_right:
        projector_mode = st.toggle(
            "教室投影模式",
            value=False,
            key="projector-mode",
            help="放大字号并隐藏诊断 JSON 与次要控件，适合教室大屏答辩。",
        )
    if projector_mode:
        st.markdown(PROJECTOR_CSS, unsafe_allow_html=True)

    replay_path = os.environ.get("HISTORYKG_REPLAY_FILE")
    if replay_path:
        try:
            replay = json.loads(Path(replay_path).read_text(encoding="utf-8"))
            mode = ("冻结真实结果重放" if replay.get("mode") == "real_public_query"
                    else "开发示例重放")
            st.warning(f"{mode} · 原响应保存时间：{replay['recorded_at']}")
            st.caption("本页展示保存的原始响应；当前不启动构建或模型查询。")
            job = BuildJob_v1.model_validate(replay["job"]).model_dump(mode="json")
            queries = replay.get("queries") or []
            for response in queries:
                if response["dataset_id"] != job["dataset_id"]:
                    raise ValueError("重放数据版本不一致")
            if job["status"] in {"ready", "partial"} and job.get("dataset_id") and queries:
                # Capsule switcher: render 1 selected case at a time (no 310 vertical expanders).
                indices = list(range(len(queries)))
                selected_idx = st.segmented_control(
                    "选择离线回放案例",
                    indices,
                    default=0,
                    format_func=lambda i: _replay_case_label(i, queries[i]),
                    key="replay-case-selector",
                )
                if selected_idx is None:
                    selected_idx = 0
                show_result(
                    queries[selected_idx],
                    instance=f"replay-{selected_idx}",
                    full_history=job["profile_version"] == "full_history_v1",
                    repo=job.get("repo"),
                    projector_mode=projector_mode,
                )
                if not projector_mode:
                    with st.expander("冻结构建作业摘要", expanded=False):
                        show_job(job)
            else:
                show_job(job)
            if not projector_mode:
                with st.expander("冻结响应来源记录"):
                    st.json(replay.get("provenance", {}), expanded=False)
        except (KeyError, ValueError, OSError, ValidationError):
            st.error("冻结结果文件无法核验，请由安装者检查备份。")
        return

    _render_llm_settings(projector_mode=projector_mode)

    frozen_directory = os.environ.get("HISTORYKG_DEMO_DATASET_DIR")
    if frozen_directory:
        show_frozen_dataset(frozen_directory, projector_mode=projector_mode)
        return
    _render_new_repository_panel()


if __name__ == "__main__":
    main()
