import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

// Resolve the editor runtime from its own workspace, or from a regular Node installation.
const lookup = process.env.BIZMATH_ARTIFACT_DIR
  ? pathToFileURL(path.join(process.env.BIZMATH_ARTIFACT_DIR, "driver.mjs"))
  : import.meta.url;
const require = createRequire(lookup);
const { Workbook, SpreadsheetFile, FileBlob } = await import(pathToFileURL(require.resolve("@oai/artifact-tool")));
const [, , source, output] = process.argv;
const schema = JSON.parse(await fs.readFile(source, "utf8"));
const wb = Workbook.create();
const sheet = wb.worksheets.add("Fields");
sheet.showGridLines = false;
const foreign = new Map(schema.foreign_keys.map(r => [r.child + "." + r.child_field, r.parent + "." + r.parent_field]));
const labels = ["Relation", "Kind", "Field", "PostgreSQL type", "Nullable", "Key", "Definition"];
const rows = schema.columns.map(c => [
  c.relation, c.kind, c.field, c.data_type, c.nullable ? "Yes" : "No",
  [c.primary_key ? "PK" : "", foreign.get(c.relation + "." + c.field)].filter(Boolean).join(", "),
  c.description
]);
const last = 9 + rows.length;
sheet.getRange("B2").values = [["BIZMATH PostgreSQL data dictionary"]];
sheet.getRange("B3").values = [["Fields"]];
sheet.getRange("B5:C7").values = [
  ["Schema version", schema.metadata.schema_version],
  ["Release", schema.metadata.release_id],
  ["Generated", "UTC "+schema.metadata.timestamp.replace("T"," ").slice(0,19)]
];
sheet.getRange("B9:H9").values = [labels];
sheet.getRange("B10:H"+last).values = rows;
sheet.getRange("A1:H"+last).format.font = { name:"Helvetica Neue",size:10,color:"#203746" };
sheet.getRange("A1:H"+last).format.verticalAlignment = "center";
sheet.getRange("B2:H2").format.font = { name:"Helvetica Neue",size:14,bold:true,color:"#233B50" };
sheet.getRange("B2:H2").format.borders = {bottom:{style:"thin",color:"#9BB3BF"}};
sheet.getRange("B2:H2").format.rowHeight = 23;
sheet.getRange("B9:H9").format.fill = "#F2F2F2";
sheet.getRange("B9:H9").format.font = {name:"Helvetica Neue",size:10,bold:true,color:"#233B50"};
sheet.getRange("B9:H9").format.horizontalAlignment = "center";
sheet.getRange("B9:H"+last).format.rowHeight = 14;
sheet.getRange("A:A").format.columnWidth = 2.83203125;
for (const [col,width] of Object.entries({B:25,C:12,D:25,E:27,F:12,G:26,H:98})) {
  sheet.getRange(col+":"+col).format.columnWidth = width;
}
sheet.getRange("A9").values = [["x"]];
sheet.getRange("A9").format.font = {name:"Helvetica Neue",size:10,color:"#ACBCC4"};
sheet.freezePanes.freezeRows(9);
wb.recalculate();
const preview = await wb.render({sheetName:"Fields",range:"A1:H15",scale:1,format:"png"});
if (process.env.BIZMATH_DICTIONARY_PREVIEW) {
  await fs.writeFile(process.env.BIZMATH_DICTIONARY_PREVIEW, new Uint8Array(await preview.arrayBuffer()));
}
const workbook = await SpreadsheetFile.exportXlsx(wb);
await workbook.save(output);
const check = await SpreadsheetFile.importXlsx(await FileBlob.load(output));
const restored = check.worksheets.getItem("Fields").getRange("B10:H"+last).values;
if (JSON.stringify(restored.map(row=>row.map(v=>v??""))) !== JSON.stringify(rows)) {
  throw Error("Saved workbook differs from the PostgreSQL catalog");
}
console.log(rows.length+" catalog fields verified after Excel export.");
