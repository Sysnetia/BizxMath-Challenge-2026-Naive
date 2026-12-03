"""Render the single approved next-fixing run and its recovery steps, offline.

Run with python -m scripts.postgres_fx_trial --help. Keep the rendered JSON in the
private operator directory until cleanup has been verified. Each ARM entry names a
resource URL, method and body for az rest. Use them only after the preflight.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import math
from pathlib import Path
import uuid

from scripts.postgres_blob_trial import RELEASE
from src.data_collection.pg_release_package import build, FX, MAX_TRANSFER
from src.platform_data.etl import PUBLIC_FILES, DIGEST, canonical, digest

READ = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read"
ACCOUNT = "bizmathstorage2026"
GROUP = "rg-bizmath"


def eligible(package):
    env = package["envelope"]
    rows = env["changes"]["observations"]
    if env["predecessor"] != RELEASE or env["candidate"] == RELEASE or len(rows) != 1:
        raise ValueError("Waiting for the first approved fixing after the December 3 release")
    delta = rows[0]
    ind = env["changes"]["indicators"]
    if (delta["before"] is not None or delta["row"]["code"] != FX or
            date.fromisoformat(delta["row"]["period"]) <= date(2026, 12, 3) or
            len(ind) != 1 or ind[0]["before"]["latest_reference_period"] != "2026-12-03" or
            ind[0]["row"]["latest_reference_period"] != delta["row"]["period"]):
        raise ValueError("One new fixing and its matching indicator date are required")


def window(run_at, now, telemetry, maximum_usd):
    if run_at.tzinfo is None or run_at.utcoffset() != timedelta(0) or run_at.second or run_at.microsecond:
        raise ValueError("Provide a UTC run minute")
    if not now + timedelta(minutes=2) <= run_at <= now + timedelta(minutes=15):
        raise ValueError("Choose a UTC minute 2–15 minutes ahead of preflight")
    if not maximum_usd.is_finite() or not 0 < maximum_usd <= Decimal("0.10"):
        raise ValueError("The incremental cost estimate must fit the approved USD 0.10 ceiling")
    # db_health.py wraps server observations in postgres_metrics. Its last_average_at
    # identifies the sampled value even when the last bucket contains only a maximum.
    full_report = "postgres_metrics" in telemetry
    metrics = telemetry["postgres_metrics"] if full_report else telemetry
    values = {}
    for key in ("cpu_percent", "memory_percent", "cpu_credits_remaining"):
        metric = metrics.get(key) or {}
        value = metric.get("last_average" if full_report else "latest")
        measured_at = metric.get("last_average_at" if full_report else "last")
        if type(value) not in (float, int) or not math.isfinite(value) or not isinstance(measured_at, str):
            raise ValueError("Fresh numeric CPU, memory and credit samples are required")
        stamp = datetime.fromisoformat(measured_at)
        if stamp.tzinfo is None or not timedelta(0) <= now - stamp <= timedelta(minutes=10):
            raise ValueError("Obtain fresh CPU, memory and credit metrics from the target server")
        values[key] = value
    # Conservative operating thresholds for the existing single-vCore B1ms canary.
    if not (0 <= values["cpu_percent"] <= 50 and 0 <= values["memory_percent"] <= 75
            and values["cpu_credits_remaining"] >= 5):
        raise ValueError("Defer until CPU is at most 50%, memory at most 75% and at least 5 credits remain")


def role_plan(package, subscription, principal, expires):
    storage = f"/subscriptions/{subscription}/resourceGroups/{GROUP}/providers/Microsoft.Storage/storageAccounts/{ACCOUNT}"
    group = storage.partition("/providers/")[0]
    trial = package["package_sha256"]
    role = str(uuid.uuid5(uuid.NAMESPACE_URL, storage + "/" + trial + "/fx-role"))
    role_path = f"{group}/providers/Microsoft.Authorization/roleDefinitions/{role}"
    objects = {c: [] for c in ("metadata", "processed")}
    for name in PUBLIC_FILES:
        objects[name.split("/", 1)[0]].append("macro-industry/objects/" + package["envelope"]["inputs"][name])
    objects["metadata"].append(f"macro-industry/pg-release-v1/{trial}.json")
    if sum(len(set(paths)) for paths in objects.values()) != 9:
        raise ValueError("Expected nine distinct release objects")
    assignments = []
    for container, paths in objects.items():
        scope = storage + "/blobServices/default/containers/" + container
        ident = uuid.uuid5(uuid.NAMESPACE_URL, scope + "/" + trial + "/" + str(principal))
        matches = " OR ".join(f"(@Resource[Microsoft.Storage/storageAccounts/blobServices/containers/blobs:path] StringEquals '{p}')" for p in sorted(paths))
        condition = (f"(ActionMatches{{'{READ}'}} AND !(SubOperationMatches{{'Blob.List'}}) AND "
                     f"@Environment[UtcNow] DateTimeLessThan '{expires}' AND ({matches}))")
        assignments.append({
            "resource": scope + "/providers/Microsoft.Authorization/roleAssignments/" + str(ident),
            "body": {"properties": {"roleDefinitionId": role_path, "principalId": str(principal),
                     "principalType": "ServicePrincipal", "conditionVersion": "2.0", "condition": condition}}})
    definition = {"resource": role_path, "body": {"properties": {
        "roleName": "bizmath-fx-once-" + trial[:16], "type": "CustomRole", "assignableScopes": [group],
        "permissions": [{"actions": [], "notActions": [], "dataActions": [READ], "notDataActions": []}]}}}
    return definition, assignments


def render(package, subscription, principal, run_at, now, telemetry, maximum_usd):
    eligible(package)
    env = package["envelope"]
    payload = canonical(env).encode()
    if (digest(payload) != package["package_sha256"] or len(payload) != package["package_bytes"]
            or package["candidate_release"] != env["candidate"] or package["expected_release"] != env["predecessor"]
            or not DIGEST.fullmatch(env["candidate"]) or set(env["sizes"]) != set(PUBLIC_FILES)
            or any(not DIGEST.fullmatch(env["inputs"][n]) or type(env["sizes"][n]) is not int or env["sizes"][n] <= 0
                   for n in PUBLIC_FILES)):
        raise ValueError("Unpinned package contents")
    window(run_at, now, telemetry, maximum_usd)
    pin = package["package_sha256"]
    expires = (run_at + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    starts = run_at.isoformat()
    job = "bizmath_fx_" + pin[:24]
    function = f"bizmath_fx_worker.{job}"
    attempts = function + "_attempts"
    predecessor, candidate = package["expected_release"], package["candidate_release"]
    size = package["package_bytes"]
    total = size + sum(package["envelope"]["sizes"].values())
    if total > MAX_TRANSFER:
        raise ValueError("Transfer budget exceeded")
    definition, assignments = role_plan(package, subscription, principal, expires)
    target = f"{run_at.minute} {run_at.hour} {run_at.day} {run_at.month} *"

    # SQL constants below derive only from reviewed hashes, an integer byte count and parsed UTC dates.
    arm_sql = f"""BEGIN;
