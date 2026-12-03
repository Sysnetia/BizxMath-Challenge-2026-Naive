import csv
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.data_collection import azure_sync as sync

try:
    from azure.core.exceptions import ResourceExistsError
except ImportError:
    ResourceExistsError = None


class MemoryBlob:
    """In-memory SDK test double. Test payloads never go to Azure."""

    def __init__(self, store, key):
        self.store, self.key = store, key
        self.blob_name = key[1]

    def exists(self):
        return self.key in self.store

    def get_blob_properties(self):
        data, metadata = self.store[self.key]
        return SimpleNamespace(name=self.blob_name, size=len(data), metadata=metadata, etag=sync.sha(data))

    def upload_blob(self, data, *, overwrite, metadata):
        assert not overwrite
        if self.exists():
            raise ResourceExistsError()
        self.store[self.key] = (data, metadata)

    def download_blob(self, *, etag, match_condition):
        assert etag == self.get_blob_properties().etag
        return SimpleNamespace(readall=lambda: self.store[self.key][0])


class MemoryService:
    def __init__(self):
        self.store = {}

    def get_blob_client(self, container, name):
        return MemoryBlob(self.store, (container, name))

    def get_container_client(self, container):
        def list_blobs(name_starts_with, include):
            return [MemoryBlob(self.store, key).get_blob_properties()
                    for key in self.store if key[0] == container and key[1].startswith(name_starts_with)]
        return SimpleNamespace(list_blobs=list_blobs)


