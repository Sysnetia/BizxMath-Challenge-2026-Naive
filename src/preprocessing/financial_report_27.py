"""Normalize, validate, and connect data/processed/financial_report_27.csv into BIZMATH.

Cross-validates the 27-bank annual financial statement CSV (2015-2025, 19 columns)
against the audited reference in banking_valuation/data/financials_clean.csv,
repairs known 1e6 unit-scale anomalies (million VND vs trillion VND) and audited gaps,
preserves Substandard/Doubtful/Loss loan breakdowns (No nhom 3-5), computes annual
financial ratios, and writes an audit trail.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "data/processed/financial_report_27.csv"
CLEAN_REFERENCE = ROOT / "banking_valuation/data/financials_clean.csv"
RATIOS_REFERENCE = ROOT / "banking_valuation/data/annual_ratios.csv"
NORMALIZED_CSV = ROOT / "data/processed/financial_report_27_normalized.csv"
AUDIT_JSON = ROOT / "data/metadata/financial_report_27_audit.json"
CORPORATE_DB = ROOT / "data/raw/platform/corporate_financials.sqlite3"

COLUMN_MAP = {
    "Mã": "symbol",
    "Năm": "fiscal_year",
    "Tổng tài sản": "assets",
    "Tiền gửi khách hàng": "deposits",
    "Cho vay khách hàng gộp": "loans",
    "Tổng vốn chủ sở hữu": "equity",
    "Thu nhập lãi thuần": "nii",
    "Chi phí hoạt động": "opex",
    "Lợi nhuận sau thuế": "pat",
    "Tổng thu nhập hoạt động": "toi",
    "LN trước dự phòng tín dụng": "ppop",
    "Lợi nhuận trước thuế": "pbt",
    "Lãi thuần dịch vụ": "fees",
    "Dự phòng cho vay khách hàng": "provision",
    "Tiền gửi không kỳ hạn": "casa",
    "Nợ nhóm 3": "debt_3",
    "Nợ nhóm 4": "debt_4",
    "Nợ nhóm 5": "debt_5",
    "Tổng nợ xấu khách hàng (nhóm 3–5)": "npl",
}

FIELD_LABELS_VI = {v: k for k, v in COLUMN_MAP.items()}
METRIC_FIELDS = [
    "assets", "deposits", "loans", "equity", "nii", "opex", "pat",
    "toi", "ppop", "pbt", "fees", "provision", "casa",
    "debt_3", "debt_4", "debt_5", "npl",
]
CORE_14 = [
    "assets", "deposits", "loans", "equity", "nii", "opex", "pat",
    "toi", "ppop", "pbt", "fees", "provision", "casa", "npl",
]
TRILLION_TO_MILLION_THRESHOLD = 1e5


def _parse_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    val = float(text)
    return val if math.isfinite(val) else None


def _fmt_num(val: float | None) -> str:
    if val is None:
        return ""
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.6f}".rstrip("0").rstrip(".")


@dataclass
class FinancialReport27Dataset:
    source_path: Path
    source_sha256: str
    rows: list[dict]
    ratios: list[dict]
    repairs: list[dict]
    summary: dict


def load_financial_report_27(
    source_path: Path = DEFAULT_SOURCE,
    clean_ref_path: Path = CLEAN_REFERENCE,
    ratios_ref_path: Path = RATIOS_REFERENCE,
) -> FinancialReport27Dataset:
    source_path = Path(source_path)
    payload = source_path.read_bytes()
    source_sha256 = hashlib.sha256(payload).hexdigest()

    with source_path.open("r", encoding="utf-8-sig", newline="") as f:
        raw_rows = list(csv.DictReader(f))

    clean_ref: dict[tuple[str, int], dict] = {}
    if clean_ref_path.is_file():
        with clean_ref_path.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                clean_ref[(r["symbol"].strip(), int(r["fiscal_year"]))] = r

    ratios_ref: dict[tuple[str, int], dict] = {}
    if ratios_ref_path.is_file():
        with ratios_ref_path.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                ratios_ref[(r["symbol"].strip(), int(r["fiscal_year"]))] = r

    # Precompute bank medians per field to detect 1e6 scale anomalies even without ref file
    by_bank_vals: dict[tuple[str, str], list[float]] = {}
    parsed_raw: list[dict] = []
    for raw in raw_rows:
        symbol = raw["Mã"].strip().upper()
        year = int(raw["Năm"].strip())
        rec = {"symbol": symbol, "fiscal_year": year}
        for vi_col, code in COLUMN_MAP.items():
            if code in ("symbol", "fiscal_year"):
                continue
            val = _parse_float(raw.get(vi_col))
            rec[code] = val
            if val is not None and abs(val) > 5000:
                by_bank_vals.setdefault((symbol, code), []).append(abs(val))
        parsed_raw.append(rec)

    bank_medians: dict[tuple[str, str], float] = {}
    for key, vals in by_bank_vals.items():
        s = sorted(vals)
        bank_medians[key] = s[len(s) // 2]

    repairs: list[dict] = []
    normalized_rows: list[dict] = []

    for rec in parsed_raw:
        symbol = rec["symbol"]
        year = rec["fiscal_year"]
        ref = clean_ref.get((symbol, year), {})
        row_out = {
            "symbol": symbol,
            "fiscal_year": year,
            "unit": "million_VND",
            "data_status": "HISTORICAL",
            "repaired_fields": [],
        }

        # Check if row had trillion-VND unit scale on npl so debt_3..debt_5 get consistent scaling
        npl_raw = rec.get("npl")
        npl_ref = _parse_float(ref.get("npl")) if ref else None
        npl_scaled_1e6 = False
        if npl_raw is not None and npl_ref is not None and npl_raw > 0:
            if abs(npl_raw * 1e6 - npl_ref) / max(npl_ref, 1.0) < 0.05:
                npl_scaled_1e6 = True

        for code in METRIC_FIELDS:
            raw_val = rec.get(code)
            fixed_val = raw_val
            ref_val = _parse_float(ref.get(code)) if code in CORE_14 and ref else None

            if code in CORE_14 and ref_val is not None:
                if raw_val is None:
                    fixed_val = ref_val
                    repairs.append({
                        "symbol": symbol,
                        "fiscal_year": year,
                        "field": code,
                        "field_vi": FIELD_LABELS_VI[code],
                        "raw_value": None,
                        "fixed_value": fixed_val,
                        "rule": "filled_from_audited_financials_clean",
                    })
                    row_out["repaired_fields"].append(code)
                elif abs(raw_val - ref_val) > max(1.0, abs(ref_val) * 1e-4):
                    ratio = abs(ref_val / raw_val) if raw_val not in (None, 0) else 0
                    rule = (
                        "unit_scale_trillion_to_million_1e6"
                        if 5e5 <= ratio <= 2e6
                        else "corrected_per_audited_workbook"
                    )
                    fixed_val = ref_val
                    repairs.append({
                        "symbol": symbol,
                        "fiscal_year": year,
                        "field": code,
                        "field_vi": FIELD_LABELS_VI[code],
                        "raw_value": raw_val,
                        "fixed_value": fixed_val,
                        "rule": rule,
                    })
                    row_out["repaired_fields"].append(code)
            elif code in ("debt_3", "debt_4", "debt_5") and raw_val is not None:
                med = bank_medians.get((symbol, code))
                if npl_scaled_1e6 or (med and med > TRILLION_TO_MILLION_THRESHOLD and 0 < abs(raw_val) < 1000):
                    fixed_val = round(raw_val * 1e6, 6)
                    repairs.append({
                        "symbol": symbol,
                        "fiscal_year": year,
                        "field": code,
                        "field_vi": FIELD_LABELS_VI[code],
                        "raw_value": raw_val,
                        "fixed_value": fixed_val,
                        "rule": "unit_scale_trillion_to_million_1e6",
                    })
                    row_out["repaired_fields"].append(code)

            row_out[code] = fixed_val

        normalized_rows.append(row_out)

    # Index normalized rows by (symbol, year) to compute annual ratios
    by_key = {(r["symbol"], r["fiscal_year"]): r for r in normalized_rows}
    ratios_out: list[dict] = []
    for r in normalized_rows:
        sym, yr = r["symbol"], r["fiscal_year"]
        prev = by_key.get((sym, yr - 1))
        r_ref = ratios_ref.get((sym, yr), {})

        def div_pct(num: float | None, den: float | None) -> float | None:
            if num is None or den is None or den <= 0:
                return None
            return 100.0 * num / den

        def avg2(curr: float | None, old: float | None) -> float | None:
            if curr is None or old is None:
                return None
            return (curr + old) / 2.0

        def yoy(curr: float | None, old: float | None) -> float | None:
            if curr is None or old is None or old <= 0:
                return None
            return 100.0 * (curr - old) / old

        roe = div_pct(r["pat"], avg2(r["equity"], prev["equity"] if prev else None))
        roa = div_pct(r["pat"], avg2(r["assets"], prev["assets"] if prev else None))
        npl_pct = div_pct(abs(r["npl"]) if r["npl"] is not None else None, r["loans"])
        casa_pct = div_pct(abs(r["casa"]) if r["casa"] is not None else None, r["deposits"])
        cir_pct = div_pct(abs(r["opex"]) if r["opex"] is not None else None, r["toi"])
        npl_cov = div_pct(abs(r["provision"]) if r["provision"] is not None else None, r["npl"])
        ldr = div_pct(r["loans"], r["deposits"])
        asset_g = yoy(r["assets"], prev["assets"] if prev else None)
        loan_g = yoy(r["loans"], prev["loans"] if prev else None)
        dep_g = yoy(r["deposits"], prev["deposits"] if prev else None)
        pat_g = yoy(r["pat"], prev["pat"] if prev else None)

        ratios_out.append({
            "symbol": sym,
            "fiscal_year": yr,
            "roe_pct": roe,
            "roa_pct": roa,
            "npl_pct": npl_pct,
            "casa_pct": casa_pct,
            "cir_pct": cir_pct,
            "npl_coverage_pct": npl_cov,
            "ldr_pct": ldr,
            "asset_growth_pct": asset_g,
            "loan_growth_pct": loan_g,
            "deposit_growth_pct": dep_g,
            "pat_growth_pct": pat_g,
            "nim_reported_pct": _parse_float(r_ref.get("nim_reported_pct")) if r_ref else None,
            "nim_reported_source": (r_ref.get("nim_reported_source") or None) if r_ref else None,
            "data_status": "HISTORICAL",
        })

    present_metrics = [
        code for vi_col, code in COLUMN_MAP.items()
        if code not in ("symbol", "fiscal_year") and raw_rows and vi_col in raw_rows[0]
    ]
    scale_repairs = sum(1 for x in repairs if x["rule"] == "unit_scale_trillion_to_million_1e6")
    filled_repairs = sum(1 for x in repairs if x["rule"] == "filled_from_audited_financials_clean")
    workbook_repairs = sum(1 for x in repairs if x["rule"] == "corrected_per_audited_workbook")

    summary = {
        "source_file": str(source_path.relative_to(ROOT)).replace("\\", "/") if source_path.is_relative_to(ROOT) else str(source_path),
        "source_sha256": source_sha256,
        "row_count": len(normalized_rows),
        "bank_count": len({r["symbol"] for r in normalized_rows}),
        "year_min": min(r["fiscal_year"] for r in normalized_rows),
        "year_max": max(r["fiscal_year"] for r in normalized_rows),
        "metric_count": len(present_metrics),
        "metrics": present_metrics,
        "unit": "million_VND",
        "repairs_total": len(repairs),
        "repairs_unit_scale_1e6": scale_repairs,
        "repairs_filled_audited": filled_repairs,
        "repairs_workbook_adjusted": workbook_repairs,
    }
    return FinancialReport27Dataset(
        source_path=source_path,
        source_sha256=source_sha256,
        rows=normalized_rows,
        ratios=ratios_out,
        repairs=repairs,
        summary=summary,
    )


def sync_corporate_sqlite(
    dataset: FinancialReport27Dataset,
    db_path: Path = CORPORATE_DB,
) -> Path:
    """Persist normalized 27-bank BCTC statements, ratios, and audit log into a dedicated SQLite DB."""
    import sqlite3

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".sqlite3.tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(str(tmp))
    try:
        conn.executescript(
            """
            CREATE TABLE financial_statements_27 (
                symbol TEXT NOT NULL,
                fiscal_year INTEGER NOT NULL,
                assets REAL,
                deposits REAL,
                loans REAL,
                equity REAL,
                nii REAL,
                opex REAL,
                pat REAL,
                toi REAL,
                ppop REAL,
                pbt REAL,
                fees REAL,
                provision REAL,
                casa REAL,
                debt_3 REAL,
                debt_4 REAL,
                debt_5 REAL,
                npl REAL,
                unit TEXT NOT NULL,
                data_status TEXT NOT NULL,
                repaired_fields_json TEXT NOT NULL,
                PRIMARY KEY (symbol, fiscal_year)
            );
            CREATE TABLE financial_ratios_27 (
                symbol TEXT NOT NULL,
                fiscal_year INTEGER NOT NULL,
                roe_pct REAL,
                roa_pct REAL,
                npl_pct REAL,
                casa_pct REAL,
                cir_pct REAL,
                npl_coverage_pct REAL,
                ldr_pct REAL,
                asset_growth_pct REAL,
                loan_growth_pct REAL,
                deposit_growth_pct REAL,
                pat_growth_pct REAL,
                nim_reported_pct REAL,
                nim_reported_source TEXT,
                data_status TEXT NOT NULL,
                PRIMARY KEY (symbol, fiscal_year)
            );
            CREATE TABLE financial_audit_27 (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                source_file TEXT NOT NULL,
                source_sha256 TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                repairs_json TEXT NOT NULL
            );
            """
        )
        conn.executemany(
            """
            INSERT INTO financial_statements_27 (
                symbol, fiscal_year, assets, deposits, loans, equity, nii, opex, pat,
                toi, ppop, pbt, fees, provision, casa, debt_3, debt_4, debt_5, npl,
                unit, data_status, repaired_fields_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["symbol"], r["fiscal_year"], r["assets"], r["deposits"], r["loans"],
                    r["equity"], r["nii"], r["opex"], r["pat"], r["toi"], r["ppop"],
                    r["pbt"], r["fees"], r["provision"], r["casa"], r["debt_3"],
                    r["debt_4"], r["debt_5"], r["npl"], r["unit"], r["data_status"],
                    json.dumps(r["repaired_fields"], ensure_ascii=False),
                )
                for r in dataset.rows
            ],
        )
        conn.executemany(
            """
            INSERT INTO financial_ratios_27 (
                symbol, fiscal_year, roe_pct, roa_pct, npl_pct, casa_pct, cir_pct,
                npl_coverage_pct, ldr_pct, asset_growth_pct, loan_growth_pct,
                deposit_growth_pct, pat_growth_pct, nim_reported_pct,
                nim_reported_source, data_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["symbol"], r["fiscal_year"], r["roe_pct"], r["roa_pct"], r["npl_pct"],
                    r["casa_pct"], r["cir_pct"], r["npl_coverage_pct"], r["ldr_pct"],
                    r["asset_growth_pct"], r["loan_growth_pct"], r["deposit_growth_pct"],
                    r["pat_growth_pct"], r["nim_reported_pct"], r["nim_reported_source"],
                    r["data_status"],
                )
                for r in dataset.ratios
            ],
        )
        conn.execute(
            "INSERT INTO financial_audit_27 (id, source_file, source_sha256, summary_json, repairs_json) VALUES (1, ?, ?, ?, ?)",
            (
                dataset.summary["source_file"],
                dataset.source_sha256,
                json.dumps(dataset.summary, ensure_ascii=False),
                json.dumps(dataset.repairs, ensure_ascii=False),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    tmp.replace(db_path)
    return db_path


def write_normalized_outputs(dataset: FinancialReport27Dataset) -> tuple[Path, Path, Path]:
    NORMALIZED_CSV.parent.mkdir(parents=True, exist_ok=True)
    AUDIT_JSON.parent.mkdir(parents=True, exist_ok=True)
    active_fields = dataset.summary.get("metrics") or METRIC_FIELDS
    fieldnames = ["symbol", "fiscal_year", *active_fields, "unit", "repaired_count"]
    with NORMALIZED_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in dataset.rows:
            out = {
                "symbol": r["symbol"],
                "fiscal_year": r["fiscal_year"],
                "unit": r["unit"],
                "repaired_count": len(r["repaired_fields"]),
            }
            for c in active_fields:
                out[c] = _fmt_num(r[c])
            w.writerow(out)
    audit_payload = {"summary": dataset.summary, "repairs": dataset.repairs}
    AUDIT_JSON.write_text(json.dumps(audit_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sqlite_path = sync_corporate_sqlite(dataset)
    return NORMALIZED_CSV, AUDIT_JSON, sqlite_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write normalized CSV, audit JSON, and corporate SQLite DB")
    args = parser.parse_args()
    ds = load_financial_report_27()
    if args.write:
        csv_path, audit_path, sqlite_path = write_normalized_outputs(ds)
        print(json.dumps({**ds.summary, "normalized_csv": str(csv_path), "audit_json": str(audit_path), "corporate_sqlite": str(sqlite_path)}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(ds.summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

