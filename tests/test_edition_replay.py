"""Offline acceptance on real publisher editions when the maintained raw archive is available."""
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.data_collection import macro_collector as macro, replay_updates, wdi
from src.data_collection.pipeline_release import changes


DATA = Path(os.environ.get("BIZMATH_REPLAY_DATA", macro.DATA))


@unittest.skipUnless((DATA / "raw/wdi-vintages/requests.json").is_file(), "Requires archived WDI editions")
class EditionReplayAcceptance(unittest.TestCase):
    def test_reconciliation_after_interruption_reproduces_archived_editions(self):
        digest, editions = replay_updates.edition_snapshots(DATA)
        results = replay_updates.replay_editions(DATA)["transitions"]
        with (DATA / "metadata/wdi_vintages.csv").open(encoding="utf8", newline="") as stream:
            evidence = next(csv.DictReader(stream))
        url = evidence["source_url"]
        raw = DATA / "raw/wdi-vintages"
        index = json.loads((raw / "requests.json").read_bytes())
        receipt = next(v for v in [index[url], *index[url].get("history", [])] if v["sha256"] == digest)
        payload = (raw / "objects" / digest).read_bytes()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), digest)

        class OfflineArchive:
            index = {url: receipt}

            def get(self, requested):
                if requested != url:
                    raise ValueError("Unexpected network dependency")
                return payload

        now = datetime.fromisoformat(receipt["retrieved_at"])
        published = next(iter(editions))
        calls = []
        def fetch(spec, first, last, get):
            self.assertIs(get(url), payload)
            code = spec["code"]
            calls.append(code)
            return [(period, row["value"] if row is not None else None)
                    for (key, period), row in editions[published].items()
                    if key == code and first <= int(period) <= last]

        specs = [s for s in wdi.SERIES if s["source"] == "WDI"]
        adapters = [(s, fetch) for s in specs]
        with TemporaryDirectory() as temp:
            work = Path(temp)
            options = dict(data_dir=work, now=now, archive=OfflineArchive())
            self.assertFalse(macro.run("backfill", adapters=adapters, **options))
            output = work / "processed/macro_observations.csv"
            before = work / "previous.csv"
            for step in results:
                published = step["later"]
                selected = set(step["changes"])
                before.write_bytes(output.read_bytes())
                calls.clear()
                if selected:
                    # Simulate failed source access before the selected historical revisions land.
                    def fail(*args):
                        raise TimeoutError("Injected interruption during offline acceptance")
                    with self.assertLogs(level="ERROR"):
                        errors = macro.run("backfill", adapters=[(s, fail) for s in specs],
                                           selected_codes=selected, **options)
                    self.assertEqual(set(errors), selected)
                    self.assertEqual(output.read_bytes(), before.read_bytes())
                    self.assertFalse(macro.run("backfill", adapters=adapters, selected_codes=selected, **options))
                    self.assertCountEqual(calls, selected)
                observed = changes(before, output)
                expected = {c: {k.lower(): p for k, p in actions.items()} for c, actions in step["changes"].items()}
                self.assertEqual(observed, expected)
                rows = list(macro.read_observations(work))
                self.assertEqual(len(rows), len({(r["code"], r["period"]) for r in rows}))
                self.assertEqual({(r["code"], r["period"]): r["value"] for r in rows},
                                 {key: r["value"] for key, r in editions[published].items() if r is not None})
