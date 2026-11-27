"""Sync rights-cleared macro assets to the existing private Azure containers."""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .macro_collector import indicator_catalog, read_observations


ACCOUNT = "https://bizmathstorage2026.blob.core.windows.net"
PREFIX = "macro-industry/"
OWNER = "bizmath-macro-industry"
CONTAINERS = ("raw-data", "documents", "processed", "metadata")
REGISTRIES = {
    "wdi_series.json", "nso_series.json", "nso_reviewed_facts.csv", "sbv_assets.json",
    "official_sources.json", "data_dictionary.md", "document_catalog.csv", "nso_releases.json",
    "banking_releases.json", "report_sources.json", "report_extraction.json",
}
EXTRACTED = "report_extracted_facts.csv"
PROCESSED = {"macro_observations.csv", "macro_coverage.csv", "policy_rate_intervals.csv", EXTRACTED}
APPROVED = {"commercial_with_attribution", "permitted_manual_facts"}
DIGEST = re.compile(r"[a-f0-9]{64}")
ROOT = Path(__file__).resolve().parents[2]
MAX_SNAPSHOT_BYTES = 2_000_000


def connect():
    from azure.identity import AzureCliCredential
    from azure.storage.blob import BlobServiceClient

    endpoint = os.environ.get("BIZMATH_AZURE_ACCOUNT_URL", ACCOUNT).rstrip("/")
    if endpoint != ACCOUNT:
        raise ValueError("Account outside the authorized resource")
    if os.name == "nt" and not shutil.which("az"):
        for directory in ("ProgramFiles", "ProgramFiles(x86)"):
            cli = Path(os.environ.get(directory, "")) / "Microsoft SDKs/Azure/CLI2/wbin"
            if (cli / "az.cmd").is_file():
                os.environ["PATH"] = str(cli) + os.pathsep + os.environ.get("PATH", "")
                break
    service = BlobServiceClient(endpoint, credential=AzureCliCredential(process_timeout=30),
                                connection_timeout=15, read_timeout=40, retry_total=2)
    for container in CONTAINERS:
        props = service.get_container_client(container).get_container_properties()
        if props.public_access:
            raise ValueError(f"Container must be private: {container}")
    return service


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def cloud_allowed(spec):
    if spec.get("rights_status") not in APPROVED:
        return False
    if spec.get("rights_status") == "commercial_with_attribution":
        return spec.get("permissions", {}).get("cloud_storage") is True
    return spec.get("cloud_reviewed_facts") is True


def route(relative):
    """Return the only permitted container for a logical path, including on restore."""
    parts = relative.split("/")
    if len(parts) == 3 and parts[:2] == ["data", "metadata"] and parts[2] in REGISTRIES:
        return "metadata"
    if len(parts) == 3 and parts[:2] == ["data", "processed"] and parts[2] in PROCESSED:
        return "processed"
    if relative == "data/raw/macro/requests.json":
        return "raw-data"
    if len(parts) == 5 and parts[:4] == ["data", "raw", "macro", "objects"] and DIGEST.fullmatch(parts[4]):
        return "raw-data"
    if (len(parts) == 5 and parts[:4] == ["data", "raw", "reports", "objects"]
            and re.fullmatch(r"[a-f0-9]{64}\.pdf", parts[4])):
        return "documents"
    raise ValueError(f"Path outside sync scope: {relative!r}")


def cleared_documents(catalog_path, excluded):
    if not catalog_path.is_file():
        return set()
    with catalog_path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    latest = {}
    for row in rows:
        doc = row["document_id"]
        if doc not in latest or int(row["version"]) > int(latest[doc]["version"]):
            latest[doc] = row
    cleared = set()
    for row in rows:
        if (latest[row["document_id"]]["rights_status"] != "commercial_cc_by"
                or row["download_status"] != "archived" or row["rights_status"] != "commercial_cc_by"):
            excluded["metadata_only_or_unapproved_document"] += 1
            continue
        digest = row["sha256"]
        relative = f"data/raw/reports/objects/{digest}.pdf"
        if row["storage_reference"] != relative or route(relative) != "documents":
            raise ValueError("Unexpected document archive reference")
        cleared.add(digest)
    return cleared


def check_extracted(path, catalog_path, approved_docs):
    with catalog_path.open(encoding="utf-8", newline="") as stream:
        verified = {(r["document_id"], r["version"], r["sha256"], r["source_url"], r["rights_url"])
                    for r in csv.DictReader(stream) if r["sha256"] in approved_docs
                    and r["extraction_status"] == "selected_facts_verified"}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            key = tuple(row[k] for k in ("document_id", "document_version", "sha256", "source_url", "rights_url"))
            if key not in verified or int(row["page"]) < 1:
                raise ValueError("Extracted observation lacks a verified source version")


