"""Generate release artifacts from the PostgreSQL catalog and its consistent data snapshot."""
import argparse
import json
import os
import re
import tempfile
import textwrap
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from resvg_py import svg_to_bytes

from .postgres import checked_dsn
from .postgres_backup import facts,file_sha,pg_tool,source_commit
from .postgres_sync import MIGRATIONS

ROOT = MIGRATIONS.parents[2]
COLUMNS = """
SELECT c.relname AS relation, CASE c.relkind WHEN 'v' THEN 'view' ELSE 'table' END AS kind,
 a.attnum AS ordinal, a.attname AS field, format_type(a.atttypid,a.atttypmod) AS data_type,
 NOT a.attnotnull AS nullable, col_description(c.oid,a.attnum) AS description,
 EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=c.oid AND k.contype='p' AND a.attnum=ANY(k.conkey)) AS primary_key
FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
WHERE c.relnamespace='bizmath'::regnamespace AND c.relkind IN ('r','v') AND a.attnum>0 AND NOT a.attisdropped
ORDER BY c.relname,a.attnum
"""
RELATIONS = """
SELECT ch.relname AS child, cf.attname AS child_field, p.relname AS parent, pf.attname AS parent_field
FROM pg_constraint k JOIN pg_class ch ON ch.oid=k.conrelid JOIN pg_class p ON p.oid=k.confrelid
CROSS JOIN LATERAL unnest(k.conkey,k.confkey) AS keypair(ci,pi)
JOIN pg_attribute cf ON cf.attrelid=ch.oid AND cf.attnum=keypair.ci
JOIN pg_attribute pf ON pf.attrelid=p.oid AND pf.attnum=keypair.pi
WHERE k.contype='f' AND ch.relnamespace='bizmath'::regnamespace ORDER BY 1,2
"""
PURPOSE = {
    "banks":"Team bank universe and approved public identifiers.",
    "benchmarks":"Sample statistics by period, scope, calculation method and definition version.",
    "financial_facts":"Rights-cleared issuer, market and valuation measurements with versioned inputs.",
    "financial_quality":"Missing-value reasons for approved financial records.",
    "import_receipts":"Release and hash of each complete validated table projection.",
    "indicators":"Definition, unit, frequency and freshness of each economic series.",
    "observations":"Validated macroeconomic and banking-system values at native frequency.",
    "releases":"Ordered publication events with versioned input fingerprints.",
    "reports":"Publisher catalog with edition, source reference and rights status.",
    "revisions":"Previous public record and the release that replaced or withdrew it.",
    "schema_migrations":"Ordered schema versions with code checksums and application time.",
    "source_health":"Publication cadence, operating mode and last known check by source.",
    "report_library":"Catalog editions and approved independent issuer references.",
    "industry":"Banking-system observations in the released economic series.",
    "revision_count":"Aggregate revision count exposed to the operations API.",
    "screener":"Latest observation for each bank, resource, code, scope and methodology."
}
DEFINITIONS = {
    "symbol":"Team bank ticker.","bank_id":"Stable team roster identifier.","name":"Display name.",
    "metadata":"Public roster attributes as JSON.","code":"Series or metric identifier.",
    "period":"Observation period at its native reporting frequency.","resource":"Public resource name.",
    "version":"Edition or migration version.","release_id":"SHA-256 identity of the public input set.",
    "release_seq":"Release sequence associated with this change.","seq":"Monotonic release sequence.",
    "value":"Validated value in the recorded unit.","unit":"Source measurement unit.","scope":"Reporting population or accounting scope.",
    "frequency":"Native observation frequency.","source":"Publisher or producing source.","source_url":"Public evidence URL(s).",
    "source_id":"Operational source registry key.","source_sha256":"Content fingerprint of source evidence.",
    "sources_json":"Versioned source evidence for this record.","rights_evidence":"Rights evidence references for approved use.",
    "created_at":"Publication event timestamp.","retrieved_at":"Fetch timestamp for the source input.",
    "published_at":"Publication date or instant at the precision supplied.","input_available_at":"When the required inputs became available.",
    "record_sha":"Canonical normalized record checksum.","raw_sha256":"SHA-256 of original evidence.",
    "layer":"MVP or supporting release layer.","locator":"Page, table or structured field reference.","rights_url":"Rights evidence URL.",
    "category":"Inventory grouping.","freshness_status":"Operational freshness classification.",
    "latest_reference_period":"Latest period available for this series.","validation_status":"Result of release validation.",
    "document_id":"Stable document identifier.","title":"Document title.","publisher":"Document publisher.",
    "report_type":"Catalog report category.","reference_period":"Period covered by the document.",
    "publication_date":"Publisher date at supplied precision.","rights_status":"Edition-level rights classification.",
    "definition_version":"Version of the metric definition or calculation.","method":"Aggregation method.",
    "basis":"Basis of the calculation.","sample_size":"Count of covered banks.","members_json":"Covered bank tickers.",
    "inputs_json":"Fingerprints of release or calculation inputs.","missing_reason":"Reason a financial value is unavailable.",
    "provider":"Registered provider.","mode":"Source collection mode.","role":"Role in the collection pipeline.",
    "publication_schedule":"Expected publication cadence.","last_successful_check":"Last successful source check.",
    "health":"Observed operational state.","changed_rows":"Number of changed records reported by the upstream release.",
    "changed_resources":"Resources changed in the upstream event.","revision_id":"Generated revision identifier.",
    "record_key":"Natural key of the revised row.","previous_record":"Previous public row as JSON.",
    "row_count":"Number of validated rows.","projection_sha256":"Hash over ordered normalized records.",
    "sha256":"SHA-256 of the migration source with normalized line endings.","applied_at":"Time the DDL was applied.",
    "total":"Total revision records."
}


