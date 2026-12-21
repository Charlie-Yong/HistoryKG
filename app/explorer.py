"""Zero-LLM interactive Neo4j graph explorer cockpit for HistoryKG workbench."""

from __future__ import annotations

from collections import defaultdict
from html import escape

import streamlit as st

from app import backend
from app.answer_components import (
    developer_progress_bars_html,
    render_evidence_drawer,
)
from app.graph_canvas import normalize_subgraph, render_graph_cockpit, render_graph_html
from app.visuals import (
    DECISION_STATUS_LABELS,
    ROLE_NAMES,
    build_evidence_catalog,
    closure_audit_comparison_chart,
    decision_status_chart,
    developer_role_chart,
    entity_distribution_chart,
    format_claim_markdown,
    pr_merge_timeline_chart,
    relation_distribution_chart,
    relation_evidence_levels,
    release_timeline_chart,
    top_files_hotspot_chart,
)

EXPLORER_VIEWS = [
    "全图总览",
    "官方关闭审计",
    "版本增量总账",
    "文件 AST 与演化",
    "开发者与决策",
]


@st.cache_data(ttl=120, show_spinner=False)
def _cached_explore(
    dataset_id: str,
    entity_ref: str | None = None,
    scope: str | None = None,
    pattern: str | None = None,
    since_ref: str | None = None,
    offset: int = 0,
) -> dict:
    return backend.explore(
        dataset_id,
        entity_ref=entity_ref,
        scope=scope,
        pattern=pattern,
        since_ref=since_ref,
        offset=offset,
    )


def _render_subgraph_from_item(item: dict, *, title: str, height: int = 470, focus_ref=None):
    """Legacy iframe helper preserved for `app/public_demo.py`."""
    sg = normalize_subgraph({
        "nodes": item.get("graph_nodes") or [],
        "edges": item.get("graph_edges") or [],
    })
    if not sg["nodes"] and not sg["edges"]:
        st.info("该实体当前视图没有可绘制的显式子图边。")
        return
    html = render_graph_html(
        sg, height=height, title=title, focus_ref=focus_ref or item.get("entity"),
    )
    st.iframe(html, width="stretch", height=height)


def _status_pill_html(status: str | None) -> str:
    key = str(status or "unknown")
    cn, fg, bg = DECISION_STATUS_LABELS.get(key, (key, "#475569", "#F1F5F9"))
    return (
        f'<span style="display:inline-block;padding:1px 8px;border-radius:999px;'
        f'background:{bg};color:{fg};border:1px solid {fg}33;font-size:11.5px;'
        f'font-weight:700;">{escape(cn)} ({escape(key)})</span>'
    )


def _apply_explorer_selection(sel, state_prefix: str, total_passages: int):
    if not isinstance(sel, dict):
        return
    ts_key = f"{state_prefix}last-sel-ts"
    ts = sel.get("_ts")
    if ts is not None and st.session_state.get(ts_key) == ts:
        return
    if ts is not None:
        st.session_state[ts_key] = ts
    if sel.get("layout"):
        st.session_state[f"{state_prefix}layout"] = sel["layout"]
    kind = sel.get("kind")
    focus_key = f"{state_prefix}graph-focus"
    edge_key = f"{state_prefix}graph-edge"
    active_key = f"{state_prefix}active-ev"
    if kind == "clear" or not sel.get("ref"):
        st.session_state.pop(focus_key, None)
        st.session_state.pop(edge_key, None)
        return
    nums = [n for n in (sel.get("evidence_numbers") or ()) if 1 <= n <= total_passages]
    if kind == "edge":
        label = f"{sel.get('edge_from')} → {sel.get('edge_type')} → {sel.get('edge_to')}"
        ek = sel.get("edge_key") or (
            f"{sel.get('edge_from')}|{sel.get('edge_type')}|{sel.get('edge_to')}"
        )
        st.session_state[edge_key] = ek
    else:
        label = str(sel.get("ref"))
        st.session_state.pop(edge_key, None)
    st.session_state[focus_key] = {
        "ref": sel.get("ref"),
        "label": label,
        "evidence_numbers": nums,
    }
    if nums:
        st.session_state[active_key] = nums[0]


def _handle_graph_selection(res, state_prefix: str, total_passages: int):
    if res is None:
        return
    _apply_explorer_selection(getattr(res, "selection", None), state_prefix, total_passages)


def _make_explorer_graph_callback(comp_key: str, state_prefix: str, total_passages: int):
    def _cb():
        state = st.session_state.get(comp_key)
        sel = (
            state.get("selection")
            if isinstance(state, dict)
            else getattr(state, "selection", None)
        )
        _apply_explorer_selection(sel, state_prefix, total_passages)
    return _cb


