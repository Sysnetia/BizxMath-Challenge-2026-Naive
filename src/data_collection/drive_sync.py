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


APPROVED_ROOT_HASHES = frozenset({
    "74e7a931b1228234dd3f6f2489cebe1e2bbcfc72effd0da528452d273d3705e7",
    "5eec1396c9fcdf9132046f787f63c64555f28c189392def80985147bfa4eac96",
})


def approved_root(folder):
    return isinstance(folder, str) and hashlib.sha256(folder.encode()).hexdigest() in APPROVED_ROOT_HASHES


class Deferred(Exception):
    def __init__(self, status, reason, retry_at=None):
        super().__init__(reason)
        self.status, self.retry_at = status, retry_at


def _headers(charge_auth, reuse_grant=None):
    try:
        import google.auth
        from google.auth.transport.requests import Request
        from google.auth.exceptions import GoogleAuthError
        from google.oauth2.credentials import Credentials as UserCredentials
    except ImportError:
        raise Deferred("BLOCKED", "Install requirements/drive.txt and supply read-only ADC.") from None
    if os.name == "nt" and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        config = Path(os.environ.get("CLOUDSDK_CONFIG", Path(os.environ.get("APPDATA", "")) / "gcloud"))
        private_adc = Path.home() / ".bizmath/google/application_default_credentials.json"
        if private_adc.is_file():
            config = private_adc.parent
        if not (config / "application_default_credentials.json").is_file():
            raise Deferred("BLOCKED", "The Windows task account has no Drive ADC file. Complete the read-only OAuth setup.")
    try:
        transport = Request()

        def auth_request(url, **kwargs):
            charge_auth(urlsplit(url).hostname)
            kwargs["timeout"] = 20
            return transport(url=url, **kwargs)

        if os.name == "nt" and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
            credentials, _ = google.auth.load_credentials_from_file(
                str(config / "application_default_credentials.json"), scopes=[SCOPE], request=auth_request)
        else:
            credentials, _ = google.auth.default(scopes=[SCOPE], request=auth_request)
        if reuse_grant is not None:
            grant = None
            # An authorized-user refresh grant identifies the account behind a Desktop ADC.
            # Federated, impersonated and ambient credentials may resolve to a different principal each run.
            if type(credentials) is UserCredentials and credentials.client_id and credentials.refresh_token:
                binding = (credentials.client_id, credentials.client_secret, credentials.refresh_token,
                           credentials.token_uri, credentials.scopes, credentials.quota_project_id,
                           credentials.universe_domain)
                grant = hashlib.sha256(json.dumps(binding).encode()).hexdigest()
            if reuse_grant(grant):
                return None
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


