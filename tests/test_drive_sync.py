"""Drive v3 transport fixtures. No live Drive permission or credentials required."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data_collection import drive_sync as drive
from src.data_collection.macro_http import RequestBudget


class Reply:
    def __init__(self, value=None, body=b"", status=200, headers=None):
        self.value = value
        self.body = body
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        return self.value

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset:offset + chunk_size]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FixtureDrive:
    def __init__(self):
        self.body = b"local fixture only"
        self.version = "1"
        self.media_calls = 0
        self.bad = False
        self.download = True

    def metadata(self, file_id):
        return {"id": file_id, "name": file_id, "mimeType": "application/pdf", "parents": ["root"],
                "size": str(len(self.body)), "version": self.version,
                "sha256Checksum": hashlib.sha256(self.body).hexdigest(),
                "capabilities": {"canDownload": self.download}}

    def __call__(self, url, *, params, **kwargs):
        if url.endswith("/root"):
            return Reply({"id": "root", "mimeType": drive.FOLDER, "trashed": False})
        if url == drive.API:
            return Reply({"files": [self.metadata(k) for k in ("a", "b")]})
        if params.get("alt") == "media":
            self.media_calls += 1
            return Reply(body=b"x" * len(self.body) if self.bad else self.body)
        return Reply(self.metadata(url.rsplit("/", 1)[-1]))


class DriveTests(unittest.TestCase):
    def test_nested_parent_moved_since_listing_blocks_media(self):
        fixture = FixtureDrive()
        folder = {"id": "nested", "mimeType": drive.FOLDER, "parents": ["root"]}
        child = {**fixture.metadata("file"), "parents": ["nested"]}

        def get(url, *, params, **kwargs):
            if url.endswith("/root"):
                return Reply({"id": "root", "mimeType": drive.FOLDER, "trashed": False})
            if url == drive.API:
                return Reply({"files": [folder if "'root'" in params["q"] else child]})
            if url.endswith("/nested"):
                return Reply({**folder, "parents": ["outside"]})
            self.fail("A descendant of a moved folder must never be downloaded")

        with tempfile.TemporaryDirectory() as temp, patch.object(drive, "_headers", return_value={}), patch(
                "requests.get", side_effect=get), patch.dict(os.environ, {}, clear=True):
            res = drive.sync(Path(temp), folder_id="root", max_requests=8, max_bytes=100)
            self.assertEqual((res["status"], res["download_bytes"], res["request_count"]), ("PARTIAL", 0, 4))
            self.assertEqual(list(Path(temp).rglob("progress.json")), [])

    def test_resume_revision_and_content_deduplication(self):
        api = FixtureDrive()
        with tempfile.TemporaryDirectory() as temp, patch.object(drive, "_headers", return_value={}), patch(
                "requests.get", side_effect=api), patch.dict(os.environ, {}, clear=True):
            root = Path(temp)
            budget = (root / "quota.json").resolve()
            os.environ.update(BIZMATH_HTTP_BUDGET_FILE=str(budget), BIZMATH_HTTP_MAX_REQUESTS="30")
            def run(requests):
                return drive.sync(root, folder_id="root", max_requests=requests, max_bytes=100)
            self.assertEqual(run(1)["status"], "PARTIAL")
            first = run(3)
            self.assertEqual((first["status"], first["download_files"], first["request_count"]), ("UPDATED", 1, 3))
            second = run(8)
            self.assertEqual((second["status"], second["cache_hits"], second["download_bytes"]), ("NO_CHANGE", 2, 0))
            self.assertEqual(api.media_calls, 1)
            api.version, api.body = "2", b"next edition fixture"
            revised = run(8)
            self.assertEqual((revised["status"], revised["revised_files"], api.media_calls), ("UPDATED", 2, 2))
            self.assertNotEqual(revised["manifest_sha256"], first["manifest_sha256"])
            api.download = False
            revoked = run(8)
            self.assertEqual((revoked["held_files"], revoked["download_files"]), (2, 0))
            manifest = next(root.glob("raw/team_drive/*/manifest.json"))
            self.assertTrue(all("local_sha256" not in f for f in json.loads(manifest.read_bytes())["files"].values()))
            self.assertEqual(RequestBudget(budget, 30).summary()["request_count"],
                             1 + first["request_count"] + second["request_count"] + revised["request_count"] + revoked["request_count"])

    def test_byte_limit_checksum_and_cooldown(self):
        api = FixtureDrive()
        with tempfile.TemporaryDirectory() as temp, patch.object(drive, "_headers", return_value={}), patch.dict(
                os.environ, {}, clear=True):
            root = Path(temp)
            def run(limit):
                return drive.sync(root, folder_id="root", max_requests=8, max_bytes=limit)
            with patch("requests.get", side_effect=api):
                receipt = run(1)
                self.assertEqual((receipt["status"], receipt["over_budget_files"], api.media_calls), ("PARTIAL", 2, 0))
                manifest = next(root.glob("raw/team_drive/*/manifest.json"))
                good = manifest.read_bytes()
                api.bad = True
                failed = run(100)
                self.assertEqual(failed["status"], "FAILED")
                self.assertEqual(good, manifest.read_bytes())
                self.assertEqual(list((manifest.parent / "objects").iterdir()), [])
            with patch("requests.get", return_value=Reply(status=429, headers={"Retry-After": "120"})) as http:
                self.assertEqual(run(100)["status"], "PARTIAL")
                self.assertEqual(run(100)["status"], "NOT_DUE")
                self.assertEqual(http.call_count, 1)
