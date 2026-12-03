"""Import the structured catalogs of a verified economic release from private Blob Storage."""
import argparse
import csv
import io
import json
from pathlib import Path

from src.data_collection import azure_sync as blob
from scripts.team_finance_coverage import db_login

METADATA = ("indicator_inventory.csv", "document_catalog.csv", "series_freshness.csv", "update_replay.csv",
            "wdi_vintages.csv", "source_review.json", "report_sources.json", "wdi_series.json", "p0_source_audit.json")
PATHS = {"data/metadata/" + name for name in METADATA} | {
    "data/processed/macro_coverage.csv", "data/processed/report_extracted_facts.csv"}
HISTORY = "data/metadata/historical_coverage.csv"


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def parse_records(suffix, payload):
    if suffix == "csv":
        reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
        fields = reader.fieldnames
        if not fields or any(not field for field in fields) or len(fields) != len(set(fields)):
            raise ValueError("Invalid catalog columns")
        rows = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("Invalid catalog row width")
            rows.append(("records", row[fields[0]], row))
        layout = {"columns": fields}
    else:
        obj = json.loads(payload)
        if not isinstance(obj, dict):
            raise ValueError("Expected a registry with named sections")
        rows, layout = [], {}
        for section, value in obj.items():
            if isinstance(value, list):
                layout[section] = "list"
                rows.extend((section, str(i), item) for i, item in enumerate(value))
            elif isinstance(value, dict):
                layout[section] = "object"
                rows.extend((section, k, v) for k, v in value.items())
            else:
                layout[section] = "scalar"
                rows.append((section, section, value))
    if not rows:
        raise ValueError("Empty catalog")
    return layout, rows


def release(storage, history_sha):
    receipt = json.loads((blob.ROOT / "data/metadata/azure_publication.json").read_bytes())
    snapshot = receipt["snapshot_sha256"]
    resolved = blob.PREFIX + "snapshots/" + snapshot + ".json"
    if receipt["manifest_blob"] != resolved or not blob.DIGEST.fullmatch(history_sha):
        raise ValueError("Invalid release reference")
    manifest = json.loads(blob.verified_read(storage.get_blob_client("metadata", resolved), snapshot,
                                             blob.MAX_SNAPSHOT_BYTES))
    files = {}
    for f in manifest["files"]:
        path = f["path"]
        if path in PATHS:
            if path in files or f["container"] != path.split("/")[1]:
                raise ValueError("Repeated or misplaced artifact")
            files[path] = {"container": f["container"], "sha256": f["sha256"], "bytes": f["size"]}
    if set(files) != PATHS:
        raise ValueError("The serving release lacks required catalogs")
    local = blob.ROOT / HISTORY
    if blob.file_hash(local) != history_sha:
        raise ValueError("Historical calendar differs from the reviewed edition")
    files[HISTORY] = {"container":"metadata", "sha256":history_sha, "bytes":local.stat().st_size}
    if any(not blob.DIGEST.fullmatch(f["sha256"]) or not 0 < f["bytes"] <= 2_000_000 for f in files.values()):
        raise ValueError("Catalog size or digest outside contract")
    return {"schema_version":1, "economic_snapshot":snapshot, "files":files}


def sync(db, storage, manifest, verify=False):
    from psycopg.types.json import Jsonb
    edition = blob.sha(encode(manifest))
    counts, inserted, reads = {}, 0, 0
    with db.transaction():
        db.execute("SET LOCAL ROLE bizmath_ingest")
        db.execute("SET LOCAL search_path=bizmath_metadata,pg_catalog")
        db.execute("SET LOCAL statement_timeout='25s'")
        db.execute("SET LOCAL lock_timeout='5s'")
        db.execute("SELECT pg_advisory_xact_lock(1642683541)")
        for path, spec in sorted(manifest["files"].items()):
            sha = spec["sha256"]
            key = (sha,)
            saved = db.execute("SELECT layout,row_count FROM catalog_blob WHERE source_sha256=%s", key).fetchone()
            if not saved or verify:
                client = storage.get_blob_client(spec["container"], blob.PREFIX + "objects/" + sha)
                raw = blob.verified_read(client, sha, spec["bytes"])
                if len(raw) != spec["bytes"]:
                    raise ValueError("Published size differs")
                reads += 1
                fmt = path.rsplit(".", 1)[1]
                layout, rows = parse_records(fmt, raw)
                if not saved:
                    db.execute("INSERT INTO catalog_blob VALUES(%s,%s,%s,%s)", (sha,fmt,Jsonb(layout),len(rows)))
                    with db.cursor().copy("COPY catalog_record(source_sha256,ordinal,section,item_key,payload) FROM STDIN") as cp:
                        for i, (section, item_key, payload) in enumerate(rows):
                            cp.write_row((sha, i, section, item_key, Jsonb(payload)))
                    inserted += len(rows)
                elif saved != (layout, len(rows)):
                    raise ValueError("Catalog layout changed")
                restored = db.execute("SELECT section,item_key,payload FROM catalog_record WHERE source_sha256=%s ORDER BY ordinal", key).fetchall()
                if encode(restored) != encode(rows):
                    raise ValueError("Relational catalog differs from the approved Blob")
            counts[path] = saved[1] if saved else len(rows)
        added_edition = db.execute("INSERT INTO catalog_edition(edition_sha256,manifest) VALUES (%s,%s) "
                                   "ON CONFLICT DO NOTHING RETURNING edition_sha256", (edition, Jsonb(manifest))).fetchone()
        if db.execute("SELECT manifest FROM catalog_edition WHERE edition_sha256=%s",(edition,)).fetchone()[0] != manifest:
            raise ValueError("Edition mismatch")
    return {"edition_sha256":edition, "rows_by_path":counts, "inserted":inserted, "new_edition":bool(added_edition), "source_blobs_read":reads}


STATE = "raw/pipeline/postgres_catalog/verified.json"


def synchronize(history_sha, *, verify=False, enrolled_data=None, scheduled=False):
    from src.data_collection.macro_http import write_json
    # Only release artifacts in the deployed checkout can trigger a new edition.
    key = {"schema_version": 1, "history_sha256": history_sha, "snapshot_sha256":
           json.loads((blob.ROOT / "data/metadata/azure_publication.json").read_bytes())["snapshot_sha256"]}
    state = enrolled_data / STATE if enrolled_data else None
    if scheduled and (not state or not state.is_file()):
        return {"status": "NOT_DUE"}
    if scheduled:
        previous = json.loads(state.read_bytes())
        if previous.get("inputs") == key and blob.DIGEST.fullmatch(previous.get("edition_sha256", "")):
            return {"status": "NO_CHANGE", "inserted": 0, "source_blobs_read": 0}
    with blob.connect(("metadata", "processed")) as storage, db_login("WRITE") as db:
        result = sync(db, storage, release(storage,history_sha), verify)
    if state:
        write_json(state, {"inputs": key, "edition_sha256": result["edition_sha256"]})
    return {"status": "UPDATED" if result["new_edition"] else "NO_CHANGE", **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "sync"))
    parser.add_argument("--history-sha256")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--enroll-dir", type=Path, help="Persist the verified edition for the existing scheduler")
    args = parser.parse_args()
    if args.action == "install":
        with db_login("ADMIN") as db:
            db.execute("SET LOCAL lock_timeout='3s'")
            db.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
    else:
        if not args.history_sha256:
            parser.error("Use the verified historical coverage digest from the inventory")
        print(json.dumps(synchronize(args.history_sha256, verify=args.verify, enrolled_data=args.enroll_dir)))


if __name__ == "__main__":
    main()
