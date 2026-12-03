"""Plan or provision the approved B1ms server. No secret is passed on a CLI argument."""
import argparse
import ipaddress
import os
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit

import requests
from azure.identity import AzureCliCredential


GROUP = "rg-bizmath"
REGION = "malaysiawest"
SERVER = "bizmath-postgres"
ADMIN = "bizmathadmin"
VERSION = "2024-08-01"
ARM = "https://management.azure.com"


def admin_password():
    supplied = os.environ.get("BIZMATH_PG_ADMIN_PASSWORD")
    if supplied:
        return supplied
    if os.name != "nt":
        raise ValueError("Supply BIZMATH_PG_ADMIN_PASSWORD through the protected runtime")
    # Export-Clixml encrypts the secure string using DPAPI for this Windows user.
    code = """
    $ErrorActionPreference='Stop'
    $dir=Join-Path $env:USERPROFILE '.bizmath/cloud'
    [IO.Directory]::CreateDirectory($dir) | Out-Null
    $file=Join-Path $dir 'bizmath-postgres-admin.clixml'
    if (!(Test-Path -LiteralPath $file)) {
      $random=New-Object byte[] 48
      $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
      try { $rng.GetBytes($random) } finally { $rng.Dispose() }
      $password=ConvertTo-SecureString ('Az8!'+[Convert]::ToBase64String($random)) -AsPlainText -Force
      $credential=New-Object Management.Automation.PSCredential('bizmathadmin',$password)
      $credential | Export-Clixml -LiteralPath $file -NoClobber
    }
    (Import-Clixml -LiteralPath $file).GetNetworkCredential().Password
    """
    return subprocess.run([shutil.which("pwsh") or "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code],
                          capture_output=True, text=True, check=True).stdout.strip()


class Management:
    def __init__(self):
        self.credential = AzureCliCredential()
        cli = shutil.which("az")
        if not cli:
            raise ValueError("Azure CLI is required")
        self.subscription = subprocess.check_output([cli, "account", "show", "--query", "id", "-o", "tsv"],
                                                    text=True).strip()
        self.root = f"{ARM}/subscriptions/{self.subscription}"
        self.group = self.root + f"/resourceGroups/{GROUP}"
        self.server = self.group + f"/providers/Microsoft.DBforPostgreSQL/flexibleServers/{SERVER}"

    def request(self, method, url, *, body=None, version=VERSION, missing_ok=False):
        if urlsplit(url).hostname != "management.azure.com" or not url.startswith(self.root + "/") and url != self.root:
            raise ValueError("ARM request outside the selected subscription")
        token = self.credential.get_token(ARM + "/.default").token
        r = requests.request(method, url, params={"api-version": version} if "?" not in url else None,
                             headers={"Authorization": "Bearer " + token}, json=body,
                             allow_redirects=False, timeout=(8, 40))
        if r.status_code == 404 and missing_ok:
            return None
        if r.status_code not in (200, 201, 202, 204):
            try:
                err = r.json().get("error", {})
                code = re.sub(r"[^A-Za-z0-9_.-]", "", str(err.get("code", "")))
                details = [str(d.get("code", "")) for d in err.get("details", [])]
            except ValueError:
                code, details = "", []
            raise RuntimeError(f"ARM {method} returned {r.status_code} {code} {details}")
        if r.status_code == 202:
            status = r.headers.get("Azure-AsyncOperation") or r.headers.get("Location")
            if not status:
                raise RuntimeError("ARM accepted the request without a polling location")
            for _ in range(90):
                time.sleep(10)
                state = self.request("GET", status).get("status")
                if state == "Succeeded":
                    return {}
                if state not in ("InProgress", "Running", "Accepted", "Creating", "Updating"):
                    raise RuntimeError(f"Azure operation ended with status {state}")
            raise RuntimeError("Azure operation remains pending after 15 minutes; inspect before retry")
        return r.json() if r.content else {}


def provision(ip):
    mgmt = Management()
    sub = mgmt.request("GET", mgmt.root, version="2022-12-01")
    policies = sub["subscriptionPolicies"]
    if (sub["state"] != "Enabled" or policies.get("spendingLimit") != "On"
            or not policies.get("quotaId", "").startswith("AzureForStudents")):
        raise ValueError("Expected enabled Azure for Students subscription with its spending limit on")
    provider = mgmt.request("GET", mgmt.root + "/providers/Microsoft.DBforPostgreSQL", version="2021-04-01")
    if provider["registrationState"] != "Registered":
        raise ValueError("Microsoft.DBforPostgreSQL must finish registration before provisioning")
    existing = mgmt.request("GET", mgmt.server, missing_ok=True)
    if not existing:
        mgmt.request("PUT", mgmt.server, body={
            "location": REGION, "sku": {"name": "Standard_B1ms", "tier": "Burstable"},
            "tags": {"application": "BIZMATH", "workload": "central-database"},
            "properties": {
                "version": "16", "createMode": "Create", "administratorLogin": ADMIN,
                "administratorLoginPassword": admin_password(),
                "storage": {"storageSizeGB": 32, "autoGrow": "Disabled", "type": "Premium_LRS"},
                "backup": {"backupRetentionDays": 7, "geoRedundantBackup": "Disabled"},
                "highAvailability": {"mode": "Disabled"}, "network": {"publicNetworkAccess": "Enabled"},
                "authConfig": {"passwordAuth": "Enabled", "activeDirectoryAuth": "Disabled"},
            }})
    server = mgmt.request("GET", mgmt.server)
    p = server["properties"]
    if (server.get("tags", {}).get("application"), server["location"].replace(" ", "").lower(), server["sku"]["name"],
        p["storage"]["storageSizeGB"], p["storage"]["autoGrow"], p["highAvailability"]["mode"],
        p["backup"]["backupRetentionDays"], p["backup"]["geoRedundantBackup"], p["administratorLogin"],
        p["state"]) != ("BIZMATH", REGION, "Standard_B1ms", 32, "Disabled", "Disabled", 7, "Disabled", ADMIN, "Ready"):
        raise ValueError("Inspect existing server ownership, readiness and capacity before continuing")
    rules = mgmt.request("GET", mgmt.server + "/firewallRules")["value"]
    rule = mgmt.server + "/firewallRules/operator-single-ip"
    for item in rules:
        if (item["name"], item["properties"]["startIpAddress"], item["properties"]["endIpAddress"]) != (
                "operator-single-ip", ip, ip):
            raise ValueError("Existing firewall rules differ from the approved operator rule")
    if not rules:
        mgmt.request("PUT", rule, body={"properties": {"startIpAddress": ip, "endIpAddress": ip}})
    database = mgmt.server + "/databases/bizmath"
    if not mgmt.request("GET", database, missing_ok=True):
        mgmt.request("PUT", database, body={"properties": {"charset": "UTF8", "collation": "en_US.utf8"}})
    tls = mgmt.request("GET", mgmt.server + "/configurations/require_secure_transport")
    if tls["properties"]["value"].lower() != "on":
        raise ValueError("Expected TLS enforcement on provisioned server")
    print("Verified B1ms 32 GiB, 7-day local backups, one operator firewall rule, TLS and bizmath database.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--apply", action="store_true")
    cli.add_argument("--cost-reviewed", action="store_true")
    cli.add_argument("--operator-ip", help="One globally routable IPv4 address; defaults to detected operator egress")
    args = cli.parse_args()
    if not args.apply:
        print(f"Plan: {GROUP}/{SERVER}, {REGION}, B1ms 32 GiB, backup 7 days, HA off, operator /32; no Azure writes.")
        return
    if not args.cost_reviewed:
        cli.error("Approval for the monthly PostgreSQL cost is required")
    ip = ipaddress.ip_address(args.operator_ip or requests.get("https://checkip.amazonaws.com", timeout=10).text.strip())
    if ip.version != 4 or not ip.is_global:
        cli.error("Specify a single public operator IPv4 address")
    provision(str(ip))


if __name__ == "__main__":
    main()