def diagram(group,edges):
    tables = {k:v for k,v in group.items() if v[0]["kind"]=="table"}
    y,spots = 110,{}
    for parent in sorted({r["parent"] for r in edges}):
        deps = sorted({r["child"] for r in edges if r["parent"]==parent})
        spots[parent] = (32,y+(len(deps)-1)*53)
        for i,child in enumerate(deps):
            spots[child] = (538,y+i*106)
        y += 106*len(deps)+22
    for i,name in enumerate(sorted(tables.keys()-spots.keys())):
        spots[name] = (32+i%2*506,y+i//2*106)
    height = max(p[1] for p in spots.values())+118
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}">',
           '<rect width="100%" height="100%" fill="#f6f8fa"/><g font-family="Arial,sans-serif">',
           '<text x="32" y="44" fill="#18354a" font-size="28" font-weight="bold">BIZMATH PostgreSQL relationships</text>',
           '<text x="32" y="76" fill="#3e5563" font-size="15">Parent keys on the left connect to foreign keys on the right. Independent tables appear below.</text>']
    for r in edges:
        x1,y1 = spots[r["parent"]]
        x2,y2 = spots[r["child"]]
        svg.append(f'<path d="M{x1+378} {y1+43} C470 {y1+43},480 {y2+43},{x2} {y2+43}" fill="none" stroke="#42788c" stroke-width="2"/>')
    for name,(x,y) in spots.items():
        pk = ", ".join(c["field"] for c in tables[name] if c["primary_key"])
        svg += [f'<rect x="{x}" y="{y}" width="378" height="86" rx="6" fill="white" stroke="#91a6b2"/>',
                f'<text x="{x+12}" y="{y+27}" fill="#18354a" font-size="19" font-weight="bold">{escape(name)}</text>']
        for i,line in enumerate(textwrap.wrap("PK   "+pk,50)):
            svg.append(f'<text x="{x+12}" y="{y+49+i*16}" fill="#3e5563" font-size="13">{escape(line)}</text>')
    return "".join(svg)+"</g></svg>"