def candidates(root, catalog=None):
    root = Path(root).resolve()
    catalog = indicator_catalog() if catalog is None else catalog
    data = root / "data"
    entries, excluded = [], Counter()

    def add(path, expected=None):
        if not path.is_file():
            return
        if path.resolve() != path:
            raise ValueError(f"Linked file outside configured inventory: {path.name}")
        relative = path.relative_to(root).as_posix()
        digest = file_hash(path)
        if expected is not None and digest != expected:
            raise ValueError(f"Catalog checksum mismatch: {relative}")
        entries.append(dict(path=relative, container=route(relative), sha256=digest,
                            size=path.stat().st_size))

    # These registries contain observations, not only bibliographic metadata.
    # Read permissions from the files actually being offered for upload.
    for name, keys in {"nso_series.json": ("source",), "nso_releases.json": ("source",),
                       "sbv_assets.json": ("series",), "banking_releases.json": ("rights",),
                       "official_sources.json": ("ledger", "interbank_snapshot")}.items():
        registry = data / "metadata" / name
        if registry.is_file():
            config = json.loads(registry.read_text(encoding="utf-8"))
            if not all(cloud_allowed(config[k]) for k in keys):
                raise ValueError(f"Cloud storage of reviewed facts is not cleared: {name}")
        elif name == "nso_series.json" and (data / "metadata/nso_reviewed_facts.csv").is_file():
            raise ValueError("Yearbook facts lack their rights registry")
    for name in sorted(REGISTRIES):
        add(data / "metadata" / name)
    observations = data / "processed/macro_observations.csv"
    if observations.exists():
        checked = file_hash(observations)
        for row in read_observations(data):
            spec = catalog.get(row["code"], {})
            if (not cloud_allowed(spec) or spec.get("source") != row["source"]
                    or spec.get("series_id") != row["series_id"] or row["validation_status"] != "validated"):
                raise ValueError(f"Uncleared observation: {row['code']}")
        add(observations, checked)
    for name in ("macro_coverage.csv", "policy_rate_intervals.csv"):
        path = data / "processed" / name
        if path.is_file():
            checked = file_hash(path)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    code = row.get("code", "")
                    spec = catalog.get(code, {})
                    if not cloud_allowed(spec):
                        raise ValueError(f"Uncleared derived series in {name}: {code!r}")
                    if name.startswith("policy") and spec.get("source") != "SBV decisions":
                        raise ValueError(f"Invalid policy rate provenance: {code!r}")
            add(path, checked)

    # Only API response objects from reviewed World Bank indicators and databases.
    allowed = {(urlsplit(s["endpoint"]).path, parse_qs(urlsplit(s["endpoint"]).query).get("source", [""])[0])
               for s in catalog.values() if cloud_allowed(s) and s.get("permissions", {}).get("store_api_responses") is True
               and urlsplit(s.get("endpoint", "")).netloc == "api.worldbank.org"}
    index = data / "raw/macro/requests.json"
    selected = set()
    if index.is_file():
        checked = file_hash(index)
        clean_index = True
        for url, info in json.loads(index.read_text(encoding="utf-8")).items():
            u = urlsplit(url)
            query = parse_qs(u.query, keep_blank_values=True)
            if (u.scheme != "https" or u.netloc != "api.worldbank.org"
                    or (u.path, query.get("source", [""])[0]) not in allowed
                    or set(query) - {"source", "date", "format", "per_page", "page"}):
                excluded["unreviewed_raw_url"] += 1
                clean_index = False
                continue
            for record in [info, *info.get("history", [])]:
                digest = record["sha256"]
                if not DIGEST.fullmatch(digest):
                    raise ValueError("Invalid raw object hash in requests index")
                selected.add(digest)
        if clean_index:
            add(index, checked)
    for digest in selected:
        if not (data / "raw/macro/objects" / digest).is_file():
            raise ValueError("Missing licensed raw object referenced by request index")
    for path in (data / "raw/macro/objects").glob("*"):
        if path.name in selected:
            add(path, path.name)
        elif path.is_file():
            excluded["unreviewed_raw_object"] += 1

    docs = data / "metadata/document_catalog.csv"
    approved_docs = cleared_documents(docs, excluded)
    extracted = data / "processed" / EXTRACTED
    if extracted.is_file():
        checked = file_hash(extracted)
        check_extracted(extracted, docs, approved_docs)
        add(extracted, checked)
    for digest in sorted(approved_docs):
        path = data / "raw/reports/objects" / (digest + ".pdf")
        if not path.is_file():
            raise ValueError("Missing archived document referenced by catalog")
        add(path, digest)
    for path in (data / "raw/reports/objects").glob("*.pdf"):
        if path.stem not in approved_docs:
            excluded["unreviewed_pdf_on_disk"] += 1
    return sorted(entries, key=lambda e: e["path"]), excluded


