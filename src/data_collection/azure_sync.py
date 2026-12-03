"""Sync rights-cleared macro assets to the existing private Azure containers."""

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .macro_collector import indicator_catalog, read_observations
from . import replay_updates, sustainability, verify_production


ACCOUNT = "https://bizmathstorage2026.blob.core.windows.net"
PREFIX = "macro-industry/"
OWNER = "bizmath-macro-industry"
CONTAINERS = ("raw-data", "documents", "processed", "metadata")
REGISTRIES = {
    "wdi_series.json", "source_review.json", "data_dictionary.md", "document_catalog.csv",
    "report_sources.json", "indicator_inventory.csv", "indicator_inventory.xlsx",
}
EXTRACTED = "report_extracted_facts.csv"
PROCESSED = {"macro_observations.csv", "macro_coverage.csv", EXTRACTED}
VIEWS = {"mvp_observations.csv", "supporting_observations.csv"}
AUDITS = {"series_freshness.csv", "wdi_vintages.csv", "update_replay.csv", "p0_source_audit.json"}
DIGEST = re.compile(r"[a-f0-9]{64}")
ROOT = Path(__file__).resolve().parents[2]
MAX_SNAPSHOT_BYTES = 2_000_000


def connect(containers=CONTAINERS):
    from azure.identity import AzureCliCredential, ManagedIdentityCredential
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
    identity = os.getenv("BIZMATH_AZURE_AUTH", "cli")
    if identity == "cli":
        credential = AzureCliCredential(process_timeout=30)
    elif identity == "managed-identity":
        credential = ManagedIdentityCredential(client_id=os.getenv("AZURE_CLIENT_ID") or None)
    else:
        raise ValueError("Choose cli or managed-identity for BIZMATH_AZURE_AUTH")
    if not set(containers) <= set(CONTAINERS):
        raise ValueError("Container outside the authorized account scope")
    service = BlobServiceClient(endpoint, credential=credential,
                                connection_timeout=15, read_timeout=40, retry_total=2)
    for container in containers:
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
    return (spec.get("rights_status") == "commercial_with_attribution"
            and spec.get("permissions", {}).get("cloud_storage") is True)


def cleared_fx_window(url, endpoints):
    """Only paired, public SDMX quotes for a genuine date interval."""
    for endpoint in endpoints:
        if not url.startswith(endpoint):
            continue
        dates = re.fullmatch(r"&startPeriod=(\d{4}-\d{2}-\d{2})&endPeriod=(\d{4}-\d{2}-\d{2})",
                             url[len(endpoint):])
        if dates:
            try:
                return date.fromisoformat(dates[1]) <= date.fromisoformat(dates[2])
            except ValueError:
                return False
    return False


def route(relative):
    """Return the only permitted container for a logical path, including on restore."""
    parts = relative.split("/")
    if len(parts) == 3 and parts[:2] == ["data", "metadata"] and parts[2] in REGISTRIES | AUDITS:
        return "metadata"
    if len(parts) == 3 and parts[:2] == ["data", "processed"] and parts[2] in PROCESSED | VIEWS:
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
    return set(cleared_document_editions(rows, excluded).values())


def cleared_document_editions(rows, excluded):
    """Return permission for each specific catalog edition and original."""
    latest = {}
    for row in rows:
        doc = row["document_id"]
        if doc not in latest or int(row["version"]) > int(latest[doc]["version"]):
            latest[doc] = row
    wb_policy = json.loads((ROOT / "data/metadata/report_sources.json").read_text("utf8"))["world_bank_okr"]
    licenses = {url.rstrip("/") for url in wb_policy["licenses"].values()}

    def permitted(row):
        if row.get("rights_status") == "commercial_nso_open_data":
            from .nso_yearbook import cleared_document
            return cleared_document(row)
        return (row["rights_status"] == "commercial_cc_by" and row.get("publisher") == "World Bank"
                and row.get("rights_url", "").replace("http://", "https://", 1).rstrip("/") in licenses
                and row.get("rights_evidence", "").startswith(wb_policy["api"] + "/core/items/")
                and bool(row.get("attribution")))

    cleared = {}
    for row in rows:
        if not permitted(latest[row["document_id"]]) or row["download_status"] != "archived" or not permitted(row):
            excluded["metadata_only_or_unapproved_document"] += 1
            continue
        digest = row["sha256"]
        relative = f"data/raw/reports/objects/{digest}.pdf"
        if row["storage_reference"] != relative or route(relative) != "documents":
            raise ValueError("Unexpected document archive reference")
        cleared[(row["document_id"], row["version"])] = digest
    return cleared


