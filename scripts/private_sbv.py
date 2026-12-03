"""Publish versioned SBV research facts to the private, authenticated PostgreSQL audience."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
import io
import json
from pathlib import Path

from src.data_collection import azure_sync as azure
from src.data_collection.macro_http import write_json, writer_lock
from scripts.team_finance_coverage import db_login

POLICY = "owner-private-azure-20261204"
SOURCE = "raw/sbv_exports/research/observations.csv"
STATE = "raw/pipeline/private_sbv/verified.json"
FIELDS = ("code dataset_id category frequency period value unit dimension methodology currency bound field "
          "source_url effective_date published_at retrieved_at validation_status rights_status parser_version "
          "provenance inputs review_reasons").split()
KEY = ("code","period","currency","dimension","bound","methodology")


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def private_policy(asset="sbv_research"):
    record = json.loads((azure.ROOT / "data/metadata/private_cloud_authorization.json").read_bytes())
    if (record["policy_id"] != POLICY or record["evidence_type"] != "direct_project_owner_attestation"
            or not set((asset,) if isinstance(asset, str) else asset) <= set(record["assets"])
            or not {"private_cloud_storage", "private_cloud_processing", "backup"} <= set(record["purposes"])
            or record["account"] != "bizmathstorage2026" or record["database_server"] != "bizmath-postgres"
            or record["audience"] != "authenticated_authorized_bizmath_team"):
        raise PermissionError("Private research edition requires current owner authorization")
    return azure.sha(canonical(record))


def slices(content, data):
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != FIELDS:
        raise ValueError("Unrecognized SBV research schema")
    grouped, seen, sources = defaultdict(list), set(), {}
    for row in reader:
        key = tuple(row[k] for k in KEY)
        ds = row["dataset_id"]
        if (None in row or None in row.values() or key in seen or not row["code"] or
                ds not in {"1","404","403","382","354","353","363","23"} or
                not Decimal(row["value"]).is_finite() or not row["period"][:4].isdigit()):
            raise ValueError("Invalid or duplicate economic research fact")
        seen.add(key)
        for col in ("provenance","review_reasons","inputs"):
            row[col] = json.loads(row[col]) if row[col] else []
        if not row["provenance"]:
            raise ValueError("Missing source evidence")
        for evidence in row["provenance"]:
            digest = evidence["sha256"]
            if not azure.DIGEST.fullmatch(digest):
                raise ValueError("Invalid source hash")
            if (ds,digest) not in sources:
                path = (data / "raw/sbv_pdf_research/objects" / (digest + ".pdf") if ds == "23" else
                        data / "raw/sbv_exports/research" / ds / "objects" / (digest + ".json"))
                if azure.file_hash(path) != digest:
                    raise ValueError("SBV original failed checksum")
                sources[ds,digest] = True
        grouped[int(ds), int(row["period"][:4])].append(row)
    if not seen:
        raise ValueError("Empty research edition")
    return grouped, len(seen), len(sources)


def synchronize(data, verify=False, scheduled=False):
    from psycopg.types.json import Jsonb

    receipt_path = data / STATE
    with writer_lock(receipt_path.with_suffix(".lock")):
        policy_hash = private_policy()
        if scheduled and not receipt_path.exists():
            return {"status":"NOT_DUE"}
        content = (data / SOURCE).read_bytes()
        source = azure.sha(content)
        edition = azure.sha(canonical([source, policy_hash, 1]))
        previous = json.loads(receipt_path.read_bytes()) if receipt_path.exists() else {}
        if scheduled and previous.get("edition") == edition:
            return {"status":"NO_CHANGE", "edition":edition, "inserted":0}
        groups, count, originals = slices(content,data)
        inserted = 0
        with db_login("WRITE") as db:
            db.execute("SET LOCAL ROLE bizmath_ingest")
            db.execute("SET LOCAL search_path=bizmath_team_research,pg_catalog")
            db.execute("SET LOCAL statement_timeout='50s'")
            db.execute("SET LOCAL lock_timeout='5s'")
            db.execute("SELECT pg_advisory_xact_lock(1642683571)")
            old = db.execute("SELECT edition FROM sbv_current WHERE singleton").fetchone()
            hashes = []
            for (ds,year), rows in sorted(groups.items()):
                rows.sort(key=lambda r: tuple(r[k] for k in KEY))
                if len(rows) >= 1_000_000:
                    raise ValueError("Source slice exceeds ordinal allocation")
                digest = azure.sha(canonical(rows))
                hashes.append(digest)
                created = db.execute("INSERT INTO sbv_slice VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING digest",
                                     (digest,len(rows))).fetchone()
                if created:
                    with db.cursor().copy("COPY sbv_fact(digest,ordinal,code,period,value,payload) FROM STDIN") as cp:
                        for i, r in enumerate(rows):
                            cp.write_row((digest,(ds*10000+year)*1_000_000+i,r["code"],r["period"],r["value"],Jsonb(r)))
                    inserted += len(rows)
                if created or verify:
                    restored = [r[0] for r in db.execute("SELECT payload FROM sbv_fact WHERE digest=%s ORDER BY ordinal",(digest,))]
                    if azure.sha(canonical(restored)) != digest:
                        raise ValueError("Database research fact checksum differs")
            db.execute("INSERT INTO sbv_edition(edition,policy_id,source_sha256,slices,rows) VALUES (%s,%s,%s,%s,%s) "
                       "ON CONFLICT DO NOTHING",(edition,POLICY,source,hashes,count))
            if (old and old[0] != edition and previous.get("edition") != old[0]):
                raise ValueError("Unexpected active predecessor; refresh the private checkpoint")
            db.execute("INSERT INTO sbv_current VALUES(true,%s) ON CONFLICT(singleton) DO UPDATE SET edition=EXCLUDED.edition "
                       "WHERE sbv_current.edition <> EXCLUDED.edition",(edition,))
            if db.execute("SELECT count(*) FROM sbv_observations").fetchone()[0] != count:
                raise ValueError("Wrong active edition count")
        receipt = {"edition":edition,"source_sha256":source,"rows":count,"slices":len(hashes),"originals":originals,
                   "policy_id":POLICY,"policy_sha256":policy_hash}
        if previous != receipt:
            write_json(receipt_path, receipt)
        return {"status":"UPDATED" if not old or old[0]!=edition else "NO_CHANGE", **receipt, "inserted":inserted}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("install","sync"))
    cli.add_argument("--data-dir",type=Path)
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    if args.action=="install":
        private_policy()
        with db_login("ADMIN") as db:
            db.execute("SET LOCAL lock_timeout='3s'")
            db.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf8"))
    elif args.data_dir:
        print(json.dumps(synchronize(args.data_dir.resolve(strict=True), args.verify)))
    else:
        cli.error("sync requires --data-dir")