def info_matches(props, digest, size):
    return ((props.metadata or {}).get("owner") == OWNER
            and props.metadata.get("sha256") == digest and props.size == size)


def put(client, data, digest):
    from azure.core.exceptions import ResourceExistsError

    try:
        client.upload_blob(data, overwrite=False, metadata={"owner": OWNER, "sha256": digest})
        return True
    except ResourceExistsError:
        if not info_matches(client.get_blob_properties(), digest, len(data)):
            raise ValueError("Existing blob belongs to another writer or has conflicting content")
        return False


def verified_read(client, digest, limit):
    from azure.core import MatchConditions

    props = client.get_blob_properties()
    if props.size > limit or not info_matches(props, digest, props.size):
        raise ValueError("Unexpected remote object size, owner or digest")
    data = client.download_blob(etag=props.etag, match_condition=MatchConditions.IfNotModified).readall()
    if len(data) != props.size or sha(data) != digest:
        raise ValueError("Downloaded payload checksum mismatch")
    return data


def probe(service):
    payload = b"BIZMATH macro-industry storage round-trip check v1\n"
    digest = sha(payload)
    client = service.get_blob_client("metadata", f"{PREFIX}probe/{digest}.txt")
    created = put(client, payload, digest)
    received = verified_read(client, digest, len(payload))
    if received != payload:
        raise ValueError("Probe verification failed")
    return {"operation": "probe", "created": created, "container": "metadata",
            "blob": client.blob_name, "bytes": len(payload), "sha256": digest,
            "download_verified": True}


def snapshot_bytes(entries):
    return json.dumps({"owner": OWNER, "version": 1, "files": entries},
                      sort_keys=True, separators=(",", ":")).encode()


def plan_upload(service, entries):
    """At most one scoped listing per participating container for small inventories."""
    wanted = {(e["container"], e["sha256"]): e for e in entries}
    found = set()
    if service is not None:
        for container in sorted({k[0] for k in wanted}):
            client = service.get_container_client(container)
            for blob in client.list_blobs(name_starts_with=PREFIX + "objects/", include=["metadata"]):
                digest = blob.name.removeprefix(PREFIX + "objects/")
                key = (container, digest)
                if key in wanted:
                    if not info_matches(blob, digest, wanted[key]["size"]):
                        raise ValueError(f"Conflicting remote object in {container}: {digest}")
                    found.add(key)
    return [e for k, e in wanted.items() if k not in found]


def enforce_limit(count, size, max_files, max_bytes):
    if count > max_files or size > max_bytes or min(max_files, max_bytes) < 0:
        raise ValueError(f"Plan exceeds run limits: {count} files, {size} bytes")


def upload(root, service, apply, max_files, max_bytes):
    entries, excluded = candidates(root)
    pending = plan_upload(service, entries)
    manifest = snapshot_bytes(entries)
    if len(manifest) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot exceeds the restoration manifest limit")
    digest = sha(manifest)
    manifest_client = None
    snapshot_pending = True
    if service is not None:
        manifest_client = service.get_blob_client("metadata", PREFIX + "snapshots/" + digest + ".json")
        if manifest_client.exists():
            if not info_matches(manifest_client.get_blob_properties(), digest, len(manifest)):
                raise ValueError("Existing snapshot metadata conflicts with the proposed snapshot")
            snapshot_pending = False
    planned_bytes = sum(e["size"] for e in pending)
    transfer_files = len(pending) + int(snapshot_pending)
    transfer_bytes = planned_bytes + (len(manifest) if snapshot_pending else 0)
    summary = {"operation": "push" if apply else "plan", "remote_compared": service is not None,
               "eligible_files": len(entries), "eligible_bytes": sum(e["size"] for e in entries),
               "by_container": dict(Counter(e["container"] for e in entries)),
               "pending_objects": len(pending), "pending_bytes": planned_bytes,
               "snapshot_bytes": len(manifest), "snapshot_pending": snapshot_pending,
               "snapshot": digest, "excluded": dict(excluded),
               "within_limits": transfer_files <= max_files and transfer_bytes <= max_bytes}
    if apply:
        enforce_limit(transfer_files, transfer_bytes, max_files, max_bytes)
        for entry in pending:
            data = (Path(root) / entry["path"]).read_bytes()
            if len(data) != entry["size"] or sha(data) != entry["sha256"]:
                raise ValueError("Local file changed after planning, retry")
            client = service.get_blob_client(entry["container"], PREFIX + "objects/" + entry["sha256"])
            put(client, data, entry["sha256"])
        current, _ = candidates(root)
        if current != entries:
            raise ValueError("Local inventory changed during upload, retry before publishing the snapshot")
        # Publish a coherent, immutable restore point only after all objects exist.
        if snapshot_pending:
            put(manifest_client, manifest, digest)
    return summary


