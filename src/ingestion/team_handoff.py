"""Follow the team's published bank package while keeping the research handoff local."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import requests

from ..data_collection.macro_http import RequestBudget, atomic_write, write_json
from ..preprocessing.financial_workflow import FILES

REPOSITORY = "Sysnetia/BizxMath-Challenge-2026-Naive"
API = "https://api.github.com/repos/" + REPOSITORY
BRANCH = "Demo-1"
ROOT = Path(__file__).resolve().parents[2]


def git_oid(body):
    return hashlib.sha1(b"blob " + str(len(body)).encode("ascii") + b"\0" + body, usedforsecurity=False).hexdigest()


class RepositoryAPI:
    """Use the configured Git account only on GitHub's authenticated repository API."""

    def __init__(self, cooldown):
        self.cooldown = cooldown
        self.headers = {"Accept": "application/vnd.github+json", "User-Agent": "BIZMATH-team-handoff"}
        proc = subprocess.run(
            ["git", "-c", "credential.interactive=false", "credential", "fill"],
            input=("protocol=https\nhost=github.com\npath=" + REPOSITORY + ".git\n\n").encode(),
            capture_output=True, timeout=15, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"})
        fields = dict(line.split(b"=", 1) for line in proc.stdout.splitlines() if b"=" in line)
        if proc.returncode == 0 and fields.get(b"password"):
            self.headers["Authorization"] = "Bearer " + fields[b"password"].decode()
        self.meter = RequestBudget.configured()

    def get(self, url, *, max_bytes):
        if not url.startswith(API + "/git/"):
            raise ValueError("Repository request outside the configured GitHub API")
        if self.meter:
            self.meter.record("api.github.com", request_count=1)
        with requests.get(url, headers=self.headers, timeout=(8, 25), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                if response.status_code in (401, 403, 404, 429, 503):
                    now = datetime.now(timezone.utc)
                    retry = response.headers.get("Retry-After", "")
                    reset = response.headers.get("X-RateLimit-Reset", "")
                    if retry.isdigit():
                        due = now + timedelta(seconds=int(retry))
                    elif retry:
                        due = parsedate_to_datetime(retry)
                    elif reset.isdigit() and response.headers.get("X-RateLimit-Remaining") == "0":
                        due = datetime.fromtimestamp(int(reset), timezone.utc)
                    else:
                        due = now + timedelta(hours=24 if response.status_code in (401, 403, 404) else 1)
                    write_json(self.cooldown, {"retry_at": max(due, now).isoformat(), "http_status": response.status_code})
                raise RuntimeError(f"Team repository returned HTTP {response.status_code}")
            body = bytearray()
            for chunk in response.iter_content(65536):
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ValueError("Repository response exceeded its budget")
        if self.meter:
            self.meter.record("api.github.com", response_bytes=len(body), cache_misses=1)
        return body


def selected_files(commit, archive):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Unexpected Git commit identity")
    local = subprocess.run(["git", "ls-tree", "-rzl", commit, "--", *FILES.values()],
                           cwd=ROOT, capture_output=True, timeout=20)
    if local.returncode == 0:
        rows = []
        for entry in local.stdout.rstrip(b"\0").split(b"\0"):
            meta, path = entry.split(b"\t", 1)
            mode, kind, sha, size = meta.decode().split()
            rows.append(dict(mode=mode, type=kind, sha=sha, size=int(size), path=path.decode("utf8")))
    else:
        response = json.loads(archive.get(f"{API}/git/trees/{commit}?recursive=1", max_bytes=4_000_000))
        if response.get("truncated"):
            raise ValueError("Incomplete repository file listing")
        rows = response["tree"]
    selected = {r["path"]: {"oid": r["sha"], "size": r["size"]} for r in rows
                if r["path"] in FILES.values() and r["type"] == "blob" and r["mode"] in {"100644", "100755"}
                and re.fullmatch("[a-f0-9]{40}", r["sha"])}
    if set(selected) != set(FILES.values()):
        raise ValueError("Required files or file types changed in the team's delivery")
    return selected, local.returncode == 0


def sync(data, bootstrap, *, now=None, max_bytes=16 * 1024 * 1024):
    now = now or datetime.now(timezone.utc)
    home = data / "raw/team_handoff"
    state_path = home / "state.json"
    state = json.loads(state_path.read_bytes()) if state_path.is_file() else {}
    current = Path(state.get("root") or bootstrap) if state.get("root") or bootstrap else None
    if current and current.is_dir() and state.get("next_check") and now < datetime.fromisoformat(state["next_check"]):
        return {"status": "NOT_DUE", "root": str(current), "commit": state["commit"],
                "next_check": state["next_check"]}
    cooldown = home / "cooldown.json"
    if cooldown.exists():
        hold = json.loads(cooldown.read_bytes())
        if now < datetime.fromisoformat(hold["retry_at"]):
            return {"status": "PARTIAL", "reason": "Repository cooldown", **hold}
    archive = RepositoryAPI(cooldown)
    ref = json.loads(archive.get(f"{API}/git/ref/heads/{BRANCH}", max_bytes=32_768))
    if ref.get("ref") != "refs/heads/" + BRANCH or ref["object"]["type"] != "commit":
        raise ValueError("Unexpected branch response")
    commit = ref["object"]["sha"]
    files, local = selected_files(commit, archive)
    missing = []
    for name, item in files.items():
        source = current / name if current else None
        if not source or not source.is_file() or git_oid(source.read_bytes()) != item["oid"]:
            missing.append(name)
    if any(not 0 < item["size"] <= max_bytes for item in files.values()) or sum(files[n]["size"] for n in missing) > max_bytes:
        raise ValueError("New handoff exceeds the configured byte budget")
    if missing:
        home.mkdir(parents=True, exist_ok=True)
        destination = home / commit
        with TemporaryDirectory(dir=home) as tmp:
            stage = Path(tmp) / "handoff"
            for name, item in files.items():
                cached = home / "objects" / item["oid"]
                if name not in missing:
                    body = (current / name).read_bytes()
                elif local:
                    body = subprocess.check_output(["git", "cat-file", "blob", item["oid"]], cwd=ROOT, timeout=30)
                elif cached.is_file() and git_oid(cached.read_bytes()) == item["oid"]:
                    body = cached.read_bytes()
                    if archive.meter:
                        archive.meter.record("api.github.com", cache_hits=1)
                else:
                    url = f"{API}/git/blobs/{item['oid']}"
                    blob = json.loads(archive.get(url, max_bytes=2 * item["size"] + 8192))
                    if blob["sha"] != item["oid"] or blob["encoding"] != "base64":
                        raise ValueError("Unexpected GitHub blob representation")
                    body = base64.b64decode("".join(blob["content"].split()), validate=True)
                if len(body) != item["size"] or git_oid(body) != item["oid"]:
                    raise ValueError("Changed handoff blob differs from the publisher tree")
                if name in missing and not local and not cached.is_file():
                    atomic_write(cached, body)
                atomic_write(stage / name, body)
            if destination.exists():
                if any(git_oid((destination / n).read_bytes()) != v["oid"] for n, v in files.items()):
                    raise ValueError("A prior immutable handoff is damaged")
            else:
                os.rename(stage, destination)
        current = destination
    state = {"schema_version": 1, "commit": commit, "root": str(current), "files": files,
             "last_check": now.isoformat(), "next_check": (now + timedelta(days=1)).isoformat()}
    write_json(state_path, state)
    return {"status": "UPDATED" if missing else "NO_CHANGE", "commit": commit,
            "root": str(current), "changed_files": missing, "next_check": state["next_check"]}
