"""Drive v3 transport fixtures. No live Drive permission or credentials required."""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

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


@unittest.skipUnless(find_spec("google") and find_spec("google.auth"), "Requires the optional Drive auth SDK")
class SchedulerAccessTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.adc = self.data / "fixture-adc.json"
        self.receipt = self.data / "raw/pipeline/drive_oauth_check.json"
        self.folders = ["unit-folder-a", "unit-folder-b"]
        self.enterContext(patch.object(drive, "APPROVED_ROOT_HASHES", {
            hashlib.sha256(folder.encode()).hexdigest() for folder in self.folders}))
        # Stub every transport. No scheduler profile or provider credential is used.
        environment = {"GOOGLE_APPLICATION_CREDENTIALS": str(self.adc), "GOOGLE_CLOUD_PROJECT": "unit-project",
                       "USERNAME": "unit-user", "USER": "unit-user"}
        self.enterContext(patch.dict(os.environ, environment, clear=True))
        self.roots = self.enterContext(patch("requests.get", side_effect=lambda url, **kwargs: Reply(
            {"id": url.rsplit("/", 1)[-1], "mimeType": drive.FOLDER, "trashed": False})))

    def test_rotated_desktop_grant_requires_both_roots_again(self):
        adc = {"type": "authorized_user", "client_id": "unit-client", "client_secret": "unit-secret",
               "refresh_token": "unit-first-grant", "scopes": [drive.SCOPE]}
        self.adc.write_text(json.dumps(adc), encoding="utf8")
        # Prior releases only identified the OS user, domain and roots.
        legacy = hashlib.sha256(("unit-user||" + "|".join(self.folders)).encode()).hexdigest()
        self.receipt.parent.mkdir(parents=True)
        self.receipt.write_text(json.dumps({"status": "VALIDATED", "identity_and_roots": legacy,
                                            "checked_at": "legacy"}), encoding="utf8")
        grants = []

        def refresh(url, **kwargs):
            self.assertEqual(urlsplit(url).hostname, "oauth2.googleapis.com")
            grants.append(parse_qs(kwargs["body"].decode())["refresh_token"][0])
            return SimpleNamespace(status=200, data=b'{"access_token":"unit-access","expires_in":3600}', headers={})

        with patch("google.auth.transport.requests.Request", return_value=refresh):
            first = drive.scheduler_access(self.data, self.folders, 3)
            self.assertEqual((first["status"], first["requests"]), ("VALIDATED", 3))
            adc["token"] = "unit-ephemeral-access"
            self.adc.write_text(json.dumps(adc), encoding="utf8")
            self.assertEqual(drive.scheduler_access(self.data, self.folders[::-1], 0)["status"], "NOT_DUE")
            adc["refresh_token"] = "unit-rotated-grant"
            self.adc.write_text(json.dumps(adc), encoding="utf8")
            self.assertEqual(drive.scheduler_access(self.data, self.folders, 2)["status"], "PARTIAL")
            self.assertEqual(json.loads(self.receipt.read_bytes()), first)
            rotated = drive.scheduler_access(self.data, self.folders, 3)
            self.adc.unlink()
            self.assertEqual(drive.scheduler_access(self.data, self.folders, 3)["status"], "BLOCKED")
        self.assertEqual(rotated["verified_roots"], 2)
        self.assertNotEqual(first["identity_and_roots"], rotated["identity_and_roots"])
        self.assertEqual(grants, ["unit-first-grant", "unit-rotated-grant"])
        self.assertEqual(self.roots.call_count, 4)
        self.assertNotIn("unit-", self.receipt.read_text(encoding="utf8"))

    def test_federation_rechecks_indirect_identity_and_charges_each_request(self):
        self.adc.write_text(json.dumps({
            "type": "external_account",
            "audience": "//iam.googleapis.com/projects/123456789/locations/global/workloadIdentityPools/unit/providers/unit",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
            "token_url": "https://sts.googleapis.com/v1/token",
            "service_account_impersonation_url": "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/unit@example.invalid:generateAccessToken",
            "credential_source": {"url": "https://issuer.invalid/oidc",
                                  "format": {"type": "json", "subject_token_field_name": "value"}},
        }), encoding="utf8")
        expires = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        responses = {"issuer.invalid": {"value": "unit-subject"},
                     "sts.googleapis.com": {"access_token": "unit-sts", "expires_in": 3600, "token_type": "Bearer"},
                     "iamcredentials.googleapis.com": {"accessToken": "unit-drive", "expireTime": expires}}

        def exchange(url, **kwargs):
            host = urlsplit(url).hostname
            if host == "iamcredentials.googleapis.com":
                self.assertEqual(json.loads(kwargs["body"])["scope"], [drive.SCOPE])
            return SimpleNamespace(status=200, data=json.dumps(responses[host]).encode(), headers={})

        budget = self.data / "quota.json"
        os.environ.update(BIZMATH_HTTP_BUDGET_FILE=str(budget), BIZMATH_HTTP_MAX_REQUESTS="14")
        with patch("google.auth.transport.requests.Request", return_value=exchange):
            partial = drive.scheduler_access(self.data, self.folders, 4)
            self.assertEqual((partial["status"], partial["requests"]), ("PARTIAL", 4))
            self.assertFalse(self.receipt.exists())
            for _ in range(2):
                checked = drive.scheduler_access(self.data, self.folders, 5)
                self.assertEqual((checked["status"], checked["requests"]), ("VALIDATED", 5))
                self.assertIsNone(checked["identity_and_roots"])
            shared = drive.scheduler_access(self.data, self.folders, 5)
        self.assertEqual((shared["status"], shared["requests"]), ("PARTIAL", 0))
        self.assertEqual(self.roots.call_count, 5)
        self.assertEqual(RequestBudget(budget, 14).summary()["request_count"], 14)


class DriveTests(unittest.TestCase):
    def setUp(self):
        self.scope = patch.object(drive, "APPROVED_ROOT_HASHES", {hashlib.sha256(b"root").hexdigest()})
        self.scope.start()
        self.addCleanup(self.scope.stop)

    def test_parent_is_rejected_before_auth(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(drive, "_headers", side_effect=AssertionError):
            result = drive.sync(Path(temp), folder_id="parent")
        self.assertEqual((result["status"], result["request_count"]), ("BLOCKED", 0))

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

    def test_scoped_watcher_delivers_revisions_without_downloading_historical_files(self):
        api=FixtureDrive()
        with tempfile.TemporaryDirectory() as temp, patch.object(drive, "_headers", return_value={}), patch(
                "requests.get", side_effect=api), patch.dict(os.environ, {}, clear=True):
            data=Path(temp)
            # Existing metadata inventory was already accepted before enabling the watcher.
            drive.sync(data,folder_id="root",max_requests=8,max_bytes=0)
            first=drive.update_scoped(data,"root",16,100)
            self.assertEqual((first["pending_downloads"],api.media_calls),(0,0))
            api.version="2"
            api.body=b"test-only revised binary"
            diff=drive.update_scoped(data,"root",16,100)
            self.assertEqual((diff["revised_files"],diff["pending_downloads"],api.media_calls),(2,0,1))
            replay=drive.update_scoped(data,"root",16,100)
            self.assertEqual((replay["status"],replay["download_bytes"],api.media_calls),("NO_CHANGE",0,1))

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
