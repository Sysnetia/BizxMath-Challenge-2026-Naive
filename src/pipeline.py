"""One-shot BIZMATH pipeline. Run python -m src.pipeline --help."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

from .data_collection import indicator_inventory, macro_collector as macro, report_archive
from .data_collection import pipeline_release as release, replay_updates, sustainability, verify_production
from .data_collection.macro_http import RequestBudget, write_json, writer_lock


VERSION = 1
API = "processed/macro_observations.csv"
PDF = "processed/report_extracted_facts.csv"
DOC = "metadata/document_catalog.csv"
FRESH = "metadata/series_freshness.csv"
DEPENDENCIES = {
    "macro_api": ["wdi", "gem", "norges_fx"], "reports": ["nso_yearbook"],
    "vintages": ["wdi_vintages"], "quality_release": ["macro_api", "reports", "vintages"],
    "drive": ["google_drive"], "financial_inbox": ["bank_ocr", "google_drive"],
    "team_handoff": ["team_handoff"], "financial": ["team_handoff", "bank_disclosures", "market", "corporate_actions"],
    "inventory_excel": ["quality_release"],
    "platform_database": ["quality_release", "bank_master", "financial", "financial_publication"],
    "platform_postgres": ["platform_database","rights","quality_release"],
    "research_database": ["platform_database", "financial", "internal_display_grant"],
    "statement_tables": ["financial_inbox"],
    "statement_pdf_replay": ["financial_catalog"],
    "financial_catalog": ["google_drive"], "drive_oauth": ["google_drive"],
    "team_finance_coverage": ["research_database", "rights"],
    "postgres_catalog": ["platform_postgres", "published_catalog_edition"],
    "private_sbv": ["sbv_research", "rights"], "private_finance": ["research_database", "rights"],
    "private_data_archive": ["quality_release", "rights"],
    "private_supplements": ["private_data_archive", "rights"],
    "drive_cloud_catalog": ["financial_catalog", "rights"],
    "financial_archive_plan": ["google_drive", "rights"],
    "sync-azure": ["quality_release", "rights", "cost_approval"],
}
RETRY = {"FAILED", "QUOTA_EXHAUSTED", "INTERRUPTED"}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def summary(path):
    return release.read_json(path, {})


@contextmanager
def budget_env(home, rid, attempt, limit):
    path = home / "runs" / (rid + f".{attempt}.quota.json")
    settings = {"BIZMATH_HTTP_BUDGET_FILE": str(path), "BIZMATH_HTTP_MAX_REQUESTS": str(limit),
                "BIZMATH_HTTP_RUN_CACHE": str(home / "runs" / (rid + ".requests.json")),
                "BIZMATH_HTTP_COOLDOWNS": str(home / "cooldowns.json")}
    old = {key: os.environ.get(key) for key in settings}
    os.environ.update(settings)
    try:
        yield RequestBudget(path, limit)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def source_policies():
    return json.loads((macro.DATA / "metadata/source_review.json").read_bytes())["operational_sources"]["sources"]


def due_plan(data, today=None):
    now = today or datetime.now(timezone.utc)
    existing = summary(data / "raw/macro/series_state.json")
    registry = source_policies()
    registry_ids = {"WDI": "wdi", "GEM": "gem", "BIZMATH derived": "gem", "Norges Bank": "norges_fx"}
    due, checks = [], {}
    local = now.astimezone(macro.VIETNAM_TZ)
    first_slot = macro.evening_check(local)
    if first_slot < local:
        first_slot += timedelta(days=1)
    for series, _ in macro.sources():
        if registry.get(registry_ids.get(series["source"]), {}).get("mode") != "scheduled":
            continue
        code = series["code"]
        checked = existing.get(code, {}).get("last_check")
        if macro.scheduled_api_due(series, now, checked):
            due.append(code)
        # This predicts a local polling opportunity, never a publisher release.
        for offset in range(max(macro.POLL_DAYS.values()) + 8):
            slot = first_slot + timedelta(days=offset)
            if macro.scheduled_api_due(series, slot, checked):
                checks[code] = slot.isoformat()
                break
    return {"macro_due": due, "api_series": len(macro.sources()),
            "next_scheduled_check": checks, "raw_initialized": bool(existing), "dependencies": DEPENDENCIES}


def run_api(work, mode, batch=1):
    plan = due_plan(work)
    if mode != "backfill" and not plan["raw_initialized"]:
        return {"status": "BLOCKED", "reason": "Operational raw archive or explicit backfill required"}
    selected = None if mode == "backfill" else plan["macro_due"]
    if mode == "reconcile":
        if batch < 1:
            raise ValueError("The reconciliation batch must include at least one series")
        states = summary(work / "raw/macro/series_state.json")
        pending = sorted((entry["pending_reconciliation"].get("detected_at", ""), code)
                         for code, entry in states.items() if entry.get("pending_reconciliation"))
        selected = [code for _, code in pending[:batch]]
    if selected == []:
        return {"status": "NO_CHANGE" if mode == "reconcile" else "NOT_DUE"}
    historical = mode in ("backfill", "reconcile")
    errors = macro.run("backfill" if historical else "update", work,
                       scheduled=not historical, selected_codes=selected)
    state = summary(work / "raw/macro/series_state.json")
    pending = {c: s["pending_reconciliation"] for c, s in state.items() if s.get("pending_reconciliation")}
    affected = set(state) if selected is None else set(selected) | {
        spec["code"] for spec, _ in macro.sources() if spec.get("parent_code") in selected}
    changed = {c: s["update_result"] for c, s in state.items()
               if c in affected and s.get("update_result") in ("UPDATED", "REVISED")}
    result = "UPDATED" if "UPDATED" in changed.values() else "REVISED" if changed else "NO_CHANGE"
    return {"status": "FAILED" if errors else result,
            "series_changes": changed, "errors": errors, "reconciliation": pending}


def run_reports(work, data, mode):
    policies = source_policies()
    if not any(policies[k]["mode"] == "scheduled" for k in ("nso_yearbook", "wb_taking_stock", "wb_macro_monitoring")):
        return {"status": "NOT_DUE", "reason": "Archived report collections; local evidence remains available for replay"}
    if mode != "backfill" and not (work / "raw/reports/series_state.json").is_file():
        return {"status": "BLOCKED", "reason": "Report history needs initialization"}
    before = release.fingerprint(work, (PDF, DOC))
    check = work / "raw/reports/series_state.json"
    previous = release.digest(check) if check.exists() else None
    errors = report_archive.run("backfill" if mode == "backfill" else "update", work, scheduled=mode != "backfill")
    if errors:
        for name in (PDF, DOC, release.PRIVATE_QUEUE):
            if (data / name).exists():
                release.copy_changed(data / name, work / name)
        return {"status": "FAILED", "errors": errors}
    updated = before != release.fingerprint(work, (PDF, DOC))
    fetched = check.exists() and release.digest(check) != previous
    return {"status": "UPDATED" if updated else "NO_CHANGE" if fetched else "NOT_DUE"}


def run_vintages(work, day):
    if source_policies()["wdi_vintages"]["mode"] != "scheduled":
        return {"status": "BLOCKED", "reason": "WDI vintage collection is disabled"}
    vintage = work / "metadata/wdi_vintages.csv"
    before = release.digest(vintage) if vintage.exists() else None
    replay_updates.refresh_vintages(work, day)
    return {"status": "UPDATED" if release.digest(vintage) != before else "NOT_DUE"}


def quality_release(data, work, home, day, mode, *, reports_not_due=False):
    """Verify only changed evidence branches, then publish the whole validated generation."""
    api_sig = release.fingerprint(work, (API, "metadata/wdi_series.json"))
    pdf_sig = release.fingerprint(work, (PDF, DOC, release.PRIVATE_QUEUE, "metadata/report_sources.json"))
    lineage = release.fingerprint(work, ("metadata/source_review.json", "processed/macro_coverage.csv",
                                        "metadata/wdi_vintages.csv", "metadata/update_replay.csv",
                                        "metadata/sbv_research_coverage.csv", "metadata/azure_publication.json",
                                        "raw/macro/series_state.json", "raw/reports/series_state.json"))
    from .data_collection import historical_coverage, norges_fx, nso_yearbook, report_parser, wdi
    implementation = [Path(m.__file__) for m in (verify_production, sustainability, indicator_inventory, macro,
                                                   historical_coverage, norges_fx, nso_yearbook, report_parser, wdi)]
    lineage["rights_registry"] = release.digest(macro.DATA / "metadata/source_review.json")
    for module in implementation:
        lineage[module.name] = release.digest(module)
    manifest = summary(home / "current.json")
    old = summary(home / "quality.json")
    published = release.fingerprint(data, release.OUTPUTS)
    inputs = {"reports_not_due": reports_not_due, "api": api_sig, "pdf": pdf_sig, "context": lineage, "as_of": str(day)}
    # Cloud verification is a receipt for this generation. Publishing that receipt
    # alone must not immediately queue a second upload of the inventory about it.
    prior_inputs = old.get("inputs", {})
    if prior_inputs.get("context") and mode != "rebuild":
        previous_lineage = {**prior_inputs["context"],
                            "metadata/azure_publication.json": lineage["metadata/azure_publication.json"]}
        if ({**prior_inputs, "context": previous_lineage} == inputs
                and previous_lineage != prior_inputs["context"] and old.get("outputs") == published and manifest):
            old["inputs"] = inputs
            write_json(home / "quality.json", old)
    if mode != "rebuild" and old.get("inputs") == inputs and old.get("outputs") == published and manifest:
        return {"status": "NO_CHANGE", "snapshot": manifest["snapshot"], "recomputed": []}
    changed = {}
    for name in (API, PDF):
        if (work / name).is_file() and release.digest(work / name) != published.get(name):
            changed.update(release.changes(data / name, work / name))
    full = mode == "rebuild" or not old or old.get("outputs") != published
    prior_context = old.get("inputs", {}).get("context", {})
    impl_changed = any(prior_context.get(k) != v for k, v in lineage.items()
                       if k.endswith(".py") or k == "rights_registry")
    cached = old.get("validated", {})
    validated, checks = {}, []
    for name, sig in (("api", api_sig), ("pdf", pdf_sig)):
        if full or impl_changed or old.get("inputs", {}).get(name) != sig or name not in cached:
            rows, _ = verify_production.check(work, api=name == "api", reports=name == "pdf")
            validated[name] = len(rows)
            checks.append(name)
        else:
            validated[name] = cached[name]
    sustainability.publish(work, today=day, report_not_due=reports_not_due)
    partitions = sustainability.verify_partition(work, archived_supporting=True)
    if sum(partitions.values()) != sum(validated.values()):
        raise ValueError("Partition counts do not match validated source observations")
    inventory_inputs = (API, PDF, DOC, FRESH, "processed/macro_coverage.csv", "metadata/wdi_vintages.csv")
    inventory_context = ("indicator_inventory.py", "historical_coverage.py", "rights_registry",
                         "metadata/source_review.json", "metadata/update_replay.csv", "metadata/sbv_research_coverage.csv")
    rebuild_inventory = (full or old.get("inputs", {}).get("as_of") != str(day)
                         or any(prior_context.get(k) != lineage[k] for k in inventory_context)
                         or any(old.get("outputs", {}).get(k) != v
                                for k, v in release.fingerprint(work, inventory_inputs).items())
                         or any(release.fingerprint(work, [k])[k] != published[k]
                                for k in ("metadata/indicator_inventory.csv", "metadata/historical_coverage.csv")))
    if rebuild_inventory:
        indicator_inventory.publish_inventory(work)
    result = {"api": validated["api"], "pdf": validated["pdf"], **partitions}
    snapshot = release.archive_release(home, work, result)
    if release.fingerprint(data, release.OUTPUTS) != published:
        raise RuntimeError("Concurrent change to publication files; retained the previous snapshot")
    write_json(home / "publishing.json", {"snapshot": snapshot})
    release.finish_publication(data, home)
    write_json(home / "quality.json", {"inputs": inputs, "outputs": release.fingerprint(data, release.OUTPUTS),
                                      "validated": validated})
    return {"status": "UPDATED" if snapshot != manifest.get("snapshot") else "NO_CHANGE", "snapshot": snapshot,
            "validation": result, "economic_changes": changed,
            "recomputed": checks + ["classification"] + (["inventory"] if rebuild_inventory else [])}


def validate(data, published=False):
    """Validate raw evidence when present, or explicitly identify a tables-only checkout."""
    has_raw = (data / "raw/macro/requests.json").is_file()
    telemetry = list(sustainability.read_csv(data / FRESH))
    runtime = sustainability.published_runtime(telemetry) if published or not has_raw else None
    counts = sustainability.verify_partition(data, runtime=runtime, verify_telemetry=True)
    if has_raw:
        rows, methods = verify_production.check(data, verify_queue=(data / release.PRIVATE_QUEUE).exists())
        if len(rows) != sum(counts.values()):
            raise ValueError("Invalid release count")
        return {"status": "VALIDATED", "partitions": counts, "methods": dict(methods)}
    return {"status": "PARTIAL", "partitions": counts, "reason": "Originals required for economic replay"}


def mode_requires_candidate(previous):
    return previous.get("stages", {}).get("quality_release", {}).get("status") not in ("UPDATED", "NO_CHANGE")


def publish_azure(data, service, snapshot, limit, reuse_dir=None):
    """Publish the approved generation and advance the platform receipt only after restore."""
    from .data_collection import azure_sync as azure
    home = data / "raw/pipeline/azure"
    receipt = data / "metadata/azure_publication.json"
    with writer_lock(home / "publish.lock"):
        push = azure.upload(data.parent, service, True, 500, limit, expected_snapshot=snapshot)
        sent = home / ("push-" + snapshot + ".json")
        if not sent.exists():
            write_json(sent, {"completed_at": stamp(), **push})
        initial = summary(sent)
        previous = summary(receipt)
        if previous.get("snapshot_sha256") == snapshot and previous.get("restore_verified_at"):
            return {**push, "restore_verified_at": previous["restore_verified_at"]}
        # Reuse already verified local payloads; the scoped manifest still comes from Azure.
        with TemporaryDirectory(dir=home) as temp:
            dest = Path(temp) / "restore"
            pull = azure.restore(service, snapshot, dest, True, 500, limit, reuse_dir=reuse_dir or data.parent)
            views, codes = {}, set()
            for layer in ("mvp", "supporting"):
                name = f"data/processed/{layer}_observations.csv"
                counts = set()
                total = 0
                for row in sustainability.read_published_observations(dest / "data", layer=layer):
                    counts.add(row["code"])
                    total += 1
                codes.update(counts)
                views[layer] = {"path": name, "sha256": release.digest(dest / name),
                                "series": len(counts), "observations": total}
        post = azure.upload(data.parent, service, False, 500, limit, expected_snapshot=snapshot)
        if post["transfer_bytes_including_snapshot"]:
            raise ValueError("Remote snapshot still incomplete after upload")
        verified = {
            "snapshot_sha256": snapshot, "previous_snapshot_sha256": previous.get("snapshot_sha256"),
            "account_url": azure.ACCOUNT, "manifest_container": "metadata",
            "manifest_blob": azure.PREFIX + "snapshots/" + snapshot + ".json",
            "published_at": initial["completed_at"], "restore_verified_at": stamp(),
            "verified_objects": post["eligible_files"], "new_objects": initial["pending_objects"],
            "transfer_bytes_including_manifest": initial["transfer_bytes_including_snapshot"],
            "snapshot_bytes_including_manifest": post["eligible_bytes"] + post["snapshot_bytes"],
            "restore_download_objects": pull["pending_files"], "restore_download_bytes": pull["pending_bytes"],
            "restore_reused_objects": pull["reuse_local_files"], "post_restore_plan_bytes": 0,
            "production": {"series": len(codes), "observations": sum(v["observations"] for v in views.values())},
            "views": views,
        }
        write_json(receipt, verified)
        return {**push, "restore_verified_at": verified["restore_verified_at"], "verified_views": views}


def execute(args):
    data = args.data_dir.resolve()
    home = data / "raw/pipeline"
    pointer = home / "last_run.json"
    config = summary(home / "config.json")
    if args.mode == "replay-staged-fx":
        from .data_collection.cloud_jobs import MAX_FX_BYTES, MAX_RECEIPT
        from .data_collection.staged_fx import prepare_candidate
        if not all((args.checkpoint_file, args.checkpoint_sha256, args.staged_original, args.dest)):
            raise ValueError("Specify a verified checkpoint, its SHA-256, its original and a new private destination")
        if args.apply or args.snapshot or args.cost_reviewed:
            raise ValueError("Staged replay only writes an isolated local candidate")
        if args.checkpoint_file.stat().st_size > MAX_RECEIPT or args.staged_original.stat().st_size > MAX_FX_BYTES:
            raise ValueError("Files exceed the staging byte budget")
        return prepare_candidate(data, args.dest, args.checkpoint_file.read_bytes(), args.checkpoint_sha256,
                                 args.staged_original.read_bytes(), quality=True)
    if args.mode == "cloud-release":
        from .data_collection.cloud_release import run
        return run(args)
    if args.mode in {"cloud-check", "cloud-fx"}:
        from .data_collection.cloud_jobs import run
        return run(args)
    if args.mode == "platform":
        from .platform_data.etl import sync
        return sync(data, Path(os.environ.get("BIZMATH_DATABASE_PATH") or data / "raw/platform/bizmath.sqlite3"))
    if args.mode == "status":
        from .data_collection.source_registry import describe
        return {"last_run": summary(pointer), "release": summary(home / "current.json"),
                "review_queue": summary(home / "review_queue.json"), "plan": due_plan(data),
                "sources": describe(data)}
    if args.mode == "validate":
        return validate(data, args.published_snapshot)
    if args.mode == "sync-azure":
        from .data_collection import azure_sync
        if data.name != "data":
            raise ValueError("Azure requires the project's data directory")
        if args.apply and (args.offline or not args.cost_reviewed):
            raise ValueError("Live upload requires a reviewed cost envelope")
        service = None if args.offline else azure_sync.connect()
        try:
            if args.snapshot:
                if args.offline or not args.dest:
                    raise ValueError("Snapshot restore requires a destination and remote comparison")
                result = azure_sync.restore(service, args.snapshot, args.dest, args.apply, 500,
                                            args.max_bytes, reuse_dir=args.reuse_dir)
            else:
                if args.dest or (args.reuse_dir and not args.apply):
                    raise ValueError("Select --snapshot for a restore, or --apply to verify an upload")
                result = azure_sync.upload(data.parent, service, False, 500, args.max_bytes)
                if args.apply:
                    if not result["within_limits"]:
                        raise ValueError("Azure delta exceeds configured envelope")
                    result = publish_azure(data, service, result["snapshot"], args.max_bytes, args.reuse_dir)
            write_json(home / "azure" / (result["operation"] + "-latest.json"),
                       {"completed_at": stamp(), **result})
            return result
        finally:
            if service:
                service.close()
    with writer_lock(home / "writer.lock"):
        release.finish_publication(data, home)
        prev = summary(pointer)
        unfinished = prev.get("status") in ("RUNNING", "INTERRUPTED", "FAILED") or (
            args.mode == "resume" and prev.get("resumable", False))
        if args.mode == "resume" and not unfinished:
            return {"status": "NO_PENDING_RUN"}
        # A retry from yesterday or a failed maintenance command must not suppress
        # today's independent scheduled branches. Preserve any unpromoted candidate.
        carry_candidate = unfinished and mode_requires_candidate(prev)
        if args.mode == "daily" and unfinished:
            previous_day = datetime.fromisoformat(prev["started_at"]).astimezone(macro.VIETNAM_TZ).date()
            if prev["mode"] not in ("update", "daily") or previous_day != datetime.now(macro.VIETNAM_TZ).date():
                unfinished = False
        if unfinished and args.mode not in ("resume", "daily", prev["mode"]):
            raise ValueError("Resume the active run before starting a different operation")
        if unfinished:
            # Save the previous attempt before updating the logical run in place.
            write_json(home / "runs" / (prev["run_id"] + f".attempt-{prev['attempt']}.json"), prev)
            record = prev
            record["attempt"] += 1
        else:
            record = {"run_id": uuid4().hex, "version": VERSION, "mode": args.mode, "attempt": 1,
                      "started_at": stamp(), "stages": {}, "plan": due_plan(data)}
        rid, mode = record["run_id"], record["mode"]
        record["status"] = "RUNNING"
        record["scheduler_invocation"] = os.getenv("BIZMATH_SCHEDULER_INVOCATION")
        record.pop("ended_at", None)
        log = home / "runs" / (rid + ".json")

        def save():
            write_json(log, record)
            write_json(pointer, record)

        save()
        budget = args.request_budget if args.request_budget is not None else int(config.get("request_budget", 100))
        queue = summary(home / "review_queue.json")
        health = summary(home / "stage_health.json")
        with budget_env(home, rid, record["attempt"], budget) as meter:
            def stage(name, function, *, skip_completed=False):
                prior = record["stages"].get(name, {})
                if unfinished and skip_completed and not prior.get("retry_at") and prior.get("status") in ("UPDATED", "REVISED", "NO_CHANGE", "NOT_DUE"):
                    return prior
                begin = time.monotonic()
                record["stages"][name] = {"status": "RUNNING", "started_at": stamp()}
                save()
                usage = meter.summary()
                try:
                    out = function()
                except Exception as error:
                    out = {"status": "FAILED", "error_type": type(error).__name__, "reason": str(error)[:600]}
                out["source_ids"] = DEPENDENCIES.get(name, [])
                out.update(started_at=record["stages"][name]["started_at"], ended_at=stamp(),
                           duration_s=round(time.monotonic()-begin, 3),
                           requests=meter.summary()["request_count"] - usage["request_count"])
                record["stages"][name] = out
                health[name] = {**{k: v for k, v in health.get(name, {}).items()
                                   if k in ("last_successful_check", "last_change")},
                                **{k: out[k] for k in ("status", "ended_at", "retry_at", "next_check",
                                                       "reason", "manifest_sha256") if k in out},
                                "run_id": rid}
                if out["status"] in {"NO_CHANGE", "UPDATED", "REVISED", "VALIDATED"}:
                    health[name]["last_successful_check"] = out["ended_at"]
                if out["status"] in {"UPDATED", "REVISED"}:
                    health[name]["last_change"] = out["ended_at"]
                write_json(home / "stage_health.json", health)
                refs = out.get("review_queue") or out.get("review_queue_refs", [])
                missing = {k: v for k, v in out.get("stages", {}).items()
                           if v in {"BLOCKED", "RESEARCH_ONLY", "WAITING_FOR_INPUT"}}
                if out["status"] in ("FAILED", "BLOCKED", "PARTIAL", "REVIEW_REQUIRED") or out.get("reconciliation") or missing or refs:
                    queue[name] = {"run_id": rid, "status": out["status"],
                                   "reason": out.get("reason") or out.get("error") or out.get("missing_inputs"),
                                   "errors": out.get("errors"), "references": refs or queue.get(name, {}).get("references", []),
                                   "pending_stages": missing, "findings": out.get("findings"),
                                   "reconciliation": out.get("reconciliation")}
                else:
                    queue.pop(name, None)
                write_json(home / "review_queue.json", queue)
                save()
                return out

            work = release.prepare(data, home, resume=unfinished or carry_candidate)
            day = datetime.now(macro.VIETNAM_TZ).date()
            if mode == "reconcile":
                stage("macro_api", lambda: run_api(work, mode, int(config.get("reconcile_batch", 1))))
            elif mode != "rebuild":
                for name, action in (("macro_api", lambda: run_api(work, mode)),
                                     ("reports", lambda: run_reports(work, data, mode)),
                                     ("vintages", lambda: run_vintages(work, day))):
                    stage(name, action, skip_completed=True)
            else:
                stage("replay", lambda: {"status": "VALIDATED", **verify_production.rebuild_from_originals(work)})

            def publish():
                if mode == "rebuild" and record["stages"]["replay"]["status"] != "VALIDATED":
                    return {"status": "BLOCKED", "reason": "Replay failed; last good release retained"}
                if not (work / "raw/macro/requests.json").exists():
                    return {"status": "BLOCKED", "reason": "Originals required for publication"}
                reports_not_due = record["stages"].get("reports", {}).get("status") == "NOT_DUE"
                if mode in ("rebuild", "reconcile"):
                    policies = source_policies()
                    reports_not_due = all(policies[k]["mode"] != "scheduled"
                                          for k in ("nso_yearbook", "wb_taking_stock", "wb_macro_monitoring"))
                return quality_release(data, work, home, day, mode, reports_not_due=reports_not_due)
            approved_release = stage("quality_release", publish)["status"] in {"NO_CHANGE", "UPDATED"}
            if approved_release:
                stage("inventory_excel", lambda: release.inventory_excel(data, home, config))
            def drive():
                from .data_collection.drive_sync import approved_root, update_scoped
                folders = config.get("drive_folder_ids", [])
                if (not isinstance(folders, list) or len(folders) != 2 or not all(approved_root(f) for f in folders)
                        or len(set(folders)) != 2):
                    return {"status": "BLOCKED", "reason": "Configure exactly the approved RAW and OCR roots."}
                receipt = home / "drive_check.json"
                last = summary(receipt)
                now = datetime.now(timezone.utc)
                limit = int(config.get("drive_max_bytes", 0))
                if ((last.get("folders"), last.get("limit")) == (folders, limit) and last.get("next_check")
                        and now < datetime.fromisoformat(last["next_check"])):
                    return {"status": "NOT_DUE", "next_check": last["next_check"],
                            "last_successful_fetch": last["last_successful_fetch"]}
                results = []
                for index, folder in enumerate(folders):
                    remaining = max(0, limit - sum(item["download_bytes"] for item in results))
                    results.append(update_scoped(data, folder=folder,
                                        max_requests=max(0, budget - meter.summary()["request_count"]) // (len(folders) - index),
                                        max_bytes=remaining // (len(folders) - index)))
                statuses = {item["status"] for item in results}
                state = next((v for v in ("FAILED", "BLOCKED", "PARTIAL", "NOT_DUE", "UPDATED") if v in statuses), "NO_CHANGE")
                out = {"status": state, "roots": results, "download_bytes": sum(item["download_bytes"] for item in results)}
                retry_dates = [item["retry_at"] for item in results if item.get("retry_at")]
                if retry_dates:
                    out["retry_at"] = min(retry_dates)
                if out["status"] in {"NO_CHANGE", "UPDATED"}:
                    out["next_check"] = (now + timedelta(days=1)).isoformat()
                    write_json(receipt, {"folders": folders, "limit": limit, "next_check": out["next_check"],
                                         "last_successful_fetch": now.isoformat()})
                return out
            def handoff():
                if not config.get("watch_team_branch"):
                    return {"status": "NOT_DUE", "reason": "Using configured local handoff"}
                from .ingestion.team_handoff import sync
                return sync(data, config.get("financial_root"), max_bytes=config.get("handoff_max_bytes", 16 * 1024 ** 2))

            def financial():
                from .preprocessing.financial_workflow import run
                handoff_state = summary(data / "raw/team_handoff/state.json") if config.get("watch_team_branch") else {}
                return run(data, state_dir=home / "financial",
                           handoff_root=handoff_state.get("root") or config.get("financial_root"))

            if mode not in ("rebuild", "reconcile"):
                if record.get("scheduler_invocation"):
                    from .data_collection.drive_sync import scheduler_access
                    stage("drive_oauth", lambda: scheduler_access(data,config.get("drive_folder_ids",[]),
                                                                 max(0,budget-meter.summary()["request_count"])))
                stage("drive", drive, skip_completed=True)
                from .ingestion import financial_catalog
                stage("financial_catalog", lambda: financial_catalog.sync(data))
                # An operator's first successful publication enrolls this specific private data directory.
                if (record.get("scheduler_invocation") and
                        (data / "raw/pipeline/drive_cloud_catalog/verified.json").is_file()):
                    from .ingestion import drive_cloud_catalog
                    stage("drive_cloud_catalog", lambda: drive_cloud_catalog.publish_current(
                        data, max_requests=max(0, budget - meter.summary()["request_count"]),
                        max_download_bytes=max(0, int(config.get("drive_max_bytes", 0))
                                               - record["stages"]["drive"].get("download_bytes", 0))))

                from .preprocessing.drive_statement_replay import update_cached
                stage("statement_pdf_replay", lambda: update_cached(data))
                from .ingestion import financial_inbox
                stage("financial_inbox", lambda: financial_inbox.sync(data))
                from .preprocessing import statement_tables
                from .data_collection import financial_archive
                stage("statement_tables", lambda: statement_tables.sync(data))
                stage("financial_archive_plan", lambda: financial_archive.transfer(data, save_plan=True))
                stage("team_handoff", handoff, skip_completed=True)
                stage("financial", financial)
            # The ETL reads the last verified macro release even when new collection failed.
            from .platform_data.etl import sync as sync_database
            public_db=Path(os.getenv("BIZMATH_DATABASE_PATH") or data/"raw/platform/bizmath-v7.sqlite3")
            staged=stage("platform_database",lambda: sync_database(data,public_db))
            if os.getenv("BIZMATH_POSTGRES_WRITE_DSN") or record.get("scheduler_invocation"):
                def central_release():
                    if staged["status"] not in {"UPDATED","NO_CHANGE"} or not approved_release:
                        return {"status":"BLOCKED","reason":"Keep the verified PostgreSQL release until the local quality gate passes"}
                    if not os.getenv("BIZMATH_POSTGRES_WRITE_DSN"):
                        return {"status":"BLOCKED","reason":"Scheduled identity has no verified PostgreSQL writer session"}
                    from .platform_data.postgres_sync import import_snapshot
                    from .platform_data.db import connection
                    try:
                        # The bundled public roster/metadata has a narrower rights scope than the
                        # operational source inventory. Match both observation receipts before reusing it.
                        package=Path(__file__).resolve().parents[1]/"data"
                        receipt=summary(package/"metadata/azure_publication.json")
                        with connection(public_db,readonly=True) as db:
                            row=db.execute("SELECT inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
                            inputs=json.loads(row[0])
                        if all(inputs.get(v["path"].removeprefix("data/"))==v["sha256"] for v in receipt["views"].values()):
                            bundle_db=data/"raw/platform/published-staging.sqlite3"
                            sync_database(package,bundle_db)
                            return import_snapshot(os.environ["BIZMATH_POSTGRES_WRITE_DSN"],bundle_db,package,target="cloud")
                        return import_snapshot(os.environ["BIZMATH_POSTGRES_WRITE_DSN"],public_db,data,target="cloud")
                    except (ValueError,OSError) as exc:
                        return {"status":"REVIEW_REQUIRED","reason":"Publication evidence requires review: "+type(exc).__name__}
                    except Exception as exc:
                        return {"status":"FAILED","reason":"PostgreSQL release failed: "+type(exc).__name__}
                published = stage("platform_postgres",central_release)
                if (record.get("scheduler_invocation") and mode not in ("rebuild", "reconcile")
                        and published["status"] in {"UPDATED", "NO_CHANGE"}
                        and (data / "raw/pipeline/postgres_catalog/verified.json").is_file()):
                    from scripts import postgres_catalog
                    stage("postgres_catalog", lambda: postgres_catalog.synchronize(
                        postgres_catalog.blob.file_hash(postgres_catalog.blob.ROOT / postgres_catalog.HISTORY),
                        enrolled_data=data, scheduled=True))
            grant = data / "raw/financials/internal_display_grant.json"
            from .platform_data.private_store import DB_NAME
            private_db = data / "raw/platform" / DB_NAME
            if grant.is_file() or private_db.is_file():
                from .platform_data.research import sync as sync_research
                local_research = stage("research_database", lambda: sync_research(data, private_db))
                if record.get("scheduler_invocation") and mode not in ("rebuild", "reconcile"):
                    if (local_research.get("status") in {"UPDATED","NO_CHANGE"} and local_research.get("release_id")
                            and (private_db.parent / "private_finance_cloud_receipt.json").is_file()):
                        from scripts import postgres_finance_facts
                        stage("private_finance", lambda: postgres_finance_facts.sync(data,local_research["release_id"]))
                    from scripts import team_finance_coverage
                    if (data / team_finance_coverage.RECEIPT).is_file():
                        stage("team_finance_coverage", lambda: team_finance_coverage.transfer(data, scheduled=True))
            if mode not in ("rebuild", "reconcile"):
                if record.get("scheduler_invocation"):
                    from scripts import private_data_archive, private_sbv, private_supplements
                    if (data / private_sbv.STATE).is_file():
                        stage("private_sbv", lambda: private_sbv.synchronize(data, scheduled=True))
                    if (data / private_data_archive.STATE).is_file():
                        archived = stage("private_data_archive", lambda: private_data_archive.synchronize(
                            data, apply=True, scheduled=True))
                        if archived["status"] in {"UPDATED", "NO_CHANGE"} and (data / private_supplements.STATE).is_file():
                            stage("private_supplements", lambda: private_supplements.synchronize(data, scheduled=True))
                def scheduled_sync():
                    plan_id = config.get("azure_approved_snapshot")
                    if not plan_id:
                        return {"status": "NOT_DUE", "reason": "No approved scheduled Azure transfer"}
                    if not approved_release:
                        return {"status": "BLOCKED", "reason": "Local quality gate is pending"}
                    from .data_collection import azure_sync
                    if not azure_sync.DIGEST.fullmatch(plan_id):
                        raise ValueError("Invalid approved Azure snapshot")
                    receipt = home / "azure" / (plan_id + ".json")
                    if summary(receipt).get("snapshot") == plan_id:
                        return {"status": "NO_CHANGE", "snapshot": plan_id}
                    limit = int(config.get("azure_max_bytes", 64 * 1024 ** 2))
                    if not 0 <= limit <= 64 * 1024 ** 2:
                        raise ValueError("Scheduled transfer exceeds the approved envelope")
                    with azure_sync.connect() as service:
                        transfer = publish_azure(data, service, plan_id, limit)
                    write_json(receipt, transfer)
                    return {"status": "UPDATED" if transfer["transfer_files_including_snapshot"] else "NO_CHANGE",
                            **transfer}
                stage("sync-azure", scheduled_sync)
            record["quota"] = meter.summary()
            record["quota"]["attempt"] = record["attempt"]
            record["attempts"] = {**record.get("attempts", {}), str(record["attempt"]): record["quota"]}
        record["status"] = ("FAILED" if any(s["status"] in RETRY for s in record["stages"].values())
                            else "PARTIAL" if queue else "COMPLETE")
        drive_stage = record["stages"].get("drive", {})
        record["resumable"] = (record["status"] == "FAILED" or drive_stage.get("status") == "PARTIAL"
                               or bool(drive_stage.get("retry_at")) or
                               (mode == "reconcile" and bool(record["stages"]["macro_api"].get("reconciliation"))))
        record["ended_at"] = stamp()
        save()
        return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("daily", "update", "backfill", "rebuild", "resume", "reconcile",
                                         "validate", "status", "sync-azure", "platform", "cloud-check", "cloud-fx",
                                         "cloud-release", "replay-staged-fx"))
    parser.add_argument("--data-dir", type=Path, default=macro.DATA)
    parser.add_argument("--request-budget", type=int)
    parser.add_argument("--published-snapshot", action="store_true")
    parser.add_argument("--offline", action="store_true", help="Azure plan without remote comparison")
    parser.add_argument("--apply", action="store_true", help="Apply an approved Azure transfer")
    parser.add_argument("--snapshot", help="Azure manifest SHA-256 for a restore plan or approved download")
    parser.add_argument("--dest", type=Path, help="Restore destination")
    parser.add_argument("--reuse-dir", type=Path, help="Reuse files from a verified earlier restore")
    parser.add_argument("--cost-reviewed", action="store_true")
    parser.add_argument("--max-bytes", type=int, default=64 * 1024 ** 2)
    parser.add_argument("--candidate-release", help="Approved public PostgreSQL release SHA-256")
    parser.add_argument("--expected-release", help="Approved predecessor SHA-256 for cloud-release")
    parser.add_argument("--checkpoint-file", type=Path, help="Private Norges staging receipt")
    parser.add_argument("--checkpoint-sha256", help="Trusted SHA-256 of the staging receipt")
    parser.add_argument("--staged-original", type=Path, help="Original staged SDMX CSV")
    args = parser.parse_args(argv)
    if args.mode != "replay-staged-fx" and any((args.checkpoint_file, args.checkpoint_sha256, args.staged_original)):
        parser.error("Staging receipt arguments apply only to replay-staged-fx")
    if (args.request_budget is not None and args.request_budget < 0) or args.max_bytes < 0:
        parser.error("Budgets must be nonnegative")
    try:
        result = execute(args)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        print(json.dumps({"status": "FAILED", "reason": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 1
    print(json.dumps(result, default=str, ensure_ascii=True, indent=2))
    return int(result.get("status") == "FAILED" or (args.mode == "cloud-release" and result.get("status") == "BLOCKED"))


if __name__ == "__main__":
    raise SystemExit(main())
