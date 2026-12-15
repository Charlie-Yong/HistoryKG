"""Historical graph, receipts and lexical search must agree at the cutoff."""

import json
import runpy
import tarfile
from pathlib import Path

import pytest

from historykg.contracts import SourceDocument
from historykg.graph.store import fingerprint, read_package
from historykg.ids import evidence_id
from historykg.io import make_evidence, make_source, read_json
from historykg.query.agent_tools import GraphToolbox
from historykg.query.frozen_index import freeze_index, verify_index

ROOT = Path(__file__).resolve().parents[1]
slice_package = runpy.run_path(
    str(ROOT / "evaluation/itsdangerous-v2-20261126/eval_incremental.py")
)["slice_package"]


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    root = tmp_path_factory.mktemp("archive")
    with tarfile.open(ROOT / "repro/flask_extended.tar.gz") as archive:
        archive.extractall(root, filter="data")
    folder = root / "flask_extended"
    package = read_package(folder)
    payloads = read_json(folder / "exports/relore_input.json")["payloads"]
    return package, payloads


@pytest.mark.parametrize(
    "clock,exists,merged",
    [
        ("20:17:28", False, False),
        ("20:18:00", True, False),
        ("20:19:14", True, True),
        ("20:19:15", True, True),
    ],
)
def test_real_pr_boundaries(sample, tmp_path, clock, exists, merged):
    base, payloads = sample
    original = next(e for e in base["entities"] if e["type"] == "PullRequest" and e["key"] == 6133)
    sha = original["properties"]["merge_commit_sha"]
    cutoff = f"2026-08-11T{clock}Z"
    pkg = slice_package(base, payloads, "probe", cutoff, tmp_path)
    assert fingerprint(base) == base["fingerprint"]
    nodes = {e["id"]: e for e in pkg["entities"]}
    assert (original["id"] in nodes) == exists
    if exists:
        fields = nodes[original["id"]]["properties"]
        assert (fields.get("merged") is True) == merged
        if not merged:
            assert fields.get("state") != "closed"
            assert not any(fields.get(k) for k in ("merge_commit_sha", "merged_at", "closed_at"))
    edges = {r["type"] for r in pkg["relations"] if original["id"] in (r["from_id"], r["to_id"])}
    assert ("MergedAs" in edges) == merged
    assert ("Merged" in edges) == merged
    if not merged:
        leaked = sha in json.dumps(pkg)
        assert not leaked
        assert sha not in (tmp_path / "exports/discussion_input.json").read_text("utf-8")
    sources = {s["source_id"]: s for s in pkg["sources"]}
    for source in sources.values():
        SourceDocument.model_validate(source)
    listed = {s["source_id"] for s in pkg["manifest"]["sources"]}
    assert len(listed.symmetric_difference(sources)) == 0
    assert all(s["subject_id"] in nodes for s in pkg["subjects"])
    for ev in pkg["evidence"]:
        src = sources[ev["source_id"]]
        assert ev["quote"] == src["text"][ev["start"] : ev["end"]]
        assert ev["evidence_id"] == evidence_id(
            src["repo"], ev["source_id"], ev["start"], ev["end"], ev["quote"]
        )
    url = verify_index(None, freeze_index(pkg, None), "probe", tmp_path)
    toolbox = GraphToolbox(pkg, url, tmp_path, manifest=pkg["manifest"])
    status = toolbox._status(("PR", 6133))
    if not exists:
        assert not status
    elif merged:
        assert status["merge_commit_sha"] == sha
    else:
        assert not status.get("merged")
        assert sha not in json.dumps(toolbox.search_graph([sha]))


def test_unsliced_copy(sample, tmp_path):
    base, payloads = sample
    pkg = slice_package(base, payloads, base["manifest"]["dataset_id"], None, tmp_path)
    assert fingerprint(pkg) == base["fingerprint"]


def test_closed_reopened_and_late_edits(sample, tmp_path):
    from historykg.ingest.github import discussion_mapping

    base, payloads = sample
    row = next(p for p in payloads if p["thread_type"] == "issue" and p["issue_comments"])
    num = row["number"]
    node = next(e for e in base["entities"] if e["type"] == "Issue" and e["key"] == num)
    created = "2019-01-01T00:00:00Z"
    closed = "2019-01-02T00:00:00Z"
    reopened = "2019-01-03T00:00:00Z"
    late = "2019-01-04T00:00:00Z"
    props = dict(node["properties"], created_at=created, closed_at=None, state="open")
    thread = dict(row["thread"], created_at=created, updated_at=created, closed_at=None)
    comment = dict(row["issue_comments"][0], created_at=late, updated_at=late)
    dm = [
        dict(s, occurred_at=created)
        for s in base["sources"]
        if (m := discussion_mapping(s)) and m["number"] == num
    ]
    api = next(s for s in base["sources"] if s["kind"] == "api_response")
    events = dict(
        api,
        url=f"https://api.github.com/repos/pallets/flask/issues/{num}/events",
        text=json.dumps(
            [
                {"event": "closed", "created_at": closed},
                {"event": "reopened", "created_at": reopened},
            ]
        ),
    )
    data = dict(
        base,
        entities=[dict(node, properties=props)],
        sources=[*dm, events],
        evidence=[],
        relations=[],
    )
    for stamp, expected in [(closed, "closed"), (reopened, "open")]:
        payload = dict(row, thread=thread, issue_comments=[comment])
        pkg = slice_package(data, [payload], "test", stamp, tmp_path)
        result = pkg["entities"][0]["properties"]
        assert result["state"] == expected
        assert (result.get("closed_at") == closed) == (expected == "closed")
        assert not result.get("merged")
        assert [s["kind"] for s in pkg["sources"]] == ["issue_body"]
        assert not read_json(tmp_path / "exports/discussion_input.json")["payloads"][0][
            "issue_comments"
        ]
    thread.update(updated_at=late, body="future edit")
    pkg = slice_package(data, [payload], "test", reopened, tmp_path)
    assert not pkg["sources"]
    assert not read_json(tmp_path / "exports/discussion_input.json")["payloads"]
    assert "title" not in pkg["entities"][0]["properties"]


