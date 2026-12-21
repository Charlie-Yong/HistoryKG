import json
import re

import pytest
import test_graph_query
from test_graph_query import loaded

from historykg.contracts import SourceDocument
from historykg.graph.store import GraphStore
from historykg.ingest.capture import map_capture
from historykg.io import make_source, read_json, read_jsonl, write_json, write_jsonl
from historykg.query.agent_tools import GraphToolbox
from historykg.query.frozen_git import FILENAME
from historykg.query.frozen_index import _populate_source_index, verify_index

# Register the shared fixtures in this module.
graph_config = test_graph_query.graph_config
sample = test_graph_query.sample

REPO = "example/workbench"
DATASET = "dataset:agent-test"
HEAD = "a" * 40
COMMIT = "b" * 40
STAMP = "2026-11-30T00:00:00Z"


@pytest.fixture
def frozen_agent_data(tmp_path):
    sources, entities, relations, evidence, receipts = [], [], [], [], []
    github = f"https://github.com/{REPO}"
    api = f"https://api.github.com/repos/{REPO}"

    def make(kind, key, text, *, url=None, **attrs):
        source = make_source(
            dataset_id=DATASET, repo=REPO, kind=kind, text=text, url=url or f"{github}/{key}",
            origin_key=key, retrieved_at=STAMP, **attrs,
        )
        return SourceDocument.model_validate(source).model_dump()

    def source(kind, key, text, **attrs):
        record = make(kind, key, text, **attrs)
        sources.append(record)
        return record

    def api_source(endpoint, value):
        return source("api_response", endpoint, json.dumps(value, ensure_ascii=False, indent=2),
                      url=f"{api}/{endpoint}", trust_tier="authoritative",
                      api_metadata={"method": "GET", "endpoint": f"{api}/{endpoint}",
                                    "params": {}, "response_status": 200})

    for number, title, merged in [
        (7, "Timestamp UTC normalization", True),
        (8, "Timestamp UTC normalization alternative", False),
        (9, "Maintenance", False),
    ]:
        body = " ".join(["timestamp utc normalization"] * 90) if number == 9 else ""
        api_source(f"pulls/{number}", {"number": number, "title": title, "state": "closed",
                                      "merged": merged, "merge_commit_sha": COMMIT, "body": body,
                                      "merged_at": STAMP if merged else None, "review_comments": 0})
        source("pr_body", f"body:{number}", body, title=title, url=f"{github}/pull/{number}")
        entities.append({"id": f"pr{number}", "type": "PullRequest",
                         "properties": {"number": number, "title": title, "state": "closed",
                                        "merged": merged}})

    api_source("issues/4", {"number": 4, "state": "closed", "title": "Clock shifts"})
    api_source("issues/7", {"number": 7, "state": "closed", "pull_request": {}})
    entities.extend([
        {"id": "issue4", "type": "Issue", "properties": {"number": 4, "state": "closed"}},
        {"id": "sha", "type": "Commit", "properties": {"sha": COMMIT}},
        {"id": "file", "type": "File", "properties": {"path": "src/clock.py", "commit_sha": HEAD}},
        {"id": "function", "type": "Function", "properties": {"name": "utc",
                                                               "qualified_name": "Clock.utc"}},
        {"id": "decision", "type": "Decision", "properties": {
            "statement": "Normalize timestamp", "status": "accepted", "action": "adopt",
        }},
    ])
    for kind, suffix, text, date in [
        ("review_comment", "discussion_r8", "尾评😀é，说明 UTC 的取舍。", "2026-11-05"),
        ("comment", "issuecomment-2", "首评" * 9000, "2026-11-03"),
        ("review", "pullrequestreview-2", "评审建议", "2026-11-04"),
    ]:
        source(kind, suffix, text, url=f"{github}/pull/7#{suffix}", occurred_at=date + "T00:00:00Z")
    tags = [
        {"tag_name": "1.0", "published_at": "2026-11-01T00:00:00Z", "draft": False,
         "prerelease": False, "body": "旧版"},
        {"tag_name": "1.1", "published_at": "2026-11-09T00:00:00Z", "draft": False,
         "prerelease": False, "body": "新功能😀\n完整公告", "created_at": "2026-11-08T00:00:00Z",
         "html_url": f"{github}/releases/tag/1.1", "name": "November"},
        {"tag_name": "2.0rc1", "published_at": "2026-11-15T00:00:00Z", "prerelease": True,
         "draft": False, "body": "预发布"},
        {"tag_name": "2.0", "published_at": None, "draft": True, "body": "草稿"},
    ]
    api_source("releases", tags)
    entities.extend([
        {"id": "release", "type": "Release", "properties": {"tag": "1.1"}},
        {"id": "project", "type": "Project", "properties": {}},
        {"id": "old_file", "type": "File", "properties": {
            "path": "src/clock.py", "commit_sha": COMMIT,
        }},
        {"id": "developer", "type": "Developer", "properties": {
            "login": "P4", "display_name": "P4",
        }},
    ])
    statement = "from .helper import fn"
    code = source("code", f"code:{HEAD}:src/clock.py",
                  f"表计 = 1\n{statement}\ndef utc():\n    pass\n")
    start = code["text"].index(statement)
    evidence.append({"evidence_id": "import", "dataset_id": DATASET, "source_id": code["source_id"],
                     "start": start, "end": start + len(statement), "quote": statement})
    cmd = ["git", "ls-tree", "-r", "--name-only", "-z", HEAD]
    source("git_output", "tree", json.dumps({
        "command": cmd, "returncode": 0, "stdout": "pyproject.toml\0src/clock.py\0README.md\0",
    }), git_metadata={"command": cmd, "returncode": 0}, trust_tier="authoritative")
    evidence.append({"evidence_id": "line", "dataset_id": DATASET, "source_id": code["source_id"],
                     "start": 0, "end": 6, "quote": code["text"][:6]})
    graphql = source("api_response", "graphql", json.dumps([{
        "__typename": "Issue", "number": 4, "closed": True, "repository": {"nameWithOwner": REPO},
        "closedByPullRequestsReferences": {"nodes": [{
            "__typename": "PullRequest", "number": 7, "url": f"{github}/pull/7",
        }]},
    }], indent=2), url="https://api.github.com/graphql", trust_tier="authoritative",
        api_metadata={"method": "POST", "endpoint": "https://api.github.com/graphql",
                      "params": {"query": "{ viewer { login } }"}, "response_status": 200})
    evidence.append({"evidence_id": "official", "dataset_id": DATASET,
                     "source_id": graphql["source_id"], "start": 0, "end": len(graphql["text"]),
                     "quote": graphql["text"]})
    for edge, left, right in [
        ("Closes", "pr7", "issue4"), ("ClaimsToClose", "pr8", "issue4"),
        ("MergedAs", "pr7", "sha"), ("Touches", "sha", "file"), ("Defines", "file", "function"),
        ("ABOUT", "decision", "pr7"), ("HasRelease", "project", "release"),
        ("MentionsPR", "release", "pr7"),
        ("Authored", "developer", "pr7"),
    ]:
        relations.append({
            "id": edge, "type": edge, "from_id": left, "to_id": right,
            "evidence_ids": {"Defines": ["line"], "Closes": ["official"]}.get(edge, []),
        })
    for i in range(14):
        identity = f"old_commit{i}"
        entities.append({"id": identity, "type": "Commit", "properties": {"sha": f"{i:040x}"}})
        relations.append({"id": f"ancestry{i}", "type": "ReachableIn", "from_id": identity,
                          "to_id": "release", "evidence_ids": []})

    checks = [
        dict(tag_name=row["tag_name"], published_at=row["published_at"],
             contains=index == 1, commit_count=2, tip=HEAD)
        for index, row in enumerate(tags[:2])
    ]
    patch = "diff --git a/src/clock.py b/src/clock.py\n@@ -1 +1 @@\n-旧\n+新😀\n"
    header = "变更文件清单（git diff --name-status）\nM\tsrc/clock.py\nD\told.cfg\n\n"
    other_tag = dict(tag_name="2.0rc1", tag_kind="预发布(prerelease=true)",
                     committed_at=STAMP, tip=HEAD, commit_count=2, contains=True)
    for check, body, metadata in [
        ("release_membership", "最早正式版：1.1\n" + "\n".join(
            f"{row['tag_name']} · {row['published_at']} · {HEAD} · 2 个提交 · "
            f"{'包含' if row['contains'] else '不包含'} {COMMIT}" for row in checks) +
         f"\n\n其他冻结 GitHub 预发布及仓库历史标签（按端点提交时间排序）\n"
         f"2.0rc1 · 预发布(prerelease=true) · {STAMP} · {HEAD} · 2 个提交 · 包含 {COMMIT}\n",
         {"releases": checks, "other_tags": [other_tag]}),
        (
            "first_parent_patch", header + patch,
            {"first_parent": HEAD, "name_status_end": len(header)},
        ),
    ]:
        receipts.append(make("git_output", check, body, trust_tier="authoritative",
                             git_metadata={"commit_sha": COMMIT, "check": check, **metadata}))
    receipts.append(make(
        "code", f"portable-git:file_snapshot:{HEAD}:pyproject.toml", "[build-system]\n",
        git_metadata={"commit_sha": HEAD, "check": "file_snapshot", "path": "pyproject.toml"},
    ))
    write_jsonl(tmp_path / FILENAME, receipts)
    scoped = f"sqlite:///{tmp_path / 'frozen.sqlite3'}"
    _populate_source_index(scoped, sources)
    manifest = {"dataset_id": DATASET, "repo": REPO, "default_branch_sha": HEAD}
    package = {"entities": entities, "relations": relations, "evidence": evidence}
    write_json(tmp_path / "manifest.json", manifest)
    write_jsonl(tmp_path / "sources.jsonl", sources)
    return package, scoped, tmp_path, manifest


