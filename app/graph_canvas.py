"""Self-contained interactive 2D SVG knowledge-graph cockpit (zero external CDN)."""

from __future__ import annotations

import json
import re
from html import escape

import streamlit as st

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
        ref_body = ref.split(":", 1)[1] if ":" in ref else ref
        if "::" in ref_body:
            name = ref_body.split("::")[-1]
        elif "." in ref_body and "/" not in ref_body:
            parts = [p for p in ref_body.split(".") if p]
            if len(parts) >= 2 and parts[-2][0:1].isupper():
                name = f"{parts[-2]}.{parts[-1]}"
            else:
                name = parts[-1] if parts else ref_body
        elif "::" in text:
            name = text.split("::")[-1]
        else:
            name = text or ref_body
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


def infer_default_layout(subgraph: dict, focus_ref: str | None = None) -> str:
    """Choose the cleanest non-overlapping layout automatically from graph topology."""
    nodes = subgraph.get("nodes") or []
    edges = subgraph.get("edges") or []
    if not edges:
        return "force"
    edge_types = {e.get("type") for e in edges}
    node_types = {n.get("type") for n in nodes}
    # Pairwise closure audit (Closes / ClaimsToClose): preserve crisp 2xN dual-arc grid.
    if edge_types <= {"Closes", "ClaimsToClose"}:
        return "force"
    # AST file dependency graph: three-column Importers -> Focus File -> Imports flow.
    if "Imports" in edge_types:
        import_edges = [e for e in edges if e.get("type") == "Imports"]
        if len(import_edges) >= 2 or (focus_ref and focus_ref.startswith("File:")):
            return "ast_flow"
    # Multi-stage causal lifecycle (PR -> Commit -> File / Release, Developer -> PR -> Decision).
    if len(node_types) >= 3 or len(edges) >= 10:
        return "swimlane"
    return "force"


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
            "evidence_ids": list(edge.get("evidence_ids") or ()),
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
                    "evidence_ids": list(rel.get("evidence_ids") or ()),
                })

    seen_edges: dict[tuple[str, str, str], dict] = {}
    dedup_edges: list[dict] = []
    for edge in edges_raw:
        sig = (edge["from"], edge["to"], edge["type"])
        if sig in seen_edges:
            existing_eids = seen_edges[sig]["evidence_ids"]
            for eid in edge.get("evidence_ids") or ():
                if eid not in existing_eids:
                    existing_eids.append(eid)
            continue
        for endpoint in (edge["from"], edge["to"]):
            if endpoint not in nodes_by_key:
                inferred = _infer_type_from_ref(endpoint)
                upsert_node(endpoint, node_id=endpoint, node_type=inferred, raw_label=endpoint)
        tier = edge["trust_tier"]
        stroke, dash = TIER_STROKE.get(tier, ("#475569", ""))
        item = {
            **edge,
            "cn_name": RELATION_NAMES.get(edge["type"], edge["type"]),
            "color": stroke,
            "dash": dash,
        }
        seen_edges[sig] = item
        dedup_edges.append(item)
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


_GRAPH_HTML_SHELL = """
<div class="kg-shell" id="kg-shell">
  <div class="kg-bar">
    <div class="kg-title-wrap">
      <span class="kg-badge">图谱</span>
      <span class="kg-title" id="kg-title"></span>
    </div>
    <div class="kg-bar-right">
      <div class="kg-seg" id="kg-layout-seg" role="group" aria-label="布局切换"></div>
      <div class="kg-tools" id="kg-tools"></div>
    </div>
  </div>
  <div class="kg-subbar">
    <span class="kg-sub-summary tabular-nums" id="kg-count"></span>
    <div class="kg-tiers" id="kg-tiers"></div>
  </div>
  <div class="kg-stage" id="kg-stage">
    <svg id="kg-svg" xmlns="http://www.w3.org/2000/svg">
      <defs id="kg-defs"></defs>
      <g id="kg-viewport">
        <g id="kg-backdrop"></g>
        <g id="kg-edges"></g>
        <g id="kg-nodes"></g>
      </g>
    </svg>
    <div class="kg-tooltip" id="kg-tooltip" hidden></div>
  </div>
  <div class="kg-footer" id="kg-footer"></div>
</div>
"""

_GRAPH_CSS = """
:host {
  display: block;
  width: 100%;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
.tabular-nums { font-variant-numeric: tabular-nums; }
.kg-shell {
  width: 100%;
  height: var(--kg-height, 540px);
  display: flex;
  flex-direction: column;
  border: 1px solid #E2E8F0;
  border-radius: 12px;
  background: #FFFFFF;
  color: #0F172A;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans SC",
               "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
}
.kg-shell.is-fullscreen {
  position: fixed !important;
  inset: 12px !important;
  width: auto !important;
  height: auto !important;
  z-index: 999999 !important;
  border-radius: 14px;
  box-shadow: 0 24px 60px rgba(15, 23, 42, 0.35);
}
.kg-shell:fullscreen {
  width: 100vw !important;
  height: 100vh !important;
  border-radius: 0;
  border: none;
}
.kg-shell.projector {
  font-size: 15px;
}
.kg-bar {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 11px;
  background: #FCFCFD;
  border-bottom: 1px solid #E2E8F0;
}
.kg-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.kg-badge {
  font-size: 10.5px;
  font-weight: 700;
  color: #FFFFFF;
  background: #0F172A;
  padding: 2px 6px;
  border-radius: 5px;
  flex-shrink: 0;
}
.kg-title {
  font-size: 13px;
  font-weight: 700;
  color: #0F172A;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 340px;
}
.kg-shell.projector .kg-title {
  font-size: 15px;
}
.kg-bar-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.kg-seg {
  display: inline-flex;
  background: #F1F5F9;
  border: 1px solid #E2E8F0;
  border-radius: 7px;
  padding: 2px;
  gap: 2px;
}
.seg-btn {
  border: none;
  background: transparent;
  color: #475569;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 8px;
  border-radius: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.12s ease;
}
.seg-btn:hover { color: #0F172A; }
.seg-btn.active {
  background: #FFFFFF;
  color: #0F172A;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
.kg-tools {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.tool-btn {
  border: 1px solid #CBD5E1;
  background: #FFFFFF;
  color: #334155;
  border-radius: 6px;
  padding: 3px 8px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.12s ease;
}
.tool-btn:hover {
  border-color: #1D4ED8;
  color: #1D4ED8;
  background: #EFF6FF;
}
.tool-btn.active {
  background: #1D4ED8;
  color: #FFFFFF;
  border-color: #1D4ED8;
}
.kg-subbar {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 11px;
  background: #F8FAFC;
  border-bottom: 1px solid #E2E8F0;
}
.kg-sub-summary {
  font-size: 11.5px;
  font-weight: 600;
  color: #334155;
}
.kg-shell.projector .kg-sub-summary {
  font-size: 13px;
}
.kg-tiers {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}
.tier-btn {
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 2px 9px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.14s ease;
  font-variant-numeric: tabular-nums;
}
.tier-btn.inactive {
  opacity: 0.34;
  filter: grayscale(0.55);
}
.kg-stage {
  flex: 1 1 auto;
  min-height: 240px;
  position: relative;
  width: 100%;
  background-color: #FAFCFD;
  background-image: radial-gradient(#DCE5EC 1px, transparent 1px);
  background-size: 20px 20px;
  cursor: grab;
  user-select: none;
  overflow: hidden;
}
.kg-stage.panning { cursor: grabbing; }
.kg-stage.matrix-mode {
  background-image: none;
  background-color: #FFFFFF;
  cursor: default;
}
svg#kg-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.kg-node { cursor: pointer; }
.kg-node rect.card {
  transition: stroke-width 0.12s ease, filter 0.12s ease;
}
.kg-node:hover rect.card {
  filter: drop-shadow(0 3px 8px rgba(15, 23, 42, 0.16));
}
.kg-edge { cursor: pointer; }
.kg-edge path.hit {
  fill: none;
  stroke: transparent;
  stroke-width: 14px;
}
.edge-halo {
  paint-order: stroke;
  stroke: #FFFFFF;
  stroke-width: 4px;
  stroke-linejoin: round;
  pointer-events: none;
}
.dimmed { opacity: 0.15; }
.kg-tooltip {
  position: absolute;
  pointer-events: none;
  z-index: 40;
  background: rgba(15, 23, 42, 0.94);
  color: #F8FAFC;
  padding: 7px 10px;
  border-radius: 7px;
  font-size: 11.5px;
  line-height: 1.45;
  max-width: 300px;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.22);
}
.kg-tooltip .tt-head {
  font-weight: 700;
  margin-bottom: 2px;
  color: #FFFFFF;
  word-break: break-word;
}
.kg-tooltip .tt-sub {
  color: #CBD5E1;
  font-size: 11px;
}
.kg-footer {
  flex: 0 0 auto;
  min-height: 36px;
  max-height: 108px;
  overflow-y: auto;
  padding: 6px 11px;
  background: #F8FAFC;
  border-top: 1px solid #E2E8F0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
}
.kg-hint {
  font-size: 11px;
  color: #475569;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.legend-row {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 11px;
  color: #475569;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.line-swatch {
  width: 16px;
  height: 0;
  display: inline-block;
}
.inspector-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.inspector-title {
  font-size: 12px;
  font-weight: 700;
  color: #0F172A;
  word-break: break-word;
}
.type-pill {
  display: inline-block;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 700;
  color: #FFFFFF;
  margin-right: 6px;
}
.ev-pill {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 700;
  background: #EFF6FF;
  color: #1D4ED8;
  border: 1px solid #BFDBFE;
  margin-left: 6px;
}
.rel-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.rel-chip {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 6px;
  background: #FFFFFF;
  border: 1px solid #DCE5EC;
  color: #334155;
}
"""

