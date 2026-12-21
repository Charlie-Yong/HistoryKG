"""Unseal blind grades, measure inter-rater agreement, and emit sanitized summary."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from historykg.io import read_json

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
DEFAULT_LOCAL = WORKSPACE / "local"
DEFAULT_PUBLIC_OUT = HERE / "summary.json"


def _cohens_kappa(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or not xs:
        return None
    n = len(xs)
    po = sum(a == b for a, b in zip(xs, ys, strict=True)) / n
    ca, cb = Counter(xs), Counter(ys)
    pe = sum((ca[k] / n) * (cb[k] / n) for k in set(ca) | set(cb))
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def _index_grades(data: dict) -> dict[str, dict]:
    items = data.get("grades") or data.get("items") or []
    return {row["blind_id"]: row for row in items}


def summarize(
    run_dir: Path,
    public_out: Path,
    full_out: Path,
    *,
    rater1_name: str = "grades_rater1.json",
    rater2_name: str = "grades_rater2.json",
    adjudicated_name: str = "adjudicated_grades.json",
) -> dict:
    raw = read_json(run_dir / "raw_results.json")
    meta = raw["meta"]
    rows = raw["rows"]
    blind_key = read_json(run_dir / "blind_key.json")
    r1 = _index_grades(read_json(run_dir / rater1_name))
    r2 = _index_grades(read_json(run_dir / rater2_name))
    adj = _index_grades(read_json(run_dir / adjudicated_name))

    if set(r1) != set(blind_key) or set(r2) != set(blind_key) or set(adj) != set(blind_key):
        raise ValueError("Grade files do not match blind_key IDs")

    # Inter-rater agreement at rubric-point level (36*2 = 72 points).
    s1_pts, s2_pts = [], []
    disagreements = 0
    for bid in sorted(blind_key):
        p1 = r1[bid]["points"]
        p2 = r2[bid]["points"]
        for pid in ("p1", "p2", "p3"):
            v1, v2 = float(p1[pid]["score"]), float(p2[pid]["score"])
            s1_pts.append(v1)
            s2_pts.append(v2)
            if v1 != v2:
                disagreements += 1
    agreement = {
        "rated_points": len(s1_pts),
        "exact_matches": len(s1_pts) - disagreements,
        "exact_agreement_rate": round((len(s1_pts) - disagreements) / len(s1_pts), 4),
        "disagreements": disagreements,
        "cohens_kappa": _cohens_kappa(s1_pts, s2_pts),
    }

    # Map adjudicated grades back to (id, arm).
    grade_by_pair: dict[tuple[str, str], dict] = {}
    raw_by_pair: dict[tuple[str, str], tuple[float, float]] = {}
    for bid, info in blind_key.items():
        pair = (info["id"], info["arm"])
        grade_by_pair[pair] = adj[bid]
        raw_by_pair[pair] = (
            sum(float(r1[bid]["points"][k]["score"]) for k in ("p1", "p2", "p3")),
            sum(float(r2[bid]["points"][k]["score"]) for k in ("p1", "p2", "p3")),
        )

    by_arm: dict[str, list[dict]] = {"kg_agent": [], "text_agent": []}
    per_question: dict[str, dict] = defaultdict(dict)
    for rec in rows:
        pair = (rec["id"], rec["arm"])
        g = grade_by_pair[pair]
        pts = {k: float(g["points"][k]["score"]) for k in ("p1", "p2", "p3")}
        total = round(sum(pts.values()), 2)
        entry = {
            "id": rec["id"],
            "repo": rec["repo"],
            "category": rec["category"],
            "arm": rec["arm"],
            "pair_order": rec["pair_order"],
            "status": rec["status"],
            "timed_out": rec["timed_out"],
            "error_code": rec["error_code"],
            "score": total,
            "max_score": 3,
            "points": pts,
            "rater1_total": raw_by_pair[pair][0],
            "rater2_total": raw_by_pair[pair][1],
            "wall_seconds": rec["wall_seconds"],
            "steps": rec["steps"],
            "tools": rec["tools"],
            "graph_engaged": (
                "inspect_graph_entity" in (rec.get("tool_names") or [])
                or rec.get("subgraph_edges", 0) > 0
                or rec.get("neo4j_paths", 0) > 0
            ),
            "neo4j_paths": rec["neo4j_paths"],
            "subgraph_nodes": rec["subgraph_nodes"],
            "subgraph_edges": rec["subgraph_edges"],
            "new_requests": rec["new_requests"],
            "prompt_tokens": rec["prompt_tokens"],
            "completion_tokens": rec["completion_tokens"],
            "total_tokens": rec["total_tokens"],
            "charge_cny": round(rec["charge_micro_cny"] / 1e6, 6),
            "valid_citations": rec["citations"]["valid"],
            "checked_citations": rec["citations"]["checked"],
            "dangling_citations": len(rec["citations"]["dangling_ids"]),
            "isolation_ok": rec["isolation_ok"],
            "note": g.get("note", ""),
        }
        by_arm[rec["arm"]].append(entry)
        per_question[rec["id"]][rec["arm"]] = entry

    def arm_stats(items: list[dict]) -> dict:
        return {
            "questions": len(items),
            "score": round(sum(x["score"] for x in items), 2),
            "maximum": len(items) * 3,
            "accuracy": round(sum(x["score"] for x in items) / (len(items) * 3), 4),
            "median_s": round(statistics.median(x["wall_seconds"] for x in items), 3),
            "mean_steps": round(sum(x["steps"] for x in items) / len(items), 2),
            "total_requests": sum(x["new_requests"] for x in items),
            "graph_engaged_questions": sum(1 for x in items if x["graph_engaged"]),
            "total_tokens": sum(x["total_tokens"] for x in items),
            "charge_cny": round(sum(x["charge_cny"] for x in items), 6),
            "valid_citations": sum(x["valid_citations"] for x in items),
            "checked_citations": sum(x["checked_citations"] for x in items),
            "timeouts": sum(1 for x in items if x["timed_out"]),
            "errors": sum(1 for x in items if x["status"] != "ok"),
            "all_isolated": all(x["isolation_ok"] for x in items),
        }

    qids = sorted(per_question, key=lambda q: ({"I": 0, "H": 1, "C": 2, "F": 3}[q[0]], int(q[1:])))
    wins, ties, losses = [], [], []
    both_ok = []
    for qid in qids:
        kg = per_question[qid]["kg_agent"]
        tx = per_question[qid]["text_agent"]
        if kg["score"] > tx["score"]:
            wins.append(qid)
        elif kg["score"] < tx["score"]:
            losses.append(qid)
        else:
            ties.append(qid)
        if kg["status"] == "ok" and tx["status"] == "ok":
            both_ok.append(qid)

    cat_summary = {}
    for cat in ("imports", "history", "closure", "facts"):
        kg_c = [x for x in by_arm["kg_agent"] if x["category"] == cat]
        tx_c = [x for x in by_arm["text_agent"] if x["category"] == cat]
        cat_summary[cat] = {
            "maximum": len(kg_c) * 3,
            "kg_agent": round(sum(x["score"] for x in kg_c), 2),
            "text_agent": round(sum(x["score"] for x in tx_c), 2),
        }

    kg_stats = arm_stats(by_arm["kg_agent"])
    tx_stats = arm_stats(by_arm["text_agent"])
    token_savings_pct = (
        round((1 - kg_stats["total_tokens"] / tx_stats["total_tokens"]) * 100, 1)
        if tx_stats["total_tokens"]
        else None
    )
    cost_savings_pct = (
        round((1 - kg_stats["charge_cny"] / tx_stats["charge_cny"]) * 100, 1)
        if tx_stats["charge_cny"]
        else None
    )

    summary = {
        "experiment": "equal-access-v1",
        "attempt": meta["attempt"],
        "git_sha": meta["git_sha"],
        "model": meta["model"],
        "settings": meta["settings"],
        "lock_sha256": meta["lock_sha256"],
        "prompt_sha256": meta["prompt_sha256"],
        "dataset_ids": meta["dataset_ids"],
        "frozen_hashes": meta["frozen_hashes"],
        "inter_rater_agreement": agreement,
        "arms": {
            "kg_agent": kg_stats,
            "text_agent": tx_stats,
        },
        "efficiency_comparison": {
            "token_savings_pct_kg_vs_text": token_savings_pct,
            "cost_savings_pct_kg_vs_text": cost_savings_pct,
        },
        "win_tie_loss": {"win": wins, "tie": ties, "loss": losses},
        "both_completed_subset": {
            "questions": len(both_ok),
            "ids": both_ok,
            "kg_agent_score": round(sum(per_question[q]["kg_agent"]["score"] for q in both_ok), 2),
            "text_agent_score": round(
                sum(per_question[q]["text_agent"]["score"] for q in both_ok), 2
            ),
            "maximum": len(both_ok) * 3,
        },
        "by_category": cat_summary,
        "total_tokens": meta["total_tokens"],
        "total_charge_cny": meta["total_charge_cny"],
        "per_question": [
            {
                "id": qid,
                "repo": per_question[qid]["kg_agent"]["repo"],
                "category": per_question[qid]["kg_agent"]["category"],
                "kg_agent": per_question[qid]["kg_agent"],
                "text_agent": per_question[qid]["text_agent"],
            }
            for qid in qids
        ],
    }

    body = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    public_out.parent.mkdir(parents=True, exist_ok=True)
    public_out.write_text(body, encoding="utf-8")
    full_out.parent.mkdir(parents=True, exist_ok=True)
    full_out.write_text(body, encoding="utf-8")
    print(
        json.dumps(
            {
                "kg_agent": summary["arms"]["kg_agent"]["score"],
                "text_agent": summary["arms"]["text_agent"]["score"],
                "maximum": 36,
                "win_tie_loss": summary["win_tie_loss"],
                "both_completed": summary["both_completed_subset"]["questions"],
                "agreement": agreement,
                "total_charge_cny": summary["total_charge_cny"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt", default="run1")
    parser.add_argument("--local", type=Path, default=DEFAULT_LOCAL)
    parser.add_argument("--public-out", type=Path, default=DEFAULT_PUBLIC_OUT)
    args = parser.parse_args()
    eval_root = args.local.resolve() / "eval-equal-access-v1"
    run_dir = eval_root / "runs" / args.attempt
    summarize(run_dir, args.public_out.resolve(), eval_root / "summary_full.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
