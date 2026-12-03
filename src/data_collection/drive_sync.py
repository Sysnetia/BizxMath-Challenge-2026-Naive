"""Read a scoped Drive folder through the official Drive v3 API into private storage."""
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .macro_http import RequestBudget, RequestBudgetExceeded, atomic_write, writer_lock, write_json


API = "https://www.googleapis.com/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER = "application/vnd.google-apps.folder"
FIELDS = "id,name,parents,trashed,mimeType,size,version,modifiedTime,md5Checksum,sha256Checksum,headRevisionId,capabilities(canDownload)"
ID = re.compile(r"[A-Za-z0-9_-]{1,256}")


class Deferred(Exception):
    def __init__(self, status, reason, retry_at=None):
        super().__init__(reason)
        self.status, self.retry_at = status, retry_at


def _headers(charge_auth):
    key = os.environ.get("BIZMATH_DRIVE_API_KEY")
    if key:
        return {"X-Goog-Api-Key": key}
    try:
        import google.auth
        from google.auth.transport.requests import Request
        from google.auth.exceptions import GoogleAuthError
    except ImportError:
        raise Deferred("BLOCKED", "Configure a Drive-restricted API key for public files or install google-auth[requests] and supply read-only ADC.") from None
    if os.name == "nt" and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        config = Path(os.environ.get("CLOUDSDK_CONFIG", Path(os.environ.get("APPDATA", "")) / "gcloud"))
        if not (config / "application_default_credentials.json").is_file():
            raise Deferred("BLOCKED", "The Windows task account has no Drive ADC file. Complete the read-only OAuth setup.")
    try:
        transport = Request()

        def auth_request(url, **kwargs):
            charge_auth(urlsplit(url).hostname)
            kwargs["timeout"] = 20
            return transport(url=url, **kwargs)

        credentials, _ = google.auth.default(scopes=[SCOPE], request=auth_request)
        credentials.refresh(auth_request)
        headers = {}
        credentials.apply(headers)
        return headers
    except GoogleAuthError:
        raise Deferred("BLOCKED", "Drive read-only ADC is unavailable or requires renewal.") from None


def _read(path, default):
    return json.loads(path.read_bytes()) if path.is_file() else default


def _verified(path, key):
    if not key or not re.fullmatch("[0-9a-f]{64}", key):
        return False
    obj = path / key
    if not obj.is_file():
        return False
    with obj.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == key


