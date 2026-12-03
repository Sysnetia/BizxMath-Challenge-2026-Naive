"""Read receipted statement tables into a private, reproducible financial data release."""
import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata

from src.data_collection.macro_http import atomic_write, writer_lock, write_json
from src.ingestion.financial_inbox import TableRows, _inputs
from .statement_ratios import calculate
from .bank_benchmarks import aggregate_benchmarks

VERSION = 1
# Exact economic labels. A note number or a loan balance net of provisions is not a gross balance.
NAMES = {
    "assets": ["tổng tài sản", "tổng cộng tài sản"],
    "liabilities": ["tổng nợ phải trả", "nợ phải trả"],
    "equity": ["tổng vốn chủ sở hữu", "vốn chủ sở hữu", "vốn và các quỹ"],
    "common_equity": ["vốn chủ sở hữu thuộc về cổ đông của ngân hàng mẹ"],
    "minority_equity": ["lợi ích của cổ đông không kiểm soát"],
    "charter_capital": ["vốn điều lệ"], "loans": ["cho vay khách hàng gộp", "tổng dư nợ cho vay khách hàng trước dự phòng"],
    "provision": ["dự phòng rủi ro cho vay khách hàng"],
    "deposits": ["tiền gửi của khách hàng", "tiền gửi khách hàng"], "casa": ["tiền gửi không kỳ hạn"],
    "interest_income": ["thu nhập lãi và các khoản thu nhập tương tự"],
    "interest_expense": ["chi phí lãi và các chi phí tương tự"], "nii": ["thu nhập lãi thuần"],
    "toi": ["tổng thu nhập hoạt động"], "opex": ["chi phí hoạt động", "tổng chi phí hoạt động"],
    "provision_expense": ["chi phí dự phòng rủi ro tín dụng"],
    "ppop": ["lợi nhuận thuần từ hoạt động kinh doanh trước chi phí dự phòng rủi ro tín dụng"],
    "pbt": ["tổng lợi nhuận trước thuế", "lợi nhuận trước thuế"], "pat": ["lợi nhuận sau thuế"],
    "parent_pat": ["lợi nhuận sau thuế của cổ đông ngân hàng mẹ"],
    "debt_1": ["nợ đủ tiêu chuẩn"], "debt_2": ["nợ cần chú ý"], "debt_3": ["nợ dưới tiêu chuẩn"],
    "debt_4": ["nợ nghi ngờ"], "debt_5": ["nợ có khả năng mất vốn"], "npl": ["tổng nợ xấu"],
    "earning_assets": ["tổng tài sản sinh lãi"], "average_earning_assets": ["tài sản sinh lãi bình quân"],
    "regulatory_capital": ["vốn tự có tính tỷ lệ an toàn vốn"], "rwa": ["tổng tài sản có rủi ro"],
}


def fold(text):
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join(text.split()).strip()


LABELS = {fold(label): field for field, labels in NAMES.items() for label in labels}
SCALE = {"VND": Decimal("0.000001"), "thousand_VND": Decimal("0.001"), "million_VND": Decimal(1), "billion_VND": Decimal(1000)}
KEY = ("symbol", "period_end", "period_basis", "statement_scope", "field")
COLUMNS = (*KEY, "value", "unit", "original_value", "original_unit", "column_label", "document_id",
           "version", "source_url", "original_sha256", "extraction_sha256", "page", "table", "row",
           "column", "method", "published_at", "validation_status", "rights_evidence")


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def normalize_number(value, locale):
    value = value.strip().replace("\u00a0", " ")
    if not value or value in {"-", "—", "–"}:
        return None
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1].strip()
    group, decimal = (".", ",") if locale == "vi-VN" else (",", ".")
    if locale not in {"vi-VN", "en-US"} or not re.fullmatch(
        rf"-?(?:\d{{1,3}}(?:{re.escape(group)}\d{{3}})+|\d+)(?:{re.escape(decimal)}\d+)?", value
    ):
        raise ValueError("AMBIGUOUS_NUMERIC_FORMAT")
    return Decimal(value.replace(group, "").replace(decimal, "."))


