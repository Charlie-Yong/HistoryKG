"""No paid calls: exercise billing concurrency, failure traces and private isolation."""

import concurrent.futures
import datetime as dt
import json
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from historykg.llm import BudgetLedger, answer_question, prepare_request, run_request
from historykg.llm.answer import AnswerOutput, render_context
from historykg.llm.budget import BudgetBlocked
from historykg.llm.gateway import save_json


def reserve_worker(path, index):
    ledger = BudgetLedger(path, 10)
    try:
        ledger.reserve(str(index), "extract", "data", 6_000_000)
        return "reserved"
    except BudgetBlocked:
        return "blocked"


def test_budget_is_shared_across_processes_and_not_resettable(tmp_path):
    path = str(tmp_path / "budget.sqlite3")
    BudgetLedger(path, 10)
    with concurrent.futures.ProcessPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(reserve_worker, [path] * 3, range(3)))
    assert results.count("reserved") == 1
    assert BudgetLedger(path, 10).snapshot()["remaining_cny"] == 4
    with pytest.raises(ValueError, match="已固定"):
        BudgetLedger(path, 20)


def prepared(tmp_path, **kwargs):
    return prepare_request(
        task=kwargs.pop("task", "extract"),
        dataset_id=kwargs.pop("dataset_id", "data1"),
        payload={"text": "🙂"},
        config=kwargs.pop("config", {"max_output_tokens": 30, "max_retries": 2}),
        prompt="Return JSON.",
        prompt_version="p1",
        output_schema={
            "type": "object",
            "required": ["ok"],
            "properties": {"ok": {"type": "boolean"}},
            "additionalProperties": False,
        },
        output_root=kwargs.pop("output_root", tmp_path / "output"),
        **kwargs,
    )


def budget(tmp_path):
    return {"ledger_path": str(tmp_path / "budget.sqlite3"), "approved_cny": 10}


def response(value, *, finish="stop", tokens=12):
    return httpx.Response(
        200,
        json={
            "model": "deepseek-flash",
            "usage": {
                "prompt_tokens": tokens,
                "completion_tokens": 8,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
            "choices": [{"finish_reason": finish, "message": {"content": json.dumps(value)}}],
        },
    )


def test_truncated_http_success_is_failed_attempt_and_billed_before_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret-never-serialize")
    monkeypatch.setattr("historykg.llm.gateway.now", lambda: "2026-10-30T01:30:00Z")
    seen = []

    def handler(request):
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        seen.append(body)
        return response({"ok": True}, finish="length" if len(seen) == 1 else "stop")

    req = prepared(tmp_path)
    result = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(handler))
    assert result["status"] == "ok"
    assert [a["status"] for a in result["attempts"]] == ["failed", "ok"]
    assert result["usage"]["prompt_tokens"] == 24
    assert result["usage"]["charged_upper_cny"] == (24 * 2 + 16 * 8) / 1_000_000
    cached = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(handler))
    assert cached["cache_hit"] and cached["new_requests"] == 0 and len(seen) == 2
    assert "test-secret-never-serialize" not in "".join(
        p.read_text() for p in Path(req["output_directory"]).rglob("*.json")
    )


def test_budget_blocks_before_network_and_timeout_keeps_bound(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    req = prepared(tmp_path, config={"max_output_tokens": 100, "max_retries": 0})
    calls = []

    def broken(request):
        calls.append(1)
        raise httpx.ReadTimeout("unknown outcome")

    result = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(broken))
    assert result["status"] == "failed" and result["budget"]["states"]["uncertain"]["attempts"] == 1
    small = {"ledger_path": str(tmp_path / "small.sqlite3"), "approved_cny": 0.000001}
    denied = run_request(
        prepared(tmp_path / "other"), budget=small, transport=httpx.MockTransport(broken)
    )
    assert denied["status"] == "blocked" and len(calls) == 1


