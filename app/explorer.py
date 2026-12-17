"""Zero-LLM interactive Neo4j graph explorer view for HistoryKG workbench."""

from __future__ import annotations

from html import escape

import streamlit as st

from app import backend
from app.graph_canvas import normalize_subgraph, render_graph_html
from app.visuals import (
    entity_distribution_chart,
    evidence_badge_text,
    evidence_card_label,
    relation_distribution_chart,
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


def _render_passages(passages: list[dict], *, heading: str = "直接挂接的冻结原文证据"):
    if not passages:
        return
    with st.expander(f"{heading}（{len(passages)} 段）", expanded=False):
        for idx, item in enumerate(passages, 1):
            badge = evidence_badge_text(item) or "[冻结原文]"
            role = item.get("evidence_role")
            suffix = f" · {role}" if role else ""
            header = f"原文 {idx} · {badge} · {evidence_card_label(item)}{suffix}"
            with st.expander(header, expanded=idx == 1):
                if item.get("url"):
                    st.markdown(f"原始来源：{item['url']}")
                st.code(item.get("quote") or "", language=None, wrap_lines=True)
                if item.get("start") is not None and item.get("end") is not None:
                    st.caption(
                        f"逐字区间 [{item['start']}, {item['end']}) · "
                        f"来源编号：{item.get('source_id', '未知')}"
                    )
                if item.get("url"):
                    st.link_button("打开 GitHub 原始来源", item["url"])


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
    c5.metric("模型调用开销", "0 次", "本机直连 Neo4j", delta_color="off")

    left, right = st.columns(2, gap="medium")
    with left, st.container(border=True):
        st.subheader("9 类实体分布")
        st.caption("覆盖仓库讨论、代码结构、提交历史、开发者与决策记录。")
        chart = entity_distribution_chart(entity_counts)
        if chart is not None:
            st.altair_chart(chart, width="stretch", theme=None)
    with right, st.container(border=True):
        st.subheader("14 类有向关系（五级证据着色）")
        st.caption("蓝=官方API · 绿=Git实证 · 紫=AST静态 · 橙=文本声称 · 灰=LLM抽取")
        chart = relation_distribution_chart(relation_counts)
        if chart is not None:
            st.altair_chart(chart, width="stretch", theme=None)

    dev_col, rel_col = st.columns(2, gap="medium")
    with dev_col, st.container(border=True):
        st.subheader("核心维护者活跃榜（Authored / Merged）")
        if top_devs:
            st.table([
                {"开发者": f"@{row['login']}", "PR 参与事件": row["pr_events"]}
                for row in top_devs[:8]
            ])
        else:
            st.caption("暂无开发者统计。")
    with rel_col, st.container(border=True):
        st.subheader("正式发布版本与决策状态")
        if releases:
            st.write("最新正式版：" + " · ".join(f"`{tag}`" for tag in releases[:12]))
        if dec_counts:
            summary = " · ".join(f"**{k}**: {v}" for k, v in sorted(dec_counts.items()))
            st.markdown(f"Decision 状态分布：{summary}")
        st.caption(
            f"数据集标识：`{dataset_id}` · 冻结时间："
            f"{(overview.get('retrieved_at') or '未知')[:19]}"
        )


def _show_project_audit(dataset_id: str, repo: str):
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
    st.caption(
        "统计覆盖整个冻结图谱，按 PR 与 Issue 配对计数。蓝实线表示官方记录，"
        "橙虚线表示文本声称。仅有文本声称时，不能据此断定 Issue 未关闭。"
    )
    if not total:
        st.info("当前图谱没有可展示的关闭关联或文本声称。")
        return

    def select_offset(value):
        st.session_state[offset_key] = value

    end = following if following is not None else total
    if prev is not None or following is not None:
        back, position, forward = st.columns([1, 3, 1], vertical_alignment="center")
        back.button("上一页", key=f"{offset_key}-prev", disabled=prev is None,
                    on_click=select_offset, args=(prev,))
        position.caption(f"图谱与明细展示第 {offset + 1}–{end} 对，共 {total} 对")
        forward.button("下一页", key=f"{offset_key}-next", disabled=following is None,
                       on_click=select_offset, args=(following,))

    _render_subgraph_from_item(
        item, title=f"{repo} · 官方与文本关闭关联（第 {offset + 1}–{end} 对，共 {total} 对）",
        height=520,
    )
    left, right = st.columns(2, gap="medium")
    for column, label, rows in (
        (left, "官方关闭 Closes", item["official_closes"]),
        (right, "文本声称 ClaimsToClose", item["claims_to_close"]),
    ):
        with column, st.container(border=True):
            st.subheader(f"{label}（本页 {len(rows)} 对）")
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
    _render_passages(item.get("passages") or [], heading="本页关闭关联与 PR 状态原文")


def _show_release_delta(dataset_id: str, overview: dict):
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
    data = _cached_explore(dataset_id, entity_ref=f"Release:{target}", since_ref=since_ref)
    item = data["item"]

    m1, m2, m3, m4 = st.columns(4, gap="small")
    m1.metric("目标正式版", target)
    m2.metric("对比基准版", (item.get("delta_since") or "首个版本").removeprefix("Release:"))
    delta_commits = item.get("delta_commit_count")
    m3.metric(
        "本版新增提交" if delta_commits is not None else "累计可达提交",
        f"{delta_commits if delta_commits is not None else item.get('reachable_commit_count', 0)}",
    )
    m4.metric("本版增量 PR 数", f"{item.get('total_pull_requests', 0)} 个")

    _render_subgraph_from_item(
        item,
        title=f"Release:{target} 增量演化子图（PR → Commit → Release + Decision）",
        height=520,
        focus_ref=f"Release:{target}",
    )

    left, right = st.columns([1.25, 1], gap="medium")
    with left, st.container(border=True):
        st.subheader(f"增量合并 PR 清单（前 {len(item.get('pull_requests') or [])} 条）")
        prs = item.get("pull_requests") or []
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
    with right, st.container(border=True):
        st.subheader("高频变更文件榜（Top 15）")
        fcounts = item.get("file_counts") or []
        if fcounts:
            st.dataframe(
                [{"文件路径": row["path"], "次数": row["count"]} for row in fcounts[:15]],
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("暂无文件频次记录。")
        decs = item.get("decisions") or []
        if decs:
            st.markdown(f"**关联设计决策（{len(decs)} 条）**")
            for dec in decs[:6]:
                linked = f"（`{dec['linked_ref']}`）" if dec.get("linked_ref") else ""
                st.caption(f"• [{dec.get('status') or 'decision'}]{linked} {dec.get('statement')}")
    _render_passages(item.get("passages") or [], heading="发布说明与核心 PR 状态原文")


def _show_file_ast(dataset_id: str, overview: dict):
    repo = overview.get("repo") or ""
    sample_files = overview.get("sample_files") or []
    quick_presets = (
        ["src/itsdangerous/signer.py", "src/itsdangerous/serializer.py", "setup.py"]
        if "itsdangerous" in repo
        else ["src/blinker/base.py", "src/blinker/_utilities.py", "setup.py"]
        if "blinker" in repo
        else sample_files[:3]
    )
    presets = [p for p in dict.fromkeys([*quick_presets, *sample_files])]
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
    data = _cached_explore(dataset_id, entity_ref=f"File:{target_path}")
    item = data["item"]
    if item.get("error"):
        st.warning(f"未在冻结图谱中找到 `{target_path}`：{item['error']}")
        return

    imports = item.get("imports_files") or []
    imported_by = item.get("imported_by_files") or []
    funcs = item.get("defined_functions") or []

    m1, m2, m3, m4 = st.columns(4, gap="small")
    m1.metric("修改过它的 PR", f"{item.get('total_pull_requests', 0)} 个")
    m2.metric("AST 导入依赖", f"{len(imports)} 个文件")
    m3.metric("被谁导入（反向）", f"{len(imported_by)} 个文件")
    m4.metric("AST 定义函数", f"{len(funcs)} 个")

    _render_subgraph_from_item(
        item,
        title=f"File:{target_path} · AST 静态结构与历史 PR 演化子图",
        height=520,
        focus_ref=f"File:{target_path}",
    )

    a1, a2, a3 = st.columns(3, gap="medium")
    with a1, st.container(border=True):
        st.markdown("**它导入了哪些文件（`Imports` 出边）**")
        if imports:
            for path in imports:
                st.code(path, language=None)
        else:
            st.caption("无仓内源码导入边（或已删除历史配置）。")
    with a2, st.container(border=True):
        st.markdown("**谁导入了它（`Imports` 入边）**")
        if imported_by:
            for path in imported_by:
                st.code(path, language=None)
        else:
            st.caption("无仓内文件反向导入。")
    with a3, st.container(border=True):
        st.markdown("**AST 定义函数（`Defines` 静态快照）**")
        if funcs:
            st.caption("注：`Defines` 表示当前快照静态定义，不代表单个 PR 新增。")
            for fn in funcs[:12]:
                st.markdown(f"- `{fn.get('qualified_name') or fn.get('name')}`")
            if len(funcs) > 12:
                st.caption(f"另有 {len(funcs) - 12} 个函数…")
        else:
            st.caption("非 Python 模块或无顶层/类函数定义。")

    prs = item.get("pull_requests") or []
    if prs:
        with st.container(border=True):
            st.subheader(f"触及 `{target_path}` 的历史合并 PR")
            st.table([
                {
                    "PR": row["ref"],
                    "标题": row.get("title") or "",
                    "合并时间": (row.get("merged_at") or "")[:10],
                }
                for row in prs
            ])
    decs = item.get("decisions") or []
    if decs:
        with st.expander(f"相关设计决策（{len(decs)} 条）", expanded=False):
            for dec in decs:
                linked = f"（`{dec['linked_ref']}`）" if dec.get("linked_ref") else ""
                st.markdown(f"- **[{dec.get('status')}]**{linked} {dec.get('statement')}")
    passages = item.get("passages") or []
    _render_passages([p for p in passages if p.get("evidence_role") == "Imports"],
                     heading="导入语句原文")
    _render_passages([p for p in passages if p.get("evidence_role") != "Imports"],
                     heading="PR 合并记录与文件变更原文")


def _show_developers_and_decisions(dataset_id: str, overview: dict):
    top_devs = [row["login"] for row in (overview.get("top_developers") or [])]
    left, right = st.columns([1, 1], gap="medium")

    with left:
        st.subheader("开发者贡献子图")
        if top_devs:
            login = st.selectbox(
                "选择核心维护者", top_devs, index=0, key=f"{dataset_id}-exp-dev",
            )
            data = _cached_explore(dataset_id, entity_ref=f"Developer:{login}")
            item = data["item"]
            st.caption(
                f"共参与 **{item.get('total_pull_requests', 0)}** 个 PR（Authored / Merged）"
            )
            _render_subgraph_from_item(
                item,
                title=f"@{login} 贡献与决策子图",
                height=420,
                focus_ref=f"Developer:{login}",
            )
            if item.get("top_files"):
                with st.expander("常修改文件榜", expanded=False):
                    st.table([
                        {"文件": r["path"], "次数": r["count"]}
                        for r in item["top_files"][:10]
                    ])
        else:
            st.info("暂无开发者记录。")

    with right:
        st.subheader("LLM 抽取设计决策盘点")
        f1, f2 = st.columns([1, 2], gap="small")
        status_filter = f1.selectbox(
            "状态筛选", ["全部", "adopted", "rejected", "deferred", "reverted"],
            index=0, key=f"{dataset_id}-exp-dec-status",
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
        st.caption(f"匹配到 **{total_decs}** 条 Decision 节点（按 `ABOUT` 挂接主体）")
        if not items:
            st.info("没有符合当前筛选条件的设计决策。")
        for idx, row in enumerate(items[:10], 1):
            linked = "、".join(f"`{r}`" for r in (row.get("linked_refs") or [])) or "未绑定主体"
            with st.container(border=True):
                st.markdown(
                    f"**{idx:02d}. [{row.get('status') or 'decision'}]** {row.get('statement')}"
                )
                st.caption(f"关联实体：{linked} · 节点 `{row.get('ref')}`")


def show_explorer(dataset: dict):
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
        _show_project_audit(dataset_id, repo)
    elif section == "版本增量总账":
        _show_release_delta(dataset_id, overview)
    elif section == "文件 AST 与演化":
        _show_file_ast(dataset_id, overview)
    else:
        _show_developers_and_decisions(dataset_id, overview)
