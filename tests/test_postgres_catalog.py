import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from scripts import postgres_catalog as catalog


class CatalogTests(unittest.TestCase):
    def test_records_preserve_nested_values_and_shape(self):
        layout, rows = catalog.parse_records("json", b'{"a":[],"b":{"x":[2]},"c":[true,null],"d":""}')
        self.assertEqual(layout, {"a":"list", "b":"object", "c":"list", "d":"scalar"})
        self.assertEqual(rows, [("b","x",[2]), ("c","0",True), ("c","1",None), ("d","d","")])

    def test_csv_width_and_columns_checked(self):
        for raw in (b"a,a\n1,2\n", b"a,b\n1\n", b"a,b\n1,2,3\n"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                catalog.parse_records("csv", raw)
        _, rows = catalog.parse_records("csv", b"id,period\n01,\n")
        self.assertEqual(rows[0][2], {"id":"01", "period":""})

    def test_unchanged_enrollment_uses_no_network(self):
        with TemporaryDirectory() as tmp, patch.object(catalog.blob, "connect", side_effect=AssertionError):
            data = Path(tmp)
            self.assertEqual(catalog.synchronize("0"*64, enrolled_data=data, scheduled=True)["status"], "NOT_DUE")
            pin = json.loads((catalog.blob.ROOT / "data/metadata/azure_publication.json").read_bytes())["snapshot_sha256"]
            state = data/catalog.STATE
            state.parent.mkdir(parents=True)
            state.write_text(json.dumps({"inputs":{"schema_version":1, "history_sha256":"0"*64,
                                                   "snapshot_sha256":pin}, "edition_sha256":"1"*64}))
            self.assertEqual(catalog.synchronize("0"*64, enrolled_data=data, scheduled=True)["source_blobs_read"], 0)
