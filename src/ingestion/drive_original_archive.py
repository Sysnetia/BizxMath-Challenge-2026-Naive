"""Archive the exact Drive versions named by the team's private-storage authorization."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path

from src.data_collection import azure_sync, drive_sync, financial_archive
from src.data_collection.macro_http import write_json, writer_lock
from .drive_cloud_catalog import collect, digest, encode
from scripts.private_sbv import private_policy
from scripts.private_data_archive import SECRET

GRANT_SCOPE = "project_owner_azure_private_internal_research"
MEDIA = {"application/pdf": "documents", "text/markdown": "raw-data"}


def grant_file(data):
    return Path(data) / "raw/financials/drive_private_storage_grant.json"


def check_policy():
    return private_policy("drive_raw_ocr")


def allowed_versions(grant):
    if (grant["scope"] != GRANT_SCOPE or grant["audience"] != "authenticated_project_members"
            or grant["public_redistribution"] is not False or "local_storage" not in grant["permissions"]
            or {digest(r.encode()) for r in grant["scope_roots"]} != drive_sync.APPROVED_ROOT_HASHES):
        raise ValueError("Unexpected private Drive source grant")
    excluded = set(grant["excluded_ids"])
    return {(item["drive_file_id"], item["version"], item["source_sha256"])
            for item in grant["items"] if item["drive_file_id"] not in excluded}

def prepare(data):
    """Record current provider IDs, versions and content hashes after an explicit owner decision."""
    check_policy()
    catalog = collect(data)
    roots = [r["folder_id"] for r in catalog["roots"]]
    private = {
        "scope": GRANT_SCOPE, "permissions": ["local_storage", "private_azure_storage", "team_research"],
        "audience": "authenticated_project_members", "public_redistribution": False,
        "source": "project_owner_instruction", "scope_roots": roots,
        "provenance": "Google Drive v3 source metadata; bank filings and team OCR retain their source attribution.",
        "items": [
            {k:r[k] for k in ("folder_id", "drive_file_id", "version", "source_sha256", "size", "mime_type")}
            for r in catalog["items"] if r["mime_type"] in MEDIA and r.get("source_sha256")
        ],
        "excluded_ids": [],
    }
    return private


def commit_grant(data, grant):
    path = grant_file(data)
    previous = json.loads(path.read_bytes()) if path.exists() else {}
    if previous:
        # Keep exception IDs even when the publisher revises their contents.
        if any(previous.get(k) != grant[k] for k in ("scope", "permissions", "audience", "public_redistribution", "scope_roots")):
            raise ValueError("Private archive scope changed; cannot replace the authorization")
        grant["excluded_ids"] = previous["excluded_ids"]
    if previous != grant:
        if previous:
            history = path.parent / "drive_grants" / (digest(encode(previous)) + ".json")
            write_json(history, previous)
        write_json(path, grant)


def archive(data, *, max_storage_bytes, max_verify_bytes, service=None, publish_catalog=False):
    """Stage verified originals independently, track completed bytes and only publish complete editions."""
    from azure.core.exceptions import ResourceExistsError
    from azure.core import MatchConditions

    check_policy()
    data = Path(data)
    journal = data / "raw/pipeline/drive_originals"
    catalog = collect(data)
    grant = json.loads(grant_file(data).read_bytes())
    if (grant.get("scope") != GRANT_SCOPE or grant.get("audience") != "authenticated_project_members"
            or grant.get("public_redistribution") is not False or "private_azure_storage" not in grant["permissions"]
            or set(grant["scope_roots"]) != {r["folder_id"] for r in catalog["roots"]}):
        raise ValueError("Invalid private-storage grant")
    pinned = {row["drive_file_id"]:row for row in grant["items"]}
    exclusion = set(grant["excluded_ids"])
    allowed, unique, denied = [], {}, Counter()
    for row in catalog["items"]:
        if row["mime_type"] not in MEDIA:
            continue
        key = row["drive_file_id"]
        signature = pinned.get(key)
        if key in exclusion or not signature or any(row.get(k) != signature.get(k) for k in
                ("folder_id", "drive_file_id", "version", "source_sha256", "size", "mime_type")):
            denied["restriction_or_unreviewed_change"] += 1
            continue
        sha, size = row["source_sha256"], row["size"]
        if not azure_sync.DIGEST.fullmatch(sha) or type(size) is not int or size <= 0:
            raise ValueError("Invalid source checksum or size")
        name = financial_archive.PREFIX + "objects/" + sha
        container = MEDIA[row["mime_type"]]
        allowed.append({**{k:v for k,v in row.items() if k!="local_sha256"},
                        "container":container, "blob_name":name})
        path = data / "raw/team_drive" / digest(row["folder_id"].encode()) / "objects" / sha
        own = unique.setdefault((container,sha), {"size":size,"paths":[],"name":name})
        if own["size"] != size:
            raise ValueError("Conflicting size for the same Drive original")
        own["paths"].append(path)
    manifest = encode({"schema_version":1, "access":GRANT_SCOPE, "roots":grant["scope_roots"],
                       "grant_sha256":digest(encode(grant)), "files":allowed})
    snap = digest(manifest)
    plan_size = sum(v["size"] for v in unique.values()) + len(manifest)
    if plan_size > min(max_storage_bytes, max_verify_bytes):
        raise ValueError("Intended full archive exceeds the private storage or verification allowance")
    counts = Counter()
    managed = service is None
    service = service or azure_sync.connect(("documents", "raw-data", "metadata"))
    try:
        with writer_lock(journal / "azure.lock"):
            path = journal / "verified-objects.json"
            prior = json.loads(path.read_bytes()) if path.is_file() else {}
            new_keys = [k for k in unique if (k[0]+"/"+k[1]) not in prior]
            if new_keys:
                account_bytes = sum(b.size for c in azure_sync.CONTAINERS
                                    for b in service.get_container_client(c).list_blobs())
                pending_bytes = sum(unique[k]["size"] for k in new_keys) + len(manifest)
                if account_bytes + pending_bytes > 5_000_000_000:
                    raise ValueError("Drive archive would exceed the approved account storage allowance")
            for (container, sha), item in unique.items():
                key = container + "/" + sha
                if key in prior:
                    continue  # Prior SHA readback for immutable object. Verify properties again at acceptance.
                local = next((p for p in item["paths"] if p.is_file() and p.stat().st_size == item["size"]), None)
                if local is None:
                    continue
                content = local.read_bytes()
                if digest(content) != sha:
                    denied["local_checksum_mismatch"] += 1
                    continue
                if SECRET.search(content):
                    # Quarantine only this digest. Keep other independently eligible originals transferable.
                    held = set(grant["excluded_ids"])
                    held.update(row["drive_file_id"] for row in allowed if row["source_sha256"] == sha)
                    if held != set(grant["excluded_ids"]):
                        grant["excluded_ids"] = sorted(held)
                        write_json(grant_file(data), grant)
                    denied["credential_pattern"] += 1
                    continue
                del content
                blob = service.get_blob_client(container, item["name"])
                try:
                    with local.open("rb") as stream:
                        blob.upload_blob(stream, overwrite=False, length=item["size"], validate_content=True,
                                         metadata={"sha256":sha, "owner":financial_archive.OWNER},
                                         max_concurrency=1)
                    counts["uploaded_objects"] += 1
                    counts["uploaded_bytes"] += item["size"]
                except ResourceExistsError:
                    counts["already_exists"] += 1
                prop = financial_archive._properties(blob, sha, item["size"])
                hasher = hashlib.sha256()
                length = 0
                for block in blob.download_blob(etag=prop.etag, match_condition=MatchConditions.IfNotModified).chunks():
                    length += len(block)
                    hasher.update(block)
                if length != item["size"] or hasher.hexdigest() != sha:
                    raise ValueError("Private Azure archive readback checksum mismatch")
                counts["verified_bytes"] += length
                counts["verified_objects"] += 1
                prior[key] = {"etag":str(prop.etag), "bytes":length, "sha256":sha}
                write_json(path, prior)
            done = {k for k in unique if (k[0]+"/"+k[1]) in prior}
            complete = len(done)==len(unique)
            published = False
            if complete and publish_catalog:
                states = journal / "edition.json"
                previous = json.loads(states.read_bytes()) if states.is_file() else {}
                blob = service.get_blob_client("metadata", financial_archive.PREFIX + "manifests/" + snap + ".json")
                existed = blob.exists()
                if previous.get("snapshot") != snap or not existed:
                    for container, sha in sorted(done):
                        item = unique[container,sha]
                        props = financial_archive._properties(service.get_blob_client(container,item["name"]), sha, item["size"])
                        if str(props.etag)!=prior[container+"/"+sha]["etag"]:
                            raise ValueError("Archive ETag changed after content verification")
                    financial_archive._upload(blob,manifest,snap)
                    _, etag = financial_archive._download(blob,snap,len(manifest))
                    published = True
                    write_json(states, {"snapshot":snap,"etag":etag,"items":len(allowed),"objects":len(done),
                                        "object_bytes":sum(unique[k]["size"] for k in done),"manifest_bytes":len(manifest)})
                if not published and str(blob.get_blob_properties().etag) != previous.get("etag"):
                    raise ValueError("Archive manifest changed after verified publication")
                if os.environ.get("BIZMATH_POSTGRES_WRITE_DSN"):
                    from src.platform_data.team_drive_content import activate_manifest
                    activate_manifest(manifest, snap)
            return {"status":("UPDATED" if published or counts["uploaded_objects"] else "NO_CHANGE") if complete and publish_catalog else "PARTIAL", "manifest_sha256":snap,
                    "eligible_files":len(allowed), "unique_objects":len(unique), "planned_bytes":plan_size,
                    "stored_originals":len(done), "stored_bytes":sum(unique[k]["size"] for k in done),
                    "denied":dict(denied), **dict(counts)}
    finally:
        if managed:
            service.close()
