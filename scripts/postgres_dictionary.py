"""Store a reviewed public glossary edition, independently of the economic release.

The exact JSON in the reviewed software manifest is the restore input. Only new
definitions are inserted. Each immutable edition keeps the order of its entries.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from src.platform_data.etl import canonical
from src.platform_data.postgres import checked_dsn
from src.platform_data.indicator_dictionary import validate_catalog

ROOT = Path(__file__).resolve().parents[1]
PATH = "data/metadata/indicator_dictionary.json"
SCHEMA = """
CREATE SCHEMA IF NOT EXISTS bizmath_metadata;
CREATE TABLE IF NOT EXISTS bizmath_metadata.indicator_definition (
    definition_sha256 text PRIMARY KEY CHECK (definition_sha256 ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object' AND payload ? 'indicator_id')
);
CREATE INDEX IF NOT EXISTS indicator_definition_code
    ON bizmath_metadata.indicator_definition ((payload->>'indicator_code'));
CREATE TABLE IF NOT EXISTS bizmath_metadata.indicator_edition (
    source_sha256 text PRIMARY KEY CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    definition_hashes text[] NOT NULL CHECK (cardinality(definition_hashes)>0),
    imported_at timestamptz NOT NULL DEFAULT now()
);
GRANT USAGE ON SCHEMA bizmath_metadata TO bizmath_ingest, bizmath_api;
GRANT SELECT,INSERT ON bizmath_metadata.indicator_definition,bizmath_metadata.indicator_edition TO bizmath_ingest;
GRANT SELECT ON bizmath_metadata.indicator_definition,bizmath_metadata.indicator_edition TO bizmath_api;
"""
READ = """
SELECT d.payload FROM bizmath_metadata.indicator_edition e
CROSS JOIN LATERAL unnest(e.definition_hashes) WITH ORDINALITY AS h(sha, n)
JOIN bizmath_metadata.indicator_definition d ON d.definition_sha256=h.sha
WHERE e.source_sha256=%s ORDER BY h.n
"""


def reviewed(root=ROOT):
    path = root / PATH
    content = path.read_bytes().replace(b"\r\n", b"\n")
    sha = hashlib.sha256(content).hexdigest()
    approved = json.loads((root / "data/metadata/platform_release_manifest.json").read_bytes())["files"][PATH]
    if approved["sha256"] != sha or approved["bytes"] != len(content):
        raise ValueError("Dictionary differs from its reviewed runtime manifest")
    rows = json.loads(content)
    validate_catalog(rows)
    return sha, rows


def verify(db, sha, expected):
    received = [r[0] for r in db.execute(READ, (sha,))]
    if received != expected:
        raise ValueError("PostgreSQL definitions differ from the approved edition")
    return len(received)


def sync(db, sha, rows):
    with db.transaction():
        db.execute("SET LOCAL ROLE bizmath_ingest")
        db.execute("SET LOCAL lock_timeout='3s'")
        db.execute("SET LOCAL statement_timeout='15s'")
        db.execute("SELECT pg_advisory_xact_lock(1642683518)")
        if db.execute("SELECT 1 FROM bizmath_metadata.indicator_edition WHERE source_sha256=%s",(sha,)).fetchone():
            return {"status":"NO_CHANGE", "new_definitions":0, "rows":verify(db, sha, rows)}
        hashes = [hashlib.sha256(canonical(row).encode()).hexdigest() for row in rows]
        with db.cursor() as cur:
            cur.executemany("INSERT INTO bizmath_metadata.indicator_definition VALUES (%s,%s) "
                            "ON CONFLICT (definition_sha256) DO NOTHING", zip(hashes, map(Jsonb,rows)))
            inserted = cur.rowcount
        db.execute("INSERT INTO bizmath_metadata.indicator_edition (source_sha256,definition_hashes) VALUES (%s,%s)",
                   (sha, hashes))
        return {"status":"UPDATED", "new_definitions":inserted, "rows":verify(db, sha, rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("install","sync","verify"))
    args = parser.parse_args()
    sha, rows = reviewed()
    roles = {"install":"ADMIN", "sync":"WRITE", "verify":"READ"}
    with psycopg.connect(checked_dsn(os.environ[f"BIZMATH_POSTGRES_{roles[args.action]}_DSN"])) as db:
        if args.action=="install":
            db.execute("SET LOCAL lock_timeout='3s'")
            db.execute("SET LOCAL statement_timeout='15s'")
            db.execute(SCHEMA)
            result={"status":"INSTALLED"}
        elif args.action=="sync":
            result=sync(db,sha,rows)
        else:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL ROLE bizmath_api")
            result={"status":"VERIFIED","rows":verify(db,sha,rows)}
    print(json.dumps({"source_sha256":sha, **result}))


if __name__=="__main__":
    main()
