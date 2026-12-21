"""Render only facts already present in the public query response."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date as _date
from html import escape

import altair as alt

from historykg.query.retrieval import NUMBER_PATTERN, github_object_references

MODE_LABELS = {
    "kg_agent": "智能图谱查证",
    "fast": "快速单轮回答",
    "evidence_only": "只查证据（可离线）",
    "evidence": "只查证据（可离线）",
    "text_agent": "文本对照查证",
    "deep": "深度回答（旧版）",
}
TOOL_LABELS = {
    "search_graph": "搜索候选",
    "inspect_graph_entity": "沿 Neo4j 查关系",
    "read_source": "查阅原文",
    "check_git_evidence": "核验 Git 版本与补丁",
    "list_project_inventory": "盘点清单",
}
EVIDENCE_LEVELS = ("官方API", "Git实证", "AST静态", "文本声称", "LLM抽取")
EVIDENCE_COLORS = {
    "官方API": ("#E7F3FF", "#175CD3"),
    "Git实证": ("#E7F8F5", "#087A6B"),
    "AST静态": ("#F1EDFF", "#6941C6"),
    "文本声称": ("#FFF4E5", "#B54708"),
    "LLM抽取": ("#F2F4F7", "#475467"),
}
SOURCE_LEVELS = {
    "api_response": "官方API",
    "git_output": "Git实证",
    "commit_message": "Git实证",
    "code": "Git实证",
    "issue_body": "文本声称",
    "pr_body": "文本声称",
    "comment": "文本声称",
    "review": "文本声称",
    "review_comment": "文本声称",
    "release_note": "文本声称",
}
SOURCE_KIND_NAMES = {
    "api_response": "官方 API 响应",
    "git_output": "冻结 Git 输出",
    "commit_message": "提交说明",
    "code": "冻结源码",
    "issue_body": "Issue 原文",
    "pr_body": "PR 原文",
    "comment": "讨论评论",
    "review": "评审意见",
    "review_comment": "行内评审",
    "release_note": "发布说明",
}
RELATION_LEVELS = {
    "Closes": "官方API",
    "MergedAs": "官方API",
    "HasRelease": "官方API",
    "Authored": "官方API",
    "Merged": "官方API",
    "Touches": "Git实证",
    "ReachableIn": "Git实证",
    "ChangesTo": "Git实证",
    "Defines": "AST静态",
    "Imports": "AST静态",
    "ClaimsToClose": "文本声称",
    "MentionsPR": "文本声称",
    "ABOUT": "LLM抽取",
    "EVIDENCED_BY": "LLM抽取",
}
DECISION_STATUS_LABELS = {
    "accepted": ("已采纳", "#087A6B", "#E7F8F5"),
    "rejected": ("已否决", "#DC2626", "#FEF2F2"),
    "proposed": ("提议中", "#D97706", "#FFFBEB"),
    "adopted": ("已采纳", "#087A6B", "#E7F8F5"),
    "deferred": ("已延后", "#475569", "#F1F5F9"),
    "reverted": ("已回退", "#9333EA", "#FAF5FF"),
    "unknown": ("未标注", "#64748B", "#F1F5F9"),
}
GAP_REASON_NAMES = {
    "dataset_coverage": "冻结数据集采集与建图覆盖缺口",
    "explicit_reference_over_limit": "关联讨论超出本次采集上限",
    "external_project": "涉及其他项目",
    "out_of_scope": "超出本次范围",
    "issue_timeline_unread": "Issue 事件记录未完整读取",
    "release_reachability_unknown": "尚未确认提交可达的版本",
    "external_or_unresolved": "外部依赖或尚未解析的导入",
    "import_target_not_collected": "未采集的导入目标文件",
    "unresolved_subject": "主体尚未唯一确定",
    "ast_parse_failed": "历史源码未通过静态解析",
    "explicit_reference_unavailable": "本次公开清单未包含引用编号",
}

NODE_TYPES = {
    "Project": ("项目", "#32627A"),
    "Issue": ("Issue", "#8256B0"),
    "PullRequest": ("PR", "#007B70"),
    "Commit": ("提交", "#3266AB"),
    "File": ("文件", "#9C5F28"),
    "Function": ("函数", "#57753B"),
    "Release": ("版本", "#A54D67"),
    "Developer": ("开发者", "#376E87"),
    "Decision": ("决定", "#716633"),
    "SourceDocument": ("原文", "#536F78"),
}
RELATION_NAMES = {
    "HasRelease": "发布版本", "ClaimsToClose": "声明关闭", "Closes": "官方关闭",
    "MergedAs": "合并为", "Authored": "创建", "Merged": "合并", "Touches": "修改文件",
    "Defines": "定义", "ReachableIn": "可达于版本", "MentionsPR": "提到 PR",
    "ChangesTo": "演变为", "Imports": "导入", "ABOUT": "涉及", "EVIDENCED_BY": "由原文支持",
}
ROLE_NAMES = {
    "author+merger": "作者 + 合并者",
    "author": "PR 作者",
    "merger": "PR 合并者",
}

_URL_CJK_PUNCT_RE = re.compile(r"(https?://[^\s<>()]+?)([，。；：、）！？》】])")
_BLOB_PATH_RE = re.compile(r"github\.com/[^/]+/[^/]+/blob/[^/]+/([^#\s]+)")
_GRAPHQL_TYPENAME_RE = re.compile(r'"__typename"\s*:\s*"(Issue|PullRequest)"')
_GRAPHQL_NUMBER_RE = re.compile(r'"number"\s*:\s*(\d+)')
_RELEASE_TAG_QUOTE_RE = re.compile(r'"tag_name"\s*:\s*"([^"]+)"')
_DIFF_FILE_RE = re.compile(r"^diff --git a/([^\s]+)", re.M)
_BARE_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_GIT_PR_MERGE_RE = re.compile(r"官方\s+PR\s*#(\d+)\s*的合并提交[：:]\s*([0-9a-fA-F]{7,40})")
_EARLIEST_REL_RE = re.compile(r"最早正式版[：:]\s*([^\s。，,]+)")
_JSON_FIELD_RE = re.compile(r'"([A-Za-z_][A-Za-z0-9_]*)"\s*:')
_NAME_STATUS_LINE_RE = re.compile(r"^[AMDRC]\d*\t([^\r\n\t]+)")
_AST_CODE_HINT_RE = re.compile(
    r"(?:^|\n)\s*(?:from\s+[\w.]+\s+import|import\s+[\w.]+|def\s+\w+|class\s+\w+)"
)


def mode_label(mode, *, replay=False):
    if replay and mode not in MODE_LABELS:
        return "冻结结果回放"
    return MODE_LABELS.get(mode or "", "默认图谱查证")


def duration_text(value):
    if value is None:
        return "未记录"
    try:
        milliseconds = float(value)
    except (TypeError, ValueError):
        return "未记录"
    if milliseconds >= 1000:
        return f"{milliseconds / 1000:.1f} 秒"
    return f"{milliseconds:.0f} ms"


def format_claim_markdown(text):
    """Keep Python dunders visible without altering inline code or autolink targets."""
    text = _URL_CJK_PUNCT_RE.sub(r"\1 \2", str(text or ""))
    return re.sub(
        r"`[^`]*`|https?://\S+|(__[A-Za-z]\w*?__)",
        lambda m: f"`{m[1]}`" if m[1] else m[0], text,
    )


def _blob_path(url: str) -> str:
    match = _BLOB_PATH_RE.search(url or "")
    return match.group(1) if match else ""


def _file_ref_path(ref: str) -> str:
    if not isinstance(ref, str) or not ref.startswith("File:"):
        return ""
    return ref.split(":", 1)[1].split("@", 1)[0]


def _item_catalog_id(item: dict) -> str | None:
    eid = item.get("evidence_id")
    if eid:
        return str(eid)
    if item.get("passage_id") is not None:
        return f"passage-{item['passage_id']}"
    if item.get("source_id") and item.get("start") is not None and item.get("end") is not None:
        return f"{item['source_id']}:{item['start']}:{item['end']}"
    return None


def relation_evidence_levels(paths, subgraph=None, evidence=None):
    """Map relation evidence ids to the five public evidence-strength labels.

    Reads both legacy `paths` relations and `kg_agent` `graph_subgraph` edges so
    AST source citations (`Imports` / `Defines`) receive `[AST静态]` consistently.
    """
    by_evidence: dict[str, set[str]] = {}
    for path in paths or ():
        for relation in path.get("relations", []) or ():
            level = RELATION_LEVELS.get(relation.get("type"))
            if level is None:
                continue
            for evidence_id in relation.get("evidence_ids", []) or ():
                by_evidence.setdefault(evidence_id, set()).add(level)

    sg = subgraph if isinstance(subgraph, dict) else {}
    ast_source_files: set[str] = set()
    ast_any_files: set[str] = set()
    for edge in sg.get("edges") or ():
        if not isinstance(edge, dict):
            continue
        etype = edge.get("type")
        level = RELATION_LEVELS.get(etype)
        if level is None:
            raw_tier = str(edge.get("trust_tier") or "")
            level = next((lv for lv in EVIDENCE_LEVELS if raw_tier.startswith(lv)), None)
        if level is not None:
            for eid in edge.get("evidence_ids") or ():
                by_evidence.setdefault(eid, set()).add(level)
        if level == "AST静态" or etype in {"Imports", "Defines"}:
            src_path = _file_ref_path(str(edge.get("from") or ""))
            dst_path = _file_ref_path(str(edge.get("to") or ""))
            if src_path:
                ast_source_files.add(src_path)
                ast_any_files.add(src_path)
            if dst_path:
                ast_any_files.add(dst_path)

    if ast_any_files and evidence:
        for item in evidence:
            if not isinstance(item, dict):
                continue
            eid = _item_catalog_id(item)
            if not eid:
                continue
            kind = item.get("source_kind") or item.get("kind")
            path = _blob_path(item.get("url") or "")
            if not path:
                continue
            if kind == "code" or (kind is None and path.endswith(".py")):
                quote = item.get("quote") or ""
                if path in ast_source_files or (
                    path in ast_any_files and bool(_AST_CODE_HINT_RE.search(quote))
                ):
                    by_evidence.setdefault(eid, set()).add("AST静态")
    return by_evidence


def evidence_levels(item, relation_levels=None):
    cid = _item_catalog_id(item)
    rel_set = set((relation_levels or {}).get(cid, ()))
    if item.get("evidence_id") and item.get("evidence_id") != cid:
        rel_set.update((relation_levels or {}).get(item.get("evidence_id"), ()))
    levels = set(rel_set)
    role = item.get("evidence_role")
    if role in RELATION_LEVELS:
        levels.add(RELATION_LEVELS[role])
    elif role in {"official_graphql_closes", "official_api_closes", "official_pr_status",
                  "official_issue_status", "official_release"}:
        levels.add("官方API")
    elif role in {"first_parent_name_status", "other_tag_membership"}:
        levels.add("Git实证")
    elif role in {"text_claims_to_close", "release_mentions_pr"}:
        levels.add("文本声称")
    elif role == "decision_evidence":
        levels.add("LLM抽取")
    source_kind = item.get("source_kind") or item.get("kind")
    if source_kind in SOURCE_LEVELS:
        # Pure AST static citations (`Imports`/`Defines`) from frozen source files should
        # match the graph's `[AST静态]` tier unless a Git relation (e.g. `Touches`) also applies.
        if not (source_kind == "code" and "AST静态" in levels and "Git实证" not in rel_set):
            levels.add(SOURCE_LEVELS[source_kind])
    quote = item.get("quote") or ""
    url = item.get("url") or ""
    if not levels:
        if url.startswith("https://api.github.com/") or "api.github.com/graphql" in url:
            levels.add("官方API")
        elif (
            quote.startswith("diff --git ")
            or "变更文件清单（git " in quote
            or _BARE_SHA_RE.match(quote.strip())
        ):
            levels.add("Git实证")
        elif item.get("context_note") in {
            "issue_body", "pr_body", "comment", "review", "review_comment",
        }:
            levels.add("文本声称")
    return tuple(level for level in EVIDENCE_LEVELS if level in levels)


def primary_evidence_level(item, relation_levels=None) -> str:
    levels = evidence_levels(item, relation_levels)
    return levels[0] if levels else "官方API"


def evidence_badge_text(item, relation_levels=None):
    return " ".join(f"[{level}]" for level in evidence_levels(item, relation_levels))


def evidence_badge_html(item, relation_levels=None):
    badges = []
    for level in evidence_levels(item, relation_levels):
        background, color = EVIDENCE_COLORS[level]
        badges.append(
            f'<span style="display:inline-block;margin:0 6px 6px 0;padding:2px 8px;'
            f'border-radius:999px;background:{background};color:{color};font-size:12px;'
            f'font-weight:650">{escape(level)}</span>'
        )
    return "".join(badges)


def source_kind_label(item):
    kind = item.get("source_kind") or item.get("kind")
    if kind in SOURCE_KIND_NAMES:
        return SOURCE_KIND_NAMES[kind]
    url = item.get("url") or ""
    quote = (item.get("quote") or "").strip()
    if "api.github.com/graphql" in url:
        return "GraphQL API 响应"
    if url.startswith("https://api.github.com/"):
        return "官方 API 响应"
    if (
        quote.startswith("diff --git ")
        or "变更文件清单（git " in quote
        or _BARE_SHA_RE.match(quote)
        or _GIT_PR_MERGE_RE.search(quote)
    ):
        return "冻结 Git 输出"
    if _BLOB_PATH_RE.search(url):
        return "冻结源码"
    if "#issuecomment-" in url:
        return "讨论评论"
    if "#pullrequestreview-" in url or "#discussion_r" in url:
        return "评审意见"
    if re.search(r"github\.com/[^/]+/[^/]+/pull/\d+", url):
        return "PR 讨论"
    if re.search(r"github\.com/[^/]+/[^/]+/issues/\d+", url):
        return "Issue 讨论"
    if re.search(r"github\.com/[^/]+/[^/]+/commit/[0-9a-fA-F]+", url):
        return "提交记录"
    return "冻结原文"


def _parse_graphql_quote(quote: str) -> tuple[str | None, int | None, list[int]]:
    """Parse top-level GraphQL object type/number and any closing PR numbers safely."""
    text = (quote or "").strip()
    if text:
        try:
            obj = json.loads(text)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            typename = obj.get("__typename")
            top_num = obj.get("number")
            closing_prs = [
                int(node["number"])
                for node in ((obj.get("closedByPullRequestsReferences") or {}).get("nodes") or ())
                if isinstance(node, dict) and isinstance(node.get("number"), int)
            ]
            return (
                str(typename) if isinstance(typename, str) else None,
                int(top_num) if isinstance(top_num, int) else None,
                closing_prs,
            )
    # Fallback for partial/truncated GraphQL fragments.
    t_match = _GRAPHQL_TYPENAME_RE.search(text)
    typename = t_match.group(1) if t_match else None
    closing_prs = [
        int(m) for m in re.findall(r"github\.com/[^/]+/[^/]+/pull/(\d+)", text)
    ]
    nums = [int(m) for m in _GRAPHQL_NUMBER_RE.findall(text)]
    top_num = None
    if nums:
        non_pr = [n for n in nums if n not in closing_prs]
        top_num = non_pr[-1] if non_pr else nums[-1]
    return typename, top_num, closing_prs


def source_ref_label(item):
    url = item.get("url") or ""
    quote = item.get("quote") or ""
    stripped = quote.strip()
    kind = item.get("source_kind") or item.get("kind")

    if "api.github.com/graphql" in url:
        typename, top_num, closing_prs = _parse_graphql_quote(quote)
        if typename == "Issue" and top_num is not None:
            if closing_prs:
                pr_part = f"PR #{closing_prs[0]}" + (" 等" if len(closing_prs) > 1 else "")
                return f"Issue #{top_num} ← {pr_part} · GraphQL"
            return f"Issue #{top_num} · GraphQL"
        if typename == "PullRequest" and top_num is not None:
            return f"PR #{top_num} · GraphQL"
        if top_num is not None:
            return f"#{top_num} · GraphQL"
        return "GraphQL 关联查询"

    # Handle git_output BEFORE generic `/releases` URLs (membership checks use `/releases` URL).
    if (
        kind == "git_output"
        or quote.startswith("diff --git ")
        or "变更文件清单（git " in quote
        or _GIT_PR_MERGE_RE.search(quote)
        or item.get("evidence_role") == "first_parent_name_status"
    ):
        pr_m = _GIT_PR_MERGE_RE.search(quote)
        if pr_m:
            pr_num = pr_m.group(1)
            rel_m = _EARLIEST_REL_RE.search(quote)
            if rel_m:
                return f"PR #{pr_num} 正式版核验 (→ {rel_m.group(1)})"
            if "全部不包含" in quote or "不包含" in quote:
                return f"PR #{pr_num} 正式版核验 (未含)"
            return f"PR #{pr_num} · 提交 {pr_m.group(2)[:8]}"
        if item.get("evidence_role") == "first_parent_name_status":
            ns_m = _NAME_STATUS_LINE_RE.match(stripped)
            pr_ref = item.get("pr") or ""
            if ns_m and pr_ref:
                return f"{pr_ref} 变更 · {ns_m.group(1)}"
            if ns_m:
                return f"Git 变更 · {ns_m.group(1)}"
        diff_m = _DIFF_FILE_RE.search(quote)
        if diff_m:
            return f"Git 补丁 · {diff_m.group(1)}"
        if "git tag --contains" in quote or "最早正式版" in quote:
            rel_m = _EARLIEST_REL_RE.search(quote)
            return f"Git 标签核验 (→ {rel_m.group(1)})" if rel_m else "Git 标签可达核验"
        if "变更文件清单（git " in quote:
            return "Git 变更文件清单"
        commit_m = re.search(r"github\.com/[^/]+/[^/]+/commit/([0-9a-fA-F]+)", url)
        if commit_m:
            return f"提交 {commit_m.group(1)[:12]}"
        return "Git 核验记录"

    match = re.search(r"github\.com/repos/[^/]+/[^/]+/pulls/(\d+)", url)
    if match:
        return f"PR #{match.group(1)}"
    match = re.search(r"github\.com/repos/[^/]+/[^/]+/issues/(\d+)", url)
    if match:
        return f"Issue #{match.group(1)}"
    match = re.search(r"github\.com/[^/]+/[^/]+/pull/(\d+)", url)
    if match:
        return f"PR #{match.group(1)}"
    match = re.search(r"github\.com/[^/]+/[^/]+/issues/(\d+)", url)
    if match:
        return f"Issue #{match.group(1)}"
    match = re.search(r"github\.com/[^/]+/[^/]+/commit/([0-9a-fA-F]+)", url)
    if match:
        sha = match.group(1)[:12]
        diff_m = _DIFF_FILE_RE.search(quote)
        if diff_m:
            return f"提交 {sha} · {diff_m.group(1)}"
        return f"提交 {sha}"
    match = re.search(r"github\.com/[^/]+/[^/]+/blob/[^/]+/(.+)", url)
    if match:
        return match.group(1).split("#")[0]
    match = re.search(r"github\.com/[^/]+/[^/]+/releases/tag/([^/?#]+)", url)
    if match:
        return f"Release {match.group(1)}"
    if (
        re.search(r"github\.com/repos/[^/]+/[^/]+/releases", url)
        or re.search(r"github\.com/[^/]+/[^/]+/releases(?:/|$|\?)", url)
    ):
        tag_m = _RELEASE_TAG_QUOTE_RE.search(quote)
        if tag_m:
            return f"Release {tag_m.group(1)}"
        fld_m = _JSON_FIELD_RE.match(stripped)
        if fld_m:
            return f"正式版字段 · {fld_m.group(1)}"
        return "正式版清单"
    if _BARE_SHA_RE.match(stripped):
        return f"提交 {stripped[:8]}"
    return ""


def evidence_card_label(item):
    """Plain-text label safe for selectboxes, tooltips, and markdown wrappers."""
    source = source_kind_label(item)
    ref = source_ref_label(item)
    return f"{ref} · {source}" if ref else source


def format_context_note(item) -> str:
    """Translate raw internal kind tokens in `context_note` into clean Chinese."""
    raw = str(item.get("context_note") or "").strip()
    if not raw:
        return ""
    if raw in SOURCE_KIND_NAMES:
        translated = SOURCE_KIND_NAMES[raw]
        if translated == source_kind_label(item):
            return ""
        return translated
    return raw


def split_gaps(gaps, *, full_history=False):
    """Separate substantive answer caveats from dataset-level coverage dicts."""
    substantive: list[str] = []
    dict_gaps: list[dict] = []
    reason_totals: Counter[str] = Counter()
    names = dict(GAP_REASON_NAMES)
    if full_history:
        names["explicit_reference_over_limit"] = names["explicit_reference_unavailable"]

    for gap in gaps or ():
        if isinstance(gap, str):
            text = gap.strip()
            if text and text not in substantive:
                substantive.append(text)
        elif isinstance(gap, dict):
            dict_gaps.append(gap)
            reason = str(gap.get("reason") or "其他记录")
            raw_count = gap.get("count")
            try:
                weight = int(raw_count) if raw_count is not None else 1
            except (TypeError, ValueError):
                weight = 1
            reason_totals[reason] += max(1, weight)
    return {
        "substantive": substantive,
        "dict_gaps": dict_gaps,
        "reason_totals": reason_totals,
        "reason_names": names,
        "total_dict_items": sum(reason_totals.values()),
    }


def _evidence_entity_refs(item: dict) -> set[str]:
    """Infer graph entity refs associated with a single frozen evidence item."""
    refs: set[str] = set()
    url = item.get("url") or ""
    quote = item.get("quote") or ""
    stripped = quote.strip()
    # Direct metadata attached by GraphToolbox explorer passages (`_file_passages`, etc.).
    for key in ("from", "to", "pr"):
        val = item.get(key)
        if isinstance(val, str) and val:
            refs.add(val)
    if isinstance(item.get("commit_sha"), str) and item["commit_sha"]:
        sha = item["commit_sha"]
        refs.add(f"Commit:{sha}")
        refs.add(f"Commit:{sha[:12]}")
        refs.add(f"Commit:{sha[:8]}")
    if "api.github.com/graphql" in url:
        typename, top_num, closing_prs = _parse_graphql_quote(quote)
        if typename == "Issue" and top_num is not None:
            refs.add(f"Issue#{top_num}")
        elif typename == "PullRequest" and top_num is not None:
            refs.add(f"PR#{top_num}")
        for pr_num in closing_prs:
            refs.add(f"PR#{pr_num}")
    pr_m = _GIT_PR_MERGE_RE.search(quote)
    if pr_m:
        refs.add(f"PR#{pr_m.group(1)}")
        sha = pr_m.group(2)
        refs.add(f"Commit:{sha}")
        refs.add(f"Commit:{sha[:12]}")
        refs.add(f"Commit:{sha[:8]}")
        rel_m = _EARLIEST_REL_RE.search(quote)
        if rel_m:
            refs.add(f"Release:{rel_m.group(1)}")
    for pat, prefix in (
        (r"github\.com/repos/[^/]+/[^/]+/pulls/(\d+)", "PR#"),
        (r"github\.com/[^/]+/[^/]+/pull/(\d+)", "PR#"),
        (r"github\.com/repos/[^/]+/[^/]+/issues/(\d+)", "Issue#"),
        (r"github\.com/[^/]+/[^/]+/issues/(\d+)", "Issue#"),
    ):
        m = re.search(pat, url)
        if m:
            refs.add(f"{prefix}{m.group(1)}")
    m = re.search(r"github\.com/[^/]+/[^/]+/commit/([0-9a-fA-F]+)", url)
    if m:
        sha = m.group(1)
        refs.add(f"Commit:{sha}")
        refs.add(f"Commit:{sha[:12]}")
        refs.add(f"Commit:{sha[:8]}")
    if _BARE_SHA_RE.match(stripped):
        refs.add(f"Commit:{stripped}")
        refs.add(f"Commit:{stripped[:12]}")
        refs.add(f"Commit:{stripped[:8]}")
    bpath = _blob_path(url)
    if bpath:
        refs.add(f"File:{bpath}")
    m = re.search(r"github\.com/[^/]+/[^/]+/releases/tag/([^/?#]+)", url)
    if m:
        refs.add(f"Release:{m.group(1)}")
    tag_m = _RELEASE_TAG_QUOTE_RE.search(quote)
    if tag_m:
        refs.add(f"Release:{tag_m.group(1)}")
    if item.get("author"):
        refs.add(f"Developer:{item['author']}")
    return refs


def build_evidence_catalog(value: dict, ordered_path_list: list[dict] | None = None) -> dict:
    """Deduplicate and order all evidence answer-first with stable 1..N numbering.

    Accepts both QueryResult items (`evidence_id`) and GraphToolbox Explorer
    passages (`passage_id` without `evidence_id`).
    """
    raw_by_id: dict[str, dict] = {}
    raw_order: list[str] = []
    for item in value.get("evidence") or ():
        if not isinstance(item, dict):
            continue
        eid = _item_catalog_id(item)
        if eid and eid not in raw_by_id:
            raw_by_id[eid] = item
            raw_order.append(eid)

    priority_ids: list[str] = []
    seen: set[str] = set()

    def push(eid: str | None):
        if eid and eid in raw_by_id and eid not in seen:
            seen.add(eid)
            priority_ids.append(eid)

    # 1. Answer claim citations first so `[1]` always begins at the first answer claim.
    answer_ids: list[str] = []
    for claim in value.get("claims") or ():
        for eid in claim.get("evidence_ids") or ():
            if eid in raw_by_id and eid not in answer_ids:
                answer_ids.append(eid)
            push(eid)

    # 2. Offline lookup evidence ids.
    for eid in value.get("lookup_evidence_ids") or ():
        if not answer_ids and eid in raw_by_id:
            answer_ids.append(eid)
        push(eid)

    # 3. Git checks.
    for chk in value.get("git_checks") or ():
        push(chk.get("evidence_id"))

    # 4. Timeline events.
    for ev in value.get("timeline") or ():
        for eid in ev.get("evidence_ids") or ():
            push(eid)

    # 5. Path evidence.
    paths_src = ordered_path_list if ordered_path_list is not None else (value.get("paths") or ())
    for path in paths_src:
        for eid in path.get("evidence_ids") or ():
            push(eid)
        for rel in path.get("relations") or ():
            for eid in rel.get("evidence_ids") or ():
                push(eid)

    # 6. Any remaining evidence items.
    for eid in raw_order:
        push(eid)

    catalog = [raw_by_id[eid] for eid in priority_ids]
    evidence_index = {eid: idx for idx, eid in enumerate(priority_ids, 1)}
    entity_to_evidence: dict[str, list[int]] = {}

    def link_ref(ref: str, num: int):
        if not ref:
            return
        bucket = entity_to_evidence.setdefault(ref, [])
        if num not in bucket:
            bucket.append(num)

    for idx, item in enumerate(catalog, 1):
        for ref in _evidence_entity_refs(item):
            link_ref(ref, idx)

    # Also bind path relation endpoints directly to their relation evidence numbers.
    for path in paths_src:
        ent_map = {e["id"]: e for e in path.get("entities") or () if isinstance(e, dict)}
        for rel in path.get("relations") or ():
            nums = [evidence_index[e] for e in rel.get("evidence_ids") or () if e in evidence_index]
            if not nums:
                continue
            for end_id in (rel.get("from_id"), rel.get("to_id")):
                ent = ent_map.get(end_id, {})
                props = ent.get("properties") or {}
                etype = ent.get("type")
                ref = None
                if etype == "PullRequest" and props.get("number") is not None:
                    ref = f"PR#{props['number']}"
                elif etype == "Issue" and props.get("number") is not None:
                    ref = f"Issue#{props['number']}"
                elif etype == "Release" and props.get("tag"):
                    ref = f"Release:{props['tag']}"
                elif etype == "File" and props.get("path"):
                    ref = f"File:{props['path']}"
                elif etype == "Commit" and props.get("sha"):
                    ref = f"Commit:{props['sha']}"
                elif etype == "Developer" and props.get("login"):
                    ref = f"Developer:{props['login']}"
                elif etype == "Function" and (props.get("qualified_name") or props.get("name")):
                    ref = f"Function:{props.get('qualified_name') or props.get('name')}"
                for num in nums:
                    if ref:
                        link_ref(ref, num)
                    if end_id:
                        link_ref(str(end_id), num)

    return {
        "catalog": catalog,
        "evidence_index": evidence_index,
        "evidence_by_id": raw_by_id,
        "answer_evidence_ids": answer_ids,
        "entity_to_evidence": entity_to_evidence,
    }


def _short_ref_display(ref: str, nodes_by_key: dict[str, dict]) -> str:
    node = nodes_by_key.get(ref)
    if node:
        if node.get("type") == "File":
            return node.get("title") or node.get("short") or ref
        return node.get("short") or node.get("title") or ref
    if ref.startswith("Commit:"):
        return f"Commit {ref.split(':', 1)[1][:8]}"
    if ref.startswith("File:"):
        return ref.split(":", 1)[1]
    if ref.startswith("Release:"):
        return f"Release {ref.split(':', 1)[1]}"
    return ref


def _edge_evidence_numbers(edge: dict, entity_to_evidence: dict[str, list[int]],
                           evidence_index: dict[str, int]) -> list[int]:
    nums: list[int] = []
    for eid in edge.get("evidence_ids") or ():
        if eid in evidence_index and evidence_index[eid] not in nums:
            nums.append(evidence_index[eid])
    if not nums:
        for endpoint in (edge.get("from"), edge.get("to")):
            for n in entity_to_evidence.get(endpoint or "", ()):
                if n not in nums:
                    nums.append(n)
            if endpoint and endpoint.startswith("Commit:"):
                sha = endpoint.split(":", 1)[1]
                for prefix in (f"Commit:{sha[:12]}", f"Commit:{sha[:8]}"):
                    for n in entity_to_evidence.get(prefix, ()):
                        if n not in nums:
                            nums.append(n)
    return nums[:4]


def build_direct_answer_summary(
    value: dict,
    subgraph: dict,
    catalog_info: dict,
    relation_levels: dict,
    *,
    evidence_only: bool = False,
) -> dict:
    """Build cohesive Direct Answer bullets, key numeric stats, and substantive caveats.

    In `evidence_only` mode (no LLM claims), generates a strictly deterministic
    zero-hallucination summary directly from graph edges, paths, timeline, git_checks,
    and frozen passages while preserving five-level evidence semantics.
    """
    catalog = catalog_info["catalog"]
    evidence_index = catalog_info["evidence_index"]
    entity_to_evidence = catalog_info["entity_to_evidence"]
    nodes = subgraph.get("nodes") or []
    edges = subgraph.get("edges") or []
    nodes_by_key = {n["key"]: n for n in nodes}

    def cite_entries(nums: list[int]) -> list[dict]:
        out = []
        for n in dict.fromkeys(nums):
            if 1 <= n <= len(catalog):
                item = catalog[n - 1]
                tier = primary_evidence_level(item, relation_levels)
                bg, fg = EVIDENCE_COLORS.get(tier, ("#F2F4F7", "#475467"))
                out.append({
                    "num": n,
                    "tier": tier,
                    "bg": bg,
                    "fg": fg,
                    "label": evidence_card_label(item),
                })
        return out

    bullets: list[dict] = []
    claims = value.get("claims") or []

    if claims:
        for idx, claim in enumerate(claims, 1):
            nums = [
                evidence_index[eid]
                for eid in dict.fromkeys(claim.get("evidence_ids") or ())
                if eid in evidence_index
            ]
            cites = cite_entries(nums)
            tier = cites[0]["tier"] if cites else ""
            bullets.append({
                "index": idx,
                "text": format_claim_markdown(claim.get("text") or ""),
                "raw_text": str(claim.get("text") or ""),
                "citations": cites,
                "tier": tier,
            })
    elif evidence_only or value.get("git_checks") or edges or value.get("timeline"):
        # Deterministic zero-LLM summary directly from graph facts and frozen passages.
        idx = 1
        for chk in (value.get("git_checks") or [])[:4]:
            eid = chk.get("evidence_id")
            nums = [evidence_index[eid]] if eid in evidence_index else []
            summary_line = " · ".join(
                line.strip() for line in str(chk.get("summary") or "").splitlines() if line.strip()
            )
            if summary_line:
                bullets.append({
                    "index": idx,
                    "text": f"**Git 核验**：{format_claim_markdown(summary_line)}",
                    "raw_text": summary_line,
                    "citations": cite_entries(nums),
                    "tier": "Git实证",
                })
                idx += 1

        # Group graph edges by semantic relation type in strict strength order.
        by_type: dict[str, list[dict]] = {}
        for edge in edges:
            by_type.setdefault(edge["type"], []).append(edge)

        semantic_specs = [
            ("Closes", "官方 API 确认关闭（Closes）", "官方API"),
            ("MergedAs", "官方合并提交（MergedAs）", "官方API"),
            ("ReachableIn", "正式版标签可达（ReachableIn）", "Git实证"),
            ("Touches", "提交变更触及文件（Touches）", "Git实证"),
            ("Imports", "AST 静态模块导入（Imports）", "AST静态"),
            ("Defines", "AST 静态定义函数（Defines，仅表快照定义）", "AST静态"),
            ("Authored", "PR 创建记录（Authored）", "官方API"),
            ("Merged", "PR 合并操作（Merged）", "官方API"),
            ("HasRelease", "项目正式发布（HasRelease）", "官方API"),
            (
                "ClaimsToClose",
                "正文文本声称关闭（ClaimsToClose，不等同于官方确认或已合并）",
                "文本声称",
            ),
            ("MentionsPR", "发布说明提及 PR（MentionsPR，文本记录）", "文本声称"),
            ("ChangesTo", "文件历史重命名/演变（ChangesTo）", "Git实证"),
            ("ABOUT", "LLM 抽取决策关联（ABOUT）", "LLM抽取"),
        ]
        for rtype, heading, tier in semantic_specs:
            group = by_type.get(rtype) or []
            if not group:
                continue
            shown_pairs = []
            nums: list[int] = []
            for edge in group[:4]:
                src = _short_ref_display(edge["from"], nodes_by_key)
                dst = _short_ref_display(edge["to"], nodes_by_key)
                shown_pairs.append(f"`{src}` → `{dst}`")
                for n in _edge_evidence_numbers(edge, entity_to_evidence, evidence_index):
                    if n not in nums:
                        nums.append(n)
            extra = f" 等共 {len(group)} 条" if len(group) > 4 else f"（共 {len(group)} 条）"
            text = f"**{heading}**：" + "；".join(shown_pairs) + extra
            bullets.append({
                "index": idx,
                "text": text,
                "raw_text": text,
                "citations": cite_entries(nums[:5]),
                "tier": tier,
            })
            idx += 1

        timeline = value.get("timeline") or []
        if timeline:
            ordered_tl = sorted(
                timeline, key=lambda e: (e.get("occurred_at") or "", e.get("id") or "")
            )
            first_t = (ordered_tl[0].get("occurred_at") or "未知")[:10]
            last_t = (ordered_tl[-1].get("occurred_at") or "未知")[:10]
            tl_nums = [
                evidence_index[eid]
                for ev in ordered_tl[:6]
                for eid in (ev.get("evidence_ids") or ())
                if eid in evidence_index
            ]
            text = (
                f"**演化时间轨**：共 {len(ordered_tl)} 个事件，"
                f"时间跨度 `{first_t}` 至 `{last_t}`。"
            )
            bullets.append({
                "index": idx,
                "text": text,
                "raw_text": text,
                "citations": cite_entries(tl_nums[:5]),
                "tier": "官方API",
            })
            idx += 1

        lookup_ids = value.get("lookup_evidence_ids") or (
            [cid for item in catalog[:8] if (cid := _item_catalog_id(item))]
            if evidence_only else []
        )
        if lookup_ids and (evidence_only or not bullets):
            lookup_nums = [evidence_index[eid] for eid in lookup_ids if eid in evidence_index]
            kind_counts = Counter(
                source_kind_label(catalog[n - 1]) for n in lookup_nums if 1 <= n <= len(catalog)
            )
            kind_text = "、".join(f"{k} {v} 段" for k, v in kind_counts.items())
            text = (
                f"**命中冻结原文**：共定位 {len(lookup_nums)} 段高相关原文"
                + (f"（{kind_text}）" if kind_text else "")
                + "，点击右侧角标即可核验逐字出处。"
            )
            bullets.append({
                "index": idx,
                "text": text,
                "raw_text": text,
                "citations": cite_entries(lookup_nums[:8]),
                "tier": primary_evidence_level(catalog[lookup_nums[0] - 1], relation_levels)
                if lookup_nums else "",
            })

    # Compact graph-driven key stats pills at top of Direct Answer card.
    key_stats: list[dict] = []
    if claims:
        key_stats.append({"label": "核心要点", "value": f"{len(claims)} 条"})
    elif bullets:
        key_stats.append({"label": "图谱直出要点", "value": f"{len(bullets)} 条"})

    edge_counts = Counter(e["type"] for e in edges)
    if edge_counts.get("Closes") or edge_counts.get("ClaimsToClose"):
        key_stats.append({"label": "官方 Closes", "value": f"{edge_counts.get('Closes', 0)} 条"})
        key_stats.append({
            "label": "文本 ClaimsToClose", "value": f"{edge_counts.get('ClaimsToClose', 0)} 条",
        })
    elif edge_counts.get("Imports"):
        key_stats.append({"label": "AST 导入边", "value": f"{edge_counts['Imports']} 条"})
        if edge_counts.get("Touches"):
            key_stats.append({"label": "文件变更边", "value": f"{edge_counts['Touches']} 条"})
    elif edges:
        key_stats.append({"label": "关联实体", "value": f"{len(nodes)} 个"})
        key_stats.append({"label": "有向关系", "value": f"{len(edges)} 条"})
    elif value.get("timeline"):
        key_stats.append({"label": "演化事件", "value": f"{len(value['timeline'])} 个"})

    cited_count = len(catalog_info["answer_evidence_ids"]) or len(catalog)
    key_stats.append({"label": "可核验原文", "value": f"{cited_count} / {len(catalog)} 段"})

    gap_info = split_gaps(value.get("gaps") or [])
    return {
        "title": "图谱直出摘要（零模型调用）" if evidence_only and not claims else "直接回答",
        "subtitle": (
            "离线模式基于 Neo4j 关系边与冻结索引自动汇总，严格区分五级证据强度，零大模型改写。"
            if evidence_only and not claims
            else (
                "已聚合核心结论；点击句末彩色 [N] 角标或在下方图谱中点选节点/边，"
                "右侧抽屉同步展示逐字原文。"
            )
        ),
        "bullets": bullets,
        "key_stats": key_stats[:5],
        "caveats": [format_claim_markdown(g) for g in gap_info["substantive"]],
    }


def tool_argument_text(tool, args):
    args = args or {}
    if args.get("continuation"):
        return "续读上一页"
    names = {
        "queries": "关键词",
        "kinds": "类型",
        "entity_refs": "实体",
        "view": "视图",
        "since_ref": "基准版本",
        "targets": "目标",
        "scope": "范围",
        "pattern": "筛选",
        "depth": "深度",
        "offset": "偏移",
        "limit": "上限",
        "include_patch": "含补丁",
        "max_chars_per_target": "每项字符",
        "max_patch_chars": "补丁字符",
    }
    view_names = {"aggregate": "聚合总账", "paths": "邻居路径"}
    parts = []
    for key in (
        "queries", "entity_refs", "view", "since_ref", "targets", "scope",
        "pattern", "kinds", "depth", "offset", "limit", "include_patch",
        "max_chars_per_target", "max_patch_chars",
    ):
        if key not in args:
            continue
        value = args[key]
        if key == "view" and isinstance(value, str):
            shown = view_names.get(value, value)
        elif isinstance(value, (list, tuple)):
            shown = "、".join(str(item) for item in value[:3])
            if len(value) > 3:
                shown += f" 等 {len(value)} 项"
        else:
            shown = str(value)
        if len(shown) > 96:
            shown = shown[:93] + "…"
        parts.append(f"{names.get(key, key)}：{shown}")
    return " · ".join(parts) or "无额外参数"


def label(entity, fallback):
    props = entity.get("properties", {})
    if entity.get("type") in {"Issue", "PullRequest"} and props.get("number") is not None:
        number = f"#{props['number']}"
        return f"{number} {props['title']}" if props.get("title") else number
    if entity.get("type") == "Commit" and (sha := props.get("sha")):
        return str(sha)[:12]
    return str(entity.get("display_name") or props.get("qualified_name") or props.get("title")
               or props.get("path") or props.get("tag") or props.get("login")
               or props.get("statement") or entity.get("key") or fallback)


def path_evidence(path):
    return set(path.get("evidence_ids", [])) | {
        eid for edge in path.get("relations", []) for eid in edge.get("evidence_ids", [])
    }


def focus_lookup_paths(paths, request, *, focus_ids=()):
    """Keep paths through explicit GitHub objects or inferred lookup seeds."""
    question = request.get("question") or ""
    numbers = {a or b for a, b in NUMBER_PATTERN.findall(question)}
    numbers.update(str(ref["number"]) for ref in github_object_references(question))
    seed_ids = set(request.get("seed_ids") or ())
    if numbers or seed_ids:
        return [
            path for path in paths
            if seed_ids.intersection(path.get("entity_ids", []))
            or any(entity.get("type") in {"Issue", "PullRequest"}
                   and str(entity.get("properties", {}).get("number")) in numbers
                   for entity in path.get("entities", []))
        ]
    inferred = set(focus_ids or ())
    if inferred:
        matched = [
            path for path in paths if inferred.intersection(path.get("entity_ids", []))
        ]
        if matched:
            return matched
    return paths


def ordered_paths(paths, claims, evidence=()):
    if not claims:
        return sorted(paths, key=lambda path: not bool(path.get("relations")))
    claim_refs = [set(claim.get("evidence_ids", [])) for claim in claims]
    cited = set().union(*claim_refs)
    by_id = {item["evidence_id"]: item["source_id"] for item in evidence}
    claim_sources = [{by_id[eid] for eid in refs if eid in by_id} for refs in claim_refs]

    def score(path):
        related = path_evidence(path)
        related_sources = {by_id[eid] for eid in related if eid in by_id}
        related_sources.update(e.get("properties", {}).get("source_id")
                               for e in path.get("entities", []))
        covered = sum(
            bool(related & refs or related_sources & sources)
            for refs, sources in zip(claim_refs, claim_sources, strict=True)
        )
        return (
            not bool(path.get("relations")), -covered,
            -len(related & cited), -len(path.get("relation_ids", [])),
        )

    return sorted(paths, key=score)


def chain_rows(path):
    """Place nodes in traversal order but derive arrows from the original edge endpoints."""
    entities = {ent["id"]: ent for ent in path.get("entities", [])}
    ids = path.get("entity_ids") or []
    positions = {identity: index * 2 for index, identity in enumerate(ids)}
    nodes = []
    for identity, row in positions.items():
        entity = entities.get(identity, {})
        name, color = NODE_TYPES.get(entity.get("type"), ("实体", "#64748B"))
        nodes.append({"row": row, "name": label(entity, identity), "type": name, "color": color})
    edges = []
    for rel in path.get("relations", []):
        start = positions.get(rel["from_id"])
        end = positions.get(rel["to_id"])
        if start is None or end is None or abs(end - start) != 2:
            continue
        edges.append({"start": start, "end": end, "middle": (start + end) / 2,
                      "arrow": end - (0.36 if end > start else -0.36),
                      "direction": "triangle-down" if end > start else "triangle-up",
                      "name": RELATION_NAMES.get(rel["type"], rel["type"]),
                      "type": rel["type"], "from": label(entities.get(rel["from_id"], {}),
                                                        rel["from_id"]),
                      "to": label(entities.get(rel["to_id"], {}), rel["to_id"])})
    return nodes, edges


def chain_chart(path):
    nodes, edges = chain_rows(path)
    if not nodes or not edges:
        return None
    domain = [nodes[-1]["row"] + 0.6, -0.6]

    def y(field):
        return alt.Y(field=field, type="quantitative", axis=None, scale=alt.Scale(domain=domain))

    ndata = alt.Data(values=nodes)
    edata = alt.Data(values=edges)
    rail = alt.Chart(edata).mark_rule(color="#8DA9B5", strokeWidth=2).encode(
        x=alt.value(22), y=y("start"), y2=alt.Y2("end:Q"),
        tooltip=[alt.Tooltip("type:N", title="关系"), alt.Tooltip("from:N", title="起点"),
                 alt.Tooltip("to:N", title="终点")],
    )
    arrows = alt.Chart(edata).mark_point(filled=True, size=92, color="#537F91").encode(
        x=alt.value(22), y=y("arrow"), shape=alt.Shape("direction:N", scale=None, legend=None),
    )
    dots = alt.Chart(ndata).mark_circle(size=225, opacity=1).encode(
        x=alt.value(22), y=y("row"), color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[alt.Tooltip("type:N", title="类型"), alt.Tooltip("name:N", title="实体")],
    )
    names = alt.Chart(ndata).mark_text(
        align="left", dy=6, fontSize=13, fontWeight="bold", limit=285, color="#163B50",
    ).encode(x=alt.value(44), y=y("row"), text="name:N",
             tooltip=[alt.Tooltip("name:N", title="实体")])
    types = alt.Chart(ndata).mark_text(
        align="left", dy=-9, fontSize=10, fontWeight="bold",
    ).encode(x=alt.value(44), y=y("row"), text="type:N",
             color=alt.Color("color:N", scale=None, legend=None))
    edge_names = alt.Chart(edata).mark_text(
        align="left", color="#517283", fontSize=11, limit=245,
    ).encode(x=alt.value(44), y=y("middle"), text="name:N",
             tooltip=[alt.Tooltip("type:N", title="关系"), alt.Tooltip("from:N", title="起点"),
                      alt.Tooltip("to:N", title="终点")])
    return (
        (rail + arrows + dots + types + names + edge_names)
        .properties(height=max(140, 64 * len(nodes)), background="#F8FAFC")
        .configure_view(stroke=None)
    )


def entity_distribution_chart(entity_counts):
    """Horizontal bar chart of entity counts across the 9 schema types."""
    rows = []
    for kind, count in (entity_counts or {}).items():
        if not count:
            continue
        cn, color = NODE_TYPES.get(kind, (kind, "#64748B"))
        rows.append({"label": f"{cn} ({kind})", "count": int(count), "color": color})
    if not rows:
        return None
    rows.sort(key=lambda r: (-r["count"], r["label"]))
    y_order = [r["label"] for r in rows]
    max_val = max(r["count"] for r in rows)
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("label:N", sort=y_order, title=None, axis=alt.Axis(labelLimit=180)),
        x=alt.X(
            "count:Q",
            stack=None,
            title="数量",
            scale=alt.Scale(domain=[0, max(1, int(max_val * 1.15) + 1)]),
            axis=alt.Axis(tickMinStep=1, format="d"),
        ),
    )
    bars = base.mark_bar(cornerRadiusEnd=5, height=18).encode(
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[alt.Tooltip("label:N", title="实体类型"), alt.Tooltip("count:Q", title="数量")],
    )
    labels = base.mark_text(align="left", dx=5, fontSize=11, color="#334155").encode(
        text=alt.Text("count:Q", format=",")
    )
    return (
        (bars + labels)
        .properties(height=max(180, 28 * len(rows)), background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def relation_distribution_chart(relation_counts):
    """Horizontal bar chart of directed relations colored by 5-level evidence strength."""
    rows = []
    for rtype, count in (relation_counts or {}).items():
        if not count:
            continue
        tier = RELATION_LEVELS.get(rtype, "官方API")
        _, fg = EVIDENCE_COLORS.get(tier, ("#F2F4F7", "#475467"))
        cn = RELATION_NAMES.get(rtype, rtype)
        rows.append({
            "label": f"{cn} ({rtype})",
            "count": int(count),
            "tier": tier,
            "color": fg,
        })
    if not rows:
        return None
    rows.sort(key=lambda r: (-r["count"], r["label"]))
    y_order = [r["label"] for r in rows]
    max_val = max(r["count"] for r in rows)
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("label:N", sort=y_order, title=None, axis=alt.Axis(labelLimit=195)),
        x=alt.X(
            "count:Q",
            stack=None,
            title="数量",
            scale=alt.Scale(domain=[0, max(1, int(max_val * 1.15) + 1)]),
            axis=alt.Axis(tickMinStep=1, format="d"),
        ),
    )
    bars = base.mark_bar(cornerRadiusEnd=5, height=18).encode(
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[
            alt.Tooltip("label:N", title="有向关系"),
            alt.Tooltip("tier:N", title="证据层级"),
            alt.Tooltip("count:Q", title="数量"),
        ],
    )
    labels = base.mark_text(align="left", dx=5, fontSize=11, color="#334155").encode(
        text=alt.Text("count:Q", format=",")
    )
    return (
        (bars + labels)
        .properties(height=max(200, 26 * len(rows)), background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def closure_audit_comparison_chart(item: dict):
    """Bar chart comparing Official Closes vs Text ClaimsToClose without mislabeling unknowns."""
    has_data = bool(item.get("has_closure_data"))
    official = int(item.get("official_closes_count") or 0)
    claims = int(item.get("claims_to_close_count") or 0)
    unmerged = int(item.get("unmerged_claims_count") or 0)
    unknown = int(item.get("unknown_merge_count") or 0)
    if has_data:
        claim_only = int(item.get("claim_only_count") or 0)
        official_only = int(item.get("official_only_count") or 0)
        overlap = max(0, official - official_only)
        raw_co_unmerged = item.get("claim_only_unmerged_count")
        raw_co_unknown = item.get("claim_only_unknown_count")
        co_unmerged_in = unmerged if raw_co_unmerged is None else int(raw_co_unmerged or 0)
        co_unknown_in = unknown if raw_co_unknown is None else int(raw_co_unknown or 0)
        claim_only_unmerged = min(claim_only, max(0, co_unmerged_in))
        rem = max(0, claim_only - claim_only_unmerged)
        claim_only_unknown = min(rem, max(0, co_unknown_in))
        claim_only_merged = max(0, rem - claim_only_unknown)
        rows = [
            {"category": "重合确认 (官方∩文本)", "count": overlap, "color": "#087A6B"},
            {"category": "仅官方绑定 (仅Closes)", "count": official_only, "color": "#175CD3"},
            {"category": "仅文本声称·已合并", "count": claim_only_merged, "color": "#D97706"},
        ]
        if claim_only_unknown > 0:
            rows.append(
                {
                    "category": "仅文本声称·合并状态未知",
                    "count": claim_only_unknown,
                    "color": "#64748B",
                }
            )
        rows.append(
            {"category": "仅文本声称·未合并红警", "count": claim_only_unmerged, "color": "#DC2626"}
        )
    else:
        unmerged_clamped = min(claims, max(0, unmerged))
        unknown_clamped = min(max(0, claims - unmerged_clamped), max(0, unknown))
        merged_known = max(0, claims - unmerged_clamped - unknown_clamped)
        rows = [{"category": "文本声称·已合并", "count": merged_known, "color": "#D97706"}]
        if unknown_clamped > 0:
            rows.append(
                {"category": "文本声称·合并状态未知", "count": unknown_clamped, "color": "#64748B"}
            )
        rows.append(
            {"category": "文本声称·未合并红警", "count": unmerged_clamped, "color": "#DC2626"}
        )
    if not any(r["count"] for r in rows):
        return None
    y_order = [r["category"] for r in rows]
    max_val = max(r["count"] for r in rows)
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("category:N", sort=y_order, title=None, axis=alt.Axis(labelLimit=185)),
        x=alt.X(
            "count:Q",
            stack=None,
            title="PR-Issue 配对数",
            scale=alt.Scale(domain=[0, max(2, int(max_val * 1.18) + 1)]),
            axis=alt.Axis(tickMinStep=1, format="d"),
        ),
    )
    bars = base.mark_bar(cornerRadiusEnd=5, height=20).encode(
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[alt.Tooltip("category:N", title="审计分类"),
                 alt.Tooltip("count:Q", title="配对数")],
    )
    labels = base.mark_text(align="left", dx=6, fontSize=11.5, fontWeight="bold",
                            color="#0F172A").encode(text=alt.Text("count:Q", format=","))
    return (
        (bars + labels)
        .properties(height=max(115, 34 * len(rows)), background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def top_files_hotspot_chart(file_counts: list[dict], *, limit: int = 12):
    """Horizontal hotspot bar chart of most-frequently touched files."""
    rows = []
    for row in (file_counts or [])[:limit]:
        path = str(row.get("path") or "")
        count = int(row.get("count") or 0)
        if not path or not count:
            continue
        short = path if len(path) <= 36 else "…" + path[-35:]
        rows.append({"path": path, "short": short, "count": count})
    if not rows:
        return None
    rows.sort(key=lambda r: (-r["count"], r["short"]))
    y_order = [r["short"] for r in rows]
    max_val = max(r["count"] for r in rows)
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("short:N", sort=y_order, title=None, axis=alt.Axis(labelLimit=240)),
        x=alt.X(
            "count:Q",
            stack=None,
            title="变更次数",
            scale=alt.Scale(domain=[0, max(2, int(max_val * 1.18) + 1)]),
            axis=alt.Axis(tickMinStep=1, format="d"),
        ),
    )
    bars = base.mark_bar(cornerRadiusEnd=5, height=16, color="#087A6B").encode(
        tooltip=[alt.Tooltip("path:N", title="文件路径"),
                 alt.Tooltip("count:Q", title="变更次数")],
    )
    labels = base.mark_text(align="left", dx=5, fontSize=11, color="#334155").encode(
        text=alt.Text("count:Q", format=",")
    )
    return (
        (bars + labels)
        .properties(height=max(160, 24 * len(rows)), background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def pr_merge_timeline_chart(prs: list[dict]):
    """Chronological PR merge cadence chart (lollipop over merge date, data-space stems)."""
    raw = []
    for idx, pr in enumerate(prs or ()):
        merged_at = str(pr.get("merged_at") or "").strip()
        if not merged_at:
            continue
        day = merged_at[:10]
        role = pr.get("role")
        color = (
            "#175CD3" if role == "author+merger"
            else "#087A6B" if role == "author"
            else "#6941C6" if role == "merger"
            else "#007B70"
        )
        raw.append({
            "date": day,
            "ref": pr.get("ref") or f"PR #{idx + 1}",
            "title": str(pr.get("title") or "")[:72],
            "role": ROLE_NAMES.get(role, "已合并 PR"),
            "color": color,
        })
    if not raw:
        return None
    raw.sort(key=lambda r: (r["date"], r["ref"]))
    parsed_days: list[int] = []
    for row in raw:
        try:
            parsed_days.append(_date.fromisoformat(row["date"]).toordinal())
        except ValueError:
            parsed_days.append(0)
    span = (max(parsed_days) - min(parsed_days)) if parsed_days else 0
    cluster_gap = max(10, int(span * 0.085))
    rows = []
    lane = 1
    prev_day: int | None = None
    for row, day in zip(raw, parsed_days, strict=True):
        if prev_day is not None and abs(day - prev_day) <= cluster_gap:
            lane += 1
        else:
            lane = 1
        prev_day = day
        rows.append({**row, "lane": lane})
    max_lane = max(r["lane"] for r in rows)
    y_scale = alt.Scale(domain=[0, max(3.85, max_lane + 0.9)])
    chart_height = max(165, 32 * max_lane + 42)
    data = alt.Data(values=rows)
    baseline = alt.Chart(alt.Data(values=[{"y": 0}])).mark_rule(
        color="#CBD5E1", strokeWidth=1
    ).encode(y=alt.Y("y:Q", axis=None, scale=y_scale))
    rail = alt.Chart(data).mark_rule(color="#CBD5E1", strokeWidth=1.2).encode(
        x=alt.X("date:T", title="合并日期", axis=alt.Axis(format="%Y-%m", labelAngle=-20)),
        y=alt.Y("lane:Q", axis=None, scale=y_scale),
        y2=alt.Y2Datum(0),
    )
    pts = alt.Chart(data).mark_circle(
        size=105, opacity=0.94, stroke="#FFFFFF", strokeWidth=1.2
    ).encode(
        x="date:T",
        y=alt.Y("lane:Q", axis=None, scale=y_scale),
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[
            alt.Tooltip("ref:N", title="PR"),
            alt.Tooltip("date:N", title="合并日期"),
            alt.Tooltip("role:N", title="角色"),
            alt.Tooltip("title:N", title="标题"),
        ],
    )
    texts = alt.Chart(data).mark_text(
        dy=-10, fontSize=10, fontWeight="bold", color="#334155"
    ).encode(
        x="date:T",
        y=alt.Y("lane:Q", axis=None, scale=y_scale),
        text="ref:N",
    )
    return (
        (baseline + rail + pts + texts)
        .properties(height=chart_height, background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def release_timeline_chart(release_items: list[dict]):
    """Chronological lollipop chart of official & prerelease GitHub Releases."""
    rows = []
    for item in release_items or ():
        if not isinstance(item, dict) or item.get("kind") != "release":
            continue
        tag = item.get("tag_name")
        ts = item.get("published_at") or item.get("created_at")
        if not tag or not ts:
            continue
        is_pre = bool(item.get("prerelease"))
        rows.append({
            "tag": str(tag),
            "date": str(ts)[:10],
            "kind": "预发布" if is_pre else "正式版",
            "color": "#D97706" if is_pre else "#175CD3",
            "y": 0.45 if is_pre else 1.0,
        })
    if not rows:
        return None
    rows.sort(key=lambda r: (r["date"], r["tag"]))
    formal_idx = 0
    for row in rows:
        if row["kind"] == "正式版":
            row["y"] = 0.85 + (formal_idx % 3) * 0.48
            formal_idx += 1
    y_scale = alt.Scale(domain=[0.0, 2.35])
    data = alt.Data(values=rows)
    baseline = alt.Chart(alt.Data(values=[{"y": 0}])).mark_rule(
        color="#CBD5E1", strokeWidth=1
    ).encode(y=alt.Y("y:Q", axis=None, scale=y_scale))
    stems = alt.Chart(data).mark_rule(color="#CBD5E1", strokeWidth=1.2).encode(
        x=alt.X("date:T", title="发布日期", axis=alt.Axis(format="%Y")),
        y=alt.Y("y:Q", axis=None, scale=y_scale),
        y2=alt.Y2Datum(0),
    )
    dots = alt.Chart(data).mark_circle(size=110, stroke="#FFFFFF", strokeWidth=1.4).encode(
        x="date:T",
        y=alt.Y("y:Q", axis=None, scale=y_scale),
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[
            alt.Tooltip("tag:N", title="版本标签"),
            alt.Tooltip("date:N", title="发布日期"),
            alt.Tooltip("kind:N", title="类型"),
        ],
    )
    labels = alt.Chart(data).mark_text(
        dy=-10, fontSize=10, fontWeight="bold", color="#1E293B"
    ).encode(
        x="date:T",
        y=alt.Y("y:Q", axis=None, scale=y_scale),
        text="tag:N",
    )
    return (
        (baseline + stems + dots + labels)
        .properties(height=155, background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def decision_status_chart(dec_counts: dict):
    """Single-row proportional stacked bar for Decision statuses."""
    total = sum(int(v or 0) for v in (dec_counts or {}).values())
    if not total:
        return None
    rows = []
    for status, count in sorted((dec_counts or {}).items(), key=lambda kv: (-kv[1], kv[0])):
        val = int(count or 0)
        if not val:
            continue
        cn, fg, _ = DECISION_STATUS_LABELS.get(status, (status, "#64748B", "#F1F5F9"))
        rows.append({
            "row": "决策状态",
            "status": f"{cn} ({status})",
            "count": val,
            "pct": f"{val / total * 100:.0f}%",
            "color": fg,
        })
    if not rows:
        return None
    chart = alt.Chart(alt.Data(values=rows)).mark_bar(height=24, cornerRadius=4).encode(
        x=alt.X(
            "count:Q",
            stack="zero",
            title=None,
            scale=alt.Scale(domain=[0, total]),
            axis=None,
        ),
        y=alt.Y("row:N", axis=None),
        color=alt.Color("color:N", scale=None, legend=None),
        detail="status:N",
        tooltip=[
            alt.Tooltip("status:N", title="决策状态"),
            alt.Tooltip("count:Q", title="数量"),
            alt.Tooltip("pct:N", title="占比"),
        ],
    )
    return (
        chart.properties(height=42, background="#FFFFFF")
        .configure_view(stroke=None)
    )


def developer_role_chart(prs: list[dict]):
    """Compact horizontal bar showing a developer's Authored / Merged role split."""
    counts = Counter(pr.get("role") or "author" for pr in (prs or ()))
    if not counts:
        return None
    palette = {
        "author+merger": "#175CD3",
        "author": "#087A6B",
        "merger": "#6941C6",
    }
    rows = [
        {"role": ROLE_NAMES.get(role, role), "count": count, "color": palette.get(role, "#475569")}
        for role, count in counts.most_common()
    ]
    y_order = [r["role"] for r in rows]
    max_val = max(r["count"] for r in rows)
    base = alt.Chart(alt.Data(values=rows)).encode(
        y=alt.Y("role:N", sort=y_order, title=None),
        x=alt.X(
            "count:Q",
            stack=None,
            title="本页 PR 数",
            scale=alt.Scale(domain=[0, max(2, int(max_val * 1.2) + 1)]),
            axis=alt.Axis(tickMinStep=1, format="d"),
        ),
    )
    bars = base.mark_bar(cornerRadiusEnd=4, height=18).encode(
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[alt.Tooltip("role:N", title="参与角色"), alt.Tooltip("count:Q", title="数量")],
    )
    labels = base.mark_text(align="left", dx=5, fontSize=11, color="#0F172A").encode(
        text="count:Q"
    )
    return (
        (bars + labels)
        .properties(height=max(82, 30 * len(rows)), background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )


def ab_comparison_chart(kg_result: dict, text_result: dict):
    """Grouped bar chart comparing kg_agent vs text_agent across key metrics."""
    def _extract(res: dict) -> dict:
        usage = res.get("usage") or {}
        tok = int(usage.get("prompt_tokens", 0) or 0) + int(usage.get("completion_tokens", 0) or 0)
        sg = res.get("graph_subgraph") or {}
        trace = res.get("investigation_trace") or []
        cited = {eid for c in res.get("claims", []) for eid in c.get("evidence_ids", [])}
        total_ms = float((res.get("timings_ms") or {}).get("total") or 0.0)
        return {
            "耗时 (秒)": round(total_ms / 1000.0, 2),
            "查证步数": len(trace),
            "子图关系": len(sg.get("edges") or []),
            "逐字引文": len(cited),
            "Token (千)": round(tok / 1000.0, 2),
        }

    kg_m = _extract(kg_result)
    tx_m = _extract(text_result)
    metrics_order = ["耗时 (秒)", "查证步数", "子图关系", "逐字引文", "Token (千)"]
    rows = []
    for metric in metrics_order:
        rows.append({"metric": metric, "arm": "图谱臂 (kg_agent)", "value": kg_m[metric]})
        rows.append({"metric": metric, "arm": "文本对照臂 (text_agent)", "value": tx_m[metric]})
    base = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("arm:N", title=None, axis=alt.Axis(labels=False, ticks=False)),
        y=alt.Y("value:Q", stack=None, title=None),
    )
    bars = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, width=42).encode(
        color=alt.Color(
            "arm:N",
            scale=alt.Scale(
                domain=["图谱臂 (kg_agent)", "文本对照臂 (text_agent)"],
                range=["#175CD3", "#94A3B8"],
            ),
            legend=alt.Legend(orient="top", title=None),
        ),
        tooltip=[
            alt.Tooltip("metric:N", title="指标"),
            alt.Tooltip("arm:N", title="对照臂"),
            alt.Tooltip("value:Q", title="数值"),
        ],
    )
    labels = base.mark_text(dy=-6, fontSize=11, fontWeight="bold", color="#0F172A").encode(
        text=alt.Text("value:Q")
    )
    return (
        (bars + labels)
        .properties(width=175, height=150)
        .facet(
            column=alt.Column(
                "metric:N",
                sort=metrics_order,
                title=None,
                header=alt.Header(labelFontSize=12, labelFontWeight="bold"),
            )
        )
        .resolve_scale(y="independent")
        .configure_view(stroke="#E2E8F0")
        .properties(background="#FFFFFF")
    )


