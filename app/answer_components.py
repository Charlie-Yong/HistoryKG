"""Bidirectional Direct-Answer card, Evidence Verification Drawer & compact HTML visuals."""

from __future__ import annotations

from collections import Counter
from html import escape

import streamlit as st

from app.visuals import (
    EVIDENCE_COLORS,
    EVIDENCE_LEVELS,
    evidence_badge_html,
    evidence_badge_text,
    evidence_card_label,
    format_claim_markdown,
    format_context_note,
    primary_evidence_level,
    source_kind_label,
)

_ANSWER_HTML = """
<div class="ans-card" id="ans-card">
  <div class="ans-head">
    <div class="ans-title-group">
      <span class="ans-status" id="ans-status"></span>
      <span class="ans-title" id="ans-title"></span>
    </div>
    <div class="ans-stats tabular-nums" id="ans-stats"></div>
  </div>
  <div class="ans-sub" id="ans-sub"></div>
  <div class="ans-bullets" id="ans-bullets"></div>
  <div class="ans-caveats" id="ans-caveats" hidden></div>
</div>
"""

_ANSWER_CSS = """
:host {
  display: block;
  width: 100%;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
.tabular-nums { font-variant-numeric: tabular-nums; }
.ans-card {
  width: 100%;
  background: #FFFFFF;
  border: 1px solid #D7E3EE;
  border-top: 3.5px solid #175CD3;
  border-radius: 12px;
  padding: 14px 18px 13px 18px;
  color: #0F172A;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC",
               "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
}
.ans-card.tone-evidence { border-top-color: #087A6B; }
.ans-card.tone-warn { border-top-color: #D97706; }
.ans-card.tone-error { border-top-color: #DC2626; }
.ans-card.tone-empty { border-top-color: #64748B; }
.ans-card.projector {
  padding: 18px 22px;
  font-size: 16px;
}
.ans-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 5px;
}
.ans-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ans-status {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
}
.ans-title {
  font-size: 15.5px;
  font-weight: 800;
  color: #0F172A;
  letter-spacing: -0.01em;
}
.ans-card.projector .ans-title {
  font-size: 19px;
}
.ans-stats {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.stat-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: #F8FAFC;
  border: 1px solid #E2E8F0;
  border-radius: 7px;
  padding: 2px 8px;
  font-size: 11.5px;
}
.stat-label { color: #64748B; font-weight: 500; }
.stat-val { color: #0F172A; font-weight: 700; }
.ans-sub {
  font-size: 12px;
  color: #475569;
  margin-bottom: 10px;
}
.ans-card.projector .ans-sub {
  font-size: 13.5px;
}
.ans-bullets {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.ans-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 7px 10px;
  border-radius: 8px;
  background: #FAFCFD;
  border: 1px solid #EDF2F7;
  line-height: 1.58;
  font-size: 14px;
  color: #0F172A;
}
.ans-card.projector .ans-row {
  font-size: 16.5px;
  line-height: 1.65;
  padding: 9px 12px;
}
.ans-idx {
  flex: 0 0 auto;
  min-width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #EFF6FF;
  color: #175CD3;
  font-size: 11.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-top: 2px;
}
.ans-card.tone-evidence .ans-idx {
  background: #E7F8F5;
  color: #087A6B;
}
.ans-body {
  flex: 1 1 auto;
  min-width: 0;
  word-break: break-word;
}
.ans-body code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.9em;
  background: #EFF4F8;
  color: #1E293B;
  padding: 1px 5px;
  border-radius: 4px;
}
.ans-body a {
  color: #175CD3;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.cite-group {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 3px;
  margin-left: 5px;
  vertical-align: baseline;
}
.cite-btn {
  border: 1px solid transparent;
  border-radius: 5px;
  padding: 0px 5px;
  font-size: 11px;
  font-weight: 700;
  line-height: 1.45;
  cursor: pointer;
  font-variant-numeric: tabular-nums;
  transition: transform 0.1s ease, box-shadow 0.12s ease;
}
.ans-card.projector .cite-btn {
  font-size: 13px;
  padding: 1px 6px;
}
.cite-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 2px 5px rgba(15, 23, 42, 0.14);
}
.cite-btn.active {
  outline: 2px solid #0F172A;
  outline-offset: 1px;
}
.ans-empty {
  padding: 8px 10px;
  color: #475569;
  font-size: 13px;
}
.ans-caveats {
  margin-top: 10px;
  padding: 8px 11px;
  border-radius: 8px;
  background: #FFFBEB;
  border: 1px solid #FDE68A;
  border-left: 3.5px solid #D97706;
  font-size: 12.5px;
  color: #78350F;
  line-height: 1.5;
}
.ans-card.projector .ans-caveats {
  font-size: 14.5px;
}
.caveat-head {
  font-weight: 700;
  margin-bottom: 3px;
  color: #92400E;
}
.caveat-item {
  margin-top: 2px;
}
"""