def check_extracted(path, catalog_path, approved_docs, *, match_local_version=True):
    with catalog_path.open(encoding="utf-8", newline="") as stream:
        verified = {(r["document_id"], r["version"] if match_local_version else "",
                     r["sha256"], r["source_url"], r["rights_url"]): r
                    for r in csv.DictReader(stream) if r["sha256"] in approved_docs
                    and r["extraction_status"] == "selected_facts_verified"}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["document_id"], row["document_version"] if match_local_version else "",
                   row["sha256"], row["source_url"], row["rights_url"])
            methods = ({"native_pdf_text", "native_pdf_table"} if verified.get(key, {}).get("rights_status")
                       == "commercial_nso_open_data" else {"native_pdf_text"})
            if (key not in verified or int(row["page"]) < 1 or row.get("extraction_method") not in methods
                    or row.get("validation_status") != "validated"
                    or not all(row.get(k) for k in ("retrieved_at", "evidence", "parser_version"))):
                raise ValueError("Extracted observation lacks a verified source version")


class FrozenResponses:
    """Network-free reader, restricted to the immutable responses named by an audit."""

    def __init__(self, root, allowed):
        self.root, self.allowed = root, allowed
        self.requests = json.loads((root / "requests.json").read_text("utf8"))
        self.index = {}

    def get(self, url):
        entry = self.requests.get(url, {})
        matches = {v["sha256"] for v in [entry, *entry.get("history", [])] if v.get("sha256") in self.allowed}
        if len(matches) != 1:
            raise ValueError("Audit URL lacks an unambiguous archived response")
        digest = matches.pop()
        if not DIGEST.fullmatch(digest):
            raise ValueError("Invalid audit digest")
        path = self.root / "objects" / digest
        payload = path.read_bytes()
        if path.resolve() != path or sha(payload) != digest:
            raise ValueError("Audit response checksum mismatch")
        self.index[url] = {"sha256": digest}
        return payload


def audit_csv(path, fields):
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != tuple(fields):
            raise ValueError(f"Unexpected schema for {path.name}")
        rows = list(reader)
    if not rows or any(None in row or None in row.values() for row in rows):
        raise ValueError(f"Incomplete {path.name}")
    return rows


