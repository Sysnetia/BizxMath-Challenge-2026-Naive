"""Offline one-shot operator plan fixtures; these do not enroll an identity or schedule a job."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
import unittest
import uuid

from scripts import postgres_fx_trial as trial
from src.platform_data.etl import PUBLIC_FILES, canonical, digest


class TrialPlanTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 17, 0, tzinfo=timezone.utc)
        self.run_at = self.now + timedelta(minutes=5)
        self.metrics = {
            "cpu_percent": {"last": self.now.isoformat(), "latest": 25},
            "memory_percent": {"last": self.now.isoformat(), "latest": 55},
            "cpu_credits_remaining": {"last": self.now.isoformat(), "latest": 40},
        }
        self.env = {"predecessor": trial.RELEASE, "candidate": "b"*64,
                    "changes": {"observations":[{"before":None,"row":{"code":trial.FX,"period":"2026-12-04"}}],
                                "indicators":[{"before":{"latest_reference_period":"2026-12-03"},
                                               "row":{"latest_reference_period":"2026-12-04"}}]},
                    "inputs": {n:digest(n.encode()) for n in PUBLIC_FILES}, "sizes": {n:100 for n in PUBLIC_FILES}}

    def plan(self, cost="0.01"):
        payload = canonical(self.env).encode()
        p = {"envelope":self.env,"package_sha256":digest(payload),"package_bytes":len(payload),
             "candidate_release":self.env["candidate"],"expected_release":self.env["predecessor"]}
        return trial.render(p,uuid.UUID(int=1),uuid.UUID(int=2),self.run_at,self.now,self.metrics,Decimal(cost))

    def test_scopes_deadline_execution_and_recovery(self):
        p = self.plan()
        self.assertEqual((p["full_package_reads_planned"],p["full_package_reads_limit"]),(1,2))
        permissions = p["role_definition"]["body"]["properties"]["permissions"][0]
        self.assertEqual((permissions["actions"],permissions["dataActions"]),([],[trial.READ]))
        conditions = [a["body"]["properties"]["condition"] for a in p["assignments"]]
        self.assertEqual(sum(x.count("StringEquals") for x in conditions),9)
        for condition in conditions:
            self.assertIn("!(SubOperationMatches{'Blob.List'})",condition)
            self.assertIn("@Environment[UtcNow] DateTimeLessThan '2026-12-04T17:07:00.000Z'",condition)
        self.assertEqual(len(p["cleanup_arm_delete_order"]),3)
        self.assertIn("INSERT INTO bizmath_fx_worker.one_shot_trials",p["arm_sql"])
        self.assertIn("MAXVALUE 1 START 1 CACHE 1 NO CYCLE",p["arm_sql"])
        self.assertIn("PERFORM nextval(",p["arm_sql"])
        self.assertIn("cron.unschedule",p["arm_sql"])
        self.assertIn("NOLOGIN",p["cleanup_sql"])

    def test_reads_timestamp_of_actual_average_from_db_health(self):
        source = {k: {"last": v["last"], "last_average_at": v["last"], "last_average": v["latest"]}
                  for k, v in self.metrics.items()}
        self.metrics = {"postgres_metrics": source}
        self.plan()
        source["memory_percent"]["last_average_at"] = (self.now - timedelta(minutes=11)).isoformat()
        with self.assertRaisesRegex(ValueError, "fresh"):
            self.plan()
        source["memory_percent"].pop("last_average_at")
        with self.assertRaisesRegex(ValueError, "samples"):
            self.plan()

    def test_refuses_historical_expired_or_over_budget(self):
        with self.assertRaisesRegex(ValueError,"cost"):
            self.plan("0.11")
        self.metrics["cpu_credits_remaining"]["latest"] = 1
        with self.assertRaisesRegex(ValueError,"credits"):
            self.plan()
        self.metrics["cpu_credits_remaining"]["latest"] = 40
        self.metrics["memory_percent"]["latest"] = 90
        with self.assertRaisesRegex(ValueError,"memory"):
            self.plan()
        self.metrics["memory_percent"]["latest"] = 55
        self.metrics["cpu_percent"]["last"] = (self.now-timedelta(minutes=20)).isoformat()
        with self.assertRaisesRegex(ValueError,"fresh"):
            self.plan()
        self.env["candidate"] = trial.RELEASE
        with self.assertRaisesRegex(ValueError,"first approved fixing"):
            self.plan()

    @unittest.skipUnless(os.getenv("BIZMATH_POSTGRES_TEST_DSN"), "Requires a disposable loopback PostgreSQL")
    def test_generated_gate_fuse_survives_rollback(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from src.platform_data.postgres import checked_dsn, local_endpoint

        cluster = checked_dsn(os.environ["BIZMATH_POSTGRES_TEST_DSN"])
        if not local_endpoint(cluster):
            self.fail("Use a disposable loopback PostgreSQL instance")
        admin = self.enterContext(psycopg.connect(cluster, autocommit=True))
        database = "bizmath_fuse_test_" + uuid.uuid4().hex
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        self.addCleanup(admin.execute, sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
        db = self.enterContext(psycopg.connect(make_conninfo(cluster, dbname=database), autocommit=True))
        # Render for the current database minute with timestamps equivalent to a preflight run five minutes ago.
        self.run_at = db.execute("SELECT date_trunc('minute', clock_timestamp())").fetchone()[0].astimezone(timezone.utc)
        self.now = self.run_at - timedelta(minutes=5)
        for metric in self.metrics.values():
            metric["last"] = self.now.isoformat()
        p = self.plan()
        script = p["arm_sql"]
        gate = "bizmath_fx_worker.bizmath_fx_" + p["package_sha256"][:24]
        db.execute("""CREATE SCHEMA bizmath_fx_worker;
            CREATE TABLE bizmath_fx_worker.approval(slot boolean,package_sha256 text,package_bytes integer,
                                                   expected_release text,candidate_release text);
            CREATE TABLE bizmath_fx_worker.receipts(package_sha256 text,release_id text);
            CREATE SEQUENCE bizmath_fx_worker.mock_blob_reads;
            CREATE FUNCTION bizmath_fx_worker.promote() RETURNS text LANGUAGE plpgsql AS $mock$
            BEGIN
             IF EXISTS(SELECT FROM bizmath_fx_worker.receipts) THEN RETURN 'NO_CHANGE'; END IF;
             PERFORM nextval('bizmath_fx_worker.mock_blob_reads');
             RAISE EXCEPTION 'simulated read failure';
            END $mock$;
        """)
        # Use the rendered DDL and gate verbatim, isolating only Cloud/cron administrative prerequisites.
        db.execute(script[script.index("CREATE TABLE IF NOT EXISTS"):script.index("SELECT azure_storage.account_add")])
        db.execute(script[script.index("INSERT INTO bizmath_fx_worker.approval"):script.index("REVOKE ALL ON FUNCTION")])
        with self.assertRaisesRegex(psycopg.errors.RaiseException, "simulated read failure"):
            db.execute("SELECT " + gate + "()")
        with self.assertRaises(psycopg.errors.SequenceGeneratorLimitExceeded):
            db.execute("SELECT " + gate + "()")
        self.assertEqual(db.execute("SELECT last_value FROM bizmath_fx_worker.mock_blob_reads").fetchone()[0],1)
        db.execute("INSERT INTO bizmath_fx_worker.receipts VALUES (%s,%s)", (p["package_sha256"],p["release"]))
        self.assertEqual(db.execute("SELECT " + gate + "()").fetchone()[0],"NO_CHANGE")
        self.assertEqual(db.execute("SELECT last_value FROM bizmath_fx_worker.mock_blob_reads").fetchone()[0],1)