@pytest.fixture
def toolbox(frozen_agent_data):
    return make_toolbox(frozen_agent_data)


def make_toolbox(data, mode="kg_agent"):
    graph, scoped, directory, manifest = data
    return GraphToolbox(graph, scoped, directory, manifest=manifest, ablation_mode=mode)


def test_search_prioritizes_empty_title_and_matches_symbol_and_short_fts(toolbox):
    rows = toolbox.search_graph(["timestamp UTC", "repository official evidence"])["items"]
    assert {row["ref"] for row in rows[:2]} == {"PR#7", "PR#8"}
    assert rows[0]["state"] == "closed" and rows[0]["source_id"]
    assert any("decisions" in row for row in rows[:2])
    assert rows[0]["entity_type"] == "PullRequest"
    assert rows[0]["graph_summary"]["changed_file_count"] == 1
    assert any(link["ref"] == "Issue#4" for link in rows[0]["graph_summary"]["links"])
    assert toolbox.search_graph(["PR#7"], limit=3)["items"][1]["linked_from"][0]["ref"] == "PR#7"
    assert (
        toolbox.search_graph(["Clock.utc"], kinds=["Function"])["items"][0]["ref"]
        == "Function:Clock.utc"
    )
    assert toolbox.search_graph(["timestamp"], kinds=["Decision"])["items"][0]["action"] == "adopt"
    # A two-character term comes from the separate short-token SQLite index.
    assert toolbox.search_graph(["尾评"])["items"][0]["ref"] == "PR#7"
    assert toolbox.search_graph(["nowhere_unsupported"])["items"] == []