def check_audit_outputs(data, catalog, restoring):
    meta, processed = data / "metadata", data / "processed"
    audit = meta / "p0_source_audit.json"
    if audit.exists():
        approval = json.loads((ROOT / "data/metadata/source_review.json").read_text("utf8"))["azure_audit_outputs"]
        if sha(audit.read_bytes().replace(b"\r\n", b"\n")) not in approval["p0_audit_approved_sha256_lf"]:
            raise ValueError("Unreviewed P0 audit content for private cloud storage")

    vintages = meta / "wdi_vintages.csv"
    if vintages.exists():
        rows = audit_csv(vintages, ("code", "edition", "latest_reference_period", "as_of", "source_url", "raw_sha256"))
        codes = {r["code"] for r in rows}
        if any(not cloud_allowed(catalog.get(c, {})) or catalog[c]["source"] != "WDI" for c in codes):
            raise ValueError("Uncleared source in WDI edition metadata")
        versions = sorted({r["edition"] for r in rows})
        ids = sorted(catalog[c]["series_id"] for c in codes)
        signatures = {(r["source_url"], r["raw_sha256"], r["as_of"]) for r in rows}
        keys = {(r["code"], r["edition"]) for r in rows}
        if (len(signatures) != 1 or len(keys) != len(rows) or len(keys) != len(codes)*len(versions)
                or any(not re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])", v) for v in versions)):
            raise ValueError("Incomplete WDI vintage provenance grid")
        url, digest, reviewed = signatures.pop()
        end = date.fromisoformat(reviewed)
        years = range(int(versions[0][:4]) - 5, int(versions[-1][:4]) + 1)
        expected_url = ("https://api.worldbank.org/v2/sources/57/country/VNM/series/" + ";".join(ids)
                        + "/time/" + ";".join(f"YR{y}" for y in years) + "/version/" + ";".join(versions)
                        + "?format=json&per_page=1000")
        valid_periods = {"", *map(str, years)}
        if (url != expected_url or not DIGEST.fullmatch(digest) or versions[-1] > end.strftime("%Y%m")
                or any(r["latest_reference_period"] not in valid_periods for r in rows)):
            raise ValueError("Invalid WDI edition evidence or scope")
        if not restoring:
            archive = FrozenResponses(data / "raw/wdi-vintages", {digest})
            observed, _, _ = replay_updates.vintage_periods(archive, versions)
            if any(observed[catalog[r["code"]]["series_id"]][r["edition"]] != r["latest_reference_period"] for r in rows):
                raise ValueError("WDI vintage period differs from original")

    replay = meta / "update_replay.csv"
    if replay.exists():
        approval = json.loads((ROOT / "data/metadata/source_review.json").read_bytes())["azure_audit_outputs"]
        frozen = sha(replay.read_bytes().replace(b"\r\n", b"\n")) in approval.get("frozen_replay_approved_sha256_lf", [])
        rows = audit_csv(replay, ("code", "baseline_end_year", "holdout_start_year", "holdout_end_year",
                                  "parser_version", "baseline_count", "baseline_latest", "holdout_count",
                                  "holdout_latest", "result", "raw_sha256", "error"))
        windows = {(int(r["holdout_start_year"]), int(r["holdout_end_year"])) for r in rows}
        if len(windows) != 1 or len({r["code"] for r in rows}) != len(rows):
            raise ValueError("Inconsistent replay window or duplicate series")
        start, end = windows.pop()
        periods = defaultdict(set)
        for obs in read_observations(data):
            periods[obs["code"]].add(obs["period"])
        for r in rows:
            spec = catalog.get(r["code"], {})
            hashes = r["raw_sha256"].split()
            if (not cloud_allowed(spec) or r["error"] or not hashes or not all(DIGEST.fullmatch(h) for h in hashes)
                    or len(set(hashes)) != len(hashes) or not 2016 <= start <= end
                    or int(r["baseline_end_year"]) != start - 1 or not re.fullmatch(r"[\w.:-]+", r["parser_version"])
                    or r["result"] != ("NEW_PERIODS_VERIFIED" if int(r["holdout_count"]) else "NO_NEW_DATA")):
                raise ValueError("Replay metadata lacks approved, successful provenance")
            for label, first, last in (("baseline", max(2015, start-4), start-1), ("holdout", start, end)):
                count, latest = int(r[label + "_count"]), r[label + "_latest"]
                available = {p for p in periods[r["code"]] if first <= int(p[:4]) <= last}
                if frozen:
                    available = {p for p in available if p <= latest}
                if (count, latest) != (len(available), max(available, default="")):
                    raise ValueError("Replay period or count differs from the published window")
        if not restoring:
            archive = FrozenResponses(data / "raw/update-replay", {h for r in rows for h in r["raw_sha256"].split()})
            checked = replay_updates.replay(data, start, end, archive=archive, save=False, frozen_horizon=frozen)
            if rows != [{k: str(v) for k, v in r.items()} for r in checked]:
                raise ValueError("Replay differs from archived API responses or current observations")

    freshness = meta / "series_freshness.csv"
    if freshness.exists() or any((processed / name).exists() for name in VIEWS):
        rows = audit_csv(freshness, sustainability.MONITOR_FIELDS)
        runtime = sustainability.published_runtime(rows)
        for name in VIEWS:
            with (processed / name).open(encoding="utf8", newline="") as stream:
                if tuple(next(csv.reader(stream), ())) != sustainability.OUTPUT_FIELDS:
                    raise ValueError("Unexpected schema for publication partition")
        sustainability.verify_partition(data, runtime=runtime if restoring else None, verify_telemetry=True)
        verify_production.check(data, verify_queue=False)


