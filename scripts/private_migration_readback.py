"""Verify active private editions against local receipts and report aggregate counts only."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from scripts import private_data_archive, private_sbv
from scripts.team_finance_coverage import db_login
from src.data_collection import azure_sync as az, financial_archive
from src.platform_data.private_store import DB_NAME


def receipt(path):
    return json.loads(path.read_bytes())


def financial_groups(source):
    return {str(k): {"values": n, "missing": m} for k, n, m in source.execute(
        """SELECT CASE WHEN resource='prices' AND code='volume' THEN 'volume'
                  WHEN resource='prices' AND code IN ('market_cap','market_cap_registered_proxy') THEN 'market_cap'
                  ELSE resource END, count(value), count(*)-count(value)
           FROM research_values GROUP BY 1 ORDER BY 1""")}


def inventory(data, count_all_tables=False):
    data = data.resolve(strict=True)
    finance = receipt(data / "raw/platform/team/private_finance_cloud_receipt.json")
    sbv = receipt(data / private_sbv.STATE)
    drive = receipt(data / "raw/pipeline/drive_originals/edition.json")
    other = receipt(data / private_data_archive.STATE)
    with sqlite3.connect((data / "raw/platform" / DB_NAME).as_uri() + "?mode=ro", uri=True) as db:
        local_groups = financial_groups(db)
    with db_login("TEAM_METADATA") as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL statement_timeout='45s'")
        db.execute("SET LOCAL search_path=bizmath_team_finance,pg_catalog")
        groups = financial_groups(db)
        if groups != local_groups or db.execute("SELECT edition FROM finance_current").fetchone()[0] != finance["edition"]:
            raise ValueError("Financial readback differs from the local edition")
        benchmarks = db.execute("SELECT count(*) FROM research_benchmarks").fetchone()[0]
        sbv_edition, observations, indicators = db.execute(
            "SELECT min(edition),count(*),count(DISTINCT code) FROM bizmath_team_research.sbv_observations").fetchone()
        if benchmarks != finance["benchmarks"] or sbv_edition != sbv["edition"] or observations != sbv["rows"]:
            raise ValueError("Benchmark or SBV readback differs")
        pg_bytes = db.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    with db_login("READ") as db:
        visibility = db.execute("SELECT has_schema_privilege(current_user,'bizmath_team_research','USAGE'),"
                                "has_schema_privilege(current_user,'bizmath_team_finance','USAGE'),"
                                "has_schema_privilege(current_user,'bizmath_team_drive','USAGE')").fetchone()
        if any(visibility):
            raise ValueError("Public reader can see a private schema")
        public_rows = db.execute("SELECT count(*) FROM bizmath.observations").fetchone()[0]
    specs = [(drive["snapshot"], financial_archive.PREFIX+"manifests/", drive["manifest_bytes"]),
             (other["manifest"], private_data_archive.PREFIX+"manifests/", other["manifest_bytes"])]
    with az.connect() as service:
        manifests = []
        for h, prefix, size in specs:
            client = service.get_blob_client("metadata", prefix + h + ".json")
            if prefix.startswith(financial_archive.PREFIX):
                payload, _ = financial_archive._download(client, h, size)
            else:
                payload = az.verified_read(client, h, size)
            manifests.append(json.loads(payload))
        totals = {}
        for container in az.CONTAINERS:
            sizes = [b.size for b in service.get_container_client(container).list_blobs()]
            totals[container] = {"blobs": len(sizes), "bytes": sum(sizes)}
    files = manifests[0]["files"]
    by_type = Counter(r["mime_type"] for r in files)
    unique = {r["source_sha256"]:r["size"] for r in files}
    if (len(files), len(unique), sum(unique.values())) != (drive["items"], drive["objects"], drive["object_bytes"]):
        raise ValueError("Drive edition count or byte total differs")
    if len(manifests[1]["objects"]) != other["unique_objects"] or len(manifests[1]["files"]) != other["files"]:
        raise ValueError("Source archive count differs")
    supplement = receipt(data / "raw/pipeline/private_supplements/verified.json")
    physical_rows = {}
    if count_all_tables:
        from psycopg import sql
        schemas = ["bizmath", "bizmath_metadata", "bizmath_team_finance", "bizmath_team_research", "bizmath_team_drive"]
        with db_login("ADMIN") as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout='45s'")
            mapped = db.execute("SELECT count(*),sum(s.records) FROM bizmath_team_research.supplement_current c "
                                "JOIN bizmath_team_research.supplement_file f USING(edition) "
                                "JOIN bizmath_team_research.supplement_source s USING(digest)").fetchone()
            if mapped != (supplement["files"], supplement["records"]):
                raise ValueError("Supplemental source manifest differs, including empty sources")
            for schema, table in db.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname=ANY(%s) ORDER BY 1,2",
                                            (schemas,)).fetchall():
                group = physical_rows.setdefault(schema, {"tables":0,"rows":0})
                statement = sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema),sql.Identifier(table))
                group["rows"] += db.execute(statement).fetchone()[0]
                group["tables"] += 1
    with db_login("TEAM_METADATA") as db:
        checked = db.execute("SELECT count(DISTINCT path),count(*),min(edition) FROM bizmath_team_research.supplemental_archive").fetchone()
        if checked[0] > supplement["files"] or checked[1:] != (supplement["records"],supplement["edition"]):
            raise ValueError("Legacy and supporting records differ from the committed edition")
    supplement["nonempty_files"] = checked[0]
    paths = [p.stat().st_size for p in data.rglob("*") if p.is_file()]
    return {"observed_at": datetime.now(timezone.utc).isoformat(), "policy_id": private_sbv.POLICY,
            "local_data_tree": {"files":len(paths), "logical_bytes":sum(paths)},
            "postgres": {"logical_database_bytes": pg_bytes, "economic_observations":public_rows,
                         "finance_edition":finance["edition"], "financial_groups":groups, "benchmarks":benchmarks,
                         "sbv_edition":sbv_edition, "sbv_observations":observations, "sbv_series":indicators,
                         "public_role_private_schema_access":dict(zip(("research","finance","drive"),visibility))},
            "drive": {"manifest_sha256": drive["snapshot"], "references": len(files), "content_objects":len(unique),
                      "files_by_mime":dict(by_type), "unique_bytes":sum(unique.values()),
                      "logical_bytes":sum(r["size"] for r in files), "manifest_bytes":drive["manifest_bytes"]},
            "supplemental_edition":supplement, "physical_tables_by_schema":physical_rows,
            "source_archive":other, "azure_blob_current":totals,
            "current_blob_count":sum(t["blobs"] for t in totals.values()),
            "current_blob_bytes":sum(t["bytes"] for t in totals.values())}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", type=Path, required=True)
    cli.add_argument("--count-all-tables",action="store_true",help="Count every base-table row using a read-only admin transaction")
    args = cli.parse_args()
    print(json.dumps(inventory(args.data_dir, args.count_all_tables), indent=2))
