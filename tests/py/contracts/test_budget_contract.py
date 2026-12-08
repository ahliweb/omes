"""Contract-level tests for contracts/budget/v1 (issue #359).

The semantic evaluator has its own tests in tests/py/budget. This file pins
the contract shape: closed objects, no command channel (the Control Center C1
rule is applied here too, although it only scans control-center/v1), AWCMS as
the only deciding authority, and unknown usage that cannot be written as 0.
"""
import json
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401  (sets sys.path)

from jobs import schema as schema_mod  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
DIR = REPO_ROOT / "contracts" / "budget" / "v1"
POLICY = json.loads((DIR / "budget-policy.schema.json").read_text(encoding="utf-8"))
USAGE = json.loads((DIR / "budget-usage-record.schema.json").read_text(encoding="utf-8"))

C1_FORBIDDEN = frozenset({"command", "cmd", "shell", "script", "exec", "argv", "shell_command", "raw_command"})


def keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from keys(item)


def objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from objects(item)


class TestBudgetContract(unittest.TestCase):
    def test_schemas_are_inside_the_supported_validator_subset(self):
        schema_mod.validate_schema(POLICY)
        schema_mod.validate_schema(USAGE)

    def test_guard_c1_no_command_shell_or_argv_key(self):
        for schema in (POLICY, USAGE):
            self.assertEqual(C1_FORBIDDEN & set(keys(schema)), set())

    def test_every_object_is_closed(self):
        for schema in (POLICY, USAGE):
            for obj in objects(schema):
                self.assertIs(obj.get("additionalProperties"), False)

    def test_only_awcms_decides_and_hard_deny_or_soft_warning_are_the_modes(self):
        self.assertEqual(POLICY["properties"]["deciding_authority"]["enum"], ["awcms"])
        limit = POLICY["properties"]["limits"]["items"]["properties"]
        self.assertEqual(limit["enforcement"]["enum"], ["hard_deny", "soft_warning"])
        self.assertIn("omes", limit["enforcing_authority"]["enum"])
        self.assertEqual(POLICY["properties"]["quota_accounting"]["enum"], ["independent"])
        self.assertEqual(set(POLICY["properties"]["scope"]["properties"]["kind"]["enum"]),
                         {"tenant", "worker", "agent_run"})

    def test_lease_carries_fencing_and_expiry(self):
        lease = POLICY["properties"]["lease"]
        for name in ("lease_id", "holder_id", "fencing_epoch", "issued_at", "expires_at", "max_concurrency"):
            self.assertIn(name, lease["required"])

    def test_limit_values_are_positive_so_zero_is_never_a_limit(self):
        self.assertEqual(POLICY["properties"]["limits"]["items"]["properties"]["value"]["minimum"], 1)

    def test_usage_amount_is_a_non_negative_integer_or_the_string_unknown(self):
        branches = USAGE["properties"]["amount"]["anyOf"]
        self.assertEqual(branches[0]["minimum"], 0)
        self.assertEqual(branches[1]["enum"], ["unknown"])
        for name in ("amount", "source", "confidence"):
            self.assertIn(name, USAGE["required"])
        self.assertEqual(schema_mod.validate(None, USAGE["properties"]["amount"]) != [], True)

    def test_no_field_is_named_like_a_credential(self):
        banned = ("token", "secret", "password", "credential", "authorization", "cookie")
        for schema in (POLICY, USAGE):
            for key in keys(schema):
                self.assertFalse(any(b in key.lower() for b in banned), key)


if __name__ == "__main__":
    unittest.main()
