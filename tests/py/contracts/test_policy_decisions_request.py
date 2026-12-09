"""Contract tests for the optional `policy_decisions` array of
contracts/control-center/v1/operation-request.schema.json (issue #358).

The item shape mirrors contracts/observability/v1/policy-decision.schema.json
(duplicated, not $ref'd: lib/omes/py/jobs/schema.py has no $ref support), so a
drift between the two is a test failure here. The array is additive and
bounded, adds no command channel (Control Center guard C1) and no operation
(the allowlist is pinned below). The cross-field rules a schema subset cannot
express are enforced in code and tested in tests/py/jobs/test_policy_request_field.py.
"""
import copy
import datetime
import json
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401  (sets sys.path)

from architecture import registry  # noqa: E402
from jobs import decisions, schema as schema_mod  # noqa: E402
from observability import policy_decision  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
CC = REPO_ROOT / "contracts" / "control-center" / "v1"
FIXTURES = CC / "fixtures" / "operation-request"
REQUEST = json.loads((CC / "operation-request.schema.json").read_text(encoding="utf-8"))
ENVELOPE = json.loads((REPO_ROOT / "contracts" / "observability" / "v1" / "policy-decision.schema.json").read_text(encoding="utf-8"))
FIELD = REQUEST["properties"]["policy_decisions"]
ITEM = FIELD["items"]

# The pre-#358 allowlist. This change must not add or change an operation.
OPERATIONS = ["status", "health_resources", "preflight", "start", "stop", "restart", "update", "backup", "rollback"]
C1_FORBIDDEN = frozenset({"command", "cmd", "shell", "script", "exec", "argv", "shell_command", "raw_command"})


def strip_descriptions(node):
    if isinstance(node, dict):
        return {k: strip_descriptions(v) for k, v in node.items() if k != "description"}
    if isinstance(node, list):
        return [strip_descriptions(v) for v in node]
    return node


def keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from keys(item)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestShape(unittest.TestCase):
    def test_schema_is_a_valid_subset_schema(self):
        schema_mod.validate_schema(REQUEST)

    def test_array_is_optional_additive_and_bounded(self):
        self.assertNotIn("policy_decisions", REQUEST["required"])
        self.assertEqual(FIELD["type"], "array")
        self.assertEqual(FIELD["maxItems"], decisions.MAX_CARRIED_DECISIONS)
        self.assertIs(REQUEST["additionalProperties"], False)

    def test_item_is_a_closed_object(self):
        self.assertEqual(ITEM["type"], "object")
        self.assertIs(ITEM["additionalProperties"], False)

    def test_item_mirrors_the_envelope_except_that_omes_cannot_be_the_authority(self):
        self.assertEqual(ITEM["required"], ENVELOPE["required"])
        self.assertEqual(sorted(ITEM["properties"]), sorted(ENVELOPE["properties"]))
        mirrored = strip_descriptions(ITEM["properties"])
        expected = strip_descriptions(ENVELOPE["properties"])
        authority = expected["deciding_authority"]
        self.assertIn("omes", authority["enum"])
        authority["enum"] = [a for a in authority["enum"] if a != "omes"]
        self.assertEqual(mirrored, expected)
        self.assertNotIn("omes", ITEM["properties"]["deciding_authority"]["enum"])
        self.assertEqual(set(policy_decision.authorities()) - set(ITEM["properties"]["deciding_authority"]["enum"]), {"omes"})

    def test_reason_codes_follow_the_reserved_egress_namespace(self):
        branches = ITEM["properties"]["reason_code"]["anyOf"]
        self.assertEqual(branches[0]["enum"], policy_decision.egress_reason_codes())

    def test_no_command_channel_and_no_new_operation(self):
        self.assertFalse(C1_FORBIDDEN & set(keys(FIELD)))
        self.assertEqual(REQUEST["properties"]["operation"]["enum"], OPERATIONS)
        self.assertEqual(registry.check_control_center_contracts(REPO_ROOT), [])

    def test_worker_poll_job_copy_does_not_accept_the_field_yet(self):
        """Deliberate (worker consumption waits for the result-flow work): the
        worker validates the poll response against its own copy of the job
        shape and rebuilds the local request from named fields, so accepting
        the field there before the worker forwards it would silently drop an
        external decision. Update this test together with the worker."""
        poll = json.loads((CC / "worker-poll.response.schema.json").read_text(encoding="utf-8"))["properties"]["job"]
        self.assertNotIn("policy_decisions", poll["properties"])
        self.assertIs(poll["additionalProperties"], False)


class TestFixtures(unittest.TestCase):
    def test_valid_fixtures_with_the_field_validate_and_every_item_is_a_valid_envelope(self):
        names = [p.name for p in sorted(FIXTURES.glob("valid-*.json")) if "policy_decisions" in fixture(p.name)]
        self.assertGreaterEqual(len(names), 3)
        for name in names:
            doc = fixture(name)
            self.assertEqual(schema_mod.validate(doc, REQUEST), [], name)
            for item in doc["policy_decisions"]:
                self.assertEqual(policy_decision.validate(item), [], name)
                self.assertEqual(item["tenant_id"], doc["tenant_id"], name)
                self.assertEqual(item["requested_action"], doc["operation"], name)
                self.assertEqual(item["correlation_id"], decisions.decision_correlation_id(doc["correlation_id"]), name)
                self.assertNotEqual(item["deciding_authority"], "omes", name)

    def test_existing_fixtures_without_the_field_stay_valid(self):
        for name in ("valid-01.json", "valid-02-health-resources.json"):
            doc = fixture(name)
            self.assertNotIn("policy_decisions", doc)
            self.assertEqual(schema_mod.validate(doc, REQUEST), [], name)

    def test_invalid_fixtures_fail_for_the_documented_reason(self):
        names = sorted(p.name for p in FIXTURES.glob("invalid-policy-decision*.json"))
        self.assertGreaterEqual(len(names), 6)
        for name in names:
            errors = schema_mod.validate(fixture(name), REQUEST)
            reason = (FIXTURES / name.replace(".json", ".reason.txt")).read_text(encoding="utf-8").strip()
            self.assertTrue(errors, name)
            self.assertTrue(any(reason in e for e in errors), (name, reason, errors))

    def test_a_cross_tenant_decision_is_structurally_valid_and_rejected_in_code(self):
        """The subset has no cross-field comparison, so the schema accepts a
        decision for another tenant; OMES refuses it at submit and the
        composer reports it as mixed tenant (tests/py/jobs/test_policy_request_field.py)."""
        doc = fixture("valid-03-policy-decisions.json")
        doc["policy_decisions"][0]["tenant_id"] = "tenant-globex"
        self.assertEqual(schema_mod.validate(doc, REQUEST), [])
        result = policy_decision.compose(
            doc["policy_decisions"] + [{**copy.deepcopy(doc["policy_decisions"][1]), "tenant_id": doc["tenant_id"]}],
            now=datetime.datetime(2026, 12, 9, 8, 30, tzinfo=datetime.timezone.utc),
            required_authorities=[],
        )
        self.assertFalse(result["ok"])
        self.assertTrue(any("mixed tenant_id" in e for e in result["errors"]))


if __name__ == "__main__":
    unittest.main()
