"""Run Action 2 experiments (Group G ablation, legacy-5 recheck, FN sensitivity, refusal)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import secrets
import sqlite3
import sys
import time
from contextlib import closing, redirect_stdout
from pathlib import Path

from historykg.io import read_jsonl
from historykg.llm import gateway
from historykg.llm.budget import BudgetLedger
from historykg.query import query

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
REPO_ROOT = HERE.parents[1]
LOCAL = WORKSPACE / "local"
STAGE3_DIR = REPO_ROOT / "evaluation" / "kg-agent-20261205"
DEFAULT_NEO4J = "bolt://127.0.0.1:19687"
REPOS = ("itsdangerous", "blinker")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    gateway.save_json(path, value)


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot_ledger(path: Path) -> dict:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        count = db.execute("SELECT count(*) FROM attempts").fetchone()[0]
        micro = db.execute("SELECT coalesce(sum(charged),0) FROM attempts").fetchone()[0]
    return {"sha256": file_sha(path), "attempts": count, "micro_cny": micro}


def load_pool(dataset: Path) -> tuple[dict[str, dict], dict[str, str]]:
    paths = [dataset / "sources.jsonl", dataset / "git-evidence.jsonl"]
    sources: dict[str, dict] = {}
    for path in paths:
        for row in read_jsonl(path):
            sid = row["source_id"]
            if sid in sources:
                raise ValueError(f"Repeated source ID: {sid}")
            if hashlib.sha256(row["text"].encode("utf-8")).hexdigest() != row["text_sha256"]:
                raise ValueError(f"Frozen text hash mismatch: {sid}")
            sources[sid] = row
    return sources, {path.name: file_sha(path) for path in paths}


def citation_audit(result: dict, sources: dict[str, dict]) -> dict:
    evidence = result.get("evidence") or []
    unique_ids = {item["evidence_id"] for item in evidence}
    dangling = sorted(
        {
            eid
            for ref in (result.get("claims") or []) + (result.get("paths") or [])
            for eid in ref.get("evidence_ids") or []
        }
        - unique_ids
    )
    rows = []
    for item in evidence:
        start, end = item["start"], item["end"]
        original = sources.get(item["source_id"])
        valid = (
            original is not None
            and item["dataset_id"] == original["dataset_id"]
            and item["url"] == original["url"]
            and item["text_sha256"] == original["text_sha256"]
            and type(start) is int
            and type(end) is int
            and 0 <= start < end <= len(original["text"])
            and original["text"][start:end] == item["quote"]
        )
        rows.append(
            {
                "evidence_id": item["evidence_id"],
                "source_id": item["source_id"],
                "start": start,
                "end": end,
                "valid": valid,
            }
        )
    return {
        "checked": len(rows),
        "valid": sum(r["valid"] for r in rows),
        "duplicate_ids": len(rows) - len(unique_ids),
        "dangling_ids": dangling,
    }


def run_one(
    item: dict,
    arm: str,
    runtime: Path,
    arm_root: Path,
    sources: dict[str, dict],
    dataset_id: str,
    *,
    neo4j_uri: str,
    pair_order: int = 0,
    expect_zero_calls: bool = False,
) -> dict:
    ledger = arm_root / "ledger.sqlite3"
    BudgetLedger(ledger, None, provider_balance=True)
    request = {
        "dataset_id": dataset_id,
        "question": item["question"],
        "kind": "search",
        "filters": {"answer_mode": arm},
    }
    cfg = {
        "database_url": f"sqlite:///{runtime / 'collector.sqlite3'}",
        "neo4j_uri": neo4j_uri,
        "answer": {"timeout_seconds": 45, "max_output_tokens": 8192},
        "agent": {"reasoning_effort": "low", "max_steps": 6},
        "budget": {"mode": "provider_balance", "ledger_path": str(ledger)},
        "answer_output_root": arm_root / "answer",
        "query_output_root": arm_root / "queries",
        "query_mode": "cypher_subgraph",
    }
    before = snapshot_ledger(ledger)
    with redirect_stdout(io.StringIO()):
        started = time.perf_counter()
        result = query(request, config=cfg).model_dump(mode="json")
        elapsed = time.perf_counter() - started
    after = snapshot_ledger(ledger)
    usage = result.get("usage") or {}
    trace = result.get("investigation_trace") or []
    new_req = usage.get("new_requests", 0)
    ledger_delta = after["attempts"] - before["attempts"]
    cache_hits = sum(
        attempt.get("cache_hit", False)
        for step in trace
        for attempt in step.get("model_attempts", [])
    )
    tool_calls = [c for step in trace for c in step.get("tool_calls", [])]
    agg_calls = sum(
        1
        for c in tool_calls
        if c.get("tool") == "inspect_graph_entity"
        and (c.get("args") or {}).get("view") == "aggregate"
    )
    dec_inv_calls = sum(
        1
        for c in tool_calls
        if c.get("tool") == "list_project_inventory"
        and (c.get("args") or {}).get("scope") == "decisions"
    )
    subgraph = result.get("graph_subgraph") or {"nodes": [], "edges": []}
    if expect_zero_calls:
        isolation_ok = before["attempts"] == after["attempts"] and new_req == 0
    else:
        isolation_ok = new_req >= 1 and ledger_delta == new_req and cache_hits == 0
    raw_artifact = (result.get("artifacts") or {}).get("query_run")
    if raw_artifact:
        try:
            result["artifacts"]["query_run"] = str(Path(raw_artifact).relative_to(runtime))
        except ValueError:
            result["artifacts"]["query_run"] = Path(raw_artifact).name
    return {
        "id": item["id"],
        "repo": item.get("repo", "itsdangerous"),
        "family": item.get("family", ""),
        "arm": arm,
        "pair_order": pair_order,
        "status": result["status"],
        "wall_seconds": round(elapsed, 3),
        "steps": len(trace),
        "tools": len(tool_calls),
        "tool_names": [c.get("tool") for c in tool_calls],
        "aggregate_calls": agg_calls,
        "decision_inventory_calls": dec_inv_calls,
        "neo4j_paths": len(result.get("paths") or []),
        "subgraph_nodes": len(subgraph.get("nodes") or []),
        "subgraph_edges": len(subgraph.get("edges") or []),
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


def load_legacy5() -> list[dict]:
    wanted = [("B", "B1"), ("C", "C2"), ("D", "A05"), ("D", "A07"), ("D", "A08")]
    items = []
    for group, qid in wanted:
        lock = read_json(STAGE3_DIR / f"lock-{group}.json")
        q = next(row for row in lock["questions"] if row["id"] == qid)
        items.append(
            {
                "id": f"{group}/{qid}",
                "repo": "itsdangerous",
                "family": q.get("family", group),
                "max_score": q.get("max_score", 3),
                "question": q["question"],
                "rubric": q.get("rubric", []),
            }
        )
    return items


def run_suite(
    suite: str,
    runtime: Path,
    datasets: Path,
    neo4j_uri: str,
    attempt: str,
) -> dict:
    pools = {}
    dataset_ids = {}
    hashes = {}
    for repo in REPOS:
        ds = datasets / repo
        dataset_ids[repo] = read_json(ds / "manifest.json")["dataset_id"]
        pools[repo], hashes[repo] = load_pool(ds)

    out_root = runtime / "runs" / attempt / suite
    out_root.mkdir(parents=True, exist_ok=True)
    rows = []

    if suite == "G":
        lock = read_json(HERE / "lock-G.json")
        for idx, item in enumerate(lock["questions"]):
            arms = ("kg_agent", "text_agent") if idx % 2 == 0 else ("text_agent", "kg_agent")
            for order, arm in enumerate(arms):
                arm_root = out_root / arm / item["id"]
                repo = item["repo"]
                rec = run_one(
                    item, arm, runtime, arm_root, pools[repo], dataset_ids[repo],
                    neo4j_uri=neo4j_uri, pair_order=order,
                )
                rows.append(rec)
                print(
                    f"[G] {item['id']} {arm:10s}: status={rec['status']} "
                    f"{rec['wall_seconds']:5.1f}s steps={rec['steps']} "
                    f"agg={rec['aggregate_calls']} sub={rec['subgraph_nodes']}n/"
                    f"{rec['subgraph_edges']}e cit={rec['citations']['valid']}/"
                    f"{rec['citations']['checked']} tok={rec['total_tokens']}",
                    flush=True,
                )
        # Emit blinded packet for independent review/grading.
        blind_map = {}
        blind_items = []
        for rec in rows:
            bid = "B-" + secrets.token_hex(4)
            blind_map[bid] = {"id": rec["id"], "arm": rec["arm"]}
            res = rec["result"]
            by_id = {e["evidence_id"]: e for e in res.get("evidence") or []}
            labels = {eid: f"E{i}" for i, eid in enumerate(by_id, 1)}
            blind_items.append(
                {
                    "blind_id": bid,
                    "id": rec["id"],
                    "repo": rec["repo"],
                    "status": res["status"],
                    "claims": [
                        {
                            "text": c["text"],
                            "evidence": [labels[e] for e in c["evidence_ids"] if e in labels],
                        }
                        for c in res.get("claims") or []
                    ],
                    "gaps": res.get("gaps") or [],
                    "evidence": {
                        labels[eid]: {
                            k: by_id[eid][k] for k in ("source_id", "url", "start", "end", "quote")
                        }
                        for eid in by_id
                    },
                }
            )
        write_json(out_root / "blind_packet.json", {"items": blind_items})
        write_json(out_root / "blind_key.json", blind_map)

    elif suite == "legacy5":
        for item in load_legacy5():
            arm_root = out_root / "kg_agent" / item["id"].replace("/", "_")
            rec = run_one(
                item, "kg_agent", runtime, arm_root, pools["itsdangerous"],
                dataset_ids["itsdangerous"], neo4j_uri=neo4j_uri,
            )
            rows.append(rec)
            print(
                f"[legacy5] {item['id']:6s}: status={rec['status']} "
                f"{rec['wall_seconds']:5.1f}s steps={rec['steps']} "
                f"cit={rec['citations']['valid']}/{rec['citations']['checked']} "
                f"tok={rec['total_tokens']}",
                flush=True,
            )

    elif suite == "sensitivity":
        lock = read_json(HERE / "lock-sensitivity.json")
        for item in lock["questions"]:
            arm_root = out_root / "kg_agent" / item["id"]
            rec = run_one(
                item, "kg_agent", runtime, arm_root, pools["itsdangerous"],
                dataset_ids["itsdangerous"], neo4j_uri=neo4j_uri,
            )
            rows.append(rec)
            print(
                f"[sensitivity] {item['id']}: status={rec['status']} "
                f"{rec['wall_seconds']:5.1f}s steps={rec['steps']} "
                f"cit={rec['citations']['valid']}/{rec['citations']['checked']} "
                f"tok={rec['total_tokens']}",
                flush=True,
            )

    elif suite == "refusal":
        cases = [
            {
                "id": "R_OUT_FLASK",
                "repo": "itsdangerous",
                "family": "out_of_repo_refusal",
                "question": (
                    "请分析 https://github.com/pallets/flask/pull/5000 "
                    "改了什么并给出正式版。"
                ),
                "expect_zero_calls": True,
            },
            {
                "id": "R_FALSE_BLINKER_REDIS",
                "repo": "blinker",
                "family": "false_premise_refusal",
                "question": (
                    "有人说 Blinker 已经内置了 Redis Pub/Sub 分布式信号后端"
                    "并移除了本地内存分发。按冻结资料，这说法成立吗？请说明核对了哪些记录。"
                ),
                "expect_zero_calls": False,
            },
        ]
        for item in cases:
            repo = item["repo"]
            arm_root = out_root / "kg_agent" / item["id"]
            rec = run_one(
                item, "kg_agent", runtime, arm_root, pools[repo], dataset_ids[repo],
                neo4j_uri=neo4j_uri, expect_zero_calls=item["expect_zero_calls"],
            )
            rows.append(rec)
            print(
                f"[refusal] {item['id']}: status={rec['status']} "
                f"{rec['wall_seconds']:5.2f}s calls={rec['new_requests']} "
                f"isolation={rec['isolation_ok']} cit={rec['citations']['valid']}/"
                f"{rec['citations']['checked']}",
                flush=True,
            )

    payload = {
        "suite": suite,
        "attempt": attempt,
        "dataset_ids": dataset_ids,
        "frozen_hashes": hashes,
        "rows": rows,
    }
    write_json(out_root / "raw_results.json", payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite", choices=["G", "legacy5", "sensitivity", "refusal", "all"], default="all"
    )
    parser.add_argument("--attempt", default="run1")
    parser.add_argument("--local", type=Path, default=LOCAL)
    parser.add_argument("--neo4j", default=DEFAULT_NEO4J)
    args = parser.parse_args()
    runtime = args.local.resolve() / "eval-stage4"
    datasets = args.local.resolve() / "datasets"
    suites = ["G", "legacy5", "sensitivity", "refusal"] if args.suite == "all" else [args.suite]
    for name in suites:
        run_suite(name, runtime, datasets, args.neo4j, args.attempt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
