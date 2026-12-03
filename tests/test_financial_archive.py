"""Private fixtures only. The memory transport makes no Azure or Drive requests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data_collection import financial_archive as archive
from src.data_collection.macro_http import write_json
from test_azure_sync import MemoryService, ResourceExistsError


class FinancialArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name).resolve() / "data"
        self.folder = "fixtureRawFolder"
        self.patch = patch.object(archive.drive_sync, "APPROVED_ROOT_HASHES", {archive.azure_sync.sha(self.folder.encode())})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.root = self.data / "raw/team_drive" / archive.azure_sync.sha(self.folder.encode())
        self.receipts_file = self.data / "raw/financials/drive_receipts.json"
        self.body = b"test OCR text only"
        self.digest = archive.azure_sync.sha(self.body)
        archive.atomic_write(self.root / "objects" / self.digest, self.body)
        self.file = dict(name="edition.md", mimeType="text/markdown", size=str(len(self.body)),
                         version="2", local_sha256=self.digest, parents=[self.folder])
        self.receipt = dict(version="2", sha256=self.digest, bank="VCB", fiscal_period="2023",
                            report_type="annual", original_source_url="https://example.invalid/filing",
                            allow_azure_storage=True, allow_azure_metadata=True,
                            azure_rights_url="https://example.invalid/rights", independent_origin_verified=True)
        self.rows = {"fileA": self.file, "fileB": self.file}
        self.receipts = {key: self.receipt.copy() for key in self.rows}
        write_json(self.receipts_file, self.receipts)
        self.publish()

    def publish(self):
        listing = dict(schema_version=1, folder_id=self.folder, files=self.rows)
        payload = json.dumps(listing).encode()
        archive.atomic_write(self.root / "manifest.json", payload)
        archive.atomic_write(self.root / "manifests" / (archive.azure_sync.sha(payload)+".json"), payload)

    def test_rejects_unverified_rights_scope_and_unverified_local_binary(self):
        self.receipts["fileA"]["original_source_url"] = "https://example.invalid/filing?private=token"
        self.receipts["fileB"]["allow_azure_storage"] = False
        write_json(self.receipts_file, self.receipts)
        result = archive.transfer(self.data)
        self.assertEqual(result["eligible_files"], 0)
        self.assertEqual(result["delta_bytes"], 0)
        self.assertIsNone(result["snapshot"])
        self.assertFalse(result["remote_compared"])
        self.assertEqual(result["excluded"]["missing_version_bound_cloud_or_metadata_rights"], 2)
        self.rows["fileB"] = {**self.file, "local_sha256": ""}
        self.publish()
        result = archive.transfer(self.data)
        self.assertEqual(result["inventory_bytes_missing_local"], len(self.body))
        self.assertEqual(result["excluded"]["no_verified_binary"], 1)
        with patch.object(archive.drive_sync, "APPROVED_ROOT_HASHES", set()):
            self.assertEqual(archive.transfer(self.data)["excluded"], {"out_of_scope_inventory": 1})

    @unittest.skipIf(ResourceExistsError is None, "Optional Azure SDK")
    def test_versioned_dedup_snapshot_approval_recovery_and_revocation(self):
        cloud = MemoryService()
        initial = archive.transfer(self.data, cloud)
        self.assertEqual((initial["eligible_files"], initial["deduplicated_files"], initial["delta_files"]), (2, 1, 2))
        approved = dict(approved_snapshot=initial["snapshot"], max_files=2, max_bytes=2*initial["delta_bytes"])
        with self.assertRaisesRegex(ValueError, "matching reviewed"):
            archive.transfer(self.data, cloud, **{**approved, "approved_snapshot": "0"*64})
        with self.assertRaisesRegex(ValueError, "exceeds"):
            archive.transfer(self.data, cloud, **{**approved, "max_bytes": initial["delta_bytes"]})
        self.assertFalse(cloud.store)
        first = archive.transfer(self.data, cloud, **approved)
        self.assertEqual(first["verified_files"], 2)
        self.assertTrue(all(name.startswith(archive.PREFIX) for _, name in cloud.store))
        rerun = archive.transfer(self.data, cloud, **approved)
        self.assertEqual((rerun["delta_bytes"], rerun["verified_bytes"], rerun["already_present"]), (0, 0, 2))
        dest = self.data.parent / "recovered"
        validated = archive.restore(self.data, cloud, initial["snapshot"], dest, 2, initial["delta_bytes"])
        self.assertEqual(validated["verified_objects"], 1)
        self.assertEqual((dest / "raw-data/objects" / self.digest).read_bytes(), self.body)
        snap = json.loads((dest / "manifest.json").read_bytes())
        self.assertEqual(len(snap["files"]), 2)
        self.receipts["fileA"]["allow_azure_metadata"] = False
        write_json(self.receipts_file, self.receipts)
        blocked = self.data.parent / "rejected"
        with self.assertRaisesRegex(ValueError, "outside current rights"):
            archive.restore(self.data, cloud, initial["snapshot"], blocked, 2, initial["delta_bytes"])
        self.assertFalse(blocked.exists())
        self.assertNotEqual(archive.transfer(self.data, cloud)["snapshot"], initial["snapshot"])

    @unittest.skipIf(ResourceExistsError is None, "Optional Azure SDK")
    def test_reused_remote_object_must_match_content_before_publishing_manifest(self):
        cloud = MemoryService()
        plan = archive.transfer(self.data, cloud)
        key = ("raw-data", archive.PREFIX+"objects/"+self.digest)
        cloud.store[key] = (b"x"*len(self.body), {"owner": archive.OWNER, "sha256": self.digest})
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            archive.transfer(self.data, cloud, approved_snapshot=plan["snapshot"], max_bytes=10000, max_files=2)
        self.assertEqual(list(cloud.store), [key])