def timeline_rail_chart(events: list[dict], entities: dict):
    """Visual timeline chart for query `timeline` events colored by evidence tier."""
    rows = []
    for idx, ev in enumerate(events or ()):
        ts = str(ev.get("occurred_at") or "").strip()
        if not ts:
            continue
        etype = ev.get("type") or "Event"
        tier = RELATION_LEVELS.get(etype, "官方API")
        _, fg = EVIDENCE_COLORS.get(tier, ("#F2F4F7", "#475467"))
        left = label(entities.get(ev.get("from_id"), {}), ev.get("from_id") or "")
        right = label(entities.get(ev.get("to_id"), {}), ev.get("to_id") or "")
        rows.append({
            "date": ts[:10],
            "full_time": ts,
            "type": RELATION_NAMES.get(etype, etype),
            "tier": tier,
            "summary": f"{left} → {right}",
            "color": fg,
            "lane": (idx % 3) + 1,
        })
    if not rows:
        return None
    base = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("date:T", title="事件时间", axis=alt.Axis(format="%Y-%m")),
        y=alt.Y("lane:Q", axis=None, scale=alt.Scale(domain=[0.3, 3.7])),
    )
    pts = base.mark_circle(size=125, stroke="#FFFFFF", strokeWidth=1.2).encode(
        color=alt.Color("color:N", scale=None, legend=None),
        tooltip=[
            alt.Tooltip("full_time:N", title="时间"),
            alt.Tooltip("type:N", title="事件"),
            alt.Tooltip("tier:N", title="证据层级"),
            alt.Tooltip("summary:N", title="关系"),
        ],
    )
    lbl = base.mark_text(dy=-11, fontSize=10, color="#334155").encode(text="type:N")
    return (
        (pts + lbl)
        .properties(height=150, background="#FFFFFF")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#EDF2F7", domainColor="#CBD5E1")
    )
