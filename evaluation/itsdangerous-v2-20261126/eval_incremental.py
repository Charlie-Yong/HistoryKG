"""Evaluate chronological T1 -> T2 -> T3 incremental GraphStore.apply_delta evolution."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from historykg import collector
from historykg.evaluation.temporal import slice_package
from historykg.graph.store import GraphStore, read_package
from historykg.io import read_json, write_json
from historykg.query.frozen_index import drop_index, freeze_index
from historykg.query.service import prepare_query

ROOT = Path(__file__).resolve().parents[2]
FROZEN_DS = (
    ROOT
    / ".local/full-history-itsdangerous/datasets"
    / "dataset-0c94c5af1f7f64c628c4a7fe05b496647ad8ef760e18eee01287fd43f1ea3ef2"
)
OUT_DIR = ROOT / ".local" / "incremental-recheck"
WORK_TMP = OUT_DIR / "work"

CUTOFF_T1 = "2018-10-31T23:59:59Z"  # Covers up through 1.1.0 and early PR #63
CUTOFF_T2 = "2021-05-31T23:59:59Z"  # Covers PR #152, PR #153, 2.0.0, 2.0.1

EVOLUTION_QUERIES = [
    ("q_simplejson_pr152", "为什么移除了 simplejson？", "search"),
    ("q_release_220", "2.2.0 是哪天出的？", "search"),
    ("q_pr372", "PR #372 最早进了哪个正式版？", "search"),
]


def run_incremental(neo4j_uri: str = "bolt://127.0.0.1:17691") -> dict:
    base_pkg = read_package(FROZEN_DS)
    base_payloads = read_json(FROZEN_DS / "exports/discussion_input.json")["payloads"]
    WORK_TMP.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(WORK_TMP / 'inc_discussion.sqlite3').as_posix()}"
    collector.initialize_database(db_url)
    cfg = {"graph": {"neo4j_uri": neo4j_uri}, "database_url": db_url}

    ds_inc = "inc_evolving_v7_test"
    ds_full = "inc_full_t3_verify"

    pkg_t1 = slice_package(base_pkg, base_payloads, ds_inc, CUTOFF_T1, WORK_TMP / "t1")
    pkg_t2 = slice_package(base_pkg, base_payloads, ds_inc, CUTOFF_T2, WORK_TMP / "t2")
    pkg_t3 = slice_package(base_pkg, base_payloads, ds_inc, None, WORK_TMP / "t3")
    pkg_full_t3 = slice_package(base_pkg, base_payloads, ds_full, None, WORK_TMP / "full_t3")

    created_indexes = []
    stages = {}
    evolution_probe = {}

    try:
        # 1. Load T1 initial
        pkg_t1["retrieval_index"] = freeze_index(pkg_t1, db_url)
        created_indexes.append(pkg_t1["retrieval_index"])
        t0 = time.perf_counter()
        with GraphStore(cfg) as store:
            store.write(pkg_t1)
        t1_write_ms = round((time.perf_counter() - t0) * 1000, 2)
        stages["T1_initial"] = {
            "cutoff": CUTOFF_T1,
            "sources": len(pkg_t1["sources"]),
            "entities": len(pkg_t1["entities"]),
            "relations": len(pkg_t1["relations"]),
            "write_ms": t1_write_ms,
        }
        evolution_probe["T1"] = _probe_queries(ds_inc, cfg)

        # 2. Evolve T1 -> T2 via apply_delta
        pkg_t2["retrieval_index"] = freeze_index(pkg_t2, db_url)
        created_indexes.append(pkg_t2["retrieval_index"])
        t0 = time.perf_counter()
        with GraphStore(cfg) as store:
            delta_12 = store.apply_delta(ds_inc, pkg_t1, pkg_t2)
        t2_delta_ms = round((time.perf_counter() - t0) * 1000, 2)
        stages["T2_delta"] = {
            "cutoff": CUTOFF_T2,
            "sources": len(pkg_t2["sources"]),
            "entities": len(pkg_t2["entities"]),
            "relations": len(pkg_t2["relations"]),
            "delta_ms": t2_delta_ms,
            **delta_12,
        }
        evolution_probe["T2"] = _probe_queries(ds_inc, cfg)

        # 3. Evolve T2 -> T3 via apply_delta
        pkg_t3["retrieval_index"] = freeze_index(pkg_t3, db_url)
        created_indexes.append(pkg_t3["retrieval_index"])
        t0 = time.perf_counter()
        with GraphStore(cfg) as store:
            delta_23 = store.apply_delta(ds_inc, pkg_t2, pkg_t3)
        t3_delta_ms = round((time.perf_counter() - t0) * 1000, 2)
        with GraphStore(cfg) as store:
            evolved_snap = store.snapshot(ds_inc)

        # 4. Compare against fresh full T3 rebuild
        pkg_full_t3["retrieval_index"] = freeze_index(pkg_full_t3, db_url)
        created_indexes.append(pkg_full_t3["retrieval_index"])
        t0 = time.perf_counter()
        with GraphStore(cfg) as store:
            store.write(pkg_full_t3)
        full_write_ms = round((time.perf_counter() - t0) * 1000, 2)
        with GraphStore(cfg) as store:
            full_snap = store.snapshot(ds_full)

        equivalence = {
            "fingerprint_equal": evolved_snap["fingerprint"] == pkg_t3["fingerprint"],
            "entity_count_equal": len(evolved_snap["entities"]) == len(full_snap["entities"]),
            "relation_count_equal": len(evolved_snap["relations"]) == len(full_snap["relations"]),
            "source_count_equal": len(evolved_snap["sources"]) == len(full_snap["sources"]),
            "evidence_count_equal": len(evolved_snap["evidence"]) == len(full_snap["evidence"]),
        }
        stages["T3_delta"] = {
            "cutoff": "2026-11-16T06:31:18Z",
            "sources": len(pkg_t3["sources"]),
            "entities": len(pkg_t3["entities"]),
            "relations": len(pkg_t3["relations"]),
            "delta_ms": t3_delta_ms,
            "full_rebuild_ms": full_write_ms,
            "speedup_vs_full_rebuild": (
                round(full_write_ms / t3_delta_ms, 2) if t3_delta_ms else None
            ),
            **delta_23,
            "equivalence": equivalence,
        }
        evolution_probe["T3"] = _probe_queries(ds_inc, cfg)
    finally:
        with GraphStore(cfg) as store:
            for idx_desc in created_indexes:
                drop_index(db_url, idx_desc)
            store.delete_dataset(ds_inc)
            store.delete_dataset(ds_full)

    summary = {"stages": stages, "evolution_queries": evolution_probe}
    write_json(OUT_DIR / "incremental-summary.json", summary)
    print(json.dumps({"stages": stages, "probe": evolution_probe}, ensure_ascii=False, indent=2))
    return summary


def _probe_queries(dataset_id: str, cfg: dict) -> dict:
    out = {}
    for key, q, kind in EVOLUTION_QUERIES:
        prep = prepare_query(
            {"dataset_id": dataset_id, "question": q, "kind": kind},
            config={**cfg, "system": "B", "query_mode": "cypher_subgraph"},
        )
        urls = [c["url"].split("pallets/itsdangerous")[-1] or "/" for c in prep["candidates"][:8]]
        out[key] = {
            "search_intent": prep["search_intent"],
            "paths": len(prep["paths"]),
            "candidates": len(prep["candidates"]),
            "top_urls": urls,
            "has_pr152": any("/pull/152" in u or "/pulls/152" in u for u in urls),
            "has_220_release": any(
                "2.2.0" in c["quote"] and "published_at" in c["quote"]
                for c in prep["candidates"][:3]
            ),
            "has_pr372": any("/pull/372" in u or "/pulls/372" in u for u in urls),
        }
    return out


if __name__ == "__main__":
    run_incremental(os.environ.get("P2_TEST_NEO4J_URI", "bolt://127.0.0.1:17691"))
