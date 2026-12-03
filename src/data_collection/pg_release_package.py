"""Prepare an immutable public FX release for the PostgreSQL Blob worker."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from src.platform_data.db import connection
from src.platform_data.etl import PUBLIC_FILES, canonical, digest, sync
from src.platform_data.postgres_sync import TABLES, fingerprint, keyed_rows
from . import azure_sync as blob
from .cloud_release import copy_bundle, source_rights

FX = "usd_vnd_norges_cross_mid_d"
CHANGING_FILES = {"processed/mvp_observations.csv", "metadata/indicator_inventory.csv",
                  "metadata/series_freshness.csv"}
TABLE_KEYS = {"observations": FX, "indicators": FX, "source_health": "norges_fx"}
MAX_PACKAGE = 128 * 1024
MAX_TRANSFER = 8 * 1024 * 1024


def parse_snapshot(payload, publication):
    if len(payload) > blob.MAX_SNAPSHOT_BYTES or digest(payload) != publication["snapshot_sha256"]:
        raise ValueError("Blob snapshot size or checksum differs from publication")
    doc = json.loads(payload)
    if doc["owner"] != blob.OWNER or doc["version"] != 3:
        raise ValueError("Unexpected snapshot owner or version")
    entries = {}
    for entry in doc["files"]:
        path = entry["path"]
        if (path in entries or blob.route(path) != entry["container"] or
                not blob.DIGEST.fullmatch(entry["sha256"]) or type(entry["size"]) != int or entry["size"] < 0):
            raise ValueError("Invalid snapshot entry")
        entries[path] = entry
    if set(publication["views"]) != {"mvp", "supporting"}:
        raise ValueError("Incomplete view receipt")
    for layer, view in publication["views"].items():
        path = f"data/processed/{layer}_observations.csv"
        if (view["path"], view["sha256"]) != (path, entries[path]["sha256"]):
            raise ValueError("Source snapshot and view receipt disagree")
    return entries


def project(source, work, snapshot=None):
    source = Path(source).resolve()
    stage = work / "data"
    publication = json.loads((source / "metadata/azure_publication.json").read_bytes())
    if snapshot is None:
        # The predecessor must also match the current database tip during promotion.
        entries = json.loads((source / "metadata/platform_release_manifest.json").read_bytes())["files"]
    else:
        entries = parse_snapshot(snapshot, publication)
    copy_bundle(source, stage, entries, publication)
    if snapshot is not None:
        source_rights(stage, entries)
    db_path = work / "public.sqlite3"
    release = sync(stage, db_path)["release_id"]
    with connection(db_path, readonly=True) as db:
        inputs = json.loads(db.execute("SELECT inputs_json FROM releases WHERE release_id=?", (release,)).fetchone()[0])
        if inputs["finance_publication"] != "disabled":
            raise ValueError("Only public macro releases are eligible")
        tables = {name: keyed_rows(db, name) for name in TABLES}
    return release, inputs, tables, stage


def make_changes(old, new):
    before, after, changes = {}, {}, {}
    for table in TABLES:
        prior, latest = old[table], new[table]
        if table not in TABLE_KEYS:
            if prior != latest:
                raise ValueError("Unrelated table changed: " + table)
            continue
        if prior.keys() - latest.keys():
            raise ValueError("Removal requires the full release workflow")
        before[table] = {"count": len(prior), "projection": fingerprint(prior)}
        after[table] = {"count": len(latest), "projection": fingerprint(latest)}
        delta = []
        for key in sorted(latest):
            row, previous = latest[key], prior.get(key)
            if row == previous:
                continue
            if key[0] != TABLE_KEYS[table] or (previous is None and table != "observations"):
                raise ValueError("Non-FX or unsupported change in " + table)
            delta.append({"row": row, "before": previous})
        if len(delta) > (14 if table == "observations" else 1):
            raise ValueError("Change exceeds the daily FX worker budget")
        changes[table] = delta
    return before, after, changes


def store_bytes(path, payload):
    # Atomic create-only publication; concurrent producers must agree byte-for-byte.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(payload)
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != payload:
                raise ValueError("Existing object differs from its content address")
    finally:
        temp.unlink(missing_ok=True)


def build(prior_data, candidate_data, snapshot_bytes, output_dir):
    if os.getenv("BIZMATH_FINANCE_RELEASE_SHA256"):
        raise ValueError("Financial inputs cannot enter a macro release package")
    with tempfile.TemporaryDirectory() as tmp:
        prior_id, old_inputs, old, _ = project(prior_data, Path(tmp) / "previous")
        candidate, inputs, new, stage = project(candidate_data, Path(tmp) / "candidate", snapshot_bytes)
        if any(inputs[k] != old_inputs[k] for k in inputs if k not in CHANGING_FILES):
            raise ValueError("Unrelated release input changed")
        before, after, changes = make_changes(old, new)
        if (prior_id != candidate) != bool(changes["observations"]):
            raise ValueError("FX promotion requires a changed fixing")
        sizes = {name: (stage / name).stat().st_size for name in PUBLIC_FILES}
        envelope = dict(version=1, predecessor=prior_id, candidate=candidate, inputs=inputs,
                        sizes=sizes, before=before, after=after, changes=changes)
        payload = canonical(envelope).encode()
        if len(payload) > MAX_PACKAGE or len(payload) + sum(sizes.values()) > MAX_TRANSFER:
            raise ValueError("Release exceeds the PostgreSQL worker budget")
        sha = digest(payload)
        dest = Path(output_dir).resolve() / "objects"
        for name in PUBLIC_FILES:
            item = (stage / name).read_bytes()
            if digest(item) != inputs[name]:
                raise ValueError("Unpinned source payload")
            store_bytes(dest / inputs[name], item)
        store_bytes(dest / sha, payload)
    return dict(envelope=envelope, package_sha256=sha, package_bytes=len(payload),
                candidate_release=candidate, expected_release=prior_id)


def remote_plan(package, service):
    from azure.core.exceptions import ResourceNotFoundError
    envelope = package["envelope"]
    objects = [(n.split("/", 1)[0], blob.PREFIX + "objects/" + envelope["inputs"][n],
                envelope["inputs"][n], envelope["sizes"][n]) for n in PUBLIC_FILES]
    objects.append(("metadata", blob.PREFIX + "pg-release-v1/" + package["package_sha256"] + ".json",
                    package["package_sha256"], package["package_bytes"]))
    missing = []
    for container, key, sha, size in objects:
        try:
            props = service.get_blob_client(container, key).get_blob_properties()
        except ResourceNotFoundError:
            missing.append({"container": container, "path": key, "sha256": sha, "bytes": size})
            continue
        if not blob.info_matches(props, sha, size):
            raise ValueError("Stored object metadata differs: " + key)
    return {"objects_checked": len(objects), "missing": missing, "upload_bytes": sum(x["bytes"] for x in missing)}


def publish(package, service, dest, *, approved_package, max_bytes, cost_reviewed):
    """Publish only missing immutable objects, with the approval envelope last."""
    if (not cost_reviewed or not approved_package or package["package_sha256"] != approved_package
            or not 0 < max_bytes <= MAX_TRANSFER):
        raise ValueError("Expected the reviewed package digest and a bounded transfer budget")
    if package["candidate_release"] == package["expected_release"]:
        raise ValueError("An unchanged production release needs no package upload")
    plan = remote_plan(package, service)
    if plan["upload_bytes"] > max_bytes:
        raise ValueError("Missing objects exceed the approved transfer budget")
    # Check all local bytes before the first PUT. Interrupted transfers can safely resume.
    pending = []
    for obj in plan["missing"]:
        body = (Path(dest) / "objects" / obj["sha256"]).read_bytes()
        if len(body) != obj["bytes"] or digest(body) != obj["sha256"]:
            raise ValueError("Local object differs from plan")
        pending.append((obj, body))
    uploaded = 0
    for obj, body in pending:
        client = service.get_blob_client(obj["container"], obj["path"])
        uploaded += int(blob.put(client, body, obj["sha256"]))
        blob.verified_read(client, obj["sha256"], obj["bytes"])
    return {"status": "STAGED" if uploaded else "NO_CHANGE", "created": uploaded,
            "objects_checked": plan["objects_checked"], "verified_transfer_bytes": plan["upload_bytes"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--previous-data", type=Path, required=True)
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--snapshot-manifest", type=Path, required=True)
    p.add_argument("--dest", type=Path, required=True)
    p.add_argument("--remote-plan", action="store_true")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--approved-package", help="Operator-approved SHA-256 of this immutable envelope")
    p.add_argument("--max-bytes", type=int, default=0, help="Approved maximum upload bytes")
    p.add_argument("--cost-reviewed", action="store_true")
    args = p.parse_args()
    package = build(args.previous_data, args.data_dir, args.snapshot_manifest.read_bytes(), args.dest)
    summary = {k: v for k, v in package.items() if k != "envelope"}
    summary["changed_rows"] = {k: len(v) for k, v in package["envelope"]["changes"].items()}
    if args.remote_plan or args.apply:
        with blob.connect(("metadata", "processed")) as service:
            if args.apply:
                summary["publication"] = publish(package, service, args.dest, approved_package=args.approved_package,
                                                  max_bytes=args.max_bytes, cost_reviewed=args.cost_reviewed)
            else:
                summary["plan"] = remote_plan(package, service)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
