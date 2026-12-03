"""Export the reviewed public runtime from an exact local Git revision to a fresh directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from src.platform_data.manifest import ROOT, SOFTWARE, build
from src.platform_data.etl import PUBLIC_FILES

EDITION = "data/metadata/platform_release_manifest.json"
GUIDE = ("docs/design/WORKSPACE.md", *(f"docs/design/{page}.png" for page in
                                      ("macro", "industry", "screener", "stock", "reports")))


def git(*args, root):
    return subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.PIPE).stdout


def export(destination, revision="HEAD", root=ROOT):
    root = Path(root).resolve(strict=True)
    destination = Path(destination).absolute()
    if destination.is_symlink() or destination.exists():
        raise ValueError("Use a fresh destination outside all checkouts")
    destination = destination.parent.resolve(strict=True) / destination.name
    inside_checkout = subprocess.run(["git", "-C", str(destination.parent), "rev-parse", "--is-inside-work-tree"],
                                     capture_output=True).returncode == 0
    if destination.is_relative_to(root) or inside_checkout:
        raise ValueError("Keep the deliverable outside all Git checkouts")
    commit = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}", root=root).decode().strip()
    data = tuple("data/" + name for name in PUBLIC_FILES) + ("data/metadata/azure_publication.json",)
    runtime = tuple(sorted((*SOFTWARE, *data)))
    names = (*runtime, EDITION, *GUIDE)
    if len(names) != len(set(names)):
        raise ValueError("Duplicate path in public release contract")
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp) / "public"
        hashes = {}
        total = 0
        for name in names:
            payload = git("cat-file", "blob", commit + ":" + name, root=root)
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            hashes[name] = hashlib.sha256(payload).hexdigest()
            total += len(payload)
        approved = json.loads((staging / EDITION).read_bytes())
        if build(staging) != approved or set(approved["files"]) != set(runtime):
            raise ValueError("Runtime differs from the reviewed public release manifest")
        checksum_file = "".join(f"{hashes[n]}  {n}\n" for n in sorted(hashes)).encode("utf8")
        (staging / "SHA256SUMS").write_bytes(checksum_file)
        actual = {p.relative_to(staging).as_posix() for p in staging.rglob("*") if p.is_file()}
        if actual != {*names, "SHA256SUMS"} or any(hashlib.sha256((staging/n).read_bytes()).hexdigest() != sha
                                                     for n,sha in hashes.items()):
            raise ValueError("Staged public files failed the transfer check")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        os.rename(staging, destination)
    return {"source_commit": commit, "destination": str(destination), "files": len(names)+1,
            "verified_runtime_files": len(runtime), "bytes": total + len(checksum_file),
            "sha256sums_sha256": hashlib.sha256(checksum_file).hexdigest(),
            "start": "BIZMATH.bat --design"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True, help="Fresh directory with an existing parent")
    parser.add_argument("--revision", default="HEAD", help="Reviewed local commit or ref")
    args = parser.parse_args()
    print(json.dumps(export(args.destination,args.revision), ensure_ascii=False, indent=2))
