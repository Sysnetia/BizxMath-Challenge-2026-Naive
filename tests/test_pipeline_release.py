from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src import pipeline
from src.data_collection import pipeline_release as release
from src.data_collection.macro_http import write_json
from src.ingestion import financial_inbox


class PipelineReleaseTests(unittest.TestCase):
    def test_reconciliation_selects_oldest_pending_series_and_leaves_other_branches_idle(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            path = work / "raw/macro/series_state.json"
            state = {"old": {"pending_reconciliation": {"detected_at": "2026-11-01"}},
                     "new": {"pending_reconciliation": {"detected_at": "2026-12-01"}}, "current": {}}
            write_json(path, state)
            def reconcile(mode, dest, *, scheduled, selected_codes):
                self.assertEqual((mode, scheduled, selected_codes), ("backfill", False, ["old"]))
                state["old"] = {"update_result": "REVISED"}
                write_json(path, state)
                return {}
            plan = {"macro_due": [], "raw_initialized": True}
            with patch.object(pipeline, "due_plan", return_value=plan), patch.object(pipeline.macro, "run", reconcile):
                result = pipeline.run_api(work, "reconcile")
                self.assertEqual(result["status"], "REVISED")
                self.assertEqual(result["series_changes"], {"old": "REVISED"})
                self.assertEqual(set(result["reconciliation"]), {"new"})
                state["new"] = {}
                write_json(path, state)
                self.assertEqual(pipeline.run_api(work, "reconcile")["status"], "NO_CHANGE")

    def test_interrupted_publication_and_corrupt_next_generation(self):
        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            home = data / "raw/pipeline"
            work = home / "candidate"
            for name in release.OUTPUTS:
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name, encoding="utf8")
            first = release.archive_release(home, work, {"fixture": True})
            intent = home / "publishing.json"
            write_json(intent, {"snapshot": first})
            release.finish_publication(data, home)
            target = release.VIEWS[0]
            (work / target).write_bytes(b"updated fixture")
            second = release.archive_release(home, work, {"fixture": True})
            obj = home / "objects" / release.digest(work / target)
            obj.write_bytes(b"corrupt fixture")
            write_json(intent, {"snapshot": second})
            with self.assertRaisesRegex(ValueError, "checksum"):
                release.finish_publication(data, home)
            self.assertEqual(release.read_json(home / "current.json")["snapshot"], first)
            self.assertEqual(release.view_paths(data, target)[0].read_text(), target)
            obj.write_bytes((work / target).read_bytes())
            release.finish_publication(data, home)
            release.finish_publication(data, home)
            self.assertEqual(release.view_paths(data, target)[0].read_bytes(), (data / target).read_bytes())
            self.assertFalse(intent.exists())

    def test_drive_statement_requires_version_bound_receipt_and_reuses_ocr(self):
        with TemporaryDirectory() as tmp:
            data = Path(tmp).resolve()
            folder = "fixture-root"
            digest = financial_inbox._sha(folder.encode())
            scope = patch("src.data_collection.drive_sync.APPROVED_ROOT_HASHES", {digest})
            scope.start()
            self.addCleanup(scope.stop)
            root = data / "raw/team_drive" / digest
            fixture = "Nợ nhóm 3 | dòng kiểm thử".encode()
            sha = financial_inbox._sha(fixture)
            (root / "objects").mkdir(parents=True)
            (root / "objects" / sha).write_bytes(fixture)
            delivery = {"folder_id": folder, "files": {"id": {"name": "fixture.md", "version": "1", "local_sha256": sha}}}
            write_json(root / "manifest.json", delivery)
            payload = (root / "manifest.json").read_bytes()
            (root / "manifests").mkdir()
            (root / "manifests" / (financial_inbox._sha(payload) + ".json")).write_bytes(payload)
            local_only = patch.object(financial_inbox, "DEFAULT_DATA_DIR", data)
            local_only.start()
            self.addCleanup(local_only.stop)
            held = financial_inbox.sync(data)
            self.assertEqual(held["documents"], 0)
            write_json(data / "raw/financials/drive_receipts.json", {"id": {
                "sha256": sha, "version": "1", "bank": "ABB", "year": 2025, "allow_local_processing": True,
                "rights_evidence": "Test only", "original_source_url": "https://example.invalid/fixture"}})
            accepted = financial_inbox.sync(data)
            self.assertEqual((accepted["documents"], accepted["candidate_rows"], accepted["reparsed"]), (1, 1, 1))
            self.assertEqual(financial_inbox.sync(data)["reparsed"], 0)
            self.assertFalse((data / "processed").exists())