def tables(path, suffix):
    if suffix == ".pdf":
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for page, obj in enumerate(pdf.pages, 1):
                for n, table in enumerate(obj.extract_tables(), 1):
                    yield page, n, table
    elif suffix == ".json":
        nodes = json.loads(path.read_bytes())
        stack = [nodes]
        indices = defaultdict(int)
        while stack:
            obj = stack.pop()
            if isinstance(obj, list):
                stack.extend(reversed(obj))
            elif isinstance(obj, dict):
                page = obj.get("page_idx")
                html = obj.get("table_body") or obj.get("html")
                if type(page) is int and page >= 0 and isinstance(html, str):
                    parser = TableRows()
                    parser.feed(html)
                    grouped = defaultdict(list)
                    for table_no, _, row in parser.rows:
                        grouped[table_no].append(row)
                    for matrix in grouped.values():
                        indices[page] += 1
                        yield page + 1, indices[page], matrix
                else:
                    stack.extend(reversed([x for x in obj.values() if isinstance(x, (list, dict))]))


def extract(matrix, receipt, reference, page, table):
    """Numeric coordinates come from source column headers and receipt-bound table metadata."""
    facts, issues = [], []
    header = fold(receipt["column_label"])
    index = None
    for n, raw in enumerate(matrix, 1):
        cells = [str(x or "").strip() for x in raw]
        matches = [i for i, value in enumerate(cells) if fold(value) == header]
        if matches:
            index = matches[0] if len(matches) == 1 else None
            continue
        if index is None or index >= len(cells):
            continue
        fields = {LABELS[fold(value)] for value in cells[:index] if fold(value) in LABELS}
        if len(fields) != 1:
            continue
        field = fields.pop()
        key = dict(symbol=receipt["bank"], period_end=receipt["period_end"], period_basis=receipt["period_basis"],
                   statement_scope=receipt["statement_scope"], field=field)
        locator = dict(page=page, table=table, row=n, column=index+1)
        try:
            value = normalize_number(cells[index], receipt["numeric_locale"])
        except ValueError as exc:
            issues.append({**key, **locator, "rule": str(exc)})
            continue
        if value is None:
            continue
        facts.append({**key, **reference, **locator, "value": str(value * SCALE[receipt["original_unit"]]),
                      "unit": "million_VND", "original_value": cells[index], "original_unit": receipt["original_unit"],
                      "column_label": receipt["column_label"], "published_at": receipt.get("published_at"),
                      "validation_status": "VALIDATED_LOCAL", "rights_evidence": receipt["rights_evidence"]})
    return facts, issues


def validate(rows):
    entries = defaultdict(list)
    for row in rows:
        entries[tuple(row[k] for k in KEY)].append(row)
    accepted, findings = [], []
    for key, candidates in entries.items():
        if len({(Decimal(x["value"]),x["original_sha256"]) for x in candidates}) != 1:
            findings.append({**dict(zip(KEY,key)), "rule": "CONFLICTING_VALUE_OR_EDITION",
                             "versions": sorted({r["original_sha256"] for r in candidates})})
        else:
            accepted.append(candidates[0])
    balance = defaultdict(dict)
    for r in accepted:
        balance[tuple(r[k] for k in KEY[:-1])][r["field"]] = Decimal(r["value"])
    bad = set()
    for key, fields in balance.items():
        if all(f in fields for f in ("assets","liabilities","equity")):
            if fields["assets"] != fields["equity"] + fields["liabilities"]:
                findings.append({**dict(zip(KEY[:-1],key)),"rule":"BALANCE_SHEET_IDENTITY"})
                bad.add(key)
    return [r for r in accepted if tuple(r[k] for k in KEY[:-1]) not in bad or r["field"] not in {"assets","equity","liabilities"}], findings


