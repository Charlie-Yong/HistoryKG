"""Thin adapters to P1/P2. No collection, graph or model orchestration lives here."""

from historykg import pipeline
from historykg.contracts import BuildRequest_v1, QueryRequest_v1
from historykg.ingest.github import FULL_HISTORY
from historykg.llm import gateway
from historykg.query import explore_graph, query

DEFAULT_PROVIDER_PRESET = "DeepSeek"
LOCAL_DEFAULT_PRESET = "本机默认通道（免填 Key）"
CUSTOM_OPENAI_PRESET = "自定义 OpenAI 兼容接口"

LLM_PROVIDER_PRESETS = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com/v1",
        "model_id": "deepseek-chat",
        "placeholder": "sk-...",
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "model_id": "gpt-4o-mini",
        "placeholder": "sk-...",
    },
    "阿里云百炼（通义千问）": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_id": "qwen-plus",
        "placeholder": "sk-...",
    },
    CUSTOM_OPENAI_PRESET: {
        "base_url": "",
        "model_id": "",
        "placeholder": "填写接口对应的 API Key",
    },
    LOCAL_DEFAULT_PRESET: {
        "base_url": "",
        "model_id": "",
        "placeholder": "沿用本机默认配置，无需填写",
    },
}


def _apply_llm_override(config: dict, llm_override: dict | None) -> tuple[dict, str | None]:
    """Apply session-scoped OpenAI-compatible provider settings without persisting credentials."""
    if not llm_override:
        return config, None
    preset = str(llm_override.get("preset") or DEFAULT_PROVIDER_PRESET)
    api_key = str(llm_override.get("api_key") or "").strip()
    if preset == LOCAL_DEFAULT_PRESET or not api_key:
        return config, None
    defaults = LLM_PROVIDER_PRESETS.get(preset, {})
    base_url = str(llm_override.get("base_url") or defaults.get("base_url") or "").strip()
    model_id = str(llm_override.get("model_id") or defaults.get("model_id") or "").strip()
    if not base_url or not model_id:
        raise ValueError("使用自定义 API Key 时，请填写完整的接口地址（Base URL）和模型名称。")
    override_fields = {
        "provider": gateway.OPENAI_COMPATIBLE,
        "base_url": base_url,
        "model_id": model_id,
        "visible_version": f"{preset}/{model_id}",
        "thinking": "disabled",
    }
    updated = dict(config)
    answer_cfg = {**dict(updated.get("answer") or {}), **override_fields}
    answer_cfg.pop("route", None)
    model_cfg = {**dict(updated.get("model") or {}), **override_fields}
    model_cfg.pop("route", None)
    updated["answer"] = answer_cfg
    updated["model"] = model_cfg
    updated["budget"] = pipeline.default_budget(updated)
    return updated, api_key


def start(repo_url, *, llm_override=None):
    config, api_key = _apply_llm_override(pipeline.load_config(), llm_override)
    if config.get("budget", {}).get("mode") == "provider_balance":
        request = BuildRequest_v1(repo_url=repo_url, profile=FULL_HISTORY)
    else:
        request = BuildRequest_v1(repo_url=repo_url)
    return pipeline.start_build(request, config=config, runtime_api_key=api_key)


def get(job_id):
    return pipeline.get_build(job_id, config=pipeline.load_config())


def resume(job_id, *, llm_override=None):
    config, api_key = _apply_llm_override(pipeline.load_config(), llm_override)
    return pipeline.resume_build(job_id, config=config, runtime_api_key=api_key)


def ask(dataset_id, question, kind="search", *, answer_mode="kg_agent", llm_override=None):
    answer_mode = answer_mode or "kg_agent"
    if answer_mode == "evidence":
        answer_mode = "evidence_only"
    filters = {"answer_mode": answer_mode}
    base_cfg, api_key = _apply_llm_override(pipeline.load_config(), llm_override)
    with gateway.runtime_api_key(api_key):
        result = query(
            QueryRequest_v1(dataset_id=dataset_id, question=question, kind=kind, filters=filters),
            config=pipeline.query_config(base_cfg),
        )
    return result.model_dump(mode="json")


def explore(
    dataset_id,
    *,
    entity_ref=None,
    scope=None,
    pattern=None,
    since_ref=None,
    offset=0,
):
    """Zero-LLM read-only Neo4j explorer for overview, aggregate, and inventory views."""
    return explore_graph(
        dataset_id,
        entity_ref=entity_ref,
        scope=scope,
        pattern=pattern,
        since_ref=since_ref,
        offset=offset,
        config=pipeline.query_config(pipeline.load_config()),
    )
