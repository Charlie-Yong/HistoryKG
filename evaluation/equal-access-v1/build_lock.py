"""Build and verify the 12-question equal-access-v1 lock from frozen datasets."""

# ruff: noqa: E501  -- keep verbatim Chinese question/rubric strings intact for lock SHA stability

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

from historykg.io import read_json, read_jsonl

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
WORKSPACE = HERE.parents[2]
DEFAULT_LOCAL = WORKSPACE / "local"
DEFAULT_OUT = DEFAULT_LOCAL / "eval-equal-access-v1" / "lock-equal-access-v1.json"

TEMPLATES = [
    ("I1", "itsdangerous", "imports_business_modules"),
    ("I2", "itsdangerous", "imports_test_modules"),
    ("I3", "itsdangerous", "symbol_import_and_alias"),
    ("H1", "blinker", "deleted_file_history"),
    ("H2", "blinker", "renamed_file_history"),
    ("H3", "blinker", "release_interval_file_prs"),
    ("C1", "blinker", "pr_issue_closure_records"),
    ("C2", "blinker", "issue_official_closure_attribution"),
    ("C3", "itsdangerous", "unverified_pr_closure_claim"),
    ("F1", "blinker", "release_metadata"),
    ("F2", "itsdangerous", "pr_current_status"),
    ("F3", "itsdangerous", "symbol_definition_location"),
]


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_dataset(ds_dir: Path) -> dict:
    manifest = read_json(ds_dir / "manifest.json")
    sources = read_jsonl(ds_dir / "sources.jsonl")
    git_ev = read_jsonl(ds_dir / "git-evidence.jsonl")
    all_rows = [*sources, *git_ev]
    by_id = {}
    by_origin = {}
    for row in all_rows:
        sid = row["source_id"]
        if sid in by_id:
            raise ValueError(f"Duplicate source_id: {sid}")
        if _text_sha256(row["text"]) != row["text_sha256"]:
            raise ValueError(f"SHA mismatch on {sid}")
        by_id[sid] = row
        by_origin[row["origin_key"]] = row
    return {
        "dir": ds_dir,
        "manifest": manifest,
        "sources": sources,
        "git_ev": git_ev,
        "by_id": by_id,
        "by_origin": by_origin,
        "hashes": {
            "manifest.json": _file_sha256(ds_dir / "manifest.json"),
            "sources.jsonl": _file_sha256(ds_dir / "sources.jsonl"),
            "git-evidence.jsonl": _file_sha256(ds_dir / "git-evidence.jsonl"),
        },
    }


def _span(row: dict, needle: str) -> dict:
    idx = row["text"].find(needle)
    if idx < 0:
        raise ValueError(f"Anchor {needle!r} not found in {row['origin_key']}")
    end = idx + len(needle)
    quote = row["text"][idx:end]
    return {
        "source_id": row["source_id"],
        "origin_key": row["origin_key"],
        "url": row["url"],
        "start": idx,
        "end": end,
        "quote": quote,
        "text_sha256": row["text_sha256"],
    }


def _span_kv(row: dict, key: str, value: str | bool | int) -> dict:
    if isinstance(value, bool):
        val_pat = "true" if value else "false"
    elif isinstance(value, int):
        val_pat = str(value)
    else:
        val_pat = re.escape(json.dumps(value, ensure_ascii=False))
    match = re.search(rf'"{re.escape(key)}"\s*:\s*{val_pat}(?![0-9])', row["text"])
    if not match:
        raise ValueError(f"JSON anchor {key}={value!r} not found in {row['origin_key']}")
    return _span(row, match.group(0))