def _scan(root, folder, max_requests, max_bytes, request_count, result, selected_ids=None):
    import requests

    progress = root / "progress.json"
    state = _read(progress, {"queue": [folder], "page": None, "entries": {}, "root_checked": False})
    if selected_ids is not None:
        if progress.exists():
            raise Deferred("PARTIAL", "Complete the in-progress scoped inventory before a targeted download.")
        payload = (root / "manifest.json").read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if (root / "manifests" / (digest + ".json")).read_bytes() != payload:
            raise ValueError("Inventory checksum mismatch.")
        inventory = json.loads(payload)
        if inventory["folder_id"] != folder or not set(selected_ids) <= inventory["files"].keys():
            raise ValueError("Selected item is absent from the approved folder inventory.")
        state = {"queue": [], "page": None, "entries": inventory["files"], "root_checked": False}
        progress = root / ("selected-" + hashlib.sha256("\n".join(sorted(selected_ids)).encode()).hexdigest() + ".json")
        # A previous attempt may have been rate limited. Resume only the same selection and inventory.
        saved = _read(progress, {})
        if saved.get("retry_at"):
            state["retry_at"] = saved["retry_at"]
        if saved.get("inventory_sha256") == digest:
            state = saved
        state["inventory_sha256"] = digest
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

    def get(suffix="", *, byte_range=None, **params):
        charge("www.googleapis.com")
        reply = requests.get(API + suffix, params=params, headers=({**headers, "Range": byte_range, "Accept-Encoding":"identity"} if byte_range else headers), stream=True,
                             timeout=(8, 30), allow_redirects=False)
        if reply.status_code != (206 if byte_range else 200):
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
        if selected_ids is not None and file_id not in selected_ids:
            continue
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
        available = max_bytes - result["download_bytes"]
        partial_key = hashlib.sha256(json.dumps([file_id,item["version"],expected,item.get("sha256Checksum"),item.get("md5Checksum")]).encode()).hexdigest()
        partial = root / "partial" / partial_key
        offset = partial.stat().st_size if partial.is_file() else 0
        if offset > expected:
            raise ValueError("Drive partial exceeds its recorded size")
        ranged = selected_ids is not None and (offset or expected > available)
        if (not ranged and expected > available) or (expected > offset and not available):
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
                expected_parents = entries[parent]["parents"]
                member = live.get("parents") == expected_parents
                if ("parents" not in live and not live.get("trashed") and live.get("id") == parent
                        and live.get("mimeType") == FOLDER and len(expected_parents) == 1):
                    # Shared folders can omit parents from files.get. Require positive membership
                    # from files.list inside the already verified, in-scope parent.
                    label = entries[parent]["name"].replace(chr(92), chr(92)*2).replace("'", chr(92)+"'")
                    q = f"'{expected_parents[0]}' in parents and name = '{label}' and trashed = false"
                    with get(q=q, fields="files(id,mimeType),incompleteSearch", pageSize=100,
                             supportsAllDrives="true", includeItemsFromAllDrives="true") as reply:
                        page = reply.json()
                    member = not page.get("incompleteSearch") and any(
                        v.get("id") == parent and v.get("mimeType") == FOLDER for v in page.get("files", []))
                if live.get("id") != parent or live.get("mimeType") != FOLDER or live.get("trashed") or not member:
                    progress.unlink(missing_ok=True)
                    raise Deferred("PARTIAL", "Drive ancestor membership could not be verified; refresh scoped inventory.")
            with get("/" + file_id, fields=FIELDS, supportsAllDrives="true") as reply:
                current = reply.json()
            if "parents" not in current and len(item.get("parents", [])) == 1:
                # Directly shared files can omit parents from files.get. Prove the current
                # parent by a fresh official listing before reading media.
                parent = item["parents"][0]
                name = item["name"].replace("\\", "\\\\").replace("'", "\\'")
                with get(q=f"'{parent}' in parents and name = '{name}' and trashed = false",
                         fields="nextPageToken,incompleteSearch,files(id,mimeType)", pageSize=100,
                         supportsAllDrives="true", includeItemsFromAllDrives="true") as reply:
                    membership = reply.json()
                if not membership.get("incompleteSearch") and any(
                        f.get("id") == file_id and f.get("mimeType") == item["mimeType"]
                        for f in membership.get("files", [])):
                    current["parents"] = [parent]
            if current.get("trashed") or any(current.get(k) != item.get(k) for k in (
                    "id", "parents", "mimeType", "version", "size", "md5Checksum", "sha256Checksum", "capabilities")):
                progress.unlink(missing_ok=True)
                raise Deferred("PARTIAL", "Drive file or scope changed; next call refreshes inventory.")
            wanted = min(expected-offset, available) if ranged else expected
            if wanted or not ranged:
                requested = f"bytes={offset}-{offset+wanted-1}" if ranged else None
                with get("/" + file_id, alt="media", supportsAllDrives="true",byte_range=requested) as reply:
                    if ranged and reply.headers.get("Content-Range") != f"bytes {offset}-{offset+wanted-1}/{expected}":
                        raise ValueError("Unexpected Drive range response")
                    length = reply.headers.get("Content-Length")
                    if length is not None and int(length) != wanted:
                        raise ValueError("Drive media length differs from requested length")
                    if meter:
                        meter.record("www.googleapis.com", cache_misses=1)
                    size = 0
                    with NamedTemporaryFile(dir=objects, delete=False) as stream:
                        tmp = Path(stream.name)
                        for block in reply.iter_content(min(65536, max(1,wanted))):
                            size += len(block)
                            result["download_bytes"] += len(block)
                            if size > wanted:
                                raise ValueError("Drive media exceeds the bounded range")
                            stream.write(block)
                    if meter:
                        meter.record("www.googleapis.com", response_bytes=size)
                    if size != wanted:
                        raise ValueError("Incomplete Drive transfer")
                    if ranged:
                        import shutil
                        partial.parent.mkdir(exist_ok=True)
                        with tmp.open("rb") as chunk, partial.open("ab") as target:
                            shutil.copyfileobj(chunk,target)
                        tmp.unlink()
                        tmp = None
                        if partial.stat().st_size < expected:
                            result["over_budget_files"] += 1
                            result["partial_bytes_saved"] = partial.stat().st_size
                            continue
            if ranged:
                tmp = partial
            with tmp.open("rb") as body:
                digest = hashlib.file_digest(body,"sha256").hexdigest()
                body.seek(0)
                md5 = hashlib.file_digest(body,lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
            if ((item.get("sha256Checksum") and digest != item["sha256Checksum"])
                    or (item.get("md5Checksum") and md5 != item["md5Checksum"])):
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
                  removed_or_moved_out=len(previous.get("files", {}).keys() - entries.keys()),
                  moved_files=sum(item.get("parents") != previous["files"][k].get("parents")
                                  for k, item in entries.items() if k in previous.get("files", {})),
                  new_files=len(entries.keys() - previous.get("files", {}).keys()),
                  revised_files=sum(new.get("version") != previous["files"][k].get("version")
                                    for k, new in entries.items() if k in previous.get("files", {})))
    if published != previous:
        atomic_write(root / "manifests" / (digest + ".json"), payload)
        atomic_write(manifest, payload)
    progress.unlink(missing_ok=True)
    result["status"] = ("PARTIAL" if result["held_files"] or result["over_budget_files"] else
                        "UPDATED" if published != previous else "NO_CHANGE")


