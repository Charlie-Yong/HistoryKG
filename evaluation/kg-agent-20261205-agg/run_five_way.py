"""Run the 3 single-turn / zero-retrieval baselines on locked Group G (8 dual-repo questions).

Together with the already-locked `text_agent` and `kg_agent` results in `action2_summary.json`,
this produces a clean 5-arm, same-model (`bailian/deepseek-v4.1-flash-1017`, `reasoning_effort=low`)
comparison on the exact same 8 cross-entity aggregation questions across `itsdangerous` & `blinker`:
  1. bare_llm        : zero retrieval, model parametric memory only
  2. single_text_rag : single-turn FTS5 text RAG (`system="A"`, `answer_mode="fast"`)
  3. single_kg_rag   : single-turn legacy KG RAG (`system="B"`, `answer_mode="fast"`)
  4. text_agent      : multi-step non-graph agent (locked in action2_summary.json)
  5. kg_agent        : multi-step KG aggregate agent (locked in action2_summary.json)
"""

from __future__ import annotations

import argparse
import io
import json
import secrets
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

from pydantic import BaseModel, Field

from historykg.llm import gateway
from historykg.llm.budget import BudgetLedger
from historykg.query import query

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
LOCAL = WORKSPACE / "local"
DEFAULT_NEO4J = "bolt://127.0.0.1:19687"
REPOS = ("itsdangerous", "blinker")

BARE_PROMPT = (
    "你是资深开源项目史顾问。本次评估不提供任何外部检索、工具或文档。"
    "请仅凭自身已有知识准确、具体地回答用户关于指定 GitHub 仓库的问题；"
    "若你对具体 PR 编号、官方状态、精确时间戳或源码细节不确定，请如实说明不确定，不要编造。"
)


class BareAnswer(BaseModel):
    claims: list[str] = Field(default_factory=list, description="简明、具体的分点结论。")
    uncertainties: list[str] = Field(
        default_factory=list, description="你无法确认的具体编号、时间或细节。"
    )


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: object) -> None:
    gateway.save_json(path, value)


def _run_bare_llm(item: dict, repo_full: str, dataset_id: str, arm_root: Path) -> dict:
    from run_action2 import snapshot_ledger  # noqa: PLC0415

    ledger = arm_root / "ledger.sqlite3"
    BudgetLedger(ledger, None, provider_balance=True)
    config = {
        "provider": "deepseek",
        "model_id": "deepseek-flash",
        "route": gateway.BAILIAN_FLASH,
        "thinking": "enabled",
        "reasoning_effort": "low",
        "max_output_tokens": 8192,
        "max_retries": 2,
        "timeout_seconds": 60,
    }
    request = gateway.prepare_request(
        task="answer",
        dataset_id=dataset_id,
        payload={"repo": repo_full, "question": item["question"]},
        config=config,
        prompt=BARE_PROMPT,
        prompt_version="bare_llm_group_g_v1",
        output_schema=BareAnswer.model_json_schema(),
        output_root=arm_root / "answer",
    )
    before = snapshot_ledger(ledger)
    started = time.perf_counter()
    run = gateway.run_request(
        request,
        budget={"mode": "provider_balance", "ledger_path": str(ledger)},
        validator=BareAnswer.model_validate,
    )
    elapsed = time.perf_counter() - started
    after = snapshot_ledger(ledger)
    usage = run.get("usage") or {}
    parsed = run.get("parsed") or {}
    claims = [
        {"text": str(text), "evidence_ids": []}
        for text in (parsed.get("claims") or ())
        if str(text).strip()
    ]
    new_req = run.get("new_requests", 0)
    ledger_delta = after["attempts"] - before["attempts"]
    isolation_ok = new_req >= 1 and ledger_delta == new_req and not run.get("cache_hit")
    return {
        "id": item["id"],
        "repo": item["repo"],
        "family": item["family"],
        "arm": "bare_llm",
        "status": "ok" if run["status"] == "ok" else "error",
        "wall_seconds": round(elapsed, 3),
        "steps": 1,
        "neo4j_paths": 0,
        "new_requests": new_req,
        "ledger_delta": ledger_delta,
        "isolation_ok": isolation_ok,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
        "charge_micro_cny": after["micro_cny"] - before["micro_cny"],
        "citations": {"checked": 0, "valid": 0, "duplicate_ids": 0, "dangling_ids": []},
        "result": {
            "status": "ok" if run["status"] == "ok" else "error",
            "claims": claims,
            "gaps": parsed.get("uncertainties") or [],
            "evidence": [],
            "error": run.get("error"),
        },
    }


