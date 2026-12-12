"""Independent coverage and baseline checks use no model or external service."""

import pytest

from historykg.io import freeze_api_source, write_json, write_jsonl
from historykg.query.agent_tools import GraphToolbox
from tools import check_evidence_parity as parity


def dataset(folder, repo, *, status=200):
    manifest = {"dataset_id": "demo-" + repo, "repo": repo}
    write_json(folder / "manifest.json", manifest)
    nodes = [
        {
            "__typename": "Issue",
            "number": number,
            "closed": True,
            "repository": {"nameWithOwner": repo},
            "title": f"示例 {number} 🙂",
            "closedByPullRequestsReferences": {"nodes": []},
        }
        for number in range(1, 24)
    ]
    source = freeze_api_source(
        **manifest,
        endpoint="graphql",
        payload=nodes,
        retrieved_at="2026-12-01T00:00:00Z",
        params={"query": "query { repository }"},
        response_status=status,
        method="POST",
    )
    write_jsonl(folder / "sources.jsonl", [source])
    return manifest


def test_full_pagination_and_identical_omission(tmp_path, monkeypatch):
    dataset(tmp_path, "example/demo")
    assert parity.check(tmp_path)["passages"] == 23
    assert parity.check(tmp_path, 23)["passages"] == 1
    original = GraphToolbox.execute

    def truncated(self, name, args):
        return {**original(self, name, args), "next_offset": None}

    monkeypatch.setattr(GraphToolbox, "execute", truncated)
    with pytest.raises(ValueError, match="Incomplete"):
        parity.check(tmp_path)


def test_http_error_cannot_be_used_as_official_evidence(tmp_path):
    dataset(tmp_path, "example/demo", status=503)
    with pytest.raises(ValueError, match="metadata"):
        parity.check(tmp_path)


def test_recorded_question_locks_match():
    from historykg.io import read_json

    summary = read_json(parity.BASELINE / "action2_summary.json")
    for name, sha in summary["lock_hashes"].items():
        assert parity._sha256(parity.BASELINE / name) == sha


def test_action2_requires_original_inputs_and_git_receipts(tmp_path, monkeypatch):
    baseline = tmp_path / "records"
    baseline.mkdir()
    monkeypatch.setattr(parity, "BASELINE", baseline)
    summary = {"dataset_ids": {}, "frozen_hashes": {}, "lock_hashes": {}}
    for name in ("lock-G.json", "lock-sensitivity.json"):
        write_json(baseline / name, {"questions": []})
        summary["lock_hashes"][name] = parity._sha256(baseline / name)
    for key, repo in parity.REPOS.items():
        folder = tmp_path / key
        manifest = dataset(folder, repo)
        summary["dataset_ids"][key] = manifest["dataset_id"]
        write_jsonl(folder / "git-evidence.jsonl", [{"synthetic": True}])
        summary["frozen_hashes"][key] = {
            name: parity._sha256(folder / name) for name in ("sources.jsonl", "git-evidence.jsonl")
        }
    write_json(baseline / "action2_summary.json", summary)
    assert parity.check_action2(tmp_path)["blinker_graphql"]["passages"] == 23
    receipt = tmp_path / "itsdangerous/git-evidence.jsonl"
    receipt.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Frozen file mismatch"):
        parity.check_action2(tmp_path)