def dictionary_workbook(data, workbook):
    # A dictionary ships with the checkout. Reuse its spreadsheet layout on
    # hosts with Python only, replacing all catalog fields from this DB.
    from openpyxl import load_workbook
    from copy import copy
    template=ROOT/"docs/database/dictionary.xlsx"
    book=load_workbook(template)
    sheet=book["Fields"]
    styles=[copy(sheet.cell(10,c)._style) for c in range(2,9)]
    sheet.delete_rows(10,max(1,sheet.max_row-9))
    fields=data["columns"]
    foreign={(r["child"],r["child_field"]):r["parent"]+"."+r["parent_field"] for r in data["foreign_keys"]}
    expected=[]
    for i,col in enumerate(fields,10):
        key=", ".join(k for k in ("PK" if col["primary_key"] else "",foreign.get((col["relation"],col["field"]))) if k)
        values=[col["relation"],col["kind"],col["field"],col["data_type"],"Yes" if col["nullable"] else "No",key or None,col["description"]]
        expected.append(values)
        for column_index,val in enumerate(values,2):
            cell=sheet.cell(i,column_index,val)
            cell._style=copy(styles[column_index-2])
    sheet["C5"]=data["metadata"]["schema_version"]
    sheet["C6"]=data["metadata"]["release_id"]
    sheet["C7"]="UTC "+data["metadata"]["timestamp"][:19].replace("T"," ")
    sheet.auto_filter.ref=f"B9:H{9+len(fields)}"
    for tab in sheet.tables.values():
        tab.ref=sheet.auto_filter.ref
    book.save(workbook)
    book.close()
    check=load_workbook(workbook,read_only=True)
    try:
        actual=[list(row) for row in check["Fields"].iter_rows(min_row=10,max_row=9+len(fields),min_col=2,max_col=8,values_only=True)]
        if actual!=expected:
            raise ValueError("Excel output differs from the catalog")
    finally:
        check.close()