_GRAPH_CORE_JS = r"""
function mountGraphCockpit(root, data, emitSelection) {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const shell = root.querySelector("#kg-shell");
  const titleEl = root.querySelector("#kg-title");
  const countEl = root.querySelector("#kg-count");
  const layoutSeg = root.querySelector("#kg-layout-seg");
  const toolsEl = root.querySelector("#kg-tools");
  const tiersEl = root.querySelector("#kg-tiers");
  const stage = root.querySelector("#kg-stage");
  const svg = root.querySelector("#kg-svg");
  const defs = root.querySelector("#kg-defs");
  const viewport = root.querySelector("#kg-viewport");
  const backdropLayer = root.querySelector("#kg-backdrop");
  const edgeLayer = root.querySelector("#kg-edges");
  const nodeLayer = root.querySelector("#kg-nodes");
  const footer = root.querySelector("#kg-footer");
  const tooltip = root.querySelector("#kg-tooltip");

  if (!shell || !svg) return () => {};

  const projector = Boolean(data.projector_mode);
  shell.classList.toggle("projector", projector);
  const baseHeight = Number(data.height || 540);
  shell.style.setProperty("--kg-height", `${baseHeight}px`);
  titleEl.textContent = data.title || "Neo4j 交互知识图谱";

  const nodes = (data.nodes || []).map((n, idx) => ({ ...n, idx }));
  const edges = (data.edges || []).map((e, idx) => ({ ...e, idx }));
  const tierColors = data.tier_colors || {};
  const focusRef = data.focus_ref || "";
  const entityEvMap = data.entity_evidence_map || {};
  const activeTiers = new Set(Object.keys(data.tier_counts || {}));
  let selectedKey = data.selected_ref || null;
  let selectedEdgeIdx = null;
  if (data.selected_edge_key) {
    const found = edges.find(
      e => `${e.from}|${e.type}|${e.to}` === data.selected_edge_key
    );
    if (found) {
      selectedEdgeIdx = found.idx;
      selectedKey = null;
    }
  }
  let hoveredKey = null;
  let showAllEdgeLabels = edges.length <= 12;
  let currentLayout = data.default_layout || "force";
  let isFallbackFullscreen = false;

  const byKey = Object.fromEntries(nodes.map(n => [n.key, n]));

  function el(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      node.setAttribute(k, String(v));
    }
    return node;
  }

  function clearEl(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function stageSize() {
    const rect = stage.getBoundingClientRect();
    return {
      w: Math.max(300, rect.width || stage.clientWidth || 640),
      h: Math.max(240, rect.height || stage.clientHeight || 360),
    };
  }

  // Node pill dimensions (CJK-aware width so Chinese/Unicode labels never overflow cards).
  const fontScale = projector ? 1.15 : 1.0;
  function visualUnits(str) {
    let units = 0;
    for (const ch of String(str || "")) {
      units += ch.charCodeAt(0) > 127 ? 1.65 : 0.98;
    }
    return units;
  }
  nodes.forEach(n => {
    const units = visualUnits(n.short || n.ref);
    n.w = Math.min(256, Math.max(96, Math.round((44 + units * 7.2) * fontScale)));
    n.h = Math.round(32 * fontScale);
  });

  // Determine available layout modes.
  const hasImports = edges.some(e => e.type === "Imports");
  const layoutChoices = [];
  if (hasImports) layoutChoices.push(["ast_flow", "三栏流图"]);
  layoutChoices.push(["swimlane", "语义泳道"]);
  layoutChoices.push(["force", "防碰撞力图"]);
  if (edges.length > 0) layoutChoices.push(["matrix", "邻接矩阵"]);
  if (!layoutChoices.some(([id]) => id === currentLayout)) {
    currentLayout = layoutChoices[0][0];
  }

  function emit(payload) {
    emitSelection({ ...payload, layout: currentLayout });
  }

  function evNumsForNode(ref) {
    if (!ref) return [];
    const direct = entityEvMap[ref];
    if (Array.isArray(direct) && direct.length) return direct;
    if (ref.startsWith("Commit:")) {
      const sha = ref.slice(7);
      for (const k of [`Commit:${sha.slice(0, 12)}`, `Commit:${sha.slice(0, 8)}`]) {
        if (Array.isArray(entityEvMap[k]) && entityEvMap[k].length) return entityEvMap[k];
      }
    }
    return [];
  }

  function evNumsForEdge(edge) {
    const out = [];
    const add = list => {
      for (const n of list || []) {
        if (!out.includes(n)) out.push(n);
      }
    };
    if (Array.isArray(edge.evidence_nums) && edge.evidence_nums.length) {
      add(edge.evidence_nums);
    }
    add(evNumsForNode(edge.from));
    add(evNumsForNode(edge.to));
    return out.slice(0, 8);
  }

  function resolveCollisions(nodeList, passes) {
    const padX = 16;
    const padY = 14;
    for (let pass = 0; pass < passes; pass++) {
      let moved = false;
      for (let i = 0; i < nodeList.length; i++) {
        for (let j = i + 1; j < nodeList.length; j++) {
          const a = nodeList[i], b = nodeList[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const minX = (a.w + b.w) / 2 + padX;
          const minY = (a.h + b.h) / 2 + padY;
          const ox = minX - Math.abs(dx);
          const oy = minY - Math.abs(dy);
          if (ox > 0 && oy > 0) {
            moved = true;
            if (oy < ox) {
              const shift = (oy / 2 + 1) * (dy >= 0 ? 1 : -1);
              a.y -= shift;
              b.y += shift;
            } else {
              const shift = (ox / 2 + 1) * (dx >= 0 ? 1 : -1);
              a.x -= shift;
              b.x += shift;
            }
          }
        }
      }
      if (!moved) break;
    }
  }

  // Backdrop decorative elements (column headers / group frames) built per layout.
  let backdropMeta = [];

  function computeLayout(mode) {
    backdropMeta = [];
    const sz = stageSize();
    const W = sz.w, H = sz.h;

    if (mode === "ast_flow") {
      // Find focal file node.
      let center = byKey[focusRef];
      if (!center || center.type !== "File") {
        const importDeg = {};
        edges.filter(e => e.type === "Imports").forEach(e => {
          importDeg[e.from] = (importDeg[e.from] || 0) + 1;
          importDeg[e.to] = (importDeg[e.to] || 0) + 1;
        });
        const fileNodes = nodes.filter(n => n.type === "File");
        fileNodes.sort((a, b) => (importDeg[b.key] || 0) - (importDeg[a.key] || 0));
        center = fileNodes[0] || nodes[0];
      }
      if (!center) return;

      const importers = [];
      const imports = [];
      const placed = new Set([center.key]);
      edges.filter(e => e.type === "Imports").forEach(e => {
        if (e.to === center.key && byKey[e.from] && !placed.has(e.from)) {
          importers.push(byKey[e.from]);
          placed.add(e.from);
        } else if (e.from === center.key && byKey[e.to] && !placed.has(e.to)) {
          imports.push(byKey[e.to]);
          placed.add(e.to);
        }
      });

      const isTestFile = n => /(^|\/)tests?\//i.test(n.title || n.key) || /test_/i.test(n.short);
      const byTitle = (a, b) => a.title.localeCompare(b.title);
      const srcImporters = importers.filter(n => !isTestFile(n)).sort(byTitle);
      const testImporters = importers.filter(n => isTestFile(n)).sort(byTitle);
      imports.sort(byTitle);

      const maxLeftW = Math.max(200, ...importers.map(n => n.w));
      const maxRightW = Math.max(200, ...imports.map(n => n.w));
      const midBoxW = Math.max(Math.round(216 * fontScale), center.w + 26);
      const leftBoxW = Math.max(Math.round(220 * fontScale), maxLeftW + 26);
      const rightBoxW = Math.max(Math.round(220 * fontScale), maxRightW + 26);
      const colGap = Math.round(92 * fontScale);
      const midX = 0;
      const leftX = -(midBoxW / 2 + colGap + leftBoxW / 2);
      const rightX = midBoxW / 2 + colGap + rightBoxW / 2;
      const rowStep = Math.round(48 * fontScale);

      // Build left column with source/test separation.
      let cursorY = 0;
      const leftBoxes = [];
      if (srcImporters.length) {
        const startY = cursorY;
        srcImporters.forEach((n, i) => {
          n.x = leftX;
          n.y = startY + i * rowStep;
        });
        const endY = startY + (srcImporters.length - 1) * rowStep;
        leftBoxes.push({
          label: `导入方 · 源码模块 (${srcImporters.length})`,
          x: leftX, y0: startY, y1: endY, w: leftBoxW, color: "#175CD3", fill: "#EFF6FF",
        });
        cursorY = endY + rowStep + 26;
      }
      if (testImporters.length) {
        const startY = cursorY;
        testImporters.forEach((n, i) => {
          n.x = leftX;
          n.y = startY + i * rowStep;
        });
        const endY = startY + (testImporters.length - 1) * rowStep;
        leftBoxes.push({
          label: `导入方 · 测试模块 (${testImporters.length})`,
          x: leftX, y0: startY, y1: endY, w: leftBoxW, color: "#475569", fill: "#F1F5F9",
        });
        cursorY = endY + rowStep;
      }
      const leftHeight = Math.max(rowStep, cursorY - rowStep);
      const leftShift = -leftHeight / 2;
      [...srcImporters, ...testImporters].forEach(n => { n.y += leftShift; });
      leftBoxes.forEach(b => { b.y0 += leftShift; b.y1 += leftShift; backdropMeta.push(b); });

      center.x = midX;
      center.y = 0;
      backdropMeta.push({
        label: "焦点文件", x: midX, y0: -18, y1: 18, w: midBoxW, color: "#0F172A", fill: "#F8FAFC",
      });

      if (imports.length) {
        const rHeight = (imports.length - 1) * rowStep;
        imports.forEach((n, i) => {
          n.x = rightX;
          n.y = i * rowStep - rHeight / 2;
        });
        backdropMeta.push({
          label: `被导入模块 (${imports.length})`,
          x: rightX,
          y0: -rHeight / 2,
          y1: rHeight / 2,
          w: rightBoxW,
          color: "#6941C6",
          fill: "#F5F3FF",
        });
      }

      // Remaining non-import nodes structured cleanly to avoid spaghetti crossings:
      // 1) AST-defined Functions in a neat pill strip below focus file.
      // 2) Evolution PR -> Commit pairs aligned horizontally in balanced side-by-side columns.
      const others = nodes.filter(n => !placed.has(n.key));
      if (others.length) {
        let bandTop = Math.max(
          52,
          ...nodes.filter(n => placed.has(n.key)).map(n => n.y + n.h / 2)
        ) + 74;

        const fnNodes = others.filter(n => n.type === "Function")
          .sort((a, b) => a.short.localeCompare(b.short));
        if (fnNodes.length) {
          const fnCols = Math.min(4, fnNodes.length);
          const maxFnW = Math.max(...fnNodes.map(n => n.w), 140);
          const fnStepX = Math.max(Math.round(215 * fontScale), maxFnW + 26);
          fnNodes.forEach((n, idx) => {
            const col = idx % fnCols;
            const row = Math.floor(idx / fnCols);
            n.x = (col - (fnCols - 1) / 2) * fnStepX;
            n.y = bandTop + row * rowStep;
            placed.add(n.key);
          });
          const fnRows = Math.ceil(fnNodes.length / fnCols);
          const fnEndY = bandTop + (fnRows - 1) * rowStep;
          backdropMeta.push({
            label: `AST 静态定义函数 (${fnNodes.length})`,
            x: 0,
            y0: bandTop,
            y1: fnEndY,
            w: Math.max(340, fnCols * fnStepX + 40),
            color: "#57753B",
            fill: "#F4F9F0",
          });
          bandTop = fnEndY + rowStep + 48;
        }

        const rem = nodes.filter(n => !placed.has(n.key));
        if (rem.length) {
          // Pair each PullRequest with its connected Commit(s) so PR -> Commit arrows stay short.
          const prToCommit = new Map();
          const usedCommits = new Set();
          edges.forEach(e => {
            const a = byKey[e.from], b = byKey[e.to];
            if (!a || !b || placed.has(a.key) || placed.has(b.key)) return;
            if (a.type === "PullRequest" && b.type === "Commit" && !prToCommit.has(a.key)) {
              prToCommit.set(a.key, b);
              usedCommits.add(b.key);
            }
          });
          const prNodes = rem.filter(n => n.type === "PullRequest")
            .sort((a, b) => b.short.localeCompare(a.short));
          const pairedRows = [];
          prNodes.forEach(pr => {
            const cm = prToCommit.get(pr.key);
            if (cm) {
              pairedRows.push([pr, cm]);
              placed.add(pr.key);
              placed.add(cm.key);
            }
          });
          const leftovers = rem.filter(n => !placed.has(n.key))
            .sort((a, b) => a.type.localeCompare(b.type) || b.degree - a.degree);

          const startBandY = bandTop;
          let maxBandY = bandTop;
          let maxBandX = 360;

          if (pairedRows.length) {
            const pairCols = pairedRows.length >= 4 ? 2 : 1;
            const pairGapX = Math.round(165 * fontScale);
            const blockStepX = Math.round(420 * fontScale);
            pairedRows.forEach(([pr, cm], idx) => {
              const bCol = idx % pairCols;
              const bRow = Math.floor(idx / pairCols);
              const bx = (bCol - (pairCols - 1) / 2) * blockStepX;
              const by = bandTop + bRow * rowStep;
              pr.x = bx - pairGapX / 2;
              pr.y = by;
              cm.x = bx + pairGapX / 2;
              cm.y = by;
              maxBandY = Math.max(maxBandY, by);
              maxBandX = Math.max(maxBandX, Math.abs(cm.x) + cm.w / 2 + 24);
            });
            bandTop = maxBandY + rowStep + 14;
          }

          if (leftovers.length) {
            const lCols = Math.min(3, leftovers.length);
            const maxLW = Math.max(...leftovers.map(n => n.w), 160);
            const lStepX = Math.max(Math.round(255 * fontScale), maxLW + 24);
            leftovers.forEach((n, idx) => {
              const col = idx % lCols;
              const row = Math.floor(idx / lCols);
              n.x = (col - (lCols - 1) / 2) * lStepX;
              n.y = bandTop + row * rowStep;
              maxBandY = Math.max(maxBandY, n.y);
              maxBandX = Math.max(maxBandX, Math.abs(n.x) + n.w / 2 + 24);
            });
          }

          backdropMeta.push({
            label: `关联演化记录 (${rem.length})`,
            x: 0,
            y0: startBandY,
            y1: maxBandY,
            w: Math.max(460, maxBandX * 2),
            color: "#087A6B",
            fill: "#F0FDF9",
          });
        }
      }
      return;
    }

    if (mode === "swimlane") {
      const stageMap = {
        Developer: [0, "开发者 / 决策"],
        Decision: [0, "开发者 / 决策"],
        Issue: [1, "Issue"],
        PullRequest: [2, "PR"],
        Commit: [3, "提交"],
        File: [4, "文件 / 函数"],
        Function: [4, "文件 / 函数"],
        Release: [5, "版本 / 项目"],
        Project: [5, "版本 / 项目"],
      };
      const buckets = new Map();
      nodes.forEach(n => {
        const [idx, title] = stageMap[n.type] || [3, "其他实体"];
        if (!buckets.has(idx)) buckets.set(idx, { idx, title, items: [] });
        buckets.get(idx).items.push(n);
      });
      const orderedCols = [...buckets.values()].sort((a, b) => a.idx - b.idx);
      const rowSpacing = Math.round(48 * fontScale);
      const laneGap = Math.round(86 * fontScale);

      // Wrap dense lanes (> 8 items) into balanced multi-sub-column grids so large hubs
      // never collapse into an unreadable tall sliver.
      const laneSpecs = orderedCols.map(col => {
        col.items.sort((a, b) => {
          const aFocus = a.key === focusRef ? 1 : 0;
          const bFocus = b.key === focusRef ? 1 : 0;
          if (aFocus !== bFocus) return bFocus - aFocus;
          return (b.degree - a.degree) || a.short.localeCompare(b.short);
        });
        const count = col.items.length;
        const maxPerCol = count <= 8
          ? count
          : Math.max(6, Math.min(9, Math.ceil(Math.sqrt(count * 1.35))));
        const subCols = Math.max(1, Math.ceil(count / maxPerCol));
        const maxNodeW = Math.max(...col.items.map(n => n.w), 130);
        const subStepX = Math.round(maxNodeW + 24);
        const boxW = Math.max(Math.round(210 * fontScale), subCols * subStepX + 24);
        const rowsInLane = Math.ceil(count / subCols);
        return { col, subCols, maxPerCol, subStepX, boxW, rowsInLane };
      });

      const totalW = laneSpecs.reduce((s, sp) => s + sp.boxW, 0) +
        Math.max(0, laneSpecs.length - 1) * laneGap;
      let cursorX = -totalW / 2;

      laneSpecs.forEach((sp, ci) => {
        const centerX = cursorX + sp.boxW / 2;
        const totalH = (sp.rowsInLane - 1) * rowSpacing;
        sp.col.items.forEach((n, idx) => {
          const sc = Math.floor(idx / sp.rowsInLane);
          const sr = idx % sp.rowsInLane;
          n.x = centerX + (sc - (sp.subCols - 1) / 2) * sp.subStepX;
          n.y = sr * rowSpacing - totalH / 2;
        });
        backdropMeta.push({
          label: `${sp.col.title} (${sp.col.items.length})`,
          x: centerX,
          y0: -totalH / 2,
          y1: totalH / 2,
          w: sp.boxW,
          color: "#334155",
          fill: ci % 2 === 0 ? "#F8FAFC" : "#F1F5F9",
        });
        cursorX += sp.boxW + laneGap;
      });
      return;
    }

    // Force-directed with pairwise audit preservation + AABB collision avoidance.
    const adj = Object.fromEntries(nodes.map(n => [n.key, []]));
    for (const e of edges) {
      if (adj[e.from] && adj[e.to]) {
        adj[e.from].push(e.to);
        adj[e.to].push(e.from);
      }
    }
    const visited = new Set();
    const components = [];
    for (const n of nodes) {
      if (visited.has(n.key)) continue;
      const comp = [];
      const queue = [n.key];
      visited.add(n.key);
      while (queue.length) {
        const cur = queue.shift();
        comp.push(byKey[cur]);
        for (const nxt of adj[cur] || []) {
          if (!visited.has(nxt)) { visited.add(nxt); queue.push(nxt); }
        }
      }
      components.push(comp);
    }
    components.sort((a, b) => b.length - a.length);

    const compCount = components.length;
    const cols = compCount <= 1 ? 1 : (compCount <= 6 ? 2 : 3);
    const rows = Math.max(1, Math.ceil(compCount / cols));
    const cellW = Math.max(460, W / cols);
    const cellH = Math.max(150, H / rows);

    components.forEach((comp, ci) => {
      const cx = compCount === 1 ? W * 0.5 : (ci % cols + 0.5) * cellW;
      const cy = compCount === 1 ? H * 0.5 : (Math.floor(ci / cols) + 0.5) * cellH;
      const hubIdx = comp.findIndex(n =>
        (focusRef && (n.key === focusRef || n.ref === focusRef)) ||
        n.type === "Project" || n.type === "Release"
      );
      const rootNode = comp[hubIdx >= 0 ? hubIdx : 0];
      comp.forEach((n, i) => {
        n.cx = cx;
        n.cy = cy;
        if (comp.length === 2) {
          const peer = comp[1 - i];
          const hasOut = edges.some(e => e.from === n.key && e.to === peer.key);
          const peerOut = edges.some(e => e.from === peer.key && e.to === n.key);
          const dir = hasOut !== peerOut ? (hasOut ? -1 : 1) : (i === 0 ? -1 : 1);
          n.x = cx + dir * 145;
          n.y = cy;
        } else if (n === rootNode && comp.length > 2) {
          n.x = cx;
          n.y = cy;
        } else {
          const ring = n.degree >= 3 ? 0.30 : 0.46;
          const rx = compCount === 1 ? Math.min(W, H) * ring * 1.24 : cellW * 0.36;
          const ry = compCount === 1 ? Math.min(W, H) * ring * 0.96 : cellH * 0.36;
          const angle = (2 * Math.PI * i) / Math.max(1, comp.length) - Math.PI / 2;
          n.x = cx + Math.cos(angle) * rx;
          n.y = cy + Math.sin(angle) * ry;
        }
        n.vx = 0;
        n.vy = 0;
      });
    });

    const count = nodes.length;
    const isPairedOnly = compCount > 1 && components.every(c => c.length <= 2);
    const linkDist = compCount > 1 ? 186 : (count > 22 ? 156 : count > 10 ? 170 : 185);
    const ticks = count > 1 && !isPairedOnly ? 150 : 0;
    for (let t = 0; t < ticks; t++) {
      const alpha = 1 - t / ticks;
      for (let i = 0; i < count; i++) {
        for (let j = i + 1; j < count; j++) {
          const a = nodes[i], b = nodes[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const dist2 = dx * dx + dy * dy + 0.01;
          const dist = Math.sqrt(dist2);
          const minSep = (a.w + b.w) * 0.62;
          const rep = (dist < minSep ? 19000 : 6800) / dist2;
          const fx = (dx / dist) * rep;
          const fy = (dy / dist) * rep;
          a.vx -= fx; a.vy -= fy;
          b.vx += fx; b.vy += fy;
        }
      }
      for (const e of edges) {
        const a = byKey[e.from], b = byKey[e.to];
        if (!a || !b || a === b) continue;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.sqrt(dx * dx + dy * dy) || 1;
        const force = (dist - linkDist) * 0.036;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        a.vx += fx; a.vy += fy;
        b.vx -= fx; b.vy -= fy;
      }
      for (const n of nodes) {
        n.vx += ((n.cx ?? W * 0.5) - n.x) * 0.018;
        n.vy += ((n.cy ?? H * 0.5) - n.y) * 0.022;
        n.vx *= 0.72;
        n.vy *= 0.72;
        const step = Math.max(0.25, alpha);
        n.x += Math.max(-24, Math.min(24, n.vx * step));
        n.y += Math.max(-24, Math.min(24, n.vy * step));
      }
      if (t % 15 === 0) resolveCollisions(nodes, 3);
    }
    if (!isPairedOnly && count > 1) {
      resolveCollisions(nodes, 40);
    }
  }

  // Arrowheads.
  clearEl(defs);
  const colorToMarker = {};
  const usedColors = [...new Set(edges.map(e => e.color || "#475569"))];
  usedColors.forEach((col, i) => {
    const id = "arrow-" + i;
    colorToMarker[col] = id;
    const marker = el("marker", {
      id, viewBox: "0 -5 10 10", refX: 9, refY: 0,
      markerWidth: 6.5, markerHeight: 6.5, orient: "auto",
    });
    marker.appendChild(el("path", { d: "M0,-4.2L9.2,0L0,4.2Z", fill: col }));
    defs.appendChild(marker);
  });

  // Pan/zoom transform state (persisted across Streamlit selection reruns for same graph/layout).
  let tx = 0, ty = 0, scale = 1;
  const viewKey = () => `${nodes.map(n => n.key).join(",")}|${currentLayout}|${baseHeight}`;
  function applyTransform() {
    viewport.setAttribute(
      "transform",
      `translate(${tx.toFixed(1)},${ty.toFixed(1)}) scale(${scale.toFixed(3)})`
    );
    try {
      root.__kgViewState = { key: viewKey(), tx, ty, scale };
    } catch (_err) {}
  }

  function showTip(ev, head, sub) {
    const rect = stage.getBoundingClientRect();
    tooltip.textContent = "";
    const h = document.createElement("div");
    h.className = "tt-head";
    h.textContent = head;
    const s = document.createElement("div");
    s.className = "tt-sub";
    s.textContent = sub;
    tooltip.appendChild(h);
    tooltip.appendChild(s);
    tooltip.hidden = false;
    const left = Math.min(rect.width - 240, Math.max(8, ev.clientX - rect.left + 12));
    const top = Math.min(rect.height - 64, Math.max(8, ev.clientY - rect.top - 10));
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
  }
  function hideTip() { tooltip.hidden = true; }

  let edgeEls = [];
  let nodeEls = [];

  function borderPoint(node, ux, uy, extraPad) {
    const hw = node.w / 2 + extraPad;
    const hh = node.h / 2 + extraPad;
    const tx = Math.abs(ux) > 1e-4 ? hw / Math.abs(ux) : Infinity;
    const ty = Math.abs(uy) > 1e-4 ? hh / Math.abs(uy) : Infinity;
    const t = Math.min(tx, ty);
    return { x: node.x + ux * t, y: node.y + uy * t };
  }

  function edgeGeometry(a, b, e) {
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 1;
    const ux = dx / dist, uy = dy / dist;
    const total = e.curve_total || 1;
    const slot = e.curve_slot || 0;

    // Smooth horizontal cubic Bezier flow for single cross-column edges in ast_flow / swimlane.
    const isFlowLayout = currentLayout === "ast_flow" || currentLayout === "swimlane";
    if (isFlowLayout && total === 1 && Math.abs(dx) > (a.w + b.w) / 2 + 16) {
      const signX = dx >= 0 ? 1 : -1;
      const sx = a.x + signX * (a.w / 2 + 2);
      const sy = a.y;
      const ex = b.x - signX * (b.w / 2 + 5);
      const ey = b.y;
      const cOff = Math.max(36, Math.abs(ex - sx) * 0.44);
      const c1x = sx + signX * cOff;
      const c2x = ex - signX * cOff;
      const lx = 0.125 * sx + 0.375 * c1x + 0.375 * c2x + 0.125 * ex;
      const ly = 0.5 * (sy + ey);
      const d = `M${sx.toFixed(1)},${sy.toFixed(1)} `
        + `C${c1x.toFixed(1)},${sy.toFixed(1)} ${c2x.toFixed(1)},${ey.toFixed(1)} `
        + `${ex.toFixed(1)},${ey.toFixed(1)}`;
      return { d, lx, ly };
    }

    // Exact ray-AABB border intersection guarantees arrowheads never hide behind cards.
    const pStart = borderPoint(a, ux, uy, 2);
    const pEnd = borderPoint(b, -ux, -uy, 5);
    const sx = pStart.x, sy = pStart.y;
    const ex = pEnd.x, ey = pEnd.y;
    let bend = 0;
    if (total > 1) {
      const offset = slot - (total - 1) / 2;
      const sign = e.from < e.to ? 1 : -1;
      bend = offset * 52 * sign;
    } else if (currentLayout === "swimlane" && Math.abs(a.x - b.x) < 10) {
      bend = 38;
    }
    const mx = (sx + ex) / 2 - uy * bend;
    const my = (sy + ey) / 2 + ux * bend;
    const lx = 0.25 * sx + 0.5 * mx + 0.25 * ex;
    const ly = 0.25 * sy + 0.5 * my + 0.25 * ey;
    const d = `M${sx.toFixed(1)},${sy.toFixed(1)} `
      + `Q${mx.toFixed(1)},${my.toFixed(1)} ${ex.toFixed(1)},${ey.toFixed(1)}`;
    return { d, lx, ly };
  }

  function renderMatrix() {
    clearEl(backdropLayer);
    clearEl(edgeLayer);
    clearEl(nodeLayer);
    stage.classList.add("matrix-mode");

    const visibleEdges = edges.filter(e => activeTiers.has(e.trust_tier));
    const rowKeys = [...new Set(visibleEdges.map(e => e.from))];
    const colKeys = [...new Set(visibleEdges.map(e => e.to))];
    if (!rowKeys.length || !colKeys.length) {
      const txt = el("text", { x: 40, y: 60, "font-size": 13, fill: "#64748B" });
      txt.textContent = "当前证据层级筛选下无邻接边。";
      nodeLayer.appendChild(txt);
      tx = 0; ty = 0; scale = 1; applyTransform();
      countEl.textContent = `${nodes.length} 实体 · 0/${edges.length} 关系 · 邻接矩阵`;
      return;
    }
    const maxDim = Math.max(rowKeys.length, colKeys.length);
    const cell = Math.max(22, Math.min(34, Math.floor(380 / maxDim)));
    const padL = 170;
    const padT = 128;

    const gridW = colKeys.length * cell;
    const gridH = rowKeys.length * cell;

    // Alternating row/col stripes.
    rowKeys.forEach((rk, ri) => {
      if (ri % 2 === 0) {
        backdropLayer.appendChild(el("rect", {
          x: padL, y: padT + ri * cell, width: gridW, height: cell, fill: "#F8FAFC",
        }));
      }
      const n = byKey[rk] || { short: rk, title: rk, color: "#475569" };
      const label = el("text", {
        x: padL - 8, y: padT + ri * cell + cell / 2,
        "text-anchor": "end", "dominant-baseline": "central",
        "font-size": 11 * fontScale, "font-weight": rk === selectedKey ? 700 : 500,
        fill: rk === selectedKey ? "#1D4ED8" : "#1E293B", cursor: "pointer",
      });
      label.textContent = n.short || rk;
      label.addEventListener("click", () => {
        selectedEdgeIdx = null;
        selectedKey = selectedKey === rk ? null : rk;
        emit({
          kind: "node", ref: selectedKey, evidence_numbers: evNumsForNode(selectedKey),
        });
        rebuildScene();
        renderFooter();
      });
      nodeLayer.appendChild(label);
    });

    colKeys.forEach((ck, ci) => {
      const n = byKey[ck] || { short: ck, title: ck, color: "#475569" };
      const gx = padL + ci * cell + cell / 2;
      const gy = padT - 8;
      const label = el("text", {
        x: gx, y: gy, transform: `rotate(-38 ${gx} ${gy})`,
        "text-anchor": "start", "dominant-baseline": "central",
        "font-size": 10.5 * fontScale, "font-weight": ck === selectedKey ? 700 : 500,
        fill: ck === selectedKey ? "#1D4ED8" : "#1E293B", cursor: "pointer",
      });
      label.textContent = n.short || ck;
      label.addEventListener("click", () => {
        selectedEdgeIdx = null;
        selectedKey = selectedKey === ck ? null : ck;
        emit({
          kind: "node", ref: selectedKey, evidence_numbers: evNumsForNode(selectedKey),
        });
        rebuildScene();
        renderFooter();
      });
      nodeLayer.appendChild(label);
    });

    // Cell border grid.
    for (let r = 0; r <= rowKeys.length; r++) {
      backdropLayer.appendChild(el("line", {
        x1: padL, y1: padT + r * cell, x2: padL + gridW, y2: padT + r * cell,
        stroke: "#E2E8F0", "stroke-width": 1,
      }));
    }
    for (let c = 0; c <= colKeys.length; c++) {
      backdropLayer.appendChild(el("line", {
        x1: padL + c * cell, y1: padT, x2: padL + c * cell, y2: padT + gridH,
        stroke: "#E2E8F0", "stroke-width": 1,
      }));
    }

    // Group edges by (from, to).
    const cellEdges = {};
    visibleEdges.forEach(e => {
      const k = `${e.from}||${e.to}`;
      (cellEdges[k] = cellEdges[k] || []).push(e);
    });
    const rIdx = Object.fromEntries(rowKeys.map((k, i) => [k, i]));
    const cIdx = Object.fromEntries(colKeys.map((k, i) => [k, i]));

    Object.entries(cellEdges).forEach(([pairKey, list]) => {
      const primary = list[0];
      const ri = rIdx[primary.from], ci = cIdx[primary.to];
      const x = padL + ci * cell + 3;
      const y = padT + ri * cell + 3;
      const s = cell - 6;
      const isActive = selectedEdgeIdx === primary.idx ||
        (selectedKey && (primary.from === selectedKey || primary.to === selectedKey));
      const rect = el("rect", {
        x, y, width: s, height: s, rx: 4, ry: 4,
        fill: primary.color || "#175CD3",
        "fill-opacity": (selectedKey || selectedEdgeIdx !== null) ? (isActive ? 0.95 : 0.22) : 0.88,
        stroke: list.length > 1 ? "#0F172A" : "#FFFFFF",
        "stroke-width": list.length > 1 ? 1.5 : 1,
        cursor: "pointer",
      });
      rect.addEventListener("pointerenter", ev => {
        const desc = list.map(e => `${e.cn_name} [${e.trust_tier}]`).join(" · ");
        showTip(ev, `${primary.from} → ${primary.to}`, desc);
      });
      rect.addEventListener("pointerleave", hideTip);
      rect.addEventListener("click", () => {
        selectedKey = null;
        selectedEdgeIdx = selectedEdgeIdx === primary.idx ? null : primary.idx;
        if (selectedEdgeIdx === null) {
          emit({ kind: "clear", ref: null, evidence_numbers: [] });
        } else {
          emit({
            kind: "edge",
            ref: primary.from,
            edge_key: `${primary.from}|${primary.type}|${primary.to}`,
            edge_from: primary.from,
            edge_to: primary.to,
            edge_type: primary.type,
            evidence_numbers: evNumsForEdge(primary),
          });
        }
        rebuildScene();
        renderFooter();
      });
      edgeLayer.appendChild(rect);
      if (list.length > 1) {
        const mark = el("text", {
          x: x + s / 2, y: y + s / 2, "text-anchor": "middle", "dominant-baseline": "central",
          "font-size": 9.5, "font-weight": 700, fill: "#FFFFFF", "pointer-events": "none",
        });
        mark.textContent = String(list.length);
        edgeLayer.appendChild(mark);
      }
    });

    // Fit matrix cleanly into viewport.
    const sz = stageSize();
    const totalW = padL + gridW + 70;
    const totalH = padT + gridH + 24;
    scale = Math.min(1.08, Math.max(0.35, Math.min((sz.w - 16) / totalW, (sz.h - 16) / totalH)));
    tx = Math.max(8, (sz.w - totalW * scale) / 2);
    ty = Math.max(6, (sz.h - totalH * scale) / 2);
    applyTransform();
    const relTxt = `${visibleEdges.length}/${edges.length} 关系`;
    countEl.textContent = `${nodes.length} 实体 · ${relTxt} · 邻接矩阵`;
  }

  function renderBackdrop() {
    clearEl(backdropLayer);
    backdropMeta.forEach(box => {
      const boxW = box.w || Math.round(224 * fontScale);
      const top = box.y0 - 38;
      const h = (box.y1 - box.y0) + 64;
      backdropLayer.appendChild(el("rect", {
        x: (box.x - boxW / 2).toFixed(1),
        y: top.toFixed(1),
        width: boxW.toFixed(1),
        height: h.toFixed(1),
        rx: 12, ry: 12,
        fill: box.fill || "#F8FAFC",
        "fill-opacity": 0.72,
        stroke: "#E2E8F0",
        "stroke-width": 1,
      }));
      const hdr = el("text", {
        x: box.x.toFixed(1),
        y: (top + 14).toFixed(1),
        "text-anchor": "middle",
        "font-size": Math.round(10.5 * fontScale),
        "font-weight": 700,
        fill: box.color || "#334155",
      });
      hdr.textContent = box.label;
      backdropLayer.appendChild(hdr);
    });
  }

  function buildGraphElements() {
    clearEl(edgeLayer);
    clearEl(nodeLayer);
    stage.classList.remove("matrix-mode");
    renderBackdrop();

    edgeEls = edges.map(e => {
      const g = el("g", { class: "kg-edge" });
      const hit = el("path", { class: "hit" });
      const path = el("path", {
        class: "vis",
        fill: "none",
        stroke: e.color || "#475569",
        "stroke-width": e.trust_tier === "官方API" ? 2.3 : 1.9,
        "stroke-linecap": "round",
        "marker-end": `url(#${colorToMarker[e.color || "#475569"]})`,
      });
      if (e.dash) path.setAttribute("stroke-dasharray", e.dash);
      const text = el("text", {
        class: "edge-halo",
        "font-size": Math.round(10.5 * fontScale),
        "font-weight": 700,
        fill: e.color || "#334155",
        "text-anchor": "middle",
        "dominant-baseline": "central",
      });
      text.textContent = e.cn_name || e.type;
      g.appendChild(hit);
      g.appendChild(path);
      g.appendChild(text);

      g.addEventListener("pointerenter", ev => {
        showTip(ev, `${e.cn_name} (${e.type})`, `${e.from} → ${e.to} · [${e.trust_tier}]`);
      });
      g.addEventListener("pointerleave", hideTip);
      g.addEventListener("click", ev => {
        ev.stopPropagation();
        selectedKey = null;
        selectedEdgeIdx = selectedEdgeIdx === e.idx ? null : e.idx;
        if (selectedEdgeIdx !== null) {
          emit({
            kind: "edge",
            ref: e.from,
            edge_key: `${e.from}|${e.type}|${e.to}`,
            edge_from: e.from,
            edge_to: e.to,
            edge_type: e.type,
            evidence_numbers: evNumsForEdge(e),
          });
        } else {
          emit({ kind: "clear", ref: null, evidence_numbers: [] });
        }
        redrawGraph();
        renderFooter();
      });
      edgeLayer.appendChild(g);
      return { data: e, g, hit, path, text };
    });

    nodeEls = nodes.map(n => {
      const g = el("g", { class: "kg-node" });
      const isFocus = focusRef && (n.key === focusRef || n.ref === focusRef);
      const rect = el("rect", {
        class: "card",
        x: -n.w / 2, y: -n.h / 2, width: n.w, height: n.h, rx: 9, ry: 9,
        fill: isFocus ? "#EFF6FF" : "#FFFFFF",
        stroke: n.color || "#475569",
        "stroke-width": isFocus ? 2.6 : 1.6,
      });
      const dot = el("circle", {
        cx: -n.w / 2 + 13, cy: 0, r: 5.5, fill: n.color || "#475569",
      });
      const lbl = el("text", {
        x: -n.w / 2 + 24, y: 0.5,
        "font-size": Math.round(11.5 * fontScale),
        "font-weight": 650,
        fill: "#0F172A",
        "dominant-baseline": "central",
      });
      lbl.textContent = n.short || n.ref;
      g.appendChild(rect);
      g.appendChild(dot);
      g.appendChild(lbl);

      let dragging = false, dragMoved = false, startX = 0, startY = 0;
      g.addEventListener("pointerenter", ev => {
        hoveredKey = n.key;
        const evs = evNumsForNode(n.key);
        const evHint = evs.length ? ` · 关联证据 [${evs.slice(0, 4).join("][")}]` : "";
        showTip(ev, `[${n.type_cn}] ${n.title}`, `连接 ${n.degree} 条关系${evHint}`);
        redrawGraph();
      });
      g.addEventListener("pointerleave", () => {
        hoveredKey = null;
        hideTip();
        redrawGraph();
      });
      g.addEventListener("pointerdown", ev => {
        ev.stopPropagation();
        dragging = true;
        dragMoved = false;
        startX = ev.clientX;
        startY = ev.clientY;
        if (g.setPointerCapture) g.setPointerCapture(ev.pointerId);
      });
      g.addEventListener("pointermove", ev => {
        if (!dragging) return;
        const dx = (ev.clientX - startX) / scale;
        const dy = (ev.clientY - startY) / scale;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragMoved = true;
        n.x += dx;
        n.y += dy;
        startX = ev.clientX;
        startY = ev.clientY;
        redrawGraph();
      });
      g.addEventListener("pointerup", () => {
        if (dragging && !dragMoved) {
          selectedEdgeIdx = null;
          selectedKey = selectedKey === n.key ? null : n.key;
          emit({
            kind: "node",
            ref: selectedKey,
            evidence_numbers: evNumsForNode(selectedKey),
          });
          redrawGraph();
          renderFooter();
        }
        dragging = false;
      });
      nodeLayer.appendChild(g);
      return { data: n, g, rect };
    });
  }

  function redrawGraph() {
    if (currentLayout === "matrix") return;
    const visibleEdges = edgeEls.filter(item => activeTiers.has(item.data.trust_tier));
    const focusNodeKey = selectedKey || hoveredKey;
    const connectedKeys = new Set();
    const selEdge = selectedEdgeIdx !== null ? edges[selectedEdgeIdx] : null;
    if (selectedKey) connectedKeys.add(selectedKey);
    if (selEdge) {
      connectedKeys.add(selEdge.from);
      connectedKeys.add(selEdge.to);
    }
    for (const item of visibleEdges) {
      const e = item.data;
      if (selectedKey && (e.from === selectedKey || e.to === selectedKey)) {
        connectedKeys.add(e.from);
        connectedKeys.add(e.to);
      }
    }

    for (const item of edgeEls) {
      const e = item.data;
      const visible = activeTiers.has(e.trust_tier);
      item.g.style.display = visible ? "" : "none";
      if (!visible) continue;
      const a = byKey[e.from], b = byKey[e.to];
      if (!a || !b) continue;
      const geom = edgeGeometry(a, b, e);
      item.path.setAttribute("d", geom.d);
      item.hit.setAttribute("d", geom.d);
      item.text.setAttribute("x", geom.lx.toFixed(1));
      item.text.setAttribute("y", geom.ly.toFixed(1));

      const isIncidentToHoverOrSelect =
        (selEdge && e.idx === selEdge.idx) ||
        (focusNodeKey && (e.from === focusNodeKey || e.to === focusNodeKey));
      const showLabel = showAllEdgeLabels || isIncidentToHoverOrSelect;
      item.text.style.display = showLabel ? "" : "none";

      const dim =
        (selectedKey && !(e.from === selectedKey || e.to === selectedKey)) ||
        (selEdge && e.idx !== selEdge.idx);
      item.g.classList.toggle("dimmed", Boolean(dim));
      item.path.setAttribute(
        "stroke-width",
        (selEdge && e.idx === selEdge.idx) ? "3.4" : (e.trust_tier === "官方API" ? "2.3" : "1.9")
      );
    }

    for (const item of nodeEls) {
      const n = item.data;
      item.g.setAttribute("transform", `translate(${n.x.toFixed(1)},${n.y.toFixed(1)})`);
      const dim = (selectedKey || selEdge) && !connectedKeys.has(n.key);
      item.g.classList.toggle("dimmed", Boolean(dim));
      const sw = n.key === selectedKey
        ? "3.1"
        : (focusRef && n.key === focusRef ? "2.6" : "1.6");
      item.rect.setAttribute("stroke-width", sw);
    }
    const modeLabel = (layoutChoices.find(([id]) => id === currentLayout) || ["", ""])[1];
    const relTxt = `${visibleEdges.length}/${edges.length} 关系`;
    countEl.textContent = `${nodes.length} 实体 · ${relTxt} · ${modeLabel}`;
  }

  function fitView() {
    if (currentLayout === "matrix") {
      renderMatrix();
      return;
    }
    if (!nodes.length) return;
    const sz = stageSize();
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const n of nodes) {
      minX = Math.min(minX, n.x - n.w / 2 - 36);
      maxX = Math.max(maxX, n.x + n.w / 2 + 36);
      minY = Math.min(minY, n.y - n.h / 2 - 44);
      maxY = Math.max(maxY, n.y + n.h / 2 + 32);
    }
    const bw = Math.max(160, maxX - minX);
    const bh = Math.max(120, maxY - minY);
    scale = Math.min(1.16, Math.max(0.26, Math.min((sz.w - 24) / bw, (sz.h - 24) / bh)));
    tx = sz.w / 2 - ((minX + maxX) / 2) * scale;
    ty = sz.h / 2 - ((minY + maxY) / 2) * scale;
    applyTransform();
  }

  function rebuildScene(preserveView = false) {
    if (currentLayout === "matrix") {
      renderMatrix();
    } else {
      computeLayout(currentLayout);
      buildGraphElements();
      const saved = preserveView && root.__kgViewState;
      if (saved && saved.key === viewKey()) {
        tx = saved.tx;
        ty = saved.ty;
        scale = saved.scale;
        applyTransform();
      } else {
        fitView();
      }
      redrawGraph();
    }
  }

  function renderFooter() {
    footer.textContent = "";
    const selEdge = selectedEdgeIdx !== null ? edges[selectedEdgeIdx] : null;
    if (selEdge) {
      const head = document.createElement("div");
      head.className = "inspector-head";
      const titleWrap = document.createElement("div");
      titleWrap.className = "inspector-title";
      const pill = document.createElement("span");
      pill.className = "type-pill";
      pill.style.background = selEdge.color || "#175CD3";
      pill.textContent = selEdge.trust_tier;
      titleWrap.appendChild(pill);
      const edgeTitle = `${selEdge.from} → ${selEdge.cn_name} (${selEdge.type}) → ${selEdge.to}`;
      titleWrap.appendChild(document.createTextNode(edgeTitle));
      const evNums = evNumsForEdge(selEdge);
      if (evNums.length) {
        const ep = document.createElement("span");
        ep.className = "ev-pill";
        ep.textContent = `关联证据 [${evNums.slice(0, 4).join("][")}]`;
        titleWrap.appendChild(ep);
      }
      const clearBtn = document.createElement("button");
      clearBtn.className = "tool-btn";
      clearBtn.textContent = "清除聚焦";
      clearBtn.addEventListener("click", () => {
        selectedEdgeIdx = null;
        emit({ kind: "clear", ref: null, evidence_numbers: [] });
        redrawGraph();
        if (currentLayout === "matrix") renderMatrix();
        renderFooter();
      });
      head.appendChild(titleWrap);
      head.appendChild(clearBtn);
      footer.appendChild(head);
      return;
    }

    if (!selectedKey || !byKey[selectedKey]) {
      const hint = document.createElement("div");
      hint.className = "kg-hint";
      const left = document.createElement("span");
      left.textContent = "点击节点或边同步右侧原文抽屉 · 滚轮缩放 · 右上角切换视图或全屏放大";
      const legend = document.createElement("div");
      legend.className = "legend-row";
      [
        ["官方API", "#175CD3", "solid"],
        ["Git实证", "#087A6B", "solid"],
        ["AST静态", "#6941C6", "solid"],
        ["文本声称", "#D97706", "dashed"],
        ["LLM抽取", "#64748B", "dotted"],
      ].forEach(([name, col, style]) => {
        const item = document.createElement("span");
        item.className = "legend-item";
        const sw = document.createElement("span");
        sw.className = "line-swatch";
        sw.style.borderTop = `2.2px ${style} ${col}`;
        item.appendChild(sw);
        item.appendChild(document.createTextNode(name));
        legend.appendChild(item);
      });
      hint.appendChild(left);
      hint.appendChild(legend);
      footer.appendChild(hint);
      return;
    }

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
    const evNums = evNumsForNode(node.key);
    if (evNums.length) {
      const ep = document.createElement("span");
      ep.className = "ev-pill";
      ep.textContent = `关联证据 [${evNums.slice(0, 5).join("][")}]`;
      titleWrap.appendChild(ep);
    }
    const clearBtn = document.createElement("button");
    clearBtn.className = "tool-btn";
    clearBtn.textContent = "清除聚焦";
    clearBtn.addEventListener("click", () => {
      selectedKey = null;
      emit({ kind: "clear", ref: null, evidence_numbers: [] });
      redrawGraph();
      if (currentLayout === "matrix") renderMatrix();
      renderFooter();
    });
    head.appendChild(titleWrap);
    head.appendChild(clearBtn);
    footer.appendChild(head);

    const chips = document.createElement("div");
    chips.className = "rel-chips";
    const incident = edges.filter(
      e => activeTiers.has(e.trust_tier) && (e.from === selectedKey || e.to === selectedKey)
    );
    incident.slice(0, 8).forEach(e => {
      const chip = document.createElement("span");
      chip.className = "rel-chip";
      const dir = e.from === selectedKey
        ? `→ ${e.cn_name} → ${e.to}`
        : `${e.from} → ${e.cn_name} →`;
      chip.textContent = `[${e.trust_tier}] ${dir}`;
      chips.appendChild(chip);
    });
    if (incident.length > 8) {
      const more = document.createElement("span");
      more.className = "rel-chip";
      more.textContent = `另有 ${incident.length - 8} 条关系…`;
      chips.appendChild(more);
    }
    footer.appendChild(chips);
  }

  // Build layout mode switcher.
  layoutSeg.textContent = "";
  const segBtns = [];
  layoutChoices.forEach(([modeId, modeLabel]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `seg-btn ${currentLayout === modeId ? "active" : ""}`;
    btn.textContent = modeLabel;
    btn.addEventListener("click", () => {
      if (currentLayout === modeId) return;
      currentLayout = modeId;
      segBtns.forEach(b => b.classList.toggle("active", b === btn));
      rebuildScene();
      renderFooter();
    });
    segBtns.push(btn);
    layoutSeg.appendChild(btn);
  });

  // Build right-side tools: edge-labels toggle, zoom, fit, fullscreen.
  toolsEl.textContent = "";
  const lblBtn = document.createElement("button");
  lblBtn.type = "button";
  lblBtn.className = `tool-btn ${showAllEdgeLabels ? "active" : ""}`;
  lblBtn.textContent = "边标签";
  lblBtn.title = "常显或按需显示全部边标签";
  lblBtn.addEventListener("click", () => {
    showAllEdgeLabels = !showAllEdgeLabels;
    lblBtn.classList.toggle("active", showAllEdgeLabels);
    redrawGraph();
  });
  toolsEl.appendChild(lblBtn);

  [
    ["+", () => { scale = Math.min(2.6, scale * 1.18); applyTransform(); }],
    ["−", () => { scale = Math.max(0.28, scale / 1.18); applyTransform(); }],
    ["适配", () => { fitView(); }],
  ].forEach(([txt, fn]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tool-btn";
    btn.textContent = txt;
    btn.addEventListener("click", fn);
    toolsEl.appendChild(btn);
  });

  const fsBtn = document.createElement("button");
  fsBtn.type = "button";
  fsBtn.className = "tool-btn";
  fsBtn.textContent = "放大";
  fsBtn.title = "全屏放大展示（Esc 退出）";

  const fsRoot = root.getRootNode ? root.getRootNode() : document;
  function isNativeFs() {
    return (
      document.fullscreenElement === shell ||
      (fsRoot && fsRoot.fullscreenElement === shell) ||
      (root.host && document.fullscreenElement === root.host)
    );
  }

  function syncFsLabel() {
    const active = Boolean(isNativeFs() || isFallbackFullscreen);
    fsBtn.textContent = active ? "还原 (Esc)" : "放大";
    fsBtn.classList.toggle("active", active);
    setTimeout(() => fitView(), 60);
  }

  function exitFallbackFs() {
    if (isFallbackFullscreen) {
      isFallbackFullscreen = false;
      shell.classList.remove("is-fullscreen");
      syncFsLabel();
    }
  }

  fsBtn.addEventListener("click", () => {
    if (isNativeFs() && document.exitFullscreen) {
      document.exitFullscreen().catch(() => {});
      return;
    }
    if (isFallbackFullscreen) {
      exitFallbackFs();
      return;
    }
    if (shell.requestFullscreen) {
      shell.requestFullscreen().then(() => syncFsLabel()).catch(() => {
        isFallbackFullscreen = true;
        shell.classList.add("is-fullscreen");
        syncFsLabel();
      });
    } else {
      isFallbackFullscreen = true;
      shell.classList.add("is-fullscreen");
      syncFsLabel();
    }
  });
  toolsEl.appendChild(fsBtn);

  // Build 5-tier filter pills.
  tiersEl.textContent = "";
  Object.entries(data.tier_counts || {}).forEach(([tier, num]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tier-btn";
    const palette = tierColors[tier] || { bg: "#E2E8F0", fg: "#334155" };
    btn.style.background = palette.bg;
    btn.style.color = palette.fg;
    btn.style.borderColor = palette.fg + "33";
    btn.textContent = `${tier} (${num})`;
    btn.addEventListener("click", () => {
      if (activeTiers.has(tier)) activeTiers.delete(tier);
      else activeTiers.add(tier);
      btn.classList.toggle("inactive", !activeTiers.has(tier));
      if (currentLayout === "matrix") renderMatrix();
      else redrawGraph();
      renderFooter();
    });
    tiersEl.appendChild(btn);
  });

  // Canvas pan & wheel zoom (supported in all layouts including adjacency matrix).
  let panning = false, panX = 0, panY = 0, panMoved = false;
  const onStageDown = ev => {
    const tgt = ev.target;
    if (currentLayout === "matrix") {
      if (tgt.tagName && ["rect", "text"].includes(tgt.tagName.toLowerCase()) &&
          tgt.getAttribute("cursor") === "pointer") {
        return;
      }
    } else if (tgt.closest && (tgt.closest(".kg-node") || tgt.closest(".kg-edge"))) {
      return;
    }
    panning = true;
    panMoved = false;
    panX = ev.clientX;
    panY = ev.clientY;
    stage.classList.add("panning");
  };
  const onWinMove = ev => {
    if (!panning) return;
    const dx = ev.clientX - panX, dy = ev.clientY - panY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) panMoved = true;
    tx += dx; ty += dy;
    panX = ev.clientX; panY = ev.clientY;
    applyTransform();
  };
  const onWinUp = () => {
    if (panning && !panMoved && (selectedKey || selectedEdgeIdx !== null)) {
      selectedKey = null;
      selectedEdgeIdx = null;
      emit({ kind: "clear", ref: null, evidence_numbers: [] });
      if (currentLayout === "matrix") renderMatrix();
      else redrawGraph();
      renderFooter();
    }
    panning = false;
    stage.classList.remove("panning");
  };
  const onWheel = ev => {
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.12 : 0.89;
    const rect = stage.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const next = Math.min(2.6, Math.max(0.28, scale * factor));
    tx = mx - (mx - tx) * (next / scale);
    ty = my - (my - ty) * (next / scale);
    scale = next;
    applyTransform();
  };
  const onKeyDown = ev => {
    if (ev.key === "Escape") exitFallbackFs();
  };
  const onFsChange = () => syncFsLabel();

  stage.addEventListener("pointerdown", onStageDown);
  stage.addEventListener("wheel", onWheel, { passive: false });
  window.addEventListener("pointermove", onWinMove);
  window.addEventListener("pointerup", onWinUp);
  document.addEventListener("keydown", onKeyDown);
  document.addEventListener("fullscreenchange", onFsChange);
  if (fsRoot && fsRoot !== document && fsRoot.addEventListener) {
    fsRoot.addEventListener("fullscreenchange", onFsChange);
  }

  rebuildScene(true);
  renderFooter();

  // Only auto-refit when container WIDTH changes (not when footer height shifts on click).
  let lastStageW = stageSize().w;
  let ro = null;
  if (typeof ResizeObserver !== "undefined") {
    ro = new ResizeObserver(() => {
      const curW = stageSize().w;
      if (Math.abs(curW - lastStageW) > 16) {
        lastStageW = curW;
        fitView();
      }
    });
    ro.observe(stage);
  }

  return () => {
    if (ro) ro.disconnect();
    stage.removeEventListener("pointerdown", onStageDown);
    stage.removeEventListener("wheel", onWheel);
    window.removeEventListener("pointermove", onWinMove);
    window.removeEventListener("pointerup", onWinUp);
    document.removeEventListener("keydown", onKeyDown);
    document.removeEventListener("fullscreenchange", onFsChange);
    if (fsRoot && fsRoot !== document && fsRoot.removeEventListener) {
      fsRoot.removeEventListener("fullscreenchange", onFsChange);
    }
  };
}
"""

