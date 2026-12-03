"""Incrementally back up source data and reviewed research artifacts in private Azure Blob."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import io
import json
from pathlib import Path
import re
import zipfile

from src.data_collection import azure_sync as az
from src.data_collection.macro_http import write_json, writer_lock
from scripts.private_sbv import POLICY, canonical, private_policy

PREFIX = "bizmath-private/data-v1/"
STATE = "raw/pipeline/private_data_archive/verified.json"
# Source and data outputs only. Operational configs, local sessions, WAL, task logs, executable
# code and active scratch workspaces are outside this archive. Drive content has its own ledger.
ROOTS = ("metadata", "processed", "legacy", "raw/macro", "raw/reports", "raw/sbv_exports/research",
         "raw/sbv_pdf_research", "raw/wdi-vintages", "raw/update-replay", "raw/yearbook-probe",
         "raw/team_handoff", "raw/release_history", "raw/repro-production-v1", "raw/repro-sustainability-20261128",
         "raw/pipeline/financial", "raw/pipeline/financial_catalog", "raw/pipeline/statement_tables",
         "raw/pipeline/drive_statement_replay", "raw/pipeline/objects", "raw/platform/team",
         "raw/pipeline/releases", "raw/financials", "raw/pipeline/statement_inbox",
         "raw/pipeline/candidate", "raw/azure-acceptance")
FORMATS = {".csv", ".json", ".pdf", ".xlsx", ".md", ".txt"}
BAD_NAME = re.compile(r"(?:^|[./_-])(?:credentials?|cookies?|secrets?|tokens?|private[_-]key|session|\.env)(?:[./_-]|$)",re.I)
SECRET = re.compile(rb'(?i)(?:-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY|GOCSPX-[\w-]{16,}|'
                    rb'gh[pousr]_[A-Za-z0-9]{25,}|ya29\.[\w.-]{20,}|Bearer\s+[\w._-]{20,}|'
                    rb'AccountKey=[A-Za-z0-9+/=]{22,}|[?&]sig=[A-Za-z0-9%+/_=-]{22,}|'
                    rb'postgres(?:ql)?://[^\s/@:]+:[^\s/@]+@|"(?:client_secret|access_token|refresh_token|'
                    rb'private_key|session_token|password)"\s*:\s*"[^"]{4,}")')
MIGRATION_MAX = 900_000_000


def safe_payload(raw, suffix):
    if SECRET.search(raw):
        return False
    if suffix == ".xlsx":
        with zipfile.ZipFile(io.BytesIO(raw)) as book:
            for part in book.infolist():
                if part.file_size > 128_000_000 or part.flag_bits & 1 or "vbaproject" in part.filename.lower():
                    return False
                if SECRET.search(book.read(part)):
                    return False
    return True


def select_files(data, cache=None):
    cache = {} if cache is None else cache
    next_cache = {}
    records, paths, excluded = [], {}, Counter()
    for root in ROOTS:
        for path in sorted((data/root).rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(data).as_posix()
            if (path.resolve() != path or BAD_NAME.search(rel) or
                    path.suffix.lower() not in FORMATS and not az.DIGEST.fullmatch(path.name)):
                excluded["non_payload_or_sensitive_path"] += 1
                continue
            stat = path.stat()
            size = stat.st_size
            if not 0 < size <= 100_000_000:
                excluded["empty_or_oversize"] += 1
                continue
            signature = [stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, size]
            cached = cache.get(rel, {})
            if cached.get("signature") == signature and az.DIGEST.fullmatch(cached.get("sha256", "")):
                digest = cached["sha256"]
            else:
                raw = path.read_bytes()
                if len(raw) != size or path.stat().st_mtime_ns != stat.st_mtime_ns:
                    raise ValueError("Archive input changed while reading")
                if not safe_payload(raw, path.suffix.lower()):
                    excluded["credential_or_active_content"] += 1
                    continue
                digest = az.sha(raw)
            next_cache[rel] = {"signature": signature, "sha256": digest}
            if "objects" in path.parts and az.DIGEST.fullmatch(path.stem) and path.stem != digest:
                raise ValueError("A content-addressed original failed its hash")
            container = "raw-data"
            if path.suffix.lower() == ".pdf":
                container = "documents"
            elif rel.startswith("metadata/"):
                container = "metadata"
            elif rel.startswith(("processed/","raw/platform/","raw/pipeline/financial","legacy/")):
                container = "processed"
            records.append({"path":rel,"sha256":digest,"bytes":size})
            paths.setdefault(digest, (path,container,size))
    if not records or sum(n for _,_,n in paths.values()) > MIGRATION_MAX:
        raise ValueError("Local data archive exceeds its migration envelope or is empty")
    return records, paths, dict(excluded), next_cache


def synchronize(data, *, apply=False, verify=False, scheduled=False):
    data = data.resolve(strict=True)
    state = data / STATE
    scope_digest = private_policy(("economic_raw", "source_evidence", "processed", "supporting",
                                   "financial_handoff", "financial_facts", "sbv_research"))
    if scheduled and not state.exists():
        return {"status":"NOT_DUE"}
    with writer_lock(state.with_suffix(".lock")):
        cache_path = state.with_name("source-hashes-v1.json")
        cached = json.loads(cache_path.read_bytes()) if cache_path.exists() else {}
        rows, paths, excluded, next_cache = select_files(data, cached)
        if apply and next_cache != cached:
            write_json(cache_path, next_cache)
        inputs = az.sha(canonical([rows,scope_digest,1]))
        prior = json.loads(state.read_bytes()) if state.exists() else {}
        if scheduled and prior.get("inputs") == inputs and not verify:
            return {"status":"NO_CHANGE","uploaded":0,"uploaded_bytes":0}
        with az.connect() as svc:
            remote = {}
            for container in az.CONTAINERS:
                for prefix in (az.PREFIX+"objects/", PREFIX+"objects/"):
                    for b in svc.get_container_client(container).list_blobs(name_starts_with=prefix,include=["metadata"]):
                        h = b.name.rsplit("/",1)[-1]
                        if h in paths and az.info_matches(b,h,paths[h][2]):
                            remote.setdefault(h,(container,b.name))
            pending = sum(size for h, (_, _, size) in paths.items() if h not in remote)
            if apply and (pending or prior.get("inputs") != inputs):
                current_bytes = sum(b.size for c in az.CONTAINERS for b in svc.get_container_client(c).list_blobs())
                # Reserve the maximum verified manifest size in addition to new objects.
                if current_bytes + pending + 4_000_000 > 5_000_000_000:
                    raise ValueError("Private archive exceeds the reviewed storage budget")
            def transfer(item):
                h,(path,preferred,n) = item
                container,name = remote.get(h,(preferred,PREFIX+"objects/"+h))
                target = svc.get_blob_client(container,name)
                created = False
                if h not in remote and apply:
                    raw = path.read_bytes()
                    if len(raw)!=n or az.sha(raw)!=h:
                        raise ValueError("Source changed during transfer")
                    created=az.put(target,raw,h)
                    # Every newly copied object is read back from private Blob.
                    az.verified_read(target,h,n)
                elif verify and h in remote:
                    az.verified_read(target,h,n)
                return h,{"container":container,"blob":name,"bytes":n},created
            with ThreadPoolExecutor(max_workers=3) as pool:
                result=list(pool.map(transfer, sorted(paths.items())))
            objects={h:spec for h,spec,_ in result}
            payload=canonical({"schema_version":1,"purpose":"private_research_backup",
                               "authorization":POLICY,"policy_sha256":scope_digest,"objects":objects,"files":rows})
            if len(payload) > 4_000_000:
                raise ValueError("Private manifest exceeds its reserved capacity")
            digest=az.sha(payload)
            target=svc.get_blob_client("metadata",PREFIX+"manifests/"+digest+".json")
            exists=target.exists()
            new_manifest=False
            if apply:
                if not exists:
                    new_manifest=az.put(target,payload,digest)
                if new_manifest or verify or prior.get("manifest")!=digest:
                    az.verified_read(target,digest,len(payload))
                elif not az.info_matches(target.get_blob_properties(),digest,len(payload)):
                    raise ValueError("Previously validated manifest no longer matches")
            uploaded=sum(int(created) for _,_,created in result)+int(new_manifest)
            added=sum(spec["bytes"] for _,spec,created in result if created)+int(new_manifest)*len(payload)
            receipt={"inputs":inputs,"manifest":digest,"manifest_bytes":len(payload),"files":len(rows),
                     "unique_objects":len(objects),"distinct_bytes":sum(v["bytes"] for v in objects.values()),
                     "excluded":excluded,"policy_id":POLICY}
            if apply and receipt != prior:
                write_json(state,receipt)
            return {**receipt,"status":("UPDATED" if uploaded else "NO_CHANGE") if apply else "PLAN",
                    "uploaded":uploaded,"uploaded_bytes":added,"reused":len(remote),
                    "pending_data_bytes_at_start":sum(n for h,(_,_,n) in paths.items() if h not in remote)}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir",required=True,type=Path)
    cli.add_argument("--apply",action="store_true")
    cli.add_argument("--verify",action="store_true",help="Read back existing objects as well as new ones")
    a=cli.parse_args()
    print(json.dumps(synchronize(a.data_dir,apply=a.apply,verify=a.verify)))
