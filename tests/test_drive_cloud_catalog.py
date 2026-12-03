"""Directory metadata remains usable independently of current document-content rights."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion import drive_cloud_catalog as catalog


class DriveCloudCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.folder = "testRoot"
        root_hash = catalog.digest(self.folder.encode())
        roots = patch.object(catalog.drive_sync, "APPROVED_ROOT_HASHES", {root_hash})
        roots.start()
        self.addCleanup(roots.stop)
        self.cache = self.data / "raw/team_drive" / root_hash
        (self.cache / "manifests").mkdir(parents=True)
        self.entries = {
            "file": {"id":"file", "name":"report.pdf", "parents":["subdir"], "size":"420",
                     "version":"4", "mimeType":"application/pdf", "modifiedTime":"2026-12-01T10:00:00Z",
                     "capabilities":{"canDownload":True}, "sha256Checksum":"f"*64},
            "subdir": {"id":"subdir", "name":"reports", "parents":[self.folder], "version":"3",
                       "mimeType":catalog.drive_sync.FOLDER, "modifiedTime":"2026-12-01T10:00:01Z"}
        }
        self.publish()

    def publish(self):
        content = catalog.encode({"folder_id":self.folder, "schema_version":1, "files":self.entries})
        (self.cache / "manifest.json").write_bytes(content)
        (self.cache / "manifests" / (catalog.digest(content) + ".json")).write_bytes(content)

    def test_versioned_index_preserves_structure_without_contents(self):
        catalog1 = catalog.collect(self.data)
        self.assertEqual(catalog1["items"][0]["path"], "reports/report.pdf")
        self.assertNotIn("capabilities", catalog1["items"][0])
        self.entries["file"]["version"] = "5"
        self.publish()
        catalog2 = catalog.collect(self.data)
        self.assertNotEqual(catalog1["items"][0], catalog2["items"][0])
        self.assertEqual(catalog1["items"][1], catalog2["items"][1])
        self.assertEqual(catalog.encode(catalog2), catalog.encode(catalog.collect(self.data)))

    def test_rejects_partial_or_unverifiable_inventory(self):
        (self.cache / "progress.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            catalog.collect(self.data)
        (self.cache / "progress.json").unlink()
        for f in (self.cache / "manifests").iterdir():
            f.write_text("{}")
        with self.assertRaisesRegex(ValueError, "checksum"):
            catalog.collect(self.data)

    def test_only_current_receipt_can_request_media(self):
        receipts = self.data / "raw/financials/drive_receipts.json"
        receipts.parent.mkdir(parents=True)
        grant = dict(version="3", sha256="f"*64, allow_azure_storage=True, allow_azure_metadata=True,
                     original_source_url="https://example.invalid/source", azure_rights_url="https://example.invalid/terms",
                     independent_origin_verified=True)
        receipts.write_text(json.dumps({"file":grant}))
        with patch.object(catalog.drive_sync, "sync") as fetch:
            result = catalog.fetch_cleared_originals(self.data, max_requests=5, max_bytes=1024)
            self.assertEqual(result["requests"], 0)
            fetch.assert_not_called()
            grant["version"] = "4"
            receipts.write_text(json.dumps({"file":grant}))
            fetch.return_value = dict(status="UPDATED", request_count=2, download_bytes=420, download_files=1)
            result = catalog.fetch_cleared_originals(self.data, max_requests=5, max_bytes=1024)
            self.assertEqual((result["pending"], result["bytes"]), (0, 420))
            self.assertEqual(fetch.call_args.kwargs["selected_ids"], {"file"})


    def test_owner_grant_keeps_explicit_restrictions_across_versions(self):
        from src.ingestion import drive_original_archive as original, drive_media
        receipt = original.prepare(self.data)
        original.commit_grant(self.data, receipt)
        self.assertEqual(original.allowed_versions(receipt), {("file","4","f"*64)})
        receipt["excluded_ids"] = ["file"]
        original.grant_file(self.data).write_text(json.dumps(receipt))
        self.entries["file"]["version"] = "5"
        self.publish()
        original.commit_grant(self.data, original.prepare(self.data))
        updated = json.loads(original.grant_file(self.data).read_bytes())
        self.assertFalse(original.allowed_versions(updated))
        with patch.object(catalog.drive_sync,"_headers",side_effect=AssertionError("Unexpected Drive request")):
            status = drive_media.cache_originals(self.data,max_bytes=0,max_requests=0)
            self.assertEqual(status["requests"],0)

    def test_offline_cache_keeps_request_budget_when_nothing_is_due(self):
        from src.ingestion import drive_original_archive as original, drive_media
        content = b"PDF fixture"
        sha = catalog.digest(content)
        self.entries["file"].update(sha256Checksum=sha, size=str(len(content)))
        self.publish()
        (self.cache / "objects").mkdir()
        (self.cache / "objects" / sha).write_bytes(content)
        original.commit_grant(self.data, original.prepare(self.data))
        with patch.object(catalog.drive_sync,"_headers",side_effect=AssertionError("Unexpected Drive request")):
            status = drive_media.cache_originals(self.data,max_bytes=0,max_requests=0)
        self.assertEqual((status["requests"],status["cached"],status["skipped"]),(0,0,1))