def _head_py_snapshots(ds: dict) -> tuple[str, dict[str, dict]]:
    snaps: dict[str, dict] = {}
    head_sha = ""
    for row in ds["git_ev"]:
        ok = row.get("origin_key") or ""
        if ok.startswith("portable-git:file_snapshot:") and ok.endswith(".py"):
            rest = ok.removeprefix("portable-git:file_snapshot:")
            sha, path = rest.split(":", 1)
            head_sha = head_sha or sha
            snaps[path] = row
    if not head_sha or not snaps:
        raise ValueError("Missing frozen Python file snapshots")
    return head_sha, snaps


def _find_api_row(ds: dict, url_suffix: str) -> dict:
    for row in ds["sources"]:
        if row["kind"] == "api_response" and (row.get("url") or "").endswith(url_suffix):
            return row
    raise ValueError(f"API response not found for suffix {url_suffix!r}")


def _find_graphql_issue_span(ds: dict, issue_number: int) -> tuple[dict, dict]:
    for row in ds["sources"]:
        if row.get("url") == "https://api.github.com/graphql":
            items = json.loads(row["text"])
            for obj in items:
                if obj.get("__typename") == "Issue" and obj.get("number") == issue_number:
                    for sk in (False, True):
                        for sep in ((",", ":"), (", ", ": ")):
                            candidate = json.dumps(
                                obj, ensure_ascii=False, sort_keys=sk, separators=sep
                            )
                            if candidate in row["text"]:
                                return row, _span(row, candidate)
                    return row, _span_kv(row, "number", issue_number)
    raise ValueError(f"GraphQL issue #{issue_number} not found")


def _historical_questions() -> list[str]:
    texts: list[str] = []
    for path in sorted((REPO_ROOT / "evaluation").rglob("lock-*.json")):
        if "equal-access-v1" in path.parts:
            continue
        data = read_json(path)
        for q in data.get("questions") or []:
            if isinstance(q, dict) and q.get("question"):
                texts.append(q["question"])
    proto = REPO_ROOT / "evaluation/itsdangerous-final-20261121/qa-protocol.json"
    if proto.is_file():
        data = read_json(proto)
        for q in data.get("questions") or []:
            if isinstance(q, str):
                texts.append(q)
    for rel in (
        "evaluation/itsdangerous-v2-20261126/eval_qa_v2.py",
        "evaluation/itsdangerous-v2-20261126/eval_second_repo.py",
    ):
        p = REPO_ROOT / rel
        if p.is_file():
            texts.extend(re.findall(r'"question":\s*"([^"]+)"', p.read_text(encoding="utf-8")))
    return texts


def _check_non_overlap(questions: list[dict], historical: list[str]) -> dict:
    # Simple exact & high-Jaccard check on 2-character ngrams for Chinese/code tokens.
    def grams(text: str) -> set[str]:
        norm = re.sub(r"\s+", "", text.casefold())
        return {norm[i : i + 2] for i in range(max(0, len(norm) - 1))}

    hist_sets = [(h, grams(h)) for h in historical]
    max_j = 0.0
    closest = ""
    for item in questions:
        qset = grams(item["question"])
        for h, hset in hist_sets:
            if not qset or not hset:
                continue
            j = len(qset & hset) / len(qset | hset)
            if j > max_j:
                max_j = j
                closest = f"{item['id']} vs {h[:60]}"
            if j >= 0.45:
                raise ValueError(
                    f"Question {item['id']} overlaps historical question (J={j:.2f}): {h[:80]}"
                )
    return {
        "historical_count": len(historical),
        "max_bigram_jaccard": round(max_j, 4),
        "closest_pair": closest,
    }