_ANSWER_JS = r"""
function appendFormattedText(container, text) {
  const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*|https?:\/\/[^\s<>()]+)/g;
  let last = 0;
  let match;
  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > last) {
      container.appendChild(document.createTextNode(text.slice(last, match.index)));
    }
    const tok = match[0];
    if (tok.startsWith("`") && tok.endsWith("`")) {
      const code = document.createElement("code");
      code.textContent = tok.slice(1, -1);
      container.appendChild(code);
    } else if (tok.startsWith("**") && tok.endsWith("**")) {
      const strong = document.createElement("strong");
      strong.textContent = tok.slice(2, -2);
      container.appendChild(strong);
    } else {
      const a = document.createElement("a");
      a.href = tok;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = tok;
      container.appendChild(a);
    }
    last = match.index + tok.length;
  }
  if (last < text.length) {
    container.appendChild(document.createTextNode(text.slice(last)));
  }
}

export default function(component) {
  const { data, parentElement, setTriggerValue } = component;
  if (!parentElement || !data) return () => {};

  const card = parentElement.querySelector("#ans-card");
  const statusEl = parentElement.querySelector("#ans-status");
  const titleEl = parentElement.querySelector("#ans-title");
  const statsEl = parentElement.querySelector("#ans-stats");
  const subEl = parentElement.querySelector("#ans-sub");
  const bulletsEl = parentElement.querySelector("#ans-bullets");
  const caveatsEl = parentElement.querySelector("#ans-caveats");
  if (!card) return () => {};

  card.className = "ans-card"
    + (data.tone ? ` tone-${data.tone}` : "")
    + (data.projector_mode ? " projector" : "");

  statusEl.textContent = data.status_label || "";
  statusEl.style.background = data.status_bg || "#E7F3FF";
  statusEl.style.color = data.status_fg || "#175CD3";
  titleEl.textContent = data.title || "直接回答";
  subEl.textContent = data.subtitle || "";

  statsEl.textContent = "";
  (data.key_stats || []).forEach(st => {
    const chip = document.createElement("span");
    chip.className = "stat-chip";
    const lbl = document.createElement("span");
    lbl.className = "stat-label";
    lbl.textContent = st.label;
    const val = document.createElement("span");
    val.className = "stat-val";
    val.textContent = st.value;
    chip.appendChild(lbl);
    chip.appendChild(val);
    statsEl.appendChild(chip);
  });

  bulletsEl.textContent = "";
  const activeNum = Number(data.active_evidence || 0);
  const bullets = data.bullets || [];
  if (!bullets.length) {
    const empty = document.createElement("div");
    empty.className = "ans-empty";
    empty.textContent = data.empty_message || "未返回可核验结论，请查看下方范围提示或原文记录。";
    bulletsEl.appendChild(empty);
  } else {
    bullets.forEach(item => {
      const row = document.createElement("div");
      row.className = "ans-row";

      const idx = document.createElement("span");
      idx.className = "ans-idx tabular-nums";
      idx.textContent = String(item.index).padStart(2, "0");
      row.appendChild(idx);

      const body = document.createElement("div");
      body.className = "ans-body";
      appendFormattedText(body, item.text || "");

      const cites = item.citations || [];
      if (cites.length) {
        const group = document.createElement("span");
        group.className = "cite-group";
        cites.forEach(c => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = `cite-btn${c.num === activeNum ? " active" : ""}`;
          btn.style.background = c.bg || "#E7F3FF";
          btn.style.color = c.fg || "#175CD3";
          btn.style.borderColor = (c.fg || "#175CD3") + "44";
          btn.textContent = `[${c.num}]`;
          btn.title = `点击核验 证据 ${c.num} · [${c.tier}] ${c.label}`;
          btn.addEventListener("click", () => {
            parentElement.querySelectorAll(".cite-btn.active").forEach(b => {
              b.classList.remove("active");
            });
            btn.classList.add("active");
            if (setTriggerValue) {
              setTriggerValue("cite", { num: c.num, _ts: Date.now() });
            }
          });
          group.appendChild(btn);
        });
        body.appendChild(group);
      }
      row.appendChild(body);
      bulletsEl.appendChild(row);
    });
  }

  caveatsEl.textContent = "";
  const caveats = data.caveats || [];
  if (caveats.length) {
    caveatsEl.hidden = false;
    const head = document.createElement("div");
    head.className = "caveat-head";
    head.textContent = `注意与核验边界（${caveats.length}）`;
    caveatsEl.appendChild(head);
    caveats.forEach(text => {
      const p = document.createElement("div");
      p.className = "caveat-item";
      appendFormattedText(p, "• " + text);
      caveatsEl.appendChild(p);
    });
  } else {
    caveatsEl.hidden = true;
  }

  return () => {};
}
"""

