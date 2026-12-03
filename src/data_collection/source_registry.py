"""Join the maintained source definitions to the selected store's observed coverage."""
import csv
import json
from pathlib import Path

from .macro_collector import DATA


def _rows(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _selected(row, selector):
    code = row["Indicator Code"]
    if "dataset_id" in selector:
        return row["Layer"] == "local_research" and row["Dataset ID"] == selector["dataset_id"]
    if "code_prefix" in selector:
        return code.startswith(selector["code_prefix"])
    return code in selector.get("codes", ()) or row["Source"] in selector.get("sources", ())


def describe(data=DATA):
    """Source-level capabilities and per-definition evidence; null indicates unknown."""
    data = Path(data)
    definitions = json.loads((DATA / "metadata/source_review.json").read_bytes())["operational_sources"]
    banks = json.loads((DATA / "metadata/banks.json").read_bytes())["banks"]
    coverage = _rows(data / "metadata/historical_coverage.csv")
    fresh = {r["code"]: r for r in _rows(data / "metadata/series_freshness.csv")}
    run_path = data / "raw/pipeline/last_run.json"
    stages = json.loads(run_path.read_bytes()).get("stages", {}) if run_path.is_file() else {}
    health_path = run_path.with_name("stage_health.json")
    health = json.loads(health_path.read_bytes()) if health_path.is_file() else {}
    stages = {key: {**health.get(key, {}), **stages.get(key, {})} for key in stages.keys() | health.keys()}
    states = {}
    for rel in ("raw/macro/series_state.json", "raw/reports/series_state.json"):
        path = data / rel
        if path.is_file():
            states.update(json.loads(path.read_bytes()))
    output = []
    for source_id, spec in definitions["sources"].items():
        profile = definitions["transport_profiles"][spec["transport"]]
        record = {"source_id": source_id, **profile, **spec}
        record.pop("selector", None)
        record["supported_symbols"] = banks if spec["symbol_scope"] == "banks" else spec["symbol_scope"].split(",")
        series = []
        for row in coverage:
            if not _selected(row, spec.get("selector", {})):
                continue
            code = row["Indicator Code"]
            telemetry = fresh.get(code, {})
            state = states.get(code, {})
            series.append({
                "code": code, "name": row["Indicator Name"], "layer": row["Layer"],
                "frequency": row["Native Observation Frequency"],
                "publication_frequency": row["Publication Frequency"],
                "first": row["Collected Earliest Period"] or None,
                "last": row["Collected Latest Period"] or None,
                "observations": int(row["Actual Observations"] or 0),
                "last_successful_fetch": state.get("last_successful_fetch") or row["Last Successful Fetch"] or None,
                "last_successful_update": state.get("last_changed_at") or telemetry.get("last_new_observation") or None,
                "next_expected_update": telemetry.get("expected_next_release") or None,
                "source_status": state.get("update_result") or telemetry.get("last_poll_result") or None,
                "freshness": telemetry.get("freshness_status") or None,
            })
        record["supported_indicators"] = [s["code"] for s in series]
        record["historical_coverage"] = series
        for key in ("last_successful_fetch", "last_successful_update", "next_expected_update"):
            values = [s[key] for s in series if s[key]]
            record[key] = (min(values) if key == "next_expected_update" else max(values)) if values else None
        findings = {s["source_status"] for s in series}
        unhealthy = findings & {"FAILED", "BLOCKED", "SCHEMA_CHANGED", "REVIEW_REQUIRED"}
        if spec["mode"] == "scheduled":
            record["source_health"] = "ATTENTION" if unhealthy else (
                "LAST_FETCH_VERIFIED" if record["last_successful_fetch"] else "UNKNOWN")
        else:
            record["source_health"] = spec["mode"].upper()
        if source_id == "wdi_vintages":
            editions = _rows(data / "metadata/wdi_vintages.csv")
            record["supported_indicators"] = sorted({r["code"] for r in editions})
            record["audit_as_of"] = max((r["as_of"] for r in editions), default=None)
            if record["audit_as_of"]:
                record["source_health"] = "HISTORICAL_AUDIT_AVAILABLE"
        if source_id == "azure":
            receipt = data / "metadata/azure_publication.json"
            if receipt.is_file():
                release = json.loads(receipt.read_bytes())
                record["last_successful_update"] = release.get("published_at")
                record["last_restore_verified"] = release.get("restore_verified_at")
                from .indicator_inventory import verified_cloud_views
                record["verified_current_views"] = verified_cloud_views(data)
                record["snapshot"] = release["snapshot_sha256"]
                record["source_health"] = ("RESTORE_VERIFIED" if set(record["verified_current_views"]) == {"mvp", "supporting"}
                                           else "RESTORED_EARLIER_GENERATION")
        if source_id == "google_drive" and stages.get("drive"):
            drive = stages["drive"]
            record["source_health"] = drive["status"]
            record["last_attempt"] = drive.get("started_at")
            record["next_retry_at"] = drive.get("retry_at")
            if drive.get("manifest_sha256"):
                record["published_inventory_sha256"] = drive["manifest_sha256"]
            if drive["status"] in ("NO_CHANGE", "UPDATED"):
                record["last_successful_fetch"] = drive.get("ended_at")
            if drive["status"] == "UPDATED":
                record["last_successful_update"] = drive.get("ended_at")
            if drive.get("last_successful_fetch"):
                record["last_successful_fetch"] = drive["last_successful_fetch"]
            record["last_successful_fetch"] = record["last_successful_fetch"] or drive.get("last_successful_check")
            record["last_successful_update"] = record["last_successful_update"] or drive.get("last_change")
            record["next_scheduled_check"] = drive.get("next_check") or drive.get("retry_at")
        if source_id == "team_handoff":
            receipt_path = data / "raw/team_handoff/state.json"
            if receipt_path.is_file():
                handoff = json.loads(receipt_path.read_bytes())
                record.update(last_successful_fetch=handoff["last_check"],
                              next_scheduled_check=handoff["next_check"], commit=handoff["commit"],
                              source_health=stages.get("team_handoff", {}).get("status", "LAST_FETCH_VERIFIED"))
        output.append(record)
    return output
