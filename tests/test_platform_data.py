"""Published-checkout integration tests. All economic observations come from the released CSVs."""
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from src.platform_data.api import create_app
from src.platform_data.db import connection
from src.platform_data.etl import PUBLIC_FILES, VIEWS, sync

BASE = Path(__file__).resolve().parents[1] / "data"

class PlatformTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)/"data"
        for name in (*PUBLIC_FILES,"metadata/azure_publication.json"):
            dest = self.data/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_bytes((BASE/name).read_bytes())
        self.db = self.data.parent/"test.sqlite3"
        self.initial = sync(self.data,self.db)
        self.client = TestClient(create_app(self.db))
        self.addCleanup(self.client.close)

    def test_read_filters_etag_and_derived_lineage(self):
        client=self.client
        res=client.get("/api/v1/observations", params={"code":"cpi_growth_mom_nsa_m","start":"2014-01","end":"2014-01"})
        self.assertEqual(res.status_code,200)
        rows=res.json()
        self.assertEqual(rows["total"],1)
        self.assertEqual(len(rows["items"][0]["raw_sha256"].split()),2)
        self.assertEqual(len(rows["items"][0]["source_urls"]),2)
        self.assertEqual(client.get(str(res.url),headers={"If-None-Match":res.headers["etag"]}).status_code,304)
        self.assertEqual(client.get("/api/v1/observations?limit=100000").status_code,422)
        self.assertEqual(client.get("/api/v1/banks/ABB").json()["symbol"],"ABB")
        self.assertEqual(client.get("/api/v1/banks").json()["total"],27)
        self.assertEqual(client.get("/api/v1/industry?scope=macro").json()["total"],0)
        with patch.dict("os.environ", {"BIZMATH_OPS_TOKEN":"local-test-only"}):
            self.assertEqual(client.get("/api/v1/ops/status").status_code,403)
            self.assertEqual(client.get("/api/v1/ops/status",headers={"Authorization":"Bearer local-test-only"}).status_code,200)

    def test_incremental_metadata_and_transactional_recovery(self):
        path=self.data/"metadata/document_catalog.csv"
        original=path.read_bytes()
        records=list(csv.DictReader(io.StringIO(original.decode("utf-8-sig"))))
        # Schema-preserving test-only bibliographic correction in an isolated copy.
        records[0]["title"] += " [test edition]"
        with path.open("w",encoding="utf8",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=records[0].keys()); writer.writeheader(); writer.writerows(records)
        changed=sync(self.data,self.db)
        self.assertEqual(changed["resources"],{"reports":1})
        self.assertEqual(sync(self.data,self.db)["status"],"NO_CHANGE")
        with connection(self.db,readonly=True) as db:
            prev=json.loads(db.execute("SELECT previous_record FROM revisions WHERE resource='reports'").fetchone()[0])
            self.assertNotIn("[test edition]",prev["title"])
        (self.data/VIEWS[0]).write_bytes(b"truncated transfer")
        with self.assertRaisesRegex(ValueError,"checksum"):
            sync(self.data,self.db)
        self.assertEqual(self.client.get("/api/v1/release").json()["release_id"],changed["release_id"])
        self.assertGreater(self.client.get("/api/v1/observations?limit=1").json()["total"],5000)