SET LOCAL lock_timeout = '3s';
DO $preflight$ BEGIN
 IF current_database() <> 'bizmath' OR current_setting('cron.database_name',true) IS DISTINCT FROM 'bizmath'
 OR coalesce(current_setting('cron.timezone',true),'GMT') NOT IN ('GMT','UTC')
 OR current_setting('azure_storage.public_account_access',true) IS DISTINCT FROM 'off'
 OR NOT EXISTS (SELECT FROM pg_extension WHERE extname='azure_storage' AND extversion='1.10')
 OR NOT EXISTS (SELECT FROM pg_extension WHERE extname='pg_cron')
 OR EXISTS (SELECT FROM pg_settings WHERE pending_restart)
 OR clock_timestamp() >= '{starts}'::timestamptz
 OR (SELECT release_id FROM bizmath.releases ORDER BY seq DESC LIMIT 1) IS DISTINCT FROM '{predecessor}'
 OR EXISTS (SELECT FROM bizmath_fx_worker.approval)
 OR EXISTS (SELECT FROM bizmath_fx_worker.receipts WHERE package_sha256='{pin}')
 OR EXISTS (SELECT FROM azure_storage.account_list() WHERE account_name='{ACCOUNT}')
 OR EXISTS (SELECT FROM cron.job WHERE username='bizmath_fx_cron' OR jobname='{job}')
 THEN RAISE EXCEPTION 'Trial preflight or time window differs'; END IF;
