import json
from contextlib import nullcontext

import httpx
import pytest
import test_agent_tools
from test_agent_tools import DATASET, make_toolbox

from historykg.contracts import QueryRequest_v1
from historykg.llm import BudgetLedger, gateway
from historykg.query import service
from historykg.query.agent import (
    MAX_TOOL_CHARACTERS,
    CallTools,
    _execute_batch,
    _fold_repeated_quotes,
    investigate,
)

# Register the shared fixtures in this module.
frozen_agent_data = test_agent_tools.frozen_agent_data
toolbox = test_agent_tools.toolbox


def tools(*calls, thought="查证"):
    return {"action": "call_tools", "thought_summary": thought,
            "calls": [{"tool": name, "args": args} for name, args in calls]}


def answer(*passages, gaps=None):
    return {
        "action": "final_answer", "thought_summary": "整理证据",
        "claims": (
            [{"text": "冻结补丁写入新值。", "passages": list(passages)}] if passages else []
        ),
        "gaps": gaps or [],
    }


def payload(request):
    return json.loads(request["body"]["messages"][1]["content"])


def run(toolbox, tmp_path, script, max_steps=6):
    model_inputs = []

    def runner(request, *, budget, validator):
        state = payload(request)
        model_inputs.append(state)
        assert request["body"]["thinking"] == {"type": "enabled"}
        assert request["body"]["reasoning_effort"] == "low"
        assert request["config"]["max_input_bytes"] == 400_000
        parsed = next(script)(state)
        return {"status": "ok", "parsed": parsed, "run_id": request["run_id"],
                "new_requests": 1, "usage": {"prompt_tokens": 5, "completion_tokens": 2}}

    result = investigate(
        QueryRequest_v1(dataset_id=DATASET, question="时区改动是什么？"),
        toolbox, config={}, output_root=tmp_path, runner=runner, max_steps=max_steps,
    )
    return result, model_inputs


def test_multistep_agent_corrects_search_and_reads_graph_and_patch(toolbox, tmp_path):
    def retry_search(state):
        assert state["history"][-1]["results"][0]["items"] == []
        return tools(("search_graph", {"queries": ["timestamp"]}),
                     ("inspect_graph_entity", {"entity_refs": ["PR#7", "Issue#4"]}),
                     thought="换词并沿图核对相关提案")

    def inspect_patch(state):
        results = state["history"][-1]["results"]
        assert results[0]["items"][0]["ref"].startswith("PR#")
        assert any(row.get("edges") for row in results[1]["items"])
        return tools(("check_git_evidence", {"targets": ["PR#7"]}))

    def cite_patch(state):
        passage = next(row["passage"] for row in state["history"][-1]["results"][0]["items"]
                       if "diff --git" in row.get("passage", {}).get("quote", ""))
        return answer(passage["passage_id"])

    result, inputs = run(toolbox, tmp_path, iter([
        lambda _: tools(("search_graph", {"queries": ["no_such_term"]})),
        retry_search, inspect_patch, cite_patch,
    ]))
    assert len(inputs) == 4 and result["status"] == "ok"
    assert result["usage"]["prompt_tokens"] == 20 and result["usage"]["new_requests"] == 4
    assert result["paths"]
    trace = result["investigation_trace"]
    assert trace[1]["thought_summary"] == "换词并沿图核对相关提案"
    assert trace[1]["paths"] > 0 and trace[2]["new_evidence"] > 0
    eid, = result["claims"][0]["evidence_ids"]
    record = next(row for row in result["evidence"] if row["evidence_id"] == eid)
    source = toolbox.source_by_id[record["source_id"]]
    assert record["quote"] == source["text"][record["start"]:record["end"]]


def test_both_agents_can_cite_the_same_graphql_passage(frozen_agent_data, tmp_path):
    def lookup(state):
        assert "graphql" in state["inventory_scopes"]
        return tools(("list_project_inventory", {"scope": "graphql", "pattern": "Issue#4"}))

    def cite(state):
        part = state["history"][-1]["results"][0]["items"][0]["passage"]
        closers = json.loads(part["quote"])["closedByPullRequestsReferences"]
        assert closers["nodes"][0]["number"] == 7
        final = answer(part["passage_id"])
        final["claims"][0]["text"] = "Issue #4 的官方关闭记录列出了 PR #7。"
        return final

    citations = []
    for arm in ("text_agent", "kg_agent"):
        toolbox = make_toolbox(frozen_agent_data, arm)
        result, _ = run(toolbox, tmp_path / arm, iter([lookup, cite]))
        assert result["status"] == "ok"
        eid, = result["claims"][0]["evidence_ids"]
        proof = next(row for row in result["evidence"] if row["evidence_id"] == eid)
        citations.append((eid, proof["source_id"], proof["start"], proof["end"], proof["quote"]))
    assert citations[0] == citations[1]