_DIRECT_ANSWER_V2 = st.components.v2.component(
    "historykg_direct_answer_v2",
    html=_ANSWER_HTML,
    css=_ANSWER_CSS,
    js=_ANSWER_JS,
    isolate_styles=True,
)


def render_direct_answer_card(
    summary: dict,
    *,
    status: str,
    status_text: str,
    key: str,
    active_evidence: int = 1,
    evidence_only: bool = False,
    projector_mode: bool = False,
    on_cite_change=None,
):
    """Render top full-width Direct Answer card with clickable `[N]` citations."""
    tone_styles = {
        "ok": ("evidence" if evidence_only else "ok",
               "#E7F8F5" if evidence_only else "#E7F3FF",
               "#087A6B" if evidence_only else "#175CD3"),
        "empty": ("empty", "#F1F5F9", "#475569"),
        "unsupported": ("warn", "#FFFBEB", "#B54708"),
        "error": ("error", "#FEF2F2", "#DC2626"),
    }
    tone, s_bg, s_fg = tone_styles.get(status, ("ok", "#E7F3FF", "#175CD3"))
    payload = {
        "title": summary["title"],
        "subtitle": summary["subtitle"],
        "tone": tone,
        "status_label": status_text,
        "status_bg": s_bg,
        "status_fg": s_fg,
        "key_stats": summary["key_stats"],
        "bullets": summary["bullets"],
        "caveats": summary["caveats"],
        "active_evidence": active_evidence,
        "projector_mode": bool(projector_mode),
        "empty_message": status_text,
    }
    return _DIRECT_ANSWER_V2(
        data=payload,
        key=key,
        width="stretch",
        height="content",
        on_cite_change=on_cite_change or (lambda: None),
    )