END $preflight$;
CREATE TABLE IF NOT EXISTS bizmath_fx_worker.one_shot_trials (
 predecessor text PRIMARY KEY, candidate text NOT NULL, package_sha256 text NOT NULL, expires_at timestamptz NOT NULL
);
-- Persists on arming even if the subsequent worker fails or the supervising client disconnects.
INSERT INTO bizmath_fx_worker.one_shot_trials VALUES ('{predecessor}','{candidate}','{pin}','{expires}');
-- nextval consumes a slot even on failure, cancellation, or a rolled-back transaction.
CREATE SEQUENCE {attempts} MINVALUE 0 MAXVALUE 1 START 1 CACHE 1 NO CYCLE;
SELECT azure_storage.account_add(azure_storage.account_options_managed_identity('{ACCOUNT}','blob'));
SELECT azure_storage.account_user_add('{ACCOUNT}','bizmath_fx_executor'::regrole);
INSERT INTO bizmath_fx_worker.approval VALUES(true,'{pin}',{size},'{predecessor}','{candidate}');
CREATE FUNCTION {function}() RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $gate$ BEGIN
 LOCK TABLE bizmath_fx_worker.approval IN SHARE MODE;
 IF clock_timestamp() NOT BETWEEN '{starts}'::timestamptz AND '{expires}'::timestamptz
 OR NOT EXISTS (SELECT FROM bizmath_fx_worker.approval WHERE slot AND package_sha256='{pin}'
   AND package_bytes={size} AND expected_release='{predecessor}' AND candidate_release='{candidate}')
 THEN RAISE EXCEPTION 'Approval expired or changed'; END IF;
 IF NOT EXISTS (SELECT FROM bizmath_fx_worker.receipts WHERE package_sha256='{pin}' AND release_id='{candidate}') THEN
   PERFORM nextval('{attempts}'::regclass);
 END IF;
 RETURN bizmath_fx_worker.promote();
END $gate$;
REVOKE ALL ON FUNCTION {function}() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION bizmath_fx_worker.promote() FROM bizmath_fx_cron;
GRANT EXECUTE ON FUNCTION {function}() TO bizmath_fx_cron;
GRANT USAGE ON SCHEMA cron TO bizmath_fx_cron;
ALTER ROLE bizmath_fx_cron CONNECTION LIMIT 1;
ALTER ROLE bizmath_fx_cron IN DATABASE bizmath SET statement_timeout='45s';
ALTER ROLE bizmath_fx_cron IN DATABASE bizmath SET lock_timeout='3s';
ALTER ROLE bizmath_fx_cron IN DATABASE bizmath SET work_mem='4MB';
SET LOCAL ROLE bizmath_fx_cron;
SELECT cron.schedule('{job}','{target}',$command$DO $once$ BEGIN
 PERFORM cron.unschedule('{job}'::text);
 IF clock_timestamp() BETWEEN '{starts}'::timestamptz AND '{expires}'::timestamptz THEN
   BEGIN
     IF {function}() IS DISTINCT FROM 'UPDATED' THEN RAISE EXCEPTION 'Expected a new release'; END IF;
     IF {function}() IS DISTINCT FROM 'NO_CHANGE' THEN RAISE EXCEPTION 'Receipt replay failed'; END IF;
   EXCEPTION WHEN OTHERS THEN RAISE WARNING 'FX promotion rolled back (SQLSTATE %)',SQLSTATE;
   END;
 END IF;
END $once$;$command$);
COMMIT;"""
    cleanup_sql = f"""BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL ROLE bizmath_fx_cron;
SELECT cron.unschedule(jobid) FROM cron.job WHERE jobname='{job}' AND username=current_user;
RESET ROLE;
DELETE FROM bizmath_fx_worker.approval WHERE package_sha256='{pin}' AND candidate_release='{candidate}';
DROP FUNCTION IF EXISTS {function}();
DROP SEQUENCE IF EXISTS {attempts};
ALTER ROLE bizmath_fx_cron NOLOGIN;
REVOKE USAGE ON SCHEMA cron FROM bizmath_fx_cron;
DO $cleanup$ BEGIN
 IF EXISTS (SELECT FROM azure_storage.account_list() WHERE account_name='{ACCOUNT}' AND
     'bizmath_fx_executor'::regrole=ANY(allowed_users)) THEN
   PERFORM azure_storage.account_user_remove('{ACCOUNT}','bizmath_fx_executor'::regrole);
 END IF;
 IF EXISTS (SELECT FROM azure_storage.account_list() WHERE account_name='{ACCOUNT}' AND
     auth_type::text='managed-identity' AND coalesce(cardinality(allowed_users),0)=0) THEN
   PERFORM azure_storage.account_remove('{ACCOUNT}');
 END IF;
