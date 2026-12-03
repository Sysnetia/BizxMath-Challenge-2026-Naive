"""Synthetic release bundles and in-memory storage for PostgreSQL backup recovery."""
from contextlib import nullcontext
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.platform_data import blob_recovery as recovery
from test_azure_sync import MemoryService, ResourceExistsError


@unittest.skipIf(ResourceExistsError is None or find_spec("psycopg") is None, "Optional Azure / PostgreSQL SDKs")
class IncrementalBundleTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.docs = self.root / "docs"
        (self.docs / "database").mkdir(parents=True)
        self.pin = self.docs / "database/blob_publication.json"
        self.cloud = MemoryService()
        connect = patch.object(recovery.blob, "connect", return_value=nullcontext(self.cloud))
        connect.start()
        self.addCleanup(connect.stop)

    def fixture(self, release, updated=None):
        from src.platform_data.postgres_sync import MIGRATIONS

        catalog = {"release_id": release, "schema_version": 1, "source_commit": "fixture", "artifacts": {},
                   "migrations": {"001.sql": recovery.blob.sha((MIGRATIONS / "001.sql").read_text(encoding="utf8").encode())}}
        for label in recovery.ARTIFACTS - {"database/manifest.json"}:
            data = ("synthetic fixture for " + label).encode()
            if label == updated:
                data += b" added fixture column"
            (self.docs / label).write_bytes(data)
            catalog["artifacts"][label] = {"sha256": recovery.blob.sha(data), "bytes": len(data)}
        (self.docs / "database/manifest.json").write_text(json.dumps(catalog))
        archive = self.root / f"bizmath-{release}-v1.dump"
        archive.write_bytes(b"synthetic dump")
        backup = archive.with_suffix(".json")
        backup.write_text(json.dumps({
            "release_id": release, "schema_version": 1, "source_commit": "fixture", "scope": "verified public schema",
            "file": archive.name, "sha256": recovery.blob.sha(archive.read_bytes()),
            "tables": {name: {"rows": 0} for name in ("financial_facts", "financial_quality", "benchmarks")},
        }))
        return backup

    def publish(self, backup):
        plan = recovery.publish_bundle(self.docs, backup)
        existing = set(self.cloud.store)
        result = recovery.publish_bundle(self.docs, backup, plan["bundle_sha256"])
        added = set(self.cloud.store) - existing
        self.assertEqual(result["new_objects"], len(added))
        self.assertEqual(result["delta_bytes"], sum(len(self.cloud.store[key][0]) for key in added))
        self.assertEqual(result, {**plan, "mode": "verified"})
        return result

    def index(self, result):
        key = "database/release-manifests/{release_id}/{bundle_sha256}.json".format(**result)
        return json.loads(self.cloud.store["metadata", key][0])

    def test_changed_schema_and_release_files_are_uploaded_and_replays_reuse_the_original(self):
        first = self.publish(self.fixture("a"*64))
        recovery.restore_bundle(first, self.root / "legacy")
        self.pin.write_text(json.dumps(first))
        backup = self.fixture("b"*64, updated="DATABASE_SCHEMA.sql")
        second = self.publish(backup)
        self.assertEqual(second["new_objects"], 7)  # changed SQL, dump, two manifests, quality, lineage and index
        manifest = self.index(second)
        for f in manifest["files"]:
            shared = f["label"] in recovery.REUSABLE_ARTIFACTS - {"DATABASE_SCHEMA.sql"} or f["label"] == "migrations/001.sql"
            origin = first["release_id"] if shared else second["release_id"]
            self.assertEqual(f.get("origin_release_id", second["release_id"]), origin)
            self.assertEqual(f["blob"].split("/")[2], origin)
        for pin in (first, second):
            self.pin.write_text(json.dumps(pin))
            replay = self.publish(backup)
            self.assertEqual((replay["bundle_sha256"], replay["delta_bytes"]), (second["bundle_sha256"], 0))
        third = self.publish(self.fixture("c"*64, updated="DATABASE_SCHEMA.sql"))
        self.assertEqual(third["new_objects"], 6)
        dest = self.root / "restored"
        restored = recovery.restore_bundle(third, dest)
        self.assertEqual(restored["verified_objects"], third["objects"])
        for f in self.index(third)["files"]:
            self.assertEqual(recovery.blob.sha((dest / f["label"]).read_bytes()), f["sha256"])

    def test_retry_counts_partial_writes_and_checks_shared_content_before_committing_index(self):
        first = self.publish(self.fixture("a"*64))
        self.pin.write_text(json.dumps(first))
        backup = self.fixture("b"*64)
        plan = recovery.publish_bundle(self.docs, backup)
        shared = next(f for f in self.index(first)["files"] if f["label"] == "migrations/001.sql")
        key = shared["container"], shared["blob"]
        data, metadata = self.cloud.store[key]
        self.cloud.store[key] = (b"!" + data[1:], metadata)
        with self.assertRaisesRegex(ValueError, "checksum"):
            recovery.publish_bundle(self.docs, backup, plan["bundle_sha256"])
        self.assertFalse(any("release-manifests/" + plan["release_id"] in key for _, key in self.cloud.store))
        self.cloud.store[key] = data, metadata
        retry = self.publish(backup)
        self.assertEqual(retry["bundle_sha256"], plan["bundle_sha256"])
        self.assertGreater(retry["new_objects"], 0)
        self.assertLess(retry["new_objects"], plan["new_objects"])

    def test_concurrent_upload_is_verified_and_excluded_from_the_actual_delta(self):
        backup = self.fixture("a"*64)
        plan = recovery.publish_bundle(self.docs, backup)
        original_put = recovery.blob.put
        concurrent = []

        def race(obj, raw, sha):
            if not concurrent:
                original_put(obj, raw, sha)
                concurrent.append(len(raw))
            return original_put(obj, raw, sha)

        with patch.object(recovery.blob, "put", side_effect=race):
            result = recovery.publish_bundle(self.docs, backup, plan["bundle_sha256"])
        self.assertEqual(result["new_objects"], plan["new_objects"] - 1)
        self.assertEqual(result["delta_bytes"], plan["delta_bytes"] - concurrent[0])
        self.assertEqual(recovery.restore_bundle(result, self.root / "complete")["bytes"], result["bytes"])

    def test_pinned_index_cannot_redirect_a_private_or_shared_file(self):
        first = self.publish(self.fixture("a"*64))
        for label, change in (
            ("database/quality.json", "other_release"),
            ("database/dictionary.json", "wrong_origin"),
            ("database/dictionary.json", "wrong_container"),
            ("migrations/001.sql", "wrong_prefix"),
        ):
            with self.subTest(label=label, change=change):
                doc = self.index(first)
                entry = next(f for f in doc["files"] if f["label"] == label)
                if change == "other_release":
                    entry["origin_release_id"] = "b"*64
                    entry["blob"] = entry["blob"].replace(first["release_id"], "b"*64)
                elif change == "wrong_origin":
                    entry["origin_release_id"] = "b"*64
                elif change == "wrong_container":
                    entry["container"] = "processed"
                else:
                    entry["blob"] = entry["blob"].replace("/migrations/", "/artifacts/")
                raw = json.dumps(doc).encode()
                digest = recovery.blob.sha(raw)
                key = f"database/release-manifests/{first['release_id']}/{digest}.json"
                recovery.blob.put(self.cloud.get_blob_client("metadata", key), raw, digest)
                dest = self.root / "rejected"
                with self.assertRaisesRegex(ValueError, "locator"):
                    recovery.restore_bundle({**first, "bundle_sha256": digest}, dest)
                self.assertFalse(dest.exists())
