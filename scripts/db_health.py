"""Read-only health sample for the existing BIZMATH Azure PostgreSQL server."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from statistics import mean
from time import perf_counter
from urllib.parse import urlencode

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from cloud_postgres import Management, SERVER


GAUGES = (
    "cpu_percent", "memory_percent", "cpu_credits_remaining", "storage_used", "storage_free",
    "active_connections", "iops", "read_throughput", "write_throughput", "backup_storage_used",
    "disk_queue_depth", "disk_iops_consumed_percentage", "read_iops", "write_iops",
)
READ_PAGE = "SELECT code,period FROM bizmath.observations ORDER BY period DESC,code LIMIT 25"


def monitor(resource, managed, start, end, groups):
    metrics = {}
    for aggregation, names in groups:
        query = urlencode({"timespan": f"{start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}", "interval": "PT1M",
                           "metricnames": ",".join(names), "aggregation": aggregation,
                           "api-version": "2018-01-01"})
        url = resource + "/providers/Microsoft.Insights/metrics?" + query
        result = managed.request("GET", url)
        for item in result["value"]:
            name = item["name"]["value"]
            series = item.get("timeseries", [])
            if len(series) > 1:
                raise ValueError("Expected one server-level series without split dimensions")
            points = [p for p in (series[0]["data"] if series else [])
                      if any(p.get(k) is not None for k in ("average", "maximum", "total"))]
            summary = {"reported_unit": item["unit"], "samples": len(points)}
            if points:
                summary.update(first=points[0]["timeStamp"], last=points[-1]["timeStamp"])
                for key, op in (("minimum", min), ("maximum", max), ("average", mean), ("total", sum)):
                    values = [p[key] for p in points if p.get(key) is not None]
                    if values:
                        summary[key] = round(op(values), 6)
                        summary["last_" + key] = values[-1]
                        if key == "average":
                            summary["last_average_at"] = next(p["timeStamp"] for p in reversed(points)
                                                             if p.get("average") is not None)
            metrics[name] = summary
    return metrics


def reader(dsn):
    params = conninfo_to_dict(dsn)
    if (params.get("host") != SERVER + ".postgres.database.azure.com"
            or params.get("sslmode") != "verify-full" or params.get("user") != "bizmath_web"):
        raise ValueError("Use the configured TLS-verified Azure reader")
    return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=8,
                           options="-c default_transaction_read_only=on -c statement_timeout=4000")


def read_sample(dsn):
    with reader(dsn) as db:
        start = perf_counter()
        count = len(db.execute(READ_PAGE).fetchall())
        return {"rows": count, "client_round_trip_ms": round((perf_counter()-start)*1000, 2)}


def sql_metrics(dsn):
    with reader(dsn) as db:
        summary = db.execute("""
            SELECT pg_database_size(current_database()) AS database_bytes,
                current_setting('transaction_read_only') AS read_only,
                current_setting('max_connections')::integer AS max_connections,
                current_setting('autovacuum') AS autovacuum,
                (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()) AS sessions_in_database,
                (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                    AND state='active') AS visible_active_sessions,
                (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls,
                EXISTS(SELECT 1 FROM pg_extension WHERE extname='pg_stat_statements') AS pg_stat_statements
        """).fetchone()
        summary["tables"] = db.execute("""
            SELECT relname AS name, pg_total_relation_size(relid) AS total_bytes,
                pg_indexes_size(relid) AS index_bytes, n_live_tup AS estimated_live,
                n_dead_tup AS estimated_dead, seq_scan, idx_scan, autovacuum_count, autoanalyze_count
            FROM pg_stat_user_tables WHERE schemaname='bizmath' ORDER BY 1
        """).fetchall()
        summary["database_statistics"] = db.execute("""
            SELECT stats_reset,xact_commit,xact_rollback,deadlocks,temp_files,temp_bytes
            FROM pg_stat_database WHERE datname=current_database()
        """).fetchone()
        plan = db.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + READ_PAGE).fetchone()["QUERY PLAN"][0]
        summary["page_plan"] = {"server_execution_ms": plan["Execution Time"],
                                "planning_ms": plan["Planning Time"],
                                "shared_hit_blocks": plan["Plan"]["Shared Hit Blocks"],
                                "shared_read_blocks": plan["Plan"]["Shared Read Blocks"],
                                "plan_nodes": [x["Node Type"] for x in plan["Plan"].get("Plans", [])]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        summary["two_parallel_reader_samples"] = list(pool.map(read_sample, (dsn, dsn)))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = end-timedelta(days=1)
    managed = Management()
    store = managed.group + "/providers/Microsoft.Storage/storageAccounts/bizmathstorage2026"
    result = {"checked_at_utc": end.isoformat(), "window_start_utc": start.isoformat(),
              "sample_interval": "PT1M", "scope": "public release; read-only probes",
              "postgres_metrics": monitor(managed.server, managed, start, end, [
                  ("Average,Minimum,Maximum", GAUGES),
                  ("Total", ("connections_failed", "connections_succeeded")),
                  ("Maximum", ("longest_query_time_sec",))]),
              "storage_account_metrics": monitor(store, managed, start, end, [
                  ("Total", ("Transactions", "Ingress", "Egress"))]),
              "database": sql_metrics(os.environ["BIZMATH_POSTGRES_READ_DSN"])}
    text = json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
