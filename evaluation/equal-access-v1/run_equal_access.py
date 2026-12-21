"""Run the 12-question equal-access-v1 paired evaluation (kg_agent vs text_agent)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import secrets
import sqlite3
import subprocess
import time
from contextlib import closing, redirect_stdout
from pathlib import Path

from neo4j import GraphDatabase

from historykg.collector import initialize_database
from historykg.io import read_json, read_jsonl
from historykg.llm import gateway
from historykg.llm.budget import BudgetLedger
from historykg.query import agent as agent_mod
from historykg.query import query

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
WORKSPACE = HERE.parents[2]
DEFAULT_LOCAL = WORKSPACE / "local"
DEFAULT_NEO4J = "bolt://127.0.0.1:17687"
REPOS = ("itsdangerous", "blinker")


def _file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _git_sha() -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


def _snapshot_ledger(path: Path) -> dict:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        count = db.execute("SELECT count(*) FROM attempts").fetchone()[0]
        micro = db.execute("SELECT coalesce(sum(charged),0) FROM attempts").fetchone()[0]
    return {"sha256": _file_sha(path), "attempts": count, "micro_cny": micro}


def _load_pool(dataset: Path) -> tuple[dict[str, dict], dict[str, str]]:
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
    return sources, {path.name: _file_sha(path) for path in paths}


def _verify_neo4j(neo4j_uri: str, expected_ids: dict[str, str]) -> dict[str, int]:
    drv = GraphDatabase.driver(neo4j_uri)
    try:
        with drv.session() as session:
            rows = session.run(
                "MATCH (n) RETURN n.dataset_id AS ds, count(n) AS cnt"
            ).data()
    finally:
        drv.close()
    counts = {r["ds"]: int(r["cnt"]) for r in rows if r["ds"]}
    for repo, ds_id in expected_ids.items():
        if counts.get(ds_id, 0) <= 0:
            raise ValueError(f"Neo4j {neo4j_uri} missing dataset {repo} ({ds_id})")
    return counts


def _citation_audit(result: dict, sources: dict[str, dict]) -> dict:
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
        rows.append(valid)
    return {
        "checked": len(rows),
        "valid": sum(rows),
        "duplicate_ids": len(rows) - len(unique_ids),
        "dangling_ids": dangling,
    }


def _run_one(
    item: dict,
    arm: str,
    runtime: Path,
    arm_root: Path,
    sources: dict[str, dict],
    dataset_id: str,
    *,
    neo4j_uri: str,
    pair_order: int,
    timeout_seconds: int,
    max_steps: int,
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
        "answer": {"timeout_seconds": timeout_seconds, "max_output_tokens": 8192},
        "agent": {"reasoning_effort": "low", "max_steps": max_steps},
        "budget": {"mode": "provider_balance", "ledger_path": str(ledger)},
        "answer_output_root": arm_root / "answer",
        "query_output_root": arm_root / "queries",
        "query_mode": "cypher_subgraph",
    }
    before = _snapshot_ledger(ledger)
    with redirect_stdout(io.StringIO()):
        started = time.perf_counter()
        result = query(request, config=cfg).model_dump(mode="json")
        elapsed = time.perf_counter() - started
    after = _snapshot_ledger(ledger)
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
    err = result.get("error") or {}
    timed_out = "timeout" in str(err.get("code") or "").casefold() or "timeout" in str(
        err.get("message") or ""
    ).casefold()
    raw_artifact = (result.get("artifacts") or {}).get("query_run")
    if raw_artifact:
        result["artifacts"]["query_run"] = Path(raw_artifact).name
    return {
        "id": item["id"],
        "repo": item["repo"],
        "category": item["category"],
        "arm": arm,
        "pair_order": pair_order,
        "status": result["status"],
        "timed_out": timed_out,
        "error_code": err.get("code"),
        "wall_seconds": round(elapsed, 3),
        "steps": len(trace),
        "tools": len(tool_calls),
        "tool_names": [c.get("tool") for c in tool_calls],
        "neo4j_paths": len(result.get("paths") or []),
        "subgraph_nodes": len((result.get("graph_subgraph") or {}).get("nodes") or []),
        "subgraph_edges": len((result.get("graph_subgraph") or {}).get("edges") or []),
        "new_requests": new_req,
        "ledger_delta": ledger_delta,
        "cache_hits": cache_hits,
        "isolation_ok": new_req >= 1 and ledger_delta == new_req and cache_hits == 0,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "total_tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
        "charge_micro_cny": after["micro_cny"] - before["micro_cny"],
        "citations": _citation_audit(result, sources),
        "result": result,
    }


def _emit_blind_packet(rows: list[dict], out_root: Path, seed: int) -> None:
    rng = random.Random(seed)
    blind_map: dict[str, dict] = {}
    blind_items: list[dict] = []
    for rec in rows:
        bid = "EA-" + secrets.token_hex(4)
        blind_map[bid] = {"id": rec["id"], "arm": rec["arm"], "repo": rec["repo"]}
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
                        "evidence": [labels[e] for e in c.get("evidence_ids") or [] if e in labels],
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
    rng.shuffle(blind_items)
    gateway.save_json(out_root / "blind_packet.json", {"items": blind_items})
    gateway.save_json(out_root / "blind_key.json", blind_map)


def run_eval(
    local_dir: Path,
    lock_path: Path,
    neo4j_uri: str,
    attempt: str,
    *,
    timeout_seconds: int = 45,
    max_steps: int = 6,
) -> dict:
    lock = read_json(lock_path)
    eval_root = local_dir / "eval-equal-access-v1"
    runtime = eval_root / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    db_path = runtime / "collector.sqlite3"
    if not db_path.exists():
        init = initialize_database(database_url=f"sqlite:///{db_path}")
        if init["status"] != "ok":
            raise RuntimeError(f"Failed to init isolated SQLite DB: {init}")

    datasets = local_dir / "datasets"
    pools: dict[str, dict[str, dict]] = {}
    dataset_ids: dict[str, str] = {}
    hashes: dict[str, dict[str, str]] = {}
    for repo in REPOS:
        ds = datasets / repo
        ds_id = read_json(ds / "manifest.json")["dataset_id"]
        if ds_id != lock["dataset_ids"][repo]:
            raise ValueError(f"Dataset ID mismatch for {repo}: {ds_id}")
        dataset_ids[repo] = ds_id
        pools[repo], hashes[repo] = _load_pool(ds)
        for name, expected_sha in lock["frozen_hashes"][repo].items():
            if name in hashes[repo] and hashes[repo][name] != expected_sha:
                raise ValueError(f"Frozen hash mismatch for {repo}/{name}")

    neo4j_counts = _verify_neo4j(neo4j_uri, dataset_ids)
    out_root = eval_root / "runs" / attempt
    out_root.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for idx, item in enumerate(lock["questions"]):
        arms = ("kg_agent", "text_agent") if idx % 2 == 0 else ("text_agent", "kg_agent")
        for order, arm in enumerate(arms):
            arm_root = out_root / arm / item["id"]
            repo = item["repo"]
            rec = _run_one(
                item,
                arm,
                runtime,
                arm_root,
                pools[repo],
                dataset_ids[repo],
                neo4j_uri=neo4j_uri,
                pair_order=order,
                timeout_seconds=timeout_seconds,
                max_steps=max_steps,
            )
            rows.append(rec)
            print(
                f"[EA] {item['id']:2s} {arm:10s}: status={rec['status']} "
                f"{rec['wall_seconds']:5.1f}s steps={rec['steps']} tools={rec['tools']} "
                f"paths={rec['neo4j_paths']} cit={rec['citations']['valid']}/"
                f"{rec['citations']['checked']} tok={rec['total_tokens']} "
                f"cny={rec['charge_micro_cny'] / 1e6:.4f} iso={rec['isolation_ok']}",
                flush=True,
            )

    prompt_sha = hashlib.sha256(
        (agent_mod.PROMPT + "\n---\n" + agent_mod.GRAPH_PROMPT).encode("utf-8")
    ).hexdigest()
    meta = {
        "experiment": "equal-access-v1",
        "attempt": attempt,
        "git_sha": _git_sha(),
        "model": gateway.BAILIAN_FLASH,
        "settings": {
            "reasoning_effort": "low",
            "max_steps": max_steps,
            "timeout_seconds": timeout_seconds,
            "max_output_tokens": 8192,
            "query_mode": "cypher_subgraph",
        },
        "lock_sha256": _file_sha(lock_path),
        "prompt_sha256": prompt_sha,
        "dataset_ids": dataset_ids,
        "frozen_hashes": hashes,
        "neo4j_node_counts": neo4j_counts,
        "total_tokens": sum(r["total_tokens"] for r in rows),
        "total_charge_cny": round(sum(r["charge_micro_cny"] for r in rows) / 1e6, 6),
        "all_isolated": all(r["isolation_ok"] for r in rows),
    }
    gateway.save_json(out_root / "raw_results.json", {"meta": meta, "rows": rows})
    _emit_blind_packet(rows, out_root, seed=int(lock["overlap_audit"]["historical_count"]) + 2026)
    print(json.dumps(meta, ensure_ascii=False, indent=2), flush=True)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, default=DEFAULT_LOCAL)
    parser.add_argument(
        "--lock",
        type=Path,
        default=DEFAULT_LOCAL / "eval-equal-access-v1" / "lock-equal-access-v1.json",
    )
    parser.add_argument("--neo4j", default=DEFAULT_NEO4J)
    parser.add_argument("--attempt", default="run1")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--max-steps", type=int, default=6)
    args = parser.parse_args()
    run_eval(
        args.local.resolve(),
        args.lock.resolve(),
        args.neo4j,
        args.attempt,
        timeout_seconds=args.timeout,
        max_steps=args.max_steps,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
