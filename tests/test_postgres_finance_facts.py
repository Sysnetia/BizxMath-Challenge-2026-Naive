import hashlib
import math
import unittest

from scripts.postgres_finance_facts import row_digest, shard_digest


class FinancialCloudChecksums(unittest.TestCase):
    def test_numeric_values_use_float8_network_order(self):
        self.assertEqual(row_digest(("ABC", 1.0, None, "")),
                         hashlib.sha256(b"ABC\x1f3ff0000000000000\x1f\x1e\x1f").hexdigest())
        self.assertNotEqual(row_digest((None,)), row_digest(("",)))
        self.assertNotEqual(row_digest((1.0,)), row_digest((1,)))

    def test_ambiguous_and_nonfinite_values_fail_closed(self):
        for v in ("A\x1fB", "\x1e", "\x00", math.nan, math.inf):
            with self.subTest(value=v), self.assertRaises(ValueError):
                row_digest((v,))

    def test_order_or_value_revisions_create_new_shards(self):
        a, b = ("ABC", "2025", 12.0), ("ABC", "2026", 12.0)
        self.assertNotEqual(shard_digest([a, b]), shard_digest([b, a]))
        self.assertNotEqual(shard_digest([a, b]), shard_digest([a, (*b[:2], 12.01)]))
