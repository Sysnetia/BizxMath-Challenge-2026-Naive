"""Verified logical backups of the approved PostgreSQL schema and clean-database restore."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from .etl import canonical
from .postgres import checked_dsn
from .postgres_sync import MIGRATIONS, TABLES, fingerprint, keyed_rows

INTERNAL = {"releases","revisions","import_receipts","schema_migrations"}
VIEWS = {"industry","screener","report_library","revision_count"}


def pg_tool(binary, dsn, args):
    cfg = conninfo_to_dict(checked_dsn(dsn))
    # Keep passwords out of the process list and shell history.
    env = dict(os.environ)
    for key, value in cfg.items():
        env["PG"+("DATABASE" if key == "dbname" else key.upper())] = value
    subprocess.run([binary,"--no-password",*map(str,args)],env=env,check=True)


def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def facts(db):
    db.execute("SET LOCAL search_path=pg_catalog,bizmath")
    db.execute("SET LOCAL TIME ZONE 'UTC'")
    present = {r["relname"] for r in db.execute("SELECT relname FROM pg_class WHERE relnamespace="
               "'bizmath'::regnamespace AND relkind IN ('r','v','p','m','f')")}
    if present != set(TABLES) | INTERNAL | VIEWS:
        raise ValueError("Restore/backup requires the recognized public schema")
    fingerprints = {}
    for t in TABLES:
        records = keyed_rows(db,t)
        fingerprints[t] = {"rows":len(records),"sha256":fingerprint(records)}
    for r in db.execute("SELECT * FROM import_receipts"):
        if fingerprints[r["resource"]] != {"rows":r["row_count"],"sha256":r["projection_sha256"]}:
            raise ValueError("Projection differs from its import receipt")
    if db.execute("SELECT count(*) AS n FROM import_receipts").fetchone()["n"] != len(TABLES):
        raise ValueError("Incomplete table receipts")
    for t,order in (("releases","seq"),("revisions","revision_id"),("schema_migrations","version"),("import_receipts","resource")):
        # PostgreSQL formats jsonb consistently after restore regardless of client.
        rows = [r["val"] for r in db.execute(f"SELECT to_jsonb(t)::text AS val FROM {t} t ORDER BY {order}")]
        fingerprints[t] = {"rows":len(rows),"sha256":hashlib.sha256(canonical(rows).encode()).hexdigest()}
    rel = db.execute("SELECT release_id FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
    version = db.execute("SELECT max(version) AS v FROM schema_migrations").fetchone()["v"]
    return {"schema_version":version,"release_id":rel["release_id"],"tables":fingerprints}


def source_commit():
    return subprocess.check_output(["git","-C",str(MIGRATIONS.parents[2]),"rev-parse","HEAD"],text=True).strip()


def backup(dsn,directory):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    with psycopg.connect(checked_dsn(dsn),row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        integrity = facts(db)
        basename = "bizmath-"+integrity["release_id"]+"-v"+str(integrity["schema_version"])
        manifest = directory/(basename+".json")
        dump = directory/(basename+".dump")
        if manifest.exists():
            saved = json.loads(manifest.read_bytes())
            if saved["sha256"] == file_sha(dump) and all(saved[k] == v for k,v in integrity.items()):
                return manifest
            raise ValueError("Existing backup differs from current snapshot")
        snapshot = db.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            tmpdump = Path(tmp)/"db.dump"
            pg_tool("pg_dump",dsn,["--format=custom","--schema=bizmath","--no-owner","--snapshot",snapshot,"--file",tmpdump])
            result = {**integrity,"created_at":datetime.now(timezone.utc).isoformat(),"source_commit":source_commit(),
                      "scope":"verified public schema","retention":"Keep last verified recovery point until superseded and rights permit.",
                      "sha256":file_sha(tmpdump),"bytes":tmpdump.stat().st_size,"file":dump.name}
            tmpmanifest = Path(tmp)/"manifest.json"
            tmpmanifest.write_text(json.dumps(result,indent=2)+"\n",encoding="utf8")
            # Same-volume renames; publish the receipt last. An interrupted backup can be retried.
            tmpdump.replace(dump)
            tmpmanifest.replace(manifest)
    return manifest


def restore(dsn,manifest):
    manifest = Path(manifest)
    saved = json.loads(manifest.read_bytes())
    expected_name = "bizmath-"+saved["release_id"]+"-v"+str(saved["schema_version"])+".dump"
    if saved["file"] != expected_name or Path(expected_name).name != expected_name:
        raise ValueError("Invalid backup filename")
    dump = manifest.with_name(expected_name)
    if file_sha(dump) != saved["sha256"]:
        raise ValueError("Backup checksum mismatch")
    with psycopg.connect(checked_dsn(dsn)) as db:
        if db.execute("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname='bizmath')").fetchone()[0]:
            raise ValueError("Restore requires a fresh destination without a bizmath schema")
        for role in ("bizmath_api","bizmath_ingest"):
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",(role,)).fetchone():
                db.execute("CREATE ROLE "+role+" NOLOGIN")
    pg_tool("pg_restore",dsn,["--dbname",conninfo_to_dict(dsn)["dbname"],"--single-transaction","--no-owner","--exit-on-error",dump])
    with psycopg.connect(dsn,row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        summary = facts(db)
        if any(saved[k] != v for k,v in summary.items()):
            raise ValueError("Restored release fails row/lineage integrity verification")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(required=True,dest="action")
    cmd.add_parser("backup").add_argument("--directory",required=True,type=Path)
    cmd.add_parser("restore").add_argument("--manifest",required=True,type=Path)
    args = p.parse_args()
    dsn = os.environ["BIZMATH_POSTGRES_ADMIN_DSN"]
    if args.action == "backup":
        print(backup(dsn,args.directory))
    else:
        print(json.dumps(restore(dsn,args.manifest)))


if __name__ == "__main__":
    main()

