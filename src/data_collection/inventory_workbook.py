"""Export the canonical indicator CSV to a filterable Excel review copy."""
import argparse
import csv
import os
import tempfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo


NUMERIC = {"Baseline rows", "Observation Count", "Design score /100", "Expected Observations",
           "Actual Observations", "Historical Coverage (%)", "Number of Revisions",
           "Number of Conflicts", "Withdrawn Keys", "Storage Size (unique source bytes)"}


def export(source, target):
    book = Workbook()
    sheet = book.active
    sheet.title = "Indicator inventory"
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        sheet.append(header)
        for row in reader:
            if len(row) != len(header):
                raise ValueError("Inventory row width differs from the header")
            sheet.append([float(value) if name in NUMERIC and value else value or None
                          for name, value in zip(header, row)])
            for cell in sheet[sheet.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"  # Registry text is never executable spreadsheet input.
    table = Table(displayName="IndicatorInventory", ref=sheet.dimensions)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sheet.add_table(table)
    sheet.freeze_panes = "A2"
    sheet.row_dimensions[1].height = 32
    widths = {1: 44, 2: 65, 6: 43, 7: 43}
    for col in range(1, len(header) + 1):
        sheet.column_dimensions[get_column_letter(col)].width = widths.get(col, 22)
    try:
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            output = Path(temp) / target.name
            book.save(output)
            os.replace(output, target)
    finally:
        book.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("data/metadata"))
    directory = parser.parse_args().directory
    export(directory / "indicator_inventory.csv", directory / "indicator_inventory.xlsx")