def test_inspect_compares_related_official_states_and_preserves_path_types(toolbox):
    inspected = toolbox.inspect_graph_entity(["PR#7", "Issue#4", "Function:utc"])
    rows = inspected["items"]
    assert any(row.get("ref") == "PR#8" and not row["merged"]
               and row["reasons"] == ["shared_issue", "similar_title"] for row in rows)
    assert any(row.get("ref") == "PR#7" and row.get("merged") is True for row in rows)
    assert any(
        row.get("ref") == "Issue#4" and row["properties"]["state"] == "closed" for row in rows
    )
    assert any(row.get("nodes") == ["PR#7", f"Commit:{COMMIT}", "File:src/clock.py"]
               for row in rows)
    labels = {edge["type"]: edge["evidence_level"] for row in rows for edge in row.get("edges", [])}
    assert labels["Closes"] == labels["MergedAs"] == "官方API"
    assert labels["ClaimsToClose"] == "文本声称" and labels["Defines"] == "AST静态"
    graphql = next(row["passage"] for row in rows
                   if row.get("passage", {}).get("evidence_role") == "official_graphql_closes")
    assert json.loads(graphql["quote"])["closedByPullRequestsReferences"]["nodes"][0]["number"] == 7
    assert "line" in toolbox.path_evidence
    before = len(toolbox.evidence_pool)
    toolbox.inspect_graph_entity(["PR#7", "Issue#4", "Function:utc"])
    assert len(toolbox.evidence_pool) == before


def test_read_pages_entire_thread_and_exact_release_and_file(toolbox):
    result = toolbox.read_source(["PR#7"])
    first, continuation = result["items"], result["next_offsets"]["PR#7"]
    assert not any("尾评" in row.get("passage", {}).get("quote", "") for row in first)
    tail = toolbox.read_source(["PR#7"], offset=continuation)
    assert not tail["next_offsets"]
    remaining = "".join(row["passage"]["quote"] for row in tail["items"] if "passage" in row)
    assert "评审建议尾评😀é，说明 UTC 的取舍。" in remaining
    result = toolbox.read_source(
        ["Release:1.1", "File:pyproject.toml", f"File:src/clock.py@{HEAD[:9]}"]
    )
    release = json.loads(result["items"][0]["passage"]["quote"])
    assert release["body"] == "新功能😀\n完整公告" and release["created_at"]
    both_files = [row["passage"] for row in result["items"][1:]]
    assert both_files[0]["quote"] == "[build-system]\n"
    assert both_files[1]["start_line"] == 1 and both_files[1]["end_line"] == 4
    direct = toolbox.read_source([f"Source:{both_files[0]['source_id']}"])
    assert direct["items"][0]["passage"]["passage_id"] == both_files[0]["passage_id"]
    for passage in toolbox.evidence_pool:
        source = toolbox.source_by_id[passage["source_id"]]
        assert source["text"][passage["start"]:passage["end"]] == passage["quote"]