_GRAPH_V2_JS = (
    _GRAPH_CORE_JS
    + r"""
export default function(component) {
  const { data, parentElement, setTriggerValue } = component;
  if (!parentElement || !data) return () => {};
  return mountGraphCockpit(parentElement, data, payload => {
    if (setTriggerValue) {
      setTriggerValue("selection", { ...payload, _ts: Date.now() });
    }
  });
}
"""
)

_GRAPH_COCKPIT_V2 = st.components.v2.component(
    "historykg_graph_cockpit_v2",
    html=_GRAPH_HTML_SHELL,
    css=_GRAPH_CSS,
    js=_GRAPH_V2_JS,
    isolate_styles=True,
)


def build_graph_payload(
    subgraph: dict,
    *,
    title: str = "Neo4j 交互知识图谱",
    height: int = 540,
    focus_ref: str | None = None,
    selected_ref: str | None = None,
    selected_edge_key: str | None = None,
    entity_evidence_map: dict[str, list[int]] | None = None,
    evidence_index: dict[str, int] | None = None,
    default_layout: str | None = None,
    projector_mode: bool = False,
) -> dict:
    """Build the JSON-serializable payload shared by v2 cockpit & standalone HTML."""
    ev_index = evidence_index or {}
    edges_payload = []
    for edge in subgraph.get("edges") or ():
        ev_nums = [
            ev_index[eid] for eid in (edge.get("evidence_ids") or ()) if eid in ev_index
        ]
        edges_payload.append({**edge, "evidence_nums": ev_nums})
    resolved_layout = default_layout or infer_default_layout(subgraph, focus_ref=focus_ref)
    return {
        "title": str(title or "Neo4j 交互知识图谱"),
        "height": int(height),
        "nodes": subgraph.get("nodes") or [],
        "edges": edges_payload,
        "tier_counts": subgraph.get("tier_counts") or {},
        "tier_colors": {k: {"bg": v[0], "fg": v[1]} for k, v in EVIDENCE_COLORS.items()},
        "focus_ref": _clean_text(focus_ref) if focus_ref else "",
        "selected_ref": _clean_text(selected_ref) if selected_ref else "",
        "selected_edge_key": _clean_text(selected_edge_key) if selected_edge_key else "",
        "entity_evidence_map": entity_evidence_map or {},
        "default_layout": resolved_layout,
        "projector_mode": bool(projector_mode),
    }