def generate(dsn,out,node=None):
    folder = out/"database"
    folder.mkdir(parents=True,exist_ok=True)
    with psycopg.connect(checked_dsn(dsn),row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        quality = facts(db)
        metadata = {k:quality[k] for k in ("schema_version","release_id")}
        metadata.update(timestamp=datetime.now(timezone.utc).isoformat(),source_commit=source_commit(),
                        server_version=db.execute("SHOW server_version").fetchone()["server_version"],
                        migrations={p.name:db.execute("SELECT sha256 FROM schema_migrations WHERE version=%s",(int(p.stem),)).fetchone()["sha256"]
                                    for p in sorted(MIGRATIONS.glob("*.sql"))})
        columns = db.execute(COLUMNS).fetchall()
        for c in columns:
            c["description"] = c["description"] or DEFINITIONS.get(c["field"],c["field"].replace("_"," ").capitalize())
        edges = db.execute(RELATIONS).fetchall()
        constraints = db.execute("SELECT c.relname AS relation,conname AS name,pg_get_constraintdef(k.oid) AS definition"
            " FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid WHERE c.relnamespace='bizmath'::regnamespace"
            " ORDER BY c.relname,conname").fetchall()
        registry = db.execute("SELECT * FROM source_health ORDER BY source_id").fetchall()
        inputs = db.execute("SELECT inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()["inputs_json"]
        snap = db.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
        pg_tool("pg_dump",dsn,["--schema-only","--schema=bizmath","--no-owner","--no-privileges","--snapshot",snap,
                              "--encoding=UTF8","--file",out/"DATABASE_SCHEMA.sql"])
    def write(name,value):
        (out/name).write_bytes((value.rstrip()+"\n").encode())
    def j(name,value):
        write(name,json.dumps(value,indent=2,ensure_ascii=False,default=str))
    schema = (out/"DATABASE_SCHEMA.sql").read_text(encoding="utf8")
    write("DATABASE_SCHEMA.sql",re.sub(r"; Owner: [^\n]*","",schema))
    grouped = defaultdict(list)
    for c in columns:
        grouped[c["relation"]].append(c)
    dictionary = {"metadata":metadata,"relations":{k:PURPOSE[k] for k in grouped},"columns":columns,
                  "foreign_keys":edges,"constraints":constraints}
    j("database/dictionary.json",dictionary)
    j("database/quality.json",{"metadata":metadata,"validated":quality["tables"]})
    j("database/lineage.json",{"metadata":metadata,"release_inputs":inputs,"validated":quality["tables"]})
    j("database/source_registry.json",{"metadata":metadata,"source_review_sha256":inputs["metadata/source_review.json"],
               "sources":registry,"rights_registry":"data/metadata/source_review.json#operational_sources.sources"})
    pre = f'Schema {metadata["schema_version"]} · Release `{metadata["release_id"]}` · {metadata["timestamp"]}'
    mermaid = ["erDiagram"]
    for name,fields in grouped.items():
        if fields[0]["kind"]=="view":
            continue
        mermaid.append(f"    {name} {{")
        for c in fields:
            fk = any(r["child"]==name and r["child_field"]==c["field"] for r in edges)
            tags = ",".join(t for t,flag in (("PK",c["primary_key"]),("FK",fk)) if flag)
            mermaid.append(f'        {c["data_type"].replace(" ","_")} {c["field"]} {tags}'.rstrip())
        mermaid.append("    }")
    mermaid += [f'    {r["parent"]} ||--o{{ {r["child"]} : "{r["child_field"]}"' for r in edges]
    write("database/relationships.mmd","\n".join(mermaid))
    write("database/relationships.svg",diagram(grouped,edges))
    (folder/"relationships.png").write_bytes(svg_to_bytes(svg_path=str(folder/"relationships.svg")))
    write("DATABASE_ERD.md","# PostgreSQL entity relationships\n\n"+pre+
        "\n\n![Catalog foreign keys](database/relationships.svg)\n\n[Mermaid with all fields](database/relationships.mmd) · "
        "[PNG](database/relationships.png) · [SQL schema](DATABASE_SCHEMA.sql) · [Release checksums](database/manifest.json)")
    md = ["# PostgreSQL data dictionary","",pre,"","[Machine-readable catalog](database/dictionary.json) · [Excel workbook](database/dictionary.xlsx)"]
    for name,fields in grouped.items():
        md.extend(["",f"## {name}","",PURPOSE[name],"","| Field | PostgreSQL type | Nullable | Key | Meaning |","| --- | --- | --- | --- | --- |"])
        for c in fields:
            fk = next((e["parent"]+"."+e["parent_field"] for e in edges if e["child"]==name and e["child_field"]==c["field"]),None)
            md.append("| "+" | ".join([c["field"],c["data_type"],"Yes" if c["nullable"] else "No",
                ", ".join(t for t in ("PK" if c["primary_key"] else "",fk) if t),c["description"]])+" |")
    write("DATA_DICTIONARY.md","\n".join(md))
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        workbook = Path(tmp)/"dictionary.xlsx"
        dictionary_workbook(json.loads((folder/"dictionary.json").read_bytes()),workbook)
        workbook.replace(folder/"dictionary.xlsx")
    paths = [out/s for s in ("DATABASE_SCHEMA.sql","DATABASE_ERD.md","DATA_DICTIONARY.md")]
    paths += [folder/s for s in ("dictionary.json","quality.json","lineage.json","source_registry.json","relationships.mmd",
                                  "relationships.svg","relationships.png","dictionary.xlsx")]
    j("database/manifest.json",{**metadata,"artifacts":{p.relative_to(out).as_posix():
                {"sha256":file_sha(p),"bytes":p.stat().st_size} for p in paths}})
    return metadata



def refresh_backup(backup_path, dest, dsn):
    """Bind existing schema artifacts to a restored public data-only release in an empty directory."""
    import hashlib
    import shutil
    from .blob_recovery import ARTIFACTS
    from .etl import canonical
    from .postgres_sync import fingerprint, keyed_rows

    old = ROOT / "docs"
    prior = json.loads((old / "database/manifest.json").read_bytes())
    backup = json.loads(backup_path.read_bytes())
    release = backup["release_id"]
    version = backup["schema_version"]
    base = f"bizmath-{release}-v{version}"
    if (not re.fullmatch(r"[0-9a-f]{64}", release) or backup_path.name != base + ".json"
            or backup["file"] != base + ".dump" or backup.get("scope") != "verified public schema"
            or any(backup["tables"][name]["rows"] for name in ("financial_facts", "financial_quality", "benchmarks"))
            or file_sha(backup_path.with_name(backup["file"])) != backup["sha256"]):
        raise ValueError("Expected a verified public macro backup")
    if dest.exists() or dest.resolve() == old.resolve():
        raise ValueError("Use a new directory for the backup artifacts")
    records = prior["artifacts"]
    if set(records) != ARTIFACTS - {"database/manifest.json"}:
        raise ValueError("Prior release is missing schema artifacts")
    for name, record in records.items():
        if file_sha(old / name) != record["sha256"] or (old / name).stat().st_size != record["bytes"]:
            raise ValueError("Prior artifact failed its receipt: " + name)
    prior_quality = json.loads((old / "database/quality.json").read_bytes())
    if (version != prior["schema_version"] or backup["tables"]["schema_migrations"] != prior_quality["validated"]["schema_migrations"]):
        raise ValueError("Schema changed; generate new catalog artifacts")
    with psycopg.connect(checked_dsn(dsn), row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL search_path=pg_catalog,bizmath")
        tip = db.execute("SELECT release_id, inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
        inputs = tip["inputs_json"]
        if (tip["release_id"] != release or inputs.get("finance_publication") != "disabled"
                or hashlib.sha256(canonical(inputs).encode()).hexdigest() != release):
            raise ValueError("Live release differs from the public backup")
        if fingerprint(keyed_rows(db, "source_health")) != backup["tables"]["source_health"]["sha256"]:
            raise ValueError("Source status differs from backup")
        sources = db.execute("SELECT * FROM source_health ORDER BY source_id").fetchall()
        server_version = db.execute("SHOW server_version").fetchone()["server_version"]
    meta = dict(schema_version=version, release_id=release, timestamp=backup["created_at"],
                source_commit=backup["source_commit"], server_version=server_version, migrations=prior["migrations"])
    updates = {
        "database/quality.json": {"metadata": meta, "validated": backup["tables"]},
        "database/lineage.json": {"metadata": meta, "release_inputs": inputs, "validated": backup["tables"]},
        "database/source_registry.json": {"metadata": meta, "source_review_sha256": inputs["metadata/source_review.json"],
                                          "sources": sources, "rights_registry": "data/metadata/source_review.json#operational_sources.sources"},
    }
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "docs"
        (stage / "database").mkdir(parents=True)
        for name in records:
            if name in updates:
                (stage / name).write_bytes((json.dumps(updates[name], indent=2, ensure_ascii=False, default=str) + "\n").encode())
            else:
                shutil.copyfile(old / name, stage / name)
        manifest = {**meta, "catalog_release_id": prior.get("catalog_release_id", prior["release_id"]),
                    "artifacts": {name: {"sha256": file_sha(stage / name), "bytes": (stage / name).stat().st_size} for name in records}}
        (stage / "database/manifest.json").write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode())
        pin = old / "database/blob_publication.json"
        if pin.is_file():
            shutil.copyfile(pin, stage / "database/blob_publication.json")
        stage.rename(dest)
    return {"release_id": release, "schema_version": version, "reused_catalog_artifacts": len(records) - len(updates)}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"docs")
    parser.add_argument("--node",help=argparse.SUPPRESS)
    parser.add_argument("--refresh-backup", type=Path, help="Refresh release receipts and reuse the verified schema for a data-only backup")
    args = parser.parse_args()
    if args.refresh_backup:
        result = refresh_backup(args.refresh_backup, args.output, os.environ["BIZMATH_POSTGRES_ADMIN_DSN"])
    else:
        result = generate(os.environ["BIZMATH_POSTGRES_ADMIN_DSN"], args.output, args.node)
    print(json.dumps(result))