def test_git_evidence_preserves_release_boundary_and_blocks_unmerged_sha(toolbox):
    result = toolbox.check_git_evidence(
        ["PR#7", "PR#8", f"Commit:{COMMIT[:8]}"], max_patch_chars=24
    )
    items = result["items"]
    summary = next(
        row for row in items if row.get("target") == "PR#7" and "earliest_formal_release" in row
    )
    assert summary["earliest_formal_release"] == "1.1"
    assert summary["previous_excluding_release"] == "1.0"
    assert {
        row["release_check"]["tag_name"] for row in items if "release_check" in row
    } == {"1.0", "1.1"}
    assert any(row.get("other_tag_check", {}).get("tag_name") == "2.0rc1" for row in items)
    header = next(row["passage"] for row in items
                  if row.get("passage", {}).get("evidence_role") == "first_parent_name_status")
    assert header["start"] == 0 and "D\told.cfg" in header["quote"]
    assert any(row.get("status") == "not_merged" and row["target"] == "PR#8" for row in items)
    assert all("patch_status" not in row for row in items if row["target"] == "PR#8")
    tail = toolbox.check_git_evidence(["PR#7"], offset=result["next_patch_offsets"]["PR#7"])
    assert any(row.get("passage", {}).get("quote", "").endswith("+新😀\n") for row in tail["items"])


def test_inventory_can_disprove_false_premise_with_full_frozen_tree(toolbox):
    files = toolbox.list_project_inventory("files", "Cargo")
    assert files["total"] == 3 and files["match_count"] == 0 and files["complete"]
    quoted = files["items"][0]["passage"]["quote"]
    assert sorted(json.loads(quoted)["stdout"].strip("\0").split("\0")) == [
        "README.md", "pyproject.toml", "src/clock.py"
    ]
    matching = toolbox.list_project_inventory("files", ".py")
    assert matching["match_count"] == 1 and {"path": "src/clock.py"} in matching["items"]
    releases = toolbox.list_project_inventory("releases")
    assert releases["total"] == 4
    assert releases["complete"] is True and "已核对" in releases["coverage"]
    assert releases["official_tags"] == ["1.1", "1.0"]
    assert releases["prerelease_tags"] == ["2.0rc1"]
    assert any(row.get("draft") for row in releases["items"])
    assert any(row.get("passage", {}).get("quote", "").startswith("[") for row in releases["items"])
    assert [
        json.loads("{" + r["passages"][0]["quote"] + "}")["tag_name"]
        for r in releases["items"] if r.get("kind") == "release"
    ] == ["2.0rc1", "1.1", "1.0", "2.0"]
    decisions = toolbox.list_project_inventory("decisions", "accepted")
    assert [row["entity_id"] for row in decisions["items"]] == ["decision"]


@pytest.mark.parametrize("capture_kind", ["first_only", "tail_only", "legacy", "both"])
def test_release_inventory_requires_captured_first_through_tail_pages(tmp_path, capture_kind):
    endpoint = f"https://api.github.com/repos/{REPO}/releases"
    tail_url = f"{endpoint}?per_page=100&page=2"
    first = {
        "url": f"{endpoint}?per_page=100", "status": 200,
        "headers": {"link": f'<{tail_url}>; rel="next"'},
        "body": json.dumps([{"tag_name": "2.0"}]),
    }
    tail = {
        "url": tail_url, "status": 200, "headers": {},
        "body": json.dumps([{"tag_name": "1.0"}]),
    }
    captured = {
        "first_only": [first], "tail_only": [tail], "both": [first, tail],
        "legacy": [{key: val for key, val in first.items() if key != "headers"}],
    }[capture_kind]
    path = tmp_path / "capture.json"
    write_json(path, {"repo": REPO, "retrieved_at": STAMP, "http_responses": captured})
    root = tmp_path / "dataset"
    map_capture(path, dataset_dir=root, dataset_id=DATASET)
    scoped = f"sqlite:///{tmp_path / 'frozen.sqlite3'}"
    _populate_source_index(scoped, read_jsonl(root / "sources.jsonl"))
    toolbox = GraphToolbox({}, scoped, root, manifest=read_json(root / "manifest.json"))
    result = toolbox.list_project_inventory("releases")
    assert result["total"] == len(captured)
    assert result["complete"] is True


def test_release_inspection_caps_ancestry_without_hiding_direct_links(toolbox):
    result = toolbox.inspect_graph_entity(["Release:1.1"], depth=2)
    assert result["items"][0]["reachable_commit_count"] == 14
    edges = [edge["type"] for row in result["items"] for edge in row.get("edges", [])]
    assert edges.count("ReachableIn") == 5
    assert "MentionsPR" in edges and "HasRelease" in edges
    assert result["next_path_offsets"] == {}


def test_release_inventory_explicit_incomplete_and_pattern_boundaries(frozen_agent_data):
    graph, scoped, directory, manifest = frozen_agent_data
    manifest["collection"] = {"releases_complete": False}
    box = make_toolbox((graph, scoped, directory, manifest))
    result = box.list_project_inventory("releases", "2.0")
    assert result["complete"] is False and "未采到" in result["coverage"]
    assert result["pattern"] == "2.0"
    assert result["matched_tags"] == ["2.0rc1", "2.0"]
    assert result["exact_match"] is False


