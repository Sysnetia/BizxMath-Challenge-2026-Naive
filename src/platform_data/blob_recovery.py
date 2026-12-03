"""Restore a pinned public database release bundle from existing private Azure containers."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from src.data_collection import azure_sync as blob

ARTIFACTS={"DATABASE_ERD.md","DATABASE_SCHEMA.sql","DATA_DICTIONARY.md",
           *("database/"+f for f in ("dictionary.json","dictionary.xlsx","lineage.json","quality.json",
              "relationships.mmd","relationships.png","relationships.svg","source_registry.json","manifest.json"))}
REUSABLE_ARTIFACTS = ARTIFACTS - {"database/manifest.json", "database/quality.json", "database/lineage.json"}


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


def _validate_pin(pin):
    release, digest = pin["release_id"], pin["bundle_sha256"]
    if not all(isinstance(k, str) and blob.DIGEST.fullmatch(k) for k in (release, digest)):
        raise ValueError("Expected two SHA-256 release identifiers")
    return release, digest


def _read_pinned_manifest(service, release, digest, limit):
    key = f"database/release-manifests/{release}/{digest}.json"
    payload = blob.verified_read(service.get_blob_client("metadata", key), digest, min(limit, 65536))
    manifest = json.loads(payload)
    schema = manifest["schema_version"]
    if manifest["release_id"] != release or type(schema) is not int or not 1 <= schema <= 999:
        raise ValueError("Invalid release identity")
    backup = f"bizmath-{release}-v{schema}"
    migrations = {f"migrations/{i:03}.sql" for i in range(1, schema+1)}
    required = ARTIFACTS | migrations | {backup+".json", backup+".dump"}
    entries = manifest["files"]
    if len(entries) != len(required) or {f["label"] for f in entries} != required:
        raise ValueError("Unrecognized files in database recovery bundle")
    for entry in entries:
        label, sha = entry["label"], entry["sha256"]
        origin = entry.get("origin_release_id", release)
        prefix = ("backups" if label == backup+".dump" else "backup-manifests" if label == backup+".json"
                  else "migrations" if label in migrations else "artifacts")
        container = "processed" if prefix == "backups" else "metadata"
        location = f"database/{prefix}/{origin}/{sha}{Path(label).suffix}"
        if (not all(isinstance(k, str) and blob.DIGEST.fullmatch(k) for k in (origin, sha))
                or origin != release and label not in migrations and label not in REUSABLE_ARTIFACTS
                or type(entry["bytes"]) is not int or entry["bytes"] <= 0
                or (location, container) != (entry["blob"], entry["container"])):
            raise ValueError("Inconsistent backup object locator")
    return manifest, payload


def publish_bundle(docs,backup,approved=None,limit=64*1024**2):
    payload, sources = plan_bundle(docs, backup)
    manifest = json.loads(payload)
    release = manifest["release_id"]
    files = manifest["files"]
    file_bytes = sum(f["bytes"] for f in files)
    if file_bytes + len(payload) > limit or limit > 64*1024**2:
        raise ValueError("Bundle outside approved budget")
    with blob.connect(("metadata", "processed")) as service:
        previous_pin = docs / "database/blob_publication.json"
        if previous_pin.is_symlink() or previous_pin.resolve() != previous_pin.absolute():
            raise ValueError("Invalid publication receipt path")
        if previous_pin.exists():
            prior_release, prior_digest = _validate_pin(json.loads(previous_pin.read_bytes()))
            previous, _ = _read_pinned_manifest(service, prior_release, prior_digest, limit)
            previous_files = {f["label"]: f for f in previous["files"]}
            for entry in files:
                label = entry["label"]
                prior = previous_files.get(label)
                if not prior or not (label in REUSABLE_ARTIFACTS or label.startswith("migrations/")):
                    continue
                origin = prior.get("origin_release_id", previous["release_id"])
                if origin != release and (prior["sha256"], prior["bytes"]) == (entry["sha256"], entry["bytes"]):
                    entry.update(blob=prior["blob"], origin_release_id=origin)
            payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        digest = blob.sha(payload)
        if approved and approved != digest:
            raise ValueError("Requested version differs from reviewed bundle")
        total = file_bytes + len(payload)
        if total > limit:
            raise ValueError("Bundle outside approved budget")
        items = [*files, {"label": None, "container": "metadata", "bytes": len(payload), "sha256": digest,
                          "blob": f"database/release-manifests/{release}/{digest}.json"}]
        missing = {}
        for entry in items:
            key = (entry["container"], entry["blob"])
            obj = service.get_blob_client(*key)
            if obj.exists():
                if not blob.info_matches(obj.get_blob_properties(), entry["sha256"], entry["bytes"]):
                    raise ValueError("Remote object metadata conflict")
            elif "origin_release_id" in entry:
                raise ValueError("Missing object from previously published release")
            else:
                missing[key] = entry["bytes"]
        if approved:
            created = {}
            for entry in items:
                key = (entry["container"], entry["blob"])
                obj = service.get_blob_client(*key)
                if missing.pop(key, None) is not None:
                    raw = sources[entry["label"]].read_bytes() if entry["label"] else payload
                    if blob.sha(raw) != entry["sha256"]:
                        raise ValueError("Source artifact changed during publication")
                    if blob.put(obj, raw, entry["sha256"]):
                        created[key] = entry["bytes"]
                blob.verified_read(obj, entry["sha256"], entry["bytes"])
            missing = created
    return {"release_id": release, "bundle_sha256": digest, "mode": "verified" if approved else "plan",
            "objects": len(items), "bytes": total, "new_objects": len(missing), "delta_bytes": sum(missing.values())}

def restore_bundle(pin,dest,limit=64*1024**2):
    release,digest=_validate_pin(pin)
    dest=Path(dest).absolute()
    if dest!=dest.resolve() or dest.exists():
        raise ValueError("Choose a new recovery directory")
    if not 0 < limit <= 64*1024**2:
        raise ValueError("Recovery budget exceeds the approved envelope")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with blob.connect(("metadata","processed")) as service:
        manifest,payload=_read_pinned_manifest(service,release,digest,limit)
        backup=f"bizmath-{release}-v{manifest['schema_version']}"
        entries=manifest["files"]
        total=len(payload)+sum(f["bytes"] for f in entries)
        if total>limit:
            raise ValueError("Recovery volume exceeds budget")
        with TemporaryDirectory(dir=dest.parent) as tmp:
            candidate=Path(tmp)/"bundle"
            candidate.mkdir()
            for entry in entries:
                label=entry["label"]
                obj=service.get_blob_client(entry["container"],entry["blob"])
                raw=blob.verified_read(obj,entry["sha256"],entry["bytes"])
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
