"""Rebuild annual financial indicators from the original or corrected Excel workbook."""
from argparse import ArgumentParser
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from bank_valuation import BANKS, FIELDS, annual_ratios, make_financials, read_evidence, require_unique, save_csv


def calculate_from_corrected(workbook, evidence):
    values = pd.read_excel(workbook, sheet_name="BCTC").rename(columns=FIELDS)
    values = values[list(FIELDS.values())]
    keys = ["symbol", "fiscal_year"]
    require_unique(values, keys, "BCTC")
    if set(values.symbol) != set(BANKS):
        raise ValueError("Workbook must contain the 27 banks in the project")
    openings = read_evidence(evidence, "opening_overrides.csv", keys + ["field"])
    reported = read_evidence(evidence, "reported_nim.csv", keys)
    ratios = annual_ratios(values, openings).merge(reported, on=keys, how="left", validate="1:1")
    return values, ratios.merge(values[keys + ["assets"]], on=keys, validate="1:1")


def save_corrected_workbook(original_path, destination, evidence):
    if original_path.resolve() == destination.resolve():
        raise ValueError("Output workbook must have a different path")
    workbook = load_workbook(original_path)
    sheet = workbook["BCTC"]
    headers = {FIELDS[cell.value]: cell.column for cell in sheet[1] if cell.value in FIELDS}
    rows = {(sheet.cell(row, headers["symbol"]).value, sheet.cell(row, headers["fiscal_year"]).value): row
            for row in range(2, sheet.max_row + 1)}
    changes = read_evidence(evidence, "corrections.csv", ["symbol", "fiscal_year", "field"])
    audit = workbook.create_sheet("Nhật ký hiệu chỉnh")
    audit.append(["Ô BCTC", *changes.columns])
    for change in changes.itertuples(index=False):
        cell = sheet.cell(rows[change.symbol, change.fiscal_year], headers[change.field])
        cell.value = None if pd.isna(change.new_value) else change.new_value
        audit.append([cell.coordinate, *[None if pd.isna(v) else v for v in change]])
    audit.freeze_panes = "B2"
    audit.auto_filter.ref = audit.dimensions
    for col, width in {"A": 13, "B": 12, "C": 12, "D": 18, "E": 18, "F": 18,
                       "G": 17, "H": 70, "I": 65, "J": 30}.items():
        audit.column_dimensions[col].width = width
    workbook.save(destination)


def main():
    parser = ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--original-workbook", type=Path)
    source.add_argument("--corrected-workbook", type=Path)
    parser.add_argument("--evidence", type=Path, default=Path(__file__).parent / "inputs")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.original_workbook:
        values, ratios, impact = make_financials(args.original_workbook, args.evidence)
        save_corrected_workbook(args.original_workbook, args.out / "BCTC_27_ngan_hang_da_hieu_chinh.xlsx", args.evidence)
        save_csv(impact, args.out / "correction_impact.csv")
    else:
        values, ratios = calculate_from_corrected(args.corrected_workbook, args.evidence)
    save_csv(values, args.out / "financials_clean.csv")
    save_csv(ratios, args.out / "annual_ratios.csv")
    print(f"{len(ratios)} rows, {ratios.symbol.nunique()} banks, FY{ratios.fiscal_year.min()}–{ratios.fiscal_year.max()}")


if __name__ == "__main__":
    main()
