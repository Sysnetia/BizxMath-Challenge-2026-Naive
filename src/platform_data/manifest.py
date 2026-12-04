"""Build or verify the files needed to serve the released public views offline."""
import argparse
import hashlib
import json
from pathlib import Path

from .etl import PUBLIC_FILES, rows
from src.data_collection.macro_http import atomic_write

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "data/metadata/platform_release_manifest.json"
SOFTWARE = (
    "data/metadata/indicator_dictionary.json", "src/platform_data/indicator_dictionary.py",
    "src/platform_data/presentation_metadata.py", "src/platform_data/team_cloud_metadata.py",
    "src/platform_data/team_finance_cloud.py", "src/platform_data/team_drive_content.py", "frontend/locale.js", "frontend/glossary.js",
    "LICENSE", "BIZMATH.bat", "scripts/platform.ps1", "scripts/cloud_workflow.py", "scripts/db_session.ps1", "scripts/operator_ip.py", "requirements/postgres.txt", "requirements/base.txt", "requirements/platform.txt", "src/__init__.py",
    "src/data_collection/__init__.py", "src/data_collection/pipeline_release.py",
    "src/data_collection/macro_http.py", "src/preprocessing/__init__.py",
    "src/preprocessing/bank_benchmarks.py", "src/preprocessing/financial_report_27.py",
    *("src/platform_data/" + name for name in (
        "__init__.py", "__main__.py", "api.py", "db.py", "etl.py", "financial_release.py",
        "manifest.py", "access.py", "private_store.py", "ops.py", "postgres.py", "research.py", "research_schema.sql",
        "market_indices.py", "news_proxy.py", "terminal_service.py",
        "migrations/001.sql", "migrations/002.sql", "migrations/003.sql")),
    *("frontend/" + name for name in (
        "index.html", "theme.css", "components.js", "api.js", "pages.js", "stock-reports.js",
        "naive-charts.js", "naive-news.js", "naive-pages.js", "app.js")),
)


def build(root):
    receipt = json.loads((root / "data/metadata/azure_publication.json").read_bytes())
    approved = {v["path"]: v["sha256"] for v in receipt["views"].values()}
    inputs = ["data/" + item for item in PUBLIC_FILES] + ["data/metadata/azure_publication.json"]
    files = {}
    for name in sorted((*SOFTWARE, *inputs)):
        content = (root / name).read_bytes()
        if name == "data/metadata/bank_master.csv":
            roster = rows(content)
            if roster.fieldnames != ["bank_id", "symbol", "subindustry", "verification_status"]:
                raise ValueError("The public roster must contain only team-managed metadata")
            symbols = json.loads((root / "data/metadata/banks.json").read_bytes())["banks"]
            expected = [(f"BIZ-B{index:03}", symbol, "Banking", "TEAM_ROSTER")
                        for index, symbol in enumerate(symbols, 1)]
            if [tuple(row.values()) for row in roster] != expected:
                raise ValueError("Public bank metadata differs from the team roster")
        # Platform code and configuration may be checked out with either Git text convention.
        exact = name in inputs and name != "data/metadata/banks.json"
        if not exact:
            content = content.replace(b"\r\n", b"\n")
        checksum = hashlib.sha256(content).hexdigest()
        if name in approved and checksum != approved[name]:
            raise ValueError(f"Released view differs from publication receipt: {name}")
        files[name] = {"sha256": checksum, "bytes": len(content), "mode": "exact" if exact else "text-lf"}
    return {"schema_version": 1, "scope": "public offline platform runtime and released inputs",
            "azure_macro_snapshot": receipt["snapshot_sha256"], "files": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "write"))
    action = parser.parse_args().action
    result = build(ROOT)
    payload = (json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode()
    if action == "write":
        atomic_write(OUTPUT, payload)
    elif result != json.loads(OUTPUT.read_bytes()):
        raise SystemExit("Release manifest differs from the files on disk")
    print(json.dumps({"files": len(result["files"]), "sha256": hashlib.sha256(payload).hexdigest(),
                      "status": "VERIFIED" if action == "verify" else "WRITTEN"}))


if __name__ == "__main__":
    main()