END $cleanup$;
COMMIT;"""
    return {
        "status": "OPERATOR_PLAN", "release": candidate, "predecessor": predecessor, "package_sha256": pin,
        "fixing": package["envelope"]["changes"]["observations"][0]["row"]["period"],
        "run_at": starts, "expires": expires, "full_package_reads_planned": 1, "full_package_reads_limit": 2,
        "package_bytes_per_read": total, "maximum_incremental_usd": "0.10", "reviewed_estimate_usd": str(maximum_usd),
        "review_order": [
            "Save this plan outside Git before making changes. Verify its subscription and principal against the existing "
            "bizmath-postgres system-assigned identity, the B1ms server, and the private bizmathstorage2026 account in rg-bizmath.",
            "Check that the normal backup and Windows scheduler are healthy. Verify the 9 immutable objects with "
            "pg_release_package --remote-plan. Require zero missing objects. Confirm the quoted incremental cost covers "
            "all operations and any egress; stop if the ceiling or fresh server telemetry cannot be established.",
            "Confirm the principal has no inherited, group, Azure RBAC or ACL access that bypasses the new conditions. "
            "Confirm the planned role and both assignment IDs are absent. Record the baseline and register cleanup with the operator.",
            "Use a new, dedicated LOGIN bizmath_fx_cron with no shared credentials and a NOLOGIN bizmath_fx_executor. "
            "Install the reviewed scripts/postgres_fx_worker_v1.sql once if absent. Check worker and migration fingerprints. "
            "Ensure the operator can SET ROLE bizmath_fx_cron and it can start pg_cron sessions using existing authentication.",
            "PUT the role definition then both assignments via ARM at api-version=2022-04-01. GET all three and compare "
            "their scope, principal, permitted actions, condition and expiry exactly. Use existing authenticated tools.",
            "Run arm_sql on the existing verified-TLS operator connection. Record the job ID. Watch until completion or expiry. "
            "Require a matching receipt, new release journal row and API/SSE event. A successful cron status alone is insufficient.",
            "Run cleanup_sql on success, failure, timeout or interruption; if arming never committed, first confirm whether "
            "its SQL state exists. Remove each Azure assignment by its recorded ID, then remove the role after checking for "
            "other consumers. Verify absence of the trial job, active login, account registration and both assignments. "
            "Archive pre/post CPU, credits, API health, release and billing evidence in the private operator directory."
        ],
        "arm_api_version": "2022-04-01", "role_definition": definition, "assignments": assignments,
        "cleanup_arm_delete_order": [a["resource"] for a in assignments] + [definition["resource"]],
        "arm_sql": arm_sql, "cleanup_sql": cleanup_sql,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--previous-data", type=Path, required=True)
    p.add_argument("--candidate-data", type=Path, required=True)
    p.add_argument("--snapshot-manifest", type=Path, required=True)
    p.add_argument("--package-dir", type=Path, required=True)
    p.add_argument("--subscription", type=uuid.UUID, required=True)
    p.add_argument("--server-principal", type=uuid.UUID, required=True)
    p.add_argument("--run-at", type=datetime.fromisoformat, required=True, help="UTC minute with offset")
    p.add_argument("--metrics", type=Path, required=True, help="Current scripts/db_health.py JSON, or {last,latest} samples per metric")
    p.add_argument("--estimated-usd", type=Decimal, required=True)
    p.add_argument("--plan-file", type=Path, required=True, help="Fresh private JSON file for execution and cleanup")
    args = p.parse_args()
    package = build(args.previous_data,args.candidate_data,args.snapshot_manifest.read_bytes(),args.package_dir)
    plan = render(package,args.subscription,args.server_principal,args.run_at,datetime.now(timezone.utc),
                  json.loads(args.metrics.read_bytes()),args.estimated_usd)
    with args.plan_file.open("x",encoding="utf8") as stream:
        json.dump(plan, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print("Operator plan saved. Azure and PostgreSQL were not contacted.")


if __name__ == "__main__":
    main()
