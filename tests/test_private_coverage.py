"""Coverage counts dates, missing slots and distinct input pins without exporting values."""
import sqlite3
import unittest

from scripts.private_coverage import QUERY


class PrivateCoverageTests(unittest.TestCase):
    def test_frequency_and_missing_provenance_do_not_inflate_counts(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE research_sources(id TEXT PRIMARY KEY, source_sha256 TEXT);
                CREATE TABLE research_values(symbol,resource,code,scope,definition_version,unit,
                                             period,published_at,missing_reason,value,source_id);
                INSERT INTO research_sources VALUES ('first','pin-a'),('second','pin-b');
                INSERT INTO research_values VALUES
                    ('TEST','prices','close','test','v1','unit','2025-06-01',NULL,NULL,1,'first'),
                    ('TEST','prices','close','test','v1','unit','2025-06-02',NULL,NULL,2,'second'),
                    ('TEST','actions','split','test','v1','unit','2025-06-01',NULL,NULL,1,'first'),
                    ('TEST','ratios','nim','test','v1','unit','2025',NULL,'no_denominator',NULL,NULL);
            """)
            rows = {row["resource"]:row for row in db.execute(QUERY)}
        prices = rows["prices"]
        self.assertEqual((prices["available"], prices["coverage_period"], prices["observation_frequency"]),
                         (2, "2025-Q2", "session"))
        self.assertEqual(set(prices["source_ids"].split(",")), {"first", "second"})
        self.assertIsNone(rows["ratios"]["source_ids"])
        self.assertEqual(set(prices["source_sha256s"].split(",")), {"pin-a", "pin-b"})
        self.assertEqual((rows["actions"]["observation_frequency"], prices["rights_status"]), ("event", "LOCAL_ONLY"))
        self.assertEqual((rows["ratios"]["observation_frequency"], rows["ratios"]["missing"],
                          rows["ratios"]["quality_status"], rows["ratios"]["reason"]),
                         ("annual", 1, "missing", "no_denominator"))
