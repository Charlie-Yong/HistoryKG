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
from app.explorer import show_explorer
from app.graph_canvas import normalize_subgraph, render_graph_html
from app.visuals import (
    RELATION_LEVELS,
    RELATION_NAMES,
    TOOL_LABELS,
    chain_chart,
    duration_text,
    evidence_badge_html,
    evidence_badge_text,
    evidence_card_label,
    focus_lookup_paths,
    format_claim_markdown,
    label,
    mode_label,
    ordered_paths,
    path_evidence,
    relation_evidence_levels,
    source_kind_label,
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
[data-testid="stMainBlockContainer"],
.block-container {
    padding-top: 1.25rem !important;
    padding-bottom: 2.2rem !important;
    padding-left: 2rem !important;
    padding-right: 2rem !important;
    max-width: 1360px !important;
}
.hk-hero {
    background: linear-gradient(135deg, #F6FAFC 0%, #EDF5F9 60%, #F4F7FB 100%);
    border: 1px solid #D7E4EE;
    border-radius: 16px;
    padding: 15px 22px 13px 22px;
    margin-bottom: 14px;
}
.hk-eyebrow {
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: #175CD3;
    margin-bottom: 4px;
}
.hk-title {
    font-size: 1.6rem;
    font-weight: 800;
    color: #102A43;
    line-height: 1.2;
    margin: 0 0 6px 0;
}
.hk-sub {
    font-size: 0.9rem;
    color: #486581;
    margin: 0;
}
.hk-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    padding: 9px 14px;
    background: #F8FAFC;
    border: 1px solid #DCE5EC;
    border-radius: 11px;
    margin: 6px 0 12px 0;
}
.hk-pill {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 700;
}
.hk-pill-teal {
    background: #E6F7F4;
    color: #087A6B;
    border: 1px solid #B5E6DD;
}
.hk-strip-text {
    font-size: 0.86rem;
    color: #334E68;
}
[data-testid="stMetric"] {
    background: #FAFCFD;
    border: 1px solid #E1EAEF;
    border-radius: 12px;
    padding: 9px 11px !important;
    overflow: hidden;
}
[data-testid="stMetricValue"] p {
    font-size: 1.16rem !important;
    line-height: 1.28 !important;
    white-space: nowrap !important;
    color: #102A43 !important;
}
[data-testid="stMetricValue"] .stMarkdownEllipsis {
    overflow: visible !important;
}
[data-testid="stMetricLabel"] p {
    font-size: 0.78rem !important;
    font-weight: 600 !important;
    color: #486581 !important;
}
[data-testid="stMetricDelta"] {
    font-size: 0.74rem !important;
}
</style>"""


def show_gaps(gaps, *, instance, full_history=False):
    if gaps:
        with st.expander(f"覆盖缺口与限制（{len(gaps)}）", expanded=True):
            reasons = Counter(g.get("reason", "其他记录") for g in gaps if isinstance(g, dict))
            names = {"explicit_reference_over_limit": "关联讨论超出本次采集上限",
                     "external_project": "涉及其他项目", "out_of_scope": "超出本次范围",
                     "issue_timeline_unread": "Issue事件记录未完整读取",
                     "release_reachability_unknown": "尚未确认提交可达的版本",
                     "external_or_unresolved": "外部依赖或尚未解析的导入",
                     "import_target_not_collected": "未采集的导入目标文件",
                     "unresolved_subject": "主体尚未唯一确定",
                     "ast_parse_failed": "历史源码未通过静态解析",
                     "explicit_reference_unavailable": "本次公开清单未包含引用编号"}
            if full_history:
                names["explicit_reference_over_limit"] = names["explicit_reference_unavailable"]
            for reason, count in reasons.items():
                st.write(f"{names.get(reason, reason)}：{count} 项")
            for gap in gaps:
                if isinstance(gap, str):
                    st.write(format_claim_markdown(gap))
            if reasons:
                with st.expander("逐项缺口详情", key=f"{instance}gaps", on_change="rerun") as panel:
                    if panel.open:
                        details = [g for g in gaps if isinstance(g, dict)]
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


def show_evidence_details(item, relation_levels):
    badges = evidence_badge_html(item, relation_levels)
    if badges:
        st.markdown(badges, unsafe_allow_html=True)
    if item.get("url"):
        st.markdown(f"原始来源：{item['url']}")
    st.code(item["quote"], language=None, wrap_lines=True)
    if item.get("context_note"):
        st.caption(f"上下文：{item['context_note']}")
    if item.get("url"):
        st.link_button("打开 GitHub 原始来源", item["url"])
    if item.get("detail_url") and item["detail_url"] != item.get("url"):
        st.link_button("核对对应的版本或提交", item["detail_url"])
    st.caption(f"逐字区间 [{item['start']}, {item['end']}) · Unicode 字符")
    if item.get("author") or item.get("time"):
        st.caption(f"作者：{item.get('author') or '未知'} · "
                   f"时间：{item.get('time') or '未知'}")
    st.caption(f"证据编号：{item['evidence_id']} · 来源编号：{item['source_id']}")
    st.caption(f"冻结数据版本：{item['dataset_id']}")


def show_evidence(evidence, *, title="补充原文证据", anchor_prefix="",
                  relation_levels=None, anchors_shown=None):
    if not evidence:
        return
    anchors_shown = anchors_shown if anchors_shown is not None else set()
    with st.expander(f"{title}（{len(evidence)}）", expanded=False):
        rows = list(enumerate(evidence, 1))
        if len(rows) > 20:
            selected = st.selectbox(
                "查看其余证据", [None, *[number for number, _ in rows]],
                format_func=lambda n: f"证据 {n}" if n else "请选择",
                key=f"{anchor_prefix}extra-evidence",
            )
            rows = rows if selected is None else [(selected, evidence[selected - 1])]
        for number, item in rows:
            if number not in anchors_shown:
                st.markdown(f'<a id="{anchor_prefix}evidence-{number}"></a>',
                            unsafe_allow_html=True)
                anchors_shown.add(number)
            badge = evidence_badge_text(item, relation_levels) or "[冻结原文]"
            with st.expander(
                f"证据 {number} · {badge} · {evidence_card_label(item)}", expanded=number == 1
            ):
                show_evidence_details(item, relation_levels)


def show_claim_evidence(ids, evidence_index, evidence_by_id, relation_levels,
                        anchor_prefix, anchors_shown):
    visible = [evidence_index[eid] for eid in dict.fromkeys(ids) if eid in evidence_index]
    if not visible:
        st.caption("未返回可定位证据")
        return
    links = evidence_links(ids, evidence_index, anchor_prefix)
    if links:
        st.markdown(links)
    for number in visible:
        if number not in anchors_shown:
            st.markdown(f'<a id="{anchor_prefix}evidence-{number}"></a>',
                        unsafe_allow_html=True)
            anchors_shown.add(number)
        item = evidence_by_id[evidence_index_inverse(evidence_index, number)]
        badge = evidence_badge_text(item, relation_levels) or "[冻结原文]"
        with st.expander(
            f"展开证据 {number} · {badge} · {evidence_card_label(item)}", expanded=False
        ):
            show_evidence_details(item, relation_levels)


def evidence_index_inverse(evidence_index, number):
    return next(eid for eid, value in evidence_index.items() if value == number)


def show_git_checks(checks, evidence_by_id, evidence_index, relation_levels):
    if not checks:
        return []
    cited = []
    with st.expander(f"候选提交的 Git 核验（{len(checks)} 项）", expanded=False):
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
            label = f"{TOOL_LABELS.get(name, name)} × {count}"
            if failures[name]:
                label += f"（{failures[name]} 次报错）"
            labels.append(f'<span class="hk-strip-text">{escape(label)}</span>')
        st.markdown(
            '<div class="hk-strip"><span class="hk-pill hk-pill-teal">'
            f'工具调用 {len(calls)} 次</span>{"".join(labels)}</div>',
            unsafe_allow_html=True,
        )
    with st.expander(
        f"查证轨迹 · {len(trace)} 步 / {tool_rounds} 轮工具",
        expanded=False,
    ):
        st.caption("每轮可调用多个工具。下方按各次返回计数，画布合并同名引用、补齐关系两端，并按起点、关系和终点去重。")
        for row in trace:
            step = row.get("step", "?")
            title = row.get("thought_summary") or (
                "整理并逐字核验答案" if not row.get("tool_calls") else "继续查证"
            )
            with st.container(border=True):
                st.markdown(f"**第 {step} 步** · {title}")
                calls = row.get("tool_calls") or []
                if not calls:
                    st.caption("本轮未调用工具，仅整理已读证据。")
                for call in calls:
                    tool = escape(call.get("tool", ""))
                    args = tool_argument_text(tool, call.get("args") or {})
                    st.markdown(
                        f"`{TOOL_LABELS.get(tool, tool)}` · `{tool}`  "
                        f"<span style='color:#667085'>{escape(args)}</span>",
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
    # For dependencies show both directions around the same file, when available.
    first = examples[0]
    if selected == "Imports":
        reverse = next((edge for edge in examples if edge["to"] == first["from"]), None)
        if reverse:
            examples = [first, reverse]
    for edge in examples[:2]:
        st.text(f"{names[edge['from']]} → {edge['cn_name']} → {names[edge['to']]}")


def show_relation_card(value, subgraph, evidence_index, anchor_prefix, relation_levels):
    kind = value["query"].get("kind")
    filters = value["query"].get("filters") or {}
    requested_mode = filters.get("answer_mode")
    title = (
        "文件依赖图"
        if kind == "dependencies"
        else "版本变化关系"
        if kind == "compare"
        else "Neo4j 关系路径图"
    )
    paths = value["paths"]
    if not paths and not (subgraph["nodes"] or subgraph["edges"]):
        st.subheader("证据来源")
        cited = displayed_evidence_ids(value)
        sources = Counter(source_kind_label(e) for e in value["evidence"]
                          if e["evidence_id"] in cited)
        if sources:
            st.write(" · ".join(f"{kind} {count} 段" for kind, count in sources.items()))
            st.caption("本次未返回关系图。展开引文可核对原文和出处。")
        else:
            st.caption("本次没有可展示的关系或引用。")
        return []

    st.subheader(title if paths else "本次子图")
    if subgraph["nodes"] or subgraph["edges"]:
        mode_note = " · 离线查证" if requested_mode in {"evidence", "evidence_only"} else ""
        st.caption(
            f"当前图中 {subgraph['node_count']} 个实体 · {subgraph['edge_count']} 条关系"
            f"{mode_note}。图中只展示本次返回的关系，逐项依据见回答引文。"
        )
        if subgraph["edges"]:
            show_relation_examples(subgraph, anchor_prefix)
        html = render_graph_html(subgraph, height=520, title=title)
        st.iframe(html, width="stretch", height=520)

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
        index = st.selectbox("选择关系链", range(len(paths)),
                             format_func=lambda i: f"关系链 {i + 1} · "
                             f"{len(paths[i].get('relation_ids', []))} 条关系",
                             key=f"{anchor_prefix}path")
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
            st.caption("这条链展示已知关联。答案依据请查看结论卡片的引用。")
    chart = chain_chart(path)
    if chart is not None:
        with st.expander("线性路径视图（Altair）", expanded=False):
            st.altair_chart(chart, width="stretch", theme=None,
                            key=f"{anchor_prefix}chain-{index}", alt="知识图谱关系链")
    entities = {entity["id"]: entity for entity in path.get("entities", [])}
    all_evidence = []
    for relation in path.get("relations", []):
        left, right = relation["from_id"], relation["to_id"]
        rel_kind = relation["type"]
        rel_cn = RELATION_NAMES.get(rel_kind, rel_kind)
        st.write(
            f"{label(entities.get(left, {}), left)} → **{rel_cn}**"
            f" → {label(entities.get(right, {}), right)}"
        )
        strength = RELATION_LEVELS.get(rel_kind, "图谱关系")
        citations = evidence_links(relation.get("evidence_ids", []), evidence_index, anchor_prefix)
        st.markdown(
            f"`{rel_kind}` · [{strength}] · {citations}"
            if citations else f"`{rel_kind}` · [{strength}]"
        )
        all_evidence.extend(relation.get("evidence_ids", []))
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
    page_size = 12
    page = 0
    if len(timeline) > page_size:
        page = st.selectbox("事件区间", range((len(timeline) + page_size - 1) // page_size),
                            format_func=lambda p: f"{p * page_size + 1}–"
                            f"{min((p + 1) * page_size, len(timeline))} / {len(timeline)}",
                            key=f"{anchor_prefix}timeline-page")
    events = timeline[page * page_size:(page + 1) * page_size]
    entities = {e["id"]: e for path in value["paths"] for e in path.get("entities", [])}
    entities.update({e["id"]: e for e in value.get("timeline_entities", [])})
    rows = []
    ids = []
    for event in events:
        left, right = event["from_id"], event["to_id"]
        ids.extend(event["evidence_ids"])
        rows.append({
            "时间": event["occurred_at"], "事件类型": event["type"],
            "起点": label(entities.get(left, {}), left),
            "终点": label(entities.get(right, {}), right),
            "证据": "、".join(str(evidence_index[eid]) for eid in event["evidence_ids"]
                            if eid in evidence_index),
        })
    st.table(rows)
    links = evidence_links(ids, evidence_index, anchor_prefix)
    if links:
        st.markdown(links)
    return ids


def show_result(result, *, instance="live", full_history=False, repo=None):
    value = QueryResult_v1.model_validate(result).model_dump(mode="json")
    anchor_prefix = hashlib.sha256(json.dumps(
        [instance, value["dataset_id"], value["query"], value.get("run_id")],
        sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16] + "-"
    status = value["status"]
    evidence = value["evidence"]
    query_filters = value["query"].get("filters") or {}
    evidence_only = query_filters.get("answer_mode") in {"evidence", "evidence_only"}
    if evidence_only:
        value["paths"] = focus_lookup_paths(
            value["paths"], value["query"], focus_ids=value.get("focus_seed_ids") or ()
        )
    evidence_index = {item["evidence_id"]: index for index, item in enumerate(evidence, 1)}
    evidence_by_id = {item["evidence_id"]: item for item in evidence}
    relation_levels = relation_evidence_levels(value.get("paths", []))
    anchors_shown = set()
    citation_ids = list(value.get("lookup_evidence_ids", []))
    value["paths"] = ordered_paths(value["paths"], value["claims"], evidence)
    subgraph = normalize_subgraph(value.get("graph_subgraph"), value["paths"])
    has_graph = bool(value["paths"] or subgraph["nodes"])
    has_visual = has_graph or bool(value.get("timeline"))
    st.divider()
    with st.container(border=True):
        st.caption("你的问题")
        st.write(format_claim_markdown(value["query"].get("question") or "查询结果"))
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
        if has_visual:
            st.markdown(f"[跳到交互图谱](#{anchor_prefix}visual)")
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
    if value.get("investigation_trace"):
        show_investigation_trace(value)
    answer, visual = st.columns([5, 5], gap="medium")
    with answer:
        st.subheader("原文查证" if evidence_only else "回答")
        if evidence_only:
            st.caption("实时检索本机冻结数据。请沿关系链查看原文，再判断它支持什么结论。")
        external = any(
            isinstance(gap, dict) and gap.get("reason") == "external_project"
            for gap in value.get("gaps", [])
        ) and status == "unsupported"
        status_text = {
            "ok": "已找到可核对的记录" if evidence_only else "查询已返回",
            "empty": "本次数据范围未返回可支持答案的记录",
            "unsupported": (
                "超出冻结仓库范围，已停止查证"
                if external else "当前资料或功能暂不支持这次请求"
            ),
            "error": "查询服务失败",
        }[status]
        {"ok": st.success, "empty": st.info, "unsupported": st.warning, "error": st.error}[
            status
        ](status_text)
        if external:
            covered_repo = repo if repo == "pallets-eco/blinker" else "pallets/itsdangerous"
            st.warning(
                f"当前冻结数据只覆盖 {covered_repo}。其他仓库无法核验，"
                "为避免编造，本次不输出猜测性结论。"
            )
        if value["error"]:
            if value["error"].get("code") == "provider_balance_exhausted":
                st.warning("DeepSeek 余额不足。本次查询已暂停。")
            elif value["error"].get("code") in {"provider_auth_failed", "missing_deepseek_api_key"}:
                st.warning("DeepSeek 凭据不可用。更新本机配置后可重试。")
            else:
                st.caption("请稍后重试，或检查检索、图数据库和模型配置。")
            if not evidence_only and value["error"].get("run_id"):
                st.info("可以切换到「只查证据」后再次提交本题。")
        for n, claim in enumerate(value["claims"], 1):
            with st.container(border=True):
                st.caption(f"结论 {n:02d}")
                st.write(format_claim_markdown(claim["text"]))
                ids = claim.get("evidence_ids", [])
                citation_ids.extend(ids)
                show_claim_evidence(
                    ids, evidence_index, evidence_by_id, relation_levels, anchor_prefix,
                    anchors_shown,
                )
        if evidence_only and not value["claims"]:
            lookup_ids = value.get("lookup_evidence_ids") or [
                item["evidence_id"] for item in evidence[:8]
            ]
            citation_ids.extend(lookup_ids)
            with st.container(border=True):
                st.caption("检索命中原文")
                show_claim_evidence(
                    lookup_ids, evidence_index, evidence_by_id, relation_levels,
                    anchor_prefix, anchors_shown,
                )
    with visual, st.container(border=True):
        if has_visual:
            st.markdown(f'<a id="{anchor_prefix}visual"></a>', unsafe_allow_html=True)
        if value.get("timeline"):
            citation_ids.extend(show_timeline(value, evidence_index, anchor_prefix))
            if has_graph:
                with st.expander("查看关联路径"):
                    citation_ids.extend(
                        show_relation_card(
                            value, subgraph, evidence_index, anchor_prefix, relation_levels
                        )
                    )
        else:
            citation_ids.extend(
                show_relation_card(value, subgraph, evidence_index, anchor_prefix, relation_levels)
            )
        citation_ids.extend(
            show_git_checks(
                value.get("git_checks") or [], evidence_by_id, evidence_index,
                relation_levels,
            )
        )
    shown = set(citation_ids)
    supplemental = [
        item for item in evidence if item["evidence_id"] not in shown
    ]
    show_evidence(
        supplemental, title="补充原文证据", anchor_prefix=anchor_prefix,
        relation_levels=relation_levels, anchors_shown=anchors_shown,
    )
    show_gaps(value["gaps"], instance=anchor_prefix, full_history=full_history)
    with st.expander("本次查询详情", key=f"{anchor_prefix}details", on_change="rerun") as panel:
        if panel.open:
            st.download_button(
                "下载完整查询记录", json.dumps(value, ensure_ascii=False), mime="application/json",
                file_name="historykg-query.json", key=f"{anchor_prefix}query-download",
                on_click="ignore",
            )
            st.json({**value, "gaps": value["gaps"][:50]}, expanded=False)


def show_ab_summary(kg_result, text_result):
    """Show side-by-side telemetry summary when user enabled live A/B comparison."""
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
        st.error(error.get("message") or error.get("code") or "后端返回了构建错误。")
    with st.expander("任务详情（诊断）"):
        # Local paths and backend connection configuration are not sent to the UI.
        st.json({k: job[k] for k in ("job_id", "dataset_id", "profile_version", "status",
                 "stage", "created_at", "updated_at", "usage", "resume_from")}, expanded=False)
    return status in {"ready", "partial"} and bool(job["dataset_id"])


def question_form(job):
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

    chosen_question = None
    if submitted and question.strip():
        chosen_question = question.strip()
    if job.get("repo") == "pallets/itsdangerous":
        st.caption("快速演示示例（点击直接提问）：")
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
        st.caption("Blinker 跨仓零代码迁移亮点题（点击直接提问）：")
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
                result = backend.ask(
                    job["dataset_id"], chosen_question, kind, answer_mode=answer_mode
                )
                st.session_state["answer"] = (job["dataset_id"], result)
                if run_ab:
                    tx = backend.ask(
                        job["dataset_id"], chosen_question, kind, answer_mode="text_agent"
                    )
                    st.session_state["ab_text_answer"] = (job["dataset_id"], tx)
                else:
                    st.session_state.pop("ab_text_answer", None)
            except Exception:
                st.error("查询调用失败，请由安装者检查服务连接。")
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
                )
            with tab_tx:
                show_result(
                    ab_saved[1], instance="live-tx", full_history=full, repo=job.get("repo"),
                )
        else:
            show_result(saved[1], full_history=full, repo=job.get("repo"))


def show_workspace(dataset):
    """Switch cleanly between Q&A workbench (default) and zero-LLM Graph Explorer."""
    mode = st.segmented_control(
        "工作台模式",
        WORKSPACE_MODES,
        default=WORKSPACE_MODES[0],
        label_visibility="collapsed",
        key=f"{dataset['dataset_id']}-workspace-mode",
    ) or WORKSPACE_MODES[0]
    if mode == WORKSPACE_MODES[1]:
        show_explorer(dataset)
    else:
        question_form(dataset)


def _read_manifest_dataset(directory: str) -> dict:
    manifest = json.loads((Path(directory) / "manifest.json").read_text(encoding="utf-8"))
    return {
        "dataset_id": manifest["dataset_id"],
        "profile_version": manifest["profile_version"],
        "repo": manifest["repo"],
        "retrieved_at": manifest.get("retrieved_at"),
        "source_count": len(manifest["sources"]),
    }


def show_frozen_dataset(directory):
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
    active = datasets[0]
    if len(datasets) > 1:
        by_repo = {d["repo"]: d for d in datasets}
        selected_repo = st.segmented_control(
            "切换已载入的冻结仓库",
            list(by_repo.keys()),
            default=datasets[0]["repo"],
            key="active-demo-repo",
        ) or datasets[0]["repo"]
        active = by_repo[selected_repo]
    st.subheader(active["repo"])
    frozen_at = active.get("retrieved_at")
    scope = (
        f"冻结于 {frozen_at[:10]} · {active['source_count']:,} 条来源"
        if frozen_at
        else f"{active['source_count']:,} 条冻结来源"
    )
    st.caption(scope)
    show_workspace(active)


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
                backend.resume(job_id)
                st.rerun(scope="fragment")
            except Exception:
                st.error("恢复失败，请由安装者检查后端配置。")
    if ready:
        show_workspace(job)


def main():
    st.set_page_config(page_title="项目历史知识图谱", page_icon="🔎", layout="wide")
    st.markdown(WORKBENCH_CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="hk-hero">'
        '<div class="hk-eyebrow">HISTORYKG · 开源项目演化知识图谱</div>'
        '<div class="hk-title">项目历史知识图谱工作台</div>'
        '<p class="hk-sub">'
        '9 类实体 · 14 类有向关系 · 五级证据分层 · 逐字 Unicode 引文核验 · 支持零费用离线直览 Neo4j'
        '</p>'
        '</div>',
        unsafe_allow_html=True,
    )
    replay_path = os.environ.get("HISTORYKG_REPLAY_FILE")
    if replay_path:
        try:
            replay = json.loads(Path(replay_path).read_text(encoding="utf-8"))
            mode = ("冻结真实结果重放" if replay.get("mode") == "real_public_query"
                    else "开发示例重放")
            st.warning(f"{mode} · 原响应保存时间：{replay['recorded_at']}")
            st.caption("本页展示保存的原始响应；当前不启动构建或模型查询。")
            job = BuildJob_v1.model_validate(replay["job"]).model_dump(mode="json")
            if show_job(job):
                for index, response in enumerate(replay["queries"]):
                    if response["dataset_id"] != job["dataset_id"]:
                        raise ValueError("重放数据版本不一致")
                    show_result(response, instance=f"replay-{index}",
                                full_history=job["profile_version"] == "full_history_v1",
                                repo=job.get("repo"))
            with st.expander("冻结响应来源记录"):
                st.json(replay.get("provenance", {}), expanded=False)
        except (KeyError, ValueError, OSError, ValidationError):
            st.error("冻结结果文件无法核验，请由安装者检查备份。")
        return
    frozen_directory = os.environ.get("HISTORYKG_DEMO_DATASET_DIR")
    if frozen_directory:
        show_frozen_dataset(frozen_directory)
        return
    existing = st.query_params.get("job")
    if not existing and "job_id" not in st.session_state:
        existing = os.environ.get("HISTORYKG_DEMO_JOB_ID")
    if existing and existing != st.session_state.get("job_id"):
        st.session_state["job_id"] = existing
        st.session_state.pop("answer", None)
    with st.form("repository_form"):
        url = st.text_input("仓库链接", placeholder="https://github.com/owner/repository")
        submitted = st.form_submit_button("开始整理")
    if submitted:
        try:
            job = backend.start(url.strip())
            st.session_state["job_id"] = job["job_id"]
            st.query_params["job"] = job["job_id"]
            st.session_state.pop("answer", None)
        except (ValueError, ValidationError):
            st.warning("暂不支持此输入，请填写公开 GitHub Python 仓库链接。")
        except Exception:
            st.error("构建服务暂不可用，请由安装者检查配置。")
    current_job()


if __name__ == "__main__":
    main()
