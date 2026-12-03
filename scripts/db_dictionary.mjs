// Compatibility entry point for existing operator commands.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";
const [source, output] = process.argv.slice(2).map(x => path.resolve(x));
execFileSync(process.env.PYTHON || "python", ["-c",
  "import json,sys; from pathlib import Path; from src.platform_data.postgres_artifacts import dictionary_workbook; dictionary_workbook(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]))",
  source, output], {cwd: fileURLToPath(new URL("../", import.meta.url)), stdio: "inherit"});
