"""Conditional HTTPS downloads and content-addressed originals for macro data."""

import hashlib
import ipaddress
import json
import logging
import os
import tempfile
import socket
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPSConnection, IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, Request, build_opener, urlopen


def open_source(request, timeout):
    try:
        return urlopen(request, timeout=timeout)
    except URLError as error:
        host = urlsplit(request.full_url).hostname
        if host != "www.nso.gov.vn" or not isinstance(error.reason, socket.gaierror):
            raise
    # A local resolver sometimes returns SERVFAIL for NSO. Resolve the public
    # hostname via HTTPS, keeping normal Host, SNI and certificate validation.
    with urlopen(f"https://dns.google/resolve?name={host}&type=A", timeout=timeout) as dns:
        answer = json.load(dns)
    address = next((a["data"] for a in answer.get("Answer", []) if a.get("type") == 1 and
                    a.get("name", "").rstrip(".") == host and ipaddress.ip_address(a["data"]).is_global), None)
    if answer.get("Status") != 0 or not address:
        raise URLError(f"No public address for {host}")

    class ResolvedHTTPS(HTTPSHandler):
        def https_open(self, req):
            def connection(server, **kwargs):
                conn = HTTPSConnection(server, **kwargs)
                if conn.host == host:
                    conn._create_connection = lambda dest, *args: socket.create_connection((address, dest[1]), *args)
                return conn
            return self.do_open(connection, req)
    return build_opener(ResolvedHTTPS()).open(request, timeout=timeout)


def atomic_write(path, data):
    """Readers see either the old complete file or the new complete file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def write_json(path, value):
    atomic_write(path, (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())


@contextmanager
def writer_lock(path):
    """One writer per dataset. The OS releases the lock after a process crash."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if not stream.tell():
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Archive:
    def __init__(self, path):
        self.path = path
        self.path.mkdir(parents=True, exist_ok=True)
        self.index_path = path / "requests.json"
        self.index = json.loads(self.index_path.read_text("utf-8")) if self.index_path.exists() else {}
        self.seen = set()
        self.last_call = {}
        self.deferred_hosts = set()

    def get(self, url, *, suffix="", validate=None, max_bytes=None):
        host = urlsplit(url).hostname
        if urlsplit(url).scheme != "https" or not host:
            raise ValueError("Source URL must use HTTPS")
        if host in self.deferred_hosts:
            raise RuntimeError(f"Deferring {host} for the rest of this run per Retry-After")
        previous = self.index.get(url, {})
        if previous:
            obj = self.path / "objects" / (previous["sha256"] + suffix)
            if not obj.is_file():
                previous = {}
            elif hashlib.sha256(obj.read_bytes()).hexdigest() != previous["sha256"]:
                # A corrupt local original cannot satisfy a conditional 304.
                previous = {}
        if url in self.seen and previous:
            return obj.read_bytes()
        headers = {"User-Agent": "BIZMATH-macro/1.0"}
        for key, header in [("etag", "If-None-Match"), ("last_modified", "If-Modified-Since")]:
            if previous.get(key):
                headers[header] = previous[key]
        for attempt in range(3):
            time.sleep(max(0, self.last_call.get(host, 0) + 0.6 - time.monotonic()))
            self.last_call[host] = time.monotonic()
            try:
                with open_source(Request(url, headers=headers), timeout=25) as reply:
                    data = reply.read(max_bytes + 1) if max_bytes is not None else reply.read()
                    if max_bytes is not None and len(data) > max_bytes:
                        raise ValueError("Source response exceeds the configured size limit")
                    if not data:
                        raise ValueError("Source returned an empty body")
                    if validate is not None:
                        validate(data)
                    digest = hashlib.sha256(data).hexdigest()
                    obj = self.path / "objects" / (digest + suffix)
                    if not obj.exists() or hashlib.sha256(obj.read_bytes()).hexdigest() != digest:
                        atomic_write(obj, data)
                    entry = {
                        "sha256": digest, "etag": reply.headers.get("ETag"),
                        "last_modified": reply.headers.get("Last-Modified"),
                        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    }
                    history = list(previous.get("history", []))
                    if previous.get("sha256") == digest:
                        entry["retrieved_at"] = previous["retrieved_at"]
                    elif previous:
                        history.append({k: v for k, v in previous.items() if k != "history"})
                    if history:
                        entry["history"] = history
                    if entry != previous:
                        self.index[url] = entry
                        write_json(self.index_path, self.index)
                    self.seen.add(url)
                    return data
            except HTTPError as error:
                if error.code == 304 and previous:
                    self.seen.add(url)
                    return obj.read_bytes()
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise
                wait = error.headers.get("Retry-After", "")
                delay = 2 ** attempt
                if wait:
                    delay = int(wait) if wait.isdigit() else (
                        parsedate_to_datetime(wait) - datetime.now(timezone.utc)
                    ).total_seconds()
                    if delay > 60:
                        self.deferred_hosts.add(host)
                        raise
                if attempt == 2:
                    if error.code == 429:
                        self.deferred_hosts.add(host)
                    raise
            except (URLError, TimeoutError, ConnectionError, IncompleteRead):
                if attempt == 2:
                    raise
                delay = 2 ** attempt
            logging.warning("Retry %s after %.1fs", host, delay)
            time.sleep(max(delay, 0))
