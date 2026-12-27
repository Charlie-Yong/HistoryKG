"""Decision ownership and evidence are checked independently of model wording."""

import copy

import pytest
from pydantic import ValidationError

from historykg.extract import run_extract_stage
from historykg.extract.stage import Candidate, Quote
from historykg.ids import entity_id
from historykg.io import make_source, read_jsonl, write_jsonl


def extraction_input(root):
    source = make_source(
        dataset_id="dev",
        repo="example/toy",
        kind="pr_body",
        url="https://example.invalid/pr/2",
        origin_key="pr/2",
        text="🙂 Change local tests because upstream is unreleased.\n"
        "Upstream adds a query API.\nConsider retaining this behavior.",
        retrieved_at="2026-10-30T00:00:00Z",
    )
    sid = source["source_id"]
    subject = {
        "subject_id": entity_id("PullRequest", "example/toy", 2),
        "repo": "example/toy",
        "entity_type": "PullRequest",
        "display_name": "PR 2",
        "aliases": ["tests"],
        "source_ids": [sid],
    }
    unit = {
        "unit_id": "u",
        "dataset_id": "dev",
        "topic_group": "dev",
        "source_ids": [sid],
        "completeness": "complete",
        "missing_parts": [],
        "origin_thread": "https://example.invalid/pr/2",
    }
    for name, records in (("sources", [source]), ("source_units", [unit]), ("subjects", [subject])):
        write_jsonl(root / (name + ".jsonl"), records)
    candidate = {
        "target_repo": "example/toy",
        "subject_id": subject["subject_id"],
        "action": "change",
        "status": "accepted",
        "statement": "Change local tests.",
        "rationale": "Upstream is unreleased.",
        "rationale_status": "stated",
        "explicit_reason_present": True,
        "statement_evidence": [{"source_id": sid, "quote": "Change local tests"}],
        "rationale_evidence": [{"source_id": sid, "quote": "upstream is unreleased"}],
        "attribution_evidence": [{"source_id": sid, "quote": "Change local tests"}],
    }
    return source, candidate


def test_local_reason_external_and_unresolved_candidates_are_kept(tmp_path, monkeypatch):
    source, candidate = extraction_input(tmp_path)
    import historykg.extract.stage as stage

    external = copy.deepcopy(candidate)
    external.update(
        target_repo="example/upstream",
        statement="Add query API.",
        action="add",
        rationale=None,
        rationale_status="not_stated",
        explicit_reason_present=False,
        rationale_evidence=[],
    )
    unknown = {**candidate, "subject_id": "not-in-catalog"}
    bad = {
        **candidate,
        "statement_evidence": [{"source_id": source["source_id"], "quote": "missing text"}],
    }
    monkeypatch.setattr(
        stage,
        "run_request",
        lambda request, **_: {
            "run_id": request["run_id"],
            "status": "ok",
            "new_requests": 0,
            "parsed": {"candidates": [candidate, external, unknown, bad]},
        },
    )
    result = run_extract_stage(tmp_path, config={}, budget={})
    assert result["status"] == "partial" and result["counts"]["decisions"] == 1
    decisions = read_jsonl(tmp_path / "p4/decisions.jsonl")
    assert decisions[0]["rationale_status"] == "stated"
    assert decisions[0]["rationale_evidence_ids"]
    resolutions = [x["resolution"] for x in read_jsonl(tmp_path / "p4/candidates.jsonl")]
    assert resolutions == [
        "accepted_record",
        "external_project",
        "unresolved_subject",
        "invalid_evidence",
    ]
    for item in read_jsonl(tmp_path / "p4/evidence.jsonl"):
        assert source["text"][item["start"] : item["end"]] == item["quote"]
    first = (tmp_path / "p4/decisions.jsonl").read_bytes()
    run_extract_stage(tmp_path, config={}, budget={})
    assert (tmp_path / "p4/decisions.jsonl").read_bytes() == first


def test_explicit_reason_cannot_be_null_and_no_reason_is_preserved(tmp_path):
    _, candidate = extraction_input(tmp_path)
    candidate.update(rationale=None, rationale_status="not_stated", rationale_evidence=[])
    with pytest.raises(ValidationError, match="明示理由"):
        Candidate.model_validate(candidate)
    candidate["explicit_reason_present"] = False
    assert Candidate.model_validate(candidate).rationale is None


