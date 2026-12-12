"""Verify the two public Flask archives and query their graph without network access."""

import hashlib
import json
import tarfile
import tempfile
from pathlib import Path

from historykg.graph.store import read_package
from historykg.io import validate_dataset
from historykg.query.agent_tools import GraphToolbox
from historykg.query.frozen_index import freeze_index, verify_index

REPRO = Path(__file__).resolve().parents[1] / "repro"
ARCHIVES = {
    "flask_frozen": ("flask", "9b2c0563a633aef68ea47d8e3bcd62ae76637c8206a6eda655d981e284cbb2ee"),
    "flask_extended": (
        "flask_extended",
        "a06502e99024f2395edf0b30e8234c70fc788b6d2ce40de06ea1bda822cbfa2b",
    ),
}


def verified_package(work: Path, name: str):
    directory, expected = ARCHIVES[name]
    path = REPRO / f"{name}.tar.gz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Archive SHA-256 mismatch: {name}")
    with tarfile.open(path) as archive:
        archive.extractall(work, filter="data")
    root = work / directory
    check = validate_dataset(root)
    if check["status"] != "ok":
        raise ValueError(check["errors"][:3])
    pkg = read_package(root)
    texts = {s["source_id"]: s["text"] for s in pkg["sources"]}
    for item in pkg["evidence"]:
        text = texts[item["source_id"]]
        start, end = item["start"], item["end"]
        if not 0 <= start < end <= len(text) or text[start:end] != item["quote"]:
            raise ValueError(f"Invalid quote in {name}")
    return pkg, check["counts"]


def verify(work: Path) -> dict:
    _, base = verified_package(work, "flask_frozen")
    pkg, extended = verified_package(work, "flask_extended")
    report = {
        "backend": "SQLite + in-memory graph",
        "archives": {"flask_frozen": base, "flask_extended": extended},
    }
    root = work / "flask_extended"
    manifest = pkg["manifest"]
    url = verify_index(None, freeze_index(pkg, None), manifest["dataset_id"], root)
    tools = GraphToolbox(pkg, url, root, manifest=manifest)
    file = "File:src/flask/testing.py"
    hit = tools.inspect_graph_entity([file], view="aggregate")["items"][0]
    pr = next((r["ref"] for r in hit["pull_requests"] if r["ref"] == "PR#6096"), None)
    if not pr:
        raise ValueError("Missing PR #6096 in file history")
    details = tools.inspect_graph_entity([pr], view="paths")["items"][0]
    sha = details.get("merge_commit_sha")
    if not sha or not sha.startswith("05e9c6bd") or not details.get("merged"):
        raise ValueError("Unexpected PR #6096 merge status")
    report["trace"] = {
        "file": file,
        "pr": pr,
        "commit": sha,
        "source": f"https://github.com/{manifest['repo']}/pull/6096",
    }
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(verify(Path(temp)), indent=2))
