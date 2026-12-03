"""Import the approved bank handoff into the private Azure PostgreSQL schema.

Install SQL once with the protected admin session. Sync uses the protected writer
and a pinned edition. Each verified (resource, year) is its own transaction; a
failed run resumes using existing shards. Only the last transaction activates a
complete edition and its provenance tables. No public snapshot or API is written.
"""
import argparse
import hashlib
import itertools
import json
import math
import re
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

from scripts.team_finance_coverage import db_login
from src.data_collection.macro_http import write_json
from src.platform_data.access import TeamAccess, access_path, principal, read_users
from src.platform_data.private_store import DB_NAME
from src.platform_data.research import can_read

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / "data/metadata/private_cloud_authorization.json"
SCHEMA = "bizmath_team_finance"
VALUE = tuple("resource symbol code period scope definition_version value unit missing_reason source_id published_at record_sha".split())
BENCH = tuple("code period scope method basis definition_version unit value sample_size members_json published_at source_sha256 rights_evidence inputs_json".split())
BENCH_KEY = BENCH[:6]
VALUE_KEY = VALUE[:6]
DELIM = "\x1f"
NULL = "\x1e"
MAX_SHARD = 120000
CHECKSUM_VERSION = "field_utf8_us_float8be_sha256_v1"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def private_policy():
    body = POLICY_PATH.read_bytes().replace(b"\r\n", b"\n")
    policy = json.loads(body)
    if (policy["policy_id"] != "owner-private-azure-20261204"
            or policy["audience"] != "authenticated_authorized_bizmath_team"
            or policy["database_server"] != "bizmath-postgres"
            or not {"private_cloud_storage", "private_cloud_processing"} <= set(policy["purposes"])
            or not {"financial_handoff", "financial_facts", "banking_benchmarks"} <= set(policy["assets"])):
        raise PermissionError("Private release authorization differs from the approved scope")
    return {"policy_id": policy["policy_id"], "policy_sha256": sha(body)}


def row_digest(row):
    parts = []
    for v in row:
        if v is None:
            parts.append(NULL)
        elif type(v) is float:
            if not math.isfinite(v):
                raise ValueError("Non-finite financial value")
            parts.append(struct.pack("!d", v).hex())
        else:
            text = str(v)
            if any(c in text for c in (NULL, DELIM, "\x00")):
                raise ValueError("Reserved digest delimiter in source")
            parts.append(text)
    return hashlib.sha256(DELIM.join(parts).encode()).hexdigest()


def shard_digest(rows):
    h = hashlib.sha256()
    for row in rows:
        h.update(row_digest(row).encode("ascii"))
    return h.hexdigest()


def remote_digest(db, table, cols, key, sid):
    # Only identifiers fixed by the two source mappings reach this SQL.
    expr = ["encode(float8send(value),'hex')" if c == "value" else c + "::text" for c in cols]
    row = "encode(sha256(convert_to(array_to_string(ARRAY[" + ",".join(expr) + "],chr(31),chr(30)),'UTF8')),'hex')"
    order = ",".join(c + ' COLLATE "C"' for c in key)
    return db.execute("SELECT count(*),encode(sha256(convert_to(string_agg(" + row
                      + ",'' ORDER BY " + order + "),'UTF8')),'hex') FROM " + table + " WHERE shard_id=%s",
                      (sid,)).fetchone()


def stage_shard(db, kind, year, rows, cols, key):
    table = "finance_value" if cols == VALUE else "finance_benchmark"
    digest = shard_digest(rows)
    ident = db.execute("SELECT id,row_count,resource,period_year FROM finance_shard WHERE digest=%s",
                       (digest,)).fetchone()
    if ident:
        if ident[1:] != (len(rows), kind, year):
            raise ValueError("Conflicting staged shard")
        return ident[0], digest, False
    sid = db.execute("INSERT INTO finance_shard (digest,resource,period_year,row_count) "
                     "VALUES (%s,%s,%s,%s) RETURNING id", (digest, kind, year, len(rows))).fetchone()[0]
    types = ["float8" if c == "value" else "int4" if c in ("sample_size", "source_id") else "text" for c in cols]
    with db.cursor().copy("COPY " + table + "(shard_id," + ",".join(cols) + ") FROM STDIN (FORMAT BINARY)") as cp:
        cp.set_types(["int8", *types])
        for row in rows:
            cp.write_row((sid, *row))
    if remote_digest(db, table, cols, key, sid) != (len(rows), digest):
        raise ValueError("PostgreSQL readback differs from the SQLite shard")
    return sid, digest, True


def assert_edition(local, data, edition):
    grant = TeamAccess(access_path())
    if (read_users(grant.path).get("local_principal") != principal() or not grant.edition_allowed(data)
            or not can_read(local, data)):
        raise PermissionError("Pinned team handoff or operator enrollment is not current")
    actual = local.execute("SELECT release_id FROM research_runs ORDER BY seq DESC LIMIT 1").fetchone()
    if not actual or actual[0] != edition or not re.fullmatch("[0-9a-f]{64}", edition):
        raise ValueError("Local edition differs from the requested release")