def sync(data_dir, *, folder_id=None, max_requests=32, max_bytes=0, selected_ids=None):
    """Scan only this shared subtree. A positive byte budget opts in to private binary transfer."""
    folder = folder_id or os.environ.get("BIZMATH_DRIVE_FOLDER_ID", "")
    result = dict(status="BLOCKED", request_count=0, cache_hits=0, download_files=0,
                  download_bytes=0, held_files=0, over_budget_files=0)
    if not approved_root(folder):
        return {**result, "reason": "Configure one of the two approved Drive roots."}
    if min(max_bytes, max_requests) < 0:
        raise ValueError("Drive budgets must be nonnegative.")
    root = Path(data_dir) / "raw/team_drive" / hashlib.sha256(folder.encode()).hexdigest()
    count = [0]
    try:
        with writer_lock(root / "writer.lock"):
            _scan(root, folder, max_requests, max_bytes, count, result, selected_ids)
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

def update_scoped(data, folder, max_requests, max_bytes):
    """Inventory the authorized subtree and download only newly seen or revised releases."""
    if not approved_root(folder):
        return {"status":"BLOCKED","request_count":0,"download_bytes":0,"reason":"Unknown Drive root"}
    root = Path(data)/"raw/team_drive"/hashlib.sha256(folder.encode()).hexdigest()
    pointer = root/"watch.json"
    def versions():
        return {ident:item.get("version") for ident,item in _read(root/"manifest.json",{}).get("files",{}).items()
                if item.get("version") and item.get("capabilities", {}).get("canDownload")
                and not item["mimeType"].startswith("application/vnd.google-apps.")}
    with writer_lock(root/"watch.lock"):
        has_baseline = (root/"manifest.json").is_file() or pointer.is_file()
        old = _read(pointer, {"versions":versions(),"pending":[]})
        scan = sync(data,folder_id=folder,max_requests=max_requests,max_bytes=0)
        if not scan.get("manifest_sha256"):  # skipped or interrupted inventory
            return scan
        if scan["status"] not in {"UPDATED","NO_CHANGE","PARTIAL"}:
            return scan
        current = versions()
        pending = set(old["pending"]).intersection(current)
        if has_baseline:
            pending.update(item for item,version in current.items() if version!=old["versions"].get(item))
        state = {"versions":current,"pending":sorted(pending)}
        if state!=old or not pointer.is_file():
            write_json(pointer,state)
        if not pending or not max_bytes:
            return {**scan,"pending_downloads":len(pending)}
        out = sync(data,folder_id=folder,max_requests=max(0,max_requests-scan["request_count"]),
                   max_bytes=max_bytes,selected_ids=pending)
        # Confirm each version against the immutable local object, including resumed partial transfers.
        manifest=_read(root/"manifest.json",{})
        remaining=[ident for ident in sorted(pending) if not _verified(
            root/"objects", manifest.get("files",{}).get(ident,{}).get("local_sha256"))]
        write_json(pointer,{"versions":current,"pending":remaining})
        status = scan["status"] if out["status"]=="NO_CHANGE" else out["status"]
        if scan["held_files"] and status in {"UPDATED","NO_CHANGE"}:
            status = "PARTIAL"
        return {**out, "status":status, "held_files":scan["held_files"]+out["held_files"],
                "request_count":scan["request_count"]+out["request_count"],
                "new_files":scan["new_files"],"revised_files":scan["revised_files"],
                "removed_or_moved_out":scan["removed_or_moved_out"],"pending_downloads":len(remaining)}

