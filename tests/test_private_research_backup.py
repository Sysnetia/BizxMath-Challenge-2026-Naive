import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from scripts.private_research_backup import BASE_EDITION_FIELDS, base_tables, reusable_tables


class PrivateBackupReuse(unittest.TestCase):
    def test_updated_partitions_are_taken_from_current_snapshot(self):
        finance, sbv = tuple(BASE_EDITION_FIELDS)
        previous = {"editions":{"finance_shards":[["x"]],"sbv_shards":[["y"]]},
                    "rows":{finance:9, sbv:10}}
        current = {"editions":{"finance_shards":[["z"]],"sbv_shards":[["y"]]},
                   "rows":{finance:9,sbv:10}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt = {"version":2, "objects":{"base":{"sha256":"f"*64}},
                       "restored_counts":{}, "base_retained":[finance,sbv], "inventory":previous}
            (root/("a"*64+".json")).write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(reusable_tables(root,"f"*64,current),{sbv})
            self.assertEqual(reusable_tables(root,"f"*64,previous),{finance,sbv})

    def test_restore_accepts_manifest_lists_and_empty_selection(self):
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.check_output", return_value=
                "321; 0 17 TABLE DATA bizmath_team_finance finance_value operator\n"):
            target = Path(tmp) / "restore.list"
            self.assertEqual(base_tables("base.dump", target, ["bizmath_team_finance.finance_value"]),
                             ["bizmath_team_finance.finance_value"])
            self.assertEqual(base_tables("base.dump", target, []), [])