@pytest.mark.parametrize("failure", ["ReadTimeout", "ConnectError", 429, 501])
def test_transient_gateway_failure_reopens_legacy_cache_and_preserves_bill(
    tmp_path, monkeypatch, failure,
):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    req = prepared(tmp_path, config={"max_retries": 0})

    def broken(_):
        if isinstance(failure, int):
            return httpx.Response(failure)
        raise getattr(httpx, failure)("unknown outcome")

    first = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(broken))
    assert first["status"] == "failed"
    old = first["attempts"][0]
    old.pop("transient", None)
    directory = Path(req["output_directory"])
    save_json(directory / "result.json", first)
    save_json(directory / "attempts/0/record.json", old)

    transport = httpx.MockTransport(lambda _: response({"ok": True}))
    second = run_request(req, budget=budget(tmp_path), transport=transport)
    assert second["status"] == "ok" and not second["cache_hit"] and second["new_requests"] == 1
    assert second["attempts"][0] == old
    assert [a["attempt_id"].rsplit(":", 1)[-1] for a in second["attempts"]] == ["0", "1"]
    assert second["budget"]["states"]["uncertain"]["charged_micro_cny"] == old["charged_micro_cny"]
    assert run_request(req, budget=budget(tmp_path), transport=transport)["cache_hit"]


def test_gateway_retry_after_http_date_delays_next_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    monkeypatch.setattr("historykg.llm.gateway.time.time", lambda: 1_800_000_000)
    waits = []
    monkeypatch.setattr("historykg.llm.gateway.time.sleep", waits.append)
    date = dt.datetime.fromtimestamp(1_800_000_004, dt.UTC)
    replies = iter([
        httpx.Response(429, headers={"Retry-After": format_datetime(date, usegmt=True)}),
        response({"ok": True}),
    ])
    result = run_request(
        prepared(tmp_path), budget=budget(tmp_path),
        transport=httpx.MockTransport(lambda _: next(replies)),
    )
    assert result["status"] == "ok"
    assert waits == [4]


@pytest.mark.parametrize(("body", "code"), [
    ([], "invalid_response_object"),
    ({"usage": []}, "invalid_response_usage"),
    ({"choices": {}}, "invalid_response_choices"),
    ({"choices": []}, "invalid_response_choices"),
    ({"choices": [False]}, "invalid_response_choices"),
    ({"choices": [{"message": []}]}, "invalid_response_message"),
])
def test_gateway_bills_malformed_2xx_without_raising(tmp_path, monkeypatch, body, code):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    req = prepared(tmp_path, config={"max_retries": 0})
    transport = httpx.MockTransport(lambda _: httpx.Response(201, json=body))
    result = run_request(req, budget=budget(tmp_path), transport=transport)
    assert result["status"] == "failed"
    assert result["attempts"][0]["error"] == code
    assert result["budget"]["states"]["uncertain"]["charged_micro_cny"] > 0
    assert run_request(req, budget=budget(tmp_path), transport=transport)["cache_hit"]


