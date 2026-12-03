"""Migrate and reconcile the verified public release in one PostgreSQL transaction."""
import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .db import connection
from .etl import PUBLIC_FILES, canonical, digest, sync
from .financial_release import BENCH_KEY, KEY
from .postgres import JSON_FIELDS, LOCK, checked_dsn, local_endpoint, wire_value

MIGRATIONS = Path(__file__).with_name("postgres_migrations")
TABLES = {"banks": ("symbol",), "indicators": ("code",), "observations": ("code", "period"),
          "reports": ("document_id", "version"), "source_health": ("source_id",),
          "financial_facts": KEY, "financial_quality": KEY, "benchmarks": BENCH_KEY}
INSTANTS = {"retrieved_at", "last_successful_check", "input_available_at", "created_at"}


def migrate(dsn):
    with psycopg.connect(checked_dsn(dsn)) as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        for role in ("bizmath_api", "bizmath_ingest"):
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
        db.execute("CREATE SCHEMA IF NOT EXISTS bizmath")
        db.execute("SET LOCAL search_path=bizmath,pg_catalog")
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version integer PRIMARY KEY,"
                   " sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())")
        known = dict(db.execute("SELECT version,sha256 FROM schema_migrations"))
        scripts = sorted(MIGRATIONS.glob("*.sql"))
        if set(known) - {int(p.stem) for p in scripts}:
            raise ValueError("PostgreSQL schema is newer than this checkout")
        for i, p in enumerate(scripts, 1):
            script = p.read_text(encoding="utf8")
            sha = digest(script.encode())
            if int(p.stem) != i or i in known and known[i] != sha:
                raise ValueError("PostgreSQL migration order or checksum differs")
            if i not in known:
                db.execute(script)
                db.execute("INSERT INTO schema_migrations(version,sha256) VALUES (%s,%s)", (i, sha))
        return {"schema_version": len(scripts), "applied": len(scripts)-len(known)}


def grant(dsn, reader, writer):
    if reader == writer:
        raise ValueError("Use distinct reader and writer logins")
    with psycopg.connect(checked_dsn(dsn)) as db:
        for member, role, other in ((reader,"bizmath_api","bizmath_ingest"),(writer,"bizmath_ingest","bizmath_api")):
            ok = db.execute("SELECT rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls"
                            " OR pg_has_role(oid,%s,'MEMBER')) FROM pg_roles WHERE rolname=%s", (other, member)).fetchone()
            if not ok or not ok[0]:
                raise ValueError("Expected a separate, unprivileged login for " + role)
            db.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(role),sql.Identifier(member)))


def normalized(row, table):
    record = dict(row)
    for k,v in record.items():
        if v is None:
            continue
        if k in JSON_FIELDS:
            record[k] = canonical(json.loads(v) if isinstance(v,str) else v)
        elif k in INSTANTS or k == "published_at" and table != "observations":
            t = datetime.fromisoformat(v) if isinstance(v,str) else v
            if t.tzinfo is None:
                raise ValueError("Missing timezone on "+table+"."+k)
            record[k] = t.astimezone(timezone.utc).isoformat()
        elif isinstance(v,Decimal):
            if Decimal(str(float(v))) != v:
                raise ValueError("PostgreSQL numeric value differs from the SQLite precision contract")
            record[k] = wire_value(k,v)
    return record


def keyed_rows(db, table):
    # All identifiers derive from the fixed public table contract.
    result = {}
    for r in db.execute("SELECT * FROM " + table):
        row = normalized(r,table)
        key = tuple(row[k] for k in TABLES[table])
        if key in result:
            raise ValueError("Duplicate public record in " + table)
        result[key] = row
    return result


def fingerprint(records):
    h = hashlib.sha256()
    for key in sorted(records):
        h.update(canonical(records[key]).encode() + b"\n")
    return h.hexdigest()


