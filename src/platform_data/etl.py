"""Load a verified release into SQLite in one transaction. Keep private archives out of this boundary."""
import csv
import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .db import connection, migrate
from src.data_collection.pipeline_release import VIEWS

DIGEST = re.compile(r"[0-9a-f]{64}")
PUBLIC_FILES = (*VIEWS, "metadata/document_catalog.csv", "metadata/indicator_inventory.csv",
                "metadata/series_freshness.csv", "metadata/source_review.json", "metadata/banks.json",
                "metadata/bank_master.csv")

def digest(value):
    return hashlib.sha256(value).hexdigest()

def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

def rows(payload):
    return csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))

def public_url(value):
    parts = urlsplit(value or "")
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    return value

def load_inputs(data):
    data = Path(data)
    home = data / "raw/pipeline"
    current = home / "current.json"
    if current.exists():
        key = json.loads(current.read_bytes())["snapshot"]
        if not DIGEST.fullmatch(key):
            raise ValueError("Invalid release pointer")
        payload = (home / "releases" / (key + ".json")).read_bytes()
        if digest(payload) != key:
            raise ValueError("Release manifest checksum mismatch")
        manifest = json.loads(payload)
        if manifest.get("schema_version") != 1 or not manifest.get("validation"):
            raise ValueError("Unverified release manifest")
        hashes = manifest["files"]
        from_archive = True
    else:
        receipt = json.loads((data / "metadata/azure_publication.json").read_bytes())
        hashes = {name: receipt["views"][layer]["sha256"] for layer,name in zip(("mvp","supporting"), VIEWS)}
        from_archive = False
    contents = {}
    for name in PUBLIC_FILES:
        sha = hashes.get(name)
        if sha is not None and not DIGEST.fullmatch(sha):
            raise ValueError("Invalid input checksum")
        path = home / "objects" / sha if from_archive and sha else data / name
        # Bank master is software-maintained and can be newer than a restored data snapshot.
        if name in {"metadata/bank_master.csv", "metadata/banks.json", "metadata/source_review.json"} and (not path.is_file() or from_archive):
            path = Path(__file__).resolve().parents[2] / "data" / name
        payload = path.read_bytes()
        if sha and digest(payload) != sha:
            raise ValueError("Publication checksum mismatch for " + name)
        # Git may check out the team symbol configuration with CRLF. Source evidence
        # and publisher-issued bytes above are still verified verbatim.
        contents[name] = payload.replace(b"\r\n", b"\n") if name == "metadata/banks.json" else payload
    return contents

def observation(r, layer, catalog):
    doc = catalog.get((r["document_id"],r["document_version"]), {})
    source = r["source"] or doc.get("publisher")
    sha = r["raw_sha256"] or r["sha256"]
    value = float(r["value"])
    if (not source or not math.isfinite(value) or r["validation_status"] != "validated"
            or not sha.split() or not all(DIGEST.fullmatch(item) for item in sha.split())
            or not r["unit"] or not r["source_url"].split() or not all(public_url(url) for url in r["source_url"].split())
            or r["scope"] not in {"macro","banking_system"}):
        raise ValueError(f"Invalid released observation {r['code']} {r['period']}")
    row = dict(code=r["code"], period=r["period"], value=value, unit=r["unit"], frequency=r["frequency"],
               scope=r["scope"], source=source, source_url=r["source_url"], validation_status=r["validation_status"],
               layer=layer, published_at=r["published_at"] or r["publication_date"] or None, retrieved_at=r["retrieved_at"] or None,
               raw_sha256=sha, locator=r["source_locator"] or r["field_reference"], rights_url=public_url(r["rights_url"]))
    row["record_sha"] = digest(canonical(row).encode())
    return row

def reconcile(db, table, keys, incoming, seq):
    # Table and column names below come only from internal adapters.
    present = {tuple(r[k] for k in keys):dict(r) for r in db.execute("SELECT * FROM " + table)}
    seen = set()
    count = 0
    for rec in incoming:
        key = tuple(rec[k] for k in keys)
        if key in seen:
            raise ValueError("Duplicate key in " + table + ": " + repr(key))
        seen.add(key)
        old = present.get(key)
        if old == rec:
            continue
        if old:
            db.execute("INSERT INTO revisions(release_seq,resource,record_key,previous_record) VALUES(?,?,?,?)",
                       (seq,table,canonical(key),canonical(old)))
        columns = list(rec)
        change = ",".join(c+"=excluded."+c for c in columns if c not in keys)
        sql = (f"INSERT INTO {table}("+",".join(columns)+") VALUES("+",".join("?" for c in columns)+
               ") ON CONFLICT("+",".join(keys)+") DO UPDATE SET "+change)
        db.execute(sql, list(rec.values()))
        count += 1
    where = " AND ".join(k+"=?" for k in keys)
    for key in present.keys() - seen:
        db.execute("INSERT INTO revisions(release_seq,resource,record_key,previous_record) VALUES(?,?,?,?)",
                   (seq,table,canonical(key),canonical(present[key])))
        db.execute("DELETE FROM "+table+" WHERE "+where,key)
        count += 1
    return count