def restore(service, digest, dest, apply, max_files, max_bytes, reuse_dir=None):
    if not DIGEST.fullmatch(digest):
        raise ValueError("Expected snapshot SHA-256")
    client = service.get_blob_client("metadata", PREFIX + "snapshots/" + digest + ".json")
    data = verified_read(client, digest, MAX_SNAPSHOT_BYTES)
    snapshot = json.loads(data)
    if snapshot.get("owner") != OWNER or snapshot.get("version") != 1:
        raise ValueError("Unsupported snapshot")
    dest = Path(dest).resolve()
    reuse_dir = Path(reuse_dir).resolve() if reuse_dir else None
    pending, seen = [], set()
    approved_docs = cleared_documents(ROOT / "data/metadata/document_catalog.csv", Counter())
    for entry in snapshot["files"]:
        path = dest / entry["path"]
        if (route(entry["path"]) != entry["container"] or path.resolve() != path or path in seen
                or not DIGEST.fullmatch(entry["sha256"]) or type(entry["size"]) is not int or entry["size"] < 0):
            raise ValueError("Invalid snapshot record")
        seen.add(path)
        if entry["container"] == "documents" and (
                entry["sha256"] not in approved_docs or path.stem != entry["sha256"]):
            raise ValueError("Current document rights do not clear this snapshot PDF")
        if path.exists():
            if file_hash(path) != entry["sha256"]:
                raise ValueError(f"Destination has different content: {path.name}")
        else:
            local = reuse_dir / entry["path"] if reuse_dir else None
            if local and (local.resolve() != local or not local.is_file() or file_hash(local) != entry["sha256"]):
                local = None
            pending.append((path, entry, local))
    transfers = [entry for _, entry, local in pending if local is None]
    total = sum(entry["size"] for entry in transfers)
    if apply:
        enforce_limit(len(transfers), total, max_files, max_bytes)
        for path, entry, local in pending:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                tmp = Path(stream.name)
            try:
                if local is None:
                    client = service.get_blob_client(entry["container"], PREFIX + "objects/" + entry["sha256"])
                    tmp.write_bytes(verified_read(client, entry["sha256"], entry["size"]))
                else:
                    shutil.copyfile(local, tmp)
                    if file_hash(tmp) != entry["sha256"]:
                        raise ValueError("Reusable local payload changed, retry")
                if path.name == EXTRACTED:
                    check_extracted(tmp, ROOT / "data/metadata/document_catalog.csv", approved_docs)
                os.link(tmp, path)  # Publish exclusively; a concurrent restore cannot clobber a file.
            finally:
                tmp.unlink(missing_ok=True)
    return {"operation": "pull" if apply else "pull_plan", "snapshot": digest,
            "pending_files": len(transfers), "pending_bytes": total,
            "reuse_local_files": len(pending) - len(transfers)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("probe", "plan", "push", "pull"))
    parser.add_argument("--offline", action="store_true", help="Local upper bound, plan only")
    parser.add_argument("--cost-reviewed", action="store_true",
                        help="Confirm current student credit, limits and expected cost were verified")
    parser.add_argument("--apply", action="store_true", help="Download; pull defaults to dry-run")
    parser.add_argument("--snapshot", help="SHA-256 returned by push")
    parser.add_argument("--dest", type=Path, help="Separate local restore directory")
    parser.add_argument("--reuse-dir", type=Path, help="Reuse matching files from a previous local snapshot")
    parser.add_argument("--max-files", type=int, default=os.getenv("BIZMATH_AZURE_MAX_FILES", "500"))
    parser.add_argument("--max-bytes", type=int, default=os.getenv("BIZMATH_AZURE_MAX_BYTES", "67108864"))
    args = parser.parse_args()
    if args.offline and args.command != "plan":
        parser.error("--offline is available for plan")
    if (args.command == "push" or (args.command == "pull" and args.apply)) and not args.cost_reviewed:
        parser.error("Review the dry-run, remaining credit and transfer costs before --cost-reviewed")
    if args.command == "pull" and not (args.snapshot and args.dest):
        parser.error("pull requires --snapshot and --dest")
    service = None if args.offline else connect()
    try:
        if args.command == "probe":
            result = probe(service)
        elif args.command == "pull":
            result = restore(service, args.snapshot, args.dest, args.apply, args.max_files, args.max_bytes,
                             args.reuse_dir)
        else:
            result = upload(ROOT, service, args.command == "push", args.max_files, args.max_bytes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        if service is not None:
            service.close()


if __name__ == "__main__":
    main()
