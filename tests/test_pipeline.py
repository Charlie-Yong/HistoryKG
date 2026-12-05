"""Synthetic stage doubles verify job semantics without claiming real integration."""

import json
import re
import subprocess
import sys

import httpx

from historykg import pipeline
from historykg.ingest.discovery import FULL_PROFILE, SnapshotClient
from historykg.ingest.github import GRAPHQL_URL
from historykg.io import read_json, read_jsonl, write_json


def config(tmp_path):
    return {"jobs_root": str(tmp_path / "jobs"), "data_root": str(tmp_path / "data")}


def test_closing_prs_resume_exact_batches_and_record_graphql_errors(tmp_path, monkeypatch):
    snapshot_dir = tmp_path / "snapshot"
    capture_path = tmp_path / "collection/capture.json"
    write_json(snapshot_dir / "snapshot.json", {"profile": FULL_PROFILE})
    write_json(snapshot_dir / "discovery_http.json", {"github_requests": 0, "http_responses": []})
    repo = "example/toy"
    write_json(capture_path, {
        "repo": repo, "retrieved_at": "2026-01-01T00:00:00Z", "result": {"status": "ok"},
        "payloads": [
            {"repo": repo, "number": n, "thread_type": "issue",
             "thread": {"body": f"Issue {n}", "state": "closed", "id": n}}
            for n in range(1, 52)
        ],
    })
    starts = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=[])
        assert str(request.url) == GRAPHQL_URL
        query = json.loads(request.content)["query"]
        numbers = [int(n) for n in re.findall(r"issue\(number: (\d+)\)", query)]
        starts.append(numbers[0])
        body = {"data": {"repository": {
            f"i{i}": {"number": n, "closed": True} for i, n in enumerate(numbers)
        }}}
        if starts == [1, 26]:
            body["errors"] = [{"message": "GraphQL field unavailable"}]
        return httpx.Response(200, json=body)

    monkeypatch.setattr(pipeline, "SnapshotClient", lambda *args, **kwargs: SnapshotClient(
        *args, **kwargs, token="test", transport=httpx.MockTransport(handler),
    ))
    root = tmp_path / "dataset"
    job = {"stage": "collect", "repo": repo, "dataset_id": "graphql-test", "usage": {},
           "artifacts": {"dataset_dir": str(root)}}

    def frozen_numbers():
        return sorted(row["number"] for source in read_jsonl(root / "sources.jsonl")
                      if source["url"] == GRAPHQL_URL for row in json.loads(source["text"]))

    first = pipeline._stage(job, tmp_path, {"profile": FULL_PROFILE})
    assert first["status"] == "partial" and first["gaps"] == [
        {"reason": "closing_prs_graphql_unread", "batch": 1, "type": "GitHubError"}
    ]
    assert starts == [1, 26, 51]
    assert frozen_numbers() == [*range(1, 26), 51]
    responses = read_json(snapshot_dir / "metadata_http.json")["http_responses"]
    assert len({r["query"] for r in responses if r["url"] == GRAPHQL_URL}) == 3
    second = pipeline._stage(job, tmp_path, {"profile": FULL_PROFILE})
    assert second["status"] == "ok" and second["gaps"] == []
    assert starts == [1, 26, 51, 26]
    assert frozen_numbers() == list(range(1, 52))
    assert second["usage"]["github_requests_total"] == first["usage"]["github_requests_total"] + 1


def test_job_refresh_resume_and_final_readiness(tmp_path, monkeypatch):
    calls = []
    fail = [True]

    def stage(job, directory, settings):
        calls.append(job["stage"])
        if job["stage"] == "code" and fail[0]:
            return {"status": "blocked", "error": {"code": "test_dependency"}}
        if job["stage"] == "index_graph":
            return {
                "status": "ok",
                "dataset_id": job["dataset_id"],
                "graph_ready": True,
                "retrieval_ready": True,
            }
        return {
            "status": "ok",
            "counts": {"sources": 1},
            "usage": {"actual_llm_extraction": job["stage"] == "extract"},
        }

    monkeypatch.setattr(pipeline, "_stage", stage)
    settings = config(tmp_path)
    first = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=settings, background=False
    )
    assert first["status"] == "blocked"
    assert calls == ["discover", "collect", "code"]
    refresh = pipeline.start_build({"repo_url": "https://github.com/example/toy"}, config=settings)
    assert refresh["job_id"] == first["job_id"]
    assert calls == ["discover", "collect", "code"]
    fail[0] = False
    resumed = pipeline.resume_build(first["job_id"], config=settings, background=False)
    assert resumed["status"] == "ready"
    assert calls == ["discover", "collect", "code", "code", "extract", "validate", "index_graph"]
    assert resumed["dataset_id"] == first["dataset_id"]
    assert pipeline.get_build(first["job_id"], config=settings)["status"] == "ready"


def test_no_publish_without_both_backends_or_real_extraction(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        if job["stage"] == "extract":
            return {"status": "ok", "usage": {"actual_llm_extraction": False}}
        return {"status": "ok", "counts": {"sources": 1}}

    monkeypatch.setattr(pipeline, "_stage", stage)
    result = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=config(tmp_path), background=False
    )
    assert result["status"] == "blocked"
    assert result["stage"] == "extract"
    assert "index_graph" not in result["completed_stages"]