class AzureSyncTests(unittest.TestCase):
    def test_approved_manifest_does_not_authorize_a_changed_snapshot(self):
        first = sync.upload(self.root, self.cloud, False, 5, 5000)
        (self.meta / "data_dictionary.md").write_text("Updated test dictionary", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "reviewed snapshot"):
            sync.upload(self.root, self.cloud, True, 5, 5000, expected_snapshot=first["snapshot"])
        self.assertFalse(self.cloud.store)

    def test_manual_ledger_is_outside_production_snapshot(self):
        registry = self.meta / "nso_releases.json"
        registry.write_text(json.dumps({"source": {"rights_status": "permitted_manual_facts"}}))
        entries, _ = sync.candidates(self.root, {})
        self.assertNotIn("data/metadata/nso_releases.json", {e["path"] for e in entries})
        with self.assertRaisesRegex(ValueError, "outside sync scope"):
            sync.route("data/legacy/phase2/metadata/nso_releases.json")

    @unittest.skipIf(ResourceExistsError is None, "Optional azure-core dependency")
    def test_audit_snapshot_must_pass_current_rights_again_before_restore(self):
        rel = "data/metadata/p0_source_audit.json"
        shutil.copyfile(sync.ROOT / rel, self.root / rel)
        summary = sync.upload(self.root, self.cloud, True, 8, 100_000)
        dest = self.root / "restored"
        sync.restore(self.cloud, summary["snapshot"], dest, True, 8, 100_000)
        self.assertEqual((self.root / rel).read_bytes(), (dest / rel).read_bytes())
        (self.root / rel).write_text('{"source":"unreviewed fixture"}')
        with self.assertRaisesRegex(ValueError, "Unreviewed P0"):
            sync.candidates(self.root)
        # A hash-valid remote inventory may have become unlicensed since upload.
        entries = json.loads(self.cloud.store["metadata", sync.PREFIX + "snapshots/" + summary["snapshot"] + ".json"][0])["files"]
        payload = (self.root / rel).read_bytes()
        entry = next(e for e in entries if e["path"] == rel)
        entry.update(sha256=sync.sha(payload), size=len(payload))
        sync.put(self.cloud.get_blob_client("metadata", sync.PREFIX + "objects/" + entry["sha256"]), payload, entry["sha256"])
        manifest = sync.snapshot_bytes(entries)
        key = sync.sha(manifest)
        sync.put(self.cloud.get_blob_client("metadata", sync.PREFIX + "snapshots/" + key + ".json"), manifest, key)
        with self.assertRaisesRegex(ValueError, "Unreviewed P0"):
            sync.restore(self.cloud, key, self.root / "rejected", True, 8, 100_000)
        self.assertFalse((self.root / "rejected").exists())

    def test_projection_and_audit_files_require_approved_inputs_and_exact_schemas(self):
        processed = self.root / "data/processed"
        processed.mkdir()
        for name in sorted(sync.VIEWS | (sync.AUDITS - {"p0_source_audit.json"})):
            path = (processed if name in sync.VIEWS else self.meta) / name
            path.write_text("internal_notes\nprivate fixture\n")
            with self.subTest(name=name), self.assertRaises((ValueError, FileNotFoundError)):
                sync.candidates(self.root)
            path.unlink()

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.meta = self.root / "data/metadata"
        self.meta.mkdir(parents=True)
        self.fact = self.meta / "data_dictionary.md"
        self.fact.write_bytes(b"test-only input")
        self.cloud = MemoryService()

    def test_offline_plan_does_not_include_unreviewed_raw_or_any_credentials(self):
        (self.meta / "unrelated.csv").write_bytes(b"outside scope")
        (self.root / ".env").write_bytes(b"private test fixture")
        raw = self.root / "data/raw/macro/objects"
        raw.mkdir(parents=True)
        (raw / "example").write_bytes(b"no license evidence")
        summary = sync.upload(self.root, None, False, 1, 1)
        self.assertEqual(summary["by_container"], {"metadata": 1})
        self.assertEqual(summary["excluded"], {"unreviewed_raw_object": 1})
        self.assertFalse(summary["within_limits"])
        for path in ["../data/metadata/data_dictionary.md", "data/raw/../metadata/data_dictionary.md",
                     "data/processed/prices.csv", "/data/metadata/data_dictionary.md", "data/metadata/.env"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                sync.route(path)

    def test_revoked_document_blocks_all_older_bytes(self):
        data = b"example pdf for test"
        digest = sync.sha(data)
        rel = f"data/raw/reports/objects/{digest}.pdf"
        path = self.root / rel
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        doc = {"document_id": "test", "version": "2", "storage_reference": rel, "sha256": digest,
               "rights_status": "commercial_cc_by", "download_status": "archived"}
        fields = list(doc)
        with (self.meta / "document_catalog.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fields)
            writer.writeheader()
            writer.writerow(dict(doc, version="10", rights_status="metadata_only", sha256="",
                                 storage_reference="", download_status="metadata_only"))
            writer.writerow(doc)
        entries, excluded = sync.candidates(self.root, {})
        self.assertFalse(any(e["container"] == "documents" for e in entries))
        self.assertEqual(excluded["metadata_only_or_unapproved_document"], 2)
        self.assertEqual(excluded["unreviewed_pdf_on_disk"], 1)

    def test_yearbook_document_needs_item_specific_rights_and_attribution(self):
        from src.data_collection import nso_yearbook
        payload = b"synthetic yearbook rights fixture"
        digest = sync.sha(payload)
        relative = f"data/raw/reports/objects/{digest}.pdf"
        path = self.root / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)
        doc = {"document_id": "nso-yearbook-2025", "version": "1", "storage_reference": relative,
               "sha256": digest, "download_status": "archived", "publisher": "NSO", "reference_period": "2025",
               "title": "Niên giám thống kê 2025", "report_type": "statistical_yearbook",
               "rights_status": nso_yearbook.LICENSE, "rights_url": nso_yearbook.DECISION,
               "rights_evidence": nso_yearbook.LAW, "publisher_document_date": "2026-07-01", "attribution": "NSO",
               "source_url": nso_yearbook.BASE + "/du-lieu/2026/07/nien-giam-thong-ke-2025/",
               "download_url": nso_yearbook.BASE + "/wp-content/uploads/2026/07/fixture-2025.pdf"}
        for evidence in (nso_yearbook.LAW, ""):
            with (self.meta / "document_catalog.csv").open("w", encoding="utf8", newline="") as stream:
                writer = csv.DictWriter(stream, list(doc))
                writer.writeheader()
                writer.writerow(dict(doc, rights_evidence=evidence))
            entries, _ = sync.candidates(self.root)
            self.assertEqual(any(e["path"] == relative for e in entries), bool(evidence))

    def test_unreviewed_raw_index_is_excluded_and_checksum_is_enforced(self):
        raw = self.root / "data/raw/macro"
        objects = raw / "objects"
        objects.mkdir(parents=True)
        data = b"test WDI response"
        digest = sync.sha(data)
        approved = "https://api.worldbank.org/v2/country/VNM/indicator/TEST?source=2&format=json"
        spec = {"code": "test", "rights_status": "commercial_with_attribution", "endpoint": approved,
                "permissions": {"cloud_storage": True, "store_api_responses": True}}
        (objects / digest).write_bytes(data)
        index = {approved: {"sha256": digest}, "https://other.example/facts": {"sha256": "a" * 64}}
        (raw / "requests.json").write_text(json.dumps(index))
        entries, excluded = sync.candidates(self.root, {"test": spec})
        self.assertEqual([e["sha256"] for e in entries if e["container"] == "raw-data"], [digest])
        self.assertEqual(excluded["unreviewed_raw_url"], 1)
        (objects / digest).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            sync.candidates(self.root, {"test": spec})

    def test_fx_upload_only_accepts_two_reviewed_series_and_public_query(self):
        from src.data_collection.norges_fx import SPEC
        raw = self.root / "data/raw/macro"
        objects = raw / "objects"
        objects.mkdir(parents=True)
        payload = b"synthetic SDMX fixture"
        digest = sync.sha(payload)
        (objects / digest).write_bytes(payload)
        url = SPEC["endpoint"] + "&startPeriod=2025-01-01&endPeriod=2025-12-31"
        index = {url: {"sha256": digest}, url.replace("USD+VND", "EUR+USD+VND"): {"sha256": "a"*64},
                 url + "&private=fixture": {"sha256": "b"*64}}
        (raw / "requests.json").write_text(json.dumps(index))
        files, excluded = sync.candidates(self.root, {SPEC["code"]: SPEC})
        self.assertEqual([f["sha256"] for f in files if f["container"] == "raw-data"], [digest])
        self.assertEqual(excluded["unreviewed_raw_url"], 2)

    @unittest.skipIf(ResourceExistsError is None, "Optional azure-core dependency")
    def test_snapshot_incremental_push_restore_and_no_clobber(self):
        first = sync.upload(self.root, self.cloud, True, 5, 5000)
        second = sync.upload(self.root, self.cloud, True, 0, 0)
        self.assertEqual(first["snapshot"], second["snapshot"])
        self.assertFalse(second["snapshot_pending"])
        self.assertEqual(second["pending_bytes"], 0)
        self.assertEqual(len(self.cloud.store), 2)
        self.fact.write_bytes(b"updated fixture")
        third = sync.upload(self.root, self.cloud, True, 5, 5000)
        self.assertNotEqual(first["snapshot"], third["snapshot"])
        self.assertEqual(len(self.cloud.store), 4)
        dest = self.root / "restore"
        sync.restore(self.cloud, first["snapshot"], dest, False, 5, 5000)
        self.assertFalse(dest.exists())
        sync.restore(self.cloud, first["snapshot"], dest, True, 5, 5000)
        self.assertEqual((dest / "data/metadata/data_dictionary.md").read_bytes(), b"test-only input")
        self.assertEqual(sync.restore(self.cloud, first["snapshot"], dest, True, 0, 0)["pending_files"], 0)
        with self.assertRaisesRegex(ValueError, "different content"):
            sync.restore(self.cloud, third["snapshot"], dest, True, 5, 5000)
        # Second restore directory can borrow unchanged data without downloading a blob.
        with patch.object(sync, "verified_read", wraps=sync.verified_read) as read:
            transfer = sync.restore(self.cloud, first["snapshot"], self.root / "another",
                                    True, 0, 0, reuse_dir=dest)
        self.assertEqual((transfer["pending_files"], transfer["reuse_local_files"]), (0, 1))
        self.assertEqual(read.call_count, 1)  # Descriptor only.

    @unittest.skipIf(ResourceExistsError is None, "Optional azure-core dependency")
    def test_conflict_limits_and_changed_inventory(self):
        with self.assertRaisesRegex(ValueError, "exceeds"):
            sync.upload(self.root, self.cloud, True, 0, 100)
        self.assertEqual(len(self.cloud.store), 0)
        original = sync.candidates(self.root)
        with patch.object(sync, "candidates", side_effect=[original, ([], {})]):
            with self.assertRaisesRegex(ValueError, "inventory changed"):
                sync.upload(self.root, self.cloud, True, 9, 5000)
        self.assertFalse(any("snapshots/" in name for _, name in self.cloud.store))
        key = next(iter(self.cloud.store))
        value, metadata = self.cloud.store[key]
        self.cloud.store[key] = value, {**metadata, "owner": "another team"}
        with self.assertRaisesRegex(ValueError, "Conflicting remote object"):
            sync.upload(self.root, self.cloud, True, 9, 5000)

    @unittest.skipIf(ResourceExistsError is None, "Optional azure-core dependency")
    def test_probe_reuses_single_immutable_file(self):
        self.assertTrue(sync.probe(self.cloud)["created"])
        self.assertFalse(sync.probe(self.cloud)["created"])
        self.assertEqual(len(self.cloud.store), 1)
