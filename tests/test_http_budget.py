import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.response import addinfourl

from src.data_collection.macro_http import Archive, RequestBudget, RequestBudgetExceeded


def response(body, code=200, **headers):
    fields = Message()
    for name, value in headers.items():
        fields[name] = value
    result = addinfourl(io.BytesIO(body), fields, "https://fixture.invalid/data", code)
    result.msg = "fixture"
    return result


class HTTPBudgetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.receipt = self.folder / "budget.json"
        self.url = "https://fixture.invalid/indicator"
        self.env = {"BIZMATH_HTTP_BUDGET_FILE": str(self.receipt), "BIZMATH_HTTP_MAX_REQUESTS": "4",
                    "BIZMATH_HTTP_COOLDOWNS": str(self.folder / "backoff.json")}

    def test_retry_redirect_and_separate_process_share_hard_limit(self):
        archive_path = self.folder / "raw"
        replies = [URLError("timeout"), response(b"", 302, Location="https://cdn.invalid/data"),
                   response(b"original", ETag='"v1"'), response(b"", 304)]
        with patch.dict(os.environ, self.env), patch("src.data_collection.macro_http.time.sleep"), \
             patch("urllib.request.HTTPSHandler.https_open", side_effect=replies) as transport:
            archive = Archive(archive_path)
            self.assertEqual(archive.get(self.url), b"original")
            self.assertEqual(archive.get(self.url), b"original")
            self.assertEqual(Archive(archive_path).get(self.url), b"original")
            stats = RequestBudget(self.receipt, 4).summary()
            self.assertEqual([stats[k] for k in ("request_count", "retry_count", "cache_hits",
                                                 "cache_misses", "response_bytes")], [4, 1, 2, 1, 8])
            self.assertEqual(stats["by_host"]["cdn.invalid"]["request_count"], 1)
            before = (archive_path / "requests.json").read_bytes()
            with self.assertRaises(RequestBudgetExceeded):
                Archive(archive_path).get(self.url)
            self.assertEqual(transport.call_count, 4)
            # A restarted process uses the exact same receipt before opening a socket.
            command = ("import sys; from pathlib import Path; "
                       "from src.data_collection.macro_http import Archive; "
                       "Archive(Path(sys.argv[1])).get('https://fixture.invalid/indicator')")
            child = subprocess.run([sys.executable, "-B", "-c", command, str(archive_path)],
                                   capture_output=True, text=True, timeout=15)
            self.assertNotEqual(child.returncode, 0)
            self.assertIn("RequestBudgetExceeded", child.stderr)
            self.assertEqual((archive_path / "requests.json").read_bytes(), before)
            digest = json.loads(before)[self.url]["sha256"]
            self.assertEqual(hashlib.sha256((archive_path / "objects" / digest).read_bytes()).hexdigest(), digest)

    def test_retry_after_applies_to_independent_archive_until_expiry(self):
        with patch.dict(os.environ, self.env), patch("src.data_collection.macro_http.time.sleep"), \
             patch("urllib.request.HTTPSHandler.https_open",
                   side_effect=[response(b"", 429, **{"Retry-After": "900"}), response(b"other")]) as transport:
            with self.assertRaises(HTTPError):
                Archive(self.folder / "source").get(self.url)
            with self.assertRaisesRegex(RuntimeError, "backoff"):
                Archive(self.folder / "next-attempt").get(self.url)
            other = Archive(self.folder / "independent")
            self.assertEqual(other.get("https://second.invalid/series"), b"other")
            self.assertEqual(transport.call_count, 2)

    def test_interrupted_run_reuses_verified_responses_and_new_run_sees_revision(self):
        archive_path = self.folder / "raw"
        env = {**self.env, "BIZMATH_HTTP_RUN_CACHE": str(self.folder / "run-1.json")}
        with patch.dict(os.environ, env), patch("src.data_collection.macro_http.time.sleep"), \
             patch("urllib.request.HTTPSHandler.https_open",
                   side_effect=[response(b"first"), response(b"revised")]) as transport:
            Archive(archive_path).get(self.url)
            # New Archive instance exactly as after process restart.
            self.assertEqual(Archive(archive_path).get(self.url), b"first")
            with self.assertRaises(ValueError):
                Archive(archive_path).get(self.url, max_bytes=1)
            self.assertEqual(transport.call_count, 1)
            with patch.dict(os.environ, {"BIZMATH_HTTP_RUN_CACHE": str(self.folder / "run-2.json")}):
                self.assertEqual(Archive(archive_path).get(self.url), b"revised")
            self.assertEqual(transport.call_count, 2)
            self.assertEqual(len(Archive(archive_path).index[self.url]["history"]), 1)