def evidence_tier_bar_html(evidence_items: list[dict], relation_levels: dict | None = None) -> str:
    """Compact proportional stacked bar of five-level evidence tiers."""
    counts = Counter(primary_evidence_level(item, relation_levels) for item in evidence_items)
    total = sum(counts.values())
    if not total:
        return ""
    segments = []
    legends = []
    for level in EVIDENCE_LEVELS:
        cnt = counts.get(level, 0)
        if not cnt:
            continue
        bg, fg = EVIDENCE_COLORS[level]
        pct = cnt / total * 100
        segments.append(
            f'<div style="width:{pct:.2f}%;background:{fg};height:100%;" '
            f'title="{escape(level)}: {cnt} 段 ({pct:.0f}%)"></div>'
        )
        legends.append(
            f'<span style="display:inline-flex;align-items:center;gap:4px;font-size:11.5px;'
            f'color:#334155;font-variant-numeric:tabular-nums;">'
            f'<span style="width:8px;height:8px;border-radius:2px;background:{fg};'
            f'display:inline-block;"></span>{escape(level)} <b>{cnt}</b></span>'
        )
    return (
        '<div style="background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;'
        'padding:9px 11px;margin-bottom:8px;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;'
        'margin-bottom:6px;">'
        '<span style="font-size:12px;font-weight:700;color:#0F172A;">五级证据构成</span>'
        f'<span style="font-size:11px;color:#64748B;font-variant-numeric:tabular-nums;">'
        f'共 {total} 段去重原文</span></div>'
        '<div style="display:flex;height:9px;border-radius:999px;overflow:hidden;'
        f'background:#F1F5F9;gap:1px;margin-bottom:7px;">{"".join(segments)}</div>'
        '<div style="display:flex;flex-wrap:wrap;gap:8px 12px;">'
        f'{"".join(legends)}</div></div>'
    )


def developer_progress_bars_html(top_devs: list[dict], *, limit: int = 8) -> str:
    """DriftCrowdVis-style compact horizontal mini progress-bar ranking for developers."""
    rows = (top_devs or [])[:limit]
    if not rows:
        return ""
    max_val = max(int(r.get("pr_events") or 0) for r in rows) or 1
    total = sum(int(r.get("pr_events") or 0) for r in rows) or 1
    items = []
    for rank, row in enumerate(rows, 1):
        login = str(row.get("login") or "unknown")
        events = int(row.get("pr_events") or 0)
        width_pct = events / max_val * 100
        share_pct = events / total * 100
        bar_color = "#175CD3" if rank <= 2 else "#087A6B" if rank <= 5 else "#64748B"
        items.append(
            '<div style="display:grid;grid-template-columns:22px 118px minmax(0,1fr) 68px;'
            'align-items:center;gap:8px;padding:4px 2px;font-size:12.5px;'
            'font-variant-numeric:tabular-nums;">'
            f'<span style="color:#64748B;font-weight:700;font-size:11px;">#{rank}</span>'
            f'<span style="color:#0F172A;font-weight:600;white-space:nowrap;overflow:hidden;'
            f'text-overflow:ellipsis;">@{escape(login)}</span>'
            '<div style="height:10px;background:#F1F5F9;border-radius:4px;overflow:hidden;">'
            f'<div style="width:{width_pct:.1f}%;height:100%;background:{bar_color};'
            'border-radius:4px;"></div></div>'
            f'<span style="text-align:right;color:#0F172A;font-weight:700;">{events}'
            f'<span style="color:#64748B;font-weight:500;font-size:11px;"> '
            f'({share_pct:.0f}%)</span></span></div>'
        )
    return (
        '<div style="display:flex;flex-direction:column;gap:2px;padding:2px 0;">'
        f'{"".join(items)}</div>'
    )


def _compact_id(raw: object) -> str:
    text = str(raw or "")
    if len(text) <= 28:
        return text
    if ":" in text:
        prefix, rest = text.split(":", 1)
        return f"{prefix}:{rest[:10]}…"
    return text[:18] + "…"


