"""Offline FX checkpoint fixtures, never source or publication evidence."""
from datetime import date
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.data_collection import cloud_jobs, macro_collector as macro, norges_fx, pipeline_release, report_archive
from src.data_collection import report_parser, staged_fx, sustainability


class StagedFxTests(unittest.TestCase):
    header = b"FREQ;BASE_CUR;QUOTE_CUR;TENOR;UNIT_MULT;COLLECTION;TIME_PERIOD;OBS_VALUE\n"
    spec = norges_fx.SPEC

    def fixing(self, day, usd):
        return f"B;USD;NOK;SP;0;C;{day};{usd}\nB;VND;NOK;SP;2;C;{day};0.04\n".encode()

    def test_revision_and_addition_preserve_unrelated_dates_and_replay_without_network(self):
        with TemporaryDirectory() as tmp, patch("socket.socket.connect", side_effect=AssertionError("network")):
            root = Path(tmp).resolve()
            prior, candidate, again = (root / s for s in ("previous", "candidate", "repeat"))
            raw = prior / "raw/macro"
            (raw/"objects").mkdir(parents=True)
            old = self.header + self.fixing("2026-01-02", 9) + self.fixing("2026-12-02", 10)
            old_sha = cloud_jobs.blob.sha(old)
            base_url = self.spec["endpoint"] + "&startPeriod=2026-01-01&endPeriod=2026-12-02"
            stamp = "2026-12-02T16:00:00+00:00"
            items = []
            for p, pair in norges_fx.quotes(old).items():
                value, ref = norges_fx.observation(p, pair)
                items.append((p, value, "", base_url, "", "", ref))
            old_rows = macro.normalize(self.spec, items, {base_url: old_sha}, 2026, date(2026,12,2),
                                       stamp, {base_url: stamp})
            macro.save_csv(prior/"processed/macro_observations.csv", macro.FIELDS, old_rows.values())
            (raw/"objects"/old_sha).write_bytes(old)
            (raw/"requests.json").write_text(json.dumps({base_url: {"sha256": old_sha, "retrieved_at": stamp}}))
            (raw/"series_state.json").write_text(json.dumps({self.spec["code"]: {
                "last_check": stamp, "last_full": "2026-12-02", "missing_pair_dates": ["2026-01-05"],
                "history_extent": {"last_period":"2026-12-02", "axis_last":"2026-12-02"},
            }}))
            baseline = (prior/"processed/macro_observations.csv").read_bytes()
            new = self.header + self.fixing("2026-12-02", 11) + self.fixing("2026-12-03", 12)
            url = self.spec["endpoint"] + "&startPeriod=2026-11-20&endPeriod=2026-12-03"
            fields = {"version": 1, "source": "norges_fx", "parser": norges_fx.PARSER_VERSION,
                      "fetched_at": "2026-12-03T16:00:00+00:00", "requested_start":"2026-11-20",
                      "requested_end":"2026-12-03", "latest_validated_period":"2026-12-03", "valid_fixings":2,
                      "raw_sha256":cloud_jobs.blob.sha(new), "bytes":len(new), "source_url":url,
                      "rights_url":self.spec["terms_url"], "attribution":self.spec["attribution"]}
            checkpoint = json.dumps(fields).encode()
            sha = cloud_jobs.blob.sha(checkpoint)
            for bad_checkpoint, bad_sha, bad_data in (
                (checkpoint, "0"*64, new), (checkpoint, sha, new+b"!"),
                (json.dumps({**fields,"valid_fixings":1}).encode(), None, new),
            ):
                with self.assertRaises(ValueError):
                    staged_fx.prepare_candidate(prior, candidate, bad_checkpoint, bad_sha or cloud_jobs.blob.sha(bad_checkpoint), bad_data)
                self.assertFalse(candidate.exists())
            for name in ("wdi_vintages.csv", "source_review.json", "wdi_series.json", "report_sources.json"):
                pipeline_release.copy_changed(macro.DATA / "metadata" / name, prior / "metadata" / name)
            macro.save_csv(prior / "metadata/document_catalog.csv", report_archive.FIELDS, [])
            macro.save_csv(prior / "processed/report_extracted_facts.csv", report_parser.FIELDS, [])
            macro.save_csv(prior / pipeline_release.PRIVATE_QUEUE, (*report_parser.FIELDS, "reason"), [])
            result = staged_fx.prepare_candidate(prior, candidate, checkpoint, sha, new, quality=True)
            self.assertEqual((result["changed_keys"],result["new_keys"],result["verified_api_rows"]), (2,1,3))
            self.assertEqual(result["quality"]["economic_changes"][self.spec["code"]],
                             {"revised": ["2026-12-02"], "added": ["2026-12-03"]})
            self.assertEqual(result["quality"]["recomputed"], ["api", "pdf", "classification", "inventory"])
            vetted = candidate / "vetted"
            self.assertEqual(set(result["quality"]["views"]), set(pipeline_release.VIEWS))
            self.assertFalse((candidate / pipeline_release.PRIVATE_QUEUE).exists())
            self.assertEqual(set(p.relative_to(vetted).as_posix() for p in vetted.rglob("*") if p.is_file()),
                             set(pipeline_release.VIEWS))
            self.assertEqual(sum(len(list(sustainability.read_published_observations(vetted, layer=tier)))
                                 for tier in ("mvp", "supporting")), 3)
            state = json.loads((candidate/"raw/macro/series_state.json").read_bytes())[self.spec["code"]]
            self.assertEqual((state["revision_count"],state["missing_pair_dates"]), (1,["2026-01-05"]))
            rows = {r["period"]:r for r in macro.read_observations(candidate)}
            self.assertEqual(rows["2026-01-02"], old_rows["2026-01-02"])
            self.assertEqual(rows["2026-12-02"]["raw_sha256"], fields["raw_sha256"])
            self.assertEqual((prior/"processed/macro_observations.csv").read_bytes(), baseline)
            with patch.object(staged_fx, "quality_views", side_effect=AssertionError("no change")):
                repeat = staged_fx.prepare_candidate(candidate, again, checkpoint, sha, new, quality=True)
            self.assertEqual((repeat["changed_keys"],repeat["status"]), (0,"NO_NEW_DATA"))
            self.assertEqual(repeat["quality"], {"status": "NO_CHANGE", "recomputed": []})
            self.assertEqual((candidate/"processed/macro_observations.csv").read_bytes(),
                             (again/"processed/macro_observations.csv").read_bytes())
            # Same-window, same-timestamp conflict. Even a pinned checkpoint cannot overwrite it.
            conflict = self.header + self.fixing("2026-12-02", 9) + self.fixing("2026-12-03", 12)
            conflict_cp = json.dumps({**fields, "bytes": len(conflict), "raw_sha256": cloud_jobs.blob.sha(conflict)}).encode()
            with self.assertRaisesRegex(ValueError, "equal or newer vintage"):
                staged_fx.prepare_candidate(candidate, root / "conflict", conflict_cp, cloud_jobs.blob.sha(conflict_cp),
                                            conflict, quality=True)
            self.assertFalse((root / "conflict").exists())
            # A failed private review gate cannot leave either vetted view behind.
            macro.save_csv(prior / pipeline_release.PRIVATE_QUEUE, (*report_parser.FIELDS, "reason"),
                           [{"reason": "unverified fixture"}])
            with self.assertRaisesRegex(ValueError, "review queue"):
                staged_fx.prepare_candidate(prior, root / "rejected", checkpoint, sha, new, quality=True)
            self.assertFalse((root / "rejected").exists())

    def test_only_immutable_originals_can_share_inodes_and_other_volumes_fall_back(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            original = root / "objects" / cloud_jobs.blob.sha(b"fixture")
            original.write_bytes(b"fixture")
            state = root / "requests.json"
            state.write_text("{}")
            with patch.object(os, "link", wraps=os.link) as link:
                staged_fx.copy_archive_file(original, root / "linked")
                staged_fx.copy_archive_file(state, root / "state")
                link.assert_called_once_with(original, root / "linked")
            self.assertFalse(state.samefile(root / "state"))
            with patch.object(os, "link", side_effect=OSError("cross-device")):
                staged_fx.copy_archive_file(original, root / "copied")
            self.assertFalse(original.samefile(root / "copied"))
            self.assertEqual(original.read_bytes(), (root / "copied").read_bytes())
