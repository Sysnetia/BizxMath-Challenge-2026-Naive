"""Publish or recover an explicitly reviewed PostgreSQL release in the existing private containers."""
import argparse
import json
import re
from pathlib import Path

from src.data_collection import azure_sync as blob
from .etl import canonical
from .postgres_backup import file_sha
from .postgres_sync import MIGRATIONS

ASSETS = {"DATABASE_SCHEMA.sql","DATABASE_ERD.md","DATA_DICTIONARY.md","database/dictionary.json",
          "database/dictionary.xlsx","database/relationships.mmd","database/relationships.svg","database/relationships.png",
          "database/quality.json","database/lineage.json","database/source_registry.json"}
MAX_BYTES = 64*1024*1024


def package(docs,backup_manifest):
    manifest = docs/"database/manifest.json"
    artifacts = json.loads(manifest.read_bytes())
    backup = json.loads(backup_manifest.read_bytes())
    release = artifacts["release_id"]
    if (not blob.DIGEST.fullmatch(release) or set(artifacts["artifacts"]) != ASSETS
        or release != backup["release_id"] or artifacts["schema_version"] != backup["schema_version"]
        or backup.get("scope") != "verified public schema"):
        raise ValueError("Expected matching verified public archive and catalog manifests")
    # A new financial or historical revision payload needs its own backup/storage rights review.
    if any(backup["tables"][name]["rows"] for name in ("financial_facts","financial_quality","benchmarks","revisions")):
        raise ValueError("This export scope excludes financial datasets and previous revision payloads")
    files = []
    def add(container,kind,label,data,sha):
        if len(data)>MAX_BYTES or blob.sha(data)!=sha:
            raise ValueError("Unexpected approved payload for "+label)
        key = "database/"+kind+"/"+release+"/"+sha+Path(label).suffix
        files.append((container,key,label,sha,data))
    for label,record in sorted(artifacts["artifacts"].items()):
        data = (docs/label).read_bytes()
        if len(data)!=record["bytes"]:
            raise ValueError("Artifact size mismatch")
        add("metadata","artifacts",label,data,record["sha256"])
    for p in sorted(MIGRATIONS.glob("*.sql")):
        add("metadata","migrations","migrations/"+p.name,p.read_text(encoding="utf8").encode(),artifacts["migrations"][p.name])
    add("metadata","artifacts","database/manifest.json",manifest.read_bytes(),file_sha(manifest))
    filename = "bizmath-"+release+"-v"+str(backup["schema_version"])+".dump"
    if backup["file"]!=filename or backup["bytes"]>MAX_BYTES:
        raise ValueError("Unexpected backup name or size")
    add("processed","backups",filename,backup_manifest.with_name(filename).read_bytes(),backup["sha256"])
    add("metadata","backup-manifests",backup_manifest.name,backup_manifest.read_bytes(),file_sha(backup_manifest))
    index = {"release_id":release,"schema_version":backup["schema_version"],"artifact_commit":artifacts["source_commit"],
             "backup_commit":backup["source_commit"],"files":[{"container":c,"blob":k,"label":n,"sha256":s,"bytes":len(b)}
                     for c,k,n,s,b in files]}
    raw = canonical(index).encode()
    pin = blob.sha(raw)
    files.append(("metadata",f"database/release-manifests/{release}/{pin}.json","release-index.json",pin,raw))
    if sum(len(item[-1]) for item in files)*2>MAX_BYTES:
        raise ValueError("Upload and readback exceed the transfer envelope")
    return pin,files


