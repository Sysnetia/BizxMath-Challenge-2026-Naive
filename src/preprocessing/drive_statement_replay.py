"""Compare private Markdown table cells to independently read issuer-document pages.
The result is a review queue. Matched numeric pairs do not grant publication rights.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import subprocess

from src.data_collection.drive_sync import approved_root
from src.data_collection.macro_http import write_json
from src.ingestion.financial_inbox import TableRows
from src.preprocessing.statement_tables import LABELS, fold, normalize_number

def sha(payload):
    return hashlib.sha256(payload).hexdigest()

def paired_inputs(data):
    pairs=defaultdict(dict)
    for manifest in (data/"raw/team_drive").glob("*/manifest.json"):
        payload=manifest.read_bytes()
        obj=json.loads(payload)
        folder=obj.get("folder_id")
        if not approved_root(folder) or manifest.parent.name!=sha(folder.encode()):
            continue
        if (manifest.parent/"manifests"/(sha(payload)+".json")).read_bytes()!=payload:
            raise ValueError("Unverified Drive inventory")
        for file_id,f in obj["files"].items():
            label=Path(f["name"])
            parents=f.get("parents",[])
            src=f.get("local_sha256","")
            if (not re.fullmatch(r"[0-9a-f]{64}",src) or len(parents)!=1 or label.suffix.lower() not in {".pdf",".md"}
                    or not re.fullmatch(r"(19|20)\d\d",label.stem)):
                continue
            symbol=obj["files"].get(parents[0],{}).get("name","").strip().upper()
            if not re.fullmatch("[A-Z]{3}",symbol):
                continue
            path=manifest.parent/"objects"/src
            if path.resolve()!=path or sha(path.read_bytes())!=src:
                raise ValueError("Invalid Drive binary")
            slots=pairs[symbol,label.stem]
            kind=label.suffix.lower()
            if kind in slots and src!=slots[kind][1]:
                raise ValueError("Ambiguous statement edition")
            slots[kind]=(path,src,file_id,f["version"])
    return pairs

def _amount(token):
    token=token.strip().replace(" ","")
    if not re.fullmatch(r"\(?-?\d{1,3}(?:[.,]\d{3})+\)?",token):
        return None
    if token.startswith("(")!=token.endswith(")"):
        return None
    locale="vi-VN" if "." in token else "en-US"
    try:
        return int(normalize_number(token,locale))
    except ValueError:
        return None

def candidates(payload, year):
    # Tables with a unit and unambiguous pair of current/comparative years only.
    parser=TableRows()
    parser.feed(payload)
    headings={}
    for table,row,cells in parser.rows:
        if len(cells)<3:
            continue
        a,b=[fold(c) for c in cells[-2:]]
        if all(re.search(r"triệu\s*(?:đồng|vnđ|vnd)\b", heading) for heading in (a, b)):
            timed=(str(year) in a and str(int(year)-1) in b) or ("cuối năm" in a and "đầu năm" in b) or ("năm nay" in a and "năm trước" in b)
            if timed:
                headings[table]=(a,b)
        elif table in headings:
            labels={LABELS[fold(c)] for c in cells[:-2] if fold(c) in LABELS}
            pair=(_amount(cells[-2]),_amount(cells[-1]))
            if len(labels)==1 and None not in pair and pair[0]!=pair[1]:
                yield {"field":labels.pop(),"table":table,"row":row,"headings":headings[table],"unit":"million_VND",
                       "source_cells":cells[-2:],"values":pair}

def scan_pages(pdf, digest, cache, limit):
    from pypdf import PdfReader
    reader=PdfReader(pdf)
    pages=range(1,min(len(reader.pages),limit)+1)
    result={}
    missing=[]
    base=cache/"windows-v1"/digest
    for n in pages:
        native=reader.pages[n-1].extract_text() or ""
        if native.strip():
            result[n]=[("native",line) for line in native.splitlines()]
        elif not (base/(str(n)+".json")).exists():
            missing.append(n)
    if missing:
        base.mkdir(parents=True,exist_ok=True)
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","RemoteSigned","-File",
                        str(Path(__file__).with_name("windows_statement_ocr.ps1").resolve()),"-Source",str(pdf),
                        "-Pages",",".join(map(str,missing)),"-Destination",str(base)],check=True,timeout=300)
    for n in pages:
        if n in result:
            continue
        page=json.loads((base/(str(n)+".json")).read_bytes())
        if page["page"]!=n:
            raise ValueError("OCR page reference mismatch")
        # The OCR engine sometimes emits a separate line for each numeric column.
        # Associate tokens on the same physical baseline and retain the coordinate.
        words=sorted((w for line in page["lines"] for w in line["words"]),key=lambda w:w["y"]+w["h"]/2)
        bands=[]
        for w in words:
            y=w["y"]+w["h"]/2
            if not bands or abs(bands[-1][0]-y)>max(3,min(9,w["h"]*.4)):
                bands.append((y,[]))
            bands[-1][1].append(w)
        result[n]=[(f"windows_ocr_y{round(y)}"," ".join(w["text"] for w in sorted(band,key=lambda w:w["x"]))) for y,band in bands]
    return len(reader.pages),result,len(missing)

def sync(data,symbol="ABB",page_limit=16,*,pairs=None):
    from .bank_benchmarks import BANKS
    if symbol not in BANKS:
        raise ValueError("Unknown bank symbol")
    data=Path(data).resolve()
    state=data/"raw/pipeline/drive_statement_replay"
    base=state if symbol=="ABB" else state/"symbols"/symbol
    available=paired_inputs(data) if pairs is None else pairs
    selected={year:pair for (bank,year),pair in available.items()
              if bank==symbol and {".pdf",".md"}<=pair.keys()}
    inputs={year:{kind:list(value[1:]) for kind,value in pair.items()} for year,pair in selected.items()}
    signature=sha(json.dumps([2,page_limit,inputs],sort_keys=True).encode())
    before=base/"current.json"
    prior=json.loads(before.read_bytes()) if before.exists() else {}
    if prior.get("input_sha256")==signature and re.fullmatch(r"[a-f0-9]{64}",prior["sha256"]):
        obj=base/"objects"/(prior["sha256"]+".json")
        if obj.is_file() and sha(obj.read_bytes())==prior["sha256"]:
            return {**prior,"status":"NO_CHANGE","newly_ocr_pages":0}
    findings=[]
    editions=[]
    new_pages=0
    for year,pair in sorted(selected.items()):
        pdf,pdf_sha,_,pv=pair[".pdf"]
        md,md_sha,_,mv=pair[".md"]
        total,pages,count=scan_pages(pdf,pdf_sha,state/"cache",page_limit)
        new_pages+=count
        values=list(candidates(md.read_text(encoding="utf-8-sig"),year))
        by_pair=defaultdict(list)
        for n,lines in pages.items():
            for loc,line in lines:
                tokens=[_amount(t) for t in line.split()]
                numbers=[x for x in tokens if x is not None]
                for a,b in zip(numbers,numbers[1:]):
                    by_pair[a,b].append((n,loc))
        for rec in values:
            matches=by_pair.get(rec["values"],[])
            findings.append({**rec,"symbol":symbol,"report_year":year,"original_pdf_sha256":pdf_sha,
                             "markdown_sha256":md_sha,"pdf_version":pv,"markdown_version":mv,
                             "source_coordinates":matches,"status":"NUMERIC_PAIR_CORROBORATED" if len(matches)==1 else "REVIEW_REQUIRED"})
        editions.append({"symbol":symbol,"year":year,"pdf_pages":total,"pages_checked":len(pages),
                         "candidate_pairs":len(values),"pdf_sha256":pdf_sha,"markdown_sha256":md_sha})
    record={"version":2,"input_sha256":signature,"layer":"private_review","editions":editions,"candidate_pairs":len(findings),
            "single_location_pairs":sum(r["status"]=="NUMERIC_PAIR_CORROBORATED" for r in findings),
            "findings":findings}
    payload=json.dumps(record,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    from src.data_collection.macro_http import atomic_write
    h=sha(payload)
    target=base/"objects"/(h+".json")
    if not target.is_file() or sha(target.read_bytes())!=h:
        atomic_write(target,payload)
    changed=not before.is_file() or json.loads(before.read_bytes()).get("sha256")!=h
    summary={k:v for k,v in record.items() if k!="findings"}
    if changed:
        write_json(before,{"sha256":h,**summary})
    return {"status":"UPDATED" if changed else "NO_CHANGE","newly_ocr_pages":new_pages,**summary}

def update_cached(data):
    """Replay recognized, cached report pairs; keep the prior review evidence for every bank."""
    from .bank_benchmarks import BANKS
    data=Path(data).resolve()
    pairs=paired_inputs(data)
    base=data/"raw/pipeline/drive_statement_replay"
    symbols={bank for (bank,year),pair in pairs.items() if bank in BANKS and {".pdf",".md"}<=pair.keys()}
    previous={p.parent.name for p in (base/"symbols").glob("*/current.json")} & set(BANKS)
    if (base/"current.json").is_file():
        previous.add("ABB")
    results={bank:sync(data,bank,pairs=pairs) for bank in sorted(symbols|previous)}
    return {"status":"UPDATED" if any(r["status"]=="UPDATED" for r in results.values()) else "NO_CHANGE",
            "paired_banks":len(symbols),"newly_ocr_pages":sum(r["newly_ocr_pages"] for r in results.values()),
            "candidate_pairs":sum(r["candidate_pairs"] for r in results.values()),
            "single_location_pairs":sum(r["single_location_pairs"] for r in results.values())}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir",required=True,type=Path)
    parser.add_argument("--symbol",default="ABB")
    args=parser.parse_args()
    print(json.dumps(sync(args.data_dir,args.symbol)))
