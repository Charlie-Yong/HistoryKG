"""Offline, file-centred exploration of the verified public Flask sample."""

import tempfile
from pathlib import Path

import streamlit as st

from app.explorer import _render_subgraph_from_item
from historykg.query.agent_tools import EDGE_SOURCES, GraphToolbox, entity_ref
from historykg.query.frozen_index import freeze_index, verify_index
from tools.verify_public_demo import verified_package

HISTORY = "哪些已合并的 PR 修改过它？"
INCOMING = "哪些文件直接导入它？"
OUTGOING = "它直接导入哪些文件？"


@st.cache_resource(show_spinner="正在核对 Flask 原文并建立本地索引…")
def sample():
    # Keep the temporary SQLite file alive for the lifetime of the cached sample.
    work = tempfile.TemporaryDirectory()
    pkg, _ = verified_package(Path(work.name), "flask_extended")
    root = Path(work.name) / "flask_extended"
    url = verify_index(None, freeze_index(pkg, None), pkg["manifest"]["dataset_id"], root)
    return work, pkg, url


def imports(pkg, ref, incoming):
    """Group by file path across snapshots, keeping each source revision visible."""
    files = {e["id"]: entity_ref(e) for e in pkg["entities"] if e["type"] == "File"}
    pairs = set()
    for edge in pkg["relations"]:
        if edge["type"] == "Imports":
            left, right = files[edge["from_id"]], files[edge["to_id"]]
            if (right if incoming else left) == ref:
                pairs.add((left, right))
    return [
        {"from": left, "to": right, "type": "Imports", "trust_tier": EDGE_SOURCES["Imports"]}
        for left, right in sorted(pairs)
    ]


def proofs(pkg, edges):
    """Join only the selected graph edges to their verified source intervals."""
    nodes = {e["id"]: e for e in pkg["entities"]}
    evidence = {e["evidence_id"]: e for e in pkg["evidence"]}
    urls = {s["source_id"]: s["url"] for s in pkg["sources"]}
    wanted = {(e["from"], e["type"], e["to"]) for e in edges}
    for edge in pkg["relations"]:
        if edge["type"] not in {"Imports", "Touches"}:
            continue
        source = nodes[edge["from_id"]]
        left, right = entity_ref(source), entity_ref(nodes[edge["to_id"]])
        if (left, edge["type"], right) in wanted:
            for eid in edge["evidence_ids"]:
                proof = evidence[eid]
                sha = source["properties"].get("commit_sha")
                yield left, right, sha, {**proof, "url": urls[proof["source_id"]]}


def show_quote(proof, language):
    st.code(proof["quote"], language=language, wrap_lines=True)
    st.caption(f"[原始来源]({proof['url']}) · 字符区间 [{proof['start']}, {proof['end']})")
    st.caption(proof["source_id"])


def main():
    st.set_page_config(page_title="HistoryKG · Flask 文件考古", layout="wide")
    st.html("<style>.stMainBlockContainer {padding-top: 3rem}</style>")
    st.title("Flask 文件考古")
    st.caption("HistoryKG  /  pallets/flask　·　公开冻结样本　·　离线图谱查询　·　零模型调用")
    work, pkg, url = sample()
    paths = sorted({e["properties"]["path"] for e in pkg["entities"] if e["type"] == "File"})
    files, questions = st.columns(2)
    path = files.selectbox("选择文件", paths, index=paths.index("src/flask/testing.py"))
    question = questions.selectbox("想查什么？", [HISTORY, INCOMING, OUTGOING])
    ref = f"File:{path}"
    history = question == HISTORY
    if history:
        root = Path(work.name) / "flask_extended"
        tools = GraphToolbox(pkg, url, root, manifest=pkg["manifest"])
        item = tools.inspect_graph_entity([ref], view="aggregate")["items"][0]
        edges = [e for e in item["graph_edges"] if e["type"] in {"MergedAs", "Touches"}]
        title = "PR → 合并提交 → 被修改的文件"
    else:
        edges = imports(pkg, ref, question == INCOMING)
        title = "导入方 → 被导入的文件"
    scope = (
        "只覆盖部分合并记录，无法据此判断是否已发布。" if history else
        "跨快照按路径去重，原文标明版本。静态导入无法证明运行时调用。"
    )
    st.caption(f"样本包含 {len(paths)} 条文件路径。{scope}")
    if not edges:
        st.info("样本中未找到这类关系，不能据此断定仓库中不存在。可更换问题或文件。")
        return

    graph, sources = st.columns([1.15, 1], gap="large")
    with graph:
        _render_subgraph_from_item(
            {"graph_edges": edges}, title=title, height=425, focus_ref=ref
        )
    with sources:
        if history:
            for row in item["pull_requests"]:
                st.subheader(row["ref"])
                st.text(row["title"])
            with st.expander("GitHub 原文 · 合并状态与提交", expanded=True):
                for p in item["passages"]:
                    if "merge_commit_sha" in p.get("fields", []):
                        show_quote(p, "json")
        else:
            st.subheader(f"找到 {len(edges)} 条直接导入关系")
        for left, right, sha, proof in proofs(pkg, edges):
            if history:
                label = f"Git 变更记录 · {left.removeprefix('Commit:')[:8]}"
            else:
                label = (left if question == INCOMING else right).removeprefix("File:")
                label += f" · {sha[:8]}"
            with st.expander(label, expanded=not history):
                show_quote(proof, "json" if history else "python")


main()
