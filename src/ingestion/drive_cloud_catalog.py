"""Publish the private team-authored directory index, independently of document content rights."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from src.data_collection import azure_sync, drive_sync, financial_archive
from src.data_collection.macro_http import writer_lock, write_json

SCHEMA = """
CREATE SCHEMA IF NOT EXISTS bizmath_team_drive;
REVOKE ALL ON SCHEMA bizmath_team_drive FROM PUBLIC,bizmath_api,bizmath_web;
CREATE TABLE IF NOT EXISTS bizmath_team_drive.item_version (
    digest text PRIMARY KEY CHECK (digest ~ '^[a-f0-9]{64}$'),
    item jsonb NOT NULL CHECK (jsonb_typeof(item)='object' AND item ? 'drive_file_id')
);
CREATE INDEX IF NOT EXISTS drive_item_identifier ON bizmath_team_drive.item_version ((item->>'drive_file_id'));
CREATE TABLE IF NOT EXISTS bizmath_team_drive.edition (
    snapshot text PRIMARY KEY CHECK (snapshot ~ '^[a-f0-9]{64}$'),
    roots jsonb NOT NULL, items text[] NOT NULL, published_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON ALL TABLES IN SCHEMA bizmath_team_drive FROM PUBLIC,bizmath_api,bizmath_web;
GRANT USAGE ON SCHEMA bizmath_team_drive TO bizmath_ingest,bizmath_team_metadata_reader;
GRANT SELECT,INSERT ON bizmath_team_drive.item_version,bizmath_team_drive.edition TO bizmath_ingest;
GRANT SELECT ON bizmath_team_drive.item_version,bizmath_team_drive.edition TO bizmath_team_metadata_reader;
"""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def collect(data):
    roots, entries, identifiers = [], [], set()
    for root_hash in sorted(drive_sync.APPROVED_ROOT_HASHES):
        directory = Path(data) / "raw/team_drive" / root_hash
        if (directory / "progress.json").exists():
            raise ValueError("Drive inventory refresh is incomplete")
        content = (directory / "manifest.json").read_bytes()
        sha = digest(content)
        if (directory / "manifests" / (sha + ".json")).read_bytes() != content:
            raise ValueError("Drive manifest checksum mismatch")
        manifest = json.loads(content)
        folder = manifest["folder_id"]
        if digest(folder.encode()) != root_hash or manifest["schema_version"] != 1:
            raise ValueError("Unexpected Drive inventory root or schema")
        roots.append({"folder_id": folder, "manifest_sha256": sha})
        for ident, item in sorted(manifest["files"].items()):
            if (not drive_sync.ID.fullmatch(ident) or item["id"] != ident or ident in identifiers
                    or item.get("trashed") or not str(item["version"]).isdecimal()):
                raise ValueError("Invalid or repeated item in the Drive inventory")
            identifiers.add(ident)
            entry = {"folder_id": folder, "drive_file_id": ident, "version": str(item["version"]),
                     "parent_id": item["parents"][0], "path": financial_archive._original_path(item, manifest["files"], folder),
                     "mime_type": item["mimeType"], "modified_time": item["modifiedTime"]}
            for source, field in (("sha256Checksum", "source_sha256"), ("md5Checksum", "source_md5"),
                                  ("headRevisionId", "revision_id"), ("local_sha256", "local_sha256")):
                if item.get(source):
                    entry[field] = item[source]
            if "size" in item:
                entry["size"] = int(item["size"])
            entries.append(entry)
    return {"schema_version": 1, "scope": "team_private_directory_metadata", "roots": roots, "items": entries}


def initialize(db):
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(1642683531)")
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='bizmath_team_metadata_reader'").fetchone():
            db.execute("CREATE ROLE bizmath_team_metadata_reader NOLOGIN")
        db.execute(SCHEMA)
        db.execute((azure_sync.ROOT / "scripts/research_drive_archive.sql").read_text(encoding="utf-8"))
        if db.execute("""SELECT has_schema_privilege('bizmath_api','bizmath_team_drive','USAGE')
                          OR has_schema_privilege('bizmath_web','bizmath_team_drive','USAGE')""").fetchone()[0]:
            raise ValueError("Public application roles can access the private Drive index")


def sync(data, *, force_verify=False):
    from psycopg import connect
    from psycopg.types.json import Jsonb
    from src.platform_data.postgres import checked_dsn

    directory = Path(data) / "raw/pipeline/drive_cloud_catalog"
    with writer_lock(directory / "publish.lock"):
        snapshot = collect(data)
        payload = encode(snapshot)
        sha = digest(payload)
        if len(payload) > 32 * 1024**2:  # Includes upload and download within the existing 64 MiB envelope.
            raise ValueError("Drive index exceeds the approved transfer budget")
        state = directory / "verified.json"
        previous = json.loads(state.read_bytes()) if state.is_file() else {}
        dsn = checked_dsn(os.environ["BIZMATH_POSTGRES_WRITE_DSN"])
        service = azure_sync.connect(("metadata",))
        try:
            blob = service.get_blob_client("metadata", financial_archive.PREFIX + "directory/" + sha + ".json")
            existing = blob.exists()
            if not existing:
                financial_archive._upload(blob, payload, sha)
            properties = financial_archive._properties(blob, sha, len(payload))
            etag = str(properties.etag)
            verify_blob = not existing or force_verify or ((sha, etag) != (previous.get("snapshot"), previous.get("etag")))
            if verify_blob:
                financial_archive._download(blob, sha, len(payload))
        finally:
            service.close()
        with connect(dsn, autocommit=True) as db, db.transaction(), db.cursor() as cur:
            cur.execute("SET LOCAL ROLE bizmath_ingest")
            cur.execute("SET LOCAL statement_timeout='20s'")
            cur.execute("SELECT pg_advisory_xact_lock(1642683531)")
            cur.execute("SELECT 1 FROM bizmath_team_drive.edition WHERE snapshot=%s", (sha,))
            new = cur.fetchone() is None
            added = 0
            if new:
                values = [(digest(encode(r)), r) for r in snapshot["items"]]
                keys = [k for k, _ in values]
                cur.execute("SELECT digest FROM bizmath_team_drive.item_version WHERE digest=ANY(%s::text[])", (keys,))
                prior = {v[0] for v in cur}
                changed = [(k, Jsonb(r)) for k, r in values if k not in prior]
                if changed:
                    cur.executemany("INSERT INTO bizmath_team_drive.item_version VALUES(%s,%s)", changed)
                added = len(changed)
                cur.execute("INSERT INTO bizmath_team_drive.edition(snapshot,roots,items) VALUES(%s,%s,%s)",
                            (sha, Jsonb(snapshot["roots"]), keys))
            cur.execute("SELECT roots,cardinality(items) FROM bizmath_team_drive.edition WHERE snapshot=%s", (sha,))
            roots, count = cur.fetchone()
            if count != len(snapshot["items"]) or roots != snapshot["roots"]:
                raise ValueError("Drive edition count or lineage mismatch")
            if new or force_verify or previous.get("snapshot") != sha:
                cur.execute("""SELECT v.item FROM bizmath_team_drive.edition e
                    CROSS JOIN LATERAL unnest(e.items) WITH ORDINALITY AS x(d, n)
                    JOIN bizmath_team_drive.item_version v ON v.digest=x.d WHERE e.snapshot=%s ORDER BY x.n""", (sha,))
                restored = {**snapshot, "roots": roots, "items": [r[0] for r in cur]}
                if digest(encode(restored)) != sha:
                    raise ValueError("PostgreSQL Drive index restore checksum mismatch")
        folders = sum(r["mime_type"] == drive_sync.FOLDER for r in snapshot["items"])
        receipt = {"snapshot": sha, "etag": etag, "bytes": len(payload), "rows": count,
                   "folders": folders, "files": count - folders}
        if receipt != previous:
            write_json(state, receipt)
        return {"status": "UPDATED" if new or not existing else "NO_CHANGE", **receipt,
                "blob_uploads": int(not existing), "blob_verification_reads": int(verify_blob), "inserted_versions": added}


def fetch_cleared_originals(data, *, max_requests, max_bytes):
    """Resume only version-bound grants for uncached originals in the two inventories."""
    receipts = financial_archive._receipts(Path(data))
    usage = {"requests": 0, "bytes": 0, "pending": 0}
    if not receipts:
        return usage
    for root_hash in sorted(drive_sync.APPROVED_ROOT_HASHES):
        directory = Path(data) / "raw/team_drive" / root_hash
        manifest = json.loads((directory / "manifest.json").read_bytes())
        folder = manifest["folder_id"]
        if digest(folder.encode()) != root_hash:
            raise ValueError("Unexpected Drive root")
        selected = set()
        for ident, item in manifest["files"].items():
            version = str(item["version"])
            grant = financial_archive._receipt(receipts, ident, version)
            expected = grant.get("sha256")
            if (not item.get("capabilities", {}).get("canDownload") or not azure_sync.DIGEST.fullmatch(expected or "")
                    or not financial_archive._right(grant, expected, version)
                    or item.get("sha256Checksum", expected) != expected or item.get("local_sha256") == expected
                    or item.get("mimeType") not in financial_archive.MIME.get(Path(item["name"]).suffix.lower(), ())):
                continue
            selected.add(ident)
        if not selected:
            continue
        usage["pending"] += len(selected)
        if max_requests > usage["requests"] and max_bytes > usage["bytes"]:
            result = drive_sync.sync(data, folder_id=folder, selected_ids=selected,
                                     max_requests=max_requests-usage["requests"], max_bytes=max_bytes-usage["bytes"])
            usage["requests"] += result["request_count"]
            usage["bytes"] += result["download_bytes"]
            usage["pending"] -= result["download_files"]
            if result["status"] in {"FAILED", "BLOCKED"}:
                usage["source_status"] = result["status"]
    return usage


def publish_current(data, *, max_requests=0, max_download_bytes=0):
    """Publish current private metadata and only document versions cleared for cloud archival."""
    # Check manifest integrity and containment before selecting any original for download.
    collect(data)
    from . import drive_original_archive as originals
    if originals.grant_file(data).exists():
        from scripts.drive_originals import acquire
        originals.commit_grant(data, originals.prepare(data))
        media = acquire(data, max_requests=max_requests, max_bytes=max_download_bytes)
        summary = sync(data)
        content = originals.archive(data, max_storage_bytes=3_000_000_000,
                                    max_verify_bytes=3_000_000_000, publish_catalog=True)
        if content["status"] != "NO_CHANGE":
            summary["status"] = content["status"]
        return {**summary, "source_download":{k:v for k,v in media.items() if k!="outcomes"},
                "originals":content}
    fetched = fetch_cleared_originals(data, max_requests=max_requests, max_bytes=max_download_bytes)
    summary = sync(data)
    summary["source_download"] = fetched
    summary["original_uploads"] = 0
    plan = financial_archive.transfer(data)
    summary["eligible_originals"] = plan["eligible_files"]
    if plan["snapshot"]:
        remaining = 64 * 1024**2 - summary["bytes"] * (summary["blob_uploads"] + summary["blob_verification_reads"])
        service = azure_sync.connect(("raw-data", "documents", "metadata"))
        try:
            archive = financial_archive.transfer(data, service, approved_snapshot=plan["snapshot"],
                                                 max_files=500, max_bytes=remaining)
            summary["original_uploads"] = archive["delta_files"]
            if archive["delta_files"]:
                summary["status"] = "UPDATED"
        finally:
            service.close()
    if fetched["pending"]:
        summary["status"] = fetched.get("source_status", "PARTIAL")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--init-schema", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.init_schema:
        import psycopg
        from src.platform_data.postgres import checked_dsn
        with psycopg.connect(checked_dsn(os.environ["BIZMATH_POSTGRES_ADMIN_DSN"])) as connection:
            initialize(connection)
    print(json.dumps(sync(args.data_dir, force_verify=args.verify), sort_keys=True))