def run(mode,docs,manifest,approved,dest):
    pin,files = package(docs,manifest)
    result = {"package_sha256":pin,"release_index":files[-1][1],"objects":len(files),"upload_bytes":0,"verified_bytes":0,
              "payload_bytes":sum(len(f[-1]) for f in files)}
    if mode=="plan":
        return result
    if pin!=approved:
        raise ValueError("The selected package differs from the reviewed plan")
    with blob.connect(("metadata","processed")) as service:
        for container,key,label,sha,data in files:
            client = service.get_blob_client(container,key)
            exists = client.exists()
            if not exists and mode=="publish" and blob.put(client,data,sha):
                result["upload_bytes"]+=len(data)
            if not exists and mode=="verify":
                raise ValueError("Missing "+label)
            if mode=="verify" or not exists:
                recovered = blob.verified_read(client,sha,len(data))
                result["verified_bytes"]+=len(recovered)
                if dest:
                    path = dest/label
                    path.parent.mkdir(parents=True,exist_ok=True)
                    if path.exists() and file_sha(path)!=sha:
                        raise ValueError("Different file exists at recovery destination")
                    if not path.exists():
                        path.write_bytes(recovered)
            elif not blob.info_matches(client.get_blob_properties(),sha,len(data)):
                raise ValueError("Immutable object differs: "+label)
    return result


def recover(index_key,dest):
    match = re.fullmatch(r"database/release-manifests/([0-9a-f]{64})/([0-9a-f]{64})\.json",index_key)
    if not match:
        raise ValueError("Provide a content-addressed release index from the recovery receipt")
    release,pin = match.groups()
    with blob.connect(("metadata","processed")) as service:
        index = blob.verified_read(service.get_blob_client("metadata",index_key),pin,128*1024)
        document = json.loads(index)
        files = document["files"]
        archive = f"bizmath-{release}-v{int(document['schema_version'])}"
        allowed = ASSETS | {"database/manifest.json",archive+".dump",archive+".json"}
        if (document["release_id"]!=release or len(files)>128 or len({f["label"] for f in files}) != len(files)
            or not allowed <= {f["label"] for f in files} or sum(f["bytes"] for f in files)>MAX_BYTES):
            raise ValueError("Invalid backup index")
        for f in files:
            name,sha,container = f["label"],f["sha256"],f["container"]
            if not blob.DIGEST.fullmatch(sha) or not 0 <= f["bytes"] <= MAX_BYTES:
                raise ValueError("Invalid recovery object size or checksum")
            if name==archive+".dump":
                expected = ("processed","backups")
            elif name==archive+".json":
                expected = ("metadata","backup-manifests")
            elif name in allowed:
                expected = ("metadata","artifacts")
            elif re.fullmatch(r"migrations/[0-9]+\.sql",name):
                expected = ("metadata","migrations")
            else:
                raise ValueError("Unexpected recovery object label")
            key = f"database/{expected[1]}/{release}/{sha}{Path(name).suffix}"
            if expected[0]!=container or key!=f["blob"]:
                raise ValueError("Object outside the release namespace")
            path = dest/name
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.exists():
                if file_sha(path)!=sha:
                    raise ValueError("Recovery path contains different bytes")
                continue
            data = blob.verified_read(service.get_blob_client(container,key),sha,f["bytes"])
            if len(data)!=f["bytes"]:
                raise ValueError("Unexpected recovered length")
            path.write_bytes(data)
    return {"release_id":release,"verified_objects":len(files),"backup_manifest":str(dest/(archive+".json"))}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("plan","publish","verify","recover"))
    p.add_argument("--docs",type=Path,default=Path("docs"))
    p.add_argument("--backup-manifest",type=Path)
    p.add_argument("--index")
    p.add_argument("--approved-package")
    p.add_argument("--download-dir",type=Path)
    a=p.parse_args()
    if a.mode=="recover":
        if not a.download_dir or not a.index:
            p.error("recover requires --index and --download-dir")
        print(json.dumps(recover(a.index,a.download_dir)))
        raise SystemExit(0)
    if not a.backup_manifest:
        p.error("Provide the reviewed --backup-manifest")
    if a.download_dir and a.mode!="verify":
        p.error("--download-dir is available with verify")
    print(json.dumps(run(a.mode,a.docs,a.backup_manifest,a.approved_package,a.download_dir)))