def _render_graph_and_drawer(
    item: dict,
    *,
    state_prefix: str,
    title: str,
    height: int = 510,
    focus_ref: str | None = None,
    default_layout: str | None = None,
    drawer_heading: str = "联动原文核验抽屉",
    passages_override: list[dict] | None = None,
    projector_mode: bool = False,
):
    sg = normalize_subgraph({
        "nodes": item.get("graph_nodes") or [],
        "edges": item.get("graph_edges") or [],
    })
    passages = item.get("passages") or [] if passages_override is None else passages_override
    catalog_info = build_evidence_catalog({"evidence": passages})
    catalog = catalog_info["catalog"]
    rel_levels = relation_evidence_levels([], subgraph=sg, evidence=catalog)
    has_graph = bool(sg["nodes"] or sg["edges"])
    has_passages = bool(catalog)

    if not has_graph and not has_passages:
        st.info("该实体当前视图没有可绘制的显式子图边或挂接原文。")
        return

    saved_focus = st.session_state.get(f"{state_prefix}graph-focus")
    saved_edge = st.session_state.get(f"{state_prefix}graph-edge")
    selected_ref = (
        saved_focus.get("ref")
        if isinstance(saved_focus, dict) and not saved_edge
        else None
    )
    saved_layout = st.session_state.get(f"{state_prefix}layout") or default_layout
    graph_key = f"{state_prefix}graph"

    if has_graph and has_passages:
        g_col, d_col = st.columns([6.5, 3.5], gap="medium")
        with g_col:
            res = render_graph_cockpit(
                sg,
                key=graph_key,
                title=title,
                height=height,
                focus_ref=focus_ref or item.get("entity"),
                selected_ref=selected_ref,
                selected_edge_key=saved_edge,
                entity_evidence_map=catalog_info["entity_to_evidence"],
                evidence_index=catalog_info["evidence_index"],
                default_layout=saved_layout,
                projector_mode=projector_mode,
                on_selection_change=_make_explorer_graph_callback(
                    graph_key, state_prefix, len(catalog),
                ),
            )
            _handle_graph_selection(res, state_prefix, len(catalog))
        with d_col:
            render_evidence_drawer(
                catalog,
                rel_levels,
                state_prefix=state_prefix,
                heading=drawer_heading,
                focus_context=st.session_state.get(f"{state_prefix}graph-focus"),
                projector_mode=projector_mode,
            )
    elif has_graph:
        render_graph_cockpit(
            sg,
            key=graph_key,
            title=title,
            height=height,
            focus_ref=focus_ref or item.get("entity"),
            selected_ref=selected_ref,
            selected_edge_key=saved_edge,
            entity_evidence_map=catalog_info["entity_to_evidence"],
            evidence_index=catalog_info["evidence_index"],
            default_layout=saved_layout,
            projector_mode=projector_mode,
            on_selection_change=_make_explorer_graph_callback(graph_key, state_prefix, 0),
        )
    else:
        render_evidence_drawer(
            catalog,
            rel_levels,
            state_prefix=state_prefix,
            heading=drawer_heading,
            wide_mode=True,
            projector_mode=projector_mode,
        )


def _show_overview(dataset_id: str, overview: dict):
    entity_counts = overview.get("entity_counts") or {}
    relation_counts = overview.get("relation_counts") or {}
    releases = overview.get("official_releases") or []
    dec_counts = overview.get("decision_status_counts") or {}
    top_devs = overview.get("top_developers") or []

    c1, c2, c3, c4, c5 = st.columns(5, gap="small")
    c1.metric("Neo4j 实体总数", f"{sum(entity_counts.values()):,}")
    c2.metric("有向关系总数", f"{sum(relation_counts.values()):,}")
    c3.metric("正式发布版本", f"{len(releases)} 个")
    c4.metric("LLM 抽取决策", f"{sum(dec_counts.values())} 条")
    c5.metric("模型调用开销", "0 次", "本机直连 Neo4j", delta_color="off", delta_arrow="off")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.markdown("**9 类实体分布**")
        st.caption("覆盖仓库讨论、代码结构、提交历史、开发者与决策记录。")
        chart = entity_distribution_chart(entity_counts)
        if chart is not None:
            st.altair_chart(chart, width="stretch", theme=None)
    with right, st.container(border=True):
        st.markdown("**14 类有向关系（五级证据着色）**")
        st.caption("蓝=官方API · 绿=Git实证 · 紫=AST静态 · 橙=文本声称 · 灰=LLM抽取")
        chart = relation_distribution_chart(relation_counts)
        if chart is not None:
            st.altair_chart(chart, width="stretch", theme=None)

    dev_col, rel_col = st.columns(2, gap="medium")
    with dev_col, st.container(border=True):
        st.markdown("**核心维护者活跃榜（Authored / Merged）**")
        st.caption(f"按 PR 参与事件排序（展示前 {min(8, len(top_devs))} 位维护者）")
        bars_html = developer_progress_bars_html(top_devs, limit=8)
        if bars_html:
            st.markdown(bars_html, unsafe_allow_html=True)
        else:
            st.caption("暂无开发者统计。")

    with rel_col, st.container(border=True):
        st.markdown("**正式版发布时间轴与 Decision 状态分布**")
        rel_items = []
        try:
            rel_inv = _cached_explore(dataset_id, scope="releases")
            if isinstance(rel_inv, dict) and rel_inv.get("mode") == "inventory":
                rel_items = (rel_inv.get("result") or {}).get("items") or []
        except Exception:
            rel_items = []
        tl_chart = release_timeline_chart(rel_items)
        if tl_chart is not None:
            st.caption("蓝点=正式版 · 橙点=预发布（来自冻结官方 /releases 清单）")
            st.altair_chart(tl_chart, width="stretch", theme=None)
        elif releases:
            st.write("最新正式版：" + " · ".join(f"`{tag}`" for tag in releases[:12]))

        dec_chart = decision_status_chart(dec_counts)
        if dec_chart is not None:
            st.altair_chart(dec_chart, width="stretch", theme=None)
            pills = " ".join(
                f"{_status_pill_html(k)} <b style='font-size:12px;margin-right:8px;'>{v}</b>"
                for k, v in sorted(dec_counts.items(), key=lambda kv: (-kv[1], kv[0]))
            )
            st.markdown(pills, unsafe_allow_html=True)
        st.caption(
            f"数据集：`{dataset_id}` · 冻结时间：{(overview.get('retrieved_at') or '未知')[:19]}"
        )