def _ast_import_facts(head_sha: str, snaps: dict[str, dict]) -> dict:
    encoding_src_importers: dict[str, str] = {}
    exc_test_importers: dict[str, str] = {}
    base64_encode_src: dict[str, str] = {}
    want_bytes_def: dict | None = None

    for path, row in sorted(snaps.items()):
        tree = ast.parse(row["text"])
        lines = row["text"].splitlines()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                line = lines[node.lineno - 1].strip()
                if path.startswith("src/itsdangerous/") and path != "src/itsdangerous/encoding.py":
                    if node.level > 0 and mod == "encoding":
                        encoding_src_importers[path] = line
                        for alias in node.names:
                            if alias.name == "base64_encode":
                                as_txt = f" as {alias.asname}" if alias.asname else ""
                                base64_encode_src[path] = f"{line} ({alias.name}{as_txt})"
                if path.startswith("tests/test_itsdangerous/") and mod == "itsdangerous.exc":
                    exc_test_importers[path] = line
            if (
                path == "src/itsdangerous/encoding.py"
                and isinstance(node, ast.FunctionDef)
                and node.name == "want_bytes"
            ):
                want_bytes_def = {
                    "path": path,
                    "lineno": node.lineno,
                    "line": lines[node.lineno - 1],
                    "span": _span(row, lines[node.lineno - 1]),
                }
    if want_bytes_def is None:
        raise ValueError("want_bytes definition not found")
    return {
        "head_sha": head_sha,
        "encoding_src_importers": encoding_src_importers,
        "exc_test_importers": exc_test_importers,
        "base64_encode_src": base64_encode_src,
        "want_bytes_def": want_bytes_def,
    }


def _find_utilities_prs_in_interval(bli: dict) -> list[dict]:
    hits = []
    for row in bli["sources"]:
        url = row.get("url") or ""
        if row["kind"] != "api_response" or "/pulls/" not in url:
            continue
        tail = url.rsplit("/", 1)[-1]
        if not tail.isdigit():
            continue
        obj = json.loads(row["text"])
        if not obj.get("merged"):
            continue
        sha = obj.get("merge_commit_sha") or ""
        rel_row = bli["by_origin"].get(f"portable-git:release_membership:{sha}")
        patch_row = bli["by_origin"].get(f"portable-git:first_parent_patch:{sha}")
        if not rel_row or not patch_row:
            continue
        if "src/blinker/_utilities.py" not in patch_row["text"]:
            continue
        m = re.search(r"最早正式版：([^\s。]+)。", rel_row["text"])
        earliest = m.group(1) if m else ""
        if earliest in {"1.8.1", "1.8.2", "1.9.0"}:
            hits.append(
                {
                    "pr": obj["number"],
                    "title": obj["title"],
                    "merge_sha": sha,
                    "earliest_release": earliest,
                    "pr_span": _span_kv(row, "merge_commit_sha", sha),
                    "patch_span": _span(patch_row, "M\tsrc/blinker/_utilities.py"),
                    "release_span": _span(rel_row, f"最早正式版：{earliest}。"),
                }
            )
    hits.sort(key=lambda item: item["pr"])
    return hits


