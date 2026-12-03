"""Check recent GitHub jobs or manually dispatch the default branch's read-only check."""
import argparse
import json
import os
from pathlib import Path
import subprocess

import requests


ROOT = Path(__file__).resolve().parents[1]
REPO = "Sysnetia/BizxMath-Challenge-2026-Naive"
API = "https://api.github.com/repos/" + REPO


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("status", "trigger"))
    args = p.parse_args()
    session = requests.Session()
    session.headers["Accept"] = "application/vnd.github+json"
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        session.headers["Authorization"] = "Bearer " + token
    else:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}
        query = f"protocol=https\nhost=github.com\npath={REPO}.git\n\n"
        result = subprocess.run(["git", "credential", "fill"], input=query, cwd=ROOT, env=env,
                                capture_output=True, text=True, timeout=12)
        if result.returncode:
            p.exit(1, "An existing GitHub credential with repository access is required.\n")
        credential = dict(row.split("=", 1) for row in result.stdout.splitlines() if "=" in row)
        session.auth = credential["username"], credential["password"]
    with session:
        repo = session.get(API, timeout=12)
        repo.raise_for_status()
        branch = repo.json()["default_branch"]
        if args.action == "trigger":
            meta = session.get(API + "/contents/.github/workflows/cloud-check.yml",
                               params={"ref": branch}, timeout=12)
            if meta.status_code == 404:
                p.exit(1, "The approved workflow has not reached the default branch.\n")
            meta.raise_for_status()
            result = session.post(API + "/actions/workflows/cloud-check.yml/dispatches",
                                  json={"ref": branch}, timeout=12)
            result.raise_for_status()
            print("Requested workflow_dispatch on " + branch)
        runs = session.get(API + "/actions/runs", params={"per_page": 12}, timeout=12)
        runs.raise_for_status()
        result = [{k: run[k] for k in ("event", "status", "conclusion", "created_at", "html_url")}
                  for run in runs.json()["workflow_runs"] if run["path"].startswith(".github/workflows/cloud-check.yml")]
        print(json.dumps({"default_branch": branch, "recent_cloud_checks": result}, indent=2))


if __name__ == "__main__":
    main()