def test_agent_repairs_invalid_number_once(toolbox, tmp_path):
    def corrected(state):
        assert "99999" in state["validation_feedback"]
        return answer(state["history"][-1]["results"][0]["items"][0]["passage"]["passage_id"])

    result, _ = run(toolbox, tmp_path, iter([
        lambda _: tools(("read_source", {"targets": ["File:src/clock.py"]})),
        lambda _: answer(99999),
        corrected,
    ]))
    assert result["status"] == "ok"
    retries = result["investigation_trace"][-1]["model_attempts"]
    assert len(retries) == 2 and "99999" in retries[0]["validation_error"]


def test_agent_forces_final_and_rejects_tools_in_final_round(toolbox, tmp_path):
    def forced(state):
        assert state["allowed_actions"] == ["final_answer"] and not state["tools"]
        return tools(("search_graph", {"queries": ["cache"]}))

    def repaired(state):
        assert "validation_feedback" in state
        return answer(gaps=["当前查阅范围内证据不足。"])

    result, _ = run(toolbox, tmp_path, iter([
        lambda _: tools(("search_graph", {"queries": ["cache"]})), forced, repaired,
    ]), max_steps=1)
    assert result["status"] == "empty"
    assert result["investigation_trace"][-1]["forced_final"]
    assert len(result["investigation_trace"][-1]["model_attempts"]) == 2


def test_text_agent_prompt_and_validation_hide_graph_tool(frozen_agent_data, tmp_path):
    toolbox = make_toolbox(frozen_agent_data, "text_agent")

    def first(state):
        assert "inspect_graph_entity" not in state["tools"]
        assert "decisions" not in state["inventory_scopes"]
        return tools(("inspect_graph_entity", {"entity_refs": ["PR#7"]}))

    def repaired(state):
        assert "未开放" in state["validation_feedback"]
        return answer(gaps=["没有已读证据。"])

    result, _ = run(toolbox, tmp_path, iter([first, repaired]))
    assert result["system"] == "A" and not result["paths"]
    assert not result["investigation_trace"][0]["tool_calls"]


def test_page_continuation_limits_output_and_hidden_ids_cannot_be_cited(toolbox, tmp_path):
    def cite_unseen(state):
        results = state["history"][-1]["results"]
        assert len(gateway.canonical(results)) <= MAX_TOOL_CHARACTERS
        result = results[0]
        assert "continuation" in result
        visible = {row["passage"]["passage_id"] for row in result["items"] if "passage" in row}
        hidden = next(part["passage_id"] for part in toolbox.evidence_pool if part["passage_id"]
                      not in visible and part["kind"] == "review_comment")
        return answer(hidden)

    def continue_reading(state):
        assert "未出现在" in state["validation_feedback"]
        token = state["history"][-1]["results"][0]["continuation"]
        return tools(("read_source", {"continuation": token}))

    def final(state):
        result = state["history"][-1]["results"][0]
        quote = next(row["passage"] for row in result["items"] if row.get("passage", {})
                     .get("kind") == "review_comment")
        return answer(quote["passage_id"])

    result, _ = run(toolbox, tmp_path, iter([
        lambda _: tools(("read_source", {"targets": ["PR#7"], "max_chars_per_target": 65000}),
                        *[("search_graph", {"queries": ["cache"]})] * 3),
        cite_unseen, continue_reading, final,
    ]))
    assert result["status"] == "ok"


