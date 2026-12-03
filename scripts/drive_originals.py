"""Resume private Drive originals from verified inventories, retaining SHA-bound source evidence."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

from src.data_collection import azure_sync, drive_sync
from src.data_collection.macro_http import write_json, writer_lock
from src.ingestion.drive_cloud_catalog import collect


def pending(directory, allowed):
    cache = directory / "objects"
    inventory = json.loads((directory / "manifest.json").read_bytes())
    return inventory["folder_id"], [(i, r) for i, r in inventory["files"].items()
        if (i, str(r["version"]), r.get("sha256Checksum")) in allowed and r["mimeType"] in {"text/markdown", "application/pdf"} and r.get("capabilities", {}).get("canDownload")
        and not (cache / r["sha256Checksum"]).is_file()]


def acquire(data, *, max_requests, max_bytes):
    data = Path(data).resolve()
    from src.ingestion.drive_original_archive import allowed_versions, check_policy, grant_file
    check_policy()
    grant = json.loads(grant_file(data).read_bytes())
    allowed = allowed_versions(grant)
    snapshot = collect(data)
    state = data / "raw/pipeline/drive_originals"
    totals = Counter()
    outcomes = []
    # Interleave roots. Finish a small batch before writing the next checkpoint.
    with writer_lock(state / "fetch.lock"):
        stopped = set()
        while totals["requests"] < max_requests and totals["bytes"] < max_bytes:
            advanced = False
            for root in snapshot["roots"]:
                root_hash = azure_sync.sha(root["folder_id"].encode())
                if root_hash in stopped:
                    continue
                directory = data / "raw/team_drive" / root_hash
                folder, needs = pending(directory, allowed)
                if not needs:
                    stopped.add(root_hash)
                    continue
                batch = sorted(needs, key=lambda pair: (int(pair[1]["size"]), pair[0]))[:8]
                budget = max_bytes - totals["bytes"]
                if not budget or max_requests - totals["requests"] < 5:
                    break
                result = drive_sync.sync(data, folder_id=folder, max_requests=max_requests - totals["requests"],
                                         max_bytes=budget, selected_ids={i for i, _ in batch})
                for key, field in (("requests", "request_count"), ("bytes", "download_bytes"), ("files", "download_files")):
                    totals[key] += result[field]
                outcomes.append({k:result[k] for k in ("status", "reason", "request_count", "download_files",
                                                        "download_bytes", "cache_hits", "retry_at") if k in result})
                checkpoint = {"at": datetime.now(timezone.utc).isoformat(), **dict(totals), "outcomes":outcomes}
                write_json(state / "last-run.json", checkpoint)
                print(json.dumps({k:v for k,v in checkpoint.items() if k!="outcomes"}), flush=True)
                if result["status"] not in {"UPDATED", "NO_CHANGE"}:
                    stopped.add(root_hash)
                elif result["download_files"] or result["cache_hits"]:
                    advanced = True
                else:
                    stopped.add(root_hash)
            if not advanced:
                break
    return dict(totals, outcomes=outcomes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--max-requests", type=int, required=True)
    parser.add_argument("--max-bytes", type=int, required=True)
    args = parser.parse_args()
    stats = acquire(args.data_dir, max_requests=args.max_requests, max_bytes=args.max_bytes)
    print(json.dumps(stats, ensure_ascii=True))
