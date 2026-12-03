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
from urllib.request import BaseHandler, HTTPSHandler, Request, build_opener, urlopen


class RequestBudgetExceeded(RuntimeError):
    """All permitted transport attempts in this run have been reserved."""


class RequestBudget:
    """An atomic, process-shared receipt. Reserve before sending, including redirects."""

    COUNTERS = ("request_count", "cache_hits", "cache_misses", "retry_count", "response_bytes")

    def __init__(self, path, limit):
        self.path = Path(path)
        if type(limit) is not int or limit < 0 or not self.path.is_absolute():
            raise ValueError("Use an absolute HTTP budget path and a nonnegative integer limit")
        self.limit = limit

    @classmethod
    def configured(cls):
        path = os.environ.get("BIZMATH_HTTP_BUDGET_FILE")
        limit = os.environ.get("BIZMATH_HTTP_MAX_REQUESTS")
        if path is None and limit is None:
            return None
        if not path or limit is None:
            raise ValueError("Configure both BIZMATH_HTTP_BUDGET_FILE and BIZMATH_HTTP_MAX_REQUESTS")
        return cls(path, int(limit))

    def summary(self):
        if not self.path.exists():
            return dict(limit=self.limit, by_host={}, **dict.fromkeys(self.COUNTERS, 0))
        state = json.loads(self.path.read_bytes())
        if (state["limit"] != self.limit or not isinstance(state["by_host"], dict)
                or any(type(state[k]) is not int or state[k] < 0 for k in self.COUNTERS)
                or state["request_count"] > self.limit):
            raise ValueError("Invalid or inconsistent HTTP budget receipt")
        return state

    def record(self, host, **counts):
        # All fetch stages in a pipeline run are sequential. A competing writer
        # must fail closed before transport, rather than spend the same slot.
        with writer_lock(self.path.with_name(self.path.name + ".lock")):
            state = self.summary()
            if state["request_count"] + counts.get("request_count", 0) > self.limit:
                raise RequestBudgetExceeded(f"HTTP request budget exhausted ({self.limit})")
            provider = state["by_host"].setdefault(host, dict.fromkeys(self.COUNTERS, 0))
            for key, value in counts.items():
                if key not in self.COUNTERS or type(value) is not int or value < 0:
                    raise ValueError("Invalid HTTP telemetry increment")
                state[key] += value
                provider[key] += value
            write_json(self.path, state)


