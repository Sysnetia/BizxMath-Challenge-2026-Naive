"""Publication contract tests use synthetic rights receipts only in a temporary store."""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from src.platform_data.api import create_app
from src.platform_data.db import connection, migrate
from src.platform_data.etl import PUBLIC_FILES, reconcile, sync
from src.platform_data.financial_release import approved_release, can_read

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)
RAW = hashlib.sha256(b"non-economic test fixture").hexdigest()
ENV = "BIZMATH_FINANCE_RELEASE_SHA256"

def sample():
    receipt = {"lineage":"independent_issuer","status":"approved","public_platform_display":True,
               "public_api_distribution":True,"commercial_derivatives_cleared":True,
               "verified_at":"2026-01-01T00:00:00Z","available_at":"2026-04-01T08:00:00+07:00",
               "source_url":"https://issuer.example/statement","rights_url":"https://issuer.example/licence","version":"1"}
    fact = {"resource":"ratios","symbol":"ABB","period":"2025","definition_version":"test.assets.v1",
            "code":"ROA","scope":"consolidated","validation_status":"validated","published_at":"2026-04-02T00:00:00Z",
            "input_sha256":[RAW],"unit":"%","value":1,"basis":"fy","denominator_type":"average_total_assets","denominator_vnd_bn":10}
    return {"schema_version":1,"status":"validated","layer":"public","sources":{RAW:receipt},"observations":[fact]}


class PublicFinancialReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/"approved/financial"
        self.path.mkdir(parents=True)

    def read(self, doc, *, now=NOW):
        payload=json.dumps(doc).encode()
        pin=hashlib.sha256(payload).hexdigest()
        (self.path/(pin+".json")).write_bytes(payload)
        with patch.dict(os.environ,{ENV:pin}):
            return approved_release(self.root,now=now)

    def test_published_fact_and_membership_revisions_withdrawn_transactionally(self):
        doc=sample()
        db_path=self.root/"db.sqlite"
        migrate(db_path)
        with connection(db_path) as db:
            db.execute("INSERT INTO banks VALUES('ABB','b1','A',NULL,'{}')")
            db.commit()
            def apply(result):
                db.execute("BEGIN IMMEDIATE")
                try:
                    seq=db.execute("INSERT INTO releases(release_id,created_at,inputs_json,changed_resources,changed_rows) VALUES(?,'test','{}','[]',0)",(result.fingerprint,)).lastrowid
                    counts={}
                    def put(table,keys,rows):
                        counts[table]=reconcile(db,table,keys,rows,seq)
                    result.apply(put)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
                return counts
            ok=self.read(doc)
            self.assertEqual(ok.status,"APPROVED")
            self.assertEqual(apply(ok),{"financial_facts":1,"financial_quality":0,"benchmarks":3})
            self.assertEqual(sum(apply(ok).values()),0)
            self.assertEqual(db.execute("SELECT members_json FROM benchmarks LIMIT 1").fetchone()[0],'["ABB"]')
            doc["observations"][0]["value"]=2
            self.assertEqual(apply(self.read(doc))["financial_facts"],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM revisions WHERE resource='financial_facts'").fetchone()[0],1)
            doc["sources"][RAW]["public_api_distribution"]=False
            held=self.read(doc)
            self.assertEqual(held.status,"REVIEW_REQUIRED")
            apply(held)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM benchmarks").fetchone()[0],0)

    def test_missing_values_and_market_point_in_time(self):
        doc=sample()
        row=doc["observations"][0]
        row.update(value=None,missing_reason="unavailable_as_of")
        result=self.read(doc)
        self.assertEqual((len(result.facts),len(result.findings),len(result.benchmarks)),(0,1,0))
        row.update(resource="valuations",code="pe",unit="x",scope="security",value=6,period="2026-03-31",
                   as_of="2026-03-31T16:00:00+07:00")
        self.assertEqual(self.read(doc).status,"REVIEW_REQUIRED")
        row.update(period="2026-04-01",as_of="2026-04-01T16:00:00+07:00")
        self.assertEqual(self.read(doc).status,"APPROVED")
        doc["sources"][RAW]["valid_until"]="2026-12-03T00:00:00Z"
        self.assertEqual(self.read(doc).status,"REVIEW_REQUIRED")

    def test_pinned_bytes_and_legal_lineage(self):
        doc=sample()
        result=self.read(doc)
        (self.path/(result.fingerprint+".json")).write_bytes(b"changed")
        with patch.dict(os.environ,{ENV:result.fingerprint}):
            self.assertEqual(approved_release(self.root).status,"REVIEW_REQUIRED")
        with patch.dict(os.environ,{ENV:""}):
            self.assertEqual(approved_release(self.root).status,"NOT_APPROVED")
        doc["sources"][RAW]["source_url"]="https://huggingface.co/datasets/tinixai/ocr_annual_financials"
        self.assertEqual(self.read(doc).status,"REVIEW_REQUIRED")

    def test_read_guard_expires_between_scheduled_syncs(self):
        doc=sample()
        doc["sources"][RAW]["valid_until"]="2026-12-04T00:00:00Z"
        result=self.read(doc)
        pin=result.fingerprint.split("|")[0]
        db_path=self.root/"guard.sqlite"
        migrate(db_path)
        with connection(db_path) as db:
            db.execute("INSERT INTO releases(release_id,created_at,inputs_json,changed_resources,changed_rows) VALUES(?,'test',?,'[]',0)",
                       ("test",json.dumps({"finance_publication":result.fingerprint})))
            with patch.dict(os.environ,{ENV:pin}):
                self.assertTrue(can_read(db,now=NOW))
                self.assertFalse(can_read(db,now=datetime(2026,12,4,tzinfo=timezone.utc)))
            with patch.dict(os.environ,{ENV:""}):
                self.assertFalse(can_read(db,now=NOW))

    def test_operator_pin_drives_public_etl_api_and_revocation(self):
        import shutil
        from fastapi.testclient import TestClient

        source=Path(__file__).resolve().parents[1]/"data"
        for name in (*PUBLIC_FILES, "metadata/azure_publication.json"):
            dest=self.root/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/name,dest)
        pin=self.read(sample()).fingerprint
        db=self.root/"integration.sqlite"
        with TestClient(create_app(db)) as client, patch.dict(os.environ,{ENV:pin}):
            self.assertEqual(sync(self.root,db)["resources"]["financial_facts"],1)
            self.assertEqual(client.get("/api/v1/ratios",params={"symbol":"ABB"}).json()["total"],1)
            self.assertEqual(client.get("/api/v1/benchmarks").json()["total"],3)
            self.assertEqual(sync(self.root,db)["status"],"NO_CHANGE")
            with patch.dict(os.environ,{ENV:""}):
                self.assertEqual(client.get("/api/v1/ratios").json()["items"],[])
                self.assertEqual(sync(self.root,db)["resources"]["financial_facts"],1)
                self.assertEqual(client.get("/api/v1/benchmarks").json()["items"],[])
