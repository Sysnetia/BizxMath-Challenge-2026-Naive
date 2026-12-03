import csv
import io
import json
import unittest

from scripts.team_finance_coverage import project, sha


class TeamCoverageProjectionTests(unittest.TestCase):
    def source(self, scope="security"):
        rows = [
            ["ABB", "prices", "2025-Q1", scope, "2", "0", "private-field-one"],
            ["ABB", "prices", "2025-Q1", scope, "0", "1", "private-field-two"],
            ["ABB", "ratios", "2025-Q1", scope, "2", "0", "private-field-one"],
        ]
        csv_file = io.StringIO(newline="")
        writer = csv.writer(csv_file)
        writer.writerow(["symbol", "resource", "coverage_period", "scope", "available", "missing", "source_ids"])
        writer.writerows(rows)
        content = csv_file.getvalue().encode()
        return content, {"csv_sha256": sha(content), "release_id": "1" * 64, "groups": 3,
                         "missing": 1, "available": 4}

    def test_projection_excludes_private_columns_and_groups_counts(self):
        manifest, slices = project(*self.source())
        self.assertEqual((manifest["available_slots"], manifest["missing_slots"]), (4, 1))
        self.assertEqual([s[0]["rows"] for s in slices], [1, 1])
        self.assertEqual(slices[0][2], [("ABB", "2025-Q1", "security", 2, 1)])
        for _, payload, _ in slices:
            self.assertNotIn(b"private-field", payload)
            self.assertNotIn(b"source_ids", payload)
        self.assertNotIn("private-field", json.dumps(manifest))

    def test_pin_counts_and_dimensions_fail_closed(self):
        content, receipt = self.source()
        with self.assertRaises(ValueError):
            project(content, {**receipt, "csv_sha256": "0" * 64})
        with self.assertRaises(ValueError):
            project(content, {**receipt, "groups": 10})
        with self.assertRaises(ValueError):
            project(*self.source(scope="private-free-text"))
