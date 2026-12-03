import unittest
from unittest.mock import patch
from scripts import operator_ip as ip

OLD = "8.8.8.8"
NEW = "1.1.1.1"


def rule(address):
    return {"name": ip.RULE, "startIpAddress": address, "endIpAddress": address,
            "id": "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-bizmath/"
                  "providers/Microsoft.DBforPostgreSQL/flexibleServers/bizmath-postgres/firewallRules/operator-single-ip"}


class OperatorIPTests(unittest.TestCase):
    def test_matched_address_never_writes(self):
        with patch.object(ip, "observed", return_value=NEW), patch.object(ip, "firewall", return_value=rule(NEW)) as cli:
            self.assertEqual(ip.check("update"), "MATCH")
            cli.assert_called_once_with("show")

    def test_update_pins_rule_and_verifies(self):
        with patch.object(ip, "observed", return_value=NEW), patch.object(ip, "firewall", side_effect=[
                rule(OLD), rule(OLD), rule(NEW), rule(NEW)]) as cli:
            self.assertEqual(ip.check("update"), "UPDATED_AND_VERIFIED")
            self.assertEqual([c.args[0] for c in cli.call_args_list], ["show", "show", "update", "show"])
            self.assertEqual(cli.call_args_list[2].args[-4:], ("--start-ip-address", NEW, "--end-ip-address", NEW))

    def test_disagreement_or_range_stops_update(self):
        for existing in (rule(OLD), {**rule(OLD), "endIpAddress": NEW}, rule("0.0.0.0")):
            with self.subTest(existing=existing), patch.object(ip, "observed", side_effect=[NEW, OLD]), patch.object(
                    ip, "firewall", return_value=existing) as cli, self.assertRaises(ValueError):
                try:
                    ip.check("update")
                finally:
                    cli.assert_called_once_with("show")

    def test_designer_needs_no_management_access(self):
        with patch.object(ip, "observed", return_value=NEW), patch.object(ip, "reachable", return_value=True), patch.object(
                ip, "firewall", side_effect=RuntimeError("No management access")):
            self.assertEqual(ip.check("session"), "TCP_REACHABLE_PREFLIGHT_UNAVAILABLE")
            with self.assertRaises(RuntimeError):
                ip.check("update")