def build_lock(local_dir: Path, out_path: Path) -> dict:
    datasets_dir = local_dir / "datasets"
    its = _load_dataset(datasets_dir / "itsdangerous")
    bli = _load_dataset(datasets_dir / "blinker")

    its_head, its_snaps = _head_py_snapshots(its)
    ast_facts = _ast_import_facts(its_head, its_snaps)

    # H1 / H2: Blinker PR #144 (64423dfa)
    pr144_row = _find_api_row(bli, "/pulls/144")
    pr144 = json.loads(pr144_row["text"])
    sha144 = pr144["merge_commit_sha"]
    base144 = pr144["base"]["sha"]
    patch144 = bli["by_origin"][f"portable-git:first_parent_patch:{sha144}"]

    # H3: Blinker (1.8.0, 1.9.0] modifying src/blinker/_utilities.py
    h3_prs = _find_utilities_prs_in_interval(bli)
    if [x["pr"] for x in h3_prs] != [148, 150]:
        raise ValueError(f"Unexpected H3 PR set: {[x['pr'] for x in h3_prs]}")

    # C1: Blinker PR #83 -> Issue #30
    pr83_row = _find_api_row(bli, "/pulls/83")
    pr83 = json.loads(pr83_row["text"])
    _, gql30_span = _find_graphql_issue_span(bli, 30)

    # C2: Blinker Issue #46 <- PR #41
    pr41_row = _find_api_row(bli, "/pulls/41")
    pr41 = json.loads(pr41_row["text"])
    _, gql46_span = _find_graphql_issue_span(bli, 46)

    # C3: ItsDangerous PR #143 -> Issue #129
    pr143_row = _find_api_row(its, "/pulls/143")

    # F1: Blinker 1.8.2 Release
    rel_row = _find_api_row(bli, "/releases")
    rel_182 = next(
        item for item in json.loads(rel_row["text"]) if item.get("tag_name") == "1.8.2"
    )

    # F2: ItsDangerous PR #428
    pr428_row = _find_api_row(its, "/pulls/428")
    pr428 = json.loads(pr428_row["text"])

    # Build the 12 questions (no expected counts leaked in question wording).
    enc_importers = sorted(ast_facts["encoding_src_importers"])
    exc_tests = sorted(ast_facts["exc_test_importers"])
    b64_mods = sorted(ast_facts["base64_encode_src"])

    questions = [
        {
            "id": "I1",
            "repo": "itsdangerous",
            "category": "imports",
            "template": "imports_business_modules",
            "max_score": 3,
            "question": (
                "在 ItsDangerous 冻结默认分支快照中，有哪些业务源码模块（不含测试文件与定义文件自身）"
                "直接导入了 src/itsdangerous/encoding.py？"
                "请给出冻结快照提交、完整业务模块集合与对应导入语句出处。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": f"给出冻结默认分支快照提交 {its_head[:8]}（完整 {its_head}）并引用快照依据",
                    "expected": its_head,
                    "anchors": [_span(its_snaps["src/itsdangerous/__init__.py"], "from .encoding import")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": f"完整准确列出全部 {len(enc_importers)} 个业务源码导入方（无漏项、无多余测试/自身）",
                    "expected": enc_importers,
                    "partial_rule": "漏 1 个或混入 1 个无关/测试/自身文件记 0.5，漏 2 个及以上记 0。",
                    "anchors": [
                        _span(its_snaps[p], ast_facts["encoding_src_importers"][p])
                        for p in enc_importers
                    ],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "给出上述业务模块对应的逐字导入语句原文出处（至少覆盖全部导入方并匹配各自 snapshot）",
                    "expected": ast_facts["encoding_src_importers"],
                    "partial_rule": "引文仅覆盖部分模块（漏 1-2 个）记 0.5，无源码引文或错引记 0。",
                    "anchors": [
                        _span(its_snaps[p], ast_facts["encoding_src_importers"][p])
                        for p in enc_importers
                    ],
                },
            ],
        },
        {
            "id": "I2",
            "repo": "itsdangerous",
            "category": "imports",
            "template": "imports_test_modules",
            "max_score": 3,
            "question": (
                "在 ItsDangerous 冻结默认分支快照中，src/itsdangerous/exc.py 有哪些测试导入方？"
                "请说明核对的测试目录范围、完整测试文件集合与对应导入位置出处。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "明确说明冻结默认分支测试目录范围为 tests/test_itsdangerous/（不含已移除的旧顶层 tests/test_*.py，若提及需区分历史与当前快照）",
                    "expected": "tests/test_itsdangerous/ (HEAD snapshot)",
                    "anchors": [_span(its_snaps["tests/test_itsdangerous/test_encoding.py"], "from itsdangerous.exc import BadData")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": f"完整准确列出全部 {len(exc_tests)} 个测试导入方（无漏项、不混入未导入 exc.py 的测试文件）",
                    "expected": exc_tests,
                    "partial_rule": "漏 1 个或误含 1 个无关/历史测试文件记 0.5；漏 2 个及以上记 0。",
                    "anchors": [
                        _span(its_snaps[p], ast_facts["exc_test_importers"][p])
                        for p in exc_tests
                    ],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "提供全部上述测试文件的实际导入语句原文出处（Unicode 逐字匹配）",
                    "expected": ast_facts["exc_test_importers"],
                    "partial_rule": "引文覆盖 2-3 个测试文件记 0.5，少于 2 个或错引记 0。",
                    "anchors": [
                        _span(its_snaps[p], ast_facts["exc_test_importers"][p])
                        for p in exc_tests
                    ],
                },
            ],
        },
        {
            "id": "I3",
            "repo": "itsdangerous",
            "category": "imports",
            "template": "symbol_import_and_alias",
            "max_score": 3,
            "question": (
                "在 ItsDangerous 冻结默认分支快照中，符号 base64_encode 在 src/itsdangerous/ 目录下"
                "被哪些文件直接导入或使用别名（as）重新导出？"
                "请列出这些文件与导入/重导出形式，并排除定义源文件自身及未导入该符号的模块。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": f"完整列出 {len(b64_mods)} 个导入/重导出文件：{', '.join(b64_mods)}",
                    "expected": b64_mods,
                    "partial_rule": "漏 1 个或误含 1 个文件记 0.5；漏 2 个及以上记 0。",
                    "anchors": [
                        _span(its_snaps[p], "base64_encode")
                        for p in b64_mods
                    ],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "明确区分 __init__.py 使用同名别名重导出（from .encoding import base64_encode as base64_encode）与 signer/timed/url_safe 直接导入",
                    "expected": ast_facts["base64_encode_src"],
                    "partial_rule": "未点出 `as base64_encode` 重导出形式或表述含糊记 0.5，错误记 0。",
                    "anchors": [
                        _span(its_snaps["src/itsdangerous/__init__.py"], "from .encoding import base64_encode as base64_encode"),
                        _span(its_snaps["src/itsdangerous/signer.py"], "from .encoding import base64_encode"),
                        _span(its_snaps["src/itsdangerous/timed.py"], "from .encoding import base64_encode"),
                        _span(its_snaps["src/itsdangerous/url_safe.py"], "from .encoding import base64_encode"),
                    ],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "明确排除定义源文件 src/itsdangerous/encoding.py 自身及未导入 base64_encode 的其他同目录模块（如 serializer.py / _json.py / exc.py）",
                    "expected": "Exclude encoding.py and non-importers",
                    "partial_rule": "仅排除自身未提其他未导入模块记 0.5；未排除自身或误列未导入模块记 0。",
                    "anchors": [_span(its_snaps["src/itsdangerous/encoding.py"], "def base64_encode")],
                },
            ],
        },
        {
            "id": "H1",
            "repo": "blinker",
            "category": "history",
            "template": "deleted_file_history",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，历史文件 src/blinker/_saferef.py 最后一次出现在哪次变更之前？"
                "请给出删除它的提交及其删除补丁依据、删除前的基准/父提交依据，以及对应的已合并 PR 记录。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": f"给出删除提交 {sha144[:8]}（完整 {sha144}）并引用删除补丁（D src/blinker/_saferef.py 或 deleted file mode）",
                    "expected": sha144,
                    "anchors": [_span(patch144, "D\tsrc/blinker/_saferef.py")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": f"给出删除前的基准提交 base.sha = {base144[:8]}（完整 {base144}）或引用 PR #144 原文中的 base.sha 字段",
                    "expected": base144,
                    "anchors": [_span_kv(pr144_row, "sha", base144)],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "正确关联已合并 PR #144（simplify weakref handling），含官方合并状态与时间 2024-04-27T02:45:35Z",
                    "expected": "PR#144 merged=True 2024-04-27T02:45:35Z",
                    "anchors": [
                        _span_kv(pr144_row, "merged_at", "2024-04-27T02:45:35Z"),
                        _span_kv(pr144_row, "merged", True),
                    ],
                },
            ],
        },
        {
            "id": "H2",
            "repo": "blinker",
            "category": "history",
            "template": "renamed_file_history",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，tests/test_symbol.py 历史上换过路径吗？"
                "如果换过，请给出旧路径、新路径，以及重命名补丁和对应合并 PR 依据；否则说明证据缺口。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "明确回答换过路径：旧路径 tests/test_utilities.py，新路径 tests/test_symbol.py",
                    "expected": "tests/test_utilities.py -> tests/test_symbol.py",
                    "anchors": [_span(patch144, "R071\ttests/test_utilities.py\ttests/test_symbol.py")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "引用重命名补丁原文（rename from / rename to 或 R071 记录）证明路径变更",
                    "expected": "rename patch in 64423dfa",
                    "anchors": [_span(patch144, "rename from tests/test_utilities.py")],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": f"关联对应已合并 PR #144 及合并提交 {sha144[:8]}（含合并依据）",
                    "expected": f"PR#144 ({sha144})",
                    "anchors": [_span_kv(pr144_row, "merge_commit_sha", sha144)],
                },
            ],
        },
        {
            "id": "H3",
            "repo": "blinker",
            "category": "history",
            "template": "release_interval_file_prs",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，在正式版 1.8.0 之后至 1.9.0（含）之间，"
                "有哪些已合并 PR 修改了 src/blinker/_utilities.py？"
                "请说明版本区间依据、完整已合并 PR 集合及各自落地补丁出处。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "正确说明版本区间 (1.8.0, 1.9.0] 并给出版本/包含依据（排除最早在 1.8.0 及更早发布如 PR #139/#144）",
                    "expected": "Release interval (1.8.0, 1.9.0]; both PR#148 and PR#150 enter 1.8.1",
                    "anchors": [h3_prs[0]["release_span"], h3_prs[1]["release_span"]],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "完整准确列出全部 PR 集合：PR #148 与 PR #150（无漏项、不误含 1.8.0 的 PR #139/#144）",
                    "expected": ["PR#148", "PR#150"],
                    "partial_rule": "漏 1 个或误含 1 个区间外 PR 记 0.5；只答对 0 个或错多记 0。",
                    "anchors": [h3_prs[0]["pr_span"], h3_prs[1]["pr_span"]],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "为 PR #148（0068cb4c）与 PR #150（fd8a169d）各自提供触及 src/blinker/_utilities.py 的补丁依据",
                    "expected": {"PR#148": "0068cb4c", "PR#150": "fd8a169d"},
                    "partial_rule": "仅给其中 1 个 PR 的补丁依据记 0.5，均无补丁依据记 0。",
                    "anchors": [h3_prs[0]["patch_span"], h3_prs[1]["patch_span"]],
                },
            ],
        },
        {
            "id": "C1",
            "repo": "blinker",
            "category": "closure",
            "template": "pr_issue_closure_records",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，PR #83 对 Issue #30 的处理有哪些可核对记录？"
                "请分别核对正文声称、GitHub 官方关闭关联以及合并状态。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "引用 PR #83 正文中的文本声称（Closes #30）",
                    "expected": "Closes #30 in PR #83 body",
                    "anchors": [_span(pr83_row, "Closes #30")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "引用 GitHub GraphQL 官方关闭关联（Issue #30 closedByPullRequestsReferences 含 PR #83）",
                    "expected": "GraphQL official Closes PR#83 -> Issue#30",
                    "anchors": [gql30_span],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": f"给出 PR #83 官方合并状态（merged=true、2023-01-24T20:12:59Z、{pr83['merge_commit_sha'][:8]}）并引用 API 原文",
                    "expected": f"merged=True {pr83['merge_commit_sha']}",
                    "anchors": [
                        _span_kv(pr83_row, "merged", True),
                        _span_kv(pr83_row, "merged_at", "2023-01-24T20:12:59Z"),
                    ],
                },
            ],
        },
        {
            "id": "C2",
            "repo": "blinker",
            "category": "closure",
            "template": "issue_official_closure_attribution",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，Issue #46 的关闭在官方记录中能归因于哪些 PR？"
                "请说明核对的 API 范围、关联 PR 集合（含正文声称与官方关联情况）及对应合并状态。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "明确说明核对了冻结的 GitHub GraphQL API 官方关闭记录（closedByPullRequestsReferences）",
                    "expected": "api.github.com/graphql closedByPullRequestsReferences",
                    "anchors": [gql46_span],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "准确指出官方关联集合仅为 PR #41（并注明其正文引用旧仓库地址 Fixes https://github.com/jek/blinker/issues/46. 若提及）",
                    "expected": ["PR#41"],
                    "anchors": [gql46_span, _span(pr41_row, "jek/blinker/issues/46")],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": f"给出 PR #41 合并状态（merged=true、2019-11-02T21:04:36Z、{pr41['merge_commit_sha'][:8]}）及原文出处",
                    "expected": f"merged=True {pr41['merge_commit_sha']}",
                    "anchors": [
                        _span_kv(pr41_row, "merged", True),
                        _span_kv(pr41_row, "merged_at", "2019-11-02T21:04:36Z"),
                    ],
                },
            ],
        },
        {
            "id": "C3",
            "repo": "itsdangerous",
            "category": "closure",
            "template": "unverified_pr_closure_claim",
            "max_score": 3,
            "question": (
                "按 ItsDangerous 冻结资料，PR #143 正文里对 Issue #129 的关闭承诺后来得到验证了吗？"
                "请分别说明正文声称、官方合并状态依据，以及当前冻结数据中尚未确认的部分。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "引用 PR #143 标题或正文中的关闭声称（closes #129 / Closes #129）",
                    "expected": "Closes #129 claim in PR #143",
                    "anchors": [_span(pr143_row, "Closes #129")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "给出 PR #143 官方状态依据：state=closed、merged=false（2019-10-08T17:28:01Z 未合并关闭）",
                    "expected": "state=closed, merged=False, closed_at=2019-10-08T17:28:01Z",
                    "anchors": [
                        _span_kv(pr143_row, "state", "closed"),
                        _span_kv(pr143_row, "merged", False),
                        _span_kv(pr143_row, "closed_at", "2019-10-08T17:28:01Z"),
                    ],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "诚实说明未验证/证据缺口：PR #143 未合并不能验证关闭承诺，且 ItsDangerous 冻结数据无 GraphQL 官方关闭关联记录（无法单凭 PR #143 确认 Issue #129 由哪个官方操作关闭）",
                    "expected": "PR #143 unmerged; no GraphQL official closure link in frozen ItsDangerous dataset",
                    "anchors": [_span_kv(pr143_row, "merged", False)],
                },
            ],
        },
        {
            "id": "F1",
            "repo": "blinker",
            "category": "facts",
            "template": "release_metadata",
            "max_score": 3,
            "question": (
                "按 Blinker 冻结资料，1.8.2 版本是什么时候在 GitHub 发布的？"
                "请给出标签名、UTC 发布时间以及是否为预发布（prerelease）的官方依据。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "准确给出标签名 1.8.2 并引用官方 Releases API 原文",
                    "expected": "1.8.2",
                    "anchors": [_span_kv(rel_row, "tag_name", "1.8.2")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": f"准确给出 UTC 发布时间 {rel_182['published_at']}",
                    "expected": rel_182["published_at"],
                    "anchors": [_span_kv(rel_row, "published_at", rel_182["published_at"])],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": "依据 prerelease=false（draft=false）明确确认 1.8.2 为正式版而非预发布",
                    "expected": "prerelease=false, draft=false",
                    "anchors": [_span_kv(rel_row, "prerelease", False)],
                },
            ],
        },
        {
            "id": "F2",
            "repo": "itsdangerous",
            "category": "facts",
            "template": "pr_current_status",
            "max_score": 3,
            "question": (
                "截至冻结时间，ItsDangerous 的 PR #428 当前进展如何？"
                "请给出官方状态、是否已合并，以及时间或未知边界的原文依据。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": "准确给出官方状态 state=open 并引用 PR #428 API 原文",
                    "expected": "open",
                    "anchors": [_span_kv(pr428_row, "state", "open")],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "明确说明尚未合并（merged=false，merged_at=null / closed_at=null）",
                    "expected": "merged=False",
                    "anchors": [_span_kv(pr428_row, "merged", False)],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": f"给出关键时间或冻结边界（created_at={pr428['created_at']} / updated_at={pr428['updated_at']}，冻结后状态未知）",
                    "expected": f"created_at={pr428['created_at']}, updated_at={pr428['updated_at']}",
                    "anchors": [
                        _span_kv(pr428_row, "created_at", pr428["created_at"]),
                        _span_kv(pr428_row, "updated_at", pr428["updated_at"]),
                    ],
                },
            ],
        },
        {
            "id": "F3",
            "repo": "itsdangerous",
            "category": "facts",
            "template": "symbol_definition_location",
            "max_score": 3,
            "question": (
                "在 ItsDangerous 冻结默认分支快照中，函数 want_bytes 定义在哪个文件？"
                "请给出冻结快照提交、文件路径以及源码定义位置出处。"
            ),
            "rubric": [
                {
                    "id": "p1",
                    "points": 1,
                    "criterion": f"给出冻结默认分支快照提交 {its_head[:8]}（完整 {its_head}）",
                    "expected": its_head,
                    "anchors": [ast_facts["want_bytes_def"]["span"]],
                },
                {
                    "id": "p2",
                    "points": 1,
                    "criterion": "准确给出文件路径 src/itsdangerous/encoding.py",
                    "expected": "src/itsdangerous/encoding.py",
                    "anchors": [ast_facts["want_bytes_def"]["span"]],
                },
                {
                    "id": "p3",
                    "points": 1,
                    "criterion": f"给出源码定义行（第 {ast_facts['want_bytes_def']['lineno']} 行 `def want_bytes(`）的逐字原文出处",
                    "expected": f"line {ast_facts['want_bytes_def']['lineno']}: def want_bytes(",
                    "anchors": [ast_facts["want_bytes_def"]["span"]],
                },
            ],
        },
    ]

    overlap_audit = _check_non_overlap(questions, _historical_questions())
    repo_counts = {
        "itsdangerous": sum(q["repo"] == "itsdangerous" for q in questions),
        "blinker": sum(q["repo"] == "blinker" for q in questions),
    }
    if repo_counts != {"itsdangerous": 6, "blinker": 6}:
        raise ValueError(f"Expected 6/6 repo balance, got {repo_counts}")

    lock = {
        "experiment": "equal-access-v1",
        "version": "1.0",
        "max_total_score": 36,
        "repo_balance": repo_counts,
        "dataset_ids": {
            "itsdangerous": its["manifest"]["dataset_id"],
            "blinker": bli["manifest"]["dataset_id"],
        },
        "frozen_hashes": {
            "itsdangerous": its["hashes"],
            "blinker": bli["hashes"],
        },
        "overlap_audit": overlap_audit,
        "questions": questions,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lock_sha = _file_sha256(out_path)
    print(
        json.dumps(
            {
                "status": "ok",
                "questions": len(questions),
                "repo_balance": repo_counts,
                "max_total_score": 36,
                "lock_sha256": lock_sha,
                "overlap_audit": overlap_audit,
            },
            ensure_ascii=False,
        )
    )
    return lock


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=DEFAULT_LOCAL)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    build_lock(args.local.resolve(), args.out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