def _run_single_rag(
    item: dict,
    arm: str,
    system: str,
    runtime: Path,
    arm_root: Path,
    sources: dict[str, dict],
    dataset_id: str,
    *,
    neo4j_uri: str,
) -> dict:
    from run_action2 import citation_audit, snapshot_ledger  # noqa: PLC0415

    ledger = arm_root / "ledger.sqlite3"
    BudgetLedger(ledger, None, provider_balance=True)
    request = {
        "dataset_id": dataset_id,
        "question": item["question"],
        "kind": "search",
        "filters": {"answer_mode": "fast"},
    }
    cfg = {
        "system": system,
        "database_url": f"sqlite:///{runtime / 'collector.sqlite3'}",
        "neo4j_uri": neo4j_uri,
        "answer": {
            "route": gateway.BAILIAN_FLASH,
            "model_id": "deepseek-flash",
            "thinking": "enabled",
            "reasoning_effort": "low",
            "timeout_seconds": 45,
            "max_output_tokens": 8192,
            "max_retries": 1,
        },
        "budget": {"mode": "provider_balance", "ledger_path": str(ledger)},
        "answer_output_root": arm_root / "answer",
        "query_output_root": arm_root / "queries",
        "query_mode": "cypher_subgraph",
        "query_expansion": True,
    }
    before = snapshot_ledger(ledger)
    with redirect_stdout(io.StringIO()):
        started = time.perf_counter()
        result = query(request, config=cfg).model_dump(mode="json")
        elapsed = time.perf_counter() - started
    after = snapshot_ledger(ledger)
    usage = result.get("usage") or {}
    new_req = usage.get("new_requests", usage.get("actual_requests", 0))
    ledger_delta = after["attempts"] - before["attempts"]
    exp_cache = bool((result.get("query_expansion") or {}).get("cache_hit"))
    isolation_ok = (
        new_req >= 1
        and ledger_delta == new_req
        and not exp_cache
        and usage.get("new_charge_upper_cny", 0) == usage.get("charged_upper_cny", 0)
    )
    raw_artifact = (result.get("artifacts") or {}).get("query_run")
    if raw_artifact:
        try:
            result["artifacts"]["query_run"] = str(Path(raw_artifact).relative_to(runtime))
        except ValueError:
            result["artifacts"]["query_run"] = Path(raw_artifact).name
    return {
        "id": item["id"],
        "repo": item["repo"],
        "family": item["family"],
        "arm": arm,
        "system": system,
        "status": result["status"],
        "wall_seconds": round(elapsed, 3),
        "steps": 1,
        "neo4j_paths": len(result.get("paths") or []),
        "new_requests": new_req,
        "ledger_delta": ledger_delta,
        "isolation_ok": isolation_ok,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
        "charge_micro_cny": after["micro_cny"] - before["micro_cny"],
        "citations": citation_audit(result, sources),
        "result": result,
    }


def _make_blind_packet(rows: list[dict], lock: dict) -> tuple[dict, dict]:
    by_q = {q["id"]: q for q in lock["questions"]}
    blind_entries, key_map = [], {}
    for row in rows:
        anon = f"FW-{secrets.token_hex(3).upper()}"
        key_map[anon] = {"id": row["id"], "arm": row["arm"]}
        ev_map = {
            e["evidence_id"]: f"E{i}"
            for i, e in enumerate(row["result"].get("evidence") or [], 1)
        }
        blind_entries.append({
            "anon_id": anon,
            "question_id": row["id"],
            "repo": row["repo"],
            "question": by_q[row["id"]]["question"],
            "rubric": by_q[row["id"]]["rubric"],
            "status": row["status"],
            "error": row["result"].get("error"),
            "claims": [
                {
                    "text": c["text"],
                    "ev": [ev_map.get(eid, eid) for eid in c.get("evidence_ids") or []],
                }
                for c in (row["result"].get("claims") or [])
            ],
            "gaps": row["result"].get("gaps") or [],
            "evidence": [
                {
                    "tag": ev_map[e["evidence_id"]],
                    "url": e.get("url"),
                    "source_kind": e.get("source_kind"),
                    "quote": (e.get("quote") or "")[:900],
                }
                for e in (row["result"].get("evidence") or [])
            ],
        })
    blind_entries.sort(key=lambda r: (r["question_id"], r["anon_id"]))
    return {"entries": blind_entries}, key_map


