"""Restore reviewed ancillary structured records from the private Blob edition to PostgreSQL."""
import argparse
import json
from pathlib import Path, PurePosixPath

from scripts import private_data_archive as archive
from scripts.postgres_catalog import parse_records
from scripts.private_sbv import canonical, private_policy
from scripts.team_finance_coverage import db_login
from src.data_collection import azure_sync as az
from src.data_collection.macro_http import write_json, writer_lock

STATE = "raw/pipeline/private_supplements/verified.json"
EXACT = {"metadata/report_review_queue.csv", "metadata/sbv_research_coverage.csv",
         "raw/platform/team/bank_period_coverage.csv", "raw/platform/team/research_coverage.json",
         "raw/sbv_pdf_research/catalog.json", "raw/sbv_pdf_research/review.json",
         "raw/pipeline/statement_inbox/current.json", "raw/sbv_exports/research/backfill_2015_result.json"}


def selected(path):
    return path in EXACT or (path.startswith("legacy/") and PurePosixPath(path).suffix in {".csv", ".json"})


def unpack(path, raw):
    if path.endswith(".csv"):
        layout, rows = parse_records("csv", raw)
        return layout, [row[2] for row in rows]
    value = json.loads(raw)
    if isinstance(value, list):
        return {"kind": "list"}, value
    if isinstance(value, dict):
        return {"kind": "mapping"}, [{"key": k, "value": v} for k, v in value.items()]
    raise ValueError("Expected a structured JSON document")


def synchronize(data, scheduled=False):
    from psycopg.types.json import Jsonb

    state = data / STATE
    policy = private_policy(("sbv_research", "source_evidence", "financial_facts", "supporting"))
    with writer_lock(state.with_suffix(".lock")):
        blob_receipt = json.loads((data / archive.STATE).read_bytes())
        prior = json.loads(state.read_bytes()) if state.exists() else {}
        if scheduled and prior.get("archive") == blob_receipt["manifest"] and prior.get("policy") == policy:
            return {"status": "NO_CHANGE", "inserted": 0, **prior}
        digest = blob_receipt["manifest"]
        with az.connect() as store:
            manifest = json.loads(az.verified_read(store.get_blob_client("metadata", archive.PREFIX+"manifests/"+digest+".json"),
                                                  digest, blob_receipt["manifest_bytes"]))
            files = {row["path"]: row["sha256"] for row in manifest["files"] if selected(row["path"])}
            if not files:
                raise ValueError("No supplemental sources selected")
            edition = az.sha(canonical([1, policy, files]))
            inserted = 0
            with db_login("WRITE") as db:
                db.execute("SET LOCAL search_path=bizmath_team_research,pg_catalog")
                db.execute("SET LOCAL lock_timeout='8s'")
                db.execute("SELECT pg_advisory_xact_lock(1677012842)")
                previous = db.execute("SELECT edition FROM supplement_current WHERE singleton").fetchone()
                if previous and previous[0] not in (edition, prior.get("edition")):
                    raise ValueError("Unexpected supplemental archive predecessor")
                records = 0
                for path, h in sorted(files.items()):
                    stored = db.execute("SELECT records FROM supplement_source WHERE digest=%s", (h,)).fetchone()
                    if stored is None:
                        spec = manifest["objects"][h]
                        raw = az.verified_read(store.get_blob_client(spec["container"], spec["blob"]),h,spec["bytes"])
                        layout, rows = unpack(path, raw)
                        db.execute("INSERT INTO supplement_source VALUES (%s,%s,%s,%s)",
                                   (h, PurePosixPath(path).suffix[1:], Jsonb(layout), len(rows)))
                        with db.cursor().copy("COPY supplement_record(digest,ordinal,body) FROM STDIN") as cp:
                            for i, row in enumerate(rows):
                                cp.write_row((h, i, Jsonb(row)))
                        saved = [r[0] for r in db.execute("SELECT body FROM supplement_record WHERE digest=%s ORDER BY ordinal",(h,))]
                        if canonical(saved) != canonical(rows):
                            raise ValueError("Supplemental record readback differs")
                        inserted += len(rows)
                        records += len(rows)
                    else:
                        records += stored[0]
                    db.execute("INSERT INTO supplement_file VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", (edition,path,h))
                db.execute("INSERT INTO supplement_current VALUES (true,%s) ON CONFLICT (singleton) "
                           "DO UPDATE SET edition=excluded.edition WHERE supplement_current.edition<>excluded.edition",(edition,))
                if db.execute("SELECT count(*) FROM supplemental_archive").fetchone()[0] != records:
                    raise ValueError("Incomplete supplemental edition")
        result = {"archive": digest, "policy": policy, "edition": edition, "files":len(files),
                  "unique_sources":len(set(files.values())), "records":records}
        if prior != result:
            write_json(state,result)
        return {"status":"UPDATED" if not previous or previous[0] != edition else "NO_CHANGE","inserted":inserted,**result}


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("install","sync"))
    cli.add_argument("--data-dir",type=Path)
    a=cli.parse_args()
    if a.action == "install":
        private_policy("source_evidence")
        with db_login("ADMIN") as db:
            db.execute("SET LOCAL lock_timeout='4s'")
            db.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf8"))
    elif a.data_dir:
        print(json.dumps(synchronize(a.data_dir.resolve(strict=True))))
    else:
        cli.error("sync requires --data-dir")
