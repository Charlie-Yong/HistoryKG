"""UI contract tests use explicit synthetic backend responses, never project answers."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "app/main.py")
JOB = dict(contract_version="1.4.1", job_id="a" * 32, repo="example/toy",
           profile_version="toy_v1", dataset_id="toy_v1", status="ready", stage="index_graph",
           created_at="2026-10-30T00:00:00Z", updated_at="2026-10-30T00:00:00Z",
           counts={"sources": 1}, coverage={"complete_units": 1}, gaps=[], usage={},
           artifacts={}, error=None, resume_from=None)
EVIDENCE = dict(evidence_id="toy-evidence", dataset_id="toy_v1", source_id="toy-source",
                start=0, end=12, quote="toy evidence", url="https://example.invalid/toy")


def result(status="ok", claims=None):
    return dict(contract_version="1.4.1", dataset_id="toy_v1",
                query={"question": "开发示例问题"}, status=status,
                claims=claims if claims is not None else [
                    {"text": "合成结论一", "evidence_ids": ["toy-evidence"]},
                    {"text": "合成结论二", "evidence_ids": ["toy-evidence"]}],
                evidence=[EVIDENCE], paths=[], gaps=["仅合成开发示例"], timings_ms={},
                error={"code": "synthetic_error"} if status == "error" else None)


def agent_result():
    value = result()
    value["query"]["filters"] = {"answer_mode": "kg_agent"}
    value["query_mode"] = "kg_agent"
    value["timings_ms"] = {"total": 12_345.0}
    value["usage"] = {
        "new_requests": 3,
        "actual_requests": 4,
        "prompt_tokens": 120,
        "completion_tokens": 30,
    }
    value["paths"] = [{
        "entity_ids": ["pr326", "commit326"],
        "relation_ids": ["merged326"],
        "entities": [
            {"id": "pr326", "type": "PullRequest", "properties": {"number": 326}},
            {"id": "commit326", "type": "Commit",
             "properties": {"sha": "6ebe1acaab06a76c31d00668f9a8d44d9c4a2e5b"}},
        ],
        "relations": [{
            "id": "merged326", "from_id": "pr326", "to_id": "commit326",
            "type": "MergedAs", "evidence_ids": [EVIDENCE["evidence_id"]],
        }],
    }]
    value["investigation_trace"] = [
        {
            "step": 1,
            "thought_summary": "先查打包配置迁移的 PR 与文件变化",
            "tool_calls": [{
                "tool": "search_graph",
                "args": {"queries": ["pyproject", "setup.cfg"]},
                "entities": 4,
                "paths": 1,
                "passages": 0,
                "duration_ms": 18.4,
            }],
            "paths": 1,
            "new_evidence": 0,
            "duration_ms": 910.2,
        },
        {
            "step": 2,
            "thought_summary": "精读补丁并核对最早正式版",
            "tool_calls": [
                {
                    "tool": "check_git_evidence",
                    "args": {"targets": ["PR#326"], "include_patch": True},
                    "entities": 2,
                    "paths": 1,
                    "passages": 2,
                    "duration_ms": 41.7,
                },
                {
                    "tool": "read_source",
                    "args": {"targets": ["PR#326"]},
                    "entities": 1,
                    "paths": 0,
                    "passages": 1,
                    "duration_ms": 12.1,
                },
            ],
            "paths": 1,
            "new_evidence": 3,
            "duration_ms": 3400.0,
        },
        {
            "step": 3,
            "thought_summary": "整理并逐字核验答案",
            "tool_calls": [],
            "paths": 0,
            "new_evidence": 0,
            "duration_ms": 120.0,
        },
    ]
    return value


def _bidi_payload(page, component_name: str) -> dict:
    for item in page.get("bidi_component"):
        if item.proto.component_name == component_name:
            return json.loads(item.proto.json)
    raise AssertionError(f"Missing bidi_component {component_name!r}")


def observed(job):
    test = AppTest.from_file(APP)
    test.session_state["job_id"] = job["job_id"]
    return test


@pytest.mark.parametrize("status", ["queued", "running", "blocked", "failed", "unsupported"])
def test_unready_job_does_not_offer_question(status):
    job = {**JOB, "status": status}
    with patch("app.backend.get", return_value=job), patch("app.backend.start") as start:
        test = observed(job).run()
        assert not test.exception
        assert [x.label for x in test.main.text_input] == ["仓库链接"]
        test.run()  # a page rerun only observes the persistent task
        start.assert_not_called()


@pytest.mark.parametrize("status", ["ready", "partial"])
def test_ready_and_partial_offer_question(status):
    job = {**JOB, "status": status}
    with patch("app.backend.get", return_value=job):
        test = observed(job).run()
        assert not test.exception
        assert len(test.main.text_input) == 2


def test_url_submit_and_refresh_use_same_task():
    with patch("app.backend.start", return_value=JOB) as start, \
         patch("app.backend.get", return_value=JOB) as get:
        test = AppTest.from_file(APP).run()
        test.text_input[0].set_value("https://github.com/example/toy")
        test.button[0].click().run()
        test.run()
        start.assert_called_once_with("https://github.com/example/toy")
        assert get.call_count >= 2
        assert test.query_params["job"] == JOB["job_id"]
        refreshed = AppTest.from_file(APP)
        refreshed.query_params["job"] = JOB["job_id"]
        refreshed.run()
        start.assert_called_once()


def test_resume_is_explicit_and_does_not_start():
    job = {**JOB, "status": "blocked"}
    with patch("app.backend.get", return_value=job), \
         patch("app.backend.resume", return_value=JOB) as resume, \
         patch("app.backend.start") as start:
        test = observed(job).run()
        next(b for b in test.button if b.label == "继续构建").click().run()
        resume.assert_called_once_with(job["job_id"])
        start.assert_not_called()


def test_frozen_classroom_can_ask_without_a_local_job(tmp_path, monkeypatch):
    manifest = {
        "dataset_id": JOB["dataset_id"], "repo": JOB["repo"],
        "profile_version": "full_history_v1", "sources": ["one"],
        "retrieved_at": "2026-11-16T06:31:18Z",
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)
    with patch("app.backend.get") as get, patch("app.backend.start") as start, \
         patch("app.backend.ask", return_value=result()) as ask:
        test = AppTest.from_file(APP).run()
        assert not test.exception
        test.text_input[0].set_value("2.0.1 是哪天出的？")
        test.button[0].click().run()
        assert not test.exception
        ask.assert_called_once_with(
            JOB["dataset_id"], "2.0.1 是哪天出的？", "search", answer_mode="kg_agent"
        )
        get.assert_not_called()
        start.assert_not_called()


def test_evidence_mode_displays_originals_as_lookup_results(tmp_path, monkeypatch):
    manifest = {
        "dataset_id": JOB["dataset_id"], "repo": JOB["repo"],
        "profile_version": "full_history_v1", "sources": ["one"],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)
    question = "PR #364 有没有真的合并？"
    value = result(claims=[])
    value["query"]["question"] = question
    value["query"]["filters"] = {"answer_mode": "evidence_only"}
    value["lookup_evidence_ids"] = [EVIDENCE["evidence_id"]]
    value["paths"] = [
        {
            "entity_ids": [f"p{number}", f"d{number}"],
            "relation_ids": [f"r{number}"],
            "entities": [
                {"id": f"p{number}", "type": "PullRequest", "properties": {"number": number}},
                {"id": f"d{number}", "type": "Developer", "properties": {}},
            ],
            "relations": [{
                "id": f"r{number}", "from_id": f"d{number}", "to_id": f"p{number}",
                "type": "Authored", "evidence_ids": [],
            }],
        }
        for number in (230, 364)
    ]
    with patch("app.backend.ask", return_value=value) as ask:
        page = AppTest.from_file(APP).run()
        page.radio[0].set_value("evidence_only").run()
        page.text_input[0].set_value(question)
        page.button[0].click().run()
        assert not page.exception
        ask.assert_called_once_with(
            JOB["dataset_id"], question, "search", answer_mode="evidence_only",
        )
        ans = _bidi_payload(page, "historykg_direct_answer_v2")
        assert ans["title"] == "图谱直出摘要（零模型调用）"
        assert any("原文查证抽屉" in item.value for item in page.markdown)
        assert any(item.value == EVIDENCE["quote"] for item in page.code)
        assert any("创建" in item.value and "#364" in item.value for item in page.markdown)
        assert not any("创建" in item.value and "#230" in item.value for item in page.markdown)


def test_build_form_uses_full_history_profile_with_provider_balance():
    from app import backend

    with patch.object(backend.pipeline, "load_config",
                      return_value={"budget": {"mode": "provider_balance"}}), \
         patch.object(backend.pipeline, "start_build") as start:
        backend.start("https://github.com/example/toy")
    assert start.call_args.args[0].profile == "full_history_v1"


def test_portable_config_defaults_to_low_reasoning_kg_agent():
    config = json.loads((ROOT / "demo/final/itsdangerous.example.json").read_text(encoding="utf-8"))
    assert config["agent"] == {"max_steps": 6, "reasoning_effort": "low"}
    assert config["budget"]["mode"] == "provider_balance"


def test_backend_normalizes_legacy_evidence_mode():
    from app import backend

    with patch.object(backend, "query") as query:
        query.return_value.model_dump.return_value = result()
        backend.ask("toy_v1", "问题", answer_mode="evidence")
    request = query.call_args.args[0]
    assert request.filters == {"answer_mode": "evidence_only"}


def test_task_link_switches_existing_session_and_clears_answer():
    other = {**JOB, "job_id": "b" * 32, "dataset_id": "other_dataset", "repo": "other/repo"}
    with patch("app.backend.get", side_effect=lambda jid: {JOB["job_id"]: JOB,
              other["job_id"]: other}[jid]) as get, patch("app.backend.start") as start:
        test = observed(JOB).run()
        test.session_state["answer"] = (JOB["dataset_id"], result())
        test.query_params["job"] = other["job_id"]
        test.run()
        assert not test.exception
        get.assert_called_with(other["job_id"])
        assert test.session_state["job_id"] == other["job_id"]
        assert "answer" not in test.session_state
        assert any(other["repo"] in x.value for x in test.subheader)
        assert not any("合成结论一" in x.value for x in test.markdown)
        start.assert_not_called()


def test_timeline_events_are_visible_with_evidence_numbers():
    response = result()
    response["timeline"] = [{"id": "event", "occurred_at": "2026-10-30T00:00:00Z",
                             "type": "MergedAs", "from_id": "pr", "to_id": "commit",
                             "evidence_ids": ["toy-evidence"]}]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        test = observed(JOB).run()
        test.text_input[1].set_value("项目演化")
        test.selectbox[0].set_value("timeline")
        next(b for b in test.button if b.label == "查询").click().run()
        assert not test.exception
        rows = test.table[0].value
        assert rows.iloc[0]["事件类型"] == "MergedAs"
        assert rows.iloc[0]["时间"] == "2026-10-30T00:00:00Z"
        assert rows.iloc[0]["证据"] == "1"


@pytest.mark.parametrize("status, message", [
    ("ok", "查询已返回"), ("empty", "本次数据范围未返回可支持答案的记录"),
    ("unsupported", "当前资料或功能暂不支持这次请求"), ("error", "查询服务失败")])
def test_query_states_all_claims_and_evidence(status, message):
    response = result(status, claims=None if status == "ok" else [])
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response) as ask:
        test = observed(JOB).run()
        test.text_input[1].set_value("开发示例问题")
        next(b for b in test.button if b.label == "查询").click().run()
        assert not test.exception
        ask.assert_called_once_with(
            "toy_v1", "开发示例问题", "search", answer_mode="kg_agent"
        )
        notices = [x.value for category in [test.success, test.info, test.warning, test.error]
                   for x in category]
        assert message in notices
        ans = _bidi_payload(test, "historykg_direct_answer_v2")
        if status == "ok":
            texts = [b["text"] for b in ans["bullets"]]
            assert texts == ["合成结论一", "合成结论二"]
            assert [c["num"] for c in ans["bullets"][0]["citations"]] == [1]
        assert any(x.value == "toy evidence" for x in test.code)
        assert any("toy_v1" in x.value for x in test.caption)
        test.run()
        ask.assert_called_once()  # rerun does not repeat the model call


def test_missing_decision_still_displays_real_chain():
    response = result("empty", [])
    response["paths"] = [{"entity_ids": ["p", "c"], "relation_ids": ["r"],
        "relations": [{"id": "r", "from_id": "p", "to_id": "c", "type": "MergedAs",
                       "method": "github_api", "evidence_ids": ["toy-evidence"]}]}]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        test = observed(JOB).run()
        test.text_input[1].set_value("已有修改链")
        next(b for b in test.button if b.label == "查询").click().run()
        assert not test.exception
        assert any("MergedAs" in x.value for x in test.markdown)


def test_replay_never_invokes_online_services(tmp_path, monkeypatch):
    import json

    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({"recorded_at": "synthetic", "job": deepcopy(JOB),
                                  "queries": [result()]}), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_REPLAY_FILE", str(replay))
    with patch("app.backend.start") as start, patch("app.backend.ask") as ask:
        test = AppTest.from_file(APP).run()
        assert not test.exception
        assert any("重放" in x.value for x in test.warning)
        assert not test.text_input
        start.assert_not_called()
        ask.assert_not_called()


def test_replay_citations_target_their_own_response(tmp_path, monkeypatch):
    import json
    import re

    second = result()
    second["query"]["question"] = "另一个开发示例问题"
    replay = tmp_path / "two-responses.json"
    replay.write_text(json.dumps({"recorded_at": "synthetic", "job": JOB,
                                  "queries": [result(), second]}), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_REPLAY_FILE", str(replay))
    test = AppTest.from_file(APP).run()
    assert not test.exception
    rendered_first = "\n".join(x.value for x in test.markdown)
    anchors_first = re.findall(r'<a id="([^"]+)">', rendered_first)
    assert len(anchors_first) == 1
    assert "开发示例问题" in rendered_first and "另一个开发示例问题" not in rendered_first

    # Switch top capsule to case 2; anchor changes cleanly and only case 2 renders.
    test.session_state["replay-case-selector"] = 1
    test.run()
    assert not test.exception
    rendered_second = "\n".join(x.value for x in test.markdown)
    anchors_second = re.findall(r'<a id="([^"]+)">', rendered_second)
    assert len(anchors_second) == 1
    assert anchors_first[0] != anchors_second[0]
    assert "另一个开发示例问题" in rendered_second


def test_chain_edge_direction_comes_from_fact_not_traversal():
    from app.visuals import chain_chart, chain_rows, ordered_paths

    path = {
        "entity_ids": ["target", "source"], "relation_ids": ["edge"],
        "relations": [{
            "id": "edge", "type": "Imports", "from_id": "source", "to_id": "target",
            "evidence_ids": ["cited"],
        }],
    }
    assert ordered_paths([{"relation_ids": []}, path], [{"evidence_ids": ["cited"]}])[0] == path
    _, edges = chain_rows(path)
    assert edges[0]["direction"] == "triangle-up"
    assert edges[0]["from"] == "source" and edges[0]["to"] == "target"
    assert chain_chart(path).to_dict()["layer"]


def test_quick_demo_buttons_respect_answer_mode_and_kind(tmp_path, monkeypatch):
    manifest = {
        "dataset_id": JOB["dataset_id"],
        "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1",
        "sources": ["one"],
        "retrieved_at": "2026-11-16T06:31:18Z",
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)
    with patch("app.backend.ask", return_value=result()) as ask:
        test = AppTest.from_file(APP).run()
        assert not test.exception

        assert list(test.radio[0].proto.options) == [
            "智能图谱查证（默认推荐）", "快速单轮回答", "只查证据（可离线）",
        ]
        # Default graph investigation + quick demo button
        assert test.radio[0].value == "kg_agent"
        next(b for b in test.button if b.label == "决策原因").click().run()
        assert not test.exception
        ask.assert_called_with(
            JOB["dataset_id"], "为什么去掉 simplejson？", "search",
            answer_mode="kg_agent",
        )

        # Switch radio to offline evidence without submitting the form.
        test.radio[0].set_value("evidence_only").run()
        next(b for b in test.button if b.label == "改动追溯").click().run()
        assert not test.exception
        ask.assert_called_with(
            JOB["dataset_id"],
            "PR #372 改了哪些文件？哪个正式版包含？",
            "search",
            answer_mode="evidence_only",
        )

        # Switch back to fast and change kind without submitting the form
        test.radio[0].set_value("fast").run()
        test.selectbox[0].set_value("trace").run()
        next(b for b in test.button if b.label == "版本发布").click().run()
        assert not test.exception
        ask.assert_called_with(JOB["dataset_id"], "2.0.1 是哪天出的？", "trace",
                               answer_mode="fast")


def test_agent_telemetry_trace_badges_and_relation_graph():
    response = agent_result()
    response["evidence"] = [{**EVIDENCE, "source_kind": "api_response"}]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response) as ask:
        page = observed(JOB).run()
        page.text_input[1].set_value("打包配置是什么时候迁移的？")
        next(button for button in page.button if button.label == "查询").click().run()
        assert not page.exception
        ask.assert_called_once_with(
            JOB["dataset_id"], "打包配置是什么时候迁移的？", "search",
            answer_mode="kg_agent",
        )
        metrics = {item.label: item.value for item in page.metric}
        assert metrics["当前模式"] == "智能图谱查证"
        assert metrics["总耗时"] == "12.3 秒"
        assert metrics["查证步数"] == "3 步"
        assert metrics["Neo4j 关系路径"] == "1 条"
        assert metrics["逐字校验引文"] == "1 条"
        assert metrics["新增模型调用"] == "3 次"
        labels = [item.label for item in page.expander]
        assert any("查证轨迹 · 3 步 / 2 轮工具" in label for label in labels)
        assert not any(label.startswith("展开证据 ") for label in labels)
        rendered = "\n".join(item.value for item in page.markdown)
        assert "官方API" in rendered and "证据 1 ·" in rendered
        assert "先查打包配置迁移的 PR 与文件变化" in rendered
        assert "`搜索候选`" in rendered and "`search_graph`" in rendered
        assert "`核验 Git 版本与补丁`" in rendered and "`check_git_evidence`" in rendered
        assert "`查阅原文`" in rendered and "`read_source`" in rendered
        assert "工具调用 3 次" in rendered and "搜索候选 × 1" in rendered
        assert any("路径 1 条" in item.value for item in page.caption)
        assert any("新增冻结原文 3 段" in item.value for item in page.caption)
        assert any(item.value == "Neo4j 关系路径图" for item in page.subheader)
        assert any("#326" in item.value and "合并为" in item.value
                   for item in page.markdown)


def test_evidence_only_shows_zero_model_calls_and_lookup_evidence():
    response = result(claims=[])
    response["query"]["filters"] = {"answer_mode": "evidence_only"}
    response["usage"] = {"new_requests": 99, "actual_requests": 99}
    response["lookup_evidence_ids"] = [EVIDENCE["evidence_id"]]
    response["evidence"] = [{**EVIDENCE, "source_kind": "issue_body"}]
    response["gaps"] = [{
        "reason": "external_project", "count": 1,
        "message": "冻结数据集自身的历史覆盖缺口",
    }]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response) as ask:
        page = observed(JOB).run()
        page.radio[0].set_value("evidence_only").run()
        page.text_input[1].set_value("PR #250 最后合并了吗？")
        next(button for button in page.button if button.label == "查询").click().run()
        assert not page.exception
        ask.assert_called_once_with(
            JOB["dataset_id"], "PR #250 最后合并了吗？", "search",
            answer_mode="evidence_only",
        )
        metrics = {item.label: (item.value, item.delta) for item in page.metric}
        assert metrics["当前模式"][0] == "只查证据（可离线）"
        assert metrics["新增模型调用"] == ("0 次模型调用", "离线严格零调用")
        assert any("0 次模型调用" in item.value for item in page.caption)
        assert any("文本声称" in item.value for item in page.markdown)
        assert any(item.value == EVIDENCE["quote"] for item in page.code)
        assert not any("超出冻结仓库范围" in item.value for item in page.warning)


def test_git_checks_render_each_release_check_and_line_patch():
    patch_text = (
        "diff --git a/setup.cfg b/setup.cfg\n"
        "deleted file mode 100644\n"
        "--- a/setup.cfg\n"
        "+++ /dev/null\n"
        "@@ -1,2 +0,0 @@\n"
        "-[metadata]\n"
        "-name = itsdangerous\n"
    )
    git_evidence = {
        **EVIDENCE, "evidence_id": "git-patch", "source_id": "git-source",
        "quote": patch_text, "end": len(patch_text), "source_kind": "git_output",
        "url": "https://github.com/pallets/itsdangerous/commit/6ebe1aca",
    }
    response = result()
    response["query"]["question"] = "PR #326 删了哪些配置？"
    response["query"]["filters"] = {"answer_mode": "fast"}
    response["claims"] = []
    response["evidence"] = [git_evidence]
    response["paths"] = []
    response["git_checks"] = [{
        "evidence_id": "git-patch",
        "summary": "最早正式版：2.2.0\n删除 setup.cfg 与 setup.py，新增 pyproject.toml",
    }]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        page = observed(JOB).run()
        page.radio[0].set_value("fast").run()
        page.text_input[1].set_value("PR #326 删了哪些配置？")
        next(button for button in page.button if button.label == "查询").click().run()
        assert not page.exception
        assert any("候选提交的 Git 核验（1 项）" == item.label for item in page.expander)
        assert any("逐行补丁 / 正式版核验原文" in item.label for item in page.expander)
        assert any(item.value == patch_text.rstrip("\n") for item in page.code)
        rendered = "\n".join(item.value for item in page.markdown)
        assert "核验 01" in rendered and "Git实证" in rendered
        assert any("最早正式版：2.2.0" in item.value for item in page.caption)


def test_external_project_refusal_is_explicit_and_not_guessed():
    response = result("unsupported", claims=[])
    response["gaps"] = [{
        "reason": "external_project",
        "message": "问题引用仓库外对象",
        "references": ["https://github.com/pallets/flask/pull/5000"],
    }]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        page = observed(JOB).run()
        page.text_input[1].set_value("看看 Flask 这个 PR")
        next(button for button in page.button if button.label == "查询").click().run()
        assert not page.exception
        warnings = "\n".join(item.value for item in page.warning)
        assert "超出冻结仓库范围" in warnings
        assert f"只覆盖 {JOB['repo']}" in warnings
        assert "只覆盖 pallets/itsdangerous" not in warnings
        ans = _bidi_payload(page, "historykg_direct_answer_v2")
        assert not ans["bullets"]
        metrics = {item.label: item.value for item in page.metric}
        assert metrics["新增模型调用"] == "0 次"


def test_evidence_level_mapping_uses_source_and_relation_strength():
    from app.visuals import (
        RELATION_LEVELS,
        evidence_badge_text,
        evidence_card_label,
        evidence_levels,
        relation_evidence_levels,
        source_ref_label,
    )

    paths = [{"relations": [
        {"type": "Defines", "evidence_ids": ["ast"]},
        {"type": "Touches", "evidence_ids": ["ast"]},
    ]}]
    levels = relation_evidence_levels(paths)
    assert levels["ast"] == {"AST静态", "Git实证"}
    item = {"evidence_id": "ast", "source_kind": "code", "quote": "def f(): ..."}
    assert evidence_levels(item, levels) == ("Git实证", "AST静态")
    assert evidence_badge_text(item, levels) == "[Git实证] [AST静态]"
    assert RELATION_LEVELS["ABOUT"] == "LLM抽取"
    assert source_ref_label({
        "url": "https://api.github.com/repos/pallets/itsdangerous/pulls/250"
    }) == "PR #250"
    assert evidence_card_label({
        "url": "https://api.github.com/repos/pallets/itsdangerous/pulls/250",
        "source_kind": "api_response",
    }) == "PR #250 · 官方 API 响应"


def test_query_expansion_caption_and_inferred_evidence_path_focus(tmp_path, monkeypatch):
    manifest = {
        "dataset_id": JOB["dataset_id"],
        "repo": JOB["repo"],
        "profile_version": "full_history_v1",
        "sources": ["one"],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    online_value = result()
    online_value["query_expansion"] = {
        "status": "ok",
        "intent": "change",
        "terms": ["datetime", "timezone", "aware"],
        "code_symbols": ["TimedSerializer.loads"],
        "elapsed_ms": 620.0,
    }
    online_value["timings_ms"] = {
        "retrieve_graph": 410.0,
        "expand_ms": 620.0,
        "answer_ms": 2100.0,
        "total": 3130.0,
    }
    with patch("app.backend.ask", return_value=online_value):
        page = AppTest.from_file(APP).run()
        page.text_input[0].set_value("把日期时间改成带时区合并了吗？")
        page.button[0].click().run()
        assert not page.exception
        captions = [c.value for c in page.caption]
        assert any(
            "意图：改动与合并核查" in c
            and "datetime、timezone、aware" in c
            and "TimedSerializer.loads" in c
            for c in captions
        )
        assert any("前置理解 620 ms" in c for c in captions)

    # Numberless evidence mode uses focus_seed_ids to keep only the focused PR path.
    ev_value = result(claims=[])
    ev_value["query"]["question"] = "早年提议支持永不过期，最后合并了吗？"
    ev_value["query"]["filters"] = {"answer_mode": "evidence_only"}
    ev_value["lookup_evidence_ids"] = [EVIDENCE["evidence_id"]]
    ev_value["focus_seed_ids"] = ["p39"]
    ev_value["paths"] = [
        {
            "entity_ids": ["p39", "d39"],
            "relation_ids": ["r39"],
            "entities": [
                {"id": "p39", "type": "PullRequest", "properties": {"number": 39}},
                {"id": "d39", "type": "Developer", "properties": {}},
            ],
            "relations": [{
                "id": "r39", "from_id": "d39", "to_id": "p39",
                "type": "Authored", "evidence_ids": [],
            }],
        },
        {
            "entity_ids": ["f1", "fn1"],
            "relation_ids": ["rf1"],
            "entities": [
                {"id": "f1", "type": "File", "properties": {"path": "old.py"}},
                {"id": "fn1", "type": "Function", "properties": {"name": "helper"}},
            ],
            "relations": [{
                "id": "rf1", "from_id": "f1", "to_id": "fn1",
                "type": "Defines", "evidence_ids": [],
            }],
        },
    ]
    with patch("app.backend.ask", return_value=ev_value):
        page = AppTest.from_file(APP).run()
        page.radio[0].set_value("evidence_only").run()
        page.text_input[0].set_value("早年提议支持永不过期，最后合并了吗？")
        page.button[0].click().run()
        assert not page.exception
        rendered = "\n".join(item.value for item in page.markdown)
        assert "#39" in rendered
        assert "helper" not in rendered


def test_graph_canvas_normalizes_parallel_edges_and_escapes_xss():
    from app.graph_canvas import normalize_subgraph, render_graph_html

    subgraph = normalize_subgraph({
        "nodes": [
            {"id": "pr141", "ref": "PR#141", "type": "PullRequest",
             "label": "  <script>alert(1)</script>  "},
            {"id": "iss128", "ref": "Issue#128", "type": "Issue", "label": "move version  "},
            {"id": "c1", "ref": "Commit:abcdef1234567890abcdef", "type": "Commit",
             "label": "   abcdef1234567890abcdef   "},
        ],
        "edges": [
            {"from": "PR#141", "to": "Issue#128", "type": "Closes", "trust_tier": "官方API"},
            {"from": "PR#141", "to": "Issue#128", "type": "ClaimsToClose",
             "trust_tier": "文本声称"},
            {"from": "PR#141", "to": "Commit:abcdef1234567890abcdef", "type": "MergedAs"},
        ],
    })
    assert subgraph["node_count"] == 3
    assert subgraph["edge_count"] == 3
    commit_node = next(n for n in subgraph["nodes"] if n["type"] == "Commit")
    assert commit_node["short"] == "abcdef12"
    parallel = [e for e in subgraph["edges"] if e["to"] == "Issue#128"]
    assert len(parallel) == 2
    assert {e["curve_total"] for e in parallel} == {2}
    assert {e["type"]: e["dash"] for e in parallel} == {"Closes": "", "ClaimsToClose": "6,4"}
    html = render_graph_html(subgraph, title="Test <Graph>")
    assert "<script>alert(1)</script>" not in html
    assert "\\u003cscript\\u003ealert(1)\\u003c/script\\u003e" in html
    assert "Test &lt;Graph&gt;" in html


def test_format_claim_markdown_separates_chinese_punctuation_from_urls():
    from app.visuals import format_claim_markdown

    assert format_claim_markdown("src/__init__.py 中的 `__version__`") == (
        "src/`__init__`.py 中的 `__version__`"
    )
    url = "https://github.com/pallets/itsdangerous/blob/main/src/__init__.py"
    assert format_claim_markdown(url) == url
    raw = "参见 https://github.com/pallets-eco/blinker/pull/57，指向 Issue #56。"
    assert format_claim_markdown(raw) == (
        "参见 https://github.com/pallets-eco/blinker/pull/57 ，指向 Issue #56。"
    )


def test_kg_agent_subgraph_renders_metrics_and_table_when_paths_empty():
    response = agent_result()
    response["paths"] = []
    response["graph_subgraph"] = {
        "nodes": [
            {"id": "pr141", "ref": "PR#141", "type": "PullRequest", "label": "Move version"},
            {"id": "iss128", "ref": "Issue#128", "type": "Issue", "label": "Version in pyproject"},
            # Legacy aggregates can have an edge whose endpoint label was truncated.
        ],
        "edges": [
            {"from": "PR#141", "to": "Issue#128", "type": "Closes", "trust_tier": "官方API"},
            {"from": "PR#57", "to": "Issue#128", "type": "ClaimsToClose", "trust_tier": "文本声称"},
        ],
    }
    response["investigation_trace"][0]["tool_calls"] = [
        {"tool": "inspect_graph_entity", "args": {"view": "aggregate"}, "paths": 2},
        {"tool": "inspect_graph_entity", "args": {"view": "aggregate"}, "paths": 2,
         "graph_nodes": 3, "graph_edges": 2, "path_count": 0},
    ]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response) as ask:
        page = observed(JOB).run()
        page.text_input[1].set_value("盘点官方 Closes")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        metrics = {item.label: (item.value, item.delta) for item in page.metric}
        assert metrics["子图关系"] == ("2 条", "3 个实体")
        assert any("聚合关系 2 条" in c.value for c in page.caption)
        assert not any("路径 2 条" in c.value for c in page.caption)
        assert any("子图 3 点/2 边" in c.value for c in page.caption)
        assert any("展开子图关系明细（2 条）" == e.label for e in page.expander)
        assert any(t.value == "PR#141 → 官方关闭 → Issue#128" for t in page.text)
        page.get("pills")[0].set_value("ClaimsToClose").run()
        assert not page.exception and ask.call_count == 1
        assert any(t.value == "PR#57 → 声明关闭 → Issue#128" for t in page.text)


@pytest.mark.parametrize("node_only", [False, True])
def test_agent_distinguishes_candidates_from_graph_edges(node_only):
    response = agent_result()
    response["paths"] = []
    response["query_mode"] = "kg_agent" if node_only else "text_agent"
    response["evidence"] = [{**EVIDENCE, "source_kind": "git_output"}]
    if node_only:
        response["graph_subgraph"] = {
            "nodes": [{"id": "pr", "type": "PullRequest", "ref": "PR#7", "label": "Fix"}],
            "edges": [],
        }
    row = response["investigation_trace"][0]
    call = row["tool_calls"][0]
    call.update(paths=0, entities=9)
    row["tool_calls"] = [call, {**call, "entities": 0, "error": "无效参数"}]
    response["investigation_trace"] = [row]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        page = observed(JOB).run()
        page.text_input[1].set_value("核对记录")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        metrics = {item.label: item.value for item in page.metric}
        text = "\n".join(item.value for item in [*page.markdown, *page.caption])
        assert "搜索候选 × 2（1 次报错）" in text and "候选实体 9" in text
        assert "Cypher 按需子图" not in text and "Neo4j 关系路径" not in metrics
        if node_only:
            assert metrics["子图实体"] == "1 个"
        else:
            assert metrics["关系图"] == "未返回关系"
            assert "冻结 Git 输出 1 段" in text


def test_workspace_explorer_runs_zero_llm_overview_and_project_audit(tmp_path, monkeypatch):
    from app.explorer import _cached_explore

    _cached_explore.clear()
    manifest = {
        "dataset_id": JOB["dataset_id"], "repo": "pallets-eco/blinker",
        "profile_version": "full_history_v1", "sources": ["one"],
        "retrieved_at": "2026-11-16T06:31:18Z",
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    def fake_explore(dataset_id, *, entity_ref=None, scope=None, **_kwargs):
        if entity_ref == "Project":
            return {
                "dataset_id": dataset_id, "repo": "pallets-eco/blinker", "mode": "aggregate",
                "item": {
                    "view": "aggregate", "entity": "Project:pallets-eco/blinker",
                    "pair_count": 2, "previous_offset": None, "next_offset": None,
                    "has_closure_data": True, "claim_only_count": 1, "official_only_count": 1,
                    "unmerged_claims_count": 1, "unknown_merge_count": 0,
                    "official_closes_count": 1, "claims_to_close_count": 1,
                    "official_closes": [{"pr": "PR#141", "issue": "Issue#128",
                                         "merged": True, "state": "closed"}],
                    "claims_to_close": [{"pr": "PR#57", "issue": "Issue#56",
                                         "merged": False, "state": "closed"}],
                    "graph_nodes": [
                        {"id": "p1", "ref": "PR#141", "type": "PullRequest", "label": "PR#141"},
                        {"id": "i1", "ref": "Issue#128", "type": "Issue", "label": "Issue#128"},
                    ],
                    "graph_edges": [
                        {"from": "PR#141", "to": "Issue#128", "type": "Closes",
                         "trust_tier": "官方API"},
                    ],
                    "passages": [],
                },
            }
        return {
            "dataset_id": dataset_id, "repo": "pallets-eco/blinker", "mode": "overview",
            "retrieved_at": "2026-11-16T06:31:18Z",
            "entity_counts": {"PullRequest": 50, "Issue": 40, "File": 20},
            "relation_counts": {"Closes": 5, "ClaimsToClose": 5, "Imports": 12},
            "official_releases": ["1.9.0", "1.8.2"],
            "decision_status_counts": {"adopted": 4},
            "top_developers": [{"login": "davidism", "pr_events": 30}],
            "sample_files": ["src/blinker/base.py"],
        }

    with patch("app.backend.explore", side_effect=fake_explore) as explore, \
         patch("app.backend.ask") as ask:
        page = AppTest.from_file(APP).run()
        assert not page.exception
        page.session_state[f"{JOB['dataset_id']}-workspace-mode"] = "交互图谱探查（0 费用）"
        page.run()
        assert not page.exception
        ask.assert_not_called()
        metrics = {item.label: item.value for item in page.metric}
        assert metrics["Neo4j 实体总数"] == "110"
        assert metrics["模型调用开销"] == "0 次"

        page.session_state[f"{JOB['dataset_id']}-explorer-section"] = "官方关闭审计"
        page.run()
        assert not page.exception
        audit_metrics = {item.label: item.value for item in page.metric}
        assert audit_metrics["官方关闭关联"] == "1 对"
        assert audit_metrics["仅文本声称 / 仅官方绑定"] == "1 / 1"
        assert audit_metrics["未合并却自称关闭"] == "1 对"
        assert explore.call_count >= 2


def test_audit_paging_keeps_totals_and_marks_missing_data():
    def explore(dataset_id, entity_ref, offset):
        assert entity_ref == "Project"
        rows = [
            {"pr": f"PR#{i}", "issue": f"Issue#{i + 100}", "merged": i > 17}
            for i in range(offset + 1, min(offset + 12, 32) + 1)
        ]
        return {"item": {
            "pair_count": 32, "previous_offset": offset - 12 if offset else None,
            "next_offset": offset + 12 if offset + 12 < 32 else None,
            "has_closure_data": False, "official_closes_count": 0, "claims_to_close_count": 32,
            "unmerged_claims_count": 17, "unknown_merge_count": 0,
            "official_closes": [], "claims_to_close": rows,
        }}

    script = "from app.explorer import _show_project_audit\n_show_project_audit('test', 'a/b')"
    with (patch("app.explorer._cached_explore", side_effect=explore),
          patch("app.backend.ask") as ask):
        page = AppTest.from_string(script).run()
        for offset, action in [(0, "next"), (12, "next"), (24, "prev"), (12, None)]:
            assert not page.exception
            metrics = {item.label: item.value for item in page.metric}
            assert metrics["官方关闭关联"] == "无采集记录"
            assert metrics["仅文本声称 / 仅官方绑定"] == "未比较"
            assert metrics["未合并却自称关闭"] == "17 对"
            assert metrics["文本声称 ClaimsToClose"] == "32 对"
            assert list(page.table[0].value["PR"]) == [
                f"PR#{i}" for i in range(offset + 1, min(offset + 12, 32) + 1)
            ]
            back, forward = page.button
            assert back.disabled == (offset == 0)
            assert forward.disabled == (offset == 24)
            if action == "prev":
                back.click().run()
            elif action == "next":
                forward.click().run()
        ask.assert_not_called()


def test_ab_comparison_runs_both_kg_and_text_arms():
    kg_res = agent_result()
    tx_res = agent_result()
    tx_res["query"]["filters"] = {"answer_mode": "text_agent"}
    tx_res["paths"] = []
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", side_effect=[kg_res, tx_res]) as ask:
        page = observed(JOB).run()
        page.checkbox[0].set_value(True).run()
        page.text_input[1].set_value("对比图谱和文本")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        assert ask.call_count == 2
        assert ask.call_args_list[0].kwargs["answer_mode"] == "kg_agent"
        assert ask.call_args_list[1].kwargs["answer_mode"] == "text_agent"
        assert any("同题双臂现场对照" in s.value for s in page.subheader)


def test_multi_dataset_demo_switcher_handles_blinker_and_itsdangerous(tmp_path, monkeypatch):
    d1, d2 = tmp_path / "its", tmp_path / "blinker"
    d1.mkdir()
    d2.mkdir()
    (d1 / "manifest.json").write_text(json.dumps({
        "dataset_id": "ds-its", "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1", "sources": ["a"],
    }), encoding="utf-8")
    (d2 / "manifest.json").write_text(json.dumps({
        "dataset_id": "ds-blinker", "repo": "pallets-eco/blinker",
        "profile_version": "full_history_v1", "sources": ["b"],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(d1))
    monkeypatch.setenv("HISTORYKG_EXTRA_DATASET_DIRS", str(d2))
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)
    page = AppTest.from_file(APP).run()
    assert not page.exception
    assert any(s.value == "pallets/itsdangerous" for s in page.subheader)
    page.session_state["active-demo-repo"] = "pallets-eco/blinker"
    page.run()
    assert not page.exception
    assert any(s.value == "pallets-eco/blinker" for s in page.subheader)
    assert any(b.label == "官方 Closes 审计" for b in page.button)



def test_bug1_unified_evidence_catalog_answer_first_and_no_dropped_items():
    from app.visuals import build_evidence_catalog

    # Simulate legacy replay where 50 path evidence items precede the single claim citation.
    path_evs = [
        {**EVIDENCE, "evidence_id": f"path-ev-{i}", "quote": f"path quote {i}"}
        for i in range(50)
    ]
    claim_ev = {**EVIDENCE, "evidence_id": "claim-ev", "quote": "real answer quote"}
    git_ev = {**EVIDENCE, "evidence_id": "git-ev", "quote": "diff --git a/x.py b/x.py"}
    tl_ev = {**EVIDENCE, "evidence_id": "tl-ev", "quote": "timeline quote"}
    response = {
        **result(),
        "claims": [{"text": "答案结论", "evidence_ids": ["claim-ev"]}],
        "evidence": [*path_evs, claim_ev, git_ev, tl_ev, claim_ev],  # duplicate claim_ev
        "git_checks": [{"evidence_id": "git-ev", "summary": "Git 核验"}],
        "timeline": [{
            "id": "t1", "occurred_at": "2026-01-01T00:00:00Z", "type": "MergedAs",
            "from_id": "p1", "to_id": "c1", "evidence_ids": ["tl-ev"],
        }],
        "paths": [{
            "entity_ids": ["p1", "c1"], "relation_ids": ["r1"], "evidence_ids": ["path-ev-0"],
            "entities": [], "relations": [],
        }],
    }
    cat = build_evidence_catalog(response)
    assert len(cat["catalog"]) == 53  # deduplicated, zero dropped
    assert cat["evidence_index"]["claim-ev"] == 1  # answer starts at [1], never [51]
    assert cat["evidence_index"]["git-ev"] == 2
    assert cat["evidence_index"]["tl-ev"] == 3
    assert cat["evidence_index"]["path-ev-0"] == 4


def test_bug2_kg_agent_ast_code_citations_match_graph_ast_tier():
    from app.visuals import evidence_badge_text, evidence_levels, relation_evidence_levels

    subgraph = {
        "nodes": [
            {"id": "f1", "ref": "File:src/pkg/signer.py", "type": "File", "label": "signer.py"},
            {"id": "f2", "ref": "File:src/pkg/exc.py", "type": "File", "label": "exc.py"},
        ],
        "edges": [{
            "from": "File:src/pkg/signer.py",
            "to": "File:src/pkg/exc.py",
            "type": "Imports",
            "trust_tier": "AST静态",
        }],
    }
    code_ev = {
        **EVIDENCE,
        "evidence_id": "ev-ast-code",
        "source_kind": "code",
        "url": "https://github.com/example/pkg/blob/abcdef123456/src/pkg/signer.py",
        "quote": "from .exc import BadSignature",
    }
    levels = relation_evidence_levels([], subgraph=subgraph, evidence=[code_ev])
    assert levels["ev-ast-code"] == {"AST静态"}
    assert evidence_levels(code_ev, levels) == ("AST静态",)
    assert evidence_badge_text(code_ev, levels) == "[AST静态]"

    # Explorer `evidence_role="Imports"` passages also receive `[AST静态]` cleanly.
    explorer_passage = {**code_ev, "evidence_id": "exp-imp", "evidence_role": "Imports"}
    assert evidence_levels(explorer_passage) == ("AST静态",)


def test_bug3_gaps_count_summed_translated_and_substantive_caveats_surfaced():
    response = result()
    response["gaps"] = [
        "本轮未读取全部测试文件的逐字原文，仅列已核验项。",
        {
            "reason": "dataset_coverage",
            "count": 8346,
            "message": "冻结采集和建图缺口详见该数据集 manifest.json",
        },
    ]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=response):
        page = observed(JOB).run()
        page.text_input[1].set_value("测试缺口分层")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception

        # Substantive string caveat appears right inside top Direct Answer card.
        ans = _bidi_payload(page, "historykg_direct_answer_v2")
        assert any("未读取全部测试文件" in c for c in ans["caveats"])

        # Dataset-level dict gap is collapsed at bottom with translated Chinese label & 8,346 sum.
        gap_exp = next(e for e in page.expander if "全仓冻结覆盖缺口" in e.label)
        assert "8,346 项" in gap_exp.label
        assert gap_exp.proto.expanded is False
        md_text = "\n".join(m.value for m in page.markdown)
        assert "冻结数据集采集与建图覆盖缺口：8,346 项" in md_text
        assert "dataset_coverage：1 项" not in md_text


def test_bug4_source_ref_labels_and_context_note_translation():
    from app.visuals import evidence_card_label, format_context_note, source_ref_label

    graphql_quote = json.dumps({
        "__typename": "Issue",
        "closed": True,
        "closedByPullRequestsReferences": {
            "nodes": [{"__typename": "PullRequest", "number": 41, "merged": True}]
        },
        "number": 46,
    }, indent=2)
    gql_item = {
        "url": "https://api.github.com/graphql",
        "source_kind": "api_response",
        "quote": graphql_quote,
        "context_note": "api_response",
    }
    assert source_ref_label(gql_item) == "Issue #46 ← PR #41 · GraphQL"
    assert "Issue #46 ← PR #41" in evidence_card_label(gql_item)
    assert format_context_note(gql_item) == ""  # redundant raw kind suppressed

    html_rel = {"url": "https://github.com/pallets/itsdangerous/releases/tag/2.2.0"}
    assert source_ref_label(html_rel) == "Release 2.2.0"

    api_rel = {
        "url": "https://api.github.com/repos/pallets/itsdangerous/releases",
        "quote": '"tag_name": "2.1.2"',
    }
    assert source_ref_label(api_rel) == "Release 2.1.2"

    git_item = {
        "url": "https://github.com/pallets/itsdangerous",
        "source_kind": "git_output",
        "quote": "变更文件清单（git diff --name-status）\nM\tsrc/a.py",
        "context_note": "git_output",
    }
    assert source_ref_label(git_item) == "Git 变更文件清单"
    assert format_context_note(git_item) == ""

    code_item = {"source_kind": "code", "context_note": "code"}
    assert format_context_note(code_item) == ""
    titled_item = {"source_kind": "pr_body", "context_note": "Add connect_via_multiple"}
    assert format_context_note(titled_item) == "Add connect_via_multiple"


def test_evidence_only_deterministic_summary_distinguishes_five_levels():
    from app.graph_canvas import normalize_subgraph
    from app.visuals import (
        build_direct_answer_summary,
        build_evidence_catalog,
        relation_evidence_levels,
    )

    resp = {
        **result(claims=[]),
        "query": {"question": "审计关闭与合并关系", "filters": {"answer_mode": "evidence_only"}},
        "graph_subgraph": {
            "nodes": [
                {"id": "p1", "ref": "PR#141", "type": "PullRequest", "label": "PR#141"},
                {"id": "i1", "ref": "Issue#128", "type": "Issue", "label": "Issue#128"},
                {"id": "p2", "ref": "PR#57", "type": "PullRequest", "label": "PR#57"},
                {"id": "i2", "ref": "Issue#56", "type": "Issue", "label": "Issue#56"},
                {"id": "c1", "ref": "Commit:abcdef1234567890", "type": "Commit", "label": "abcdef"},
                {"id": "r1", "ref": "Release:1.9.0", "type": "Release", "label": "1.9.0"},
            ],
            "edges": [
                {"from": "PR#141", "to": "Issue#128", "type": "Closes", "trust_tier": "官方API"},
                {"from": "PR#57", "to": "Issue#56", "type": "ClaimsToClose",
                 "trust_tier": "文本声称"},
                {"from": "PR#141", "to": "Commit:abcdef1234567890", "type": "MergedAs",
                 "trust_tier": "官方API"},
                {"from": "Commit:abcdef1234567890", "to": "Release:1.9.0", "type": "ReachableIn",
                 "trust_tier": "Git实证"},
            ],
        },
        "lookup_evidence_ids": [EVIDENCE["evidence_id"]],
    }
    sg = normalize_subgraph(resp["graph_subgraph"])
    cat = build_evidence_catalog(resp)
    rel_lv = relation_evidence_levels([], subgraph=sg, evidence=cat["catalog"])
    summary = build_direct_answer_summary(resp, sg, cat, rel_lv, evidence_only=True)
    assert summary["title"] == "图谱直出摘要（零模型调用）"
    joined = "\n".join(b["text"] for b in summary["bullets"])
    assert "官方 API 确认关闭（Closes）" in joined
    assert "正文文本声称关闭（ClaimsToClose，不等同于官方确认或已合并）" in joined
    assert "官方合并提交（MergedAs）" in joined
    assert "正式版标签可达（ReachableIn）" in joined


def test_graph_layout_inference_projector_mode_and_simultaneous_timeline():
    from app.graph_canvas import infer_default_layout, normalize_subgraph, render_graph_html

    ast_sg = normalize_subgraph({
        "nodes": [
            {"id": "a", "ref": "File:src/pkg/signer.py", "type": "File", "label": "signer.py"},
            {"id": "b", "ref": "File:src/pkg/exc.py", "type": "File", "label": "exc.py"},
            {"id": "c", "ref": "File:tests/test_signer.py", "type": "File",
             "label": "test_signer.py"},
        ],
        "edges": [
            {"from": "File:src/pkg/signer.py", "to": "File:src/pkg/exc.py", "type": "Imports"},
            {"from": "File:tests/test_signer.py", "to": "File:src/pkg/signer.py",
             "type": "Imports"},
        ],
    })
    assert infer_default_layout(ast_sg, focus_ref="File:src/pkg/signer.py") == "ast_flow"

    audit_sg = normalize_subgraph({
        "nodes": [
            {"id": "p", "ref": "PR#57", "type": "PullRequest", "label": "PR#57"},
            {"id": "i", "ref": "Issue#56", "type": "Issue", "label": "Issue#56"},
        ],
        "edges": [
            {"from": "PR#57", "to": "Issue#56", "type": "ClaimsToClose"},
            {"from": "PR#57", "to": "Issue#56", "type": "Closes"},
        ],
    })
    assert infer_default_layout(audit_sg) == "force"

    swim_sg = normalize_subgraph({
        "nodes": [
            {"id": "p", "ref": "PR#1", "type": "PullRequest", "label": "PR#1"},
            {"id": "c", "ref": "Commit:1234567890abcdef", "type": "Commit", "label": "12345678"},
            {"id": "r", "ref": "Release:2.0.0", "type": "Release", "label": "2.0.0"},
        ],
        "edges": [
            {"from": "PR#1", "to": "Commit:1234567890abcdef", "type": "MergedAs"},
            {"from": "Commit:1234567890abcdef", "to": "Release:2.0.0", "type": "ReachableIn"},
        ],
    })
    assert infer_default_layout(swim_sg) == "swimlane"

    html = render_graph_html(ast_sg, title="AST Flow")
    assert "paint-order: stroke" in html
    assert "requestFullscreen" in html
    assert "三栏流图" in html and "语义泳道" in html and "邻接矩阵" in html

    # Projector mode hides diagnostic JSON and passes projector_mode=True to v2 components;
    # Graph + Timeline render together in tabs (not buried in an expander).
    resp = agent_result()
    resp["timeline"] = [{
        "id": "tl1", "occurred_at": "2026-10-30T00:00:00Z", "type": "MergedAs",
        "from_id": "pr326", "to_id": "commit326", "evidence_ids": [EVIDENCE["evidence_id"]],
    }]
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=resp):
        page = observed(JOB).run()
        page.text_input[1].set_value("图谱与时间线协同")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        assert any("本次查询详情" == e.label for e in page.expander)
        assert not any(e.label == "查看关联路径" for e in page.expander)
        assert _bidi_payload(page, "historykg_graph_cockpit_v2")["projector_mode"] is False

        # Enable Classroom Projector Mode.
        page.session_state["projector-mode"] = True
        page.run()
        assert not page.exception
        assert not any("本次查询详情" == e.label for e in page.expander)
        assert _bidi_payload(page, "historykg_direct_answer_v2")["projector_mode"] is True
        assert _bidi_payload(page, "historykg_graph_cockpit_v2")["projector_mode"] is True


def test_all_five_explorer_views_visuals_and_bug5_decision_filter(tmp_path, monkeypatch):
    from app.explorer import _cached_explore

    _cached_explore.clear()
    manifest = {
        "dataset_id": "ds-exp5", "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1", "sources": ["one"],
        "retrieved_at": "2026-11-16T06:31:18Z",
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(tmp_path))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    code_passage = {
        **EVIDENCE,
        "evidence_id": "p-imp",
        "source_kind": "code",
        "evidence_role": "Imports",
        "url": "https://github.com/pallets/itsdangerous/blob/abc/src/itsdangerous/signer.py",
        "quote": "from .exc import BadSignature",
    }
    dev_passage = {
        **EVIDENCE,
        "evidence_id": "p-dev",
        "source_kind": "api_response",
        "url": "https://api.github.com/repos/pallets/itsdangerous/pulls/372",
        "quote": '"merged": true',
    }
    decision_patterns: list[str | None] = []

    def fake_explore(dataset_id, *, entity_ref=None, scope=None, pattern=None, **_kwargs):
        if scope == "releases":
            return {
                "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "inventory",
                "result": {
                    "items": [
                        {"kind": "release", "tag_name": "2.2.0",
                         "published_at": "2024-04-16T21:46:38Z", "prerelease": False},
                        {"kind": "release", "tag_name": "2.1.2",
                         "published_at": "2022-03-24T17:19:46Z", "prerelease": False},
                    ],
                },
            }
        if scope == "decisions":
            decision_patterns.append(pattern)
            return {
                "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "inventory",
                "result": {
                    "total": 1,
                    "items": [{
                        "ref": "Decision:d1", "status": "accepted",
                        "statement": "移除 simplejson 依赖", "linked_refs": ["Issue#146"],
                    }],
                },
            }
        if entity_ref and entity_ref.startswith("Release:"):
            return {
                "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "aggregate",
                "item": {
                    "entity": entity_ref, "delta_since": "Release:2.1.2",
                    "delta_commit_count": 14, "reachable_commit_count": 200,
                    "total_pull_requests": 2, "next_offset": None,
                    "pr_index": ["PR#372: Drop Python 3.7", "PR#326: Migrate to pyproject"],
                    "pull_requests": [
                        {"ref": "PR#372", "title": "Drop Python 3.7",
                         "merged_at": "2024-04-01T10:00:00Z", "changed_files": ["pyproject.toml"]},
                    ],
                    "file_counts": [{"path": "pyproject.toml", "count": 4}],
                    "decisions": [{"status": "accepted", "statement": "使用 flit_core",
                                   "linked_ref": "PR#326"}],
                    "graph_nodes": [
                        {"id": "r1", "ref": "Release:2.2.0", "type": "Release", "label": "2.2.0"},
                        {"id": "p1", "ref": "PR#372", "type": "PullRequest", "label": "PR#372"},
                    ],
                    "graph_edges": [
                        {"from": "PR#372", "to": "Release:2.2.0", "type": "ReachableIn",
                         "trust_tier": "Git实证"},
                    ],
                    "passages": [dev_passage],
                },
            }
        if entity_ref and entity_ref.startswith("File:"):
            return {
                "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "aggregate",
                "item": {
                    "entity": entity_ref, "total_pull_requests": 1, "next_offset": None,
                    "imports_files": ["src/itsdangerous/exc.py"],
                    "imported_by_files": [
                        "src/itsdangerous/serializer.py",
                        "tests/test_itsdangerous/test_signer.py",
                    ],
                    "defined_functions": [{"qualified_name": "Signer.sign", "name": "sign"}],
                    "pull_requests": [{"ref": "PR#372", "title": "Update signer",
                                       "merged_at": "2024-04-01T10:00:00Z"}],
                    "decisions": [],
                    "graph_nodes": [
                        {"id": "f0", "ref": entity_ref, "type": "File", "label": "signer.py"},
                        {"id": "f1", "ref": "File:src/itsdangerous/exc.py", "type": "File",
                         "label": "exc.py"},
                        {"id": "f2", "ref": "File:tests/test_itsdangerous/test_signer.py",
                         "type": "File", "label": "test_signer.py"},
                    ],
                    "graph_edges": [
                        {"from": entity_ref, "to": "File:src/itsdangerous/exc.py",
                         "type": "Imports", "trust_tier": "AST静态"},
                        {"from": "File:tests/test_itsdangerous/test_signer.py", "to": entity_ref,
                         "type": "Imports", "trust_tier": "AST静态"},
                    ],
                    "passages": [code_passage],
                },
            }
        if entity_ref and entity_ref.startswith("Developer:"):
            return {
                "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "aggregate",
                "item": {
                    "entity": entity_ref, "total_pull_requests": 1, "next_offset": None,
                    "pull_requests": [{
                        "ref": "PR#372", "title": "Update signer",
                        "role": "author+merger", "merged_at": "2024-04-01T10:00:00Z",
                    }],
                    "top_files": [{"path": "src/itsdangerous/signer.py", "count": 5}],
                    "decisions": [{"status": "accepted", "statement": "放弃 Python 3.7",
                                   "linked_ref": "PR#372"}],
                    "graph_nodes": [
                        {"id": "d1", "ref": entity_ref, "type": "Developer", "label": "davidism"},
                        {"id": "p1", "ref": "PR#372", "type": "PullRequest", "label": "PR#372"},
                    ],
                    "graph_edges": [
                        {"from": entity_ref, "to": "PR#372", "type": "Authored",
                         "trust_tier": "官方API"},
                    ],
                    "passages": [dev_passage],
                },
            }
        return {
            "dataset_id": dataset_id, "repo": "pallets/itsdangerous", "mode": "overview",
            "retrieved_at": "2026-11-16T06:31:18Z",
            "entity_counts": {"PullRequest": 80, "Issue": 60, "File": 25},
            "relation_counts": {"MergedAs": 70, "Imports": 15, "Touches": 120},
            "official_releases": ["2.2.0", "2.1.2"],
            "decision_status_counts": {"accepted": 10, "rejected": 3, "proposed": 2},
            "top_developers": [{"login": "davidism", "pr_events": 42}],
            "sample_files": ["src/itsdangerous/signer.py"],
        }

    with patch("app.backend.explore", side_effect=fake_explore):
        page = AppTest.from_file(APP).run()
        page.session_state["ds-exp5-workspace-mode"] = "交互图谱探查（0 费用）"
        page.run()
        assert not page.exception
        # View 1: Overview uses HTML horizontal progress bars (not st.table) & release timeline.
        assert not page.table
        assert any("@davidism" in m.value for m in page.markdown)

        # View 3: Release Delta renders graph cockpit + pr_index + hotspot chart.
        page.session_state["ds-exp5-explorer-section"] = "版本增量总账"
        page.run()
        assert not page.exception
        assert _bidi_payload(page, "historykg_graph_cockpit_v2")["default_layout"] == "swimlane"
        assert any("PR#326: Migrate to pyproject" in m.value for m in page.markdown)

        # View 4: File AST uses ast_flow + AST静态 badge on Imports passage (no file st.code wall).
        page.session_state["ds-exp5-explorer-section"] = "文件 AST 与演化"
        page.run()
        assert not page.exception
        assert _bidi_payload(page, "historykg_graph_cockpit_v2")["default_layout"] == "ast_flow"
        assert any("AST静态" in m.value for m in page.markdown)
        assert not any(c.value == "src/itsdangerous/exc.py" for c in page.code)

        # View 5: Developers & Decisions exposes real statuses (`accepted`/`rejected`/`proposed`)
        # and displays previously discarded developer PR roles, decisions, and passages.
        page.session_state["ds-exp5-explorer-section"] = "开发者与决策"
        page.run()
        assert not page.exception
        status_box = next(s for s in page.selectbox if s.label == "状态筛选")
        assert set(status_box.options) >= {
            "全部状态", "已采纳 (accepted)", "已否决 (rejected)", "提议中 (proposed)",
        }
        status_box.set_value("accepted").run()
        assert not page.exception
        assert "accepted" in decision_patterns
        md_all = "\n".join(m.value for m in page.markdown)
        assert "放弃 Python 3.7" in md_all and "移除 simplejson 依赖" in md_all
        assert any(c.value == '"merged": true' for c in page.code)


def test_real_local_replay_and_cached_queries_when_available(monkeypatch):
    local_dir = ROOT.parent / "local"
    replay_file = local_dir / "itsdangerous-replay.json"
    if not replay_file.is_file():
        pytest.skip("Local frozen replay not present in this checkout")

    monkeypatch.setenv("HISTORYKG_REPLAY_FILE", str(replay_file))
    page = AppTest.from_file(APP, default_timeout=20).run()
    assert not page.exception
    ans0 = _bidi_payload(page, "historykg_direct_answer_v2")
    assert ans0["bullets"]
    assert ans0["bullets"][0]["citations"][0]["num"] == 1  # answer-first, never 51

    # Switch replay capsule to case 3 and verify clean render.
    page.session_state["replay-case-selector"] = 2
    page.run()
    assert not page.exception
    ans2 = _bidi_payload(page, "historykg_direct_answer_v2")
    assert ans2["bullets"][0]["citations"][0]["num"] == 1

    # Smoke-check available cached kg_agent query payloads without hardcoding machine paths.
    queries_dir = local_dir / "cache" / "queries"
    if queries_dir.is_dir():
        monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)
        checked = 0
        for result_path in sorted(queries_dir.glob("*/result.json")):
            payload = json.loads(result_path.read_text(encoding="utf-8"))
            if payload.get("query_mode") != "kg_agent" or not payload.get("claims"):
                continue
            with patch("app.backend.get", return_value=JOB), \
                 patch("app.backend.ask", return_value=payload):
                t = observed(JOB).run()
                t.text_input[1].set_value(payload["query"]["question"])
                next(b for b in t.button if b.label == "查询").click().run()
                assert not t.exception
                # Ensure no raw English context_note tokens leak into visible captions.
                for cap in t.caption:
                    assert not any(
                        tok in cap.value
                        for tok in ("上下文：api_response", "上下文：git_output", "上下文：code")
                    )
            checked += 1
            if checked >= 4:
                break
        assert checked >= 1


def test_bidirectional_cite_and_graph_selection_sync_drawer():
    ev1 = {**EVIDENCE, "evidence_id": "ev-1", "quote": "first verbatim quote",
           "url": "https://api.github.com/repos/example/toy/pulls/10",
           "source_kind": "api_response"}
    ev2 = {**EVIDENCE, "evidence_id": "ev-2", "quote": "second verbatim quote",
           "url": "https://github.com/example/toy/blob/abc/src/mod.py",
           "source_kind": "code"}
    resp = {
        **result(),
        "claims": [
            {"text": "结论一", "evidence_ids": ["ev-1"]},
            {"text": "结论二", "evidence_ids": ["ev-2"]},
        ],
        "evidence": [ev1, ev2],
        "graph_subgraph": {
            "nodes": [
                {"id": "p10", "ref": "PR#10", "type": "PullRequest", "label": "PR#10"},
                {"id": "f1", "ref": "File:src/mod.py", "type": "File", "label": "src/mod.py"},
            ],
            "edges": [
                {"from": "PR#10", "to": "File:src/mod.py", "type": "Touches",
                 "trust_tier": "Git实证"},
            ],
        },
    }
    script = (
        "import json, streamlit as st\n"
        "from app.main import _consume_answer_cite, _consume_graph_selection, show_result\n"
        "if __name__ == '__main__':\n"
        f"    resp = json.loads({json.dumps(json.dumps(resp))})\n"
        "    if st.session_state.get('sim_cite'):\n"
        "        class _FakeRes:\n"
        "            cite = st.session_state['sim_cite']\n"
        "        _consume_answer_cite(_FakeRes(), st.session_state['pfx'], 2)\n"
        "    if st.session_state.get('sim_sel'):\n"
        "        class _FakeGraph:\n"
        "            selection = st.session_state['sim_sel']\n"
        "        _consume_graph_selection(_FakeGraph(), st.session_state['pfx'], 2)\n"
        "    show_result(resp, repo='example/toy')\n"
    )
    page = AppTest.from_string(script).run()
    assert not page.exception
    assert any(c.value == "first verbatim quote" for c in page.code)

    # Extract actual anchor prefix from the active evidence anchor in markdown.
    import re

    m = re.search(r'<a id="([0-9a-f]+-)evidence-1">', "\n".join(x.value for x in page.markdown))
    assert m, "Missing evidence-1 anchor"
    pfx = m.group(1)

    # Simulate clicking `[2]` in Direct Answer card -> drawer switches to second quote.
    page.session_state["pfx"] = pfx
    page.session_state["sim_cite"] = {"num": 2, "_ts": 1001}
    page.run()
    assert not page.exception
    assert any(c.value == "second verbatim quote" for c in page.code)

    # Simulate clicking graph node PR#10 -> drawer focuses PR#10 and jumps to evidence [1].
    page.session_state["sim_cite"] = None
    page.session_state["sim_sel"] = {
        "kind": "node", "ref": "PR#10", "evidence_numbers": [1], "layout": "matrix", "_ts": 2002,
    }
    page.run()
    assert not page.exception
    assert any(c.value == "first verbatim quote" for c in page.code)
    assert any("PR#10" in info.value for info in page.info)
    assert _bidi_payload(page, "historykg_graph_cockpit_v2")["default_layout"] == "matrix"


@pytest.mark.parametrize("repo_name", ["pallets-eco/blinker", "org/third-repo"])
def test_bug5_external_repo_refusal_uses_actual_repo_name(repo_name):
    job = {**JOB, "repo": repo_name}
    resp = result("unsupported", claims=[])
    resp["gaps"] = [{"reason": "external_project", "message": "越仓引用"}]
    with patch("app.backend.get", return_value=job), \
         patch("app.backend.ask", return_value=resp):
        page = observed(job).run()
        page.text_input[1].set_value("看看外部仓库 PR")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        warnings = "\n".join(w.value for w in page.warning)
        assert f"只覆盖 {repo_name}" in warnings
        assert "只覆盖 pallets/itsdangerous" not in warnings


def test_explorer_real_passage_id_shape_without_evidence_id_and_unresolved_file():
    from app.explorer import _cached_explore, _show_file_ast
    from app.visuals import build_evidence_catalog, evidence_levels

    # Real GraphToolbox._passage() records have `passage_id` (int) and NO `evidence_id`.
    real_passages = [
        {
            "passage_id": 1,
            "source_id": "SourceDocument:abc123",
            "start": 10,
            "end": 42,
            "quote": "from .exc import BadSignature",
            "kind": "code",
            "url": "https://github.com/pallets/itsdangerous/blob/deadbeef/src/itsdangerous/signer.py",
            "evidence_role": "Imports",
            "from": "File:src/itsdangerous/signer.py",
            "to": "File:src/itsdangerous/exc.py",
        },
        {
            "passage_id": 2,
            "source_id": "SourceDocument:def456",
            "start": 0,
            "end": 28,
            "quote": "M\tsrc/itsdangerous/signer.py",
            "kind": "git_output",
            "url": "https://github.com/pallets/itsdangerous/commit/1234567890abcdef",
            "evidence_role": "first_parent_name_status",
            "pr": "PR#378",
            "commit_sha": "1234567890abcdef",
        },
    ]
    cat = build_evidence_catalog({"evidence": real_passages})
    assert len(cat["catalog"]) == 2
    assert 1 in cat["entity_to_evidence"]["File:src/itsdangerous/signer.py"]
    assert 1 in cat["entity_to_evidence"]["File:src/itsdangerous/exc.py"]
    assert 2 in cat["entity_to_evidence"]["PR#378"]
    assert 2 in cat["entity_to_evidence"]["Commit:12345678"]
    assert evidence_levels(cat["catalog"][0]) == ("AST静态",)
    assert evidence_levels(cat["catalog"][1]) == ("Git实证",)

    # Unresolved custom path (`status="unresolved"` without `"error"`) renders warning.
    _cached_explore.clear()
    script = (
        "from unittest.mock import patch\n"
        "from app.explorer import _show_file_ast\n"
        "overview = {'repo': 'pallets/itsdangerous', 'sample_files': ['missing.py']}\n"
        "payload = {'item': {'status': 'unresolved'}}\n"
        "with patch('app.explorer._cached_explore', return_value=payload):\n"
        "    _show_file_ast('ds-test', overview)\n"
    )
    page = AppTest.from_string(script).run()
    assert not page.exception
    assert any("未在冻结图谱中找到" in w.value for w in page.warning)
    assert callable(_show_file_ast)


def test_git_release_check_bare_sha_and_no_backticks_in_plain_labels_or_qbar():
    from app.graph_canvas import normalize_subgraph
    from app.visuals import (
        ab_comparison_chart,
        evidence_card_label,
        pr_merge_timeline_chart,
        release_timeline_chart,
        source_ref_label,
    )

    git_rel = {
        "source_kind": "git_output",
        "url": "https://github.com/pallets/itsdangerous/releases",
        "quote": (
            "官方 PR #371 的合并提交：1e9550e9c30a1a9c346fed78815c4b23573ffb73\n"
            "核对冻结的 6 个 GitHub 正式版，按 UTC 发布时间排序。最早正式版：2.2.0。"
        ),
    }
    assert source_ref_label(git_rel) == "PR #371 正式版核验 (→ 2.2.0)"

    git_excluded = {
        "source_kind": "git_output",
        "url": "https://github.com/pallets/itsdangerous/releases",
        "quote": (
            "官方 PR #378 的合并提交：2f69e841d2a979c616a55b226e444694f5d9c962\n"
            "冻结正式版全部不包含该合并提交。"
        ),
    }
    assert source_ref_label(git_excluded) == "PR #378 正式版核验 (未含)"

    bare_sha = {
        "url": "https://github.com/pallets/itsdangerous",
        "quote": "ebed1edcfcda503f244ba2904a7b6f96e6495576",
    }
    assert source_ref_label(bare_sha) == "提交 ebed1edc"

    # Plain-text card label must not inject literal markdown backticks into selectbox/title.
    dunder_file = {
        "source_kind": "code",
        "url": "https://github.com/pallets/itsdangerous/blob/abc/src/itsdangerous/__init__.py",
    }
    assert evidence_card_label(dunder_file) == "src/itsdangerous/__init__.py · 冻结源码"

    # Function node short label prefers `ref` (`::` or dotted suffix) over truncated raw `label`.
    fn_sg = normalize_subgraph({
        "nodes": [
            {
                "id": "fn1",
                "ref": "Function:src/itsdangerous/signer.py::Signer.sign",
                "type": "Function",
                "label": "src/itsdangerous/signer.py sign src/itsdan",
            },
            {
                "id": "fn2",
                "ref": "Function:itsdangerous.signer._make_keys_list",
                "type": "Function",
                "label": "     src/itsdangerous/signer.py _make_keys",
            },
            {
                "id": "fn3",
                "ref": "Function:itsdangerous.signer.Signer.unsign",
                "type": "Function",
                "label": "     src/itsdangerous/signer.py unsign",
            },
        ],
        "edges": [],
    })
    shorts = {n["key"]: n["short"] for n in fn_sg["nodes"]}
    assert shorts["Function:src/itsdangerous/signer.py::Signer.sign"] == "Signer.sign"
    assert shorts["Function:itsdangerous.signer._make_keys_list"] == "_make_keys_list"
    assert shorts["Function:itsdangerous.signer.Signer.unsign"] == "Signer.unsign"

    # Timeline & A/B Altair specs use clean data-space encodings (no pixel value in y/y2).
    rel_spec = release_timeline_chart([
        {"kind": "release", "tag_name": "2.2.0", "published_at": "2024-04-16T00:00:00Z",
         "prerelease": False},
    ]).to_dict()
    assert all("value" not in layer["encoding"].get("y2", {}) for layer in rel_spec["layer"])

    pr_spec = pr_merge_timeline_chart([
        {"ref": "PR#372", "title": "Drop 3.7", "merged_at": "2024-04-01T00:00:00Z"},
    ]).to_dict()
    assert all("value" not in layer["encoding"].get("y", {}) for layer in pr_spec["layer"])

    ab_spec = ab_comparison_chart(agent_result(), result()).to_dict()
    assert ab_spec["facet"]["column"]["sort"][0] == "耗时 (秒)"

    # Question banner must not leak literal markdown backticks around `__version__`.
    resp = result()
    resp["query"]["question"] = "为什么弃用 __version__？"
    with patch("app.backend.get", return_value=JOB), \
         patch("app.backend.ask", return_value=resp):
        page = observed(JOB).run()
        page.text_input[1].set_value("为什么弃用 __version__？")
        next(b for b in page.button if b.label == "查询").click().run()
        assert not page.exception
        qbar = next(m.value for m in page.markdown if '<div class="hk-qtext">' in m.value)
        assert "为什么弃用 __version__？" in qbar
        assert "`__version__`" not in qbar


def test_dual_repo_omits_lecture_tour_buttons_and_renders_cleanly(tmp_path, monkeypatch):
    """Dual-repo frozen demo should render cleanly without hardcoded lecture tour buttons."""
    its_dir = tmp_path / "itsdangerous"
    blinker_dir = tmp_path / "blinker"
    its_dir.mkdir()
    blinker_dir.mkdir()
    (its_dir / "manifest.json").write_text(json.dumps({
        "dataset_id": "dataset:its",
        "profile_version": "full_history_v1",
        "repo": "pallets/itsdangerous",
        "retrieved_at": "2026-11-16T06:31:18Z",
        "sources": [{"id": "s1"}],
    }), encoding="utf-8")
    (blinker_dir / "manifest.json").write_text(json.dumps({
        "dataset_id": "dataset:blinker",
        "profile_version": "full_history_v1",
        "repo": "pallets-eco/blinker",
        "retrieved_at": "2026-11-26T00:00:00Z",
        "sources": [{"id": "s2"}],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(its_dir))
    monkeypatch.setenv("HISTORYKG_EXTRA_DATASET_DIRS", str(blinker_dir))

    page = AppTest.from_file("../app/main.py", default_timeout=20).run()
    assert not page.exception
    assert not any("导览" in b.label for b in page.button)
    assert page.sidebar.selectbox[0].value == "DeepSeek"


def test_frozen_demo_can_switch_to_new_repo_and_pass_session_api_key(tmp_path, monkeypatch):
    """Frozen demo exposes '+ 导入新仓库' and sidebar DeepSeek/OpenAI API key settings."""
    its_dir = tmp_path / "itsdangerous"
    its_dir.mkdir()
    (its_dir / "manifest.json").write_text(json.dumps({
        "dataset_id": "dataset:its",
        "profile_version": "full_history_v1",
        "repo": "pallets/itsdangerous",
        "retrieved_at": "2026-11-16T06:31:18Z",
        "sources": [{"id": "s1"}],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(its_dir))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)

    with patch("app.backend.start", return_value=JOB) as start, \
         patch("app.backend.get", return_value=JOB):
        page = AppTest.from_file("../app/main.py", default_timeout=20).run()
        assert not page.exception
        assert page.sidebar.selectbox[0].value == "DeepSeek"
        # Enter a session API key in sidebar and switch repo selector to "+ 导入新仓库".
        key_input = next(w for w in page.sidebar.text_input if w.label == "API Key")
        key_input.set_value("sk-session-only-secret")
        page.session_state["active-demo-repo"] = "+ 导入新仓库"
        page = page.run()
        assert not page.exception
        url_input = next(w for w in page.main.text_input if w.label == "仓库链接")
        url_input.set_value("https://github.com/pallets/click")
        submit_btn = next(b for b in page.main.button if b.label == "开始整理")
        page = submit_btn.click().run()
        assert not page.exception
        start.assert_called_once()
        args, kwargs = start.call_args
        assert args == ("https://github.com/pallets/click",)
        assert kwargs["llm_override"]["preset"] == "DeepSeek"
        assert kwargs["llm_override"]["api_key"] == "sk-session-only-secret"
        assert kwargs["llm_override"]["model_id"] == "deepseek-chat"
        assert kwargs["llm_override"]["base_url"] == "https://api.deepseek.com/v1"


def test_pr_merge_timeline_stacks_dense_cluster_without_collision():
    """Dense PR bursts within a few days must occupy distinct vertical lanes."""
    from app.visuals import pr_merge_timeline_chart

    prs = [
        {
            "ref": f"PR#{370 + i}",
            "title": f"Change {i}",
            "merged_at": f"2024-04-{12 + (i % 4):02d}T10:00:00Z",
        }
        for i in range(6)
    ] + [
        {"ref": "PR#352", "title": "Earlier", "merged_at": "2023-07-01T10:00:00Z"},
    ]
    spec = pr_merge_timeline_chart(prs).to_dict()
    rows = next(
        layer["data"]["values"]
        for layer in spec["layer"]
        if isinstance(layer.get("data"), dict)
        and isinstance(layer["data"].get("values"), list)
        and layer["data"]["values"]
        and "lane" in layer["data"]["values"][0]
    )
    april_lanes = [r["lane"] for r in rows if r["date"].startswith("2024-04")]
    assert len(set(april_lanes)) == 6


def test_closure_audit_comparison_chart_preserves_unknown_merge_status():
    """Missing PR merge status must never be misclassified as merged."""
    from app.visuals import closure_audit_comparison_chart

    # 1. Existing Blinker dataset (unknown=0) keeps the 4-bar layout unchanged.
    blinker_rows = closure_audit_comparison_chart({
        "has_closure_data": True,
        "official_closes_count": 5,
        "claims_to_close_count": 5,
        "claim_only_count": 1,
        "official_only_count": 1,
        "unmerged_claims_count": 1,
        "unknown_merge_count": 0,
        "claim_only_unmerged_count": 1,
        "claim_only_unknown_count": 0,
    }).to_dict()["data"]["values"]
    assert {r["category"]: r["count"] for r in blinker_rows} == {
        "重合确认 (官方∩文本)": 4,
        "仅官方绑定 (仅Closes)": 1,
        "仅文本声称·已合并": 0,
        "仅文本声称·未合并红警": 1,
    }

    # 2. Simulated removal of PR #57 merge status record (has_data=True).
    unknown_rows = closure_audit_comparison_chart({
        "has_closure_data": True,
        "official_closes_count": 5,
        "claims_to_close_count": 5,
        "claim_only_count": 1,
        "official_only_count": 1,
        "unmerged_claims_count": 0,
        "unknown_merge_count": 1,
    }).to_dict()["data"]["values"]
    unknown_map = {r["category"]: r["count"] for r in unknown_rows}
    assert unknown_map["仅文本声称·已合并"] == 0
    assert unknown_map["仅文本声称·合并状态未知"] == 1
    assert unknown_map["仅文本声称·未合并红警"] == 0

    # 3. No official closure data + unknown merge status.
    no_data_rows = closure_audit_comparison_chart({
        "has_closure_data": False,
        "official_closes_count": 0,
        "claims_to_close_count": 3,
        "unmerged_claims_count": 1,
        "unknown_merge_count": 1,
    }).to_dict()["data"]["values"]
    assert {r["category"]: r["count"] for r in no_data_rows} == {
        "文本声称·已合并": 1,
        "文本声称·合并状态未知": 1,
        "文本声称·未合并红警": 1,
    }


def test_projector_mode_preserves_session_api_key_and_provider_switch_clears_key(
    tmp_path, monkeypatch
):
    d1 = tmp_path / "its"
    d1.mkdir()
    (d1 / "manifest.json").write_text(json.dumps({
        "dataset_id": JOB["dataset_id"],
        "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1",
        "sources": ["a"],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(d1))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    with patch("app.backend.ask", return_value=agent_result()) as ask:
        page = AppTest.from_file(APP, default_timeout=20).run()
        assert not page.exception

        # 1. Enter session key in sidebar.
        key_input = next(w for w in page.sidebar.text_input if w.label == "API Key")
        key_input.set_value("sk-projector-persist-test").run()
        assert not page.exception

        # 2. Turn projector mode ON — sidebar unmounts, yet asking still passes the saved key.
        proj_toggle = next(t for t in page.toggle if t.label == "教室投影模式")
        proj_toggle.set_value(True).run()
        assert not page.exception
        q_input = next(w for w in page.main.text_input if w.label == "想了解这个项目的哪段历史？")
        q_input.set_value("投影模式测试问题")
        next(b for b in page.main.button if b.label == "查询").click().run()
        assert not page.exception
        ask.assert_called_once()
        assert ask.call_args.kwargs["llm_override"]["api_key"] == "sk-projector-persist-test"

        # 3. Turn projector mode OFF — sidebar restores the exact API Key.
        proj_toggle = next(t for t in page.toggle if t.label == "教室投影模式")
        proj_toggle.set_value(False).run()
        assert not page.exception
        restored_key = next(w for w in page.sidebar.text_input if w.label == "API Key")
        assert restored_key.value == "sk-projector-persist-test"

        # 4. Switching provider preset clears the old API key to prevent cross-provider leakage.
        preset_box = next(s for s in page.sidebar.selectbox if s.label == "模型服务商")
        preset_box.select("OpenAI").run()
        assert not page.exception
        cleared_key = next(w for w in page.sidebar.text_input if w.label == "API Key")
        assert cleared_key.value == ""


def test_missing_api_key_shows_actionable_warning_instead_of_red_error(tmp_path, monkeypatch):
    d1 = tmp_path / "its"
    d1.mkdir()
    (d1 / "manifest.json").write_text(json.dumps({
        "dataset_id": JOB["dataset_id"],
        "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1",
        "sources": ["a"],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(d1))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    missing_res = {
        **result(),
        "status": "error",
        "claims": [],
        "error": {"code": "missing_api_key", "run_id": None},
    }
    with patch("app.backend.ask", return_value=missing_res):
        page = AppTest.from_file(APP, default_timeout=20).run()
        q_input = next(w for w in page.main.text_input if w.label == "想了解这个项目的哪段历史？")
        q_input.set_value("无 Key 测试")
        next(b for b in page.main.button if b.label == "查询").click().run()
        assert not page.exception
        assert not page.error
        assert any("API Key" in w.value for w in page.warning)
        assert any("只查证据" in info.value for info in page.info)


def test_ask_and_start_without_project_config_supply_default_ledger(tmp_path, monkeypatch):
    from app import backend

    monkeypatch.delenv("HISTORYKG_PROJECT_CONFIG", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(backend.pipeline, "ROOT", tmp_path)
    override = {
        "preset": "DeepSeek",
        "api_key": "sk-direct-mode-test",
        "model_id": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
    }

    with patch.object(backend, "query") as mock_query:
        mock_query.return_value.model_dump.return_value = result()
        backend.ask("toy_v1", "直连测试", llm_override=override)
    ask_cfg = mock_query.call_args.kwargs["config"]
    assert ask_cfg["budget"]["ledger_path"] == str(tmp_path / ".local/usage.sqlite3")
    assert ask_cfg["budget"]["mode"] == "provider_balance"

    with patch.object(backend.pipeline, "start_build", return_value=JOB) as mock_start:
        backend.start("https://github.com/example/toy", llm_override=override)
    assert mock_start.call_args.args[0].profile == "full_history_v1"
    start_cfg = mock_start.call_args.kwargs["config"]
    assert start_cfg["budget"]["ledger_path"] == str(tmp_path / ".local/usage.sqlite3")
    assert start_cfg["budget"]["mode"] == "provider_balance"


def test_neo4j_error_and_stage_blocked_show_actionable_messages(tmp_path, monkeypatch):
    d1 = tmp_path / "its"
    d1.mkdir()
    (d1 / "manifest.json").write_text(json.dumps({
        "dataset_id": JOB["dataset_id"],
        "repo": "pallets/itsdangerous",
        "profile_version": "full_history_v1",
        "sources": ["a"],
    }), encoding="utf-8")
    monkeypatch.setenv("HISTORYKG_DEMO_DATASET_DIR", str(d1))
    monkeypatch.delenv("HISTORYKG_EXTRA_DATASET_DIRS", raising=False)
    monkeypatch.delenv("HISTORYKG_REPLAY_FILE", raising=False)

    neo4j_err = {
        **result(),
        "status": "error",
        "claims": [],
        "error": {
            "code": "query_validation_or_io",
            "type": "ValueError",
            "message": "请配置neo4j_uri或HISTORYKG_NEO4J_URI",
        },
    }
    with patch("app.backend.ask", return_value=neo4j_err):
        page = AppTest.from_file(APP, default_timeout=20).run()
        q_input = next(w for w in page.main.text_input if w.label == "想了解这个项目的哪段历史？")
        q_input.set_value("Neo4j 未启动测试")
        next(b for b in page.main.button if b.label == "查询").click().run()
        assert not page.exception
        assert any("Neo4j" in w.value for w in page.warning)

    monkeypatch.delenv("HISTORYKG_DEMO_DATASET_DIR", raising=False)
    blocked_job = {
        **JOB,
        "status": "blocked",
        "stage": "extract",
        "error": {"code": "stage_blocked", "stage": "extract"},
    }
    with patch("app.backend.get", return_value=blocked_job):
        page = observed(blocked_job).run()
        assert not page.exception
        assert any("抽取决定与理由阶段已暂停" in e.value for e in page.error)