def test_large_aggregate_keeps_graph_and_pages_each_quote_once(toolbox, monkeypatch):
    graph = {"graph_nodes": [{"label": "图" * 35000}], "graph_edges": [{"type": "Imports"}]}
    proofs = [{"passage_id": i, "quote": "证" * 3000} for i in range(6)]
    raw = {"view": "aggregate", "items": [{**graph, "passages": proofs}]}
    monkeypatch.setattr(toolbox, "execute", lambda tool, args: raw)
    args = {"entity_refs": ["File:src/clock.py"], "view": "aggregate"}
    continuations = {}
    seen = []
    for step in (1, 2):
        batch = CallTools.model_validate(tools(("inspect_graph_entity", args)))
        results, calls = _execute_batch(batch, toolbox, step, continuations)
        assert len(gateway.canonical(results)) <= MAX_TOOL_CHARACTERS
        result = results[0]
        if step == 1:
            assert result["items"][0] == graph and calls[0]["graph_edges"] == 1
            args = {"continuation": result["continuation"]}
        else:
            assert "continuation" not in result and calls[0]["graph_edges"] == 0
        seen.extend(row["passage"] for row in result["items"] if "passage" in row)
    assert seen == proofs == raw["items"][0]["passages"]


def test_parallel_git_and_aggregate_show_graph_before_detail_page(toolbox, monkeypatch):
    graph = {"entity": "Release:1.1", "graph_nodes": [{"label": "图" * 8000}],
             "graph_edges": [{"type": "MergedAs"}]}
    details = [{"title": "题" * 18000}]
    proof = {"passage_id": 1, "quote": "引文"}

    def execute(tool, args):
        if tool == "check_git_evidence":
            return {"items": [{"git": "录" * 12000}]}
        item = {**graph, "pull_requests": details, "passages": [proof]}
        return {"view": "aggregate", "items": [item]}

    monkeypatch.setattr(toolbox, "execute", execute)
    action = CallTools.model_validate(tools(
        ("check_git_evidence", {}), ("check_git_evidence", {}),
        ("inspect_graph_entity", {"view": "aggregate"}),
    ))
    continuations = {}
    results, calls = _execute_batch(action, toolbox, 1, continuations)
    assert len(gateway.canonical(results)) <= MAX_TOOL_CHARACTERS
    assert results[2]["items"] == [graph]
    assert calls[2]["has_more"] and calls[2]["passages"] == 0 and calls[2]["graph_edges"] == 1
    token = results[2]["continuation"]
    more = CallTools.model_validate(tools(("inspect_graph_entity", {"continuation": token})))
    results, calls = _execute_batch(more, toolbox, 2, continuations)
    assert results[0]["items"][0]["pull_requests"] == details
    assert results[0]["items"][1]["passage"] == proof
    assert calls[0]["passages"] == 1 and not calls[0].get("has_more")


def test_trace_distinguishes_more_prs_from_end_of_aggregate(toolbox, monkeypatch):
    def execute(tool, args):
        return {"view": "aggregate", "items": [{"next_offset": None if args.get("offset") else 12}]}

    monkeypatch.setattr(toolbox, "execute", execute)
    batch = CallTools.model_validate(tools(
        ("inspect_graph_entity", {"view": "aggregate"}),
        ("inspect_graph_entity", {"view": "aggregate", "offset": 12}),
    ))
    _, calls = _execute_batch(batch, toolbox, 1, {})
    assert calls[0]["has_more"] and not calls[1].get("has_more")


@pytest.mark.parametrize("size", [15_000, 50_000])
def test_oversized_tool_row_continuation_advances(toolbox, monkeypatch, size):
    following = {"ref": "PR#7"}
    oversized = {"description": "证" * size}
    next_offsets = {"PR#7": 60_000}

    def execute(tool, args):
        if tool == "read_source":
            return {"items": [oversized, following], "next_offsets": next_offsets}
        return {"items": []}

    monkeypatch.setattr(toolbox, "execute", execute)
    batch = CallTools.model_validate(tools(
        ("read_source", {"targets": ["PR#7"]}), *[("search_graph", {})] * 3,
    ))
    continuations = {}
    results, _ = _execute_batch(batch, toolbox, 1, continuations)
    first = results[0]
    assert len(gateway.canonical(results)) <= MAX_TOOL_CHARACTERS
    if size < MAX_TOOL_CHARACTERS:
        assert first["items"] == [oversized]
    else:
        assert first["next_offsets"] == next_offsets
    token = first["continuation"]
    assert continuations[token][2] == 1
    continuation = CallTools.model_validate(tools(("read_source", {"continuation": token})))
    results, _ = _execute_batch(continuation, toolbox, 2, continuations)
    assert results[0]["items"] == [following] and results[0]["next_offsets"] == next_offsets