def scheduler_access(data, folders, request_budget):
    """Reuse the two-root check only for the same identifiable unattended grant."""
    import requests
    from getpass import getuser
    if len(folders) != 2 or len(set(folders)) != 2 or not all(approved_root(f) for f in folders):
        return {"status": "BLOCKED", "reason": "Expected both approved roots"}
    path = Path(data) / "raw/pipeline/drive_oauth_check.json"
    prior = _read(path, {})
    identity_and_roots = None

    def reuse_grant(grant):
        nonlocal identity_and_roots
        if grant is None:
            return False
        identity = [getuser(), os.environ.get("USERDOMAIN", ""), sorted(folders), grant]
        identity_and_roots = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        return prior.get("status") == "VALIDATED" and prior.get("identity_and_roots") == identity_and_roots

    meter = RequestBudget.configured()
    calls = 0

    def charge(host):
        nonlocal calls
        if request_budget < 3 or calls >= request_budget:
            raise Deferred("PARTIAL", "Drive authentication check reached request budget")
        if meter:
            meter.record(host, request_count=1)
        calls += 1

    try:
        headers = _headers(charge, reuse_grant)
        if headers is None:
            return {"status": "NOT_DUE", "last_successful_check": prior["checked_at"]}
        for folder in folders:
            charge("www.googleapis.com")
            with requests.get(API+"/"+folder,params={"fields":"id,mimeType,trashed","supportsAllDrives":"true"},
                              headers=headers,timeout=(8,20),allow_redirects=False) as reply:
                if reply.status_code!=200:
                    return {"status":"BLOCKED","reason":f"Drive returned HTTP {reply.status_code}"}
                item=reply.json()
                if item.get("id")!=folder or item.get("mimeType")!=FOLDER or item.get("trashed"):
                    return {"status":"REVIEW_REQUIRED","reason":"Drive identity could not verify both folders"}
    except Deferred as exc:
        return {"status": exc.status, "reason": str(exc), "requests": calls}
    except RequestBudgetExceeded:
        return {"status": "PARTIAL", "reason": "Shared run request budget exhausted.", "requests": calls}
    result = {"status": "VALIDATED", "verified_roots": 2, "requests": calls,
              "checked_at": datetime.now(timezone.utc).isoformat(), "identity_and_roots": identity_and_roots}
    write_json(path, result)
    return result