def _scan(root, folder, max_requests, max_bytes, request_count, result):
    import requests

    progress = root / "progress.json"
    state = _read(progress, {"queue": [folder], "page": None, "entries": {}, "root_checked": False})
    now = datetime.now(timezone.utc)
    if state.get("retry_at") and now < datetime.fromisoformat(state["retry_at"]):
        raise Deferred("NOT_DUE", "Drive Retry-After cooldown is active.", state["retry_at"])
    if not max_requests:
        raise Deferred("PARTIAL", "Drive request budget exhausted.")
    meter = RequestBudget.configured()

    def charge(host):
        if request_count[0] >= max_requests:
            raise Deferred("PARTIAL", "Drive request budget exhausted.")
        if meter:
            meter.record(host, request_count=1)
        request_count[0] += 1
    headers = _headers(charge)

    def get(suffix="", **params):
        charge("www.googleapis.com")
        reply = requests.get(API + suffix, params=params, headers=headers, stream=True,
                             timeout=(8, 30), allow_redirects=False)
        if reply.status_code != 200:
            status = reply.status_code
            wait = reply.headers.get("Retry-After")
            reply.close()
            if status == 400 and params.get("pageToken"):
                progress.unlink(missing_ok=True)
                raise Deferred("PARTIAL", "Drive pagination token rejected. Next call starts a fresh inventory.")
            if status == 429 or status == 503:
                due = datetime.now(timezone.utc) + timedelta(seconds=60)
                if wait:
                    try:
                        due = (datetime.now(timezone.utc) + timedelta(seconds=int(wait))
                               if wait.isdigit() else parsedate_to_datetime(wait))
                    except (ValueError, TypeError, OverflowError):
                        pass
                state["retry_at"] = due.isoformat()
                write_json(progress, state)
                raise Deferred("PARTIAL", f"Drive HTTP {status}; resume after cooldown.", state["retry_at"])
            raise Deferred("BLOCKED" if status in (401, 403, 404) else "FAILED", f"Drive HTTP {status}.")
        return reply

    if not state["root_checked"]:
        with get("/" + folder, fields="id,mimeType,trashed", supportsAllDrives="true") as reply:
            info = reply.json()
        if info.get("id") != folder or info.get("mimeType") != FOLDER or info.get("trashed"):
            raise ValueError("Drive root is not an accessible folder.")
        state["root_checked"] = True
        write_json(progress, state)
    while state["queue"]:
        parent = state["queue"][0]
        params = dict(q=f"'{parent}' in parents and trashed = false",
                      fields=f"nextPageToken,incompleteSearch,files({FIELDS})",
                      pageSize=100, supportsAllDrives="true", includeItemsFromAllDrives="true")
        if state["page"]:
            params["pageToken"] = state["page"]
        with get(**params) as reply:
            batch = reply.json()
        if batch.get("incompleteSearch") or not isinstance(batch.get("files"), list):
            raise ValueError("Drive returned an incomplete listing.")
        for file in batch["files"]:
            file_id = file["id"]
            if not ID.fullmatch(file_id) or parent not in file["parents"] or not file.get("mimeType"):
                raise ValueError("Drive item falls outside its requested parent or schema.")
            if file["mimeType"] == FOLDER and file_id not in state["entries"] and file_id != folder:
                state["queue"].append(file_id)
            state["entries"][file_id] = file
        token = batch.get("nextPageToken")
        if token and token == state["page"]:
            raise ValueError("Drive repeated its pagination token.")
        if not token:
            state["queue"].pop(0)
        state["page"] = token
        write_json(progress, state)

    manifest = root / "manifest.json"
    previous = _read(manifest, {})
    entries = state["entries"]
    objects = root / "objects"
    objects.mkdir(exist_ok=True)
    checked = {}
    for file_id, item in sorted(entries.items()):
        if item["mimeType"].startswith("application/vnd.google-apps."):
            continue  # Folders, Workspace-native exports and shortcuts are metadata only.
        old = previous.get("files", {}).get(file_id, {})
        if (not item.get("capabilities", {}).get("canDownload")
                or not re.fullmatch(r"[0-9]+", str(item.get("version", "")))):
            item.pop("local_sha256", None)
            result["held_files"] += 1
            continue
        digest = item.get("sha256Checksum") or item.get("local_sha256")
        if not digest:
            same_revision = item.get("version") and item["version"] == old.get("version")
            same_content = item.get("md5Checksum") and item["md5Checksum"] == old.get("md5Checksum")
            if same_revision or same_content:
                digest = old.get("local_sha256")
        if digest and digest not in checked:
            checked[digest] = _verified(objects, digest)
        if digest and checked.get(digest):
            item["local_sha256"] = digest
            result["cache_hits"] += 1
            if meter:
                meter.record("www.googleapis.com", cache_hits=1)
            continue
        if not max_bytes:
            continue
        expected = int(item.get("size", -1))
        if expected < 0 or not (item.get("sha256Checksum") or item.get("md5Checksum")):
            result["held_files"] += 1
            continue
        if expected > max_bytes - result["download_bytes"]:
            result["over_budget_files"] += 1
            continue
        tmp = None
        try:
            # A nested file can keep its immediate parent even when the entire
            # parent folder has since moved outside the shared subtree.
            parents = item["parents"]
            ancestors = []
            while parents != [folder]:
                if len(parents) != 1 or parents[0] in ancestors:
                    raise ValueError("No unique path to the authorized Drive folder.")
                parent = parents[0]
                node = entries.get(parent, {})
                if node.get("mimeType") != FOLDER or not node.get("parents"):
                    raise ValueError("Drive ancestor is absent from the scoped listing.")
                ancestors.append(parent)
                parents = node["parents"]
            if max_requests - request_count[0] < len(ancestors) + 2:
                raise Deferred("PARTIAL", "Drive budget has insufficient requests to verify and download a file.")
            for parent in reversed(ancestors):
                with get("/" + parent, fields="id,mimeType,parents,trashed", supportsAllDrives="true") as reply:
                    live = reply.json()
                if (live.get("id") != parent or live.get("mimeType") != FOLDER or live.get("trashed")
                        or live.get("parents") != entries[parent]["parents"]):
                    progress.unlink(missing_ok=True)
                    raise Deferred("PARTIAL", "Drive ancestor moved; next call refreshes the scoped inventory.")
            with get("/" + file_id, fields=FIELDS, supportsAllDrives="true") as reply:
                current = reply.json()
            if current.get("trashed") or any(current.get(k) != item.get(k) for k in (
                    "id", "parents", "mimeType", "version", "size", "md5Checksum", "sha256Checksum", "capabilities")):
                progress.unlink(missing_ok=True)
                raise Deferred("PARTIAL", "Drive file or scope changed; next call refreshes inventory.")
            with get("/" + file_id, alt="media", supportsAllDrives="true") as reply:
                size = 0
                length = reply.headers.get("Content-Length")
                if length is not None and int(length) != expected:
                    progress.unlink(missing_ok=True)
                    raise ValueError("Drive media length differs from its inventory record.")
                if meter:
                    meter.record("www.googleapis.com", cache_misses=1)
                sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
                with NamedTemporaryFile(dir=objects, delete=False) as stream:
                    tmp = Path(stream.name)
                    for block in reply.iter_content(min(65536, max(1, expected))):
                        size += len(block)
                        result["download_bytes"] += len(block)
                        if size > expected:
                            raise ValueError("Drive media exceeds its listed size.")
                        sha.update(block)
                        md5.update(block)
                        stream.write(block)
                digest = sha.hexdigest()
                if meter:
                    meter.record("www.googleapis.com", response_bytes=size)
                if (size != expected or (item.get("sha256Checksum") and digest != item["sha256Checksum"])
                        or (item.get("md5Checksum") and md5.hexdigest() != item["md5Checksum"])):
                    progress.unlink(missing_ok=True)
                    raise ValueError("Drive media changed since listing; inventory must be rescanned.")
            dest = objects / digest
            if not _verified(objects, digest):
                os.replace(tmp, dest)
            item["local_sha256"] = digest
            checked[digest] = True
            result["download_files"] += 1
            write_json(progress, state)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    published = {"schema_version": 1, "folder_id": folder, "files": entries,
                 "usage": "Private handover; cloud and redistribution permissions not granted by Drive access."}
    payload = (json.dumps(published, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    digest = hashlib.sha256(payload).hexdigest()
    result.update(manifest_sha256=digest, inventory_items=len(entries),
                  new_files=len(entries.keys() - previous.get("files", {}).keys()),
                  revised_files=sum(new.get("version") != previous["files"][k].get("version")
                                    for k, new in entries.items() if k in previous.get("files", {})))
    if published != previous:
        atomic_write(root / "manifests" / (digest + ".json"), payload)
        atomic_write(manifest, payload)
    progress.unlink(missing_ok=True)
    result["status"] = ("PARTIAL" if result["held_files"] or result["over_budget_files"] else
                        "UPDATED" if published != previous else "NO_CHANGE")


def sync(data_dir, *, folder_id=None, max_requests=32, max_bytes=0):
    """Scan only this shared subtree. A positive byte budget opts in to private binary transfer."""
    folder = folder_id or os.environ.get("BIZMATH_DRIVE_FOLDER_ID", "")
    result = dict(status="BLOCKED", request_count=0, cache_hits=0, download_files=0,
                  download_bytes=0, held_files=0, over_budget_files=0)
    if not ID.fullmatch(folder):
        return {**result, "reason": "Configure BIZMATH_DRIVE_FOLDER_ID for the approved shared folder."}
    if min(max_bytes, max_requests) < 0:
        raise ValueError("Drive budgets must be nonnegative.")
    root = Path(data_dir) / "raw/team_drive" / hashlib.sha256(folder.encode()).hexdigest()
    count = [0]
    try:
        with writer_lock(root / "writer.lock"):
            _scan(root, folder, max_requests, max_bytes, count, result)
    except Deferred as exc:
        result.update(status=exc.status, reason=str(exc), retry_at=exc.retry_at)
    except RequestBudgetExceeded:
        result.update(status="PARTIAL", reason="Shared run request budget exhausted.")
    except ImportError:
        result.update(status="BLOCKED", reason="Install the optional Drive requirements.")
    except (OSError, ValueError, KeyError) as exc:
        # Errors may contain private file IDs, URLs or host-specific credentials.
        result.update(status="FAILED", reason=type(exc).__name__ + ": scoped Drive read failed; previous snapshot retained.")
    result["request_count"] = count[0]
    return result
