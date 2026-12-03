// Compatibility entry point for existing operator commands.
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import path from "node:path";
const directory = path.resolve(process.argv[2] || "data/metadata");
execFileSync(process.env.PYTHON || "python",
  ["-m", "src.data_collection.inventory_workbook", directory],
  {cwd: fileURLToPath(new URL("../../", import.meta.url)), stdio: "inherit"});