@pytest.mark.parametrize("blank", ["", " ", "\n\t"])
def test_extraction_rejects_blank_statement_rationale_and_evidence(tmp_path, blank):
    _, candidate = extraction_input(tmp_path)
    with pytest.raises(ValidationError, match="statement"):
        Candidate.model_validate({**candidate, "statement": blank})
    with pytest.raises(ValidationError, match="rationale"):
        Candidate.model_validate({**candidate, "rationale": blank})
    with pytest.raises(ValidationError, match="quote"):
        Quote.model_validate({"source_id": "s", "quote": blank})


def test_blocked_extraction_is_not_actual_llm_success(tmp_path, monkeypatch):
    extraction_input(tmp_path)
    import historykg.extract.stage as stage

    monkeypatch.setattr(
        stage,
        "run_request",
        lambda request, **_: {"run_id": request["run_id"], "status": "blocked", "error": "budget"},
    )
    result = run_extract_stage(tmp_path, config={}, budget={})
    assert result["status"] == "blocked"
    assert not result["usage"]["actual_llm_extraction"]
    assert read_jsonl(tmp_path / "p4/failures.jsonl")[0]["reason"] == "budget"


def test_prompt_v2_and_unit_ids_filter(tmp_path, monkeypatch):
    import historykg.extract.stage as stage

    extraction_input(tmp_path)
    units = read_jsonl(tmp_path / "source_units.jsonl")
    write_jsonl(tmp_path / "source_units.jsonl", [units[0], {**units[0], "unit_id": "u_skip"}])
    seen_versions = []
    seen_units = []

    def fake_run(request, **_):
        seen_versions.append(request["prompt_version"])
        seen_units.append(request["output_directory"])
        return {
            "run_id": request["run_id"],
            "status": "ok",
            "new_requests": 0,
            "parsed": {"candidates": []},
        }

    monkeypatch.setattr(stage, "run_request", fake_run)
    res = run_extract_stage(
        tmp_path,
        config={"prompt_version": "v2", "unit_ids": ["u"]},
        budget={},
    )
    assert seen_versions == [stage.PROMPT_VERSION_V2]
    cov = read_jsonl(res["artifacts"]["coverage"])
    assert len(cov) == 1 and cov[0]["unit_id"] == "u"


def test_utf8_chunk_recovery_preserves_offsets_and_budget(tmp_path, monkeypatch):
    import json

    import historykg.extract.stage as stage

    _, candidate = extraction_input(tmp_path)
    text = "Change local tests because upstream is unreleased." + "🙂" * 3900
    source = make_source(dataset_id="dev", repo="example/toy", kind="pr_body",
                         url="https://example.invalid/pr/2", origin_key="long",
                         text=text, retrieved_at="2026-10-30T00:00:00Z")
    write_jsonl(tmp_path / "sources.jsonl", [source])
    units = read_jsonl(tmp_path / "source_units.jsonl")
    units[0]["source_ids"] = [source["source_id"]]
    write_jsonl(tmp_path / "source_units.jsonl", units)
    for field in ["statement_evidence", "rationale_evidence", "attribution_evidence"]:
        candidate[field][0]["source_id"] = source["source_id"]
    spans = []
    ledger = {"max_requests": 10}

    def capture(request, budget, validator):
        assert budget is ledger
        payload = json.loads(request["body"]["messages"][1]["content"])
        span = payload["sources"][0]
        assert text[span["start"]:span["end"]] == span["text"]
        spans.append(span)
        parsed = {"candidates": [candidate] if span["start"] == 0 else []}
        validator(parsed)
        return {"run_id": request["run_id"], "status": "ok", "parsed": parsed}

    monkeypatch.setattr(stage, "run_request", capture)
    cfg = {"max_input_bytes": 14000, "prompt_version": "v2"}
    estimate = stage.estimate_extract(tmp_path, config=cfg)
    result = run_extract_stage(tmp_path, config=cfg, budget=ledger)
    assert len(spans) == estimate["initial_requests"] > 1
    assert spans[0]["start"] == 0 and spans[-1]["end"] == len(text)
    assert all(b["start"] <= a["end"] for a, b in zip(spans, spans[1:], strict=False))
    assert result["counts"]["decisions"] == 1
    assert result["prompt_version"] == stage.PROMPT_VERSION_V2


def test_no_request_for_oversized_or_empty_inputs(tmp_path, monkeypatch):
    import historykg.extract.stage as stage

    extraction_input(tmp_path)
    monkeypatch.setattr(stage, "run_request", lambda *_a, **_kw: pytest.fail("unexpected call"))
    result = run_extract_stage(tmp_path, config={"max_input_bytes": 1}, budget={})
    assert result["gaps"][0]["reason"] == "input_too_large"
    units = read_jsonl(tmp_path / "source_units.jsonl")
    units[0]["source_ids"] = []
    write_jsonl(tmp_path / "source_units.jsonl", units)
    result = run_extract_stage(tmp_path, config={}, budget={})
    assert result["status"] == "failed"
    assert result["gaps"][0]["reason"] == "empty_input"