@pytest.mark.parametrize("recovers", [True, False])
def test_agent_retries_timeout_once_with_shared_ledger(toolbox, tmp_path, monkeypatch, recovers):
    monkeypatch.setattr(gateway, "bailian_connection", lambda: ("http://localhost/model", {}))
    calls = []

    def handler(request):
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"])
        calls.append(state)
        if len(calls) == 1 or not recovers:
            raise httpx.ReadTimeout("provider may have charged")
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer())}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
        })

    ledger = tmp_path / "budget.sqlite3"
    transport = httpx.MockTransport(handler)

    def runner(request, *, budget, validator):
        return gateway.run_request(request, budget=budget, transport=transport, validator=validator)

    result = investigate(
        QueryRequest_v1(dataset_id=DATASET, question="冻结说明？"),
        toolbox, config={"budget": {"ledger_path": ledger}}, output_root=tmp_path / "runs",
        runner=runner, max_steps=1,
    )
    assert len(calls) == 2 and calls[0] == calls[1]
    trace, = result["investigation_trace"]
    assert trace["model_attempts"][0]["error"] == "agent_gateway_timeout"
    assert result["usage"]["new_requests"] == result["usage"]["actual_requests"] == 2
    bill = BudgetLedger(ledger, None, provider_balance=True).snapshot()
    assert result["usage"]["charged_upper_cny"] == pytest.approx(bill["charged_upper_cny"])
    if recovers:
        assert result["status"] == "empty" and result["error"] is None
    else:
        assert result["status"] == "error" and result["error"]["code"] == "agent_gateway_timeout"


