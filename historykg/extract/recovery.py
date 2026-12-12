"""Read-only preflight and opt-in recovery for a completed extraction cohort."""

from pathlib import Path
from uuid import uuid4

from historykg.contracts import SourceDocument, Subject
from historykg.io import read_json, read_jsonl
from historykg.llm.gateway import run_request, transient_error

from .stage import _extract, _fit_chunks, _prepare_chunk, _selected_units, _subject_subset


def recover_extraction(root: Path, *, config: dict, budget: dict | None = None) -> dict:
    """No budget means planning only. Keep the original P4 results unchanged."""
    root = Path(root)
    original = read_json(root / "p4/result.json")
    units = _selected_units(root, config)
    selected = sorted(u["unit_id"] for u in units)
    if original.get("unit_ids", selected) != selected:
        raise ValueError("unit_ids 与原抽取范围不一致")
    sources = {s["source_id"]: s for s in read_jsonl(root / "sources.jsonl", SourceDocument)}
    catalog = {s["subject_id"]: s for s in read_jsonl(root / "subjects.jsonl", Subject)}
    repo = next(iter(sources.values()))["repo"]
    stored = {}
    retry = set()
    for unit in units:
        if unit["completeness"] == "unread":
            continue
        chunks = _fit_chunks(root, unit, sources, catalog, repo, config)
        for index, visible in enumerate(chunks):
            subjects = (
                _subject_subset(unit, visible, repo, catalog)
                if config.get("full_history")
                else list(catalog.values())
            )
            request = _prepare_chunk(
                root, unit, visible, index, len(chunks), subjects, repo, config, persist=False
            )
            rid = request["run_id"]
            cache = Path(request["output_directory"]) / "result.json"
            if not cache.is_file():
                raise ValueError("缺少原抽取缓存或请求配置已变更，停止补跑")
            result = read_json(cache)
            if result["run_id"] != rid or result["status"] not in {"ok", "failed"}:
                raise ValueError("抽取缓存不匹配")
            stored[rid] = result
            if result["status"] == "failed" and transient_error((result["attempts"] or [{}])[-1]):
                retry.add(rid)
                if budget is not None:
                    prior = (result.get("budget") or {}).get("ledger_path")
                    if (
                        not prior
                        or not Path(prior).is_file()
                        or not Path(prior).samefile(budget["ledger_path"])
                    ):
                        raise ValueError("必须沿用原预算账本")
    if list(stored) != original["model_run_ids"]:
        raise ValueError("原分块与当前请求不一致，停止补跑")
    plan = {
        "chunks": len(stored),
        "cached_ok": sum(r["status"] == "ok" for r in stored.values()),
        "retryable": len(retry),
        "permanent_failures": sum(
            r["status"] == "failed" and rid not in retry for rid, r in stored.items()
        ),
    }
    if budget is None or not retry:
        return {"plan": plan, "executed": False}

    def replay(request, *, budget, validator):
        rid = request["run_id"]
        cached = stored[rid]
        if rid in retry:
            return run_request(request, budget=budget, validator=validator)
        if cached["status"] == "ok":
            validator(cached["parsed"])
        return {**cached, "cache_hit": True, "new_requests": 0}

    out = root / ".local" / "recovery" / uuid4().hex / "p4"
    result = _extract(root, config, budget, out, replay)
    return {"plan": plan, "executed": True, "result": result}