def test_missing_key_and_401_do_not_trigger_retry(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    req = prepared(tmp_path)
    assert run_request(req, budget=budget(tmp_path))["status"] == "blocked"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    result = run_request(
        req,
        budget=budget(tmp_path),
        transport=httpx.MockTransport(lambda _: httpx.Response(401, json={})),
    )
    assert result["status"] == "failed" and len(result["attempts"]) == 1


def test_private_roots_and_configuration_change_cache_identity(tmp_path):
    with pytest.raises(ValueError, match="private_test"):
        prepared(tmp_path, task="reference")
    with pytest.raises(ValueError, match="生产任务"):
        prepared(tmp_path, task="extract", output_root=tmp_path / "private_test")
    private = prepared(tmp_path, task="judge", output_root=tmp_path / "private_test")
    # Windows can represent the same physical directory with an extended path prefix.
    directory = Path(private["output_directory"])
    assert directory.parent.name == "judge"
    assert directory.parents[2].samefile(tmp_path / "private_test")
    a = prepared(tmp_path)
    b = prepared(tmp_path, config={"thinking": "enabled", "max_output_tokens": 30})
    c = prepared(tmp_path, dataset_id="data2")
    d = prepared(tmp_path, repeat_index=1)
    assert len({r["run_id"] for r in (a, b, c, d)}) == 4


def test_interrupted_worker_consumes_retry_and_keeps_unknown_bill(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    req = prepared(tmp_path)
    settings = budget(tmp_path)
    ledger = BudgetLedger(settings["ledger_path"], settings["approved_cny"])
    upper = req["input_token_upper_bound"] * 2 + req["body"]["max_tokens"] * 8
    ledger.reserve(req["run_id"] + ":0", "extract", "data1", upper)
    calls = []

    def handler(_):
        calls.append(1)
        return response({"ok": True})

    result = run_request(req, budget=settings, transport=httpx.MockTransport(handler))
    assert result["status"] == "ok" and len(calls) == 1
    assert result["attempts"][0]["error"] == "interrupted_before_attempt_record"
    assert result["usage"]["actual_requests"] == 2 and result["new_requests"] == 1
    assert ledger.snapshot()["states"]["uncertain"]["charged_micro_cny"] == upper


def test_same_run_lock_does_not_overwrite_active_result(tmp_path, monkeypatch):
    from historykg.llm.gateway import _run_lock

    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    req = prepared(tmp_path)
    with _run_lock(Path(req["output_directory"])) as acquired:
        assert acquired
        blocked = run_request(req, budget=budget(tmp_path))
    assert blocked["error"] == "same_run_in_progress"
    assert not (Path(req["output_directory"]) / "result.json").exists()


@pytest.mark.parametrize("task", ["extract", "answer", "reference", "judge"])
def test_four_tasks_use_isolated_gateway_records(tmp_path, monkeypatch, task):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    root = tmp_path / ("private_test" if task in {"reference", "judge"} else "production")
    req = prepared(tmp_path, task=task, output_root=root)
    result = run_request(
        req,
        budget=budget(tmp_path),
        transport=httpx.MockTransport(lambda _: response({"ok": True})),
    )
    assert result["status"] == "ok"
    assert (Path(req["output_directory"]) / "attempts/0/response.json").is_file()


def test_deep_unicode_gateway_cache_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "offline-test")
    root = tmp_path / ("深层缓存" * 16) / ("模型记录" * 15)
    calls = []

    def handler(request):
        calls.append(request.content)
        return response({"ok": True})

    for cached in (False, True):
        req = prepared(tmp_path, output_root=root)
        result = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(handler))
        assert result["status"] == "ok" and result["cache_hit"] is cached
        assert (Path(req["output_directory"]) / "attempts/0/response.json").is_file()
    assert len(calls) == 1


def test_final_context_clips_at_complete_boundary_with_real_offsets():
    item = {
        "source_id": "s",
        "start": 20,
        "end": 20 + len("One sentence. " * 20),
        "quote": "One sentence. " * 20,
    }
    rendered = render_context([item, item], max_characters=150)
    assert rendered["characters"] <= 150
    assert len(rendered["fragments"]) == 1
    visible = rendered["fragments"][0]
    assert visible["quote"].endswith(". ")
    assert visible["end"] == visible["start"] + len(visible["quote"])
    assert visible["end"] < item["end"]


@pytest.mark.parametrize("blank", ["", " ", "\n\t"])
def test_answer_output_rejects_blank_claims_gaps_and_evidence(blank):
    quote = {"source_id": "s", "quote": "visible text"}
    with pytest.raises(ValidationError, match="text"):
        AnswerOutput.model_validate(
            {"claims": [{"text": blank, "evidence": [quote]}], "gaps": []}
        )
    with pytest.raises(ValidationError, match="quote"):
        AnswerOutput.model_validate(
            {"claims": [{"text": "claim", "evidence": [{**quote, "quote": blank}]}], "gaps": []}
        )
    with pytest.raises(ValidationError, match="gaps"):
        AnswerOutput.model_validate({"claims": [], "gaps": [blank]})


