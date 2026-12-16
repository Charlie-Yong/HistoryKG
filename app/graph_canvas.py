"""Self-contained interactive 2D SVG knowledge-graph canvas (zero external CDN)."""

from __future__ import annotations

import json
import re
from html import escape

from app.visuals import (
    EVIDENCE_COLORS,
    EVIDENCE_LEVELS,
    NODE_TYPES,
    RELATION_LEVELS,
    RELATION_NAMES,
)
from app.visuals import (
    label as entity_label,
)

TIER_STROKE = {
    "官方API": ("#175CD3", ""),
    "Git实证": ("#087A6B", ""),
    "AST静态": ("#6941C6", ""),
    "文本声称": ("#D97706", "6,4"),
    "LLM抽取": ("#64748B", "3,3"),
}
HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{16,40}$")


def _clean_text(value: object) -> str:
    return " ".join(str(value or "").split()).strip()


def _infer_type_from_ref(ref: str) -> str:
    if ref.startswith("PR#"):
        return "PullRequest"
    if ref.startswith("Issue#"):
        return "Issue"
    for prefix in (
        "Project", "Release", "Commit", "File", "Function", "Developer", "Decision",
    ):
        if ref.startswith(f"{prefix}:") or ref == prefix:
            return prefix
    return "Entity"


def _short_canvas_label(node_type: str, ref: str, raw_label: str) -> str:
    text = _clean_text(raw_label)
    if node_type == "Commit":
        sha = ref.split(":", 1)[1] if ":" in ref else text
        return sha[:8]
    if node_type == "File":
        path = ref.split(":", 1)[1] if ":" in ref else text
        path = path.split("@", 1)[0]
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2:
            short = f"{parts[-2]}/{parts[-1]}"
        else:
            short = parts[-1] if parts else path
        return short[:26] + ("…" if len(short) > 26 else "")
    if node_type == "Function":
        name = text or (ref.split(":", 1)[1] if ":" in ref else ref)
        name = name.split("::")[-1]
        return name[:24] + ("…" if len(name) > 24 else "")
    if node_type in {"PullRequest", "Issue"}:
        short = ref if ref.startswith(("PR#", "Issue#")) else text
        return short[:22]
    if node_type == "Release":
        tag = ref.split(":", 1)[1] if ":" in ref else text
        return f"v{tag}" if tag and tag[0].isdigit() else tag[:20]
    if node_type == "Developer":
        login = ref.split(":", 1)[1] if ":" in ref else text
        return f"@{login}" if login and not login.startswith("@") else login[:20]
    if node_type == "Project":
        name = ref.split(":", 1)[1] if ":" in ref else text
        return name.split("/")[-1][:22] or "Project"
    if node_type == "Decision":
        base = text or ref
        return base[:22] + ("…" if len(base) > 22 else "")
    if HEX_SHA_RE.match(text):
        return text[:8]
    return (text or ref)[:24] + ("…" if len(text or ref) > 24 else "")


def _full_title(node_type: str, ref: str, raw_label: str) -> str:
    text = _clean_text(raw_label)
    if node_type == "Commit":
        sha = ref.split(":", 1)[1] if ":" in ref else text
        return f"Commit {sha[:12]}"
    if node_type == "File":
        return ref.split(":", 1)[1] if ":" in ref else (text or ref)
    if node_type in {"PullRequest", "Issue"} and text and not text.startswith(ref):
        return f"{ref} · {text}"
    return text or ref


def _normalize_tier(raw_tier: str | None, edge_type: str) -> str:
    tier = _clean_text(raw_tier)
    for level in EVIDENCE_LEVELS:
        if tier.startswith(level):
            return level
    return RELATION_LEVELS.get(edge_type, "官方API")


def _path_entity_ref(entity: dict, fallback_id: str) -> str:
    etype = entity.get("type") or _infer_type_from_ref(fallback_id)
    props = entity.get("properties") or {}
    if etype == "PullRequest" and props.get("number") is not None:
        return f"PR#{props['number']}"
    if etype == "Issue" and props.get("number") is not None:
        return f"Issue#{props['number']}"
    if etype == "Release" and props.get("tag"):
        return f"Release:{props['tag']}"
    if etype == "File" and props.get("path"):
        return f"File:{props['path']}"
    if etype == "Developer" and props.get("login"):
        return f"Developer:{props['login']}"
    if etype == "Commit" and props.get("sha"):
        return f"Commit:{props['sha']}"
    if etype == "Function" and (props.get("qualified_name") or props.get("name")):
        return f"Function:{props.get('qualified_name') or props.get('name')}"
    if etype == "Project" and (props.get("repo") or props.get("name")):
        return f"Project:{props.get('repo') or props.get('name')}"
    return fallback_id