def sync(data_dir):
    data = Path(data_dir).resolve()
    state = data / "raw/pipeline/statement_tables"
    with writer_lock(state / "writer.lock"):
        docs, issues, files = _inputs([data])
        receipt_path = data / "raw/financials/drive_receipts.json"
        receipts = json.loads(receipt_path.read_bytes()) if receipt_path.is_file() else {}
        prior = state / "current.json"
        old = json.loads(prior.read_bytes()) if prior.is_file() else {}
        inputs = digest(json.dumps([VERSION,docs,issues,receipts],sort_keys=True,ensure_ascii=False).encode())
        if old.get("inputs") == inputs and all(
            (state / "objects" / h).is_file() and digest((state / "objects" / h).read_bytes()) == h
            for h in old.get("objects", {}).values()
        ):
            return {**old["summary"], "status": "NO_CHANGE" if old["summary"]["observations"] else "BLOCKED", "reparsed": 0}
        by_sha = {h:p for p,h in files.items()}
        pdfs = {(d["original_sha256"], d["bank"], d["year"], d["origin"]) for d in docs.values()
                if d["source"] == "google_drive" and any(a["path"].lower().endswith(".pdf") for a in d["assets"])}
        facts, catalog = [], []
        parsed = 0
        for doc in docs.values():
            doc_id = doc["document_id"]
            rec = receipts.get(doc_id, {})
            catalog.append({k:doc.get(k) for k in ("document_id","bank","year","delivery_version","source","origin","original_sha256","rights")})
            if not _valid_receipt(rec, doc):
                issues.append({"document_id":doc_id,"rule":"AWAITING_SCOPE_PERIOD_UNIT_OR_INDEPENDENT_LINEAGE"})
                continue
            for asset in doc["assets"]:
                suffix = Path(asset["path"]).suffix.lower()
                original = rec.get("original_pdf_sha256") or (asset["sha256"] if suffix == ".pdf" else None)
                if suffix not in {".pdf",".json"} or (original, doc["bank"], doc["year"], doc["origin"]) not in pdfs or (suffix == ".pdf" and original != asset["sha256"]):
                    continue
                ref = dict(document_id=doc_id, version=doc["delivery_version"], source_url=rec["original_source_url"],
                           original_sha256=original, extraction_sha256=asset["sha256"],
                           method="native_pdf_table" if suffix == ".pdf" else "mineru_html_table")
                sig = digest(json.dumps([VERSION,ref,rec],sort_keys=True).encode())
                cache = state / "parsed" / (sig + ".json")
                if cache.is_file():
                    parsed_facts, warnings = json.loads(cache.read_bytes())
                else:
                    parsed_facts, warnings = [], []
                    try:
                        for page, n, matrix in tables(by_sha[asset["sha256"]], suffix):
                            # A document may contain different units, years, or mixed YTD/quarter tables.
                            if [page,n] not in rec["table_selection"]:
                                continue
                            values, problems = extract(matrix, rec, ref, page, n)
                            parsed_facts.extend(values)
                            warnings.extend(problems)
                    except (ImportError, ValueError, OSError) as exc:
                        issues.append({"document_id": doc_id,"rule":"TABLE_READ_FAILED","error_type":type(exc).__name__})
                        continue
                    write_json(cache,[parsed_facts,warnings])
                    parsed += 1
                facts.extend(parsed_facts)
                issues.extend(warnings)
        clean, findings = validate(facts)
        issues.extend(findings)
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf,COLUMNS,lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(clean,key=lambda r:tuple(r[k] for k in KEY)))
        ratios = calculate(clean)
        benchmarks = aggregate_benchmarks(ratios, local_research=True)
        objects = {}
        for label,payload in (("ratios.json",json.dumps(ratios,sort_keys=True).encode()), ("benchmarks.json",json.dumps(benchmarks,sort_keys=True).encode()), ("financial_observations.csv",buf.getvalue().encode()),("findings.json",json.dumps(issues,ensure_ascii=False,sort_keys=True).encode()),("document_catalog.json",json.dumps(catalog,ensure_ascii=False,sort_keys=True).encode())):
            h = digest(payload)
            target = state / "objects" / h
            if not target.exists() or digest(target.read_bytes()) != h:
                atomic_write(target,payload)
            objects[label] = h
        summary = {"status":"UPDATED" if clean else "BLOCKED", "documents":len(catalog),"observations":len(clean),"ratios":len(ratios),"benchmarks":len(benchmarks),
                   "findings":len(issues),"reparsed":parsed,"requests":0, "layer":"PRIVATE_RESEARCH"}
        if not clean:
            summary["reason"] = "No statements with eligible table cells and original evidence."
        write_json(prior, {"inputs":inputs,"schema_version":VERSION,"objects":objects,"summary":summary})
        return summary


def _valid_receipt(rec, doc):
    if not (doc.get("source") == "google_drive" and rec.get("lineage") == "independent_issuer"
            and rec.get("allow_local_processing") is True and rec.get("sha256") == doc.get("original_sha256")
            and rec.get("statement_scope") in {"standalone","consolidated"}
            and rec.get("period_basis") in {"balance","FY","Q","YTD"} and rec.get("numeric_locale") in {"vi-VN","en-US"}
            and rec.get("original_unit") in SCALE and isinstance(rec.get("unit_reference"), str) and rec["unit_reference"].strip()
            and isinstance(rec.get("column_label"), str) and rec["column_label"].strip()
            and rec.get("table_selection") and isinstance(rec["table_selection"], list)):
        return False
    try:
        end = date.fromisoformat(rec["period_end"])
        return str(end.year) == str(doc["year"]) and (not rec.get("published_at") or date.fromisoformat(rec["published_at"]) >= end)
    except (KeyError, ValueError, TypeError):
        return False