def test_check_git_evidence_exposes_tag_and_patch_metadata(toolbox):
    result = toolbox.check_git_evidence(["PR#7"])
    summary = next(row for row in result["items"] if "included_prereleases" in row)
    assert summary["included_prereleases"] == ["2.0rc1"]
    assert summary["included_plain_git_tags"] == []
    other_idx = next(i for i, row in enumerate(result["items"]) if "other_tag_check" in row)
    other_p_idx = next(
        i for i, row in enumerate(result["items"])
        if row.get("passage", {}).get("evidence_role") == "other_tag_membership"
    )
    patch_idx = next(i for i, row in enumerate(result["items"]) if "touched_files" in row)
    assert other_idx < patch_idx and other_p_idx < patch_idx
    other = result["items"][other_p_idx]
    assert other["passage"]["quote"].startswith("其他冻结 GitHub 预发布及仓库历史标签")
    assert other["passage"]["start"] < other["passage"]["end"]
    patch = result["items"][patch_idx]
    assert patch["touched_files"] == ["src/clock.py"]
    assert patch["hunks"] == ["@@ -1 +1 @@"]
    assert patch["passage"]["quote"].startswith("diff --git")


def test_inspect_graph_aggregate_supports_release_file_and_developer(toolbox):
    toolbox.graph["relations"].append({
        "id": "reachable_sha", "type": "ReachableIn", "from_id": "sha", "to_id": "release",
        "evidence_ids": [],
    })
    release = toolbox.inspect_graph_entity(["Release:1.1"], view="aggregate")["items"][0]
    assert release["pull_requests"][0]["ref"] == "PR#7"
    assert release["pull_requests"][0]["commit"] == f"Commit:{COMMIT}"
    assert release["pull_requests"][0]["decisions"][0]["status"] == "accepted"
    assert release["pull_requests"][0]["changed_files"] == ["src/clock.py"]
    assert release["reachable_commit_count"] == 15
    assert release["file_counts"] == [{"path": "src/clock.py", "count": 1}]
    assert release["decisions"][0]["status"] == "accepted"
    assert release["graph_edges"] and all("trust_tier" in e for e in release["graph_edges"])
    assert release["passages"]
    file = toolbox.inspect_graph_entity(["File:src/clock.py"], view="aggregate")["items"][0]
    assert file["entity"] == "File:src/clock.py"
    assert len(file["file_versions"]) == 2 and all("@" in v for v in file["file_versions"])
    assert file["pull_requests"][0]["ref"] == "PR#7"
    developer = toolbox.inspect_graph_entity(["Developer:P4"], view="aggregate")["items"][0]
    assert developer["pull_requests"][0]["ref"] == "PR#7"
    assert developer["top_files"] == [{"path": "src/clock.py", "count": 1}]
    dec = toolbox.inspect_graph_entity(["decision"], view="aggregate")["items"][0]
    assert dec["view"] == "aggregate" and "graph_edges" in dec


def test_graph_view_keeps_all_endpoints_when_snapshots_share_a_file_path(toolbox):
    nodes = {}
    edges = []
    for number in range(10):
        file_id, commit_id = f"file{number}", f"commit{number}"
        nodes[file_id] = {"id": file_id, "type": "File", "properties": {"path": "signer.py"}}
        nodes[commit_id] = {"id": commit_id, "type": "Commit", "properties": {"sha": str(number)}}
        edges.append({"from_id": commit_id, "to_id": file_id, "type": "Touches"})
    graph = toolbox._graph_view(nodes, edges, edge_limit=10)
    refs = [node["ref"] for node in graph["graph_nodes"]]
    assert len(refs) == 11 and refs.count("File:signer.py") == 1
    assert set(refs) == {edge[key] for edge in graph["graph_edges"] for key in ("from", "to")}


def test_file_history_skips_unmerged_or_missing_git_proofs(toolbox):
    prs = [e for e in toolbox.graph["entities"] if e["id"] in {"pr7", "pr8"}]
    for path, candidates in [("src/clock.py", prs[1:]), ("clock.py", prs)]:
        parts = toolbox._file_passages(path, [], {}, candidates)
        assert parts and all(p["evidence_role"] == "official_pr_status" for p in parts)
    toolbox.receipts = {}
    parts = toolbox._file_passages("src/clock.py", [], {}, prs)
    assert parts and all(p["evidence_role"] == "official_pr_status" for p in parts)


