"""Restore a pinned public database release bundle from existing private Azure containers."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from src.data_collection import azure_sync as blob

ARTIFACTS={"DATABASE_ERD.md","DATABASE_SCHEMA.sql","DATA_DICTIONARY.md",
           *("database/"+f for f in ("dictionary.json","dictionary.xlsx","lineage.json","quality.json",
              "relationships.mmd","relationships.png","relationships.svg","source_registry.json","manifest.json"))}



def plan_bundle(artifact_dir,backup_manifest):
    """Bind catalog outputs, migration code, and the reviewed public-only dump to their receipts."""
    import hashlib
    from .postgres_sync import MIGRATIONS
    from .postgres_backup import file_sha
    release_manifest=artifact_dir/"database/manifest.json"
    db_meta=json.loads(release_manifest.read_bytes())
    backup=json.loads(backup_manifest.read_bytes())
    release=backup["release_id"]
    version=backup["schema_version"]
    if (not blob.DIGEST.fullmatch(release) or version!=db_meta["schema_version"] or release!=db_meta["release_id"]
            or backup.get("scope")!="verified public schema" or backup["tables"]["financial_facts"]["rows"]
            or backup["tables"]["financial_quality"]["rows"] or backup["tables"]["benchmarks"]["rows"]
            or set(db_meta["artifacts"])!=ARTIFACTS-{"database/manifest.json"}):
        raise ValueError("Only complete reviewed public macro backups may be published")
    base=f"bizmath-{release}-v{version}"
    if backup_manifest.name!=base+".json" or backup["file"]!=base+".dump":
        raise ValueError("Unexpected backup filename")
    entries=[]
    sources={}
    def add(path,label,prefix,digest=None):
        if path.is_symlink() or not path.is_file() or path.resolve()!=path.absolute():
            raise ValueError("Invalid backup artifact path")
        sha=file_sha(path)
        if digest is not None and sha!=digest:
            raise ValueError("Artifact differs from reviewed digest")
        container="processed" if prefix=="backups" else "metadata"
        key=f"database/{prefix}/{release}/{sha}{path.suffix}"
        entries.append({"label":label,"sha256":sha,"bytes":path.stat().st_size,"container":container,"blob":key})
        sources[label]=path
    for name in sorted(db_meta["artifacts"]):
        add(artifact_dir/name,name,"artifacts",db_meta["artifacts"][name]["sha256"])
    for i in range(1,version+1):
        name=f"{i:03}.sql"
        path=MIGRATIONS/name
        if hashlib.sha256(path.read_bytes().replace(b"\r\n",b"\n")).hexdigest()!=db_meta["migrations"][name]:
            raise ValueError("Migration differs from database")
        add(path,"migrations/"+name,"migrations")
    add(release_manifest,"database/manifest.json","artifacts")
    add(backup_manifest.with_name(backup["file"]),backup["file"],"backups",backup["sha256"])
    add(backup_manifest,backup_manifest.name,"backup-manifests")
    manifest={"files":entries,"release_id":release,"schema_version":version,
              "artifact_commit":db_meta["source_commit"],"backup_commit":backup["source_commit"]}
    payload=json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()
    return payload,sources


def publish_bundle(docs,backup,approved=None,limit=64*1024**2):
    payload,sources=plan_bundle(docs,backup)
    digest=blob.sha(payload)
    manifest=json.loads(payload)
    if approved and approved!=digest:
        raise ValueError("Requested version differs from reviewed bundle")
    total=sum(f["bytes"] for f in manifest["files"])+len(payload)
    if total>limit or limit>64*1024**2:
        raise ValueError("Bundle outside approved budget")
    pin={"release_id":manifest["release_id"],"bundle_sha256":digest}
    items=[*manifest["files"],{"label":None,"container":"metadata","bytes":len(payload),"sha256":digest,
           "blob":f"database/release-manifests/{manifest['release_id']}/{digest}.json"}]
    missing=[]
    with blob.connect(("metadata","processed")) as service:
        for index,f in enumerate(items):
            obj=service.get_blob_client(f["container"],f["blob"])
            if obj.exists():
                if not blob.info_matches(obj.get_blob_properties(),f["sha256"],f["bytes"]):
                    raise ValueError("Remote object metadata conflict")
            else:
                missing.append(index)
        if approved:
            for index,f in enumerate(items):
                obj=service.get_blob_client(f["container"],f["blob"])
                if index in missing:
                    raw=sources[f["label"]].read_bytes() if f["label"] else payload
                    if blob.sha(raw)!=f["sha256"]:
                        raise ValueError("Source artifact changed during publication")
                    blob.put(obj,raw,f["sha256"])
                blob.verified_read(obj,f["sha256"],f["bytes"])
    return {**pin,"mode":"verified" if approved else "plan","objects":len(items),"bytes":total,
            "new_objects":len(missing),"delta_bytes":sum(items[i]["bytes"] for i in missing)}

def restore_bundle(pin,dest,limit=64*1024**2):
    release=pin["release_id"]
    digest=pin["bundle_sha256"]
    if not all(isinstance(k,str) and blob.DIGEST.fullmatch(k) for k in (release,digest)):
        raise ValueError("Expected two SHA-256 release identifiers")
    dest=Path(dest).absolute()
    if dest!=dest.resolve() or dest.exists():
        raise ValueError("Choose a new recovery directory")
    if not 0 < limit <= 64*1024**2:
        raise ValueError("Recovery budget exceeds the approved envelope")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with blob.connect(("metadata","processed")) as service:
        receipt=service.get_blob_client("metadata",f"database/release-manifests/{release}/{digest}.json")
        payload=blob.verified_read(receipt,digest,min(limit,65536))
        manifest=json.loads(payload)
        schema=manifest["schema_version"]
        if manifest["release_id"]!=release or type(schema) is not int or schema<1 or schema>999:
            raise ValueError("Invalid release identity")
        backup=f"bizmath-{release}-v{schema}"
        entries=manifest["files"]
        required=ARTIFACTS|{f"migrations/{i:03}.sql" for i in range(1,schema+1)}|{backup+".json",backup+".dump"}
        if len(entries)!=len(required) or {f["label"] for f in entries}!=required:
            raise ValueError("Unrecognized files in database recovery bundle")
        total=len(payload)+sum(f["bytes"] for f in entries)
        if total>limit:
            raise ValueError("Recovery volume exceeds budget")
        with TemporaryDirectory(dir=dest.parent) as tmp:
            candidate=Path(tmp)/"bundle"
            candidate.mkdir()
            for entry in entries:
                label=entry["label"]
                prefix=("backups" if label.endswith(".dump") else "backup-manifests" if label==backup+".json"
                        else "migrations" if label.startswith("migrations/") else "artifacts")
                container="processed" if prefix=="backups" else "metadata"
                sha=entry["sha256"]
                location=f"database/{prefix}/{release}/{sha}{Path(label).suffix}"
                if (not blob.DIGEST.fullmatch(sha) or type(entry["bytes"]) is not int or entry["bytes"]<=0
                        or (location,container)!=(entry["blob"],entry["container"])):
                    raise ValueError("Inconsistent backup object locator")
                raw=blob.verified_read(service.get_blob_client(container,location),sha,entry["bytes"])
                if len(raw)!=entry["bytes"]:
                    raise ValueError("Recovery object length mismatch")
                target=candidate/label
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(raw)
            (candidate/"release-manifest.json").write_bytes(payload)
            candidate.rename(dest)
    return {"release_id":release,"verified_objects":len(entries)+1,"bytes":total,"backup_manifest":str(dest/(backup+".json"))}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pin",type=Path,required=True)
    parser.add_argument("--destination",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(restore_bundle(json.loads(args.pin.read_bytes()),args.destination)))