def show_evidence_detail_body(
    item: dict,
    relation_levels: dict | None = None,
    *,
    projector_mode: bool = False,
):
    """Render a single evidence item cleanly inside the unified verification drawer."""
    badges = evidence_badge_html(item, relation_levels)
    if badges:
        st.markdown(badges, unsafe_allow_html=True)
    quote = item.get("quote") or ""
    language = "diff" if "diff --git " in quote else None
    st.code(quote, language=language, wrap_lines=language != "diff")
    note = format_context_note(item)
    if note:
        st.caption(f"上下文：{format_claim_markdown(note)}")
    btn_cols = st.columns(2, gap="small") if (
        item.get("url") and item.get("detail_url") and item["detail_url"] != item.get("url")
    ) else None
    if btn_cols:
        btn_cols[0].link_button("打开 GitHub 原始来源", item["url"], width="stretch")
        btn_cols[1].link_button("核对版本或提交", item["detail_url"], width="stretch")
    elif item.get("url"):
        st.link_button("打开 GitHub 原始来源", item["url"])
    meta_bits = []
    if item.get("start") is not None and item.get("end") is not None:
        meta_bits.append(f"逐字区间 [{item['start']}, {item['end']}) · Unicode")
    if item.get("author"):
        meta_bits.append(f"作者：{item['author']}")
    if item.get("time"):
        meta_bits.append(f"时间：{str(item['time'])[:19]}")
    if meta_bits:
        st.caption(" · ".join(meta_bits))
    if not projector_mode:
        id_bits = []
        if item.get("evidence_id"):
            id_bits.append(f"证据编号：{_compact_id(item['evidence_id'])}")
        elif item.get("passage_id") is not None:
            id_bits.append(f"原文片段：#{item['passage_id']}")
        if item.get("source_id"):
            id_bits.append(f"来源：{_compact_id(item['source_id'])}")
        if item.get("dataset_id"):
            id_bits.append(f"冻结数据版本：{item['dataset_id']}")
        if id_bits:
            st.caption(" · ".join(id_bits))


