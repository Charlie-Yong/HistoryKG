"""Conservative, event-time projections for the incremental graph benchmark."""

import json
import re
from pathlib import Path
from urllib.parse import unquote

from historykg.graph.store import fingerprint
from historykg.ids import relation_id, source_id, text_hash
from historykg.ingest.github import ThreadPayload, discussion_mapping
from historykg.io import make_evidence, write_json
from historykg.query.frozen_index import VERSION
from historykg.query.history_evidence import instant

THREADS = {"Issue", "PullRequest"}
TEXT_FIELDS = {
    "id",
    "number",
    "body",
    "title",
    "html_url",
    "created_at",
    "updated_at",
    "submitted_at",
    "user",
    "author_association",
    "in_reply_to_id",
}


def _visible(value, cutoff):
    dt = instant(value)
    return dt is not None and dt <= cutoff


def _thread_fields(row, cutoff, events=()):
    """Only emit known facts. A later close does not prove an earlier open state."""
    result = {k: row[k] for k in ("number", "created_at", "user", "html_url") if k in row}
    if _visible(row.get("updated_at"), cutoff):
        result.update({k: row[k] for k in ("title", "body") if k in row})
        if "state" in row and all(
            not row.get(k) or _visible(row[k], cutoff) for k in ("closed_at", "merged_at")
        ):
            result["state"] = row["state"]
    if _visible(row.get("closed_at"), cutoff):
        result.update(state="closed", closed_at=row["closed_at"])
    if events:
        last = max(events, key=lambda e: instant(e["created_at"]))
        if result.get("closed_at") and instant(result["closed_at"]) > instant(last["created_at"]):
            last = {"event": "closed", "created_at": result["closed_at"]}
        if last["event"] == "reopened":
            result["state"] = "open"
            result.pop("closed_at", None)
        else:
            result.update(state="closed", closed_at=last["created_at"])
    if _visible(row.get("merged_at"), cutoff):
        result.update(
            {k: row[k] for k in ("merged_at", "merged_by", "merge_commit_sha") if k in row}
        )
        result.update(state="closed", merged=True)
    elif row.get("merged") is False and _visible(row.get("updated_at"), cutoff):
        result["merged"] = False
    return result


def _discussion_rows(payloads, cutoff):
    rows = {}
    for payload in payloads:
        for kind, key, raw in ThreadPayload.from_capture(payload).objects():
            date = raw.get("submitted_at") or raw.get("created_at")
            updated = raw.get("updated_at") or date
            if _visible(date, cutoff) and _visible(updated, cutoff):
                rows[payload["number"], kind, key] = {
                    k: v for k, v in raw.items() if k in TEXT_FIELDS
                }
    return rows


def _mapping(source):
    if m := discussion_mapping(source):
        return int(m["number"]), m["source_type"], str(m["source_id"])
    return None


def _project_api(source, data):
    """Record the derivation explicitly, never reuse a hash for rewritten text."""
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)
    digest = text_hash(text)
    if digest == source["text_sha256"]:
        return source
    return {
        **source,
        "text": text,
        "text_sha256": digest,
        "source_id": source_id(source["repo"], source["origin_key"], digest),
        "derived_from": source["source_id"],
        "projection": "historical_fields",
        "trust_tier": "machine",
    }


def _release_rows(source, tags, cutoff):
    if source.get("occurred_at") and not _visible(source["occurred_at"], cutoff):
        return []
    data = json.loads(source["text"])
    if not isinstance(data, list):
        return []
    return [
        row
        for row in data
        if isinstance(row, dict)
        and row.get("tag_name") in tags
        and not row.get("draft")
        and _visible(row.get("published_at"), cutoff)
        and _visible(row.get("updated_at"), cutoff)
    ]