def open_source(request, timeout, *, budget=None, retry=False, check_host=None):
    class MeteredRequest(BaseHandler):
        def https_request(self, req):
            host = urlsplit(req.full_url).hostname
            if check_host:
                check_host(host)
            budget.record(host, request_count=1, retry_count=int(retry and req is request))
            return req

        def http_request(self, req):
            raise ValueError("Insecure HTTP source redirect")

    def open_url(req, *handlers):
        if budget:
            return build_opener(MeteredRequest(), *handlers).open(req, timeout=timeout)
        if handlers:
            return build_opener(*handlers).open(req, timeout=timeout)
        return urlopen(req, timeout=timeout)

    try:
        return open_url(request)
    except URLError as error:
        host = urlsplit(request.full_url).hostname
        if host != "www.nso.gov.vn" or not isinstance(error.reason, socket.gaierror):
            raise
    # A local resolver sometimes returns SERVFAIL for NSO. Resolve the public
    # hostname via HTTPS, keeping normal Host, SNI and certificate validation.
    with open_url(f"https://dns.google/resolve?name={host}&type=A") as dns:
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
    return open_url(request, ResolvedHTTPS())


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
        self.budget = RequestBudget.configured()
        self.cooldowns = Path(os.environ.get("BIZMATH_HTTP_COOLDOWNS", path / "host_backoff.json"))
        shared_cache = os.environ.get("BIZMATH_HTTP_RUN_CACHE")
        self.run_cache = Path(shared_cache) if shared_cache else None
        if self.run_cache and not self.run_cache.is_absolute():
            raise ValueError("The run cache must be an absolute path unique to the logical run")

    def remember(self, url, digest):
        self.seen.add(url)
        if self.run_cache:
            with writer_lock(self.run_cache.with_name(self.run_cache.name + ".lock")):
                entries = json.loads(self.run_cache.read_bytes()) if self.run_cache.exists() else {}
                entries[hashlib.sha256(url.encode()).hexdigest()] = digest
                write_json(self.run_cache, entries)

    def check_host(self, host):
        if self.cooldowns.exists():
            expiry = json.loads(self.cooldowns.read_bytes()).get(host, 0)
            if expiry > time.time():
                raise RuntimeError(f"Publisher backoff is active for {host} until {expiry} UTC epoch")
        if host in self.deferred_hosts:
            raise RuntimeError(f"Deferring {host} for the rest of this run per Retry-After")

    def defer_host(self, host, seconds):
        self.deferred_hosts.add(host)
        with writer_lock(self.cooldowns.with_name(self.cooldowns.name + ".lock")):
            holds = json.loads(self.cooldowns.read_bytes()) if self.cooldowns.exists() else {}
            holds[host] = max(holds.get(host, 0), time.time() + seconds)
            write_json(self.cooldowns, holds)

    def get(self, url, *, suffix="", validate=None, max_bytes=None):
        host = urlsplit(url).hostname
        if urlsplit(url).scheme != "https" or not host:
            raise ValueError("Source URL must use HTTPS")
        previous = self.index.get(url, {})
        if previous:
            obj = self.path / "objects" / (previous["sha256"] + suffix)
            if not obj.is_file():
                previous = {}
            else:
                payload = obj.read_bytes()
                if hashlib.sha256(payload).hexdigest() != previous["sha256"]:
                    previous = {}
        seen = url in self.seen
        if previous and not seen and self.run_cache and self.run_cache.exists():
            entries = json.loads(self.run_cache.read_bytes())
            seen = entries.get(hashlib.sha256(url.encode()).hexdigest()) == previous["sha256"]
        def cached_payload():
            if max_bytes is not None and len(payload) > max_bytes:
                raise ValueError("Cached source response exceeds the configured size limit")
            if validate is not None:
                validate(payload)
            if self.budget:
                self.budget.record(host, cache_hits=1)
            return payload
        if seen and previous:
            return cached_payload()
        self.check_host(host)
        headers = {"User-Agent": "BIZMATH-macro/1.0"}
        for key, header in [("etag", "If-None-Match"), ("last_modified", "If-Modified-Since")]:
            if previous.get(key):
                headers[header] = previous[key]
        for attempt in range(3):
            time.sleep(max(0, self.last_call.get(host, 0) + 0.6 - time.monotonic()))
            self.last_call[host] = time.monotonic()
            try:
                with open_source(Request(url, headers=headers), timeout=25, budget=self.budget,
                                 retry=attempt > 0, check_host=self.check_host) as reply:
                    data = reply.read(max_bytes + 1) if max_bytes is not None else reply.read()
                    if self.budget:
                        self.budget.record(host, cache_misses=1, response_bytes=len(data))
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
                    self.remember(url, digest)
                    return data
            except HTTPError as error:
                if error.code == 304 and previous:
                    data = cached_payload()
                    self.remember(url, previous["sha256"])
                    return data
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise
                wait = error.headers.get("Retry-After", "")
                delay = 2 ** attempt
                if wait:
                    delay = int(wait) if wait.isdigit() else (
                        parsedate_to_datetime(wait) - datetime.now(timezone.utc)
                    ).total_seconds()
                    if delay > 60:
                        self.defer_host(host, delay)
                        raise
                if attempt == 2:
                    if error.code == 429:
                        self.defer_host(host, max(delay, 60))
                    raise
            except (URLError, TimeoutError, ConnectionError, IncompleteRead):
                if attempt == 2:
                    raise
                delay = 2 ** attempt
            logging.warning("Retry %s after %.1fs", host, delay)
            time.sleep(max(delay, 0))
