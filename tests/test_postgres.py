"""Live PostgreSQL integration. Requires BIZMATH_POSTGRES_TEST_DSN (local disposable cluster)."""
import csv
import json
import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.platform_data.db import connection
from src.platform_data.etl import PUBLIC_FILES, sync

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("BIZMATH_POSTGRES_TEST_DSN"),"No PostgreSQL test cluster configured")
class PublicPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from src.platform_data.postgres import checked_dsn, local_endpoint
        from src.platform_data.postgres_sync import migrate

        admin = checked_dsn(os.environ["BIZMATH_POSTGRES_TEST_DSN"])
        if not local_endpoint(admin):
            raise ValueError("Integration tests require a disposable loopback PostgreSQL service")
        cls.database = "bizmath_test_"+uuid.uuid4().hex
        cls.dsn = make_conninfo(admin,dbname=cls.database)
        root_db = psycopg.connect(admin,autocommit=True)
        cls.addClassCleanup(root_db.close)
        root_db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.database)))
        cls.addClassCleanup(root_db.execute,sql.SQL("DROP DATABASE {}").format(sql.Identifier(cls.database)))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.source = Path(cls.tmp.name)/"data"
        for name in (*PUBLIC_FILES,"metadata/azure_publication.json","metadata/platform_release_manifest.json"):
            dest = cls.source/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes((ROOT/"data"/name).read_bytes())
        cls.sqlite = cls.source/"release.sqlite3"
        cls.approval = patch.dict(os.environ,{"BIZMATH_FINANCE_RELEASE_SHA256":""})
        cls.approval.start()
        cls.addClassCleanup(cls.approval.stop)
        cls.base = sync(cls.source,cls.sqlite)["release_id"]
        migrate(cls.dsn)
        assert migrate(cls.dsn)["applied"] == 0

    def test_dictionary_versions_and_reader(self):
        import psycopg
        from scripts.postgres_dictionary import SCHEMA, reviewed, sync as store, verify
        from src.platform_data.postgres import PostgresReader
        fingerprint, entries = reviewed(ROOT)
        with psycopg.connect(self.dsn) as db:
            db.execute(SCHEMA)
            self.assertEqual(store(db, fingerprint, entries)["rows"], len(entries))
            replay = store(db, fingerprint, entries)
            self.assertEqual((replay["status"], replay["new_definitions"]), ("NO_CHANGE", 0))
            db.execute("SET LOCAL ROLE bizmath_api")
            self.assertEqual(verify(db, fingerprint, entries), len(entries))
            self.assertFalse(db.execute("SELECT has_table_privilege(current_user,"
                            "'bizmath_metadata.indicator_definition','INSERT')").fetchone()[0])
        reader = PostgresReader(self.dsn)
        try:
            with reader.connection() as db:
                matched = db.execute("SELECT instr(vi_fold(title),?) FROM (SELECT 'ĐIỀU HÀNH' AS title) s",
                                     ("dieu hanh",)).fetchone()[0]
                self.assertEqual(matched, 1)
        finally:
            reader.close()

    def test_release_concurrency_parity_rollback_and_revision(self):
        import psycopg
        from fastapi.testclient import TestClient
        from src.platform_data.api import RESOURCES,create_app
        from src.platform_data import postgres_sync
        from src.platform_data.postgres import PostgresReader
        from src.platform_data.postgres_sync import import_snapshot

        def load():
            return import_snapshot(self.dsn,self.sqlite,self.source)
        with ThreadPoolExecutor(max_workers=2) as pool:
            imports = list(pool.map(lambda _:load(),range(2)))
        self.assertEqual(sorted(r["status"] for r in imports),["NO_CHANGE","UPDATED"])
        receipt = json.loads((self.source / "metadata/azure_publication.json").read_bytes())
        layer_counts = {}
        for layer in ("mvp", "supporting"):
            path = self.source / "processed" / f"{layer}_observations.csv"
            with path.open(encoding="utf-8-sig", newline="") as stream:
                layer_counts[layer] = sum(1 for _ in csv.DictReader(stream))
        self.assertEqual(layer_counts, {layer: view["observations"] for layer, view in receipt["views"].items()})
        total = sum(layer_counts.values())
        self.assertEqual(total, receipt["production"]["observations"])
        for result in imports:
            self.assertEqual(result["counts"]["observations"], total)
        with TestClient(create_app(self.sqlite)) as s, TestClient(create_app(self.sqlite,postgres_dsn=self.dsn)) as p:
            for route in [*RESOURCES,"release","banks/ABB","banks?exchange=HOSE","reports?search=bAnK",
                          "observations?layer=supporting&start=2020&limit=25","periods?start=2026"]:
                with self.subTest(route=route):
                    a,b = s.get("/api/v1/"+route),p.get("/api/v1/"+route)
                    self.assertEqual((a.status_code,b.status_code),(200,200))
                    self.assertEqual(a.json(),b.json())
        reader = PostgresReader(self.dsn)
        self.addCleanup(reader.close)
        with reader.connection() as db:
            permission = db.execute("SELECT has_table_privilege(current_user,'bizmath.revisions','SELECT') AS audit,"
                                    "has_table_privilege(current_user,'bizmath.observations','UPDATE') AS write").fetchone()
            self.assertEqual(dict(permission),{"audit":False,"write":False})

        # Fixture modifies one display label without touching a real source or production store.
        inventory = self.source/"metadata/indicator_inventory.csv"
        with inventory.open(encoding="utf-8-sig",newline="") as f:
            record = list(csv.DictReader(f))
        for row in record:
            if row["Indicator Code"]=="cpi_index_nsa_m":
                row["Indicator Name"] = "Test fixture CPI label"
        with inventory.open("w",encoding="utf8",newline="") as f:
            writer = csv.DictWriter(f,fieldnames=list(record[0]))
            writer.writeheader()
            writer.writerows(record)
        next_id = sync(self.source,self.sqlite)["release_id"]
        self.assertNotEqual(next_id,self.base)
        real_delta = postgres_sync.write_delta
        def fail_after_write(*args):
            real_delta(*args)
            raise RuntimeError("Injected post-write failure")
        with patch.object(postgres_sync,"write_delta",fail_after_write),self.assertRaisesRegex(RuntimeError,"post-write"):
            load()
        with reader.connection() as before:
            self.assertEqual(before.execute("SELECT release_id FROM releases ORDER BY seq DESC LIMIT 1").fetchone()[0],self.base)
            result = load()
            self.assertEqual(result["changed_rows"],1)
            self.assertEqual(before.execute("SELECT release_id FROM releases ORDER BY seq DESC LIMIT 1").fetchone()[0],self.base)
        with reader.connection() as after:
            self.assertEqual(after.execute("SELECT release_id FROM releases ORDER BY seq DESC LIMIT 1").fetchone()[0],next_id)
            self.assertEqual(after.execute("SELECT COUNT(*) FROM revisions").fetchone()[0],1)
        with self.assertRaisesRegex(ValueError,"Cloud input differs"):
            import_snapshot(self.dsn,self.sqlite,self.source,"cloud")
        with connection(self.sqlite) as db:
            db.execute("UPDATE observations SET value=value+1 WHERE rowid=(SELECT min(rowid) FROM observations)")
            db.commit()
        with self.assertRaisesRegex(ValueError,"differs from verified release"):
            load()
