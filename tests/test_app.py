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
        assert [x.label for x in test.text_input] == ["仓库链接"]
        test.run()  # a page rerun only observes the persistent task
        start.assert_not_called()


@pytest.mark.parametrize("status", ["ready", "partial"])
def test_ready_and_partial_offer_question(status):
    job = {**JOB, "status": status}
    with patch("app.backend.get", return_value=job):
        test = observed(job).run()
        assert not test.exception
        assert len(test.text_input) == 2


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
        assert any(item.value == "原文查证" for item in page.subheader)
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
        rendered = "\n".join(x.value for x in test.markdown)
        notices = [x.value for category in [test.success, test.info, test.warning, test.error]
                   for x in category]
        assert message in notices
        if status == "ok":
            assert rendered.index("合成结论一") < rendered.index("合成结论二")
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
    rendered = "\n".join(x.value for x in test.markdown)
    anchors = re.findall(r'<a id="([^"]+)">', rendered)
    assert len(anchors) == len(set(anchors)) == 2
    assert all(f"](#{anchor})" in rendered for anchor in anchors)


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
        assert any("展开证据 1 · [官方API]" in label for label in labels)
        rendered = "\n".join(item.value for item in page.markdown)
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
        assert any("[文本声称]" in item.label for item in page.expander)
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
        assert "只覆盖 pallets/itsdangerous" in warnings
        assert not any("合成结论" in item.value for item in page.markdown)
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
