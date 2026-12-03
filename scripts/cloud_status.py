"""Read-only Azure audit, with public operational fields and retail USD estimates."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import requests

from cloud_postgres import GROUP, Management, REGION

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.data_collection import azure_sync
from src.data_collection.cloud_jobs import check_snapshot


def rates(service):
    query = f"armRegionName eq '{REGION}' and serviceName eq '{service}' and priceType eq 'Consumption'"
    r = requests.get("https://prices.azure.com/api/retail/prices", params={"$filter": query}, timeout=(6, 18))
    r.raise_for_status()
    result = r.json()
    if result.get("NextPageLink"):
        raise RuntimeError("Price catalog exceeded the expected single page; review before quoting")
    return {(i["productName"], i["meterName"]): i["retailPrice"] for i in result["Items"]
            if i["currencyCode"] == "USD" and i.get("tierMinimumUnits", 0) == 0}


def status(include_cost=False):
    mgmt = Management()
    def api(route, version, **kwargs):
        return mgmt.request("GET", mgmt.root + route, version=version, **kwargs)
    sub = api("", "2022-12-01")
    resources = api("/resources", "2021-04-01")
    if resources.get("nextLink"):
        raise ValueError("Resource inventory exceeded audit page")
    names = ("Microsoft.DBforPostgreSQL", "Microsoft.App", "Microsoft.Storage", "Microsoft.Network",
             "Microsoft.OperationalInsights", "Microsoft.ContainerRegistry")
    providers = {key: api("/providers/" + key, "2021-04-01")["registrationState"] for key in names}
    policy = api("/providers/Microsoft.Authorization/policyAssignments", "2023-04-01")
    allowed = sorted({loc for item in policy["value"] for loc in item["properties"].get(
        "parameters", {}).get("listOfAllowedLocations", {}).get("value", [])})
    pg_quota = api("/providers/Microsoft.DBforPostgreSQL/locations/" + REGION +
                   "/resourceType/flexibleServers/usages", "2025-08-01")["value"]
    aca = api("/providers/Microsoft.App/locations/" + REGION + "/usages", "2024-03-01")["value"]
    storage = mgmt.group + "/providers/Microsoft.Storage/storageAccounts/bizmathstorage2026"
    config = mgmt.request("GET", storage, version="2023-05-01")["properties"]
    service_config = mgmt.request("GET", storage + "/blobServices/default", version="2023-05-01")["properties"]
    budgets = api("/providers/Microsoft.Consumption/budgets", "2024-08-01")["value"]
    cost = {"status": "NOT_REQUESTED", "rows": None}
    if include_cost:
        try:
            report = mgmt.request("POST", mgmt.root + "/providers/Microsoft.CostManagement/query", version="2023-11-01",
                                  body={"type": "ActualCost", "timeframe": "MonthToDate", "dataset": {"granularity": "None",
                                        "aggregation": {"totalCost": {"name": "PreTaxCost", "function": "Sum"}}}})
            cost = {"status": "RECEIVED", "rows": report["properties"]["rows"]}
        except RuntimeError as error:
            cost["status"] = str(error)
    database = mgmt.request("GET", mgmt.server, missing_ok=True)
    server = None
    if database:
        p = database["properties"]
        fw = mgmt.request("GET", mgmt.server + "/firewallRules")["value"]
        dbs = mgmt.request("GET", mgmt.server + "/databases")["value"]
        secure = mgmt.request("GET", mgmt.server + "/configurations/require_secure_transport")
        server = {"name": database["name"], "database_exists": any(x["name"] == "bizmath" for x in dbs),
                  "version": p["version"], "state": p["state"], "sku": database["sku"]["name"],
                  "storage_gib": p["storage"]["storageSizeGB"], "autogrow": p["storage"]["autoGrow"],
                  "backup_days": p["backup"]["backupRetentionDays"], "geo_backup": p["backup"]["geoRedundantBackup"],
                  "ha": p["highAvailability"]["mode"], "secure_transport": secure["properties"]["value"],
                  "firewall_rules": len(fw), "single_ip_rules": sum(
                      x["properties"]["startIpAddress"] == x["properties"]["endIpAddress"]
                      and x["properties"]["startIpAddress"] != "0.0.0.0" for x in fw)}
    pg_rates = rates("Azure Database for PostgreSQL")
    ca_rates = rates("Azure Container Apps")
    hour = pg_rates[("Azure Database for PostgreSQL Flexible Server Burstable BS Series Compute", "B1MS")]
    gb = pg_rates[("Azure Database for PostgreSQL Flex Server Storage", "Storage Data Stored")]
    backup = pg_rates[("Azure Database for PostgreSQL Flexible Server Backup Storage", "Backup Storage LRS Data Stored")]
    with azure_sync.connect() as blob_service:
        release = check_snapshot(blob_service, json.loads((ROOT / "data/metadata/azure_publication.json").read_bytes()))
    return {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "region": REGION,
            "subscription": {"name": sub["displayName"], "state": sub["state"],
                             "offer": sub["subscriptionPolicies"]["quotaId"],
                             "spending_limit": sub["subscriptionPolicies"]["spendingLimit"]},
            "resources": dict(Counter(x["type"] for x in resources["value"])),
            "providers": providers, "allowed_deployment_regions": allowed,
            "postgres_quota": [{"meter": v["name"]["value"], "used": v["currentValue"], "limit": v["limit"]}
                               for v in pg_quota],
            "container_apps_quota": {v["name"]["value"]: {"used": v["currentValue"], "limit": v["limit"]} for v in aca},
            "budget_count": len(budgets), "actual_cost_month_to_date": cost,
            "account_credit": None, "account_grant_expiry": None, "postgres": server,
            "retail_usd": {"b1ms_hour": hour, "storage_gb_month": gb, "excess_backup_gb_month": backup,
                           "pg_730h_32gb_before_grants": round(730 * hour + 32 * gb, 4),
                           "aca_vcpu_second": ca_rates[("Azure Container Apps", "Standard vCPU Active Usage")],
                           "aca_gib_second": ca_rates[("Azure Container Apps", "Standard Memory Active Usage")]},
            "blob": {"private_containers_checked": list(azure_sync.CONTAINERS), "tls": config.get("minimumTlsVersion"),
                     "shared_key": config.get("allowSharedKeyAccess"), "public_containers": config.get("allowBlobPublicAccess"),
                     "blob_soft_delete_days": service_config["deleteRetentionPolicy"]["days"],
                     "container_soft_delete_days": service_config["containerDeleteRetentionPolicy"]["days"],
                     "native_versioning": service_config.get("isVersioningEnabled"), "release": release}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--include-cost", action="store_true", help="Perform one Cost Management query")
    args = parser.parse_args()
    data = json.dumps(status(args.include_cost), indent=2, ensure_ascii=True) + "\n"
    if args.output:
        args.output.write_text(data, encoding="utf8")
    else:
        print(data, end="")
