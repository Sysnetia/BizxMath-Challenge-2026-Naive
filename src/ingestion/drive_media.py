"""Fetch verified media for the current two Drive inventories with a bounded pool of readers."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from threading import Lock, local
import time

import requests

from src.data_collection import drive_sync
from src.data_collection.macro_http import writer_lock
from .drive_cloud_catalog import collect, digest


def cache_originals(data, *, max_bytes, max_requests, workers=4):
    data = Path(data)
    if not (1 <= workers <= 4) or min(max_bytes,max_requests) < 0:
        raise ValueError("Use one to four workers and nonnegative budgets")
    state = data / "raw/pipeline/drive_originals"
    with writer_lock(state / "media.lock"):
        return _cache(data,max_bytes,max_requests,workers)


def _cache(data, max_bytes, max_requests, workers):
    from .drive_original_archive import allowed_versions, check_policy, grant_file
    check_policy()
    approved = allowed_versions(json.loads(grant_file(data).read_bytes()))
    snapshot = collect(data)
    counters = {"requests":0,"download_bytes":0,"cached":0,"skipped":0,"changed":0}
    lock, tls = Lock(), local()
    stopped = []
    phase = [0.0]
    def charge(host):
        with lock:
            if stopped:
                raise RuntimeError(stopped[0])
            if counters["requests"] >= max_requests:
                raise RuntimeError("Drive request budget exhausted")
            counters["requests"] += 1
            wait = phase[0] - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            phase[0] = time.monotonic()+0.15
    headers = None
    def get(suffix="", **params):
        if not hasattr(tls,"session"):
            tls.session = requests.Session()
        charge("www.googleapis.com")
        res = tls.session.get(drive_sync.API+suffix, headers=headers, params=params, stream=True,
                              allow_redirects=False, timeout=(10,60))
        if res.status_code != 200:
            status = res.status_code
            res.close()
            if status in {401,403,429}:
                with lock:
                    stopped.append(f"Drive HTTP {status}")
            raise RuntimeError(f"Drive HTTP {status}")
        return res

    grouped = {}
    entries = {}
    for row in snapshot["items"]:
        entries[row["drive_file_id"]] = row
        if row["mime_type"] not in {"application/pdf","text/markdown"} or (
                row["drive_file_id"], row["version"], row.get("source_sha256")) not in approved:
            continue
        expected = row["source_sha256"]
        cache = data / "raw/team_drive" / digest(row["folder_id"].encode()) / "objects" / expected
        if cache.is_file() and cache.stat().st_size == row["size"]:
            counters["skipped"] += 1
            continue
        grouped.setdefault((row["folder_id"],row["parent_id"]),[]).append((row,cache))
    if not grouped:
        return counters
    counter_bytes = sum(r["size"] for batch in grouped.values() for r,_ in batch)
    if counter_bytes > max_bytes:
        raise ValueError("Planned source bytes exceed the acquisition budget")
    headers = drive_sync._headers(charge)
    # Reuse shared parent membership only within a short batch; content is always checked against Google's SHA.
    def listing(parent):
        if not drive_sync.ID.fullmatch(parent):
            raise ValueError("Invalid parent ID")
        token = None
        rows = {}
        for _ in range(8):
            params = dict(q=f"'{parent}' in parents and trashed = false", fields="nextPageToken,incompleteSearch,files("+drive_sync.FIELDS+")",
                          pageSize=100, supportsAllDrives="true", includeItemsFromAllDrives="true")
            if token:
                params["pageToken"] = token
            with get(**params) as response:
                page = response.json()
            if page.get("incompleteSearch") or not isinstance(page.get("files"),list):
                raise ValueError("Incomplete Drive membership response")
            rows.update({r["id"]:r for r in page["files"]})
            nxt = page.get("nextPageToken")
            if not nxt:
                return rows
            if nxt == token:
                break
            token = nxt
        raise ValueError("Unexpected directory pagination")

    def group(key, pairs):
        folder,parent = key
        chain = [parent]
        while chain[-1] != folder:
            node = entries[chain[-1]]
            if node["mime_type"] != drive_sync.FOLDER or node["parent_id"] in chain:
                raise ValueError("Drive containment changed")
            chain.append(node["parent_id"])
        moment, children = None, {}
        for meta, dest in pairs:
            if dest.is_file() and dest.stat().st_size == meta["size"]:
                with lock:
                    counters["skipped"] += 1
                continue
            if moment is None or time.monotonic()-moment > 120:
                with get("/"+folder,fields="id,mimeType,trashed",supportsAllDrives="true") as r:
                    root = r.json()
                if root.get("trashed") or root["id"] != folder or root["mimeType"] != drive_sync.FOLDER:
                    raise ValueError("Drive root is unavailable")
                for child, ancestor in reversed(list(zip(chain,chain[1:]))):
                    if listing(ancestor).get(child,{}).get("mimeType") != drive_sync.FOLDER:
                        raise ValueError("Drive folder moved outside the approved subtree")
                children = listing(parent)
                moment = time.monotonic()
            file_id = meta["drive_file_id"]
            item = children.get(file_id,{})
            if (item.get("trashed") or not item.get("capabilities",{}).get("canDownload")
                    or item.get("mimeType") != meta["mime_type"] or str(item.get("version")) != meta["version"]
                    or item.get("sha256Checksum") != meta["source_sha256"] or int(item.get("size",-1)) != meta["size"]):
                with lock:
                    counters["changed"] += 1
                continue
            dest.parent.mkdir(parents=True,exist_ok=True)
            temp = None
            total = 0
            try:
                h = sha256()
                with get("/"+file_id,alt="media",supportsAllDrives="true") as response:
                    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as output:
                        temp = Path(output.name)
                        for block in response.iter_content(256*1024):
                            total += len(block)
                            if total > meta["size"]:
                                raise ValueError("Drive payload too large for pinned version")
                            h.update(block)
                            output.write(block)
                if total != meta["size"] or h.hexdigest()!=meta["source_sha256"]:
                    raise ValueError("Drive payload checksum differs from signed-off inventory")
                if not dest.is_file() or dest.stat().st_size != meta["size"]:
                    os.replace(temp,dest)
                with lock:
                    counters["cached"] += 1
                    counters["download_bytes"] += total
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = [pool.submit(group,key,pairs) for key,pairs in grouped.items()]
        for result in as_completed(results):
            result.result()
    return counters


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", required=True, type=Path)
    cli.add_argument("--max-requests", required=True, type=int)
    cli.add_argument("--max-bytes", required=True, type=int)
    cli.add_argument("--workers", default=4, type=int)
    options = cli.parse_args()
    print(json.dumps(cache_originals(options.data_dir, max_requests=options.max_requests,
                                     max_bytes=options.max_bytes, workers=options.workers)))
