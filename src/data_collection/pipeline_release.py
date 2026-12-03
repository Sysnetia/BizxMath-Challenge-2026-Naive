"""Local candidate workspace and immutable macro releases. No remote I/O."""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .macro_http import atomic_write, write_json


OUTPUTS = (
    "processed/macro_observations.csv", "processed/macro_coverage.csv",
    "processed/report_extracted_facts.csv", "processed/mvp_observations.csv",
    "processed/supporting_observations.csv", "metadata/document_catalog.csv",
    "metadata/series_freshness.csv", "metadata/wdi_vintages.csv",
    "metadata/historical_coverage.csv", "metadata/indicator_inventory.csv",
)
PRIVATE_QUEUE = "metadata/report_review_queue.csv"
RAW_DIRS = ("macro", "reports", "wdi-vintages", "update-replay", "sbv_exports", "sbv_pdf_research")
VIEWS = ("processed/mvp_observations.csv", "processed/supporting_observations.csv")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(root, names):
    return {name: digest(root / name) if (root / name).is_file() else None for name in names}


def read_json(path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def copy_changed(source, dest):
    if dest.is_file() and digest(dest) == digest(source):
        return
    atomic_write(dest, source.read_bytes())


def link_directory(source, link):
    source = source.resolve(strict=True)
    if link.exists() or link.is_symlink():
        if link.resolve(strict=True) != source:
            raise ValueError(f"Unexpected archive path: {link.name}")
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        env = dict(os.environ, BIZMATH_LINK_SOURCE=str(source), BIZMATH_LINK_TARGET=str(link))
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        "$ErrorActionPreference='Stop'; New-Item -ItemType Junction "
                        "-Path $env:BIZMATH_LINK_TARGET -Target $env:BIZMATH_LINK_SOURCE | Out-Null"],
                       env=env, check=True, capture_output=True, timeout=20)
    else:
        link.symlink_to(source, target_is_directory=True)


def prepare(data, home, *, resume):
    """Keep candidate tables isolated. Raw receipts and immutable originals retain their native paths."""
    work = home / "candidate"
    for name in RAW_DIRS:
        source = data / "raw" / name
        if name in ("macro", "reports", "wdi-vintages"):
            source.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            link_directory(source, work / "raw" / name)
    inputs = (*OUTPUTS, PRIVATE_QUEUE, "metadata/source_review.json", "metadata/wdi_series.json",
              "metadata/report_sources.json", "metadata/sbv_research_coverage.csv",
              "metadata/azure_publication.json", "metadata/update_replay.csv")
    for name in inputs:
        source, dest = data / name, work / name
        if resume and dest.is_file() and name in (*OUTPUTS, PRIVATE_QUEUE):
            continue
        if source.is_file():
            copy_changed(source, dest)
        elif dest.exists():
            dest.unlink()  # Only the managed candidate copy is removed.
    return work


def archive_release(home, work, results):
    files = fingerprint(work, OUTPUTS)
    if not all(files.values()):
        raise ValueError("Incomplete publication set")
    for name, sha in files.items():
        obj = home / "objects" / sha
        if obj.exists():
            if digest(obj) != sha:
                raise ValueError("Stored release object failed its checksum")
        else:
            copy_changed(work / name, obj)
    manifest = {"schema_version": 1, "files": files, "validation": results}
    payload = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    sha = hashlib.sha256(payload).hexdigest()
    path = home / "releases" / (sha + ".json")
    if not path.exists():
        atomic_write(path, payload)
    if digest(path) != sha:
        raise ValueError("Release manifest checksum mismatch")
    return sha


def finish_publication(data, home):
    """Complete an interrupted compatibility export before accepting another writer."""
    intent = home / "publishing.json"
    journal = read_json(intent)
    if journal is None:
        return
    sha = journal["snapshot"]
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Invalid local snapshot ID")
    path = home / "releases" / (sha + ".json")
    if digest(path) != sha:
        raise ValueError("Release manifest checksum mismatch")
    manifest = read_json(path)
    if set(manifest["files"]) != set(OUTPUTS):
        raise ValueError("Unexpected release paths")
    for name, expected in manifest["files"].items():
        obj = home / "objects" / expected
        if not re.fullmatch("[0-9a-f]{64}", expected) or digest(obj) != expected:
            raise ValueError("Release object checksum mismatch")
    write_json(home / "current.json", {"snapshot": sha})
    for name, expected in manifest["files"].items():
        copy_changed(home / "objects" / expected, data / name)
    queue = home / "candidate" / PRIVATE_QUEUE
    if queue.exists():
        copy_changed(queue, data / PRIVATE_QUEUE)
    intent.unlink()


