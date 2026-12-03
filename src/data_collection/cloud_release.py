"""Promote an approved public bundle, backed by the private Blob release, to PostgreSQL."""
import csv
from collections import Counter
import json
import os
from pathlib import Path
import tempfile

from . import azure_sync as blob
from .cloud_jobs import verified_snapshot
from .macro_collector import indicator_catalog


def source_rights(data, entries):
    """Check provenance for each official API fixing and cited page against this snapshot."""
    catalog = indicator_catalog()
    document_path = data / "metadata/document_catalog.csv"
    cleared = blob.cleared_documents(document_path, Counter())
    with document_path.open(encoding="utf-8-sig", newline="") as stream:
        docs = {(r["document_id"], r["version"]): r for r in csv.DictReader(stream)}
    hashes = {e["sha256"] for e in entries.values() if e["container"] == "raw-data"}
    reports = {e["sha256"] for e in entries.values() if e["container"] == "documents"} & cleared
    count = 0
    for name in blob.VIEWS:
        with (data / "processed" / name).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["document_id"]:
                    doc = docs.get((row["document_id"], row["document_version"]), {})
                    if (row["sha256"] not in reports or not row["page"].isdigit()
                            or (row["sha256"], row["rights_url"], row["source_url"]) !=
                            (doc.get("sha256"), doc.get("rights_url"), doc.get("source_url"))):
                        raise ValueError("Official document rights or page evidence no longer match this release")
                else:
                    spec = catalog.get(row["code"], {})
                    refs = row["raw_sha256"].split()
                    if (not blob.cloud_allowed(spec) or not refs or not set(refs) <= hashes
                            or (row["source"], row["series_id"]) != (spec["source"], spec["series_id"])
                            or not all(spec["permissions"].get(k) is True for k in
                                       ("process", "commercial_display", "redistribute_published_values"))):
                        raise ValueError("Official API rights or raw references no longer match this release")
                count += 1
    return count


def copy_bundle(source, dest, entries, publication):
    from ..platform_data.etl import PUBLIC_FILES

    manifest = json.loads((source / "metadata/platform_release_manifest.json").read_bytes())
    if manifest.get("azure_macro_snapshot") != publication["snapshot_sha256"]:
        raise ValueError("Platform approval and Blob publication select different releases")
    # All non-team macro inputs must match the Blob manifest produced after source validation.
    for name in (*PUBLIC_FILES, "metadata/azure_publication.json", "metadata/platform_release_manifest.json"):
        file = source / name
        if file.resolve() != file or file.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Release input outside the permitted size or path")
        payload = file.read_bytes()
        entry = entries.get("data/" + name)
        if name in PUBLIC_FILES[:5] and (not entry or blob.sha(payload) != entry["sha256"]):
            raise ValueError("Public source input differs from the verified cloud snapshot")
        if name != "metadata/platform_release_manifest.json":
            approval = manifest["files"]["data/" + name]
            if name == "metadata/banks.json":
                payload = payload.replace(b"\r\n", b"\n")
            if blob.sha(payload) != approval["sha256"] or len(payload) != approval["bytes"]:
                raise ValueError("Input differs from the approved platform release")
        target = dest / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(payload)


def run(args):
    import psycopg
    from azure.core.exceptions import AzureError
    from psycopg.conninfo import conninfo_to_dict
    from ..platform_data.etl import sync
    from ..platform_data.postgres import checked_dsn
    from ..platform_data.postgres_sync import import_snapshot

    candidate, prior = args.candidate_release or "", args.expected_release or ""
    if not blob.DIGEST.fullmatch(candidate) or not blob.DIGEST.fullmatch(prior):
        return {"status": "BLOCKED", "reason": "Missing reviewed candidate or predecessor release SHA-256"}
    if args.apply and not args.cost_reviewed:
        return {"status": "BLOCKED", "reason": "Cloud release budget has not been approved"}
    if os.getenv("BIZMATH_FINANCE_RELEASE_SHA256"):
        return {"status": "BLOCKED", "reason": "Financial promotion requires its separate approved cloud handoff"}
    dsn = os.getenv("BIZMATH_POSTGRES_WRITE_DSN")
    if args.apply:
        if not dsn:
            return {"status": "BLOCKED", "reason": "Scoped PostgreSQL writer is unavailable"}
        params = conninfo_to_dict(checked_dsn(dsn))
        if (params.get("host"), params.get("dbname"), params.get("user")) != (
                "bizmath-postgres.postgres.database.azure.com", "bizmath", "bizmath_etl"):
            return {"status": "BLOCKED", "reason": "Expected the configured least-privilege Azure writer"}
    if args.offline or args.snapshot or args.dest or args.reuse_dir:
        raise ValueError("Cloud release requires live verification of its approved package")
    source = args.data_dir.resolve()
    publication = json.loads((source / "metadata/azure_publication.json").read_bytes())
    try:
        with blob.connect(("metadata", "processed")) as service:
            proof, entries = verified_snapshot(service, publication, args.max_bytes)
    except AzureError:
        return {"status": "BLOCKED", "reason": "Could not verify the Blob publication with the configured identity"}
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp) / "data"
        copy_bundle(source, stage, entries, publication)
        observations = source_rights(stage, entries)
        sqlite = Path(temp) / "candidate.sqlite3"
        built = sync(stage, sqlite)
        if built["release_id"] != candidate:
            raise ValueError("Rebuilt candidate differs from the approved release; publication held")
        if not args.apply:
            return {"status": "PREVIEW", "release_id": candidate, "snapshot": proof["snapshot"],
                    "observations": observations}
        try:
            # This macro-only workload must preserve a previously approved financial publication.
            # The importer rechecks the expected predecessor under the distributed transaction lock.
            with psycopg.connect(dsn) as db:
                db.execute("SET LOCAL ROLE bizmath_ingest")
                tip = db.execute("SELECT release_id,inputs_json FROM bizmath.releases ORDER BY seq DESC LIMIT 1").fetchone()
                if not tip or tip[1].get("finance_publication") != "disabled":
                    return {"status": "BLOCKED", "reason": "Financial handoff or initial central release required"}
                if tip[0] not in (prior, candidate):
                    raise ValueError("Current central release differs from the approved predecessor")
            result = import_snapshot(dsn, sqlite, stage, "cloud", prior)
        except psycopg.Error as error:
            return {"status": "BLOCKED", "reason": "PostgreSQL release unavailable", "sqlstate": error.sqlstate}
        return {**result, "snapshot": proof["snapshot"], "rights_checked_observations": observations}