def test_aggregate_release_delta_file_ast_project_and_decision_links(frozen_agent_data):
    graph, scoped, directory, manifest = frozen_agent_data
    # Add Release:1.0 baseline (old_commit0..13) and bidirectional Imports edges.
    graph["entities"].extend([
        {"id": "rel10", "type": "Release", "properties": {"tag": "1.0"}},
        {
            "id": "helper_file", "type": "File",
            "properties": {"path": "src/helper.py", "commit_sha": HEAD},
        },
        {
            "id": "caller_file", "type": "File",
            "properties": {"path": "src/caller.py", "commit_sha": HEAD},
        },
    ])
    graph["relations"].extend([
        {
            "id": "reachable_sha_11", "type": "ReachableIn",
            "from_id": "sha", "to_id": "release", "evidence_ids": [],
        },
        {
            "id": "imp_out", "type": "Imports",
            "from_id": "file", "to_id": "helper_file", "evidence_ids": ["import"],
        },
        {
            "id": "imp_in", "type": "Imports",
            "from_id": "caller_file", "to_id": "file", "evidence_ids": ["import"],
        },
    ])
    for i in range(14):
        graph["relations"].append({
            "id": f"r10_{i}", "type": "ReachableIn", "from_id": f"old_commit{i}", "to_id": "rel10",
            "evidence_ids": [],
        })
    box = make_toolbox((graph, scoped, directory, manifest))
    rel = box.inspect_graph_entity(["Release:1.1"], view="aggregate")["items"][0]
    assert rel["delta_since"] == "Release:1.0"
    assert rel["delta_commit_count"] == 1
    assert rel["reachable_commit_count"] == 15
    assert rel["total_pull_requests"] == 1
    assert any("PR#7" in entry for entry in rel["pr_index"])
    assert rel["decisions"][0]["linked_ref"] == "PR#7"
    assert rel["passages"]

    file_agg = box.inspect_graph_entity(["File:src/clock.py"], view="aggregate")["items"][0]
    assert file_agg["defined_functions"][0]["qualified_name"] == "Clock.utc"
    assert file_agg["imports_files"] == ["src/helper.py"]
    assert file_agg["imported_by_files"] == ["src/caller.py"]
    assert file_agg["decisions"][0]["linked_ref"] == "PR#7"
    parts = file_agg["passages"]
    imports = [p for p in parts if p["evidence_role"] == "Imports"]
    assert len(imports) == 1  # The same quote cannot prove an import in caller.py.
    assert imports[0]["quote"] == "from .helper import fn"
    assert imports[0]["from"] == "File:src/clock.py" and imports[0]["to"] == "File:src/helper.py"
    assert any("merged" in p.get("fields", []) and p["pr"] == "PR#7" for p in parts)
    changes = [p for p in parts if p["evidence_role"] == "first_parent_name_status"]
    assert len(changes) == 1 and changes[0]["quote"] == "M\tsrc/clock.py"
    assert changes[0]["commit_sha"] == COMMIT and changes[0]["pr"] == "PR#7"
    for p in parts:
        assert box.source_by_id[p["source_id"]]["text"][p["start"]:p["end"]] == p["quote"]

    dev_agg = box.inspect_graph_entity(["Developer:P4"], view="aggregate")["items"][0]
    assert dev_agg["passages"] and dev_agg["decisions"][0]["linked_ref"] == "PR#7"

    proj_agg = box.inspect_graph_entity(["Project"], view="aggregate")["items"][0]
    assert proj_agg["official_closes_count"] == 1 and proj_agg["claims_to_close_count"] == 1
    assert proj_agg["official_closes"][0]["pr"] == "PR#7"
    claim_row = proj_agg["claims_to_close"][0]
    assert claim_row["pr"] == "PR#8" and claim_row["merged"] is False
    assert proj_agg["passages"]

    inv = box.list_project_inventory("decisions", "accepted")
    assert inv["items"][0]["linked_refs"] == ["PR#7"]


@pytest.mark.parametrize("count", [0, 12, 25, 26, 32])
def test_closure_audit_pages_count_the_whole_graph(tmp_path, count):
    from historykg.io import freeze_api_source

    manifest = {"dataset_id": DATASET, "repo": REPO}
    nodes = [{"type": "Project", "id": "root", "repo": REPO, "properties": {}}]
    edges, sources = [], []
    for i in range(1, count + 1):
        nodes.extend([
            {"type": "PullRequest", "id": f"p{i}", "properties": {"number": i}},
            {"type": "Issue", "id": f"i{i}", "properties": {"number": 100 + i}},
        ])
        edges.append({"type": "ClaimsToClose", "id": f"r{i}", "from_id": f"p{i}",
                      "to_id": f"i{i}", "evidence_ids": []})
        # Keep one PR's status unknown. Count only explicit false values.
        if i != count:
            sources.append(freeze_api_source(
                **manifest, endpoint=f"repos/{REPO}/pulls/{i}", retrieved_at=STAMP,
                payload={"number": i, "merged": i > 17},
            ))
    url = f"sqlite:///{tmp_path / 'audit.sqlite'}"
    _populate_source_index(url, sources)
    graph = {"entities": nodes, "relations": edges[::-1], "evidence": []}
    box = GraphToolbox(graph, url, tmp_path, manifest=manifest)
    seen, offset = [], 0
    while offset is not None:
        item = box.inspect_graph_entity(["Project"], view="aggregate", offset=offset)["items"][0]
        rows = item["claims_to_close"]
        assert item["claims_to_close_count"] == count
        assert item["previous_offset"] == (max(offset - 12, 0) if offset else None)
        assert item["next_offset"] == (offset + 12 if offset + 12 < count else None)
        assert item["official_closes_count"] == 0
        assert item["unmerged_claims_count"] == min(17, max(0, count - 1))
        assert item["unknown_merge_count"] == int(count > 0)
        assert not item["has_closure_data"]
        assert item["claim_only_count"] is None
        assert len(rows) <= 12
        assert {e["from"] for e in item["graph_edges"]} == {r["pr"] for r in rows}
        assert {p["url"].split("/")[-1] for p in item["passages"]} == {
            r["pr"].split("#")[-1] for r in rows if r["merged"] is not None
        }
        seen.extend(r["pr"] for r in rows)
        graph["relations"].reverse()
        if item["next_offset"] is not None:
            assert offset < item["next_offset"] == len(seen)
        offset = item["next_offset"]
    assert seen == [f"PR#{i}" for i in range(1, count + 1)]