def test_answer_only_returns_cited_claims_and_no_free_summary(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    import historykg.llm.answer as module

    original = module.run_request
    outputs = [
        {"claims": [{"text": "Invented", "evidence": []}], "gaps": []},
        {
            "claims": [
                {"text": "Local change", "evidence": [{"source_id": "s", "quote": "🙂 kept."}]}
            ],
            "gaps": [],
        },
    ]

    def handler(_):
        return response(outputs.pop(0))

    monkeypatch.setattr(
        module,
        "run_request",
        lambda request, **kwargs: original(
            request, **kwargs, transport=httpx.MockTransport(handler)
        ),
    )
    text = "🙂 kept."
    result = answer_question(
        dataset_id="data1",
        repo="example/toy",
        question="What changed?",
        context=[{"source_id": "s", "start": 40, "end": 40 + len(text), "quote": text}],
        config={"output_root": tmp_path / "runs"},
        budget=budget(tmp_path),
    )
    assert result["status"] == "ok" and len(result["claims"]) == 1
    assert "summary" not in result and "answer" not in result
    assert result["evidence"][0]["start"] == 40
    assert result["usage"]["actual_requests"] == 2


def test_answer_does_not_publish_blank_model_claims(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    import historykg.llm.answer as module

    original = module.run_request
    outputs = [
        {
            "claims": [{"text": " ", "evidence": [{"source_id": "s", "quote": "visible"}]}],
            "gaps": [],
        }
    ] * 3

    def handler(_):
        return response(outputs.pop(0))

    monkeypatch.setattr(
        module,
        "run_request",
        lambda request, **kwargs: original(
            request, **kwargs, transport=httpx.MockTransport(handler)
        ),
    )
    text = "visible"
    result = answer_question(
        dataset_id="data1",
        repo="example/toy",
        question="What changed?",
        context=[{"source_id": "s", "start": 0, "end": len(text), "quote": text}],
        config={"output_root": tmp_path / "runs", "max_retries": 2},
        budget=budget(tmp_path),
    )
    assert result["status"] == "error"
    assert result["claims"] == []
    assert result["usage"]["actual_requests"] == 3


def test_provider_balance_pauses_and_can_resume_even_with_no_retry_slots(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    settings = {"ledger_path": str(tmp_path / "trial.sqlite3"), "mode": "provider_balance"}
    req = prepared(tmp_path, config={"max_output_tokens": 30, "max_retries": 0})
    calls = []

    def handler(_):
        calls.append(1)
        if len(calls) <= 2:
            return httpx.Response(402, json={"error": {"message": "Insufficient Balance"}})
        return response({"ok": True})

    transport = httpx.MockTransport(handler)
    for count in (1, 2):
        result = run_request(req, budget=settings, transport=transport)
        assert result["status"] == "blocked"
        assert result["error"] == "provider_balance_exhausted"
        assert len(calls) == count
        assert result["budget"]["states"]["rejected"]["attempts"] == count
        assert result["budget"]["charged_upper_cny"] == 0
        assert not (Path(req["output_directory"]) / "result.json").exists()
    result = run_request(req, budget=settings, transport=transport)
    assert result["status"] == "ok" and result["new_requests"] == 1
    assert result["budget"]["effective_cap_cny"] is None
    assert result["budget"]["charged_upper_cny"] > 0
    assert run_request(req, budget=settings, transport=transport)["cache_hit"]
    assert len(calls) == 3
    with pytest.raises(ValueError, match="已固定"):
        BudgetLedger(settings["ledger_path"], 20)


def test_bailian_answer_sends_configured_cap_and_uses_local_credentials(tmp_path, monkeypatch):
    from historykg.llm.gateway import BAILIAN_FLASH

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        '[model_providers.magpie]\nbase_url="http://127.0.0.1:1234/v1"\n'
        'experimental_bearer_token="test-only-local-token"\n'
    )
    req = prepared(tmp_path, task="answer", config={"route": BAILIAN_FLASH,
                   "thinking": "enabled", "reasoning_effort": "max", "max_output_tokens": 32768,
                   "timeout_seconds": 240, "max_retries": 0})

    def relay(request):
        assert str(request.url) == "http://127.0.0.1:1234/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-only-local-token"
        payload = json.loads(request.content)
        assert payload["max_tokens"] == 32768 and payload["model"] == BAILIAN_FLASH
        assert payload["enable_thinking"] and payload["reasoning_effort"] == "max"
        assert request.extensions["timeout"]["read"] == 240
        return response({"ok": True})

    result = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(relay))
    assert result["status"] == "ok"
    assert not any("test-only-local-token" in p.read_text()
                   for p in Path(req["output_directory"]).rglob("*.json"))


def test_openai_compatible_runtime_api_key_never_persists_to_disk(tmp_path, monkeypatch):
    from historykg.llm.gateway import OPENAI_COMPATIBLE, runtime_api_key

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    req = prepared(
        tmp_path,
        task="answer",
        config={
            "provider": OPENAI_COMPATIBLE,
            "base_url": "https://api.deepseek.com/v1",
            "model_id": "deepseek-chat",
            "max_output_tokens": 128,
            "max_retries": 0,
        },
    )
    assert "thinking" not in req["body"]
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return response({"ok": True})

    secret = "sk-never-write-to-disk-999"
    with runtime_api_key(secret):
        result = run_request(
            req,
            budget={"ledger_path": str(tmp_path / "trial.sqlite3"), "mode": "provider_balance"},
            transport=httpx.MockTransport(handler),
        )
    assert result["status"] == "ok"
    assert seen["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert seen["auth"] == f"Bearer {secret}"
    assert seen["body"]["model"] == "deepseek-chat"
    assert "thinking" not in seen["body"]
    for file in tmp_path.rglob("*"):
        if file.is_file():
            assert secret not in file.read_bytes().decode("utf-8", errors="ignore")


def test_bailian_december_route_forwards_1214_model_id(tmp_path, monkeypatch):
    from historykg.llm.gateway import BAILIAN_FLASH_1214

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text(
        '[model_providers.magpie]\nbase_url="http://127.0.0.1:1234/v1"\n'
        'experimental_bearer_token="test-only-local-token"\n'
    )
    req = prepared(
        tmp_path,
        task="answer",
        config={"route": BAILIAN_FLASH_1214, "thinking": "disabled", "max_retries": 0},
    )

    def relay(request):
        payload = json.loads(request.content)
        assert payload["model"] == BAILIAN_FLASH_1214
        assert payload["enable_thinking"] is False
        return response({"ok": True})

    result = run_request(req, budget=budget(tmp_path), transport=httpx.MockTransport(relay))
    assert result["status"] == "ok"


@pytest.mark.parametrize(
    "bad_status,expected_err",
    [
        (400, "http_400"),
        (403, "provider_auth_failed"),
        (404, "http_404"),
        (422, "http_422"),
    ],
)
def test_openai_compatible_400_and_403_not_cached_and_retry_after_key_fix(
    tmp_path, monkeypatch, bad_status, expected_err
):
    from historykg.llm.gateway import OPENAI_COMPATIBLE, runtime_api_key

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    req = prepared(
        tmp_path,
        task="answer",
        config={
            "provider": OPENAI_COMPATIBLE,
            "base_url": "https://api.deepseek.com/v1",
            "model_id": "deepseek-chat",
            "max_output_tokens": 128,
            "max_retries": 0,
        },
    )
    settings = {"ledger_path": str(tmp_path / "trial.sqlite3"), "mode": "provider_balance"}
    seen_auth = []

    def handler(request):
        auth = request.headers.get("authorization")
        seen_auth.append(auth)
        if auth == "Bearer bad-key":
            return httpx.Response(bad_status, json={"error": {"message": "rejected"}})
        return response({"ok": True})

    transport = httpx.MockTransport(handler)
    with runtime_api_key("bad-key"):
        first = run_request(req, budget=settings, transport=transport)
    assert first["status"] == "blocked"
    assert first["error"] == expected_err
    assert not (Path(req["output_directory"]) / "result.json").exists()

    with runtime_api_key("good-key"):
        second = run_request(req, budget=settings, transport=transport)
    assert second["status"] == "ok"
    assert second["new_requests"] == 1
    assert not second["cache_hit"]
    assert seen_auth == ["Bearer bad-key", "Bearer good-key"]


def test_missing_codex_config_returns_blocked_missing_api_key(tmp_path, monkeypatch):
    from historykg.llm.gateway import BAILIAN_FLASH

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "no-such-codex-home"))
    req = prepared(
        tmp_path,
        task="answer",
        config={"route": BAILIAN_FLASH, "thinking": "disabled", "max_retries": 0},
    )
    res = run_request(req, budget=budget(tmp_path))
    assert res["status"] == "blocked"
    assert res["error"] == "missing_api_key"
    assert res["new_requests"] == 0