def sync(data, edition, *, verify=False):
    from psycopg.types.json import Jsonb
    data = data.resolve(strict=True)
    policy = private_policy()
    source = data / "raw/platform" / DB_NAME
    if source.resolve(strict=True) != source:
        raise ValueError("Redirected private handoff")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as local, db_login("WRITE") as db:
        local.execute("PRAGMA query_only=ON")
        local.execute("PRAGMA temp_store=MEMORY")
        local.execute("BEGIN")
        assert_edition(local, data, edition)
        db.autocommit = True
        db.execute("SET search_path=bizmath_team_finance,pg_catalog")
        db.execute("SET lock_timeout='10s'")
        db.execute("SET statement_timeout='120s'")
        if not db.execute("SELECT pg_try_advisory_lock(428211081)").fetchone()[0]:
            raise ValueError("Another private finance sync is running")
        if db.execute("SELECT has_schema_privilege('bizmath_web',%s,'USAGE')", (SCHEMA,)).fetchone()[0]:
            raise PermissionError("Private schema is exposed to public login")
        previous = db.execute("SELECT c.edition,e.manifest_sha256,e.manifest FROM finance_current c "
                              "JOIN finance_edition e USING(edition)").fetchone()
        if previous and previous[0] == edition and not verify:
            if previous[2]["authorization"] != policy:
                raise PermissionError("Edition authorization changed; explicit review required")
            return {"status":"NO_CHANGE","edition":edition,"manifest_sha256":previous[1],"inserted":0}
        manifest = {"format": CHECKSUM_VERSION, "edition": edition, "authorization": policy, "shards": []}
        ids = []
        inserted = valid = missing = bench = 0
        for src, cols, key in (("research_values", VALUE, VALUE_KEY), ("research_benchmarks", BENCH, BENCH_KEY)):
            benchmark = cols == BENCH
            resource = "'benchmarks'" if benchmark else "resource"
            sql = ("SELECT " + resource + ",substr(period,1,4)," + ",".join(cols) + " FROM " + src
                   + " ORDER BY 1,2," + ",".join(key))
            for (kind, year), stream in itertools.groupby(local.execute(sql), key=lambda r: r[:2]):
                rows = [r[2:] for r in itertools.islice(stream, MAX_SHARD + 1)]
                if len(rows) > MAX_SHARD or not re.fullmatch(r"\d{4}", year):
                    raise ValueError("Invalid private shard dimensions")
                with db.transaction():
                    sid, digest, changed = stage_shard(db, kind, year, rows, cols, key)
                    if verify and not changed:
                        table = "finance_benchmark" if benchmark else "finance_value"
                        if remote_digest(db, table, cols, key, sid) != (len(rows), digest):
                            raise ValueError("Existing rows differ from original shard")
                ids.append(sid)
                manifest["shards"].append([kind, year, len(rows), digest])
                inserted += len(rows) * changed
                if benchmark:
                    bench += len(rows)
                else:
                    n = sum(row[6] is not None for row in rows)
                    valid += n
                    missing += len(rows) - n
                if changed:
                    print(json.dumps({"staged_resource":kind,"year":year,"rows":len(rows)}), flush=True)
        if not bench or not valid or len(set(ids)) != len(ids):
            raise ValueError("Incomplete finance edition")
        manifest["counts"] = {"available":valid, "missing":missing, "benchmarks":bench}
        md = sha(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode())
        if private_policy() != policy:
            raise PermissionError("Authorization changed during transfer")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as current:
            assert_edition(current, data, edition)
        from scripts.research_cloud_views import stage_aux
        with db.transaction():
            db.execute("INSERT INTO finance_edition(edition,manifest_sha256,manifest) VALUES(%s,%s,%s) "
                       "ON CONFLICT DO NOTHING", (edition, md, Jsonb(manifest)))
            saved = db.execute("SELECT manifest_sha256 FROM finance_edition WHERE edition=%s",(edition,)).fetchone()
            if saved[0] != md:
                raise ValueError("Edition collision; keep previous publication")
            db.execute("INSERT INTO finance_partitions SELECT %s,unnest(%s::bigint[]) ON CONFLICT DO NOTHING", (edition,ids))
            stage_aux(db, local, edition)
            snapshot = db.execute("SELECT count(*) FROM finance_partitions WHERE edition=%s",(edition,)).fetchone()[0]
            if snapshot != len(ids):
                raise ValueError("Partition count mismatch")
            db.execute("INSERT INTO finance_current VALUES(true,%s) ON CONFLICT(singleton) DO UPDATE "
                       "SET edition=excluded.edition WHERE finance_current.edition IS DISTINCT FROM excluded.edition",
                       (edition,))
        receipt = {"status":"UPDATED" if not previous or previous[0]!=edition else "NO_CHANGE","edition":edition,
                   "manifest_sha256":md,"shards":len(ids),"inserted":inserted,**manifest["counts"]}
        write_json(source.parent / "private_finance_cloud_receipt.json", {**receipt, **policy})
        return receipt


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("install","sync"))
    ap.add_argument("--data-dir", type=Path)
    ap.add_argument("--edition")
    ap.add_argument("--verify",action="store_true")
    args = ap.parse_args()
    if args.action == "install":
        with db_login("ADMIN") as db:
            db.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
    elif not args.data_dir or not args.edition:
        ap.error("sync requires --data-dir and --edition")
    else:
        print(json.dumps(sync(args.data_dir, args.edition, verify=args.verify)))