def test_closure_audit_distinguishes_no_matches_from_no_capture(frozen_agent_data):
    package, url, directory, _ = frozen_agent_data
    package["relations"] = [r for r in package["relations"] if r["type"] != "Closes"]
    records = read_jsonl(directory / "sources.jsonl")
    gql = next(row for row in records if row["url"] == "https://api.github.com/graphql")
    from historykg.io import freeze_api_source

    obj = json.loads(gql["text"])[0]
    obj["closedByPullRequestsReferences"]["nodes"] = []
    empty = freeze_api_source(
        dataset_id=DATASET, repo=REPO, endpoint=gql["url"], payload=[obj], method="POST",
        params=gql["api_metadata"]["params"], retrieved_at=STAMP,
    )
    _populate_source_index(url, [empty])
    item = make_toolbox(frozen_agent_data).inspect_graph_entity(
        ["Project"], view="aggregate"
    )["items"][0]
    assert item["has_closure_data"] and item["official_closes_count"] == 0
    assert item["claim_only_count"] == 1 and item["official_only_count"] == 0


def test_closure_audit_pairs_keep_both_relations_and_dedupe(toolbox):
    edges = toolbox.graph["relations"]
    official = next(e for e in edges if e["type"] == "Closes")
    edges.extend([dict(official), dict(official, type="ClaimsToClose", id="same-pair",
                                       evidence_ids=[])])
    item = toolbox.inspect_graph_entity(["Project"], view="aggregate")["items"][0]
    assert item["has_closure_data"]
    assert item["pair_count"] == 2
    assert item["official_closes_count"] == 1 and item["claims_to_close_count"] == 2
    assert item["claim_only_count"] == 1 and item["official_only_count"] == 0
    assert item["unmerged_claims_count"] == 1
    assert item["claim_only_unmerged_count"] == 1
    assert item["claim_only_unknown_count"] == 0
    assert len(item["graph_edges"]) == 3
    assert any(p.get("evidence_role") == "official_graphql_closes" for p in item["passages"])


def test_closure_audit_unknown_claim_only_flows_cleanly_to_chart(tmp_path):
    from app.visuals import closure_audit_comparison_chart
    from historykg.io import freeze_api_source

    manifest = {"dataset_id": DATASET, "repo": REPO}
    nodes = [
        {"type": "Project", "id": "root", "repo": REPO, "properties": {}},
        {"type": "PullRequest", "id": "pr_ok", "properties": {"number": 141}},
        {"type": "Issue", "id": "iss_ok", "properties": {"number": 128}},
        {"type": "PullRequest", "id": "pr_unk", "properties": {"number": 57}},
        {"type": "Issue", "id": "iss_unk", "properties": {"number": 56}},
    ]
    edges = [
        {"type": "Closes", "id": "e1", "from_id": "pr_ok", "to_id": "iss_ok", "evidence_ids": []},
        {"type": "ClaimsToClose", "id": "e2", "from_id": "pr_ok", "to_id": "iss_ok",
         "evidence_ids": []},
        {"type": "ClaimsToClose", "id": "e3", "from_id": "pr_unk", "to_id": "iss_unk",
         "evidence_ids": []},
    ]
    # Only PR#141 has an API status record; PR#57 merge status is intentionally missing.
    sources = [
        freeze_api_source(
            **manifest, endpoint=f"repos/{REPO}/pulls/141", retrieved_at=STAMP,
            payload={"number": 141, "merged": True, "state": "closed"},
        )
    ]
    url = f"sqlite:///{tmp_path / 'unknown_audit.sqlite'}"
    _populate_source_index(url, sources)
    graph = {"entities": nodes, "relations": edges, "evidence": []}
    item = GraphToolbox(graph, url, tmp_path, manifest=manifest).inspect_graph_entity(
        ["Project"], view="aggregate"
    )["items"][0]
    assert item["has_closure_data"] is True
    assert item["claim_only_count"] == 1
    assert item["unmerged_claims_count"] == 0
    assert item["unknown_merge_count"] == 1
    assert item["claim_only_unmerged_count"] == 0
    assert item["claim_only_unknown_count"] == 1

    chart_rows = closure_audit_comparison_chart(item).to_dict()["data"]["values"]
    counts = {r["category"]: r["count"] for r in chart_rows}
    assert counts["重合确认 (官方∩文本)"] == 1
    assert counts["仅文本声称·已合并"] == 0
    assert counts["仅文本声称·合并状态未知"] == 1
    assert counts["仅文本声称·未合并红警"] == 0