def approved_snapshot(path, data_dir, target):
    data_dir = Path(data_dir)
    # Recompute the public ETL independently. A private DB, forged release ID or
    # directly edited SQLite row must never become an import authority.
    with tempfile.TemporaryDirectory() as tmp:
        verified = Path(tmp) / "replay.sqlite3"
        replay = sync(data_dir, verified)
        with connection(verified,readonly=True) as good, connection(path,readonly=True) as src:
            src.execute("BEGIN")
            if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or src.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("SQLite integrity check failed")
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='research_runs'").fetchone():
                raise ValueError("Research databases cannot be imported into the public schema")
            release = src.execute("SELECT seq,release_id,created_at,inputs_json,changed_resources,changed_rows "
                                  "FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
            if not release or release["release_id"] != replay["release_id"]:
                raise ValueError("SQLite release differs from the verified public input set")
            names = json.loads(release["changed_resources"])
            allowed = {*TABLES, "industry","periods","freshness","source-health","reports","financials","prices",
                       "actions","shares","quotes","ratios","valuations","valuation-windows","screener","compare","financial-quality"}
            if not isinstance(names,list) or not all(isinstance(n,str) and n in allowed for n in names):
                raise ValueError("Unexpected resource in public release metadata")
            inputs = json.loads(release["inputs_json"])
            if digest(canonical(inputs).encode()) != replay["release_id"]:
                raise ValueError("SQLite release fingerprint mismatch")
            azure = json.loads((data_dir/"metadata/azure_publication.json").read_bytes())
            for layer in ("mvp","supporting"):
                view = azure["views"][layer]
                if inputs[view["path"].removeprefix("data/")] != view["sha256"]:
                    raise ValueError("Observation payload differs from the approved publication receipt")
            if target == "cloud":
                approved = json.loads((data_dir/"metadata/platform_release_manifest.json").read_bytes())
                for name in PUBLIC_FILES:
                    if approved["files"]["data/"+name]["sha256"] != inputs[name]:
                        raise ValueError("Cloud input differs from approved platform manifest: "+name)
                pin = inputs["finance_publication"].partition("|")[0]
                if len(pin)==64:
                    doc = json.loads((data_dir/"approved/financial"/(pin+".json")).read_bytes())
                    if any(r.get("cloud_storage") is not True or r.get("cloud_processing") is not True
                           for r in doc["sources"].values()):
                        raise ValueError("Financial inputs lack explicit cloud rights")
            tables = {}
            for name in TABLES:
                tables[name] = keyed_rows(src,name)
                if tables[name] != keyed_rows(good,name):
                    raise ValueError("SQLite projection differs from verified release: "+name)
            history = [r["release_id"] for r in src.execute("SELECT release_id FROM releases WHERE seq<? ORDER BY seq", (release["seq"],))]
            return dict(release),tables,history


def params(row):
    return tuple(Jsonb(json.loads(v)) if k in JSON_FIELDS and v is not None else
                 Decimal(str(v)) if k == "value" else v for k,v in row.items())


def write_delta(db, name, desired, seq):
    current = keyed_rows(db,name)
    keys = TABLES[name]
    changed = [k for k,r in desired.items() if current.get(k) != r]
    removed = current.keys() - desired.keys()
    journal = [(seq,name,Jsonb(k),Jsonb(current[k])) for k in (*changed,*removed) if k in current]
    with db.cursor() as cur:
        if journal:
            cur.executemany("INSERT INTO revisions(release_seq,resource,record_key,previous_record) VALUES (%s,%s,%s,%s)",journal)
        if changed:
            columns = list(desired[changed[0]])
            updates = ",".join(k+"=excluded."+k for k in columns if k not in keys)
            statement = (f"INSERT INTO {name} ("+",".join(columns)+") VALUES ("+",".join(["%s"]*len(columns))
                         +") ON CONFLICT ("+",".join(keys)+") DO UPDATE SET "+updates)
            cur.executemany(statement,[params(desired[k]) for k in changed])
        if removed:
            where = " AND ".join(k+"=%s" for k in keys)
            cur.executemany(f"DELETE FROM {name} WHERE {where}", list(removed))
    if keyed_rows(db,name) != desired:
        raise ValueError("PostgreSQL round-trip validation failed for "+name)
    return len(changed)+len(removed)


def import_snapshot(dsn, sqlite, data_dir, target="local", expected_release=None):
    checked_dsn(dsn)
    if target not in {"local","cloud"} or not local_endpoint(dsn) and target != "cloud":
        raise ValueError("Remote imports require --target cloud")
    release, tables, history = approved_snapshot(sqlite,data_dir,target)
    with psycopg.connect(dsn,row_factory=dict_row) as db:
        db.execute("SET LOCAL ROLE bizmath_ingest")
        db.execute("SET LOCAL search_path=pg_catalog,bizmath")
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        db.execute("SELECT pg_advisory_xact_lock(%s)",(LOCK,))
        prior = db.execute("SELECT seq,release_id FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
        result = {"release_id":release["release_id"],"counts":{k:len(v) for k,v in tables.items()},"changed_rows":0}
        if prior and prior["release_id"] == release["release_id"]:
            return {**result,"status":"NO_CHANGE"}
        if expected_release is not None and (prior or {}).get("release_id") != expected_release:
            raise ValueError("Concurrent release differs from the expected predecessor")
        if prior and expected_release is None and prior["release_id"] not in history:
            raise ValueError("Unrelated or stale SQLite release; verify and specify the expected predecessor")
        seq = max(release["seq"],prior["seq"]+1 if prior else 1)
        release["seq"] = seq
        keys = list(release)
        db.execute("INSERT INTO releases ("+",".join(keys)+") VALUES ("+",".join(["%s"]*len(keys))+")",params(release))
        receipts = {r["resource"]:r["projection_sha256"] for r in db.execute("SELECT * FROM import_receipts")}
        for name,rows in tables.items():
            sha = fingerprint(rows)
            if receipts.get(name) == sha:
                continue
            result["changed_rows"] += write_delta(db,name,rows,seq)
            db.execute("INSERT INTO import_receipts(resource,release_seq,row_count,projection_sha256) VALUES(%s,%s,%s,%s)"
                       " ON CONFLICT(resource) DO UPDATE SET release_seq=excluded.release_seq,"
                       "row_count=excluded.row_count,projection_sha256=excluded.projection_sha256",(name,seq,len(rows),sha))
        return {**result,"status":"UPDATED"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command",required=True)
    commands.add_parser("migrate")
    roles = commands.add_parser("grant")
    roles.add_argument("--reader",required=True)
    roles.add_argument("--writer",required=True)
    load = commands.add_parser("import")
    load.add_argument("--sqlite",required=True,type=Path)
    load.add_argument("--data-dir",type=Path,default=Path("data"))
    load.add_argument("--target",choices=("local","cloud"),default="local")
    load.add_argument("--expected-release")
    a = p.parse_args()
    if a.command == "import":
        result = import_snapshot(os.environ["BIZMATH_POSTGRES_WRITE_DSN"],a.sqlite,a.data_dir,a.target,a.expected_release)
    else:
        dsn = os.environ["BIZMATH_POSTGRES_ADMIN_DSN"]
        result = migrate(dsn) if a.command == "migrate" else grant(dsn,a.reader,a.writer)
    print(json.dumps(result or {"status":"GRANTED"}))


if __name__ == "__main__":
    main()

