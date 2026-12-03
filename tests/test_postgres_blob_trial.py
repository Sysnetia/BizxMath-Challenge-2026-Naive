"""Blob trial on a disposable local PostgreSQL release, with only the Azure transport simulated."""
import hashlib
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("BIZMATH_POSTGRES_TEST_DSN") and os.getenv("BIZMATH_BLOB_TRIAL_TEST_MANIFEST"),
                     "Requires a disposable local PostgreSQL cluster and the pinned Blob manifest")
class PostgresBlobTrialTests(unittest.TestCase):
    def test_release_provenance_bytes_rollback_and_repeat(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from scripts.postgres_blob_trial import render
        from src.platform_data.etl import PUBLIC_FILES, sync
        from src.platform_data.postgres import LOCK, checked_dsn, local_endpoint
        from src.platform_data.postgres_sync import import_snapshot, migrate

        cluster = checked_dsn(os.environ["BIZMATH_POSTGRES_TEST_DSN"])
        if not local_endpoint(cluster):
            self.fail("The Blob trial integration test requires a disposable loopback PostgreSQL service")
        publication = json.loads((ROOT / "data/metadata/azure_publication.json").read_bytes())
        manifest = Path(os.environ["BIZMATH_BLOB_TRIAL_TEST_MANIFEST"]).read_bytes()
        self.assertEqual(hashlib.sha256(manifest).hexdigest(), publication["snapshot_sha256"])
        probe_sql = render(ROOT, manifest)
        database = "bizmath_blob_test_" + uuid.uuid4().hex
        admin = self.enterContext(psycopg.connect(cluster, autocommit=True))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
        dsn = make_conninfo(cluster, dbname=database)

        # Rebuild through the normal entry points in private temporary storage.
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = temp / "data"
        for name in (*PUBLIC_FILES, "metadata/azure_publication.json", "metadata/platform_release_manifest.json"):
            output = source / name
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes((ROOT / "data" / name).read_bytes())
        with patch.dict(os.environ, {"BIZMATH_FINANCE_RELEASE_SHA256": ""}):
            sync(source, temp / "public.sqlite")
            migrate(dsn)
            imported = import_snapshot(dsn, temp / "public.sqlite", source)
        self.assertEqual(imported["status"], "UPDATED")
        expected_rows = sum(view["observations"] for view in publication["views"].values())
        self.assertEqual(imported["counts"]["observations"], expected_rows)

        db = self.enterContext(psycopg.connect(dsn, autocommit=True))
        db.execute("""
            CREATE SCHEMA bizmath_blob_trial;
            CREATE TABLE bizmath_blob_trial.receipts (
                release_id text, snapshot_sha256 text, PRIMARY KEY(release_id, snapshot_sha256)
            );
            CREATE SCHEMA azure_storage;
            CREATE TABLE azure_storage.fixture_blobs (
                container text, key text, payload text NOT NULL, PRIMARY KEY(container, key)
            );
            CREATE FUNCTION azure_storage.blob_get(account_name text, container_name text, path text,
                                                   decoder text, compression text)
            RETURNS SETOF record LANGUAGE sql AS $$
                SELECT payload FROM azure_storage.fixture_blobs
                WHERE account_name = 'bizmathstorage2026' AND container = container_name AND key = path
                  AND decoder = 'text' AND compression = 'none'
            $$;
        """)
        add_blob = "INSERT INTO azure_storage.fixture_blobs VALUES (%s, %s, %s)"
        db.execute(add_blob, (publication["manifest_container"], publication["manifest_blob"], manifest.decode("utf8")))
        for view in publication["views"].values():
            original = (ROOT / view["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(original).hexdigest(), view["sha256"])
            db.execute(add_blob, ("processed", "macro-industry/objects/" + view["sha256"], original.decode("utf8")))
        db.execute(probe_sql)
        probe = "SELECT bizmath_blob_trial.probe()"
        receipt_count = "SELECT count(*) FROM bizmath_blob_trial.receipts"
        cases = [
            ("Release tip", "UPDATE bizmath.releases SET release_id = repeat('0', 64)", "Current release"),
            ("Release input", """UPDATE bizmath.releases
                SET inputs_json = inputs_json - 'processed/supporting_observations.csv'""", "Current release"),
            ("Provenance", """UPDATE bizmath.observations SET raw_sha256 = 'invalid'
                WHERE (code, period) = (SELECT code, period FROM bizmath.observations LIMIT 1)""", "provenance"),
            ("Manifest bytes", """UPDATE azure_storage.fixture_blobs SET payload = payload || ' '
                WHERE container = 'metadata'""", "manifest length or SHA-256"),
            ("Same-size original", """UPDATE azure_storage.fixture_blobs SET payload = 'x' || substr(payload, 2)
                WHERE container = 'processed'""", "length or SHA-256"),
            ("Original line endings", """UPDATE azure_storage.fixture_blobs SET payload = replace(payload, chr(10), chr(13) || chr(10))
                WHERE container = 'processed'""", "length or SHA-256"),
        ]
        for name, mutation, message in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(psycopg.errors.RaiseException, message), db.transaction():
                    db.execute(mutation)
                    db.execute(probe)
                self.assertEqual(db.execute(receipt_count).fetchone()[0], 0)

        with psycopg.connect(dsn) as other:
            other.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
            with self.assertRaises(psycopg.errors.LockNotAvailable):
                db.execute(probe)
        self.assertEqual(db.execute(receipt_count).fetchone()[0], 0)

        with db.transaction(force_rollback=True):
            self.assertEqual(db.execute(probe).fetchone()[0], "VERIFIED")
            self.assertEqual(db.execute(receipt_count).fetchone()[0], 1)
        self.assertEqual(db.execute(receipt_count).fetchone()[0], 0)
        self.assertEqual(db.execute(probe).fetchone()[0], "VERIFIED")
        db.execute("DROP SCHEMA azure_storage CASCADE")
        self.assertEqual(db.execute(probe).fetchone()[0], "NO_CHANGE")
        self.assertEqual(db.execute(receipt_count).fetchone()[0], 1)
