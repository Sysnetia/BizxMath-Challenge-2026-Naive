"""Synthetic, clearly local parser fixtures. Real issuer rights are verified separately."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from src.preprocessing.statement_tables import extract, normalize_number, sync, validate, _valid_receipt
from src.preprocessing.statement_ratios import calculate
from src.preprocessing.bank_benchmarks import aggregate_benchmarks
from src.preprocessing.financial_workflow import _retired_origin
from src.preprocessing.bank_master import identify


class StatementTables(unittest.TestCase):
    def setUp(self):
        self.receipt = dict(bank="ABB", period_end="2025-12-31", period_basis="balance",
                            statement_scope="consolidated", numeric_locale="vi-VN", original_unit="thousand_VND",
                            column_label="31/12/2025", rights_evidence="Local parser fixture")
        self.reference = dict(document_id="fixture", version="1", source_url="https://example.invalid",
                              original_sha256="1"*64, extraction_sha256="2"*64, method="test_fixture")

    def test_verified_column_and_literal_zeros(self):
        matrix = [["Chỉ tiêu","Ghi chú","31/12/2024","31/12/2025"],
                  ["Tổng tài sản","12","5","10.000,50"],["Vốn điều lệ","8","7","-"],
                  ["Tiền gửi của khách hàng","8","7","0"],["Nợ có khả năng mất vốn","11","6","3.3.09"]]
        rows, problems = extract(matrix,self.receipt,self.reference,3,2)
        self.assertEqual([(r["field"],r["value"],r["row"],r["column"]) for r in rows],
                         [("assets","10.00050",2,4),("deposits","0.000",4,4)])
        self.assertEqual(problems[0]["rule"],"AMBIGUOUS_NUMERIC_FORMAT")
        self.assertEqual(normalize_number("(42,4)","vi-VN"),-normalize_number("42,4","vi-VN"))
        self.assertEqual(extract(matrix,{**self.receipt,"column_label":"31/12/2026"},self.reference,3,2),([],[]))

    def test_balance_identity_and_conflict_quarantine(self):
        fields = [["31/12/2025"],["Tổng tài sản","100"],["Nợ phải trả","50"],["Vốn chủ sở hữu","40"]]
        fields[0] = ["Chỉ tiêu","31/12/2025"]
        rows, _ = extract(fields,self.receipt,self.reference,1,1)
        self.assertEqual(validate(rows)[0],[])
        self.assertEqual(validate(rows)[1][0]["rule"],"BALANCE_SHEET_IDENTITY")
        self.assertEqual(validate([rows[0],dict(rows[0],value="3")])[0],[])

    def test_ratios_scope_weights_and_provenance(self):
        base = dict(**self.reference,unit="million_VND", symbol="ABB", statement_scope="consolidated",
                    page=1,table=2,row=3,column=4,validation_status="VALIDATED_LOCAL")
        facts = []
        for key, values in {("2024-12-31","balance"):{"equity":100,"loans":100,"deposits":200,"assets":300,"earning_assets":100},
                            ("2025-12-31","balance"):{"casa":100,"equity":120,"loans":150,"npl":5,"deposits":220,"assets":360,
                                                       "earning_assets":120,"regulatory_capital":10,"rwa":100},
                            ("2025-12-31","FY"):{"pat":10,"opex":-7,"toi":15,"nii":11}}.items():
            for field, value in values.items():
                facts.append({**base,"field":field,"value":str(value),"period_end":key[0],"period_basis":key[1]})
        ratios=calculate(facts)
        self.assertEqual(len(ratios),9)
        nim=next(r for r in ratios if r["indicator_code"]=="NIM")
        self.assertEqual(nim["value_pct"],10)
        self.assertEqual(len(json.loads(nim["input_ref"])),3)
        self.assertEqual(len(aggregate_benchmarks(ratios,local_research=True)),27)
        with self.assertRaisesRegex(ValueError,"rights"):
            aggregate_benchmarks(ratios)
        facts[-1]["statement_scope"]="standalone"
        self.assertFalse(any(r["indicator_code"]=="NIM" for r in calculate(facts)))

    def test_empty_private_inbox_keeps_coverage_and_manifest(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=sync(root)
            current=root/"raw/pipeline/statement_tables/current.json"
            saved=current.read_bytes()
            self.assertEqual((first["status"],first["observations"],first["reparsed"]),("BLOCKED",0,0))
            self.assertEqual(sync(root)["status"],"BLOCKED")
            self.assertEqual(current.read_bytes(),saved)
            self.assertFalse((root/"processed").exists())

    def test_workbook_explicit_retired_locator(self):
        from openpyxl import Workbook
        with TemporaryDirectory() as tmp:
            w=Workbook()
            w.active.title="Tra cứu"
            w.active.append(["bank","year","field","value","state","source"])
            w.active.append(["ABB",2025,"assets",None,None,"tinixai/ocr_annual_financials/old.md"])
            p=Path(tmp)/"fixture.xlsx"
            w.save(p)
            w.close()
            self.assertTrue(_retired_origin(p))
