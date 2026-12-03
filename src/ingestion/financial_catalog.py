"""Private bank/period document inventory from the two scoped versioned Drive manifests."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from .storage import load_banks
from src.data_collection.drive_sync import approved_root, FOLDER
from src.data_collection.macro_http import atomic_write, write_json

def digest(payload):
    return hashlib.sha256(payload).hexdigest()

def filename_period(name):
    # Long OCR job IDs and filing dates can coexist with the fiscal year.
    name=re.sub(r"^MinerU_markdown_", "", name, flags=re.I)
    name=re.sub(r"_\d{12,}$","",name)
    years=set(re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)",name))
    return years.pop() if len(years)==1 else None

def sync(data):
    data=Path(data).resolve()
    base=data/"raw/pipeline/financial_catalog"
    banks=set(load_banks())
    documents=[]
    coverage=defaultdict(Counter)
    fingerprints=[]
    for path in sorted((data/"raw/team_drive").glob("*/manifest.json")):
        payload=path.read_bytes()
        h=digest(payload)
        m=json.loads(payload)
        folder=m.get("folder_id")
        if not approved_root(folder) or path.parent.name!=digest(folder.encode()):
            continue
        if (path.parent/"manifests"/(h+".json")).read_bytes()!=payload:
            raise ValueError("Unverified scoped Drive inventory")
        fingerprints.append(h)
        for fid,r in m["files"].items():
            if r["mimeType"]==FOLDER:
                continue
            parents=r.get("parents",[])
            parent=m["files"].get(parents[0],{}) if len(parents)==1 else {}
            bank=parent.get("name","").strip().upper()
            if bank not in banks:
                bank=None
            name=Path(r["name"])
            year=filename_period(name.stem)
            fmt=name.suffix.lower()
            kind={".pdf":"PDF",".md":"OCR"}.get(fmt,"UNKNOWN")
            sha=r.get("local_sha256")
            cached=False
            if sha and re.fullmatch("[a-f0-9]{64}",sha):
                obj=path.parent/"objects"/sha
                cached=obj.is_file() and digest(obj.read_bytes())==sha
                if not cached:
                    raise ValueError("Document verification failed")
            documents.append(dict(document_id=fid,version=r.get("version"),symbol=bank,fiscal_year=year,
                period_evidence="filename" if year else None,scope=None,report_type=None,issuer_url=None,publication_date=None,name=r["name"],kind=kind,
                size=int(r.get("size",0)),md5=r.get("md5Checksum"),sha256=sha if cached else r.get("sha256Checksum"),
                local_verified=cached,modified_at=r.get("modifiedTime"),rights="PRIVATE_DELIVERY",
                validation_status="AWAITING_ISSUER_RECEIPT"))
            c=coverage[bank or "UNMAPPED",year or "UNMAPPED"]
            c[kind]+=1
            if cached:
                c[kind+"_local"]+=1
    if len(fingerprints)!=2:
        return {"status":"BLOCKED","reason":"Both complete authorized Drive inventories required"}
    report={"schema_version":1,"manifests":fingerprints,"documents":documents,
            "periods":[{"symbol":b,"year":y,**dict(c)} for (b,y),c in sorted(coverage.items())]}
    raw=json.dumps(report,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    key=digest(raw)
    target=base/"objects"/(key+".json")
    old=json.loads((base/"current.json").read_bytes()) if (base/"current.json").is_file() else {}
    if not target.exists() or digest(target.read_bytes())!=key:
        atomic_write(target,raw)
    summary={"sha256":key,"documents":len(documents),"bank_periods":sum(b!="UNMAPPED" and y!="UNMAPPED" for b,y in coverage),
             "paired_periods":sum(c["PDF"]>0 and c["OCR"]>0 for (b,y),c in coverage.items() if b!="UNMAPPED" and y!="UNMAPPED"),
             "cached_documents":sum(d["local_verified"] for d in documents),
             "banks":len({d["symbol"] for d in documents if d["symbol"]})}
    if old!=summary:
        write_json(base/"current.json",summary)
    return {"status":"NO_CHANGE" if old==summary else "UPDATED",**summary}