@pytest.mark.parametrize(
    "updated,body,visible",
    [
        ("2024-01-02T00:00:01Z", "Fix\r\n#7", False),
        (None, "Fix\r\n#7", False),
        ("2024-01-02T00:00:00Z", "Earlier text", False),
        ("2024-01-02T00:00:00Z", "Fix\r\n#7", True),
    ],
)
def test_release_revision_and_shared_page(tmp_path, updated, body, visible):
    published = "2024-01-01T00:00:00Z"
    cutoff = "2024-01-02T00:00:00Z"
    common = dict(dataset_id="test", repo="test/repo", retrieved_at="2024-02-01T00:00:00Z")
    note = make_source(
        **common,
        kind="release_note",
        origin_key="release_note:v/2",
        url="https://github.com/test/repo/releases/tag/v%2F2",
        occurred_at=published,
        text="Fix\n#7",
    )
    rows = [
        dict(tag_name="v1", published_at=published, updated_at=published, body="First"),
        dict(tag_name="v/2", published_at=published, updated_at=updated, body=body),
    ]
    url = "https://api.github.com/repos/test/repo/releases"
    page = make_source(
        **common,
        kind="api_response",
        origin_key=url,
        url=url + "?page=2",
        text=json.dumps(rows),
        api_metadata=dict(method="GET", endpoint=url, params={"page": 2}, response_status=200),
    )
    proof = make_evidence(page, page["text"])
    mention = make_evidence(note, "#7")
    shared = [proof["evidence_id"]]

    def node(kind, key, refs=(), **props):
        return dict(type=kind, id=key, key=key, properties=props, evidence_ids=refs)

    base = dict(
        manifest=dict(repo="test/repo", contract_version=note["contract_version"]),
        sources=[note, page],
        subjects=[],
        evidence=[proof, mention],
        entities=[
            node("Project", "repo"),
            node("PullRequest", "pr", number=7, created_at=published),
            node("Commit", "sha", committed_at=published),
            node("Release", "undated", commit_sha="sha"),
            node("Release", "v1", shared, published_at=published),
            node("Release", "v/2", shared, published_at=published),
        ],
        relations=[
            dict(type="HasRelease", from_id="repo", to_id="v/2", evidence_ids=shared),
            dict(
                type="MentionsPR", from_id="v/2", to_id="pr", evidence_ids=[mention["evidence_id"]]
            ),
        ],
    )
    pkg = slice_package(base, [], "test", cutoff, tmp_path)
    nodes = {e["id"]: e for e in pkg["entities"]}
    assert "sha" in nodes and "undated" not in nodes
    assert nodes["v1"]["evidence_ids"]
    listed = next(s for s in pkg["sources"] if s["kind"] == "api_response")
    assert json.loads(listed["text"]) == (rows if updated == cutoff else rows[:1])
    assert bool(nodes["v/2"]["evidence_ids"]) == (updated == cutoff)
    edges = {r["type"] for r in pkg["relations"]}
    assert ("HasRelease" in edges) == (updated == cutoff)
    assert ("MentionsPR" in edges) == visible
    assert any(s["kind"] == "release_note" for s in pkg["sources"]) == visible
    assert any(ev["quote"] == "#7" for ev in pkg["evidence"]) == visible


def test_temporal_delta_matches_full_graph(sample, tmp_path):
    import os
    from uuid import uuid4

    from historykg.graph.store import GraphStore

    if not (uri := os.environ.get("P2_TEST_NEO4J_URI")):
        pytest.skip("Requires an isolated Neo4j for the historical delta replay")
    dataset = "temporal_" + uuid4().hex
    before = slice_package(*sample, dataset, "2026-08-11T20:18:00Z", tmp_path / "before")
    after = slice_package(*sample, dataset, "2026-08-11T20:19:14Z", tmp_path / "after")
    full = slice_package(*sample, dataset, None, tmp_path / "full")
    with GraphStore({"neo4j_uri": uri}) as store:
        try:
            store.write(before)
            assert store.snapshot(dataset)["fingerprint"] == before["fingerprint"]
            for old, new in [(before, after), (after, full)]:
                store.apply_delta(dataset, old, new)
                assert store.snapshot(dataset)["fingerprint"] == new["fingerprint"]
        finally:
            store.delete_dataset(dataset)


def test_event_order_takes_precedence_over_stale_status():
    from historykg.evaluation.temporal import _thread_fields
    from historykg.query.history_evidence import instant

    first = "2026-08-10T11:00:00Z"
    second = "2026-08-11T11:00:00Z"
    row = {"updated_at": first, "state": "closed", "closed_at": second}
    assert "state" not in _thread_fields(row, instant(first))
    events = [{"event": "reopened", "created_at": first}]
    assert _thread_fields(row, instant(second), events)["state"] == "closed"