@pytest.mark.parametrize("error,category", [
    ("ReadTimeout","timeout"), ("invalid_evidence source=x", "invalid_evidence"),
    ("output_schema unexpected fields","validation"),
])
def test_extraction_classifies_final_attempt(tmp_path, monkeypatch, error, category):
    import historykg.extract.stage as stage

    extraction_input(tmp_path)
    monkeypatch.setattr(stage, "run_request", lambda req, **_: {
        "status":"failed", "run_id":req["run_id"], "attempts":[{"error":error}],
    })
    result = run_extract_stage(tmp_path, config={}, budget={})
    assert result["gaps"][0]["category"] == category


def test_subset_cannot_replace_a_different_cohort(tmp_path, monkeypatch):
    import historykg.extract.stage as stage

    extraction_input(tmp_path)
    unit = read_jsonl(tmp_path / "source_units.jsonl")[0]
    other = dict(unit, unit_id="v", completeness="unread", missing_parts=["body"])
    write_jsonl(tmp_path / "source_units.jsonl", [unit, other])
    monkeypatch.setattr(stage, "run_request", lambda req, **_: {
        "run_id": req["run_id"], "status": "ok", "parsed": {"candidates": []},
    })
    config = {"unit_ids": ["u"]}
    result = run_extract_stage(tmp_path, config=config, budget={})
    original = (tmp_path / "p4/result.json").read_bytes()
    with pytest.raises(ValueError, match="unit_ids"):
        run_extract_stage(tmp_path, config={"unit_ids": ["v"]}, budget={})
    assert (tmp_path / "p4/result.json").read_bytes() == original
    assert result["status"] == "ok"
    assert stage.estimate_extract(tmp_path, config=config)["discussion_units"] == 1


@pytest.mark.parametrize("selection", [[], ["typo"], ["u", "u"], "u"])
def test_bad_filter_never_falls_back_to_full_run(tmp_path, monkeypatch, selection):
    import historykg.extract.stage as stage

    extraction_input(tmp_path)
    monkeypatch.setattr(stage, "run_request", lambda *_a, **_kw: pytest.fail("unexpected call"))
    cfg = {"unit_ids": selection}
    with pytest.raises(ValueError, match="unit_ids"):
        stage.estimate_extract(tmp_path, config=cfg)
    with pytest.raises(ValueError, match="unit_ids"):
        run_extract_stage(tmp_path, config=cfg, budget={})
    assert not (tmp_path / "p4").exists()


def test_recovery_retries_only_timeout_with_original_budget(tmp_path, monkeypatch):
    import json
    from functools import partial
    from pathlib import Path

    import httpx

    from historykg.extract import recovery, stage
    from historykg.llm.gateway import run_request

    _, candidate = extraction_input(tmp_path)
    unit = read_jsonl(tmp_path / "source_units.jsonl")[0]
    write_jsonl(tmp_path / "source_units.jsonl", [dict(unit, unit_id=i) for i in "abc"])
    calls = []

    def handler(request):
        calls.append(request.content)
        if len(calls) == 2:
            raise httpx.ReadTimeout("simulated timeout")
        value = {"unexpected": True} if len(calls) == 3 else {"candidates": [candidate]}
        return httpx.Response(200, json={
            "model": "deepseek-flash",
            "usage": {"prompt_tokens": 10, "completion_tokens": 8},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}],
        })

    fake = partial(run_request, transport=httpx.MockTransport(handler))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "offline-test")
    monkeypatch.setattr(stage, "run_request", fake)
    monkeypatch.setattr(recovery, "run_request", fake)
    cfg = {"max_retries": 0, "prompt_version": "v2"}
    ledger = {"ledger_path": str(tmp_path / "ledger.sqlite3"), "approved_cny": 10}
    first = run_extract_stage(tmp_path, config=cfg, budget=ledger)
    assert first["status"] == "partial" and len(calls) == 3
    files = {p: p.read_bytes() for p in (tmp_path / "p4").iterdir()}
    plan = recovery.recover_extraction(tmp_path, config=cfg)
    assert plan["plan"] == {"chunks": 3, "cached_ok": 1, "retryable": 1, "permanent_failures": 1}
    assert not plan["executed"] and len(calls) == 3
    with pytest.raises(ValueError, match="配置"):
        recovery.recover_extraction(tmp_path, config={**cfg, "prompt_version": "v1"}, budget=ledger)
    wrong = tmp_path / "other.db"
    wrong.touch()
    with pytest.raises(ValueError, match="账本"):
        recovery.recover_extraction(tmp_path, config=cfg, budget={**ledger, "ledger_path": wrong})
    retried = recovery.recover_extraction(tmp_path, config=cfg, budget=ledger)["result"]
    assert retried["status"] == "partial"
    assert retried["usage"]["new_model_requests"] == 1
    assert retried["usage"]["charged_upper_cny"] > 0
    assert len(calls) == 4 and calls[3] == calls[1]
    decisions = read_jsonl(Path(retried["artifacts"]["decisions"]))
    assert sorted(row["unit_id"] for row in decisions) == ["a", "b"]
    assert all(p.read_bytes() == data for p, data in files.items())
    assert not recovery.recover_extraction(tmp_path, config=cfg, budget=ledger)["executed"]
    assert len(calls) == 4