def render_graph_cockpit(
    subgraph: dict,
    *,
    key: str,
    title: str = "Neo4j 交互知识图谱",
    height: int = 540,
    focus_ref: str | None = None,
    selected_ref: str | None = None,
    selected_edge_key: str | None = None,
    entity_evidence_map: dict[str, list[int]] | None = None,
    evidence_index: dict[str, int] | None = None,
    default_layout: str | None = None,
    projector_mode: bool = False,
    on_selection_change=None,
):
    """Mount bidirectional `st.components.v2` interactive graph cockpit."""
    payload = build_graph_payload(
        subgraph,
        title=title,
        height=height,
        focus_ref=focus_ref,
        selected_ref=selected_ref,
        selected_edge_key=selected_edge_key,
        entity_evidence_map=entity_evidence_map,
        evidence_index=evidence_index,
        default_layout=default_layout,
        projector_mode=projector_mode,
    )
    return _GRAPH_COCKPIT_V2(
        data=payload,
        key=key,
        width="stretch",
        height=height + 6,
        on_selection_change=on_selection_change or (lambda: None),
    )


def render_graph_html(
    subgraph: dict,
    *,
    height: int = 490,
    title: str = "Neo4j 交互知识图谱",
    focus_ref: str | None = None,
    default_layout: str | None = None,
) -> str:
    """Return a self-contained HTML5/SVG interactive graph view safe for `st.iframe`."""
    payload = build_graph_payload(
        subgraph,
        title=title,
        height=height,
        focus_ref=focus_ref,
        default_layout=default_layout,
    )
    safe_title = escape(title)
    data_json = _safe_json(payload)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
html, body {{ width: 100%; height: 100%; margin: 0; padding: 0; overflow: hidden; }}
{_GRAPH_CSS}
</style>
</head>
<body>
{_GRAPH_HTML_SHELL}
<script id="kg-data" type="application/json">{data_json}</script>
<script>
(function() {{
{_GRAPH_CORE_JS}
  const data = JSON.parse(document.getElementById("kg-data").textContent);
  mountGraphCockpit(document, data, function() {{}});
}})();
</script>
</body>
</html>
"""