def view_paths(data, *names):
    """Readers resolve the published generation while compatibility CSVs are being replaced."""
    home = data / "raw/pipeline"
    pointer = read_json(home / "current.json")
    if not pointer:
        return [data / name for name in names]
    sha = pointer["snapshot"]
    if not set(names) <= {*VIEWS, "metadata/document_catalog.csv"} or not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("Invalid local release reference")
    path = home / "releases" / (sha + ".json")
    if digest(path) != sha:
        raise ValueError("Invalid release manifest")
    files = read_json(path)["files"]
    objects = [files[name] for name in names]
    if not all(re.fullmatch("[0-9a-f]{64}", value) for value in objects):
        raise ValueError("Invalid release object reference")
    return [home / "objects" / value for value in objects]


def changes(before, after):
    """Only compare keyed records when the underlying table actually changed."""
    def index(path):
        if not path.is_file():
            return {}
        with path.open(encoding="utf8", newline="") as stream:
            return {(r["code"], r["period"]): r["value"] for r in csv.DictReader(stream)}
    old, new = index(before), index(after)
    result = {}
    for code, period in sorted(old.keys() | new.keys()):
        key = code, period
        if old.get(key) == new.get(key):
            continue
        kind = "added" if key not in old else "withdrawn" if key not in new else "revised"
        result.setdefault(code, {}).setdefault(kind, []).append(period)
    return result


def inventory_excel(data, home, config):
    """Refresh the optional review workbook only when its verified inputs change."""
    source = data / "metadata/indicator_inventory.csv"
    dest = source.with_suffix(".xlsx")
    script = Path(__file__).with_name("export_inventory.mjs")
    inputs = {"csv": digest(source), "exporter": digest(script)}
    receipt = home / "inventory_excel.json"
    previous = read_json(receipt, {})
    if inputs == previous.get("inputs") and dest.is_file() and digest(dest) == previous.get("output"):
        return {"status": "NO_CHANGE", **previous}
    node = config.get("inventory_node") or shutil.which("node")
    if not node:
        return {"status": "BLOCKED", "reason": "Node runtime required for the optional review workbook"}
    from openpyxl import load_workbook
    env = {**os.environ, "PYTHON": sys.executable, "PYTHONUTF8": "1"}
    if config.get("inventory_node_path"):
        env["NODE_PATH"] = config["inventory_node_path"]
    with TemporaryDirectory(dir=home) as temp:
        tmp = Path(temp)
        shutil.copyfile(source, tmp / source.name)
        result = subprocess.run([node, str(script), temp], env=env, capture_output=True, timeout=120)
        if result.returncode:
            return {"status": "BLOCKED", "reason": "Inventory exporter failed; check Node and @oai/artifact-tool"}
        wb = load_workbook(tmp / dest.name)
        try:
            sheet = wb["Indicator inventory"]
            with source.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
            table = sheet.tables["IndicatorInventory"]
            if table.autoFilter is None or table.ref != sheet.dimensions or sheet.max_row != len(rows):
                raise ValueError("Workbook filter or row coverage differs from the CSV")
            for expected, actual in zip(rows, sheet.values, strict=True):
                for field, value in zip(expected, actual, strict=True):
                    if field == ("" if value is None else str(value)):
                        continue
                    if isinstance(value, (float, int)) and field and float(field) == value:
                        continue
                    raise ValueError("Workbook cell differs from the canonical CSV")
        finally:
            wb.close()
        if inputs["csv"] != digest(source):
            raise ValueError("Inventory changed during export; retry")
        copy_changed(tmp / dest.name, dest)
    proof = {"inputs": inputs, "output": digest(dest), "rows": len(rows)-1, "columns": len(rows[0])}
    write_json(receipt, proof)
    return {"status": "UPDATED", **proof}
