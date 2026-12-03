"""Render the operator-approved PostgreSQL Blob canary from the released economic package."""
import argparse
import json
from pathlib import Path
import re

from src.platform_data.etl import PUBLIC_FILES, canonical, digest
from src.platform_data.manifest import ROOT

RELEASE = "a3e765a33cd568d39aad365f7ebdec1a3394c59a9fc564c3030f36d4134aa1ba"
SNAPSHOT = "1f4612a22251e7083df4fff212aef1a1f8b3ee7dc1c89a36b692893ee8e8fed8"
MAX_BYTES = 2_450_000


def reviewed_inputs(root: Path, manifest: bytes):
    """Bind both the Blob snapshot and complete platform lineage to the authorized release."""
    if digest(manifest) != SNAPSHOT:
        raise ValueError("Snapshot differs from the authorized Blob trial")
    lineage = json.loads((root / "docs/database/lineage.json").read_bytes())
    inputs = lineage["release_inputs"]
    receipt = json.loads((root / "data/metadata/azure_publication.json").read_bytes())
    if (lineage["metadata"]["release_id"] != RELEASE or digest(canonical(inputs).encode()) != RELEASE
            or inputs.get("finance_publication") != "disabled" or set(inputs) != set(PUBLIC_FILES) | {"finance_publication"}
            or receipt["snapshot_sha256"] != SNAPSHOT or set(receipt["views"]) != {"mvp", "supporting"}):
        raise ValueError("Release identity, scope or publication receipt changed")
    doc = json.loads(manifest)
    if doc["version"] != 3 or doc["owner"] != "bizmath-macro-industry":
        raise ValueError("Unknown snapshot format")
    return inputs, receipt, doc


def promotion_plan(root: Path, manifest: bytes) -> dict:
    """Compare the eight approved platform inputs to the exact archived bytes, offline."""
    inputs, _, snapshot = reviewed_inputs(root, manifest)
    missing, changed, matched = [], [], []
    needed = {}
    for name in PUBLIC_FILES:
        path = "data/" + name
        payload = (root / path).read_bytes()
        if name == "metadata/banks.json":
            payload = payload.replace(b"\r\n", b"\n")
        if digest(payload) != inputs[name]:
            raise ValueError(f"Local platform input differs from the reviewed release: {name}")
        records = [entry for entry in snapshot["files"] if entry["path"] == path]
        if len(records) > 1:
            raise ValueError(f"Duplicate snapshot input: {name}")
        if not records:
            missing.append(name)
        elif (records[0]["sha256"] == inputs[name] and records[0]["size"] == len(payload)
              and records[0]["container"] == ("processed" if name.startswith("processed/") else "metadata")):
            matched.append(name)
        else:
            changed.append(name)
        if name in missing or name in changed:
            needed[name] = {"approved_sha256": inputs[name], "bytes": len(payload)}
    return {"release_id": RELEASE, "snapshot": SNAPSHOT, "matching": matched, "missing": missing,
            "different": changed, "required_inputs": needed, "complete_inputs": not needed}


def render(root: Path, manifest: bytes) -> str:
    """Return trusted local SQL with only digest and integer literal substitutions."""
    inputs, receipt, doc = reviewed_inputs(root, manifest)
    pins = {"RELEASE": RELEASE, "SNAPSHOT": SNAPSHOT, "MANIFEST_BYTES": len(manifest)}
    total = len(manifest)
    for layer, view in receipt["views"].items():
        path = f"data/processed/{layer}_observations.csv"
        raw = (root / path).read_bytes()
        checksum = digest(raw)
        expected = {"path": path, "container": "processed", "size": len(raw), "sha256": checksum}
        if (view["path"] != path or inputs[path.removeprefix("data/")] != checksum
                or view["sha256"] != checksum or [r for r in doc["files"] if r["path"] == path] != [expected]):
            raise ValueError(f"Mismatch in pinned {layer} provenance")
        total += len(raw)
        count = view["observations"]
        if type(count) is not int or count <= 0 or raw.count(b"\n") != count + 1:
            raise ValueError("Unexpected observation count")
        pins[layer.upper()] = checksum
        pins[layer.upper()+"_BYTES"] = len(raw)
        pins[layer.upper()+"_ROWS"] = count
    if total > MAX_BYTES:
        raise ValueError("Trial exceeds approved transfer size")
    template = (root / "scripts/postgres_blob_trial.sql").read_text(encoding="utf8")
    return re.sub(r"@([A-Z_]+)@", lambda match: str(pins[match[1]]), template)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Exact bytes of the locally saved approved Azure manifest")
    parser.add_argument("--promotion-plan", action="store_true", help="Compare platform inputs without network access")
    args = parser.parse_args()
    payload = args.manifest.read_bytes()
    if args.promotion_plan:
        print(json.dumps(promotion_plan(ROOT, payload), indent=2))
    else:
        print(render(ROOT, payload))
