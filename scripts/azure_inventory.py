"""Measure approved public archives and aggregate the operator-local exclusions.

No private values, filenames, account secrets or Drive IDs are emitted. The tool
only reads storage. Run on the operator host with the public checkout and receipt.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import sqlite3

from scripts import azure_replay_archive as replay
from src.data_collection import azure_sync as blob


def counter(rows):
    """UTF-8 field payload, excluding delimiters, DB pages, indexes and WAL."""
    return sum(sum(len(str(v).encode("utf8")) for v in row.values() if v is not None) for row in rows)


def summarize_financial(db):
    # One pass over the local fact table. Only counts and aggregate lengths leave SQLite.
    group = """CASE WHEN resource='prices' AND code='volume' THEN 'volume'
                    WHEN resource='prices' AND code IN ('market_cap','market_cap_registered_proxy')
                         THEN 'market_cap'
                    ELSE resource END"""
    fields = [r[1] for r in db.execute("PRAGMA table_info(research_values)")]
    if set(fields) != {"resource","symbol","code","period","scope","definition_version","value",
                       "unit","missing_reason","source_id","published_at","record_sha"}:
        raise ValueError("Unexpected financial schema")
    size = "+".join("length(cast(coalesce(" + k + ",'') as blob))" for k in fields)
    stats = {}
    for group_id, count, missing, nbytes in db.execute(
            f"SELECT {group},count(value),count(*)-count(value),sum({size}) FROM research_values GROUP BY 1"):
        stats[group_id] = (count, missing, nbytes)
    return stats


def scan(data, backup_dir, service, dictionary_digest=None, since=None):
    data = data.resolve()
    rows = []
    def add(group, rights, storage, unit, local, remote, local_bytes, azure_bytes,
            status, evidence, *, new_files=0, new_bytes=0, **detail):
        rows.append(dict(group=group, rights=rights, location=storage, count_unit=unit,
                         local=local, azure=remote, local_bytes=local_bytes, azure_bytes=azure_bytes,
                         sync_status=status, evidence=evidence, new_files=new_files, new_bytes=new_bytes, **detail))

    primary = json.loads((data/"metadata/azure_publication.json").read_bytes())
    entries, excluded = blob.candidates(data.parent)
    manifest = blob.snapshot_bytes(entries)
    primary_sha = blob.sha(manifest)
    if primary["snapshot_sha256"] != primary_sha:
        raise ValueError("Local candidates differ from the verified public snapshot")
    remote_index = {}
    for container in blob.CONTAINERS:
        client = service.get_container_client(container)
        for item in client.list_blobs(name_starts_with=blob.PREFIX + "objects/", include=["metadata"]):
            remote_index[container, item.name.rsplit("/", 1)[1]] = item
    remote_manifest = service.get_blob_client("metadata", primary["manifest_blob"])
    if blob.verified_read(remote_manifest, primary_sha, len(manifest)) != manifest:
        raise ValueError("Serving manifest did not round-trip")
    public_groups = defaultdict(list)
    for entry in entries:
        path, container, sha = entry["path"], entry["container"], entry["sha256"]
        row = remote_index.get((container, sha))
        if not row or not blob.info_matches(row, sha, entry["size"]):
            raise ValueError("A serving object is absent or does not match its receipt")
        name = {"documents":"published_reports","raw-data":"official_api_raw"}.get(container, path.rsplit("/",1)[-1])
        public_groups[container, name].append(entry)
    for (container, name), files in sorted(public_groups.items()):
        sizes = {e["sha256"]:e["size"] for e in files}
        size = sum(sizes.values())
        rights = "PRIVATE_CLOUD_ALLOWED" if container in {"raw-data","documents"} else "PUBLIC_ALLOWED"
        add(name, rights, container + "/" + blob.PREFIX + "objects/", "distinct_files", len(sizes), len(sizes),
            size, size, "VERIFIED", "serving manifest + object SHA/size metadata", manifest_sha256=primary_sha)
    add("serving_manifest","PRIVATE_CLOUD_ALLOWED","metadata/" + primary["manifest_blob"],"files",
        1,1,len(manifest),len(manifest),"VERIFIED","SHA-256 download",sha256=primary_sha)
    # The current release also has relational tables. Count source business rows
    # separately from files. Sizes below use the same canonical field-byte basis.
    backup = json.loads((blob.ROOT/"docs/database/blob_publication.json").read_bytes())
    receipts = [q for q in backup_dir.glob("bizmath-*.json")
                if json.loads(q.read_bytes()).get("release_id") == backup["release_id"]]
    if len(receipts) != 1:
        raise ValueError("Need exactly one local backup manifest matching the approved release")
    system = json.loads(receipts[0].read_bytes())
    dump = backup_dir/system["file"]
    if blob.file_hash(dump) != system["sha256"] or system["sha256"] != backup["restored_dump_sha256"]:
        raise ValueError("Public database backup disagrees with Azure recovery receipt")
    sid = backup["bundle_sha256"]
    index_client = service.get_blob_client("metadata",f"database/release-manifests/{backup['release_id']}/{sid}.json")
    bundle = blob.verified_read(index_client, sid, 65536)
    index = json.loads(bundle)
    if (index["release_id"] != backup["release_id"] or len(index["files"])+1 != backup["verified_remote_objects"]
            or sum(f["bytes"] for f in index["files"])+len(bundle) != backup["bytes"]):
        raise ValueError("Backup index totals differ from verified cloud recovery")
    add("postgres_backup_and_catalog","PRIVATE_CLOUD_ALLOWED","processed/database/backups/ + metadata/database/",
        "files",backup["objects_including_manifest"],backup["verified_remote_objects"],backup["bytes"],backup["bytes"],
        "VERIFIED","Verified bundle SHA-256 + prior per-object restore",sha256=sid)
    economy = defaultdict(list)
    for name in ("mvp_observations","supporting_observations"):
        with (data/f"processed/{name}.csv").open(encoding="utf-8",newline="") as stream:
            for r in csv.DictReader(stream):
                economy[r["scope"]].append(r)
    if sum(len(rs) for rs in economy.values()) != system["tables"]["observations"]["rows"]:
        raise ValueError("Published observation counts differ")
    for name,rs in sorted(economy.items()):
        size=counter(rs)
        add(name+"_observations","PUBLIC_ALLOWED","PostgreSQL bizmath.observations + processed/","observations",
            len(rs),len(rs),size,size,"VERIFIED","Verified local and remote CSV partitions; UTF-8 field payload; database backup",
            sha256=system["tables"]["observations"]["sha256"])

    body, objects = replay.reviewed_package(data)
    pin = blob.sha(body)
    key = replay.MANIFESTS+pin+".json"
    receipt = service.get_blob_client("metadata",key)
    if blob.verified_read(receipt,pin,len(body)) != body:
        raise ValueError("Replay manifest differs from the reconstructed original")
    for sha,path in objects.items():
        prop = remote_index.get(("raw-data",sha))
        if not prop or not blob.info_matches(prop,sha,path.stat().st_size):
            raise ValueError("Incomplete replay archive")
    newly = [p for h,p in objects.items() if since and remote_index["raw-data",h].creation_time >= since]
    props = receipt.get_blob_properties()
    new_manifest = int(bool(since and props.creation_time >= since))
    add("economic_api_replay","PRIVATE_CLOUD_ALLOWED","raw-data/macro-industry/objects/ + metadata/"+key,
        "files",len(objects)+1,len(objects)+1,sum(p.stat().st_size for p in objects.values())+len(body),
        sum(p.stat().st_size for p in objects.values())+len(body),"VERIFIED","Exact replay and manifest SHA-256",
        sha256=pin,new_files=len(newly)+new_manifest,new_bytes=sum(p.stat().st_size for p in newly)+new_manifest*len(body))
    if dictionary_digest:
        dictionary=blob.ROOT/"data/metadata/indicator_dictionary.json"
        data_bytes=dictionary.read_bytes().replace(b"\r\n",b"\n")
        if blob.sha(data_bytes) != dictionary_digest:
            raise ValueError("Dictionary hash differs from reviewed edition")
        target=service.get_blob_client("metadata",f"{blob.PREFIX}objects/{dictionary_digest}")
        current=blob.verified_read(target,dictionary_digest,len(data_bytes))
        if current!=data_bytes: raise ValueError("Metadata readback differs")
        is_new=int(bool(since and target.get_blob_properties().creation_time>=since))
        add("indicator_dictionary","PUBLIC_ALLOWED","metadata/"+target.blob_name,"definitions",len(json.loads(current)),
            len(json.loads(current)),len(current),len(current),"VERIFIED","SHA-256 cloud readback",sha256=dictionary_digest,
            new_files=is_new,new_bytes=is_new*len(current))
    held="Source grant for the pinned edition covers local use only; content excluded from cloud allowlists"
    db=(data/"raw/platform/team/bizmath-research.sqlite3").as_uri()+"?mode=ro"
    with sqlite3.connect(db,uri=True) as conn:
        for resource,(valid,missing,size) in sorted(summarize_financial(conn).items()):
            add(resource,"LOCAL_ONLY","local research_values","non_null_facts",valid,0,size,0,"RIGHTS_BLOCKED",
                held,missing_slots=missing,size_basis="UTF-8 field bytes for all slots, including NULL cases")
        bench=[dict(zip([c[1] for c in conn.execute("pragma table_info(research_benchmarks)")],row))
               for row in conn.execute("select * from research_benchmarks")]
        add("benchmarks","LOCAL_ONLY","local research_benchmarks","observations",len(bench),0,counter(bench),0,
            "RIGHTS_BLOCKED",held)
    if any(system["tables"][t]["rows"] for t in ("financial_facts","benchmarks","financial_quality")):
        raise ValueError("Public release now includes financial data. Review the rights matrix.")
    drive = defaultdict(lambda: [0,{}])
    for m in sorted((data/"raw/team_drive").glob("*/manifest.json")):
        for f in json.loads(m.read_bytes())["files"].values():
            mime=f.get("mimeType")
            if f.get("trashed") or mime not in {"application/pdf","text/markdown"}:
                continue
            category="financial_pdf" if mime=="application/pdf" else "financial_ocr"
            drive[category][0]+=1
            sha=f.get("sha256Checksum","")
            if not blob.DIGEST.fullmatch(sha):continue
            path=m.parent/"objects"/sha
            if path.is_file():
                if blob.file_hash(path)!=sha or path.stat().st_size!=int(f["size"]):
                    raise ValueError("Drive binary checksum or size disagrees with the manifest")
                drive[category][1][sha]=path.stat().st_size
    for name,(references,sizes) in sorted(drive.items()):
        add(name,"LOCAL_ONLY","local team_drive","verified_files",len(sizes),0,sum(sizes.values()),0,"RIGHTS_BLOCKED",
            held,references=references,unverified_references=references-len(sizes))
    folders = [
        ("sbv_json","raw/sbv_exports/research/*/objects/*","LOCAL_ONLY","Historical research via the public download UI"),
        ("sbv_pdf","raw/sbv_pdf_research/objects/*.pdf","LOCAL_ONLY","Private research including archived dataset 22"),
        ("document_conversions","raw/reports/converted/*/*.json","LOCAL_ONLY","Full page text and third-party content remain local"),
        ("wdi_vintage_raw","raw/wdi-vintages/objects/*","LOCAL_ONLY","Only source 57 coverage and citation metadata are cleared"),
        ("legacy","legacy/**/*","UNKNOWN","Preserved history; missing per-payload grants"),
    ]
    for name,pattern,rights,reason in folders:
        files=[p for p in data.glob(pattern) if p.is_file()]
        add(name,rights,"local only","files",len(files),0,sum(p.stat().st_size for p in files),0,"HELD",reason)
    research = data/"raw/sbv_exports/research/observations.csv"
    if research.is_file():
        with research.open(encoding="utf-8", newline="") as stream:
            observations=sum(1 for _ in csv.DictReader(stream))
        add("sbv_research_view","LOCAL_ONLY","local research CSV","observations",observations,0,
            research.stat().st_size,0,"HELD","Merged research view; historical local download only")
    pdf_facts=data/"raw/sbv_pdf_research/observations.json"
    if pdf_facts.is_file():
        add("sbv_pdf_extraction","LOCAL_ONLY","local research JSON","facts",
            len(json.loads(pdf_facts.read_bytes())),0,pdf_facts.stat().st_size,0,"HELD",
            "Local extraction; some resulting records also occur in the merged view")
    held_meta=data/"metadata/sbv_research_coverage.csv"
    with held_meta.open(encoding="utf-8",newline="") as stream:
        add("sbv_research_diagnostics","LOCAL_ONLY","local research inventory","series",sum(1 for _ in csv.DictReader(stream)),
            0,held_meta.stat().st_size,0,"HELD","Unreviewed diagnostic payload; the approved public inventory already includes aggregate coverage")
    # Only report the additional historical calendar when the audited version is present.
    history=data/"metadata/historical_coverage.csv"
    history_sha=blob.file_hash(history)
    history_prop=remote_index.get(("metadata",history_sha))
    with history.open(encoding="utf-8",newline="") as stream:
        count=sum(1 for _ in csv.DictReader(stream))
    present=bool(history_prop and blob.info_matches(history_prop, history_sha, history.stat().st_size))
    is_new=int(bool(present and since and history_prop.creation_time>=since))
    add("historical_coverage","PUBLIC_ALLOWED","metadata/"+blob.PREFIX+"objects/"+history_sha,
        "series",count,count if present else 0,history.stat().st_size,history.stat().st_size if present else 0,
        "VERIFIED" if present else "PENDING","Projection of published inventory with validated native missing periods",
        sha256=history_sha,new_files=is_new,new_bytes=is_new*history.stat().st_size)
    return {"as_of_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "count_new_since_utc":since.isoformat() if since else None,
            "public_release":backup["release_id"],"serving_manifest":primary_sha,
            "recovery_schema":system["schema_version"],"groups":rows,
            "note":"Groups may reference the same object. Relational group bytes count field payload, not DB pages. "
                   "Public object storage is private. Historical physical totals must not be added across groups."}


def team_census(data, service, since):
    """Count the private editions actually committed, without exporting private rows or identifiers."""
    from psycopg import sql
    from scripts.team_finance_coverage import db_login, PREFIX as finance_prefix, RECEIPT
    from src.data_collection.financial_archive import PREFIX as drive_prefix
    drive = json.loads((data / "raw/pipeline/drive_cloud_catalog/verified.json").read_bytes())
    finance = json.loads((data / RECEIPT).read_bytes())
    census = {}
    public_profile = "WRITE" if os.getenv("BIZMATH_POSTGRES_WRITE_DSN") else "READ"
    for role, schemas in ((public_profile, ["bizmath", "bizmath_metadata"]),
                          ("TEAM_METADATA", ["bizmath_metadata", "bizmath_team_drive", "bizmath_team_finance"])):
        with db_login(role) as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout='8s'")
            for schema, table in db.execute("SELECT table_schema,table_name FROM information_schema.tables "
                    "WHERE table_schema=ANY(%s) AND table_type='BASE TABLE' ORDER BY 1,2", (schemas,)).fetchall():
                statement = sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(table))
                census[f"{schema}.{table}"] = db.execute(statement).fetchone()[0]
            if role == "TEAM_METADATA":
                edition = db.execute("SELECT manifest FROM bizmath_team_finance.editions WHERE manifest_sha=%s",
                                     (finance["manifest_sha256"],)).fetchone()[0]
                files = edition["objects"]
                available = db.execute("SELECT count(*),sum(available),sum(missing) FROM bizmath_team_finance.coverage "
                    "WHERE digest=ANY(%s)", ([f["sha256"] for f in files],)).fetchone()
                if tuple(map(int, available)) != (sum(f["rows"] for f in files), edition["available_slots"], edition["missing_slots"]):
                    raise ValueError("Coverage fact counts disagree")
                n = db.execute("SELECT cardinality(items) FROM bizmath_team_drive.edition WHERE snapshot=%s",
                               (drive["snapshot"],)).fetchone()[0]
                if n != drive["rows"]:
                    raise ValueError("Drive edition count disagrees")
    if not {"bizmath.observations", "bizmath_metadata.indicator_definition",
            "bizmath_team_drive.item_version", "bizmath_team_finance.coverage"} <= census.keys():
        raise ValueError("Incomplete PostgreSQL table visibility")
    finance_paths = [(finance_prefix + "manifests/" + finance["manifest_sha256"] + ".json", finance["manifest_sha256"])]
    finance_paths.extend((finance_prefix + "objects/" + f["sha256"] + ".csv", f["sha256"]) for f in files)
    drive_paths = [(drive_prefix + "directory/" + drive["snapshot"] + ".json", drive["snapshot"])]
    snapshots = {}
    for name, paths, digest, count in (("finance_coverage", finance_paths, finance["manifest_sha256"], int(available[0])),
                                       ("drive_directory", drive_paths, drive["snapshot"], n)):
        sizes = []
        for path, h in paths:
            props = service.get_blob_client("metadata", path).get_blob_properties()
            if (props.metadata or {}).get("sha256") != h:
                raise ValueError("Content-addressed object disagrees with its receipt")
            sizes.append((props.size, bool(since and props.creation_time >= since)))
        snapshots[name] = dict(sha256=digest, edition_rows=count, files=len(paths), bytes=sum(b for b,_ in sizes),
                               new_files=sum(f for _,f in sizes), new_bytes=sum(b for b,f in sizes if f))
    totals = {}
    for container in blob.CONTAINERS:
        sizes = [item.size for item in service.get_container_client(container).list_blobs()]
        totals[container] = {"current_blobs": len(sizes), "logical_bytes": sum(sizes)}
    local_files = [p.stat().st_size for p in data.rglob("*") if p.is_file()]
    return {"local_data_tree": {"files": len(local_files), "logical_bytes": sum(local_files)},
            "current_blobs_by_container": totals, "postgres_rows_by_visible_table": census,
            "visible_rows_in_four_schemas": sum(census.values()),
            "includes_writer_receipts": public_profile == "WRITE",
            "team_editions": snapshots, "drive_files": drive["files"], "drive_subfolders": drive["folders"],
            "available_financial_slots": int(available[1]), "missing_financial_slots": int(available[2])}


def historical_metadata(data, inventory_sha):
    """Match cleared fields and independently reproduce the reported native-period gaps."""
    history=data/"metadata/historical_coverage.csv"
    inventory=data/"metadata/indicator_inventory.csv"
    if blob.file_hash(inventory)!=inventory_sha:
        raise ValueError("Inventory differs from the public serving manifest")
    with inventory.open(encoding="utf8",newline="") as stream:
        approved={r["Indicator Code"]:r for r in csv.DictReader(stream)}
    from src.data_collection.historical_coverage import report
    gaps = {r["Indicator Code"]: r["Missing Periods"] for r in report(data, approved.values())}
    with history.open(encoding="utf8",newline="") as stream:
        reader=csv.DictReader(stream)
        fields=reader.fieldnames or []
        if len(fields)!=len(set(fields)) or "Missing Periods" not in fields:
            raise ValueError("Unexpected calendar schema")
        seen=set()
        for row in reader:
            code=row["Indicator Code"]
            if (not code or code not in approved or code in seen
                    or any(k not in approved[code] or v!=approved[code][k]
                           for k,v in row.items() if k!="Missing Periods")):
                raise ValueError("Historical metadata contains unreviewed content")
            if row["Missing Periods"] != gaps[code]:
                raise ValueError("Historical gaps differ from the reproducible calendar")
            if any(not re.fullmatch(r"[12][0-9]{3}(?:-Q[1-4]|-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?)?", p)
                   for p in row["Missing Periods"].split()):
                raise ValueError("Invalid native period in historical coverage")
            seen.add(code)
    if seen!=set(approved):raise ValueError("Historical inventory identifiers differ")
    return history.read_bytes(),len(seen)


def metadata_sync(service, kind, expected, *, apply=False, data=None):
    """Inspect the exact, reviewed item on every run before permitting a create."""
    if kind=="dictionary":
        from src.platform_data.indicator_dictionary import validate_catalog
        payload=(blob.ROOT/"data/metadata/indicator_dictionary.json").read_bytes().replace(b"\r\n",b"\n")
        records=json.loads(payload)
        validate_catalog(records)
        count=len(records)
    elif kind=="historical-coverage" and data is not None:
        publication=json.loads((data/"metadata/azure_publication.json").read_bytes())
        manifest=blob.verified_read(service.get_blob_client("metadata",publication["manifest_blob"]),
                                    publication["snapshot_sha256"],blob.MAX_SNAPSHOT_BYTES)
        rows=[r for r in json.loads(manifest)["files"] if r["path"]=="data/metadata/indicator_inventory.csv"]
        if len(rows)!=1:raise ValueError("Missing approved inventory in current serving manifest")
        payload,count=historical_metadata(data,rows[0]["sha256"])
    else:
        raise ValueError("Select a reviewed metadata artifact and its data root")
    sha=blob.sha(payload)
    if sha!=expected or len(payload)>1024*1024:
        raise ValueError("Catalog differs from the reviewed digest or byte envelope")
    target=service.get_blob_client("metadata",f"{blob.PREFIX}objects/{sha}")
    exists=target.exists()
    if exists and not blob.info_matches(target.get_blob_properties(),sha,len(payload)):
        raise ValueError("Conflicting metadata object at the content-addressed path")
    created=False
    if apply:
        if not exists:
            created=blob.put(target,payload,sha)
        if blob.verified_read(target,sha,len(payload))!=payload:
            raise ValueError("Metadata readback differs")
    return {"blob":"metadata/"+target.blob_name,"sha256":sha,"kind":kind,"rows":count,
            "bytes":len(payload),"pending_bytes":0 if exists else len(payload),"created":created,
            "readback":apply}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest="action",required=True)
    inventory=cmd.add_parser("inventory",help="Replay the public-release baseline. Use scripts.private_migration_readback for current private editions.")
    inventory.add_argument("--data-dir",type=Path,required=True)
    inventory.add_argument("--backup-dir",type=Path,required=True)
    inventory.add_argument("--output",type=Path,required=True)
    inventory.add_argument("--since",type=datetime.fromisoformat)
    inventory.add_argument("--dictionary-sha256")
    inventory.add_argument("--include-team", action="store_true", help="Add the private edition and physical storage counts using both read profiles")
    metadata=cmd.add_parser("metadata",help="Plan or apply an independently reviewed metadata delta")
    metadata.add_argument("kind",choices=("dictionary","historical-coverage"))
    metadata.add_argument("--sha256",required=True)
    metadata.add_argument("--data-dir",type=Path)
    metadata.add_argument("--apply-reviewed",action="store_true")
    args=parser.parse_args()
    if args.action=="metadata":
        with blob.connect(("metadata",)) as storage:
            print(json.dumps(metadata_sync(storage,args.kind,args.sha256,apply=args.apply_reviewed,data=args.data_dir)))
    else:
        if args.since is not None and args.since.tzinfo is None:
            parser.error("--since requires a UTC offset")
        with blob.connect() as storage:
            result=scan(args.data_dir,args.backup_dir,storage,args.dictionary_sha256,args.since)
            if args.include_team:
                result["census"] = team_census(args.data_dir.resolve(), storage, args.since)
        from src.data_collection.macro_http import atomic_write
        atomic_write(args.output,(json.dumps(result,ensure_ascii=False,indent=2)+"\n").encode("utf8"))
        print(json.dumps({"groups":len(result["groups"]),"release_id":result["public_release"]}))
