"""Replay a pinned cloud FX checkpoint into a new, offline macro candidate directory."""
import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import azure_sync as blob, cloud_jobs, macro_collector as macro, norges_fx, pipeline_release, verify_production
from .macro_http import atomic_write, write_json


class StagedWindow:
    """Supply the collector with the requested window and its original paired fixings."""

    def __init__(self, checkpoint, expected_sha, payload):
        if (len(checkpoint) > cloud_jobs.MAX_RECEIPT or blob.sha(checkpoint) != expected_sha
                or not 0 < len(payload) <= cloud_jobs.MAX_FX_BYTES):
            raise ValueError("Checkpoint checksum or size outside approved envelope")
        r = self.receipt = json.loads(checkpoint)
        spec = norges_fx.SPEC
        registry = json.loads(norges_fx.REGISTRY.read_bytes())["operational_sources"]["sources"]["norges_fx"]
        if (registry["mode"] != "scheduled" or not blob.cloud_allowed(spec)
                or not all(spec["permissions"].get(k) is True for k in
                           ("api_collection", "store_api_responses", "process", "redistribute_published_values"))):
            raise ValueError("FX replay is outside current source permissions")
        self.fetched = datetime.fromisoformat(r["fetched_at"])
        end = date.fromisoformat(r["requested_end"])
        start = end - timedelta(days=13)
        url = f"{spec['endpoint']}&startPeriod={start}&endPeriod={end}"
        if (type(r["version"]) is not int or r["version"] != 1 or r["source"] != "norges_fx"
                or r["parser"] != norges_fx.PARSER_VERSION or r["source_url"] != url
                or (r["requested_start"], r["requested_end"]) != (str(start), str(end))
                or self.fetched.utcoffset() is None or self.fetched.astimezone(macro.VIETNAM_TZ).date() != end
                or type(r["bytes"]) is not int or r["bytes"] != len(payload) or r["raw_sha256"] != blob.sha(payload)
                or (r["attribution"], r["rights_url"]) != (spec["attribution"], spec["terms_url"])):
            raise ValueError("Checkpoint differs from the reviewed source, window, or original")
        self.items = []
        valid = []
        for period, pair in norges_fx.quotes(payload).items():
            if not str(start) <= period <= str(end):
                raise ValueError("Fixing outside the staged window")
            value, reference = norges_fx.observation(period, pair)
            self.items.append((period, value, "", url, "", "", reference))
            if value is not None:
                valid.append(period)
        if (type(r["valid_fixings"]) is not int or r["valid_fixings"] != len(valid)
                or r["latest_validated_period"] != max(valid)):
            raise ValueError("Checkpoint counts or latest fixing differ from its original")
        self.digest = expected_sha

    def collect(self, spec, full):
        if full or spec["code"] != norges_fx.SPEC["code"]:
            raise ValueError("A staged FX window can only update its own initialized series")
        r = self.receipt
        return {(r["source_url"],): self.items}, {
            "status": "INCREMENTAL", "method": "Verified cloud FX checkpoint", "checked_at": r["requested_end"],
            "windows": [(r["requested_start"], r["requested_end"])], "axis_last": r["latest_validated_period"],
            "evidence": {r["source_url"]: r["raw_sha256"]}, "checkpoint_sha256": self.digest}


def copy_archive_file(source, destination):
    """Link only content-addressed originals. Receipts, caches and state are independent copies."""
    path = Path(source)
    if path.parent.name == "objects" and path.suffix in ("", ".pdf") and blob.DIGEST.fullmatch(path.stem):
        try:
            return os.link(source, destination)
        except OSError:  # Cross-volume scratch or a filesystem without hard links.
            pass
    return shutil.copy2(source, destination)


def quality_views(source, work, output, day):
    """Run the production gate privately. Export its two validated observation partitions."""
    from src import pipeline

    home = work.parent
    comparison = home.parent / "comparison"
    inputs = (pipeline.PDF, pipeline.DOC, pipeline_release.PRIVATE_QUEUE, "metadata/wdi_vintages.csv",
              "metadata/source_review.json", "metadata/wdi_series.json", "metadata/report_sources.json")
    optional = ("metadata/update_replay.csv", "metadata/azure_publication.json", "metadata/sbv_research_coverage.csv",
                "raw/reports/series_state.json", "raw/sbv_pdf_research/observations.json")
    evidence = [p.relative_to(source).as_posix()
                for p in (source / "raw/sbv_exports/research").glob("*/ledger.json")]
    names = (*inputs, *optional, *evidence)
    before = pipeline_release.fingerprint(source, names)
    for name in names:
        if name in inputs or before[name] is not None:
            pipeline_release.copy_changed(source / name, work / name)
    for name in ("raw/reports/objects", "raw/reports/converted", "raw/sbv_pdf_research/objects"):
        if (source / name).is_dir():
            shutil.copytree(source / name, work / name, copy_function=copy_archive_file)
    for name in (pipeline.API, pipeline.PDF):
        pipeline_release.copy_changed(source / name, comparison / name)
    policies = pipeline.source_policies()
    reports_not_due = all(policies[k]["mode"] != "scheduled"
                          for k in ("nso_yearbook", "wb_taking_stock", "wb_macro_monitoring"))
    result = pipeline.quality_release(comparison, work, home, day, "rebuild", reports_not_due=reports_not_due)
    if before != pipeline_release.fingerprint(work, names) or before != pipeline_release.fingerprint(source, names):
        raise ValueError("Quality inputs changed during replay")
    manifest = pipeline_release.read_json(home / "releases" / (result["snapshot"] + ".json"))
    result["views"] = {}
    for name in pipeline_release.VIEWS:
        if pipeline_release.digest(comparison / name) != manifest["files"][name]:
            raise ValueError("Vetted view differs from the validated release")
        dest = output / "vetted" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        (comparison / name).rename(dest)
        result["views"][name] = manifest["files"][name]
    return result