def normalize_subgraph(graph_subgraph=None, paths=None, *, max_nodes=48, max_edges=72) -> dict:
    """Normalize either `graph_subgraph` or legacy `paths` into a unified graph dict."""
    nodes_by_key: dict[str, dict] = {}
    id_to_key: dict[str, str] = {}
    edges_raw: list[dict] = []

    def upsert_node(key: str, *, node_id: str, node_type: str, raw_label: str):
        type_cn, color = NODE_TYPES.get(node_type, ("实体", "#475569"))
        existing = nodes_by_key.get(key)
        title = _full_title(node_type, key, raw_label)
        short = _short_canvas_label(node_type, key, raw_label)
        if existing is None:
            nodes_by_key[key] = {
                "key": key,
                "id": node_id,
                "ref": key,
                "type": node_type,
                "type_cn": type_cn,
                "color": color,
                "short": short,
                "title": title,
            }
        elif len(title) > len(existing["title"]):
            existing["title"] = title
            existing["short"] = short
        id_to_key[node_id] = key
        id_to_key[key] = key

    sg = graph_subgraph if isinstance(graph_subgraph, dict) else {}
    for raw in sg.get("nodes") or ():
        if not isinstance(raw, dict):
            continue
        key = _clean_text(raw.get("ref") or raw.get("id"))
        if not key:
            continue
        node_id = _clean_text(raw.get("id")) or key
        node_type = _clean_text(raw.get("type")) or _infer_type_from_ref(key)
        upsert_node(key, node_id=node_id, node_type=node_type, raw_label=raw.get("label") or key)

    for edge in sg.get("edges") or ():
        if not isinstance(edge, dict):
            continue
        src = _clean_text(edge.get("from"))
        dst = _clean_text(edge.get("to"))
        etype = _clean_text(edge.get("type"))
        if not (src and dst and etype):
            continue
        edges_raw.append({
            "from": id_to_key.get(src, src),
            "to": id_to_key.get(dst, dst),
            "type": etype,
            "trust_tier": _normalize_tier(edge.get("trust_tier"), etype),
        })

    for path in paths or ():
        if not isinstance(path, dict):
            continue
        ent_map = {e["id"]: e for e in (path.get("entities") or ()) if isinstance(e, dict)}
        for eid in path.get("entity_ids") or ():
            ent = ent_map.get(eid, {})
            ref = _path_entity_ref(ent, str(eid))
            etype = ent.get("type") or _infer_type_from_ref(ref)
            upsert_node(ref, node_id=str(eid), node_type=etype, raw_label=entity_label(ent, ref))
        for rel in path.get("relations") or ():
            if not isinstance(rel, dict):
                continue
            src = id_to_key.get(rel.get("from_id", ""), str(rel.get("from_id", "")))
            dst = id_to_key.get(rel.get("to_id", ""), str(rel.get("to_id", "")))
            etype = _clean_text(rel.get("type"))
            if src and dst and etype:
                edges_raw.append({
                    "from": src,
                    "to": dst,
                    "type": etype,
                    "trust_tier": _normalize_tier(None, etype),
                })

    seen_edges: set[tuple[str, str, str]] = set()
    dedup_edges: list[dict] = []
    for edge in edges_raw:
        sig = (edge["from"], edge["to"], edge["type"])
        if sig in seen_edges:
            continue
        seen_edges.add(sig)
        for endpoint in (edge["from"], edge["to"]):
            if endpoint not in nodes_by_key:
                inferred = _infer_type_from_ref(endpoint)
                upsert_node(endpoint, node_id=endpoint, node_type=inferred, raw_label=endpoint)
        tier = edge["trust_tier"]
        stroke, dash = TIER_STROKE.get(tier, ("#475569", ""))
        dedup_edges.append({
            **edge,
            "cn_name": RELATION_NAMES.get(edge["type"], edge["type"]),
            "color": stroke,
            "dash": dash,
        })
        if len(dedup_edges) >= max_edges:
            break

    # Prioritize connected nodes and compute degrees.
    degree: dict[str, int] = {}
    for edge in dedup_edges:
        degree[edge["from"]] = degree.get(edge["from"], 0) + 1
        degree[edge["to"]] = degree.get(edge["to"], 0) + 1

    ordered_nodes = sorted(
        nodes_by_key.values(),
        key=lambda n: (-degree.get(n["key"], 0), n["type"], n["key"]),
    )[:max_nodes]
    kept_keys = {n["key"] for n in ordered_nodes}
    final_edges = [e for e in dedup_edges if e["from"] in kept_keys and e["to"] in kept_keys]

    # Mark parallel edges between the same unordered pair so curves separate cleanly.
    pair_groups: dict[tuple[str, str], list[int]] = {}
    for idx, edge in enumerate(final_edges):
        pair = tuple(sorted((edge["from"], edge["to"])))
        pair_groups.setdefault(pair, []).append(idx)
    for indices in pair_groups.values():
        total = len(indices)
        for slot, idx in enumerate(indices):
            final_edges[idx]["curve_slot"] = slot
            final_edges[idx]["curve_total"] = total

    for node in ordered_nodes:
        node["degree"] = degree.get(node["key"], 0)

    tier_counts = {
        tier: sum(1 for e in final_edges if e["trust_tier"] == tier)
        for tier in EVIDENCE_LEVELS
        if any(e["trust_tier"] == tier for e in final_edges)
    }
    return {
        "nodes": ordered_nodes,
        "edges": final_edges,
        "tier_counts": tier_counts,
        "node_count": len(ordered_nodes),
        "edge_count": len(final_edges),
    }


