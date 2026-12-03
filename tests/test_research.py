"""Synthetic private handoff tests. Values here are fixtures, never collected evidence."""
import csv
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from src.platform_data.db import connection
from src.platform_data import research


def csv_file(rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


def save(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.db = self.data / "raw/platform" / research.DB_NAME
        self.directory = self.data / "raw/pipeline/financial"
        self.grant_path = self.data / "raw/financials/internal_display_grant.json"
        self.archive = self.data / "raw/team_handoff"
        self.edition = "a" * 40
        self.outputs = {}
        inputs = {}
        def obj(key, body):
            sha = research.digest(body)
            save(self.directory / "objects" / sha, body)
            self.outputs[key] = sha
        def inp(key, body):
            save(self.archive / self.edition / research.FILES[key], body)
            inputs[key] = research.digest(body)
        save(self.archive / "state.json", json.dumps({"commit": self.edition}).encode())
        symbol, year, day = "ABB", "2024", "2025-04-02"
        self.day = day
        inp("prices", csv_file([dict(symbol=symbol, date=day, open=2, high=3, low=1, close=2, volume=1,
                                     ohlc_valid=True, source_price="fixture")]))
        inp("disclosures", csv_file([dict(symbol=symbol, fiscal_year=year, publication_date="2025-03-01",
                                         report_url="https://issuer.example/fixture")]))
        inp("splits", b"symbol,ex_date,factor,split_source\n")
        inp("opening", b"symbol,fiscal_year,field,opening_value_million,source\n")
        for k in set(research.FILES) - set(inputs):
            inp(k, ("synthetic-" + k).encode())
        obj("clean_statements", csv_file([dict(symbol=symbol, fiscal_year=year, npl=1, loans=10)]))
        locators = [dict(symbol=symbol, fiscal_year=int(year), field=k, method="owners_correction", cell="fixture",
                         scope="Hợp nhất") for k in ("npl", "loans")]
        obj("statement_lineage", research.compact(locators).encode())
        obj("statement_findings", b"[]")
        row = dict(symbol=symbol, fiscal_year=year, nim_reported_source="")
        row.update({("loan_growth" if k == "credit_growth" else k) + "_pct": "" for k in research.RATIO_FIELDS})
        row["npl_pct"] = 10
        key = f"ratios/{symbol}/{year}"
        obj(key, csv_file([row]))
        obj("screener", csv_file([dict(symbol=symbol, price_date=day, cutoff_date=day, financial_fiscal_year=year)]))
        market_row = {k: "" for k in ("close_vnd", "trade_price_source", "share_basis_source", "share_basis_method",
                                     "outstanding_shares", "pb", "pe", "eps_annual_vnd", "bvps_vnd", "market_cap_vnd",
                                     "market_cap_registered_proxy_vnd", "report_url")}
        market_row.update(symbol=symbol, price_date=day, ohlc_valid=True, price_basis="unverified",
                          registered_shares=20, fiscal_year=year, publication_date="2025-03-01",
                          valuation_period_status="verified", market_cap_method="unverified",
                          pb_missing_reason="share_basis_unverified", pe_missing_reason="annual_eps_unverified")
        obj("valuation/ABB", csv_file([market_row]))
        obj("valuation_group_medians", csv_file([dict(cutoff_date=day, metric=k, group_median="", eligible_count=0,
                                                       eligible_symbols="") for k in ("pb", "pe")]))
        obj("valuation_group_members", csv_file([dict(cutoff_date=day, metric=k, symbol=symbol, eligible="False",
                                                       multiple="", exclusion_reason="synthetic_gap") for k in ("pb", "pe")]))
        self.manifest = {"version": research.HANDOFF_VERSION, "layer": "quarantined_team_handoff",
                         "rights": "PUBLICATION_UNVERIFIED", "approved_for_platform": False,
                         "input_sha256": inputs, "outputs": self.outputs,
                         "ratio_inputs": {key: "b"*64}, "cutoff": day}
        self.grant = {"version": 1, "status": "approved", "audience": "authenticated_team",
                      "permitted_use": "internal_display", "reviewed_at": "2025-01-01", "evidence": "synthetic fixture",
                      "datasets": sorted(research.DATASETS)}
        self.pin()

    def pin(self):
        payload = research.compact(self.manifest).encode()
        sha = research.digest(payload)
        save(self.directory / "objects" / sha, payload)
        save(self.directory / "current.json", research.compact({**self.manifest, "manifest_sha256": sha}).encode())
        self.grant["manifest_sha256"] = sha
        self.write_grant()

    def write_grant(self):
        save(self.grant_path, research.compact(self.grant).encode())

    def test_point_in_time_missing_and_scope_checked_group(self):
        first = research.sync(self.data, self.db)
        self.assertEqual(first["status"], "UPDATED")
        with connection(self.db, readonly=True) as db:
            self.assertTrue(research.can_read(db, self.data, "reports"))
            self.assertEqual(db.execute("SELECT count(*) FROM research_benchmarks WHERE code='NPL' AND sample_size=1").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT missing_reason FROM research_quality WHERE resource='valuations' AND code='pe'").fetchone()[0],
                             "annual_eps_unverified")
            self.assertEqual(db.execute("SELECT count(*) FROM research_facts WHERE code='market_cap'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM research_reports").fetchone()[0], 1)
        self.assertEqual(research.sync(self.data, self.db)["changed_rows"], 0)
        self.grant["datasets"] = ["prices"]
        self.write_grant()
        with connection(self.db, readonly=True) as db:
            self.assertFalse(research.can_read(db, self.data))
        research.sync(self.data, self.db)
        with connection(self.db, readonly=True) as db:
            self.assertTrue(research.can_read(db, self.data, "quotes"))
            self.assertFalse(research.can_read(db, self.data, "reports"))
            self.assertEqual(db.execute("SELECT count(*) FROM research_reports").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM research_facts WHERE resource='ratios'").fetchone()[0], 0)

    def test_revocation_checksum_and_isolation(self):
        research.sync(self.data, self.db)
        self.grant_path.unlink()
        unavailable_archive = self.archive.with_name("handoff-absent-for-withdrawal-test")
        self.archive.rename(unavailable_archive)
        with connection(self.db, readonly=True) as db:
            self.assertFalse(research.can_read(db, self.data))
        self.assertEqual(research.sync(self.data, self.db)["status"], "WITHHELD")
        with connection(self.db, readonly=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM research_facts").fetchone()[0], 0)
        unavailable_archive.rename(self.archive)
        self.write_grant()
        save(self.directory / "objects" / self.outputs["clean_statements"], b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            research.sync(self.data, self.db)
        with self.assertRaisesRegex(ValueError, "dedicated"):
            research.sync(self.data, self.db.with_name("bizmath.sqlite3"))
        self.assertFalse(self.db.with_name("bizmath.sqlite3").exists())

    def test_narrowed_derived_access_and_revocation_during_commit(self):
        first = research.sync(self.data, self.db)
        self.grant["datasets"] = ["benchmarks"]
        self.write_grant()
        research.sync(self.data, self.db)
        with connection(self.db, readonly=True) as db:
            self.assertTrue(research.can_read(db, self.data, "benchmarks"))
            for resource in ("reports", "screener", "compare", "valuations", "financial-quality"):
                self.assertFalse(research.can_read(db, self.data, resource))
            self.assertEqual(db.execute("SELECT count(*) FROM research_quality").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM research_benchmarks WHERE basis='session'").fetchone()[0], 0)
        self.grant["datasets"] = sorted(research.DATASETS)
        self.write_grant()
        build = research._valuation_medians
        def revoke(*args):
            build(*args)
            self.grant["status"] = "revoked"
            self.write_grant()
        with patch.object(research, "_valuation_medians", side_effect=revoke), self.assertRaises(ValueError):
            research.sync(self.data, self.db)
        with connection(self.db, readonly=True) as db:
            self.assertFalse(research.can_read(db, self.data, "benchmarks"))
            self.assertEqual(db.execute("SELECT count(*) FROM research_runs").fetchone()[0], 2)
        self.grant["status"] = "approved"
        self.write_grant()
        self.assertEqual(research.sync(self.data, self.db)["release_id"], first["release_id"])

    def test_same_rows_new_receipt_records_zero_economic_changes(self):
        research.sync(self.data, self.db)
        self.grant["evidence"] = "amended synthetic receipt with identical data scope"
        self.write_grant()
        self.assertEqual(research.sync(self.data, self.db)["changed_rows"], 0)
        with connection(self.db, readonly=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM research_runs").fetchone()[0], 2)

    def test_scope_requires_matching_explicit_locators(self):
        self.assertEqual(research._scope({"inputs": [{"document": "x/HOP_NHAT.md"}]}), "consolidated")
        self.assertEqual(research._scope({"inputs": [{"document": "x/HOP_NHAT.md"}, {"document": "unknown.md"}]}), research.UNVERIFIED)
        self.assertEqual(research._scope({"scope": "scope missing", "inputs": [{"document": "HOP_NHAT.md"}]}), research.UNVERIFIED)
