"""Install and project the authenticated research API companion tables on PostgreSQL."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from scripts.team_finance_coverage import db_login


# All identifiers are static application constants. Each projection retains source order and NULLs.
TABLES = {
    "research_sources": ("ui_sources", "id,source_sha256,source_url,sources_json", "id"),
    "research_screen_periods": ("ui_periods", "symbol,fiscal_period,price_date", "symbol"),
    "research_reports": ("ui_reports", "document_id,version,title,publisher,report_type,reference_period,"
                         "publication_date,source_url,rights_status,symbol", "document_id,version"),
    "research_runs": ("ui_run", 'seq,release_id,created_at,changed_resources,changed_rows,"authorization"' , "seq"),
}

SENSITIVE = re.compile(r"(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY|GOCSPX-[A-Za-z0-9_-]{12,}|"
                       r"AccountKey=[A-Za-z0-9+/=]{24,}|[?&](?:access_token|sig|client_secret)=[^& ]+|"
                       r"https?://[^/ ]+:[^/ ]+@|postgres(?:ql)?://[^/ ]+:[^/ ]+@)")


def fingerprint(rows):
    digest = hashlib.sha256()
    for row in rows:
        text = json.dumps(tuple(row), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if SENSITIVE.search(text):
            raise ValueError("A companion row contains credential-like material")
        digest.update((text + "\n").encode("utf8"))
    return digest.hexdigest()


def stage_aux(db, local, edition):
    """Call inside the value publisher's SQLite read snapshot and PostgreSQL write transaction."""
    if local.execute("SELECT release_id FROM research_runs ORDER BY seq DESC LIMIT 1").fetchone()[0] != edition:
        raise ValueError("Research UI sources and financial edition disagree")
    result = {}
    for name, (table, fields, order) in TABLES.items():
        rows = local.execute(f"SELECT {fields} FROM {name} ORDER BY {order}").fetchall()
        sha = fingerprint(rows)
        target = "bizmath_team_finance." + table
        existing = db.execute("SELECT rows FROM bizmath_team_finance.ui_slice WHERE name=%s AND sha256=%s",
                              (name, sha)).fetchone()
        if existing:
            if existing[0] != len(rows):
                raise ValueError("Immutable UI slice count differs")
        else:
            with db.cursor().copy(f"COPY {target}(digest,{fields}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row((sha, *row))
            served = db.execute(f"SELECT {fields} FROM {target} WHERE digest=%s ORDER BY {order}", (sha,))
            if fingerprint(served) != sha:
                raise ValueError("Research UI metadata readback differs")
            db.execute("INSERT INTO bizmath_team_finance.ui_slice VALUES(%s,%s,%s)", (name, sha, len(rows)))
        db.execute("INSERT INTO bizmath_team_finance.ui_binding VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                   (edition, name, sha))
        saved = db.execute("SELECT sha256 FROM bizmath_team_finance.ui_binding WHERE edition=%s AND name=%s",
                           (edition, name)).fetchone()
        if not saved or saved[0] != sha:
            raise ValueError("The same edition has conflicting UI metadata")
        result[name] = {"rows": len(rows), "sha256": sha, "inserted": 0 if existing else len(rows)}
    return result


def install(api_views=False):
    with db_login("ADMIN") as db:
        db.execute("SET LOCAL lock_timeout='4s'")
        db.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf8"))
        if not api_views:
            return
        for name, (table, fields, _) in TABLES.items():
            columns = ",".join("v." + field for field in fields.split(","))
            db.execute(f"CREATE OR REPLACE VIEW bizmath_team_finance.{name} AS SELECT {columns} "
                       f"FROM bizmath_team_finance.{table} v JOIN bizmath_team_finance.ui_binding b "
                       f"ON b.name='{name}' AND b.sha256=v.digest JOIN bizmath_team_finance.finance_current cur "
                       "ON cur.edition=b.edition")
        db.execute(Path(__file__).with_name("research_cloud_api.sql").read_text(encoding="utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-views", action="store_true", help="Install API views after the financial schema is installed")
    install(parser.parse_args().api_views)