def candidates(root, catalog=None, *, restoring=False):
    root = Path(root).resolve()
    catalog = indicator_catalog() if catalog is None else catalog
    data = root / "data"
    entries, excluded = [], Counter()
    for folder in (data / "raw/sbv_exports/research", data / "raw/sbv_pdf_research"):
        files = sum(1 for p in folder.rglob("objects/*") if p.is_file())
        if files:
            excluded["sbv_research_originals"] += files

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

    # Retired files, including the earlier manual ledgers, cannot enter a snapshot.
    for file in (data / "legacy").glob("**/*"):
        if file.is_file():
            excluded["legacy_file"] += 1
    for file in (data / "raw/reports/converted").glob("*/*.json"):
        excluded["local_only_conversion"] += 1
    for name in sorted(REGISTRIES):
        # New snapshots carry the canonical inventory CSV. Older snapshots must
        # still restore their Excel review copy and validate its manifest entry.
        if (name == "indicator_inventory.xlsx" and not restoring
                and (data / "metadata/indicator_inventory.csv").is_file()
                and (data / "metadata" / name).is_file()):
            excluded["regenerable_excel_review"] += 1
            continue
        add(data / "metadata" / name)
    observations = data / "processed/macro_observations.csv"
    observation_hashes = set()
    if observations.exists():
        checked = file_hash(observations)
        for row in read_observations(data):
            spec = catalog.get(row["code"], {})
            if (not cloud_allowed(spec) or spec.get("source") != row["source"]
                    or spec.get("series_id") != row["series_id"] or row["validation_status"] != "validated"):
                raise ValueError(f"Uncleared observation: {row['code']}")
            if (not row.get("retrieved_at") or not row.get("field_reference") or not row.get("parser_version")
                    or row.get("extraction_method") not in {"api_json", "api_growth", "api_cross_rate"}
                    or not row["raw_sha256"].split()):
                raise ValueError(f"Missing machine provenance: {row['code']}")
            observation_hashes.update(row["raw_sha256"].split())
        add(observations, checked)
    for name in ("macro_coverage.csv",):
        path = data / "processed" / name
        if path.is_file():
            checked = file_hash(path)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for row in csv.DictReader(stream):
                    code = row.get("code", "")
                    spec = catalog.get(code, {})
                    if not cloud_allowed(spec):
                        raise ValueError(f"Uncleared derived series in {name}: {code!r}")
            add(path, checked)

    # Scope raw objects to the cleared API series, including the exact two FX legs.
    allowed = {(urlsplit(s["endpoint"]).path, parse_qs(urlsplit(s["endpoint"]).query).get("source", [""])[0])
               for s in catalog.values() if cloud_allowed(s) and s.get("permissions", {}).get("store_api_responses") is True
               and urlsplit(s.get("endpoint", "")).netloc == "api.worldbank.org"}
    fx_endpoints = {s["endpoint"] for s in catalog.values() if cloud_allowed(s)
                    and s.get("permissions", {}).get("store_api_responses") is True
                    and s.get("extraction_method") == "api_cross_rate"}
    index = data / "raw/macro/requests.json"
    selected = set()
    if index.is_file():
        checked = file_hash(index)
        clean_index = True
        for url, info in json.loads(index.read_text(encoding="utf-8")).items():
            u = urlsplit(url)
            query = parse_qs(u.query, keep_blank_values=True)
            world_bank = (u.scheme == "https" and u.netloc == "api.worldbank.org"
                          and (u.path, query.get("source", [""])[0]) in allowed
                          and not set(query) - {"source", "date", "format", "per_page", "page"})
            norges_bank = cleared_fx_window(url, fx_endpoints)
            if not world_bank and not norges_bank:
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
    if not observation_hashes.issubset(selected):
        raise ValueError("Some published observations lack a rights-cleared local raw response")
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
    outputs = [data / "metadata" / name for name in AUDITS] + [data / "processed" / name for name in VIEWS]
    checked = {p: file_hash(p) for p in outputs if p.is_file()}
    if any(p.name in VIEWS for p in checked) and "data/raw/macro/requests.json" not in {e["path"] for e in entries}:
        raise ValueError("Publication snapshot requires its rights-cleared API provenance index")
    check_audit_outputs(data, catalog, restoring)
    for path, digest in checked.items():
        add(path, digest)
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
    verified_outputs = any(Path(e["path"]).name in AUDITS | VIEWS for e in entries)
    return json.dumps({"owner": OWNER, "version": 3 if verified_outputs else 2, "files": entries},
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


def upload(root, service, apply, max_files, max_bytes, *, expected_snapshot=None):
    entries, excluded = candidates(root)
    pending = plan_upload(service, entries)
    manifest = snapshot_bytes(entries)
    if len(manifest) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot exceeds the restoration manifest limit")
    digest = sha(manifest)
    if expected_snapshot is not None and digest != expected_snapshot:
        raise ValueError("Candidate manifest differs from the reviewed snapshot")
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
               "pending_bytes_by_container": {k: sum(e["size"] for e in pending if e["container"] == k)
                                              for k in sorted({e["container"] for e in pending})},
               "pending_objects": len(pending), "pending_bytes": planned_bytes,
               "snapshot_bytes": len(manifest), "snapshot_pending": snapshot_pending,
               "snapshot": digest, "excluded": dict(excluded),
               "transfer_files_including_snapshot": transfer_files, "max_files": max_files,
               "transfer_bytes_including_snapshot": transfer_bytes, "max_bytes": max_bytes,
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
    if snapshot.get("owner") != OWNER or snapshot.get("version") not in {2, 3}:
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
        if snapshot["version"] == 2 and path.name in AUDITS | VIEWS:
            raise ValueError("Supplementary outputs require a validated v3 snapshot")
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
        # Validate the entire snapshot in isolation before linking anything to dest.
        # Files already present or reused must pass the same current rights checks.
        dest.parent.mkdir(parents=True, exist_ok=True)
        # PDF conversion may create an application cache under stage/data/raw.
        # Keep its root independent of the live tree and destination.
        with tempfile.TemporaryDirectory(dir=dest if dest.is_dir() else dest.parent) as temporary:
            stage = Path(temporary)
            local_by_path = {p: local for p, _, local in pending}
            for entry in snapshot["files"]:
                path = dest / entry["path"]
                tmp = stage / entry["path"]
                tmp.parent.mkdir(parents=True, exist_ok=True)
                local = local_by_path.get(path, path)
                if local is None:
                    client = service.get_blob_client(entry["container"], PREFIX + "objects/" + entry["sha256"])
                    tmp.write_bytes(verified_read(client, entry["sha256"], entry["size"]))
                else:
                    shutil.copyfile(local, tmp)
                if tmp.stat().st_size != entry["size"] or file_hash(tmp) != entry["sha256"]:
                    raise ValueError("Staged payload differs from snapshot")
                if path.name == EXTRACTED:
                    # Local version counters can differ between independent backfills.
                    # v3 also verifies the exact version against the snapshot's catalog.
                    check_extracted(tmp, ROOT / "data/metadata/document_catalog.csv", approved_docs,
                                    match_local_version=snapshot["version"] == 2)
            if snapshot["version"] == 3:
                checked, _ = candidates(stage, restoring=True)
                if checked != sorted(snapshot["files"], key=lambda e: e["path"]):
                    raise ValueError("Snapshot contains outdated rights or an incomplete publication")
            for path, entry, _ in pending:
                if path.resolve() != path:
                    raise ValueError("Destination changed during restore")
                path.parent.mkdir(parents=True, exist_ok=True)
                verified = stage / entry["path"]
                if os.name == "nt":
                    # On Windows rename is atomic and refuses to replace an existing file.
                    # The staging directory lives on the destination volume.
                    os.rename(verified, path)
                else:
                    os.link(verified, path)  # POSIX rename would replace an existing file.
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