def test_same_repo_new_build_gets_new_dataset(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        return {
            "status": "ok",
            "counts": {"sources": 1},
            "dataset_id": job["dataset_id"],
            "graph_ready": True,
            "retrieval_ready": True,
            "actual_llm_extraction": True,
        }

    monkeypatch.setattr(pipeline, "_stage", stage)
    settings = config(tmp_path)
    one = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=settings, background=False
    )
    two = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=settings, background=False
    )
    assert one["dataset_id"] != two["dataset_id"]


def test_backend_failure_not_partial(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        if job["stage"] == "index_graph":
            return {
                "status": "ok",
                "dataset_id": job["dataset_id"],
                "graph_ready": True,
                "retrieval_ready": False,
            }
        return {"status": "ok", "counts": {"sources": 1}, "actual_llm_extraction": True}

    monkeypatch.setattr(pipeline, "_stage", stage)
    result = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=config(tmp_path), background=False
    )
    assert result["status"] == "failed"


def test_development_stage_checkpoints_after_execution(tmp_path, monkeypatch):
    calls = []

    def stage(job, directory, settings):
        calls.append(job["stage"])
        return {"status": "blocked"}

    monkeypatch.setattr(pipeline, "_stage", stage)
    settings = config(tmp_path)
    first = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=settings, background=False
    )

    def success(job, directory, settings):
        calls.append(job["stage"])
        return {"status": "ok"}

    monkeypatch.setattr(pipeline, "_stage", success)
    result = pipeline.run_stage(first["job_id"], "collect", config=settings)
    assert result["completed_stages"] == ["discover", "collect"]
    assert result["stage"] == "code"


def test_index_stage_calls_the_shared_load_entry(tmp_path, monkeypatch):
    calls = []

    def call(module, function, path, **kwargs):
        calls.append((module, function, path, kwargs))
        return {"status": "ok", "graph_ready": True, "retrieval_ready": True}

    monkeypatch.setattr(pipeline, "_call", call)
    settings = pipeline.load_config(config(tmp_path))
    job = {"stage": "index_graph", "artifacts": {"dataset_dir": str(tmp_path)}}
    result = pipeline._stage(job, tmp_path, settings)
    assert result["graph_ready"]
    assert calls[0][:3] == ("historykg.graph", "load_dataset", tmp_path)
    assert "budget" in calls[0][3]["config"]


def test_coverage_notes_do_not_force_partial(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        return {
            "status": "ok",
            "counts": {"sources": 1},
            "dataset_id": job["dataset_id"],
            "graph_ready": True,
            "retrieval_ready": True,
            "actual_llm_extraction": True,
            "gaps": [{"reason": "external_import", "severity": "coverage"}],
        }

    monkeypatch.setattr(pipeline, "_stage", stage)
    result = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=config(tmp_path), background=False
    )
    assert result["status"] == "ready"
    assert result["gaps"]


def test_actual_incomplete_stage_is_partial(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        return {
            "status": "partial" if job["stage"] == "collect" else "ok",
            "counts": {"sources": 1},
            "dataset_id": job["dataset_id"],
            "graph_ready": True,
            "retrieval_ready": True,
            "actual_llm_extraction": True,
            "gaps": [{"reason": "unread_page"}] if job["stage"] == "collect" else [],
        }

    monkeypatch.setattr(pipeline, "_stage", stage)
    result = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=config(tmp_path), background=False
    )
    assert result["status"] == "partial"


def test_empty_lock_and_crashed_owner_recover(tmp_path):
    directory = tmp_path / "job"
    directory.mkdir()
    (tmp_path / "worker.lock").touch()
    first = pipeline._claim_worker(directory)
    assert first is not None
    assert pipeline._claim_worker(directory) is None
    first.close()
    crashed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os,sys; from pathlib import Path; "
            "from historykg.pipeline import _claim_worker; "
            "lock = _claim_worker(Path(sys.argv[1])); os._exit(3 if lock else 4)",
            str(directory),
        ],
        check=False,
        timeout=10,
    )
    assert crashed.returncode == 3
    recovered = pipeline._claim_worker(directory)
    assert recovered is not None
    recovered.close()


def test_phase_counts_do_not_replace_dataset_totals(tmp_path, monkeypatch):
    def stage(job, directory, settings):
        return {
            "status": "ok",
            "counts": {"sources": 99},
            "dataset_id": job["dataset_id"],
            "coverage": {"sources": 1} if job["stage"] == "code" else {},
            "graph_ready": True,
            "retrieval_ready": True,
            "actual_llm_extraction": True,
        }

    monkeypatch.setattr(pipeline, "_stage", stage)
    result = pipeline.start_build(
        {"repo_url": "https://github.com/example/toy"}, config=config(tmp_path), background=False
    )
    assert result["counts"]["sources"] == result["coverage"]["sources"] == 1
    assert result["stage_counts"]["index_graph"]["sources"] == 99