def test_extract_skips_single_http_400_unit_and_completes_partial(tmp_path, monkeypatch):
    import json
    from functools import partial

    import httpx

    from historykg.extract import stage
    from historykg.llm.gateway import OPENAI_COMPATIBLE, run_request, runtime_api_key

    _, candidate = extraction_input(tmp_path)
    unit = read_jsonl(tmp_path / "source_units.jsonl")[0]
    write_jsonl(tmp_path / "source_units.jsonl", [dict(unit, unit_id=f"u{i}") for i in range(1, 6)])
    calls = []

    def handler(request):
        calls.append(request.content)
        if len(calls) == 1:
            return httpx.Response(400, json={"error": {"message": "bad unit payload"}})
        return httpx.Response(200, json={
            "model": "deepseek-chat",
            "usage": {"prompt_tokens": 12, "completion_tokens": 9},
            "choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({"candidates": [candidate]})},
            }],
        })

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(
        stage, "run_request", partial(run_request, transport=httpx.MockTransport(handler))
    )
    cfg = {
        "provider": OPENAI_COMPATIBLE,
        "base_url": "https://api.deepseek.com/v1",
        "model_id": "deepseek-chat",
        "max_retries": 0,
    }
    ledger = {"ledger_path": str(tmp_path / "ledger.sqlite3"), "mode": "provider_balance"}
    with runtime_api_key("test-key"):
        result = run_extract_stage(tmp_path, config=cfg, budget=ledger)
    assert len(calls) == 5
    assert result["status"] == "partial"
    assert result["usage"]["actual_llm_extraction"] is True
    assert result["usage"]["successful_extraction_chunks"] == 4
    assert result["counts"]["failed_chunks_or_candidates"] == 1
    failures = read_jsonl(tmp_path / "p4/failures.jsonl")
    assert len(failures) == 1
    assert failures[0]["unit_id"] == "u1"
    assert failures[0]["status"] == "failed"
    assert failures[0]["category"] == "http"


@pytest.mark.parametrize("auth_status", [401, 403])
def test_extract_blocks_immediately_on_auth_rejection(tmp_path, monkeypatch, auth_status):
    from functools import partial

    import httpx

    from historykg.extract import stage
    from historykg.llm.gateway import OPENAI_COMPATIBLE, run_request, runtime_api_key

    extraction_input(tmp_path)
    unit = read_jsonl(tmp_path / "source_units.jsonl")[0]
    write_jsonl(tmp_path / "source_units.jsonl", [dict(unit, unit_id=f"u{i}") for i in range(1, 4)])
    calls = []

    def handler(request):
        calls.append(request.content)
        return httpx.Response(auth_status, json={"error": {"message": "unauthorized"}})

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(
        stage, "run_request", partial(run_request, transport=httpx.MockTransport(handler))
    )
    cfg = {
        "provider": OPENAI_COMPATIBLE,
        "base_url": "https://api.deepseek.com/v1",
        "model_id": "deepseek-chat",
        "max_retries": 0,
    }
    ledger = {"ledger_path": str(tmp_path / "ledger.sqlite3"), "mode": "provider_balance"}
    with runtime_api_key("bad-key"):
        result = run_extract_stage(tmp_path, config=cfg, budget=ledger)
    assert len(calls) == 1
    assert result["status"] == "blocked"
    assert result["error"]["code"] == "provider_auth_failed"
    assert result["usage"]["actual_llm_extraction"] is False
