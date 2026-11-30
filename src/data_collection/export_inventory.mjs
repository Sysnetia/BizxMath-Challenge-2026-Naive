// Optional Excel review copy of the canonical Python-generated CSV.
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { execFileSync } from "node:child_process";
import { resolve, join } from "node:path";
import { rename, unlink } from "node:fs/promises";

const require = createRequire(import.meta.url);
const { Workbook, SpreadsheetFile } = await import(pathToFileURL(require.resolve("@oai/artifact-tool")).href);
const directory = resolve(process.argv[2] || "data/metadata");
const reader = [
  "import csv,json,sys",
  "with open(sys.argv[1],encoding='utf8',newline='') as f: rows=list(csv.reader(f))",
  "for col in ('Baseline rows','Observation Count','Design score /100','Expected Observations','Actual Observations','Historical Coverage (%)','Number of Revisions','Number of Conflicts','Withdrawn Keys','Storage Size (unique source bytes)'):",
  " if col not in rows[0]: continue",
  " i=rows[0].index(col)",
  " for row in rows[1:]: row[i]=float(row[i]) if row[i] else None",
  "print(json.dumps(rows))",
].join("\n");
const values = JSON.parse(execFileSync(process.env.PYTHON || "python",
  ["-c", reader, join(directory, "indicator_inventory.csv")], { encoding: "utf8", maxBuffer: 8_000_000 }));
const book = Workbook.create();
const sheet = book.worksheets.add("Indicator inventory");
const grid = sheet.getRangeByIndexes(0, 0, values.length, values[0].length);
for (const column of ["Last Successful Fetch", "Last New Observation", "Collection Timestamp", "Latest Publication Timestamp"]) {
  const index = values[0].indexOf(column);
  if (index >= 0) sheet.getRangeByIndexes(1, index, values.length - 1, 1).setNumberFormat("@");
}
grid.values = values;
const table = sheet.tables.add(grid.address.split("!").pop(), true, "IndicatorInventory");
table.style = "TableStyleMedium2";
table.showFilterButton = true;
sheet.freezePanes.freezeRows(1);
grid.format.columnWidth = 22;
sheet.getRange("A:A").format.columnWidth = 44;
sheet.getRange("B:B").format.columnWidth = 65;
sheet.getRange("F:G").format.columnWidth = 43;
sheet.getRangeByIndexes(0, 0, 1, values[0].length).format.rowHeight = 32;
const file = join(directory, "indicator_inventory.xlsx");
const temp = file + "." + process.pid + ".tmp";
try {
  const result = await SpreadsheetFile.exportXlsx(book);
  await result.save(temp);
  await rename(temp, file);
} finally {
  await unlink(temp).catch(() => {});
  await unlink(temp + ".inspect.ndjson").catch(() => {});
}