def slice_package(base_pkg, base_payloads, dataset_id, cutoff_iso, ds_dir: Path):
    exported = ds_dir / "exports" / "discussion_input.json"
    exported.parent.mkdir(parents=True, exist_ok=True)

    def finish(package, payloads):
        write_json(exported, {"version": VERSION, "dataset_id": dataset_id, "payloads": payloads})
        package["dataset_dir"] = str(ds_dir)
        package["fingerprint"] = fingerprint(package)
        return package

    manifest = {**base_pkg["manifest"], "dataset_id": dataset_id}
    if cutoff_iso is None:
        records = {
            key: [{**r, "dataset_id": dataset_id} for r in base_pkg[key]]
            for key in ("sources", "entities", "relations", "evidence")
        }
        return finish({**base_pkg, **records, "manifest": manifest}, base_payloads)

    cutoff = instant(cutoff_iso)
    if cutoff is None:
        raise ValueError("Invalid historical cutoff")
    repo = manifest["repo"]
    entities = base_pkg["entities"]
    commits = {
        e["properties"].get("sha") or e["key"]
        for e in entities
        if e["type"] == "Commit" and _visible(e["properties"].get("committed_at"), cutoff)
    }
    # A commit can predate its tag by years. These snapshots have no tagger dates.
    tags = {
        e["properties"].get("tag") or e["key"]
        for e in entities
        if e["type"] == "Release" and _visible(e["properties"].get("published_at"), cutoff)
    }

    events = {}
    release_pages = {}
    page_tags = {}
    release_notes = set()
    for source in base_pkg["sources"]:
        if source["kind"] != "api_response":
            continue
        url = source["url"].split("?")[0]
        if url.endswith("/releases"):
            rows = _release_rows(source, tags, cutoff)
            if not rows:
                continue
            sid = source["source_id"]
            release_pages[sid] = _project_api(source, rows)
            page_tags[sid] = {row["tag_name"] for row in rows}
            # Standalone notes carry only the publication date. Require a
            # matching revision, normalizing line endings as make_source does.
            for row in rows:
                body = (row.get("body") or "").replace("\r\n", "\n").replace("\r", "\n")
                release_notes.add((row["tag_name"], body))
        if match := re.search(r"/issues/(\d+)/(?:timeline|events)$", url):
            for event in json.loads(source["text"]):
                if (
                    isinstance(event, dict)
                    and event.get("event") in {"closed", "reopened"}
                    and _visible(event.get("created_at"), cutoff)
                ):
                    events.setdefault(int(match[1]), []).append(event)

    objects = _discussion_rows(base_payloads, cutoff)
    threads = {}
    for e in entities:
        props = e["properties"]
        if e["type"] in THREADS and _visible(props.get("created_at"), cutoff):
            number = props["number"]
            visible = _thread_fields(props, cutoff, events.get(number))
            body = objects.get((number, "body", str(number)))
            if body and "title" in body:
                visible["title"] = body["title"]
            threads[number] = visible

    def project(source):
        kind, url = source["kind"], source["url"].split("?")[0]
        if source.get("occurred_at") and not _visible(source["occurred_at"], cutoff):
            return None
        if key := _mapping(source):
            if key in objects and key[0] in threads and (key[0], "body", str(key[0])) in objects:
                return {**source, "title": threads[key[0]].get("title")}
            return None
        if kind == "api_response":
            if url.endswith("/releases"):
                return release_pages.get(source["source_id"])
            data = json.loads(source["text"])
            match = re.search(r"/(issues|pulls)/(\d+)$", url)
            if match and isinstance(data, dict):
                number = int(match[2])
                if number not in threads or data.get("number") != number:
                    return None
                # The /issues endpoint also serves PRs. Use /pulls for PR status.
                if "pull_request" in data and match[1] == "issues":
                    return None
                return _project_api(source, _thread_fields(data, cutoff, events.get(number)))
            if isinstance(data, list) and url.endswith("/tags"):
                rows = [
                    r
                    for r in data
                    if r.get("name") in tags
                    and (not r.get("updated_at") or _visible(r["updated_at"], cutoff))
                ]
                return _project_api(source, rows) if rows else None
            # Do not index bulk thread responses, undated metadata or nested event
            # objects with present-day state. Discussion text is indexed separately.
            return None
        if kind == "git_output":
            command = (source.get("git_metadata") or {}).get("command", [])
            shas = [m[1] for arg in command if (m := re.match(r"^([a-f0-9]{40})(?:[:^]|$)", arg))]
            refs = [
                m[1] for arg in command if (m := re.fullmatch(r"refs/tags/(.+?)\^\{commit\}", arg))
            ]
            if (shas or refs) and set(shas) <= commits and set(refs) <= tags:
                return source
            return None
        if kind == "code":
            m = re.search(r"/blob/([0-9a-f]{40})/", url) or re.match(
                r"code:([0-9a-f]{40}):", source["origin_key"]
            )
            return source if m and m[1] in commits else None
        if kind == "release_note":
            tag = unquote(url.split("/releases/tag/")[-1])
            return source if (tag, source["text"]) in release_notes else None
        return source if kind == "commit_message" and source.get("occurred_at") else None

    # Keep a mapping from the original ID until all evidence and edges are translated.
    sources = {}
    for source in base_pkg["sources"]:
        if (row := project(source)) is not None:
            sources[source["source_id"]] = {**row, "dataset_id": dataset_id}
    keys = {_mapping(s) for s in sources.values()}
    payloads = []
    for row in base_payloads:
        n = row["number"]
        body = (n, "body", str(n))
        if body not in keys:
            continue
        reduced = {**row, "thread": {**objects[body], **threads[n]}}
        for name, kind in (
            ("issue_comments", "issue_comment"),
            ("reviews", "review"),
            ("review_comments", "review_comment"),
        ):
            reduced[name] = [
                objects[k]
                for item in row.get(name, [])
                if (k := (n, kind, str(item["id"]))) in keys
            ]
        payloads.append(reduced)

    evidence = {}
    release_tags = {}
    originals = {s["source_id"]: s for s in base_pkg["sources"]}
    for ev in base_pkg["evidence"]:
        sid = ev["source_id"]
        if sid not in sources:
            continue
        src = sources[sid]
        if src["source_id"] == sid:
            item = {**ev, "dataset_id": dataset_id}
        elif ev["quote"] == originals[sid]["text"]:
            item = make_evidence(src, src["text"], start=0)
        elif src["text"].count(ev["quote"]) == 1:
            item = make_evidence(src, ev["quote"])
        else:
            continue
        evidence[ev["evidence_id"]] = item
        if sid in page_tags:
            release_tags[ev["evidence_id"]] = page_tags[sid]

    # An entire page is shared evidence. After projection it may still exist
    # while the specific release that it used to prove has disappeared.
    def refs(record, tag=None):
        return [
            evidence[e]["evidence_id"]
            for e in record["evidence_ids"]
            if e in evidence and (tag is None or e not in release_tags or tag in release_tags[e])
        ]

    nodes = {}
    for e in entities:
        p, kind = e["properties"], e["type"]
        if kind in THREADS:
            if p["number"] not in threads:
                continue
            p = threads[p["number"]]
        elif kind == "Commit" and p.get("sha", e["key"]) not in commits:
            continue
        elif kind == "Release" and p.get("tag", e["key"]) not in tags:
            continue
        elif kind in {"File", "Function"} and p["commit_sha"] not in commits:
            continue
        elif kind == "Decision":
            continue
        tag = p.get("tag", e["key"]) if kind == "Release" else None
        nodes[e["id"]] = {
            **e,
            "properties": p,
            "dataset_id": dataset_id,
            "evidence_ids": refs(e, tag),
        }

    for e in entities:
        if e["type"] != "Decision":
            continue
        p = dict(e["properties"])
        proof = p.get("statement_evidence_ids", []) + p.get("rationale_evidence_ids", [])
        if (
            p["subject_id"] not in nodes
            or not proof
            or not set(proof + e["evidence_ids"]) <= evidence.keys()
        ):
            continue
        for field in ("statement_evidence_ids", "rationale_evidence_ids"):
            p[field] = [evidence[i]["evidence_id"] for i in p.get(field, [])]
        nodes[e["id"]] = {**e, "properties": p, "dataset_id": dataset_id, "evidence_ids": refs(e)}

    edges = []
    for r in base_pkg["relations"]:
        if r.get("occurred_at") and not _visible(r["occurred_at"], cutoff):
            continue
        left, right = r["from_id"], r["to_id"]
        if left not in nodes or (right not in nodes and right not in sources):
            continue
        if r["type"] in {"Merged", "MergedAs"}:
            pr = nodes[right if r["type"] == "Merged" else left]
            if pr["properties"].get("merged") is not True:
                continue
        tag = None
        if r["type"] == "HasRelease":
            tag = nodes[right]["properties"].get("tag", nodes[right]["key"])
        ids = refs(r, tag)
        if not ids and (r["evidence_ids"] or r["type"] == "MentionsPR"):
            continue
        if right in sources:
            right = sources[right]["source_id"]
        edges.append(
            {
                **r,
                "dataset_id": dataset_id,
                "to_id": right,
                "evidence_ids": ids,
                "id": relation_id(repo, r["type"], left, right),
            }
        )
    active = {r["from_id"] for r in edges}
    kept = [e for e in nodes.values() if e["type"] != "Developer" or e["id"] in active]
    subjects = []
    for sub in base_pkg["subjects"]:
        node = nodes.get(sub["subject_id"])
        if not node:
            continue
        if node["type"] in THREADS and not node["properties"].get("title"):
            continue
        subjects.append(
            {
                **sub,
                "source_ids": [sources[k]["source_id"] for k in sub["source_ids"] if k in sources],
            }
        )
    docs = sorted(sources.values(), key=lambda r: r["source_id"])
    used = {eid for r in kept + edges for eid in r["evidence_ids"]}
    unique = {ev["evidence_id"]: ev for ev in evidence.values() if ev["evidence_id"] in used}
    manifest = {
        "contract_version": manifest["contract_version"],
        "repo": repo,
        "dataset_id": dataset_id,
        "as_of": cutoff_iso,
        "collection": {"releases_complete": False},
        "gaps": ["Historical projection excludes unverifiable revisions and undated API data."],
        "sources": [
            {k: s[k] for k in ("source_id", "kind", "url", "text_sha256", "origin_key")}
            for s in docs
        ],
    }
    return finish(
        {
            "manifest": manifest,
            "subjects": subjects,
            "sources": docs,
            "entities": sorted(kept, key=lambda e: e["id"]),
            "evidence": [unique[k] for k in sorted(unique)],
            "relations": sorted(edges, key=lambda r: r["id"]),
        },
        payloads,
    )
