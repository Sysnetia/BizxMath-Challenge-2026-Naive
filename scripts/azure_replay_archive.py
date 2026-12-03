"""Archive validated economic replay inputs outside the serving snapshot.

The replay itself selects requests from the historical cache. The request index,
responses from other API families and files outside the audited rows are excluded.
"""
import argparse
import json
from pathlib import Path

from src.data_collection import azure_sync as azure
from src.data_collection import replay_updates
from src.data_collection.macro_collector import indicator_catalog

OBJECTS = azure.PREFIX + "objects/"
MANIFESTS = azure.PREFIX + "evidence/replay/"
LIMIT = 64 * 1024 * 1024


def reviewed_package(data):
    catalog = indicator_catalog()
    audit = data / "metadata/update_replay.csv"
    rows = azure.audit_csv(audit, ("code", "baseline_end_year", "holdout_start_year",
                                    "holdout_end_year", "parser_version", "baseline_count", "baseline_latest",
                                    "holdout_count", "holdout_latest", "result", "raw_sha256", "error"))
    providers = {}
    selected = set()
    for row in rows:
        spec = catalog[row["code"]]
        original = catalog[spec["parent_code"]] if spec.get("parent_code") else spec
        if (original["source"] not in {"WDI", "GEM", "Norges Bank"} or not azure.cloud_allowed(original) or not azure.cloud_allowed(spec)
                or original["permissions"].get("store_api_responses") is not True
                or spec["permissions"].get("store_api_responses") is not True
                or not spec.get("attribution") or not spec.get("terms_url")):
            raise ValueError("The replay includes a series without raw cloud storage rights")
        providers[row["code"]] = {k: spec[k] for k in ("source", "series_id", "attribution", "terms_url")}
        providers[row["code"]]["original_series"] = original["code"]
        selected.update(row["raw_sha256"].split())

    # Reconstruct the exact official requests through the real collectors, using only
    # recorded responses. Compare all audited columns before building any cloud paths.
    windows = {(int(r["holdout_start_year"]), int(r["holdout_end_year"])) for r in rows}
    if len(windows) != 1:
        raise ValueError("Expected a single audited replay window")
    folder = data / "raw/update-replay"
    frozen = azure.FrozenResponses(folder, selected)
    policy = json.loads((azure.ROOT / "data/metadata/source_review.json").read_bytes())["azure_audit_outputs"]
    audit_sha = azure.sha(audit.read_bytes().replace(b"\r\n", b"\n"))
    replay = replay_updates.replay(data, *windows.pop(), archive=frozen, save=False,
                                    frozen_horizon=audit_sha in policy.get("frozen_replay_approved_sha256_lf", []))
    if rows != [{k: str(v) for k, v in row.items()} for row in replay] or any(r["error"] for r in rows):
        raise ValueError("The original responses do not reproduce the audited results")
    if {r["sha256"] for r in frozen.index.values()} != selected:
        raise ValueError("Some original hashes cannot be attributed to validated provider requests")
    objects = {h: folder / "objects" / h for h in sorted(selected)}
    requests = {url: {"sha256": receipt["sha256"], "bytes": objects[receipt["sha256"]].stat().st_size}
                for url, receipt in sorted(frozen.index.items())}
    body = json.dumps({"schema_version": 1, "purpose": "economic_api_replay", "audit_sha256_lf": audit_sha,
                       "sources": providers, "series_inputs": {r["code"]: r["raw_sha256"].split() for r in rows},
                       "object_prefix": OBJECTS, "requests": requests},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf8")
    if len(body) + sum(p.stat().st_size for p in objects.values()) > LIMIT:
        raise ValueError("Package exceeds the approved 64 MiB envelope")
    return body, objects


def synchronize(service, body, objects, approved=None):
    pin = azure.sha(body)
    if approved is not None and approved != pin:
        raise ValueError("The proposed manifest differs from the reviewed plan")
    entries = [{"container": "raw-data", "sha256": h, "size": p.stat().st_size} for h, p in objects.items()]
    pending = azure.plan_upload(service, entries)
    client = service.get_blob_client("metadata", MANIFESTS + pin + ".json")
    already = client.exists()
    if already and not azure.info_matches(client.get_blob_properties(), pin, len(body)):
        raise ValueError("Existing evidence manifest has a different owner, size or digest")
    planned_bytes = sum(row["size"] for row in pending) + (0 if already else len(body))
    result = {"manifest_sha256": pin, "manifest_blob": MANIFESTS + pin + ".json",
              "raw_objects": len(objects), "raw_bytes": sum(row["size"] for row in entries),
              "manifest_bytes": len(body), "reused_objects": len(objects) - len(pending),
              "planned_objects": len(pending) + int(not already), "planned_bytes": planned_bytes,
              "created_objects": 0, "created_bytes": 0, "readback_objects": 0}
    if approved is None:
        return result
    for row in pending:
        digest = row["sha256"]
        payload = objects[digest].read_bytes()
        if azure.sha(payload) != digest or len(payload) != row["size"]:
            raise ValueError("Original changed since validation")
        target = service.get_blob_client("raw-data", OBJECTS + digest)
        if azure.put(target, payload, digest):
            result["created_objects"] += 1
            result["created_bytes"] += len(payload)
        azure.verified_read(target, digest, len(payload))
        result["readback_objects"] += 1
    if not already:
        if azure.put(client, body, pin):
            result["created_objects"] += 1
            result["created_bytes"] += len(body)
        azure.verified_read(client, pin, len(body))
        result["readback_objects"] += 1
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--apply-reviewed", metavar="MANIFEST_SHA256", help="Apply the matching private Blob plan")
    args = parser.parse_args()
    body, objects = reviewed_package(args.data_dir.resolve())
    with azure.connect(("metadata", "raw-data")) as service:
        print(json.dumps(synchronize(service, body, objects, args.apply_reviewed), indent=2))


if __name__ == "__main__":
    main()
