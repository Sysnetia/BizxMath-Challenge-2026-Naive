"""PG16 integration using original public releases and a local replacement for Azure Blob transport."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ("BIZMATH_POSTGRES_TEST_DSN", "BIZMATH_FX_TEST_PREVIOUS_DATA", "BIZMATH_BLOB_TRIAL_TEST_MANIFEST",
            "BIZMATH_FX_TEST_CANDIDATE_DATA")


@unittest.skipUnless(all(os.getenv(k) for k in FIXTURES), "Requires a disposable local PostgreSQL and released fixtures")
class PostgresFxWorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        from src.platform_data.postgres import checked_dsn, local_endpoint

        dsn = checked_dsn(os.environ[FIXTURES[0]])
        if not local_endpoint(dsn):
            raise ValueError("Use an explicitly designated loopback PostgreSQL test cluster")
        cls.admin = psycopg.connect(dsn, autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        for role, option in (("bizmath_fx_executor", "NOLOGIN"), ("bizmath_fx_cron", "LOGIN")):
            if not cls.admin.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                cls.admin.execute(sql.SQL("CREATE ROLE {} {}").format(sql.Identifier(role), sql.SQL(option)))
                cls.addClassCleanup(cls.admin.execute, sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        cls.cluster = dsn
        cls.manifest = Path(os.environ[FIXTURES[2]]).read_bytes()
        cls.old_data = Path(os.environ[FIXTURES[1]])
        cls.new_data = Path(os.environ[FIXTURES[3]])

    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from src.platform_data.postgres_sync import migrate

        self.enterContext(patch.dict(os.environ, {"BIZMATH_FINANCE_RELEASE_SHA256": ""}))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = "bizmath_worker_test_" + uuid.uuid4().hex
        self.admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        self.addCleanup(self.admin.execute, sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
        self.dsn = make_conninfo(self.cluster, dbname=database)
        migrate(self.dsn)
        self.db = self.enterContext(psycopg.connect(self.dsn, autocommit=True))
        self.db.execute("""
            CREATE SCHEMA azure_storage;
            CREATE TABLE azure_storage.fixture(container text, path text, body text, PRIMARY KEY(container,path));
            CREATE FUNCTION azure_storage.blob_get(account_name text,cnt text,key text,decoder text,compression text)
            RETURNS SETOF record LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
                SELECT body FROM azure_storage.fixture WHERE account_name='bizmathstorage2026' AND container=cnt
                AND path=key AND decoder='text' AND compression='none'
            $$;
        """)
        self.db.execute((ROOT / "scripts/postgres_fx_worker_v1.sql").read_text(encoding="utf8"))

    def seed(self, prior_data):
        from src.platform_data.etl import sync
        from src.platform_data.postgres_sync import import_snapshot

        sqlite = self.tmp / "base.sqlite"
        sync(prior_data, sqlite)
        return import_snapshot(self.dsn, sqlite, prior_data)["release_id"]

    def approve(self, envelope):
        from src.platform_data.etl import digest, canonical

        content = canonical(envelope).encode()
        pin = digest(content)
        self.db.execute("INSERT INTO azure_storage.fixture VALUES('metadata',%s,%s) ON CONFLICT DO NOTHING",
                        ("macro-industry/pg-release-v1/" + pin + ".json", content.decode()))
        self.db.execute("DELETE FROM bizmath_fx_worker.approval")
        self.db.execute("INSERT INTO bizmath_fx_worker.approval VALUES(true,%s,%s,%s,%s)",
                        (pin, len(content), envelope["predecessor"], envelope["candidate"]))

    def package(self, prior_data):
        from src.data_collection.pg_release_package import build
        from src.platform_data.etl import PUBLIC_FILES

        package = build(prior_data, self.new_data, self.manifest, self.tmp / "package")
        env = package["envelope"]
        for name in PUBLIC_FILES:
            pin = env["inputs"][name]
            content = (self.tmp / "package/objects" / pin).read_bytes()
            self.db.execute("INSERT INTO azure_storage.fixture VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                            (name.split("/")[0], "macro-industry/objects/" + pin, content.decode("utf8")))
        self.approve(env)
        return env

    def promote(self):
        with self.db.transaction():
            self.db.execute("SET LOCAL ROLE bizmath_fx_cron")
            return self.db.execute("SELECT bizmath_fx_worker.promote()").fetchone()[0]

    def test_historical_release_integrity_rollback_and_retry(self):
        import psycopg
        from src.platform_data.postgres import LOCK

        prior = self.seed(self.old_data)
        env = self.package(self.old_data)
        self.assertEqual(prior, env["predecessor"])
        self.assertEqual({k: len(v) for k, v in env["changes"].items()},
                         {"observations": 1, "indicators": 1, "source_health": 1})
        def state():
            return self.db.execute("""SELECT (SELECT release_id FROM bizmath.releases ORDER BY seq DESC LIMIT 1),
                (SELECT count(*) FROM bizmath.revisions), (SELECT count(*) FROM bizmath_fx_worker.receipts),
                (SELECT count(*) FROM bizmath.observations)""").fetchone()

        baseline = state()
        with psycopg.connect(self.dsn) as competing:
            competing.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
            with self.assertRaises(psycopg.errors.LockNotAvailable):
                self.promote()
        with self.db.transaction(force_rollback=True):
            self.db.execute("UPDATE bizmath_fx_worker.approval SET expected_release=repeat('0',64)")
            with self.assertRaisesRegex(psycopg.errors.RaiseException, "predecessor"):
                self.promote()
        with self.db.transaction(force_rollback=True):
            self.db.execute("UPDATE bizmath.schema_migrations SET sha256=repeat('0',64)")
            with self.assertRaisesRegex(psycopg.errors.RaiseException, "incompatible"):
                self.promote()
            self.assertEqual(state(), baseline)
        for name in env["sizes"]:
            with self.subTest(object=name), self.db.transaction(force_rollback=True):
                self.db.execute("UPDATE azure_storage.fixture SET body = body || ' ' WHERE path=%s",
                                ("macro-industry/objects/" + env["inputs"][name],))
                with self.assertRaisesRegex(psycopg.errors.RaiseException, "verify an approved Blob"):
                    self.promote()
                self.assertEqual(state(), baseline)
        forged = copy.deepcopy(env)
        forged["after"]["observations"]["projection"] = "0" * 64
        with self.db.transaction(force_rollback=True):
            self.approve(forged)
            with self.assertRaisesRegex(psycopg.errors.RaiseException, "Post-write projection"):
                self.promote()
            self.assertEqual(state(), baseline)
        privileges = self.db.execute("""SELECT has_table_privilege('bizmath_fx_cron','bizmath.observations','INSERT'),
            has_table_privilege('bizmath_fx_cron','bizmath_fx_worker.approval','UPDATE'),
            has_function_privilege('bizmath_fx_cron','bizmath_fx_worker.read_object(text,text,text,integer)','EXECUTE')
        """).fetchone()
        self.assertEqual(privileges, (False, False, False))
        with self.db.transaction(force_rollback=True):
            self.assertEqual(self.promote(), "UPDATED")
        self.assertEqual(state(), baseline)
        self.assertEqual(self.promote(), "UPDATED")
        self.assertEqual(state(), (env["candidate"], baseline[1]+2, 1, baseline[3]+1))
        event = self.db.execute("SELECT changed_resources, changed_rows FROM bizmath.releases ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertEqual(event, (["freshness","indicators","industry","observations","periods","source-health","source_health"],3))
        self.assertEqual(self.db.execute("SELECT bizmath_fx_worker.projections()").fetchone()[0], env["after"])
        self.db.execute("TRUNCATE azure_storage.fixture")
        self.assertEqual(self.promote(), "NO_CHANGE")
        same = self.package(self.new_data)
        self.assertEqual(same["candidate"], same["predecessor"])
        self.assertEqual(self.promote(), "NO_CHANGE")
        self.assertEqual(state(), (env["candidate"], baseline[1]+2, 2, baseline[3]+1))

    def test_same_key_revision_preserves_old_observation(self):
        # This local predecessor differs only in the recorded fetch time for an actual fixing.
        # The released candidate, source values and original checksum remain the real December 3 package.
        from src.platform_data.etl import PUBLIC_FILES, digest
        prior = self.tmp / "private-prior"
        for name in (*PUBLIC_FILES, "metadata/azure_publication.json", "metadata/platform_release_manifest.json"):
            p = prior / name
            p.parent.mkdir(exist_ok=True, parents=True)
            p.write_bytes((self.new_data / name).read_bytes())
        name = "processed/mvp_observations.csv"
        path = prior / name
        raw = path.read_bytes()
        prefix = b"usd_vnd_norges_cross_mid_d,2026-12-03,"
        lines = raw.splitlines(keepends=True)
        index, = [i for i,line in enumerate(lines) if line.startswith(prefix)]
        lines[index] = lines[index].replace(b"2026-12-03T15:15:06+00:00", b"2026-12-03T15:15:05+00:00")
        changed = b"".join(lines)
        self.assertNotEqual(changed, raw)
        path.write_bytes(changed)
        publication_path = prior / "metadata/azure_publication.json"
        publication = json.loads(publication_path.read_bytes())
        publication["views"]["mvp"]["sha256"] = digest(changed)
        publication_path.write_text(json.dumps(publication),encoding="utf8")
        approval_path = prior / "metadata/platform_release_manifest.json"
        approval = json.loads(approval_path.read_bytes())
        for updated in (name, "metadata/azure_publication.json"):
            data = (prior / updated).read_bytes()
            approval["files"]["data/" + updated].update(sha256=digest(data), bytes=len(data))
        approval_path.write_text(json.dumps(approval), encoding="utf8")
        self.seed(prior)
        env = self.package(prior)
        self.assertEqual(self.promote(), "UPDATED")
        old, = env["changes"]["observations"]
        revisions = self.db.execute("SELECT record_key,previous_record FROM bizmath.revisions WHERE resource='observations'").fetchall()
        self.assertEqual(revisions, [(["usd_vnd_norges_cross_mid_d", "2026-12-03"], old["before"])])
        self.assertEqual(self.db.execute("SELECT bizmath_fx_worker.projections()").fetchone()[0], env["after"])
