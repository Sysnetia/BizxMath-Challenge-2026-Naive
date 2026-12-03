"""Summarize the pinned team projection by bank and period on the research host.

Run python -m scripts.private_coverage --data-dir <operational-data>.
The private output contains coverage counts and reasons. Each fact slot is counted
once. Daily records are grouped into calendar quarters; audited annual statements
retain their fiscal year. A quarter with no supplied observations has unknown coverage.
"""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from src.data_collection.macro_http import write_json, writer_lock
from src.platform_data.access import TeamAccess, access_path, principal, read_users
from src.platform_data.private_store import DB_NAME, secure_directory
from src.platform_data.research import can_read


QUERY = """
SELECT symbol, resource, code, scope, definition_version, unit,
       CASE WHEN length(period) = 10 THEN substr(period, 1, 4) || '-Q' ||
            ((CAST(substr(period, 6, 2) AS INTEGER) - 1) / 3 + 1)
            ELSE period END AS coverage_period,
       CASE WHEN length(period) = 10 THEN 'calendar_quarter_of_observations'
            ELSE 'source_period' END AS period_basis,
       min(period) AS first_period, max(period) AS latest_period,
       min(published_at) AS first_publication, max(published_at) AS latest_publication,
       CASE WHEN resource = 'actions' THEN 'event'
            WHEN resource IN ('quotes','valuation-windows') THEN 'as_of_snapshot'
            WHEN length(period) = 4 THEN 'annual'
            WHEN resource IN ('prices','valuations','shares') AND length(period) = 10 THEN 'session'
            ELSE 'unverified' END AS observation_frequency,
       group_concat(DISTINCT s.id) AS source_ids,
       group_concat(DISTINCT s.source_sha256) AS source_sha256s,
       'LOCAL_ONLY' AS rights_status,
       CASE WHEN count(value) = 0 THEN 'missing'
            WHEN count(value) < count(*) THEN 'partial'
            ELSE 'observed' END AS quality_status,
       COALESCE(missing_reason, '') AS reason, count(value) AS available,
       count(*) - count(value) AS missing
FROM research_values v LEFT JOIN research_sources s ON s.id = v.source_id
GROUP BY symbol, resource, code, scope, definition_version, unit, coverage_period,
         period_basis, missing_reason
ORDER BY symbol, resource, code, scope, definition_version, unit, coverage_period,
         period_basis, missing_reason
"""


def fingerprint(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def generate(data):
    data = data.resolve(strict=True)
    database = data / "raw/platform" / DB_NAME
    if database.resolve(strict=True) != database:
        raise ValueError("Redirected team database")
    access = TeamAccess(access_path())
    account = principal()

    def authorize(db):
        if (read_users(access.path).get("local_principal") != account or not access.edition_allowed(data)
                or not can_read(db, data)):
            raise PermissionError("Coverage requires the enrolled operator and a current pinned display grant")
        return db.execute("SELECT release_id FROM research_runs ORDER BY seq DESC LIMIT 1").fetchone()[0]

    directory = database.parent
    target = directory / "bank_period_coverage.csv"
    receipt_path = target.with_suffix(".json")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        authorize(db)
        secure_directory(directory)
        with writer_lock(directory / "coverage.lock"):
            db.execute("BEGIN")
            release = authorize(db)
            source = Path(__file__).read_text(encoding="utf-8").encode("utf-8")
            key = {"release_id": release, "generator_sha256": hashlib.sha256(source).hexdigest()}
            if receipt_path.is_file() and target.is_file():
                receipt = json.loads(receipt_path.read_bytes())
                if all(receipt.get(k) == v for k, v in key.items()) and fingerprint(target) == receipt["csv_sha256"]:
                    db.commit()
                    if authorize(db) != release:
                        raise ValueError("Team release changed during coverage verification")
                    return {"status": "NO_CHANGE", **receipt}

            cursor = db.execute(QUERY)
            fields = [column[0] for column in cursor.description]
            # Stream all groups. Keep temporary SQLite data and the pending CSV inside
            # the operator process or the access-controlled directory.
            source_columns = [fields.index(name) for name in ("source_ids", "source_sha256s")]
            banks = set()
            available = missing = groups = 0
            pending = None
            try:
                with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=directory, delete=False) as out:
                    pending = Path(out.name)
                    writer = csv.writer(out, lineterminator="\n")
                    writer.writerow(fields)
                    for row in cursor:
                        # Order all contributing local provenance pins deterministically.
                        row = list(row)
                        for column in source_columns:
                            refs = row[column]
                            row[column] = " ".join(sorted(refs.split(","))) if refs else ""
                        writer.writerow(row)
                        banks.add(row[0])
                        available += row[-2]
                        missing += row[-1]
                        groups += 1
                db.commit()
                if authorize(db) != release:
                    raise ValueError("Team release changed during coverage calculation")
                receipt = {**key, "csv_sha256": fingerprint(pending), "banks": len(banks),
                           "available": available, "missing": missing, "groups": groups,
                           "audience": "authenticated_team_local_only",
                           "coverage_basis": "Counts of checked slots in supplied periods; no inferred quarters."}
                os.replace(pending, target)
                write_json(receipt_path, receipt)
            finally:
                if pending:
                    pending.unlink(missing_ok=True)
    return {"status": "UPDATED", **receipt}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps({"status": generate(args.data_dir)["status"]}))