def _show_project_audit(dataset_id: str, repo: str, *, projector_mode: bool = False):
    offset_key = f"{dataset_id}-closure-offset"
    offset = st.session_state.get(offset_key, 0)
    item = _cached_explore(dataset_id, entity_ref="Project", offset=offset)["item"]
    available = item["has_closure_data"]
    total = item["pair_count"]
    prev, following = item["previous_offset"], item["next_offset"]

    c1, c2, c3, c4 = st.columns(4, gap="small")
    c1.metric("官方关闭关联", f"{item['official_closes_count']} 对" if available else "无采集记录")
    c2.metric("文本声称 ClaimsToClose", f"{item['claims_to_close_count']} 对")
    difference = (
        f"{item['claim_only_count']} / {item['official_only_count']}" if available else "未比较"
    )
    c3.metric("仅文本声称 / 仅官方绑定", difference)
    c4.metric("未合并却自称关闭", f"{item['unmerged_claims_count']} 对")

    if not available:
        st.info("冻结数据中没有可用的官方关闭记录，无法判断正文声称是否生效。")
    if item["unknown_merge_count"]:
        st.caption(f"另有 {item['unknown_merge_count']} 对声称缺少合并状态，未计入未合并数。")

    audit_chart = closure_audit_comparison_chart(item)
    if audit_chart is not None:
        with st.container(border=True):
            st.markdown("**全仓关闭审计四分对比（官方 API vs 正文文本声称）**")
            legend = (
                "蓝实线=官方 Closes · 橙虚线=文本 ClaimsToClose；"
                "红柱提示未合并却自称关闭的 PR。"
            )
            if item.get("unknown_merge_count"):
                legend += "灰柱表示缺少合并状态记录（未知 ≠ 已合并）。"
            st.caption(legend)
            st.altair_chart(audit_chart, width="stretch", theme=None)

    if not total:
        st.info("当前图谱没有可展示的关闭关联或文本声称。")
        return

    def select_offset(value):
        st.session_state[offset_key] = value

    end = following if following is not None else total
    if prev is not None or following is not None:
        back, position, forward = st.columns([1, 3, 1], vertical_alignment="center")
        back.button(
            "上一页", key=f"{offset_key}-prev", disabled=prev is None,
            on_click=select_offset, args=(prev,),
        )
        position.caption(f"图谱与明细展示第 {offset + 1}–{end} 对，共 {total} 对")
        forward.button(
            "下一页", key=f"{offset_key}-next", disabled=following is None,
            on_click=select_offset, args=(following,),
        )

    if item.get("graph_nodes") or item.get("graph_edges") or item.get("passages"):
        _render_graph_and_drawer(
            item,
            state_prefix=f"{dataset_id}-audit-{offset}-",
            title=f"{repo} · 官方与文本关闭双弧审计（第 {offset + 1}–{end} 对 / 共 {total} 对）",
            height=520,
            default_layout="force",
            drawer_heading="本页关闭关联与 PR 状态原文",
            projector_mode=projector_mode,
        )

    left, right = st.columns(2, gap="medium")
    for column, lbl, rows in (
        (left, "官方关闭 Closes", item["official_closes"]),
        (right, "文本声称 ClaimsToClose", item["claims_to_close"]),
    ):
        with column, st.container(border=True):
            st.markdown(f"**{lbl}（本页 {len(rows)} 对）**")
            if not rows:
                st.caption("本页无此类记录。" if available else "未采集到官方关闭数据。")
                continue
            st.table([
                {
                    "PR": row["pr"],
                    "Issue": row["issue"],
                    "已合并": {True: "是", False: "否"}.get(row.get("merged"), "未知"),
                    "状态": row.get("state") or "-",
                }
                for row in rows
            ])