def test_service_evidence_only_never_touches_gateway_or_expander(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail("离线查证进入模型调用")

    def prepare(request, *, config, extra_terms, query_hints):
        assert {"timestamp", "timezone", "merge"} <= set(extra_terms)
        return {"status": "ok", "system": "B", "candidates": [], "paths": [], "path_evidence": [],
                "gaps": [], "timings_ms": {}, "timeline": [], "timeline_scope": None,
                "timeline_subject_ids": [], "dataset_dir": str(tmp_path)}

    monkeypatch.setattr(gateway, "run_request", forbidden)
    monkeypatch.setattr(service, "prepare_query", prepare)
    result = service.query({"dataset_id": DATASET, "question": "时间戳改成带时区后合并了吗？",
                            "filters": {"answer_mode": "evidence_only"}},
                           config={"query_expander": forbidden, "answerer": forbidden})
    assert result.status == "empty"
    assert result.model_extra["query_expansion"]["reason"] == "evidence_mode"


def test_service_defaults_to_agent_and_returns_queryresult(frozen_agent_data, monkeypatch):
    graph, scoped, directory, manifest = frozen_agent_data
    meta = {"manifest": manifest, "dataset_dir": directory, "retrieval_index": {"ready": True}}

    class Graph:
        def dataset_meta(self, _dataset):
            return None

        def snapshot(self, _dataset):
            return {**graph, **meta}

    monkeypatch.setattr(service, "GraphStore", lambda _: nullcontext(Graph()))
    monkeypatch.setattr(service, "verify_index", lambda *_args: scoped)

    def runner(request, *, budget, validator):
        history = payload(request)["history"]
        if not history:
            parsed = tools(("read_source", {"targets": ["File:src/clock.py"]}))
        else:
            parsed = answer(history[0]["results"][0]["items"][0]["passage"]["passage_id"])
        validator(parsed)
        return {"status": "ok", "parsed": parsed}

    result = service.query({"dataset_id": DATASET, "question": "源码是什么？"},
                           config={"agent_runner": runner})
    assert result.status == "ok"
    assert result.model_extra["query_mode"] == "kg_agent"
    assert len(result.model_extra["investigation_trace"]) == 2
    assert result.claims[0]["evidence_ids"] == [result.evidence[0]["evidence_id"]]


def test_agent_accepts_cited_answer_without_inspecting_graph_candidate(toolbox, tmp_path):
    def first_answer(state):
        page = state["history"][0]["results"][1]
        return answer(page["items"][0]["passage"]["passage_id"])

    result, model_inputs = run(toolbox, tmp_path, iter([
        lambda _: tools(("search_graph", {"queries": ["timestamp"]}),
                        ("read_source", {"targets": ["File:src/clock.py"]})),
        first_answer,
    ]))
    assert result["status"] == "ok" and result["claims"]
    assert len(model_inputs) == 2 and result["paths"] == []


def test_repeated_long_quote_is_folded_without_changing_evidence_pool(toolbox):
    first = toolbox.check_git_evidence(["PR#7"], max_patch_chars=10000)
    passage = next(row["passage"] for row in first["items"]
                   if row.get("passage", {}).get("quote", "").startswith("diff --git"))
    original_quote = passage["quote"]
    long_row = {**first["items"][-2], "passage": {
        **passage, "quote": "diff --git a/src/clock.py b/src/clock.py\n" + "x" * 200
    }}
    second = {"items": [long_row, {"target": "PR#7"}]}
    folded = _fold_repeated_quotes([second], {passage["passage_id"]})
    folded_passage = next(row["passage"] for row in folded[0]["items"]
                          if row.get("passage", {}).get("passage_id")
                          == passage["passage_id"])
    assert folded_passage["quote"] == "<已于前序轮次展示，可直接引用该 passage_id>"
    assert second["items"][0]["passage"]["quote"] != original_quote
    evidence = next(part for part in toolbox.evidence_pool
                    if part["passage_id"] == passage["passage_id"])
    assert evidence["quote"] == original_quote


def test_gateway_failure_with_null_http_status_sets_default_error(toolbox, tmp_path):
    def failed(request, *, budget, validator):
        return {"status": "failed", "error": None, "run_id": request["run_id"],
                "attempts": [{"error": "Unexpected", "http_status": None}],
                "usage": {}}

    result = investigate(
        QueryRequest_v1(dataset_id=DATASET, question="冻结说明？"),
        toolbox, config={}, output_root=tmp_path, runner=failed, max_steps=1,
    )
    assert result["error"]["code"] == "agent_gateway_failed"


def test_agent_aggregate_propagates_graph_subgraph_and_trace_counts(toolbox, tmp_path):
    toolbox.graph["relations"].append({
        "id": "reachable_sha", "type": "ReachableIn", "from_id": "sha", "to_id": "release",
        "evidence_ids": [],
    })

    def cite_release(state):
        item = state["history"][-1]["results"][0]["items"][0]
        return answer(item["passages"][0]["passage_id"])

    result, _ = run(toolbox, tmp_path, iter([
        lambda _: tools(
            ("inspect_graph_entity", {"entity_refs": ["Release:1.1"], "view": "aggregate"})
        ),
        cite_release,
    ]))
    assert result["status"] == "ok"
    assert result["paths"] == []
    assert result["graph_subgraph"]["nodes"] and result["graph_subgraph"]["edges"]
    call = result["investigation_trace"][0]["tool_calls"][0]
    assert call["path_count"] == 0
    assert call["graph_edges"] == call["paths"] == len(result["graph_subgraph"]["edges"])
    assert call["graph_nodes"] == len(result["graph_subgraph"]["nodes"])
    assert result["investigation_trace"][0]["paths"] > 0
    assert result["investigation_trace"][0]["entities"] > 0


def test_explore_graph_runs_offline_without_llm_gateway(frozen_agent_data, monkeypatch):
    graph, scoped, directory, manifest = frozen_agent_data
    meta = {"manifest": manifest, "dataset_dir": directory, "retrieval_index": {"ready": True}}

    class Graph:
        def dataset_meta(self, _dataset):
            return None

        def snapshot(self, _dataset):
            return {**graph, **meta}

    def forbidden(*_args, **_kwargs):
        pytest.fail("离线图谱浏览触发了模型调用")

    monkeypatch.setattr(service, "GraphStore", lambda _: nullcontext(Graph()))
    monkeypatch.setattr(service, "verify_index", lambda *_args: scoped)
    monkeypatch.setattr(gateway, "run_request", forbidden)

    overview = service.explore_graph(DATASET, scope="overview")
    assert overview["mode"] == "overview" and overview["entity_counts"]["PullRequest"] == 3
    assert overview["official_releases"] == ["1.1", "1.0"]

    agg = service.explore_graph(DATASET, entity_ref="File:src/clock.py")
    assert agg["mode"] == "aggregate" and agg["item"]["defined_functions"][0]["name"] == "utc"
    assert agg["evidence"]

    inv = service.explore_graph(DATASET, scope="decisions", pattern="accepted")
    assert inv["mode"] == "inventory" and inv["result"]["items"][0]["linked_refs"] == ["PR#7"]
