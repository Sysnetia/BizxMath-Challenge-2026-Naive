"""Back up and restore-test the three versioned private research schemas.

Requires pg_dump/pg_restore matching the Azure server major, an authorized admin
session for read-only snapshot export, the existing private Blob identity and
a private, operator-owned backup directory outside the repository. Publication
requires a clean password-protected loopback restore with the pinned public schema.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from scripts.postgres_finance_facts import private_policy
from scripts.team_finance_coverage import db_login
from src.data_collection import azure_sync
from src.data_collection.macro_http import write_json, writer_lock
from src.platform_data.postgres_backup import file_sha, pg_tool
from src.platform_data.private_store import secure_directory

SCHEMAS = ("bizmath_team_drive", "bizmath_team_finance", "bizmath_team_research")
PREFIX = "macro-industry/private-research-backups/v1/"
LIMIT = 64 * 1024 * 1024


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inventory(db):
    tables = db.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname=ANY(%s) ORDER BY 1,2",
                        (list(SCHEMAS),)).fetchall()
    if {s for s, _ in tables} != set(SCHEMAS):
        raise ValueError("Private schema missing")
    counts = {}
    for schema, name in tables:
        query = sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(name))
        counts[schema + "." + name] = db.execute(query).fetchone()[0]
    columns = db.execute("SELECT table_schema,table_name,column_name,data_type,is_nullable,column_default "
                         "FROM information_schema.columns WHERE table_schema=ANY(%s) ORDER BY 1,2,ordinal_position",
                         (list(SCHEMAS),)).fetchall()
    views = db.execute("SELECT schemaname,viewname,definition FROM pg_views WHERE schemaname=ANY(%s) ORDER BY 1,2",
                       (list(SCHEMAS),)).fetchall()
    indexes = db.execute("SELECT schemaname,tablename,indexname,indexdef FROM pg_indexes WHERE schemaname=ANY(%s) "
                         "ORDER BY 1,2,3", (list(SCHEMAS),)).fetchall()
    editions = {
        "finance": db.execute("SELECT c.edition,e.manifest_sha256 FROM bizmath_team_finance.finance_current c "
                              "JOIN bizmath_team_finance.finance_edition e USING(edition)").fetchall(),
        "coverage": db.execute("SELECT manifest_sha FROM bizmath_team_finance.editions ORDER BY 1").fetchall(),
        "drive": db.execute("SELECT snapshot FROM bizmath_team_drive.edition ORDER BY 1").fetchall(),
        "sbv": db.execute("SELECT edition FROM bizmath_team_research.sbv_current").fetchall(),
        "finance_shards": db.execute("SELECT digest FROM bizmath_team_finance.finance_shard ORDER BY 1").fetchall(),
        "drive_archive": db.execute("SELECT sha256 FROM bizmath_team_drive.archive_current").fetchall(),
        "supplements": db.execute("SELECT edition FROM bizmath_team_research.supplement_current").fetchall(),
        "sbv_shards": db.execute("SELECT digest FROM bizmath_team_research.sbv_slice ORDER BY 1").fetchall(),
    }
    if not all(editions.values()):
        raise ValueError("A private edition is incomplete")
    return {"schema_sha256": fingerprint([columns,views,indexes]), "rows": counts,
            "editions": json.loads(json.dumps(editions))}


@contextmanager
def isolated(directory):
    with tempfile.TemporaryDirectory(dir=directory, prefix="restore-") as temp:
        base = Path(temp)
        password = secrets.token_urlsafe(48)
        cluster = base / "cluster"
        pwfile = base / "pw"
        pwfile.write_text(password, encoding="ascii")
        try:
            subprocess.run(["initdb","-D",cluster,"--username=restore_operator","--auth=scram-sha-256",
                            "--encoding=UTF8","--locale=C","--pwfile",pwfile],check=True,
                           stdout=subprocess.DEVNULL)
        finally:
            pwfile.unlink(missing_ok=True)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            port = listener.getsockname()[1]
        subprocess.run(["pg_ctl","-D",cluster,"-l",base/"postgres.log","-o",
                        f"-h 127.0.0.1 -p {port}","-w","start"],check=True,stdout=subprocess.DEVNULL)
        try:
            yield make_conninfo(dbname="postgres",host="127.0.0.1",port=port,user="restore_operator",
                                password=password,sslmode="disable")
        finally:
            subprocess.run(["pg_ctl","-D",cluster,"-m","fast","-w","stop"],check=True,stdout=subprocess.DEVNULL)


def restore_file(dsn, dump, *options):
    pg_tool("pg_restore",dsn,["--exit-on-error","--single-transaction","--no-owner","--no-acl",
                             "--dbname","postgres",*options,dump])


def verified_public(dump):
    public = json.loads((Path(__file__).resolve().parents[1]/"docs/database/blob_publication.json").read_bytes())
    if file_sha(dump) != public["restored_dump_sha256"]:
        raise ValueError("Public dependency differs from the verified backup")
    return public["restored_dump_sha256"]


BASE_EDITION_FIELDS = {"bizmath_team_finance.finance_value": "finance_shards",
                       "bizmath_team_research.sbv_fact": "sbv_shards"}


def reusable_tables(directory, base_sha, current):
    # A verified dump may represent an earlier edition. Updated immutable shard
    # sets must come from the current snapshot. Keep only independently verified
    # tables from this particular baseline.
    for receipt in sorted(directory.glob("*.json")):
        if not azure_sync.DIGEST.fullmatch(receipt.stem):
            continue
        saved = json.loads(receipt.read_bytes())
        if (saved.get("version")!=2 or saved.get("objects",{}).get("base",{}).get("sha256")!=base_sha
                or "restored_counts" not in saved):
            continue
        return {t for t in saved["base_retained"]
                if saved["inventory"]["editions"][BASE_EDITION_FIELDS[t]]==current["editions"][BASE_EDITION_FIELDS[t]]
                and saved["inventory"]["rows"][t]==current["rows"][t]}
    # First registration of a baseline is admitted only after isolated full
    # restore and value checks against the current edition.
    return set(BASE_EDITION_FIELDS)


def base_tables(base, listing, retained):
    # These immutable large tables have verified release partitions. Every other
    # table and sequence in the three schemas comes from the exported snapshot.
    if not set(retained) <= set(BASE_EDITION_FIELDS):
        raise ValueError("Unexpected base restore table")
    text = subprocess.check_output(["pg_restore","-l",base],text=True,encoding="utf-8")
    keep = {}
    for line in text.splitlines():
        m = re.search(r" TABLE DATA (\w+) (\w+) ",line)
        if m and ".".join(m.groups()) in retained:
            keep[".".join(m.groups())]=line
    if set(keep) != set(retained):
        raise ValueError("Baseline lacks immutable fact partitions")
    listing.write_text("\n".join(keep.values())+"\n",encoding="utf-8")
    return sorted(keep)


def verify_restore(public, names, expected, directory, retained):
    with isolated(directory) as dsn, tempfile.TemporaryDirectory(dir=directory) as temp:
        listing = Path(temp)/"base.list"
        base_tables(names["base"], listing, retained)
        restore_file(dsn,public)
        restore_file(dsn,names["schema"],"--section=pre-data")
        if retained:
            restore_file(dsn,names["base"],"--use-list",listing)
        restore_file(dsn,names["delta"],"--data-only")
        restore_file(dsn,names["schema"],"--section=post-data")
        with psycopg.connect(dsn) as db:
            db.execute("SET search_path=pg_catalog")
            actual = inventory(db)
            if actual != expected:
                fields=[k for k in expected if actual[k]!=expected[k]]
                raise ValueError("Restore mismatch: "+",".join(fields))
            # Rehash all restored financial fields and SBV row payloads independently.
            from scripts.postgres_finance_facts import VALUE, VALUE_KEY, BENCH, BENCH_KEY, remote_digest
            db.execute("SET search_path=bizmath_team_finance,pg_catalog")
            for sid, digest, count, resource in db.execute("SELECT id,digest,row_count,resource FROM finance_shard"):
                table,cols,key = ("finance_benchmark",BENCH,BENCH_KEY) if resource=="benchmarks" else ("finance_value",VALUE,VALUE_KEY)
                if remote_digest(db,table,cols,key,sid)!=(count,digest):
                    raise ValueError("Restored financial partition fingerprint mismatch")
            from scripts.private_sbv import canonical
            for (digest,) in db.execute("SELECT digest FROM bizmath_team_research.sbv_slice"):
                rows = [r[0] for r in db.execute("SELECT payload FROM bizmath_team_research.sbv_fact WHERE digest=%s ORDER BY ordinal", (digest,))]
                if azure_sync.sha(canonical(rows)) != digest:
                    raise ValueError("Restored central bank slice fingerprint mismatch")
            values, ok = db.execute("SELECT count(*),count(value) FROM research_values").fetchone()
            bench = db.execute("SELECT count(*) FROM research_benchmarks").fetchone()[0]
            sbv = db.execute("SELECT count(*) FROM bizmath_team_research.sbv_observations").fetchone()[0]
            return {"finance_available":ok,"finance_missing":values-ok,"benchmark":bench,"sbv":sbv}


def prepare(directory):
    directory=directory.resolve()
    secure_directory(directory)
    home=Path(os.environ.get("BIZMATH_RUNTIME_HOME",Path.home()/".bizmath/v7"))
    tools=os.environ.get("BIZMATH_PG_BIN")
    if not tools and (home/"runtime.json").is_file():
        tools=json.loads((home/"runtime.json").read_bytes()).get("pg_bin")
    if tools:
        os.environ["PATH"]=str(tools)+os.pathsep+os.environ.get("PATH","")
    return directory


def restore_published(directory, edition, public):
    if not azure_sync.DIGEST.fullmatch(edition):
        raise ValueError("Expected private backup edition SHA-256")
    directory = prepare(directory)
    public_sha = verified_public(public)
    with azure_sync.connect(("raw-data","metadata")) as svc, tempfile.TemporaryDirectory(dir=directory) as tmp:
        marker = svc.get_blob_client("metadata", PREFIX+"editions/"+edition+".json")
        pin = (marker.get_blob_properties().metadata or {}).get("sha256","")
        if not azure_sync.DIGEST.fullmatch(pin):
            raise ValueError("Unknown private backup manifest")
        r = json.loads(azure_sync.verified_read(marker,pin,512000))
        if (edition != fingerprint([2,r["inventory"],r["policy"],public_sha])
                or r["edition"] != edition or r["public_sha256"] != public_sha
                or private_policy() != r["policy"] or set(r["objects"]) != {"base","delta","schema"}):
            raise ValueError("Private edition is not authorized for recovery")
        names = {}
        for kind, spec in r["objects"].items():
            digest, size = spec["sha256"], spec["bytes"]
            if not azure_sync.DIGEST.fullmatch(digest) or not 0 < size <= LIMIT:
                raise ValueError("Invalid private backup reference")
            client = svc.get_blob_client("raw-data",PREFIX+"objects/"+digest+".dump")
            target=Path(tmp)/(kind+".dump")
            target.write_bytes(azure_sync.verified_read(client,digest,size))
            names[kind]=target
        counts=verify_restore(public,names,r["inventory"],directory,r["base_retained"])
        if counts!=r["restored_counts"]:
            raise ValueError("Recovered edition differs from publication")
        return {"status":"RESTORED","edition":edition,"manifest_sha256":pin,"counts":counts}


def run(directory, base, public):
    directory=prepare(directory)
    policy=private_policy()
    public_sha=verified_public(public)
    with writer_lock(directory/"backup.lock"), azure_sync.connect(("raw-data","metadata")) as svc:
        with db_login("ADMIN") as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL search_path=pg_catalog")
            current=inventory(db)
            version=fingerprint([2,current,policy,public_sha])
            marker=svc.get_blob_client("metadata", PREFIX+"editions/"+version+".json")
            if marker.exists():
                pin=(marker.get_blob_properties().metadata or {}).get("sha256","")
                if not azure_sync.DIGEST.fullmatch(pin):
                    raise ValueError("Unrecognized backup manifest")
                r=json.loads(azure_sync.verified_read(marker,pin,512000))
                if r["inventory"]!=current or r["policy"]!=policy or r["public_sha256"]!=public_sha:
                    raise ValueError("Conflicting backup edition")
                for spec in r["objects"].values():
                    obj=svc.get_blob_client("raw-data",PREFIX+"objects/"+spec["sha256"]+".dump")
                    if not azure_sync.info_matches(obj.get_blob_properties(),spec["sha256"],spec["bytes"]):
                        raise ValueError("Backup object changed")
                return {"status":"NO_CHANGE","edition":version,"manifest_sha256":pin,"new_files":0,"new_bytes":0}
            names={"base":base,"schema":directory/(version+"-schema.dump"),"delta":directory/(version+"-delta.dump")}
            retained=base_tables(base,directory/(version+".list"),reusable_tables(directory,file_sha(base),current))
            if not set(retained)<=set(current["rows"]):
                raise ValueError("Restore base differs from source schema")
            options=["--format=custom","--compress=zstd:level=12","--no-owner","--no-privileges","--snapshot",
                     db.execute("SELECT pg_export_snapshot()").fetchone()[0]]
            schemas=["--schema="+s for s in SCHEMAS]
            for key,extra in (("schema",["--schema-only"]),("delta",["--data-only",*["--exclude-table-data="+t for t in retained]])):
                target = names[key]
                # Reuse a completed dump after interruption before manifest promotion.
                if target.is_file():
                    prior_sha = file_sha(target)
                    remote = svc.get_blob_client("raw-data", PREFIX+"objects/"+prior_sha+".dump")
                    if remote.exists() and azure_sync.info_matches(remote.get_blob_properties(),prior_sha,target.stat().st_size):
                        continue
                pending_dump = target.with_suffix(".partial")
                pg_tool("pg_dump",os.environ["BIZMATH_POSTGRES_ADMIN_DSN"],[*options,*schemas,*extra,"--file",pending_dump])
                pending_dump.replace(target)
        objects={k:{"sha256":file_sha(v),"bytes":v.stat().st_size} for k,v in names.items()}
        peers={k:svc.get_blob_client("raw-data",PREFIX+"objects/"+x["sha256"]+".dump") for k,x in objects.items()}
        pending=[k for k,client in peers.items() if not client.exists()]
        total=sum(objects[k]["bytes"] for k in pending)
        if total+512000>LIMIT:
            raise ValueError("Delta exceeds the approved transaction envelope")
        added_bytes=added=0
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            downloaded={}
            for kind,client in peers.items():
                spec=objects[kind]
                if kind in pending and azure_sync.put(client,names[kind].read_bytes(),spec["sha256"]):
                    added+=1
                    added_bytes+=spec["bytes"]
                target=Path(temp)/(kind+".dump")
                target.write_bytes(azure_sync.verified_read(client,spec["sha256"],spec["bytes"]))
                downloaded[kind]=target
            restored=verify_restore(public,downloaded,current,directory,retained)
        receipt={"version":2,"edition":version,"inventory":current,"objects":objects,"policy":policy,
                 "public_sha256":public_sha,"base_retained":retained,"restored_counts":restored}
        body=json.dumps(receipt,sort_keys=True,separators=(",",":")).encode()
        pin=azure_sync.sha(body)
        if azure_sync.put(marker,body,pin):
            added+=1
            added_bytes+=len(body)
        azure_sync.verified_read(marker,pin,len(body))
        write_json(directory/(version+".json"),receipt)
        return {"status":"PUBLISHED","edition":version,"manifest_sha256":pin,"objects":objects,"new_files":added,
                "new_bytes":added_bytes,"restored":restored,"restored_tables":len(current["rows"])}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory",type=Path,required=True)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base-dump",type=Path,help="Private pg_dump baseline for publication")
    mode.add_argument("--restore-edition",help="Read the published manifest and restore all private data from Blob")
    parser.add_argument("--public-dump",type=Path,required=True,help="Existing approved public dependency")
    args=parser.parse_args()
    result = (restore_published(args.directory,args.restore_edition,args.public_dump)
              if args.restore_edition else run(args.directory,args.base_dump,args.public_dump))
    print(json.dumps(result))
