"""Immutable private RAW/OCR releases. The scope and budget are independent of macro sync."""
import argparse
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from . import azure_sync, drive_sync
from .macro_http import atomic_write, write_json, writer_lock
from src.ingestion.storage import load_banks

PREFIX = "banking-financials/"
OWNER = "bizmath-banking-financials"
MIME = {
    ".pdf": ("application/pdf",),
    ".md": ("text/markdown", "text/plain", "application/octet-stream"),
    ".txt": ("text/plain",),
    ".json": ("application/json", "text/plain", "application/octet-stream"),
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _receipts(data):
    path = data / "raw/financials/drive_receipts.json"
    return json.loads(path.read_bytes()) if path.is_file() else {}


def _receipt(receipts, file_id, version):
    item = receipts.get(file_id, {})
    if str(item.get("version", "")) != version:
        item = item.get("versions", {}).get(version, {})
    return item


def _safe_url(value):
    if not isinstance(value, str):
        return False
    try:
        u = urlsplit(value)
        host = u.hostname
    except ValueError:
        return False
    return (u.scheme == "https" and bool(host) and not (u.username or u.password or u.query or u.fragment)
            and "tinixai" not in value.lower())


def _right(rec, digest, version):
    return (rec.get("allow_azure_storage") is True and rec.get("allow_azure_metadata") is True
            and rec.get("sha256") == digest and str(rec.get("version", "")) == version
            and _safe_url(rec.get("original_source_url")) and _safe_url(rec.get("azure_rights_url"))
            and rec.get("independent_origin_verified") is True)


def _original_path(item, files, folder):
    parts, visited = [], set()
    while True:
        name = item["name"]
        if not name or name in {".", ".."} or re.search(r"[/\\\x00-\x1f]", name):
            raise ValueError("Unsafe Drive filename")
        parts.append(name)
        parents = item["parents"]
        if parents == [folder]:
            return "/".join(reversed(parts))
        if len(parents) != 1 or parents[0] in visited:
            raise ValueError("Ambiguous Drive ancestry")
        parent = parents[0]
        visited.add(parent)
        item = files[parent]
        if item.get("mimeType") != drive_sync.FOLDER:
            raise ValueError("Invalid ancestor")


def inventory(data):
    data = Path(data).resolve()
    receipts = _receipts(data)
    banks = set(load_banks())
    rows, objects, excluded = [], {}, Counter()
    totals = dict(scoped_inventories=0, inventoried_files=0, local_verified_files=0,
                  local_verified_bytes=0, inventory_bytes_missing_local=0)
    seen = set()
    for manifest in sorted((data / "raw/team_drive").glob("*/manifest.json")):
        cache = manifest.parent
        if manifest.resolve() != manifest:
            raise ValueError("Unexpected Drive manifest location")
        payload = manifest.read_bytes()
        catalog = json.loads(payload)
        folder = catalog.get("folder_id", "")
        if not drive_sync.approved_root(folder) or cache.name != azure_sync.sha(folder.encode()):
            excluded["out_of_scope_inventory"] += 1
            continue
        immutable = cache / "manifests" / (azure_sync.sha(payload) + ".json")
        if immutable.resolve() != immutable or not immutable.is_file() or immutable.read_bytes() != payload:
            raise ValueError("Drive inventory checksum mismatch")
        totals["scoped_inventories"] += 1
        for ident, item in sorted(catalog["files"].items()):
            mime = item["mimeType"]
            if mime.startswith("application/vnd.google-apps."):
                continue
            totals["inventoried_files"] += 1
            size = int(item.get("size") or 0)
            digest, version = item.get("local_sha256", ""), str(item.get("version", ""))
            if size <= 0 or not azure_sync.DIGEST.fullmatch(digest or ""):
                totals["inventory_bytes_missing_local"] += max(size, 0)
                excluded["no_verified_binary"] += 1
                continue
            path = cache / "objects" / digest
            if path.resolve() != path or not path.is_file() or path.stat().st_size != size:
                excluded["missing_or_changed_local_object"] += 1
                totals["inventory_bytes_missing_local"] += size
                continue
            if (path not in seen and azure_sync.file_hash(path) != digest) or (
                    item.get("sha256Checksum") and item["sha256Checksum"] != digest):
                raise ValueError("Source checksum mismatch")
            seen.add(path)
            totals["local_verified_files"] += 1
            totals["local_verified_bytes"] += size
            rec = _receipt(receipts, ident, version)
            if not _right(rec, digest, version):
                excluded["missing_version_bound_cloud_or_metadata_rights"] += 1
                continue
            ext = Path(item["name"]).suffix.lower()
            period = str(rec.get("fiscal_period") or rec.get("year", ""))
            report_type = rec.get("report_type", "")
            if (not drive_sync.ID.fullmatch(ident) or rec.get("bank") not in banks
                    or not re.fullmatch(r"(?:19|20)\d\d(?:-Q[1-4]|-H[12])?", period)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", report_type)
                    or mime not in MIME.get(ext, ()) or not version.isdecimal()):
                excluded["incomplete_classification"] += 1
                continue
            try:
                original_path = _original_path(item, catalog["files"], folder)
            except (KeyError, ValueError):
                excluded["ambiguous_origin"] += 1
                continue
            container = "documents" if ext == ".pdf" else "raw-data"
            original = rec.get("original_pdf_sha256")
            if original is not None and not azure_sync.DIGEST.fullmatch(original):
                excluded["invalid_parent_document_reference"] += 1
                continue
            row = dict(drive_file_id=ident, folder_id=folder, original_path=original_path,
                       filename=item["name"], bank=rec["bank"], fiscal_period=period, report_type=report_type,
                       source_url=rec["original_source_url"], usage_rights="private_azure_archive",
                       rights_url=rec["azure_rights_url"], version=version, sha256=digest,
                       mime_type=mime, size=size, original_pdf_sha256=original, container=container,
                       blob_path=PREFIX+"objects/"+digest)
            rows.append(row)
            objects[(container, digest)] = path
    if len({r["drive_file_id"] for r in rows}) != len(rows):
        raise ValueError("A Drive item occurs in both inventories; refresh scope before release")
    return sorted(rows, key=lambda r: r["drive_file_id"]), objects, dict(excluded), totals


def _client(service, container, digest, manifest=False):
    if not azure_sync.DIGEST.fullmatch(digest):
        raise ValueError("Invalid SHA-256")
    name = "manifests/" + digest + ".json" if manifest else "objects/" + digest
    return service.get_blob_client(container, PREFIX + name)


def _properties(client, digest, size):
    props = client.get_blob_properties()
    if (props.metadata or {}).get("owner") != OWNER or props.metadata.get("sha256") != digest or props.size != size:
        raise ValueError("Remote object metadata differs from the reviewed archive")
    return props


def _download(client, digest, size):
    from azure.core import MatchConditions

    props = _properties(client, digest, size)
    payload = client.download_blob(etag=props.etag, match_condition=MatchConditions.IfNotModified).readall()
    if len(payload) != size or azure_sync.sha(payload) != digest:
        raise ValueError("Financial archive checksum mismatch")
    return payload, str(props.etag)


def _upload(client, payload, digest):
    from azure.core.exceptions import ResourceExistsError

    if azure_sync.sha(payload) != digest:
        raise ValueError("Local content changed after planning")
    try:
        client.upload_blob(payload, overwrite=False, metadata={"owner": OWNER, "sha256": digest})
    except ResourceExistsError:
        _properties(client, digest, len(payload))


def transfer(data, service=None, *, approved_snapshot=None, max_bytes=0, max_files=0, save_plan=False):
    if approved_snapshot is None:
        return _transfer(data, service, None, max_bytes, max_files, save_plan)
    with writer_lock(Path(data) / "raw/pipeline/financial_azure/transfer.lock"):
        return _transfer(data, service, approved_snapshot, max_bytes, max_files, False)


def _transfer(data, service, approved_snapshot, max_bytes, max_files, save_plan):
    rows, objects, excluded, totals = inventory(data)
    payload = _json({"schema_version": 1, "owner": OWNER, "files": rows})
    snapshot = azure_sync.sha(payload) if rows else None
    entries = {(r["container"], r["sha256"]): r["size"] for r in rows}
    if snapshot:
        entries["metadata", snapshot] = len(payload)
    state = Path(data) / "raw/pipeline/financial_azure"
    journal = state / "verified.json"
    verified = json.loads(journal.read_bytes()) if journal.is_file() else {}
    missing, verify = {}, {}
    for (container, digest), size in entries.items():
        if service is not None:
            client = _client(service, container, digest, container == "metadata")
            if client.exists():
                props = _properties(client, digest, size)
                if verified.get(container+"/"+digest) != str(props.etag):
                    verify[container, digest] = size
                continue
        missing[container, digest] = size
        verify[container, digest] = size
    count, size = len(missing), sum(missing.values())
    result = dict(operation="plan", snapshot=snapshot, eligible_files=len(rows), unique_objects=len(objects),
                  deduplicated_files=len(rows)-len(objects), already_present=len(entries)-count if service else None,
                  remote_compared=service is not None and bool(entries), delta_files=count, delta_bytes=size,
                  planned_verify_download_bytes=sum(verify.values()), stored_bytes=sum(entries.values()), excluded=excluded,
                  transfer_status="PLANNED" if rows else "NO_ELIGIBLE_OBJECTS",
                  verification_status="LOCAL_SHA256" if rows else "NO_ELIGIBLE_OBJECTS", **totals)
    complete = totals["scoped_inventories"] == len(drive_sync.APPROVED_ROOT_HASHES)
    result["inventory_complete"] = complete
    result["status"] = "PLANNED" if rows else "NO_CHANGE"
    if not complete:
        result["status"] = "PARTIAL" if totals["scoped_inventories"] else "BLOCKED"
        result["reason"] = "A completed local inventory is missing for one or more approved Drive folders."
    if save_plan:
        if rows:
            atomic_write(state / "plans" / (snapshot+".json"), payload)
        write_json(state / "latest-plan.json", result)
    if approved_snapshot is not None:
        if not snapshot or approved_snapshot != snapshot or service is None:
            raise ValueError("A matching reviewed snapshot and an Azure connection are required")
        azure_sync.enforce_limit(len(verify), size + sum(verify.values()), max_files, max_bytes)
        # The manifest is verified and published after all objects, including previously staged ones.
        for (container, digest), length in verify.items():
            client = _client(service, container, digest, container == "metadata")
            if container == "metadata":
                current = _receipts(Path(data))
                if any(not _right(_receipt(current, row["drive_file_id"], row["version"]), row["sha256"],
                                  row["version"]) for row in rows):
                    raise ValueError("A rights receipt changed during transfer")
            if (container, digest) in missing:
                content = payload if container == "metadata" else objects[container, digest].read_bytes()
                _upload(client, content, digest)
            _, etag = _download(client, digest, length)
            verified[container+"/"+digest] = etag
            write_json(journal, verified)
        result.update(operation="upload", status="UPDATED" if count else "NO_CHANGE", transfer_status="SYNCED", verification_status="SHA256_VERIFIED",
                      verified_files=len(verify), verified_bytes=sum(verify.values()))
        receipt = state / "receipts" / (snapshot+".json")
        if verify or not receipt.exists():
            write_json(receipt, {**result, "files": [
                {"drive_file_id": r["drive_file_id"], "version": r["version"], "sha256": r["sha256"],
                 "transfer_status": "STORED", "verification_status": "SHA256_VERIFIED"}
                for r in rows]})
    return result


def restore(data, service, snapshot, dest, max_files, max_bytes):
    """Recheck local rights receipts at restore time. Restore to a new private directory."""
    dest = Path(dest).absolute()
    if dest != dest.resolve() or dest.exists():
        raise ValueError("Restore requires a new path without directory links")
    manifest_client = _client(service, "metadata", snapshot, True)
    size = manifest_client.get_blob_properties().size
    azure_sync.enforce_limit(1, size, max_files, min(azure_sync.MAX_SNAPSHOT_BYTES, max_bytes))
    payload, _ = _download(manifest_client, snapshot, size)
    manifest = json.loads(payload)
    if manifest.get("owner") != OWNER or manifest.get("schema_version") != 1 or not manifest.get("files"):
        raise ValueError("Invalid financial archive")
    receipts = _receipts(Path(data))
    objects = {}
    for row in manifest["files"]:
        ident, version, digest = row["drive_file_id"], row["version"], row["sha256"]
        rec = _receipt(receipts, ident, version)
        container = "documents" if Path(row["filename"]).suffix.lower() == ".pdf" else "raw-data"
        if (not _right(rec, digest, version) or not drive_sync.approved_root(row["folder_id"])
                or row["source_url"] != rec["original_source_url"] or row["rights_url"] != rec["azure_rights_url"]
                or row["container"] != container or row["blob_path"] != PREFIX + "objects/" + digest
                or not azure_sync.DIGEST.fullmatch(digest) or type(row["size"]) != int or row["size"] <= 0):
            raise ValueError("Snapshot is outside current rights or archive scope")
        objects[container, digest] = row["size"]
    size += sum(objects.values())
    azure_sync.enforce_limit(len(objects)+1, size, max_files, max_bytes)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        target = Path(stage) / "archive"
        for (container, digest), length in objects.items():
            content, _ = _download(_client(service, container, digest), digest, length)
            atomic_write(target / container / "objects" / digest, content)
        atomic_write(target / "manifest.json", payload)
        if dest.exists():
            raise ValueError("Restore destination changed")
        os.rename(target, dest)
    return dict(operation="restore", snapshot=snapshot, verified_objects=len(objects), verified_bytes=size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("plan", "upload", "restore"))
    parser.add_argument("--data-dir", type=Path, default=azure_sync.ROOT/"data")
    parser.add_argument("--save-plan", action="store_true", help="Store the preview manifest and plan under private RAW")
    parser.add_argument("--remote", action="store_true", help="Compare the eligible delta against the private account")
    parser.add_argument("--snapshot", help="Reviewed financial archive SHA-256")
    parser.add_argument("--max-files", type=int, default=0)
    parser.add_argument("--max-bytes", type=int, default=0, help="Total bytes transferred including verification reads")
    parser.add_argument("--dest", type=Path)
    args = parser.parse_args()
    if args.operation in ("upload", "restore") and not args.snapshot:
        parser.error("--snapshot is required for transfer")
    if args.operation == "restore" and args.dest is None:
        parser.error("--dest is required for restore")
    service = azure_sync.connect() if args.remote or args.operation != "plan" else None
    try:
        if args.operation == "restore":
            result = restore(args.data_dir, service, args.snapshot, args.dest, args.max_files, args.max_bytes)
        else:
            result = transfer(args.data_dir, service, approved_snapshot=args.snapshot if args.operation == "upload" else None,
                              max_files=args.max_files, max_bytes=args.max_bytes, save_plan=args.save_plan)
        print(json.dumps(result, indent=2))
    finally:
        if service is not None:
            service.close()


if __name__ == "__main__":
    main()