def sync(data_dir, db_path):
    migrate(db_path)
    with connection(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA defer_foreign_keys=ON")
        files = load_inputs(data_dir)
        fingerprints = {k:digest(v) for k,v in files.items()}
        from .financial_release import approved_release
        finance = approved_release(data_dir)
        fingerprints["finance_publication"] = finance.fingerprint
        release_id = digest(canonical(fingerprints).encode())
        prev = db.execute("SELECT * FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
        if prev and prev["release_id"] == release_id:
            return {"status":"NO_CHANGE","release_id":release_id,"changed_rows":0}
        prior = json.loads(prev["inputs_json"]) if prev else {}
        changed = {k for k in fingerprints if fingerprints[k]!=prior.get(k)}
        now = datetime.now(timezone.utc).isoformat()
        seq = db.execute("INSERT INTO releases(release_id,created_at,inputs_json,changed_resources,changed_rows) VALUES(?,?,?,?,0)",
                         (release_id,now,canonical(fingerprints),"[]")).lastrowid
        changes = {}
        def put(table, keys, records):
            n = reconcile(db,table,keys,records,seq)
            if n:
                changes[table] = n
        banks, master = PUBLIC_FILES[-2:]
        if changed & {banks,master}:
            symbols = json.loads(files[banks])["banks"]
            items = list(rows(files[master]))
            if len(symbols)!=27 or set(symbols)!={i["symbol"] for i in items}:
                raise ValueError("Bank master does not match approved universe")
            put("banks",["symbol"],(dict(symbol=i["symbol"],bank_id=i["bank_id"],name=None,
                  source_url=None,metadata=canonical({"subindustry":i["subindustry"]})) for i in items))
        documents, inventory, freshness, sources = PUBLIC_FILES[2:6]
        catalog = {(r["document_id"],r["version"]):r for r in rows(files[documents])}
        if documents in changed:
            cols = ("document_id","version","title","publisher","report_type","reference_period","publication_date","rights_status")
            put("reports",["document_id","version"],({**{k:r[k] for k in cols},"source_url":public_url(r["source_url"])}
                for r in rows(files[documents]) if public_url(r["source_url"])))
        if changed.intersection((*VIEWS,inventory,freshness,documents)):
            obs = [observation(r,layer,catalog) for layer,name in zip(("mvp","supporting"),VIEWS) for r in rows(files[name])]
            if not obs:
                raise ValueError("Empty published dataset")
            inv = {r["Indicator Code"]:r for r in rows(files[inventory])}
            fresh = {r["code"]:r for r in rows(files[freshness])}
            defs = {}
            for r in obs:
                code = r["code"]
                i,f = inv[code],fresh[code]
                desc = dict(code=code,name=i["Indicator Name"],category=i["Category"],frequency=r["frequency"],unit=r["unit"],
                            freshness_status=f["freshness_status"],latest_reference_period=f["latest_reference_period"],source=r["source"])
                if code in defs and desc!=defs[code]:
                    raise ValueError("Conflicting definitions for "+code)
                defs[code]=desc
            put("indicators",["code"],defs.values())
            if changed.intersection((*VIEWS,documents)):
                put("observations",["code","period"],obs)
        if changed.intersection((sources, freshness, inventory)):
            specs=json.loads(files[sources])["operational_sources"]["sources"]
            telemetry={r["code"]:r for r in rows(files[freshness])}
            series=list(rows(files[inventory]))
            health=[]
            for key,spec in specs.items():
                sel=spec.get("selector",{})
                matching=[telemetry[i["Indicator Code"]] for i in series if i["Indicator Code"] in telemetry and
                          (i["Indicator Code"] in sel.get("codes",[]) or i["Source"] in sel.get("sources",[]) or
                           (sel.get("code_prefix") and i["Indicator Code"].startswith(sel["code_prefix"])))]
                statuses=sorted({r["freshness_status"] for r in matching if r["freshness_status"]})
                health.append(dict(source_id=key,provider=spec["provider"],mode=spec["mode"],role=spec["role"],
                                   publication_schedule=spec.get("publication_schedule"),
                                   last_successful_check=max((r["last_successful_fetch"] for r in matching if r["last_successful_fetch"]),default=None),
                                   health=" / ".join(statuses) or "UNVERIFIED"))
            put("source_health",["source_id"],health)
        if "finance_publication" in changed:
            finance.apply(put)
        count=sum(changes.values())
        resources = set(changes)
        if "observations" in resources:
            resources.update(("industry","periods"))
        if "indicators" in resources:
            resources.add("freshness")
        if "financial_facts" in resources:
            resources.update(("reports","financials","prices","actions","shares","quotes","ratios","valuations","valuation-windows","screener","compare"))
        if "financial_quality" in resources:
            resources.add("financial-quality")
        if "source_health" in resources:
            resources.add("source-health")
        db.execute("UPDATE releases SET changed_resources=?,changed_rows=? WHERE seq=?",(canonical(sorted(resources)),count,seq))
        db.commit()
        return {"status":"UPDATED","release_id":release_id,"changed_rows":count,"resources":changes}
