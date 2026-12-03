"""Public presentation metadata from the release's checksum-pinned inputs."""
import csv
import hashlib
import io
import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

INVENTORY = "metadata/indicator_inventory.csv"
MONITOR = "metadata/series_freshness.csv"
PERIOD = re.compile(r"\d{4}(?:-Q[1-4]|-\d{2}(?:-\d{2})?)?")

@lru_cache(maxsize=8)
def _verified_rows(root, name, sha, key):
    if not sha or not re.fullmatch(r"[a-f0-9]{64}", sha):
        return {}
    for path in (root / name, root / "raw/pipeline/objects" / sha):
        if not path.is_file():
            continue
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() == sha:
            return {row[key]: row for row in csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))}
    return {}

def evidence_for_release(db, data_dir):
    row = db.execute("SELECT inputs_json FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
    hashes = json.loads(row[0]) if row else {}
    root = Path(data_dir)
    return (_verified_rows(root, INVENTORY, hashes.get(INVENTORY), "Indicator Code"),
            _verified_rows(root, MONITOR, hashes.get(MONITOR), "code"))

def missed_update_deadline(audit, checked):
    # Only an explicit ingestion deadline for this known publication can establish
    # a missed SLA. A local staleness threshold measures the age of the series.
    try:
        deadline = datetime.fromisoformat(audit["update_due_at"])
        attempted = datetime.fromisoformat(audit.get("last_attempt") or checked)
    except (KeyError, TypeError, ValueError):
        return False
    return bool(deadline.tzinfo and attempted.tzinfo and attempted >= deadline)


def publication_metadata(item, inventory, monitor):
    latest = item["latest_reference_period"]
    code = item["code"]
    inv = inventory.get(code, {})
    audit = monitor.get(code, {})
    checked = inv.get("Last Successful Fetch") or audit.get("last_successful_fetch") or None
    # Some inventories contain observed research bounds without a verified source extent.
    source_latest = inv.get("Source Latest Available Period") if inv.get("Full Historical Backfill") == "VERIFIED" else None
    gaps = []
    if source_latest and inv.get("Coverage Basis") == "Published native period axis":
        first = inv.get("Source Earliest Available Period") or ""
        gaps = sorted({p for p in audit.get("missing_periods", "").split()
                       if PERIOD.fullmatch(p) and first <= p < source_latest})
    poll = audit.get("last_poll_result")
    # Neither a stale age threshold nor an unsuccessful request establishes a missed publication.
    status = "UNVERIFIED"
    if inv.get("Rights Status") == "RIGHTS_BLOCKED" or inv.get("Source Review Status") == "RIGHTS_BLOCKED":
        status = "RIGHTS_BLOCKED"
    elif checked and source_latest and latest and source_latest > latest and poll in {"FAILED", "SCHEMA_CHANGED"}:
        status = "UPDATE_FAILED" if missed_update_deadline(audit, checked) else "PUBLISHED_PENDING"
    elif checked and source_latest and latest and source_latest > latest:
        status = "PUBLISHED_PENDING"
    elif gaps:
        status = "HISTORICAL_GAP"
    elif checked and latest and latest == source_latest:
        status = "UP_TO_DATE"
    elif audit.get("expected_next_release") and audit.get("as_of"):
        due = audit["expected_next_release"][:10]
        as_of = audit["as_of"]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            if due > as_of:
                status = "NOT_DUE"
            elif due < as_of and checked and checked[:10] >= due and poll == "NO_NEW_DATA":
                status = "SOURCE_DELAYED"
    return {"publication_status": status, "source_latest_period": source_latest or None,
            "checked_at": checked, "updated_at": audit.get("last_new_observation") or None,
            "published_at": audit.get("latest_publication_date") or None,
            "historical_gap_periods": gaps, "assessment_as_of": audit.get("as_of") or None,
            "last_collection_result": poll or None}
