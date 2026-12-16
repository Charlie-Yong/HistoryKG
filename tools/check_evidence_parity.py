"""Check access to frozen GraphQL passages in both agent modes without a model."""

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

from historykg.contracts import SourceDocument
from historykg.ids import canonical_json, text_hash
from historykg.io import iter_jsonl, read_json
from historykg.query.agent_tools import GraphToolbox
from historykg.query.frozen_index import _populate_source_index

BASELINE = Path(__file__).resolve().parents[1] / "evaluation/kg-agent-20261205-agg"
REPOS = {"itsdangerous": "pallets/itsdangerous", "blinker": "pallets-eco/blinker"}


def _sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_action2(parent: Path) -> dict:
    """Check the recorded input files before using the historical cohort."""
    summary = read_json(BASELINE / "action2_summary.json")
    for name in ("lock-G.json", "lock-sensitivity.json"):
        if _sha256(BASELINE / name) != summary["lock_hashes"][name]:
            raise ValueError(f"Question lock mismatch: {name}")
    verified = {}
    for key, repo in REPOS.items():
        folder = parent / key
        meta = read_json(folder / "manifest.json")
        if meta["repo"] != repo or meta["dataset_id"] != summary["dataset_ids"][key]:
            raise ValueError(f"Action 2 dataset mismatch: {key}")
        for name in ("sources.jsonl", "git-evidence.jsonl"):
            if _sha256(folder / name) != summary["frozen_hashes"][key][name]:
                raise ValueError(f"Frozen file mismatch: {key}/{name}")
        verified[key] = meta["dataset_id"]
    return {"verified_inputs": verified, "blinker_graphql": check(parent / "blinker")}


def _reference(rows, manifest, issue):
    """Decode raw JSON independently so shared omissions cannot pass as parity."""
    expected = Counter()
    for row in rows:
        try:
            SourceDocument.model_validate(row)
            payload = json.loads(row["text"])
        except ValueError:
            raise ValueError("Invalid GraphQL source or JSON") from None
        meta = row.get("api_metadata") or {}
        if (
            row["repo"] != manifest["repo"]
            or row["dataset_id"] != manifest["dataset_id"]
            or row["kind"] != "api_response"
            or row["trust_tier"] != "authoritative"
            or meta.get("method") != "POST"
            or meta.get("endpoint") != row["url"]
            or meta.get("response_status") != 200
            or not isinstance(payload, list)
        ):
            raise ValueError("Invalid GraphQL metadata")
        for obj in payload:
            if not isinstance(obj, dict) or obj.get("__typename") != "Issue":
                continue
            owner = (obj.get("repository") or {}).get("nameWithOwner")
            if not isinstance(owner, str) or owner.casefold() != manifest["repo"].casefold():
                continue
            if issue is None or obj.get("number") == issue:
                expected[row["source_id"], text_hash(canonical_json(obj))] += 1
    return expected


def check(directory: Path, issue: int | None = None) -> dict:
    manifest = read_json(directory / "manifest.json")
    rows = [
        r
        for r in iter_jsonl(directory / "sources.jsonl")
        if r["url"] == "https://api.github.com/graphql"
    ]
    originals = {row["source_id"]: row["text"] for row in rows}
    if len(originals) != len(rows):
        raise ValueError("Duplicate GraphQL source")
    if not rows:
        raise ValueError("No frozen GraphQL sources")
    expected = _reference(rows, manifest, issue)
    if not expected:
        raise ValueError("No matching GraphQL records")
    pattern = None if issue is None else f"Issue#{issue}"
    graph = {"entities": [], "relations": [], "evidence": []}

    def passages(mode, url):
        tools = GraphToolbox(graph, url, directory, manifest=manifest, ablation_mode=mode)
        offset, found = 0, []
        seen = Counter()
        while offset is not None:
            page = tools.execute(
                "list_project_inventory",
                {
                    "scope": "graphql",
                    "pattern": pattern,
                    "offset": offset,
                },
            )
            for item in page["items"]:
                part = item["passage"]
                sid, lo, hi = part["source_id"], part["start"], part["end"]
                if (
                    not 0 <= lo < hi <= len(originals[sid])
                    or originals[sid][lo:hi] != part["quote"]
                ):
                    raise ValueError("GraphQL quote mismatch")
                found.append((sid, lo, hi, text_hash(part["quote"])))
                seen[sid, text_hash(canonical_json(json.loads(part["quote"])))] += 1
            offset = page["next_offset"]
            if offset is not None and (
                not page["items"] or offset != len(found) or offset >= expected.total()
            ):
                raise ValueError("Invalid GraphQL pagination")
        if seen != expected or len(set(found)) != len(found):
            raise ValueError("Incomplete or duplicated GraphQL evidence")
        return found

    with tempfile.TemporaryDirectory() as work:
        url = f"sqlite:///{Path(work) / 'parity.db'}"
        _populate_source_index(url, rows)
        matches = passages("text_agent", url)
        if not matches or matches != passages("kg_agent", url):
            raise ValueError("No matching passages or unequal agent access")
    return {
        "dataset": manifest["dataset_id"],
        "passages": len(matches),
        "sha256": text_hash(canonical_json(matches)),
        "equal": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--issue", type=int)
    group.add_argument("--action2", action="store_true", help="Verify both original datasets")
    args = parser.parse_args()
    try:
        if args.action2:
            result = check_action2(args.directory)
        else:
            result = check(args.directory, args.issue)
        print(json.dumps(result))
    except (ValueError, OSError, KeyError) as error:
        parser.error(str(error))