def render_evidence_drawer(
    catalog: list[dict],
    relation_levels: dict | None,
    *,
    state_prefix: str,
    anchor_prefix: str = "",
    heading: str = "统一原文核验抽屉",
    focus_context: dict | None = None,
    wide_mode: bool = False,
    projector_mode: bool = False,
):
    """Unified Evidence Verification Drawer synced with Direct Answer & Graph clicks."""
    active_key = f"{state_prefix}active-ev"
    focus_key = f"{state_prefix}graph-focus"
    edge_key = f"{state_prefix}graph-edge"

    if not catalog:
        with st.container(border=True):
            st.markdown(f"**{heading}**")
            st.caption("本次查询未返回可核验的冻结原文。")
        return

    total = len(catalog)
    current = int(st.session_state.get(active_key) or 1)
    if not 1 <= current <= total:
        current = 1
        st.session_state[active_key] = 1

    visible_nums = list(range(1, total + 1))
    focus_label = ""
    if focus_context and focus_context.get("ref"):
        matched = [n for n in (focus_context.get("evidence_numbers") or ()) if 1 <= n <= total]
        if matched:
            visible_nums = matched
            if current not in visible_nums:
                current = visible_nums[0]
                st.session_state[active_key] = current
        focus_label = str(focus_context.get("label") or focus_context.get("ref"))

    with st.container(border=True):
        hdr_l, hdr_r = st.columns([3.3, 1.2], vertical_alignment="center")
        hdr_l.markdown(f"**{heading}** · 第 **{current}** / {total} 条")
        if focus_label:
            def _clear_focus():
                st.session_state.pop(focus_key, None)
                st.session_state.pop(edge_key, None)

            hdr_r.button(
                "显示全部", key=f"{state_prefix}clear-focus", width="stretch",
                on_click=_clear_focus,
            )
        else:
            hdr_r.markdown(
                '<div style="text-align:right;font-size:12px;color:#64748B;'
                'white-space:nowrap;">逐字核验</div>',
                unsafe_allow_html=True,
            )

        if focus_label:
            matched_cnt = len(visible_nums) if focus_context.get("evidence_numbers") else 0
            if matched_cnt:
                st.info(f"已聚焦图谱对象 `{focus_label}`（命中 {matched_cnt} 条关联原文）")
            else:
                st.caption(
                    f"已聚焦图谱对象 `{focus_label}`（该节点无独立绑定的逐字片段，保留全部清单）"
                )

        # Fast selector: pills for compact sets, selectbox + prev/next for larger lists.
        pills_key = f"{state_prefix}ev-pills"
        sel_key = f"{state_prefix}ev-select"

        def _set_ev(num: int):
            st.session_state[active_key] = num

        def _on_pills_change():
            val = st.session_state.get(pills_key)
            if val is not None:
                st.session_state[active_key] = int(val)

        def _on_select_change():
            val = st.session_state.get(sel_key)
            if val is not None:
                st.session_state[active_key] = int(val)

        if len(visible_nums) <= 12:
            st.session_state[pills_key] = current
            st.pills(
                "切换核验原文",
                visible_nums,
                format_func=lambda n: f"[{n}]",
                key=pills_key,
                on_change=_on_pills_change,
                label_visibility="collapsed",
            )
        else:
            pos = visible_nums.index(current) if current in visible_nums else 0
            st.session_state[sel_key] = current
            c_prev, c_sel, c_next = st.columns([0.7, 3.6, 0.7], vertical_alignment="center")
            c_prev.button(
                "‹", key=f"{state_prefix}ev-prev", disabled=pos <= 0, width="stretch",
                on_click=_set_ev, args=(visible_nums[max(0, pos - 1)],),
            )
            c_sel.selectbox(
                "选择原文证据",
                visible_nums,
                format_func=lambda n: (
                    f"[{n}] {evidence_badge_text(catalog[n - 1], relation_levels) or '[冻结原文]'}"
                    f" · {evidence_card_label(catalog[n - 1])}"
                ),
                key=sel_key,
                on_change=_on_select_change,
                label_visibility="collapsed",
            )
            c_next.button(
                "›", key=f"{state_prefix}ev-next", disabled=pos >= len(visible_nums) - 1,
                width="stretch", on_click=_set_ev,
                args=(visible_nums[min(len(visible_nums) - 1, pos + 1)],),
            )

        item = catalog[current - 1]
        if anchor_prefix:
            st.markdown(f'<a id="{anchor_prefix}evidence-{current}"></a>', unsafe_allow_html=True)

        card_title = format_claim_markdown(evidence_card_label(item))
        if wide_mode:
            left_d, right_d = st.columns([1.3, 1.7], gap="medium")
            with left_d:
                st.markdown(f"**证据 {current} · {card_title}**")
                tier_html = evidence_tier_bar_html(catalog, relation_levels)
                if tier_html:
                    st.markdown(tier_html, unsafe_allow_html=True)
                src_counts = Counter(source_kind_label(row) for row in catalog)
                if src_counts:
                    st.caption(
                        "证据来源："
                        + " · ".join(f"{k} {v} 段" for k, v in src_counts.items())
                    )
                with st.expander(f"全部证据清单（共 {total} 条）", expanded=False):
                    for idx, row in enumerate(catalog, 1):
                        badge = evidence_badge_text(row, relation_levels) or "[冻结原文]"
                        mark = "▶ " if idx == current else ""
                        st.caption(
                            f"{mark}[{idx}] {badge} · "
                            f"{format_claim_markdown(evidence_card_label(row))}"
                        )
            with right_d:
                show_evidence_detail_body(item, relation_levels, projector_mode=projector_mode)
        else:
            st.markdown(f"**证据 {current} · {card_title}**")
            show_evidence_detail_body(item, relation_levels, projector_mode=projector_mode)
            with st.expander(f"全部证据清单（共 {total} 条）", expanded=False):
                for idx, row in enumerate(catalog, 1):
                    badge = evidence_badge_text(row, relation_levels) or "[冻结原文]"
                    mark = "▶ " if idx == current else ""
                    st.caption(
                        f"{mark}[{idx}] {badge} · "
                        f"{format_claim_markdown(evidence_card_label(row))}"
                    )
