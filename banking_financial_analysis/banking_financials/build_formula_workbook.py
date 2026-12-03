"""Build the Excel formula workbook from the financial-indicator CSV outputs."""
from argparse import ArgumentParser
from pathlib import Path

import pandas as pd
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

from bank_valuation import FIN_METRICS, FIELDS

RATIOS = {
    "npl_pct": ("npl", "loans"),
    "casa_pct": ("casa", "deposits"),
    "cir_pct": ("opex", "toi"),
    "npl_coverage_pct": ("provision", "npl"),
    "ldr_pct": ("loans", "deposits"),
}
GROWTH = {
    "asset_growth_pct": "assets", "loan_growth_pct": "loans",
    "deposit_growth_pct": "deposits", "pat_growth_pct": "pat",
}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, default=Path(__file__).parent / "inputs")
    args = parser.parse_args()
    values = pd.read_csv(args.data / "financials_clean.csv")
    ratios = pd.read_csv(args.data / "annual_ratios.csv").set_index(["symbol", "fiscal_year"])
    openings = pd.read_csv(args.evidence / "opening_overrides.csv")
    override_rows = {(r.symbol, r.fiscal_year, r.field): i for i, r in enumerate(openings.itertuples(), 2)}
    row_by_key = {(r.symbol, r.fiscal_year): i for i, r in enumerate(values.itertuples(), 2)}
    columns = {name: xl_col_to_name(i) for i, name in enumerate(values.columns)}

    path = args.data / "Chi_so_tai_chinh_27_ngan_hang_2015_2025.xlsx"
    with xlsxwriter.Workbook(path, {"strings_to_urls": False, "strings_to_formulas": False}) as wb:
        header = wb.add_format({"bold": True, "font_color": "white", "bg_color": "#14505A"})
        number = wb.add_format({"num_format": "0.0000"})
        sheet = wb.add_worksheet("Chỉ số tài chính")
        source = wb.add_worksheet("BCTC đã hiệu chỉnh")
        overrides = wb.add_worksheet("Số đầu kỳ thay thế")
        for page, frame, labels in [
            (source, values, list(FIELDS)), (overrides, openings, list(openings.columns))
        ]:
            page.write_row(0, 0, labels, header)
            page.set_column(0, len(labels) - 1, 21)
            page.freeze_panes(1, 2)
            page.autofilter(0, 0, len(frame), len(labels) - 1)
            for index, row in enumerate(frame.itertuples(index=False, name=None), 1):
                page.write_row(index, 0, [None if pd.isna(v) else v for v in row])

        headers = ["symbol", "fiscal_year", *FIN_METRICS, "nim_reported_source"]
        sheet.write_row(0, 0, headers, header)
        sheet.set_column(0, 1, 12)
        sheet.set_column(2, len(headers) - 2, 21)
        sheet.set_column(len(headers) - 1, len(headers) - 1, 45)
        sheet.freeze_panes(1, 2)
        sheet.autofilter(0, 0, len(values), len(headers) - 1)
        for item in values.itertuples(index=False):
            symbol, year = item.symbol, item.fiscal_year
            row = row_by_key[symbol, year]
            prior = row_by_key.get((symbol, year - 1))
            result = ratios.loc[symbol, year]
            sheet.write_row(row - 1, 0, [symbol, year])

            def reference(field, previous=False):
                offset = override_rows.get((symbol, year, field))
                if previous and offset is not None:
                    return f"'Số đầu kỳ thay thế'!D{offset}"
                position = prior if previous else row
                return f"'BCTC đã hiệu chỉnh'!{columns[field]}{position}" if position else '""'

            formulas = {}
            for metric, field in (("roe_pct", "equity"), ("roa_pct", "assets")):
                pat, start, end = reference("pat"), reference(field, True), reference(field)
                den = f"(({start}+{end})/2)"
                formulas[metric] = f'=IF(COUNT({pat},{start},{end})<3,"",IF({den}>0,100*{pat}/{den},""))'
            for metric, (num, den) in RATIOS.items():
                left, right = reference(num), reference(den)
                formulas[metric] = f'=IF(COUNT({left},{right})<2,"",IF({right}>0,100*ABS({left})/{right},""))'
            for metric, field in GROWTH.items():
                left, right = reference(field), reference(field, True)
                formulas[metric] = f'=IF(COUNT({left},{right})<2,"",IF({right}>0,100*({left}/{right}-1),""))'
            for col, metric in enumerate(headers[2:], 2):
                value = result[metric]
                if metric in formulas:
                    cache = "" if pd.isna(value) else float(value)
                    sheet.write_formula(row - 1, col, formulas[metric], number, cache)
                elif pd.notna(value):
                    sheet.write(row - 1, col, value, number if metric.endswith("_pct") else None)


if __name__ == "__main__":
    main()