def prepare_candidate(source, destination, checkpoint, expected_sha, payload, *, quality=False):
    window = StagedWindow(checkpoint, expected_sha, payload)
    source, requested = Path(source).resolve(), Path(destination).absolute()
    destination = requested.parent.resolve() / requested.name
    if destination.exists() or destination.is_symlink() or destination.is_relative_to(source):
        raise ValueError("Choose a new candidate directory outside the input data tree")
    r = window.receipt
    code = norges_fx.SPEC["code"]
    state_name = "raw/macro/series_state.json"
    inputs = ("processed/macro_observations.csv", "raw/macro/requests.json", state_name)
    baseline = pipeline_release.fingerprint(source, inputs)
    prior = json.loads((source / state_name).read_bytes())[code]
    if (not prior.get("history_extent") or datetime.fromisoformat(prior["last_check"]) > window.fetched
            or r["latest_validated_period"] < prior["history_extent"]["last_period"]):
        raise ValueError("An initialized predecessor at or before this checkpoint is required")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "release" / "candidate"
        output = Path(tmp) / "output"
        raw = stage / "raw/macro"
        shutil.copytree(source / "raw/macro", raw, ignore=shutil.ignore_patterns("*.lock"),
                        copy_function=copy_archive_file)
        pipeline_release.copy_changed(source / inputs[0], stage / inputs[0])
        if baseline != pipeline_release.fingerprint(stage, inputs):
            raise ValueError("Macro predecessor changed while it was copied")
        verified, _ = verify_production.check(stage, api=True, reports=False)
        index = json.loads((raw / "requests.json").read_bytes())
        url = r["source_url"]
        previous = index.get(url, {})
        if previous.get("sha256") != r["raw_sha256"]:
            if previous and datetime.fromisoformat(previous["retrieved_at"]) >= window.fetched:
                raise ValueError("An equal or newer vintage exists for this source window")
            entry = {"sha256": r["raw_sha256"], "retrieved_at": r["fetched_at"], "etag": None, "last_modified": None}
            if previous:
                entry["history"] = [*previous.get("history", []), {k: v for k, v in previous.items() if k != "history"}]
            index[url] = entry
            write_json(raw / "requests.json", index)
        obj = raw / "objects" / r["raw_sha256"]
        if obj.exists():
            if pipeline_release.digest(obj) != r["raw_sha256"]:
                raise ValueError("Staged original conflicts with an archived object")
        else:
            atomic_write(obj, payload)
        atomic_write(raw / "checkpoints" / (expected_sha + ".json"), checkpoint)
        errors = macro.run("update", stage, now=window.fetched, selected_codes=[code], history=window)
        if errors:
            raise ValueError(f"Macro candidate was rejected: {errors[code]}")
        updated = json.loads((stage / state_name).read_bytes())[code]
        changed = pipeline_release.digest(stage / inputs[0]) != baseline[inputs[0]]
        if changed:
            current = {row["period"]: row for row in macro.read_observations(stage, code=code)}
            incoming_periods = {item[0] for item in window.items}
            for old in macro.read_observations(source, code=code):
                period = old["period"]
                if (period in incoming_periods and datetime.fromisoformat(old["retrieved_at"]) >= window.fetched
                        and macro.observation_change(old, current.get(period))):
                    raise ValueError("Conflicting or later evidence already exists for this fixing")
        quality_result = None
        if quality:
            if updated.get("pending_reconciliation"):
                quality_result = {"status": "REVIEW_REQUIRED", "recomputed": []}
            elif changed:
                quality_result = quality_views(source, stage, output, date.fromisoformat(r["requested_end"]))
            else:
                quality_result = {"status": "NO_CHANGE", "recomputed": []}
        if changed and not (quality_result and "validation" in quality_result):
            verified, _ = verify_production.check(stage, api=True, reports=False)
        if baseline != pipeline_release.fingerprint(source, inputs):
            raise ValueError("Macro predecessor changed during replay")
        result = {"status": updated["update_result"], "changed_keys": updated["changed_keys"],
                  "new_keys": updated["new_keys"], "valid_fixings": r["valid_fixings"],
                  "verified_api_rows": (quality_result or {}).get("validation", {}).get("api", len(verified)),
                  "pending_reconciliation": updated.get("pending_reconciliation"),
                  "checkpoint_sha256": expected_sha, "raw_sha256": r["raw_sha256"]}
        if quality_result is not None:
            result["quality"] = quality_result
            write_json(output / "quality.json", quality_result)
        for name in ("raw/macro", inputs[0], "processed/macro_coverage.csv"):
            (output / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).rename(output / name)
        output.rename(destination)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data-dir", "destination", "checkpoint", "original"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--checkpoint-sha256", required=True)
    parser.add_argument("--quality", action="store_true",
                        help="Verify changed observations with the production quality gate and save the two views under destination/vetted")
    args = parser.parse_args()
    if args.checkpoint.stat().st_size > cloud_jobs.MAX_RECEIPT or args.original.stat().st_size > cloud_jobs.MAX_FX_BYTES:
        parser.error("Files exceed the cloud staging envelope")
    print(json.dumps(prepare_candidate(args.data_dir, args.destination, args.checkpoint.read_bytes(),
                                       args.checkpoint_sha256, args.original.read_bytes(), quality=args.quality)))
