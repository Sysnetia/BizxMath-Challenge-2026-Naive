import csv
import io
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from src.preprocessing import financial_workflow as finance
from src.preprocessing.statement_audit import DERIVATIONS, derived_evidence


class StatementEvidenceTests(unittest.TestCase):
    def test_aggregate_requires_independent_components_and_matching_amount(self):
        # Synthetic locators exercise the rule discovered in ABB's workbook.
        names = DERIVATIONS["npl"][1]
        rows = {name: [{"document": "bank/year.md", "table": 5, "line": n,
                        "value": n, "evidence": "component"}] for n, name in enumerate(names, 1)}
        formula = [{"evidence": DERIVATIONS["npl"][0]}]
        self.assertEqual(len(derived_evidence("npl", 6, formula, rows.get)), 3)
        self.assertIsNone(derived_evidence("npl", 7, formula, rows.get))
        rows[names[-1]][0]["document"] = "bank/other-edition.md"
        self.assertIsNone(derived_evidence("npl", 6, formula, rows.get))
        rows[names[-1]] = []
        self.assertIsNone(derived_evidence("npl", 6, formula, rows.get))

    def test_duplicate_or_circular_component_is_held(self):
        label, (ppop, opex) = DERIVATIONS["toi"]
        one = {"document": "bank/year.md", "table": 5, "line": 1,
               "value": 2, "evidence": "component"}
        two = {**one, "line": 2, "value": -1}
        rows = {ppop: [one], opex: [two]}
        self.assertTrue(derived_evidence("toi", 3, [{"evidence": label}], rows.get))
        rows[ppop] = [one, one]
        self.assertIsNone(derived_evidence("toi", 3, [{"evidence": label}], rows.get))
        rows[ppop] = [{**one, "document": "BCTC gốc"}]
        self.assertIsNone(derived_evidence("toi", 3, [{"evidence": label}], rows.get))


def read_table(directory, record, name):
    path = directory / "objects" / record["outputs"][name]
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@unittest.skipUnless(os.environ.get("BIZMATH_TEST_FINANCIAL_HANDOFF"), "Requires the owners' local financial handoff")
class RealFinancialReplay(unittest.TestCase):
    def test_abb_lineage_new_session_trade_revision_and_recovery(self):
        # Do not fabricate a price or alter the supplied workbook. Hold out a real
        # quote, then independently restore its verified unadjusted trading close.
        root = Path(os.environ["BIZMATH_TEST_FINANCIAL_HANDOFF"])
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            handoff, state = store / "handoff", store / "state"
            for name in finance.FILES.values():
                (handoff/name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root/name, handoff/name)
            def run():
                return finance.run(store/"data", state_dir=state, handoff_root=handoff)
            def current():
                return json.loads((state/"current.json").read_bytes())
            held = {}
            for name, date_field in (("prices", "date"), ("trades", "price_date")):
                path = handoff / finance.FILES[name]
                held[name] = path.read_bytes()
                rows = list(csv.DictReader(io.StringIO(held[name].decode("utf-8-sig"))))
                dates = {r[date_field] for r in rows if r["symbol"] == "VCB"}
                if name == "prices":
                    day = max(dates)
                self.assertIn(day, dates, "Replay needs an actual same-day trade reference")
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=rows[0])
                    writer.writeheader()
                    writer.writerows(r for r in rows if (r["symbol"], r[date_field]) != ("VCB", day))
            first = run()
            self.assertEqual(first["status"], "UPDATED", first)
            self.assertEqual(first["facts"]["banks"], 27)
            self.assertGreater(first["facts"]["abb_reconciled_derivations"], 0)
            initial = current()
            for name in ("prices", "trades"):
                (handoff/finance.FILES[name]).write_bytes(held[name])
                delta = run()
                self.assertEqual(delta["status"], "UPDATED", delta)
                self.assertEqual(set(delta["recomputed_by_symbol"]), {"VCB"})
                self.assertLess(delta["recomputed_sessions"], first["recomputed_by_symbol"]["VCB"])
                self.assertEqual(delta["recomputed_ratios"], 0)
                self.assertTrue(delta["screen_rebuilt"])
                record = current()
                vals = read_table(state, record, "valuation/VCB")
                latest = next(r for r in vals if r["price_date"] == day)
                self.assertEqual(bool(latest["close_vnd"]), name == "trades")
            self.assertEqual(record["outputs"]["valuation/ABB"], initial["outputs"]["valuation/ABB"])
            self.assertEqual(run()["status"], "NO_CHANGE")
            self.assertEqual(len(read_table(state, record, "screener")), 27)
            self.assertEqual(len(read_table(state, record, "valuation_group_medians")), 2)
            path = handoff / finance.FILES["trades"]
            # A duplicate exact source row is a malformed handoff, not a revision.
            path.write_bytes(held["trades"].rstrip() + b"\n" + held["trades"].splitlines()[-1] + b"\n")
            self.assertEqual(run()["status"], "REVIEW_REQUIRED")
            self.assertEqual(current(), record)
            path.write_bytes(held["trades"])
            self.assertEqual(run()["status"], "NO_CHANGE")