def _show_release_delta(dataset_id: str, overview: dict, *, projector_mode: bool = False):
    releases = overview.get("official_releases") or []
    if not releases:
        st.info("该冻结数据集未包含正式 Release 记录。")
        return
    c_sel1, c_sel2 = st.columns(2, gap="medium")
    target = c_sel1.selectbox(
        "选择目标正式版本", releases, index=0, key=f"{dataset_id}-exp-rel",
    )
    since_options = ["自动对比上一正式版", *releases]
    since_choice = c_sel2.selectbox(
        "选择对比基准版本（Release Delta）", since_options, index=0,
        key=f"{dataset_id}-exp-since",
    )
    since_ref = None if since_choice == "自动对比上一正式版" else since_choice
    offset_key = f"{dataset_id}-rel-offset-{target}-{since_choice}"
    offset = int(st.session_state.get(offset_key, 0))
    data = _cached_explore(
        dataset_id, entity_ref=f"Release:{target}", since_ref=since_ref, offset=offset,
    )
    item = data["item"]

    m1, m2, m3, m4 = st.columns(4, gap="small")
    m1.metric("目标正式版", target)
    m2.metric("对比基准版", (item.get("delta_since") or "首个版本").removeprefix("Release:"))
    delta_commits = item.get("delta_commit_count")
    m3.metric(
        "本版新增提交" if delta_commits is not None else "累计可达提交",
        f"{delta_commits if delta_commits is not None else item.get('reachable_commit_count', 0)}",
    )
    total_prs = int(item.get("total_pull_requests") or 0)
    m4.metric("本版增量 PR 数", f"{total_prs} 个")

    next_offset = item.get("next_offset")
    prev_offset = max(0, offset - 12) if offset > 0 else None
    if prev_offset is not None or next_offset is not None:
        def _set_rel_offset(val):
            st.session_state[offset_key] = val

        p1, p2, p3 = st.columns([1, 3, 1], vertical_alignment="center")
        p1.button(
            "上一页 PR", key=f"{offset_key}-prev", disabled=prev_offset is None,
            on_click=_set_rel_offset, args=(prev_offset or 0,),
        )
        end_idx = next_offset if next_offset is not None else total_prs
        p2.caption(f"当前图谱与明细页：第 {offset + 1}–{end_idx} 个 PR，共 {total_prs} 个")
        p3.button(
            "下一页 PR", key=f"{offset_key}-next", disabled=next_offset is None,
            on_click=_set_rel_offset, args=(next_offset or 0,),
        )

    _render_graph_and_drawer(
        item,
        state_prefix=f"{dataset_id}-rel-{target}-{since_ref}-{offset}-",
        title=f"Release:{target} 增量演化图（支持泳道 / 矩阵 / 力图切换）",
        height=520,
        focus_ref=f"Release:{target}",
        default_layout="swimlane",
        drawer_heading="发布说明与核心 PR 状态原文",
        projector_mode=projector_mode,
    )

    prs = item.get("pull_requests") or []
    fcounts = item.get("file_counts") or []
    v_left, v_right = st.columns(2, gap="medium")
    with v_left, st.container(border=True):
        st.markdown("**高频变更文件热点条图（Top 12）**")
        hot_chart = top_files_hotspot_chart(fcounts, limit=12)
        if hot_chart is not None:
            st.altair_chart(hot_chart, width="stretch", theme=None)
        else:
            st.caption("暂无文件频次记录。")
    with v_right, st.container(border=True):
        st.markdown("**本页增量 PR 合并节奏时间图**")
        pr_chart = pr_merge_timeline_chart(prs)
        if pr_chart is not None:
            st.altair_chart(pr_chart, width="stretch", theme=None)
        else:
            st.caption("该增量区间内无合并时间记录。")

    t_detail, t_index, t_dec = st.tabs([
        f"本页合并 PR 明细（{len(prs)}）",
        f"全量增量 PR 索引（{len(item.get('pr_index') or [])}）",
        f"关联设计决策（{len(item.get('decisions') or [])}）",
    ])
    with t_detail:
        if prs:
            st.dataframe(
                [
                    {
                        "PR": row["ref"],
                        "标题": row.get("title") or "",
                        "合并日期": (row.get("merged_at") or "")[:10],
                        "主要文件": "、".join((row.get("changed_files") or [])[:3]),
                    }
                    for row in prs
                ],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("该增量区间内无合并 PR。")
    with t_index:
        pr_index = item.get("pr_index") or []
        if pr_index:
            kw = st.text_input(
                "快速过滤 PR 索引", value="", placeholder="输入 PR 编号或标题关键词",
                key=f"{dataset_id}-rel-pr-idx-{target}",
            ).strip().casefold()
            shown = [line for line in pr_index if not kw or kw in line.casefold()]
            st.caption(f"显示 {len(shown)} / {len(pr_index)} 条增量 PR（全区间共 {total_prs} 个）")
            for line in shown:
                st.markdown(f"- {format_claim_markdown(line)}")
        else:
            st.caption("当前版本未返回全量 PR 索引。")
    with t_dec:
        decs = item.get("decisions") or []
        if decs:
            for dec in decs[:12]:
                linked = (
                    f" · 关联 <code>{escape(str(dec['linked_ref']))}</code>"
                    if dec.get("linked_ref")
                    else ""
                )
                st.markdown(
                    f"{_status_pill_html(dec.get('status'))} "
                    f"{escape(str(dec.get('statement') or ''))}{linked}",
                    unsafe_allow_html=True,
                )
        else:
            st.caption("该增量版本未关联到 LLM 抽取的设计决策。")


def _show_file_ast(dataset_id: str, overview: dict, *, projector_mode: bool = False):
    repo = overview.get("repo") or ""
    sample_files = overview.get("sample_files") or []
    quick_presets = (
        ["src/itsdangerous/signer.py", "src/itsdangerous/serializer.py", "setup.py"]
        if "itsdangerous" in repo
        else ["src/blinker/base.py", "src/blinker/_utilities.py", "setup.py"]
        if "blinker" in repo
        else sample_files[:3]
    )
    presets = list(dict.fromkeys([*quick_presets, *sample_files]))
    c_sel, c_custom = st.columns([3, 2], gap="medium")
    chosen = c_sel.selectbox(
        "选择源码文件（含历史已删文件示例）",
        presets or ["setup.py"],
        index=0,
        key=f"{dataset_id}-exp-file-select",
    )
    custom = c_custom.text_input(
        "或输入任意历史路径（支持已删除文件）",
        value="",
        placeholder="例如：setup.py 或 src/itsdangerous/timed.py",
        key=f"{dataset_id}-exp-file-custom",
    )
    target_path = custom.strip() or chosen
    offset_key = f"{dataset_id}-file-offset-{target_path}"
    offset = int(st.session_state.get(offset_key, 0))
    data = _cached_explore(dataset_id, entity_ref=f"File:{target_path}", offset=offset)
    item = data["item"]
    if item.get("error") or item.get("status") in {"unresolved", "ambiguous"}:
        reason = item.get("error") or (
            "冻结图谱中未找到该路径" if item.get("status") == "unresolved" else "路径存在多个候选"
        )
        st.warning(f"未在冻结图谱中找到 `{target_path}`：{reason}")
        return

    imports = item.get("imports_files") or []
    imported_by = item.get("imported_by_files") or []
    funcs = item.get("defined_functions") or []
    prs = item.get("pull_requests") or []
    total_prs = int(item.get("total_pull_requests") or 0)

    m1, m2, m3, m4 = st.columns(4, gap="small")
    m1.metric("修改过它的 PR", f"{total_prs} 个")
    m2.metric("AST 导入依赖（出边）", f"{len(imports)} 个文件")
    m3.metric("被谁导入（反向入边）", f"{len(imported_by)} 个文件")
    m4.metric("AST 定义函数", f"{len(funcs)} 个")

    passages = item.get("passages") or []
    import_passages = [p for p in passages if p.get("evidence_role") == "Imports"]
    other_passages = [p for p in passages if p.get("evidence_role") != "Imports"]
    ordered_passages = [*import_passages, *other_passages]

    _render_graph_and_drawer(
        item,
        state_prefix=f"{dataset_id}-ast-{target_path}-{offset}-",
        title=f"File:{target_path} · AST 三栏依赖流图（左导入方 → 焦点文件 → 右被导入）",
        height=540,
        focus_ref=f"File:{target_path}",
        default_layout="ast_flow" if (imports or imported_by) else "swimlane",
        drawer_heading="导入语句与变更记录原文",
        passages_override=ordered_passages,
        projector_mode=projector_mode,
    )

    # Bottom analytics: PR merge timeline + compact grouped AST & function cards (no st.code walls).
    b_left, b_right = st.columns([1.15, 1.0], gap="medium")
    with b_left, st.container(border=True):
        st.markdown(f"**触及 `{target_path}` 的 PR 合并时间轨**")
        pr_chart = pr_merge_timeline_chart(prs)
        if pr_chart is not None:
            st.altair_chart(pr_chart, width="stretch", theme=None)
        next_offset = item.get("next_offset")
        prev_offset = max(0, offset - 12) if offset > 0 else None
        if prev_offset is not None or next_offset is not None:
            def _set_file_offset(val):
                st.session_state[offset_key] = val

            p1, p2, p3 = st.columns([1, 2.5, 1], vertical_alignment="center")
            p1.button(
                "上一页", key=f"{offset_key}-prev", disabled=prev_offset is None,
                on_click=_set_file_offset, args=(prev_offset or 0,),
            )
            p2.caption(f"第 {offset + 1}–{next_offset or total_prs} / 共 {total_prs} 个 PR")
            p3.button(
                "下一页", key=f"{offset_key}-next", disabled=next_offset is None,
                on_click=_set_file_offset, args=(next_offset or 0,),
            )
        if prs:
            st.dataframe(
                [
                    {
                        "PR": row["ref"],
                        "标题": row.get("title") or "",
                        "合并时间": (row.get("merged_at") or "")[:10],
                    }
                    for row in prs
                ],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("该文件暂无历史合并 PR 记录。")

    with b_right, st.container(border=True):
        st.markdown("**AST 静态结构速览（导入关系 + 定义函数）**")
        src_importers = [p for p in imported_by if "test" not in p.lower()]
        test_importers = [p for p in imported_by if "test" in p.lower()]

        def _chip_strip(title_txt: str, items_list: list[str], bg: str, fg: str):
            if not items_list:
                return
            chips = "".join(
                f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:2px 7px;'
                f'border-radius:6px;background:{bg};color:{fg};border:1px solid {fg}33;'
                f'font-size:11.5px;font-family:ui-monospace,monospace;">{escape(p)}</span>'
                for p in items_list
            )
            st.markdown(
                f'<div style="margin-bottom:7px;"><div style="font-size:11.5px;'
                f'font-weight:700;color:#334155;margin-bottom:3px;">{escape(title_txt)}</div>'
                f'<div>{chips}</div></div>',
                unsafe_allow_html=True,
            )

        _chip_strip(f"被源码模块导入（{len(src_importers)}）", src_importers, "#EFF6FF", "#175CD3")
        _chip_strip(
            f"被测试模块导入（{len(test_importers)}）", test_importers, "#F1F5F9", "#475569"
        )
        _chip_strip(f"它导入的仓内模块（{len(imports)}）", imports, "#F5F3FF", "#6941C6")
        if not (imports or imported_by):
            st.caption("无仓内源码导入边（或已删除历史配置）。")

        st.markdown(f"**AST 定义函数（`Defines` 静态快照 · {len(funcs)} 个）**")
        if funcs:
            st.caption("注：`Defines` 表示当前快照静态定义，不代表单个 PR 新增。")
            grouped: dict[str, list[str]] = defaultdict(list)
            for fn in funcs:
                qname = str(fn.get("qualified_name") or fn.get("name") or "")
                short = qname.split("::")[-1]
                if "." in short:
                    cls_name, meth = short.split(".", 1)
                    grouped[cls_name].append(meth)
                else:
                    grouped["模块顶层"].append(short)
            for grp, members in list(grouped.items())[:8]:
                tags = " · ".join(f"`{m}`" for m in members[:10])
                more = f" 等 {len(members)} 个" if len(members) > 10 else ""
                st.markdown(f"- **{grp}**：{tags}{more}")
        else:
            st.caption("非 Python 模块或无顶层/类函数定义。")

        decs = item.get("decisions") or []
        if decs:
            with st.expander(f"相关设计决策（{len(decs)} 条）", expanded=False):
                for dec in decs:
                    linked = (
                        f" · <code>{escape(str(dec['linked_ref']))}</code>"
                        if dec.get("linked_ref")
                        else ""
                    )
                    st.markdown(
                        f"{_status_pill_html(dec.get('status'))} "
                        f"{escape(str(dec.get('statement') or ''))}{linked}",
                        unsafe_allow_html=True,
                    )


def _show_developers_and_decisions(
    dataset_id: str, overview: dict, *, projector_mode: bool = False,
):
    top_devs = [row["login"] for row in (overview.get("top_developers") or [])]
    dec_counts = overview.get("decision_status_counts") or {}
    left, right = st.columns([1.15, 0.95], gap="medium")

    with left:
        st.markdown("#### 开发者贡献全景")
        if top_devs:
            login = st.selectbox(
                "选择核心维护者", top_devs, index=0, key=f"{dataset_id}-exp-dev",
            )
            offset_key = f"{dataset_id}-dev-offset-{login}"
            offset = int(st.session_state.get(offset_key, 0))
            data = _cached_explore(dataset_id, entity_ref=f"Developer:{login}", offset=offset)
            item = data["item"]
            prs = item.get("pull_requests") or []
            decs = item.get("decisions") or []
            passages = item.get("passages") or []
            total_prs = int(item.get("total_pull_requests") or 0)

            d1, d2, d3 = st.columns(3, gap="small")
            d1.metric("参与 PR 总数", f"{total_prs} 个")
            d2.metric("关联设计决策", f"{len(decs)} 条")
            d3.metric("可核验原文", f"{len(passages)} 段")

            dev_prefix = f"{dataset_id}-dev-{login}-{offset}-"
            catalog_info = build_evidence_catalog({"evidence": passages})
            cat_items = catalog_info["catalog"]
            sg = normalize_subgraph({
                "nodes": item.get("graph_nodes") or [],
                "edges": item.get("graph_edges") or [],
            })
            if sg["nodes"] or sg["edges"]:
                saved_focus = st.session_state.get(f"{dev_prefix}graph-focus")
                saved_edge = st.session_state.get(f"{dev_prefix}graph-edge")
                selected_ref = (
                    saved_focus.get("ref")
                    if isinstance(saved_focus, dict) and not saved_edge
                    else None
                )
                saved_layout = st.session_state.get(f"{dev_prefix}layout") or "swimlane"
                dev_graph_key = f"{dataset_id}-dev-graph-{login}-{offset}"
                res = render_graph_cockpit(
                    sg,
                    key=dev_graph_key,
                    title=f"@{login} 贡献与决策泳道图",
                    height=410,
                    focus_ref=f"Developer:{login}",
                    selected_ref=selected_ref,
                    selected_edge_key=saved_edge,
                    entity_evidence_map=catalog_info["entity_to_evidence"],
                    evidence_index=catalog_info["evidence_index"],
                    default_layout=saved_layout,
                    projector_mode=projector_mode,
                    on_selection_change=_make_explorer_graph_callback(
                        dev_graph_key, dev_prefix, len(cat_items),
                    ),
                )
                _handle_graph_selection(res, dev_prefix, len(cat_items))

            # Visualize role breakdown & hot files side by side.
            r_col, f_col = st.columns([0.9, 1.1], gap="small")
            with r_col, st.container(border=True):
                st.markdown("**本页 PR 角色分布**")
                role_ch = developer_role_chart(prs)
                if role_ch is not None:
                    st.altair_chart(role_ch, width="stretch", theme=None)
                else:
                    st.caption("暂无角色明细。")
            with f_col, st.container(border=True):
                st.markdown("**常修改文件热点**")
                hot_ch = top_files_hotspot_chart(item.get("top_files") or [], limit=8)
                if hot_ch is not None:
                    st.altair_chart(hot_ch, width="stretch", theme=None)
                else:
                    st.caption("暂无文件热点统计。")

            # Previously discarded backend fields: pull_requests(role), decisions, passages.
            tab_prs, tab_decs, tab_ev = st.tabs([
                f"参与 PR 明细（{len(prs)}/{total_prs}）",
                f"关联决策（{len(decs)}）",
                f"PR 原文核验（{len(passages)}）",
            ])
            with tab_prs:
                next_offset = item.get("next_offset")
                prev_offset = max(0, offset - 12) if offset > 0 else None
                if prev_offset is not None or next_offset is not None:
                    def _set_dev_offset(val):
                        st.session_state[offset_key] = val

                    p1, p2, p3 = st.columns([1, 2.5, 1], vertical_alignment="center")
                    p1.button(
                        "上一页", key=f"{offset_key}-prev", disabled=prev_offset is None,
                        on_click=_set_dev_offset, args=(prev_offset or 0,),
                    )
                    p2.caption(f"第 {offset + 1}–{next_offset or total_prs} / 共 {total_prs} 个")
                    p3.button(
                        "下一页", key=f"{offset_key}-next", disabled=next_offset is None,
                        on_click=_set_dev_offset, args=(next_offset or 0,),
                    )
                if prs:
                    st.dataframe(
                        [
                            {
                                "PR": row["ref"],
                                "角色": ROLE_NAMES.get(row.get("role"), row.get("role") or "-"),
                                "合并日期": (row.get("merged_at") or "")[:10],
                                "标题": row.get("title") or "",
                            }
                            for row in prs
                        ],
                        width="stretch",
                        hide_index=True,
                    )
                else:
                    st.caption("暂无 PR 记录。")
            with tab_decs:
                if decs:
                    for dec in decs:
                        linked = (
                            f" · <code>{escape(str(dec['linked_ref']))}</code>"
                            if dec.get("linked_ref")
                            else ""
                        )
                        st.markdown(
                            f"{_status_pill_html(dec.get('status'))} "
                            f"{escape(str(dec.get('statement') or ''))}{linked}",
                            unsafe_allow_html=True,
                        )
                else:
                    st.caption("该开发者暂未关联到 LLM 抽取的设计决策。")
            with tab_ev:
                if cat_items:
                    rel_lv = relation_evidence_levels([], subgraph=sg, evidence=cat_items)
                    render_evidence_drawer(
                        cat_items,
                        rel_lv,
                        state_prefix=dev_prefix,
                        heading=f"@{login} 参与 PR 原文核验",
                        focus_context=st.session_state.get(f"{dev_prefix}graph-focus"),
                        projector_mode=projector_mode,
                    )
                else:
                    st.caption("本页无直接挂接的原文证据。")
        else:
            st.info("暂无开发者记录。")

    with right:
        st.markdown("#### LLM 抽取设计决策盘点")
        dec_chart = decision_status_chart(dec_counts)
        if dec_chart is not None:
            with st.container(border=True):
                st.caption("全仓 Decision 状态堆叠分布")
                st.altair_chart(dec_chart, width="stretch", theme=None)
                pills = " ".join(
                    f"{_status_pill_html(k)} <b style='font-size:12px;margin-right:8px;'>{v}</b>"
                    for k, v in sorted(dec_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                )
                st.markdown(pills, unsafe_allow_html=True)

        # Bug #5 fixed: use real backend decision statuses (`accepted`, `rejected`, `proposed`)
        # plus any extra statuses present in the dataset overview.
        status_options = ["全部"]
        for key in ("accepted", "rejected", "proposed", *sorted(dec_counts.keys())):
            if key and key != "unknown" and key not in status_options:
                status_options.append(key)

        def _fmt_status(val: str) -> str:
            if val == "全部":
                return "全部状态"
            cn = DECISION_STATUS_LABELS.get(val, (val,))[0]
            return f"{cn} ({val})"

        f1, f2 = st.columns([1.05, 1.95], gap="small")
        status_filter = f1.selectbox(
            "状态筛选",
            status_options,
            index=0,
            format_func=_fmt_status,
            key=f"{dataset_id}-exp-dec-status",
        )
        kw = f2.text_input(
            "关键词筛选", value="", placeholder="如 simplejson / python / version",
            key=f"{dataset_id}-exp-dec-kw",
        )
        parts = []
        if status_filter != "全部":
            parts.append(status_filter)
        if kw.strip():
            parts.append(kw.strip())
        pattern = " ".join(parts) or None
        inv = _cached_explore(dataset_id, scope="decisions", pattern=pattern)
        res = inv.get("result") or {}
        items = res.get("items") or []
        total_decs = res.get("total", len(items))
        shown_limit = 16
        more_note = (
            f"（展示前 {shown_limit} 条，可筛选缩小范围）" if len(items) > shown_limit else ""
        )
        st.caption(f"匹配到 **{total_decs}** 条 Decision 节点（按 `ABOUT` 挂接主体）{more_note}")
        if not items:
            st.info("没有符合当前筛选条件的设计决策。")
        for idx, row in enumerate(items[:shown_limit], 1):
            linked = "、".join(f"`{r}`" for r in (row.get("linked_refs") or [])) or "未绑定主体"
            with st.container(border=True):
                st.markdown(
                    f"**{idx:02d}.** {_status_pill_html(row.get('status'))} "
                    f"{escape(str(row.get('statement') or ''))}",
                    unsafe_allow_html=True,
                )
                st.caption(f"关联实体：{linked} · 节点 `{row.get('ref')}`")


def show_explorer(dataset: dict, *, projector_mode: bool = False):
    """Render the zero-LLM interactive Neo4j explorer for a ready dataset."""
    dataset_id = dataset["dataset_id"]
    repo = dataset.get("repo") or dataset_id
    st.markdown(
        '<div class="hk-strip">'
        '<span class="hk-pill hk-pill-teal">0 模型调用 · 离线直连 Neo4j</span>'
        f'<span class="hk-strip-text">当前图谱：<b>{escape(repo)}</b> · '
        '直接交互探索 9 类实体、14 类有向关系与五级证据分层</span>'
        '</div>',
        unsafe_allow_html=True,
    )
    try:
        overview = _cached_explore(dataset_id)
    except Exception:
        st.error(
            "当前无法连接到本机 Neo4j 图谱或读取冻结索引。"
            "请确认 Neo4j 5.26 已启动且已导入该数据集。"
        )
        return

    section = st.segmented_control(
        "图谱探查视角",
        EXPLORER_VIEWS,
        default=EXPLORER_VIEWS[0],
        label_visibility="collapsed",
        key=f"{dataset_id}-explorer-section",
    ) or EXPLORER_VIEWS[0]

    if section == "全图总览":
        _show_overview(dataset_id, overview)
    elif section == "官方关闭审计":
        _show_project_audit(dataset_id, repo, projector_mode=projector_mode)
    elif section == "版本增量总账":
        _show_release_delta(dataset_id, overview, projector_mode=projector_mode)
    elif section == "文件 AST 与演化":
        _show_file_ast(dataset_id, overview, projector_mode=projector_mode)
    else:
        _show_developers_and_decisions(dataset_id, overview, projector_mode=projector_mode)