def main():
    sys.path.insert(0, str(HERE))
    from run_action2 import load_pool  # noqa: PLC0415

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=LOCAL / "eval-stage4")
    parser.add_argument("--datasets", type=Path, default=LOCAL / "datasets")
    parser.add_argument("--neo4j", default=DEFAULT_NEO4J)
    parser.add_argument("--attempt", default="fiveway1")
    parser.add_argument(
        "--arms",
        default="bare_llm,single_text_rag,single_kg_rag",
        help="Comma-separated subset of bare_llm,single_text_rag,single_kg_rag",
    )
    args = parser.parse_args()
    wanted_arms = {a.strip() for a in args.arms.split(",") if a.strip()}

    pools, dataset_ids, repo_names, hashes = {}, {}, {}, {}
    for repo in REPOS:
        ds = args.datasets / repo
        manifest = _read_json(ds / "manifest.json")
        dataset_ids[repo] = manifest["dataset_id"]
        repo_names[repo] = manifest["repo"]
        if wanted_arms & {"single_text_rag", "single_kg_rag"}:
            pools[repo], hashes[repo] = load_pool(ds)

    lock = _read_json(HERE / "lock-G.json")
    out_root = args.runtime / "runs" / args.attempt / "G_baselines"
    out_root.mkdir(parents=True, exist_ok=True)

    rows = []
    for item in lock["questions"]:
        repo = item["repo"]
        if "bare_llm" in wanted_arms:
            bare = _run_bare_llm(
                item, repo_names[repo], dataset_ids[repo], out_root / "bare_llm" / item["id"],
            )
            rows.append(bare)
            print(
                f"[G_base] {item['id']} bare_llm       status={bare['status']} "
                f"t={bare['wall_seconds']}s tok={bare['total_tokens']} "
                f"cny={bare['charge_micro_cny']/1e6:.5f} iso={bare['isolation_ok']}",
                flush=True,
            )
        for arm, sys_code in (("single_text_rag", "A"), ("single_kg_rag", "B")):
            if arm not in wanted_arms:
                continue
            rec = _run_single_rag(
                item, arm, sys_code, args.runtime, out_root / arm / item["id"],
                pools[repo], dataset_ids[repo], neo4j_uri=args.neo4j,
            )
            rows.append(rec)
            print(
                f"[G_base] {item['id']} {arm:15s} status={rec['status']} "
                f"t={rec['wall_seconds']}s paths={rec['neo4j_paths']} "
                f"tok={rec['total_tokens']} cny={rec['charge_micro_cny']/1e6:.5f} "
                f"cit={rec['citations']['valid']}/{rec['citations']['checked']} "
                f"iso={rec['isolation_ok']}",
                flush=True,
            )

    rag_rows = [r for r in rows if r["arm"] in {"single_text_rag", "single_kg_rag"}]
    packet, key_map = _make_blind_packet(rag_rows, lock)
    _write_json(out_root / "raw_results.json", {"hashes": hashes, "rows": rows})
    _write_json(out_root / "rag_blind_packet.json", packet)
    _write_json(out_root / "rag_blind_key.json", key_map)
    total_cny = sum(r["charge_micro_cny"] for r in rows) / 1e6
    total_tok = sum(r["total_tokens"] for r in rows)
    print(
        f"DONE: {len(rows)} isolated runs, total_tokens={total_tok:,}, "
        f"total_cny={total_cny:.4f}, all_isolated={all(r['isolation_ok'] for r in rows)}",
        flush=True,
    )


if __name__ == "__main__":
    main()
