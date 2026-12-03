"""Operator preflight for the existing single-address PostgreSQL firewall rule."""
import argparse
import ipaddress
import json
import shutil
import socket
import subprocess
import sys
import uuid
from urllib.error import URLError
from urllib.request import urlopen

GROUP = "rg-bizmath"
SERVER = "bizmath-postgres"
RULE = "operator-single-ip"
HOST = SERVER + ".postgres.database.azure.com"
LOOKUPS = ("https://api4.ipify.org", "https://checkip.amazonaws.com")


def public_ipv4(value):
    address = ipaddress.IPv4Address(value.strip())
    if not address.is_global or address.is_multicast:
        raise ValueError("Expected one public IPv4 address")
    return str(address)


def observed(url):
    with urlopen(url, timeout=6) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("IP service did not use HTTPS")
        return public_ipv4(response.read(65).decode("ascii"))


def firewall(action, *args):
    az = shutil.which("az")
    if not az:
        raise RuntimeError("Azure CLI unavailable")
    command = [az, "postgres", "flexible-server", "firewall-rule", action, "--resource-group", GROUP,
               "--server-name", SERVER, "--name", RULE, "--only-show-errors", "--output", "json", *args]
    proc = subprocess.run(command, capture_output=True, timeout=35, check=False)
    if proc.returncode:
        raise RuntimeError("Azure CLI could not " + action + " the operator rule in the current session")
    return json.loads(proc.stdout)


def address_of(rule):
    if rule["name"] != RULE or rule["startIpAddress"] != rule["endIpAddress"]:
        raise ValueError("Existing rule is not the operator's single-address rule")
    return public_ipv4(rule["startIpAddress"])


def reachable():
    try:
        with socket.create_connection((HOST, 5432), timeout=4):
            return True
    except OSError:
        return False


def check(action):
    # A Designer can use an existing route without an Azure management identity.
    try:
        current = observed(LOOKUPS[0])
        rule = firewall("show")
        address = address_of(rule)
    except (OSError, URLError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired):
        if action == "session" and reachable():
            return "TCP_REACHABLE_PREFLIGHT_UNAVAILABLE"
        raise
    if address == current:
        return "MATCH"
    if action == "session" and reachable():
        return "TCP_REACHABLE_OPERATOR_RULE_DIFFERS"
    if action != "update":
        raise RuntimeError("Address differs. An authorized operator can run platform.ps1 firewall-update")
    if observed(LOOKUPS[1]) != current:
        raise ValueError("Independent IPv4 checks disagree")
    parts = rule["id"].strip("/").split("/")
    if (len(parts) != 10 or parts[0].lower() != "subscriptions" or
            "/".join(parts[2:]).lower() !=
            f"resourceGroups/{GROUP}/providers/Microsoft.DBforPostgreSQL/flexibleServers/{SERVER}/firewallRules/{RULE}".lower()):
        raise ValueError("Unexpected Azure resource")
    scope = ("--subscription", str(uuid.UUID(parts[1])))
    if address_of(firewall("show", *scope)) != address:
        raise ValueError("Rule changed during preflight")
    firewall("update", *scope, "--start-ip-address", current, "--end-ip-address", current)
    if address_of(firewall("show", *scope)) != current:
        raise ValueError("Azure did not confirm the requested address")
    return "UPDATED_AND_VERIFIED"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "session", "update"))
    args = parser.parse_args()
    try:
        print(check(args.action))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print("PostgreSQL IP preflight: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