def _safe_json(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False)
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_graph_html(
    subgraph: dict,
    *,
    height: int = 490,
    title: str = "Neo4j 交互知识图谱",
    focus_ref: str | None = None,
) -> str:
    """Return a self-contained HTML5/SVG interactive graph view safe for `st.iframe`."""
    payload = {
        "nodes": subgraph.get("nodes") or [],
        "edges": subgraph.get("edges") or [],
        "tier_counts": subgraph.get("tier_counts") or {},
        "tier_colors": {k: {"bg": v[0], "fg": v[1]} for k, v in EVIDENCE_COLORS.items()},
        "focus_ref": _clean_text(focus_ref) if focus_ref else "",
    }
    safe_title = escape(title)
    count_text = f"{len(payload['nodes'])} 实体 · {len(payload['edges'])} 关系"
    data_json = _safe_json(payload)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%;
    height: 100%;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC",
                 "Segoe UI", Roboto, sans-serif;
    background: transparent;
    color: #0F172A;
    overflow: hidden;
  }}
  .kg-shell {{
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    border: 1px solid #D8E3EC;
    border-radius: 14px;
    background: #FFFFFF;
    overflow: hidden;
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
  }}
  .kg-bar {{
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 8px 12px;
    background: linear-gradient(180deg, #F8FBFD 0%, #F2F7FA 100%);
    border-bottom: 1px solid #E2EBF1;
  }}
  .kg-title-wrap {{
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .kg-title {{
    font-size: 13px;
    font-weight: 700;
    color: #102A43;
    letter-spacing: 0.01em;
  }}
  .kg-count {{
    font-size: 11px;
    font-weight: 600;
    color: #334E68;
    background: #E6EFF5;
    padding: 2px 8px;
    border-radius: 999px;
  }}
  .kg-controls {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }}
  .tier-btn {{
    border: 1px solid transparent;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
    transition: opacity 0.15s ease, transform 0.1s ease;
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }}
  .tier-btn.inactive {{
    opacity: 0.35;
    filter: grayscale(0.5);
  }}
  .zoom-btn {{
    border: 1px solid #CBD5E1;
    background: #FFFFFF;
    color: #334155;
    border-radius: 7px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
    cursor: pointer;
  }}
  .zoom-btn:hover {{ background: #F1F5F9; }}
  .kg-stage {{
    flex: 1 1 auto;
    min-height: 200px;
    position: relative;
    width: 100%;
    background-color: #FAFCFD;
    background-image: radial-gradient(#DCE5EC 1px, transparent 1px);
    background-size: 20px 20px;
    cursor: grab;
    user-select: none;
    overflow: hidden;
  }}
  .kg-stage.panning {{ cursor: grabbing; }}
  svg#kg-svg {{
    width: 100%;
    height: 100%;
    display: block;
  }}
  .kg-node {{ cursor: pointer; }}
  .kg-node rect.card {{
    transition: stroke-width 0.12s ease, filter 0.12s ease;
  }}
  .kg-node:hover rect.card {{
    filter: drop-shadow(0 3px 7px rgba(15, 23, 42, 0.14));
  }}
  .dimmed {{ opacity: 0.18; }}
  .kg-footer {{
    flex: 0 0 auto;
    max-height: 118px;
    overflow-y: auto;
    padding: 8px 12px;
    background: #F8FAFC;
    border-top: 1px solid #E2EBF1;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 4px;
  }}
  .kg-hint {{
    font-size: 11.5px;
    color: #475569;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }}
  .legend-row {{
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    font-size: 11px;
    color: #475569;
  }}
  .legend-item {{
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }}
  .line-swatch {{
    width: 18px;
    height: 0;
    display: inline-block;
  }}
  .inspector-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }}
  .inspector-title {{
    font-size: 12.5px;
    font-weight: 700;
    color: #0F172A;
    word-break: break-word;
  }}
  .type-pill {{
    display: inline-block;
    padding: 1px 7px;
    border-radius: 999px;
    font-size: 10.5px;
    font-weight: 700;
    color: #FFFFFF;
    margin-right: 6px;
  }}
  .rel-chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    margin-top: 2px;
  }}
  .rel-chip {{
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 6px;
    background: #FFFFFF;
    border: 1px solid #DCE5EC;
    color: #334155;
  }}
</style>
</head>
<body>
<div class="kg-shell">
  <div class="kg-bar">
    <div class="kg-title-wrap">
      <span class="kg-title">{safe_title}</span>
      <span class="kg-count" id="kg-count">{count_text}</span>
    </div>
    <div class="kg-controls" id="kg-controls"></div>
  </div>
  <div class="kg-stage" id="kg-stage">
    <svg id="kg-svg" xmlns="http://www.w3.org/2000/svg">
      <defs id="kg-defs"></defs>
      <g id="kg-viewport">
        <g id="kg-edges"></g>
        <g id="kg-nodes"></g>
      </g>
    </svg>
  </div>
  <div class="kg-footer" id="kg-footer"></div>
</div>
<script id="kg-data" type="application/json">{data_json}</script>
<script>
(function() {{
  const SVG_NS = "http://www.w3.org/2000/svg";
  const data = JSON.parse(document.getElementById("kg-data").textContent);
  const nodes = (data.nodes || []).map((n, idx) => ({{ ...n, idx }}));
  const edges = (data.edges || []).map((e, idx) => ({{ ...e, idx }}));
  const tierColors = data.tier_colors || {{}};
  const focusRef = data.focus_ref || "";

  const stage = document.getElementById("kg-stage");
  const svg = document.getElementById("kg-svg");
  const defs = document.getElementById("kg-defs");
  const viewport = document.getElementById("kg-viewport");
  const edgeLayer = document.getElementById("kg-edges");
  const nodeLayer = document.getElementById("kg-nodes");
  const controls = document.getElementById("kg-controls");
  const footer = document.getElementById("kg-footer");
  const countEl = document.getElementById("kg-count");

  function stageSize() {{
    const rect = stage.getBoundingClientRect();
    return {{
      w: Math.max(240, rect.width || stage.clientWidth || 560),
      h: Math.max(200, rect.height || stage.clientHeight || 320),
    }};
  }}
  const initSize = stageSize();
  const W = initSize.w;
  const H = initSize.h;
  const activeTiers = new Set(Object.keys(data.tier_counts || {{}}));
  let selectedKey = null;

  function el(tag, attrs) {{
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {{}})) {{
      node.setAttribute(k, String(v));
    }}
    return node;
  }}

  // Build arrowheads for each distinct edge color.
  const colorToMarker = {{}};
  const usedColors = [...new Set(edges.map(e => e.color || "#475569"))];
  usedColors.forEach((col, i) => {{
    const id = "arrow-" + i;
    colorToMarker[col] = id;
    const marker = el("marker", {{
      id, viewBox: "0 -5 10 10", refX: 9, refY: 0,
      markerWidth: 6.5, markerHeight: 6.5, orient: "auto",
    }});
    marker.appendChild(el("path", {{ d: "M0,-4.2L9.2,0L0,4.2Z", fill: col }}));
    defs.appendChild(marker);
  }});

  // Estimate pill widths based on text length.
  nodes.forEach(n => {{
    const textLen = (n.short || n.ref).length;
    n.w = Math.min(188, Math.max(82, 46 + textLen * 7.2));
    n.h = 30;
  }});

  // Component-aware seed layout + damped force-directed refinement.
  const byKey = Object.fromEntries(nodes.map(n => [n.key, n]));
  const adj = Object.fromEntries(nodes.map(n => [n.key, []]));
  for (const e of edges) {{
    if (adj[e.from] && adj[e.to]) {{
      adj[e.from].push(e.to);
      adj[e.to].push(e.from);
    }}
  }}
  const visited = new Set();
  const components = [];
  for (const n of nodes) {{
    if (visited.has(n.key)) continue;
    const comp = [];
    const queue = [n.key];
    visited.add(n.key);
    while (queue.length) {{
      const cur = queue.shift();
      comp.push(byKey[cur]);
      for (const nxt of adj[cur] || []) {{
        if (!visited.has(nxt)) {{ visited.add(nxt); queue.push(nxt); }}
      }}
    }}
    components.push(comp);
  }}
  components.sort((a, b) => b.length - a.length);

  const compCount = components.length;
  const cols = compCount <= 1 ? 1 : (compCount <= 6 ? 2 : 3);
  const rows = Math.max(1, Math.ceil(compCount / cols));
  const cellW = Math.max(460, W / cols);
  const cellH = Math.max(155, H / rows);

  components.forEach((comp, ci) => {{
    const cx = compCount === 1 ? W * 0.5 : (ci % cols + 0.5) * cellW;
    const cy = compCount === 1 ? H * 0.5 : (Math.floor(ci / cols) + 0.5) * cellH;
    const hubIdx = comp.findIndex(n =>
      (focusRef && (n.key === focusRef || n.ref === focusRef)) ||
      n.type === "Project" || n.type === "Release"
    );
    const root = comp[hubIdx >= 0 ? hubIdx : 0];
    comp.forEach((n, i) => {{
      n.cx = cx;
      n.cy = cy;
      if (comp.length === 2) {{
        const peer = comp[1 - i];
        const hasOut = edges.some(e => e.from === n.key && e.to === peer.key);
        const peerOut = edges.some(e => e.from === peer.key && e.to === n.key);
        const dir = hasOut !== peerOut ? (hasOut ? -1 : 1) : (i === 0 ? -1 : 1);
        n.x = cx + dir * 138;
        n.y = cy;
      }} else if (n === root && comp.length > 2) {{
        n.x = cx;
        n.y = cy;
      }} else {{
        const ring = n.degree >= 3 ? 0.28 : 0.42;
        const rx = compCount === 1 ? Math.min(W, H) * ring * 1.18 : cellW * 0.34;
        const ry = compCount === 1 ? Math.min(W, H) * ring * 0.92 : cellH * 0.34;
        const angle = (2 * Math.PI * i) / Math.max(1, comp.length) - Math.PI / 2;
        n.x = cx + Math.cos(angle) * rx;
        n.y = cy + Math.sin(angle) * ry;
      }}
      n.vx = 0;
      n.vy = 0;
    }});
  }});

  const count = nodes.length;
  const linkDist = compCount > 1 ? 180 : (count > 22 ? 132 : count > 10 ? 148 : 165);
  const ticks = count > 1 ? (compCount > 1 && components.every(c => c.length <= 2) ? 0 : 140) : 0;
  for (let t = 0; t < ticks; t++) {{
    const alpha = 1 - t / ticks;
    for (let i = 0; i < count; i++) {{
      for (let j = i + 1; j < count; j++) {{
        const a = nodes[i], b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        const dist2 = dx * dx + dy * dy + 0.01;
        const dist = Math.sqrt(dist2);
        const minSep = (a.w + b.w) * 0.54;
        const rep = (dist < minSep ? 15000 : 5600) / dist2;
        const fx = (dx / dist) * rep;
        const fy = (dy / dist) * rep;
        a.vx -= fx; a.vy -= fy;
        b.vx += fx; b.vy += fy;
      }}
    }}
    for (const e of edges) {{
      const a = byKey[e.from], b = byKey[e.to];
      if (!a || !b || a === b) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const force = (dist - linkDist) * 0.038;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      a.vx += fx; a.vy += fy;
      b.vx -= fx; b.vy -= fy;
    }}
    for (const n of nodes) {{
      n.vx += ((n.cx ?? W * 0.5) - n.x) * 0.022;
      n.vy += ((n.cy ?? H * 0.5) - n.y) * 0.026;
      n.vx *= 0.72;
      n.vy *= 0.72;
      const step = Math.max(0.25, alpha);
      n.x += Math.max(-24, Math.min(24, n.vx * step));
      n.y += Math.max(-24, Math.min(24, n.vy * step));
    }}
  }}

  // A single importer or dependency can have long file labels. Fan out in two columns.
  const hub = byKey[focusRef];
  const importsOnly = hub && edges.length && edges.every(e => e.type === "Imports");
  const incoming = importsOnly && edges.every(e => e.to === focusRef);
  if (importsOnly && (incoming || edges.every(e => e.from === focusRef))) {{
    const peers = nodes.filter(n => n !== hub);
    hub.x = incoming ? 300 : 0;
    hub.y = 0;
    peers.forEach((n, i) => {{
      n.x = incoming ? 0 : 300;
      n.y = (i - (peers.length - 1) / 2) * 52;
    }});
  }}

  // Viewport pan & zoom state.
  let tx = 0, ty = 0, scale = 1;
  function applyTransform() {{
    const t = `translate(${{tx.toFixed(1)}},${{ty.toFixed(1)}}) scale(${{scale.toFixed(3)}})`;
    viewport.setAttribute("transform", t);
  }}
  function fitView() {{
    if (!nodes.length) return;
    const sz = stageSize();
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of nodes) {{
      minX = Math.min(minX, n.x - n.w / 2 - 28);
      maxX = Math.max(maxX, n.x + n.w / 2 + 28);
      minY = Math.min(minY, n.y - n.h / 2 - 26);
      maxY = Math.max(maxY, n.y + n.h / 2 + 26);
    }}
    const bw = Math.max(120, maxX - minX);
    const bh = Math.max(100, maxY - minY);
    scale = Math.min(1.15, Math.max(0.28, Math.min((sz.w - 20) / bw, (sz.h - 20) / bh)));
    tx = sz.w / 2 - ((minX + maxX) / 2) * scale;
    ty = sz.h / 2 - ((minY + maxY) / 2) * scale;
    applyTransform();
  }}

  // Build SVG edge elements.
  const edgeEls = edges.map(e => {{
    const g = el("g", {{ class: "kg-edge" }});
    const path = el("path", {{
      fill: "none",
      stroke: e.color || "#475569",
      "stroke-width": e.trust_tier === "官方API" ? 2.2 : 1.85,
      "stroke-linecap": "round",
      "marker-end": `url(#${{colorToMarker[e.color || "#475569"]}})`,
    }});
    if (e.dash) path.setAttribute("stroke-dasharray", e.dash);
    const pill = el("rect", {{
      rx: 6, ry: 6, fill: "#FFFFFF", "fill-opacity": 0.92,
      stroke: e.color || "#CBD5E1", "stroke-width": 0.8,
    }});
    const text = el("text", {{
      "font-size": 10, "font-weight": 600, fill: e.color || "#334155",
      "text-anchor": "middle", "dominant-baseline": "central",
    }});
    text.textContent = e.cn_name || e.type;
    const tip = el("title");
    tip.textContent = `${{e.from}} → ${{e.type}} (${{e.cn_name}}) → ${{e.to}} [${{e.trust_tier}}]`;
    g.appendChild(tip);
    g.appendChild(path);
    g.appendChild(pill);
    g.appendChild(text);
    edgeLayer.appendChild(g);
    return {{ data: e, g, path, pill, text }};
  }});

  // Build SVG node elements.
  const nodeEls = nodes.map(n => {{
    const g = el("g", {{ class: "kg-node" }});
    const isFocus = focusRef && (n.key === focusRef || n.ref === focusRef);
    const rect = el("rect", {{
      class: "card",
      x: -n.w / 2, y: -n.h / 2, width: n.w, height: n.h, rx: 10, ry: 10,
      fill: isFocus ? "#EFF6FF" : "#FFFFFF",
      stroke: n.color || "#475569",
      "stroke-width": isFocus ? 2.6 : 1.6,
    }});
    const dot = el("circle", {{
      cx: -n.w / 2 + 13, cy: 0, r: 5.5, fill: n.color || "#475569",
    }});
    const lbl = el("text", {{
      x: -n.w / 2 + 24, y: 0.5, "font-size": 11.5, "font-weight": 650,
      fill: "#0F172A", "dominant-baseline": "central",
    }});
    lbl.textContent = n.short || n.ref;
    const tip = el("title");
    tip.textContent = `[${{n.type_cn}}] ${{n.title}}`;
    g.appendChild(tip);
    g.appendChild(rect);
    g.appendChild(dot);
    g.appendChild(lbl);
    nodeLayer.appendChild(g);
    return {{ data: n, g, rect }};
  }});

  function edgeGeometry(a, b, e) {{
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const ux = dx / dist, uy = dy / dist;
    const padA = Math.min(a.w / 2 + 4, (a.w / 2) / Math.max(0.35, Math.abs(ux)));
    const padB = Math.min(b.w / 2 + 8, (b.w / 2 + 4) / Math.max(0.35, Math.abs(ux)));
    const sx = a.x + ux * Math.min(padA, dist * 0.38);
    const sy = a.y + uy * Math.min(a.h / 2 + 4, dist * 0.38);
    const ex = b.x - ux * Math.min(padB, dist * 0.42);
    const ey = b.y - uy * Math.min(b.h / 2 + 7, dist * 0.42);
    const total = e.curve_total || 1;
    const slot = e.curve_slot || 0;
    let bend = 0;
    if (total > 1) {{
      const offset = slot - (total - 1) / 2;
      const sign = e.from < e.to ? 1 : -1;
      bend = offset * 52 * sign;
    }}
    const mx = (sx + ex) / 2 - uy * bend;
    const my = (sy + ey) / 2 + ux * bend;
    const lx = 0.25 * sx + 0.5 * mx + 0.25 * ex;
    const ly = 0.25 * sy + 0.5 * my + 0.25 * ey;
    const d = (
      `M${{sx.toFixed(1)}},${{sy.toFixed(1)}} `
      + `Q${{mx.toFixed(1)}},${{my.toFixed(1)}} `
      + `${{ex.toFixed(1)}},${{ey.toFixed(1)}}`
    );
    return {{ d, lx, ly }};
  }}

  function redraw() {{
    const visibleEdges = edgeEls.filter(item => activeTiers.has(item.data.trust_tier));
    const connectedKeys = new Set();
    if (selectedKey) connectedKeys.add(selectedKey);
    for (const item of visibleEdges) {{
      const e = item.data;
      if (selectedKey && (e.from === selectedKey || e.to === selectedKey)) {{
        connectedKeys.add(e.from);
        connectedKeys.add(e.to);
      }}
    }}

    for (const item of edgeEls) {{
      const e = item.data;
      const visible = activeTiers.has(e.trust_tier);
      item.g.style.display = visible ? "" : "none";
      if (!visible) continue;
      const a = byKey[e.from], b = byKey[e.to];
      if (!a || !b) continue;
      const geom = edgeGeometry(a, b, e);
      item.path.setAttribute("d", geom.d);
      const lw = Math.max(36, (e.cn_name || e.type).length * 10.5 + 10);
      item.pill.setAttribute("x", (geom.lx - lw / 2).toFixed(1));
      item.pill.setAttribute("y", (geom.ly - 8.5).toFixed(1));
      item.pill.setAttribute("width", lw.toFixed(1));
      item.pill.setAttribute("height", "17");
      item.text.setAttribute("x", geom.lx.toFixed(1));
      item.text.setAttribute("y", geom.ly.toFixed(1));
      const dim = selectedKey && !(e.from === selectedKey || e.to === selectedKey);
      item.g.classList.toggle("dimmed", Boolean(dim));
    }}

    for (const item of nodeEls) {{
      const n = item.data;
      item.g.setAttribute("transform", `translate(${{n.x.toFixed(1)}},${{n.y.toFixed(1)}})`);
      const dim = selectedKey && !connectedKeys.has(n.key);
      item.g.classList.toggle("dimmed", Boolean(dim));
      const sw = n.key === selectedKey
        ? "3.0"
        : (focusRef && n.key === focusRef ? "2.6" : "1.6");
      item.rect.setAttribute("stroke-width", sw);
    }}
    const totalShown = `${{visibleEdges.length}}/${{edges.length}}`;
    countEl.textContent = `${{nodes.length}} 实体 · ${{totalShown}} 关系`;
  }}

  function renderFooter() {{
    footer.textContent = "";
    if (!selectedKey || !byKey[selectedKey]) {{
      const hint = document.createElement("div");
      hint.className = "kg-hint";
      const left = document.createElement("span");
      left.textContent = "拖拽节点调整布局 · 滚轮缩放 · 点击任意节点聚焦 1 跳证据邻域";
      const legend = document.createElement("div");
      legend.className = "legend-row";
      [
        ["官方API", "#175CD3", "solid"],
        ["Git实证", "#087A6B", "solid"],
        ["AST静态", "#6941C6", "solid"],
        ["文本声称", "#D97706", "dashed"],
        ["LLM抽取", "#64748B", "dotted"],
      ].forEach(([name, col, style]) => {{
        const item = document.createElement("span");
        item.className = "legend-item";
        const sw = document.createElement("span");
        sw.className = "line-swatch";
        sw.style.borderTop = `2.2px ${{style}} ${{col}}`;
        item.appendChild(sw);
        item.appendChild(document.createTextNode(name));
        legend.appendChild(item);
      }});
      hint.appendChild(left);
      hint.appendChild(legend);
      footer.appendChild(hint);
      return;
    }}
    const node = byKey[selectedKey];
    const head = document.createElement("div");
    head.className = "inspector-head";
    const titleWrap = document.createElement("div");
    titleWrap.className = "inspector-title";
    const pill = document.createElement("span");
    pill.className = "type-pill";
    pill.style.background = node.color || "#475569";
    pill.textContent = node.type_cn;
    titleWrap.appendChild(pill);
    titleWrap.appendChild(document.createTextNode(node.title));
    const clearBtn = document.createElement("button");
    clearBtn.className = "zoom-btn";
    clearBtn.textContent = "清除聚焦";
    clearBtn.addEventListener("click", () => {{ selectedKey = null; redraw(); renderFooter(); }});
    head.appendChild(titleWrap);
    head.appendChild(clearBtn);
    footer.appendChild(head);

    const chips = document.createElement("div");
    chips.className = "rel-chips";
    const incident = edges.filter(
      e => activeTiers.has(e.trust_tier) && (e.from === selectedKey || e.to === selectedKey)
    );
    incident.slice(0, 8).forEach(e => {{
      const chip = document.createElement("span");
      chip.className = "rel-chip";
      const dir = e.from === selectedKey
        ? `→ ${{e.cn_name}} → ${{e.to}}`
        : `${{e.from}} → ${{e.cn_name}} →`;
      chip.textContent = `[${{e.trust_tier}}] ${{dir}}`;
      chips.appendChild(chip);
    }});
    if (incident.length > 8) {{
      const more = document.createElement("span");
      more.className = "rel-chip";
      more.textContent = `另有 ${{incident.length - 8}} 条关系…`;
      chips.appendChild(more);
    }}
    footer.appendChild(chips);
  }}

  // Build evidence-tier filter controls + zoom buttons.
  Object.entries(data.tier_counts || {{}}).forEach(([tier, num]) => {{
    const btn = document.createElement("button");
    btn.className = "tier-btn";
    const palette = tierColors[tier] || {{ bg: "#E2E8F0", fg: "#334155" }};
    btn.style.background = palette.bg;
    btn.style.color = palette.fg;
    btn.style.borderColor = palette.fg + "33";
    btn.textContent = `${{tier}} (${{num}})`;
    btn.addEventListener("click", () => {{
      if (activeTiers.has(tier)) activeTiers.delete(tier);
      else activeTiers.add(tier);
      btn.classList.toggle("inactive", !activeTiers.has(tier));
      redraw();
      renderFooter();
    }});
    controls.appendChild(btn);
  }});
  [
    ["+", () => {{ scale = Math.min(2.4, scale * 1.18); applyTransform(); }}],
    ["−", () => {{ scale = Math.max(0.32, scale / 1.18); applyTransform(); }}],
    ["重置", () => {{ fitView(); }}],
  ].forEach(([label, fn]) => {{
    const btn = document.createElement("button");
    btn.className = "zoom-btn";
    btn.textContent = label;
    btn.addEventListener("click", fn);
    controls.appendChild(btn);
  }});

  // Node drag & click interactions.
  let dragging = null, dragMoved = false, startX = 0, startY = 0;
  nodeEls.forEach(item => {{
    item.g.addEventListener("pointerdown", ev => {{
      ev.stopPropagation();
      dragging = item.data;
      dragMoved = false;
      startX = ev.clientX;
      startY = ev.clientY;
      item.g.setPointerCapture(ev.pointerId);
    }});
    item.g.addEventListener("pointermove", ev => {{
      if (dragging !== item.data) return;
      const dx = (ev.clientX - startX) / scale;
      const dy = (ev.clientY - startY) / scale;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragMoved = true;
      dragging.x += dx;
      dragging.y += dy;
      startX = ev.clientX;
      startY = ev.clientY;
      redraw();
    }});
    item.g.addEventListener("pointerup", () => {{
      if (dragging === item.data && !dragMoved) {{
        selectedKey = selectedKey === item.data.key ? null : item.data.key;
        redraw();
        renderFooter();
      }}
      dragging = null;
    }});
  }});

  // Canvas pan & wheel zoom.
  let panning = false, panX = 0, panY = 0, panMoved = false;
  stage.addEventListener("pointerdown", ev => {{
    if (ev.target.closest(".kg-node")) return;
    panning = true;
    panMoved = false;
    panX = ev.clientX;
    panY = ev.clientY;
    stage.classList.add("panning");
  }});
  window.addEventListener("pointermove", ev => {{
    if (!panning) return;
    const dx = ev.clientX - panX, dy = ev.clientY - panY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) panMoved = true;
    tx += dx; ty += dy;
    panX = ev.clientX; panY = ev.clientY;
    applyTransform();
  }});
  window.addEventListener("pointerup", () => {{
    if (panning && !panMoved && selectedKey) {{
      selectedKey = null;
      redraw();
      renderFooter();
    }}
    panning = false;
    stage.classList.remove("panning");
  }});
  stage.addEventListener("wheel", ev => {{
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.12 : 0.89;
    const rect = stage.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const next = Math.min(2.4, Math.max(0.32, scale * factor));
    tx = mx - (mx - tx) * (next / scale);
    ty = my - (my - ty) * (next / scale);
    scale = next;
    applyTransform();
  }}, {{ passive: false }});

  fitView();
  redraw();
  renderFooter();
  if (typeof ResizeObserver !== "undefined") {{
    let first = true;
    const ro = new ResizeObserver(() => {{
      if (first) {{ first = false; }}
      fitView();
    }});
    ro.observe(stage);
  }}
}})();
</script>
</body>
</html>
"""