@pytest.mark.parametrize("mode", ["kg_agent", "text_agent"])
def test_thread_cross_resolution_and_frozen_discussion_counts(frozen_agent_data, mode):
    box = make_toolbox(frozen_agent_data, mode)
    read = box.read_source(["Issue#7", "PR#4"])["items"]
    pr = next(row for row in read if row.get("resolved_ref") == "PR#7")
    assert pr["frozen_discussion_counts"] == dict(body=1, comments=1, reviews=1, review_comments=1)
    assert {f for p in pr["passages"] if p["evidence_role"] == "official_pr_status"
            for f in p["fields"]} >= {"state", "merged", "merged_at", "merge_commit_sha"}
    assert any(row.get("resolved_ref") == "Issue#4" for row in read)
    assert any(
        row.get("resolved_ref") == "PR#7" for row in box.check_git_evidence(["Issue#7"])["items"]
    )
    if mode == "kg_agent":
        rows = box.inspect_graph_entity(["Issue#7", "File:src/clock.py"])["items"]
        file_row = next(r for r in rows if r.get("resolved_ref", "").startswith("File:"))
        assert file_row["resolved_ref"] == f"File:src/clock.py@{HEAD}"
        assert file_row["historical_snapshot_refs"] == [f"File:src/clock.py@{COMMIT}"]
        assert next(r for r in rows if r.get("resolved_ref") == "PR#7")[
            "frozen_discussion_counts"] == pr["frozen_discussion_counts"]


def test_text_agent_avoids_all_graph_lookups(frozen_agent_data):
    toolbox = make_toolbox(frozen_agent_data, "text_agent")
    toolbox.graph = None
    assert "inspect_graph_entity" not in toolbox.tools
    assert all("entity_id" not in row
               for row in toolbox.search_graph(["timestamp"])["items"])
    assert toolbox.check_git_evidence([f"Commit:{COMMIT[:8]}"])["items"]
    with pytest.raises(ValueError, match="盘点"):
        toolbox.list_project_inventory("decisions")
    with pytest.raises(ValueError, match="工具"):
        toolbox.inspect_graph_entity(["PR#7"])


def test_graph_toolbox_traverses_real_neo4j_without_snapshot(sample, graph_config, monkeypatch):
    _, dataset = loaded(sample, graph_config)

    def forbidden(*_args, **_kwargs):
        pytest.fail("查证工具调用了全图快照")

    with GraphStore(graph_config) as store:
        monkeypatch.setattr(store, "snapshot", forbidden)
        meta = store.dataset_meta(dataset)
        scoped = verify_index(graph_config["database_url"], meta["retrieval_index"], dataset)
        toolbox = GraphToolbox(store, scoped, meta["dataset_dir"], manifest=meta["manifest"])
        rows = toolbox.search_graph(["cache"])["items"]
        assert rows and any(re.fullmatch(r"(PR|Issue)#\d+", row["ref"]) for row in rows)
        inspected = toolbox.inspect_graph_entity(["PR#2", "Issue#1"])
        assert inspected["path_count"] > 0
        assert any(row.get("edges") for row in inspected["items"])
        assert toolbox.paths and toolbox.path_evidence


def test_both_arms_discover_same_raw_graphql_without_edges(frozen_agent_data):
    package, scoped, directory, manifest = frozen_agent_data
    no_graph = ({"entities": [], "relations": [], "evidence": []}, scoped, directory, manifest)
    evidence = []
    for mode in ("kg_agent", "text_agent"):
        tools = make_toolbox(no_graph, mode)
        result = tools.list_project_inventory("graphql", "Issue#4")
        part = result["items"][0]["passage"]
        assert json.loads(part["quote"])["number"] == 4
        assert not result["complete"]
        assert tools.list_project_inventory("graphql", "Issue#77")["items"] == []
        by_term = tools.list_project_inventory("graphql", "closedByPullRequestsReferences")
        assert by_term["items"][0]["passage"] == part
        evidence.append((part["source_id"], part["start"], part["end"], part["quote"]))
    assert evidence[0] == evidence[1]


def test_parity_check_requires_matching_nonempty_evidence(frozen_agent_data):
    from tools.check_evidence_parity import check

    directory = frozen_agent_data[2]
    assert check(directory, 4)["passages"] == 1
    assert check(directory) == check(directory, 4)
    with pytest.raises(ValueError, match="No matching"):
        check(directory, 77)
    write_jsonl(directory / "sources.jsonl", [])
    with pytest.raises(ValueError, match="No frozen"):
        check(directory)
