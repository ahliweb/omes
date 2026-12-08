"""Unit tests for lib/omes/py/observability/budget_policy.py (issue #359, ADR-0032 rule 8).

All identifiers are synthetic. The module is not a meter or a router: these
tests exercise validation and the pure evaluation of supplied evidence only.
"""
import copy
import datetime
import json
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401  (sets sys.path)

from observability import budget_policy as policy  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
FIX = REPO_ROOT / "contracts" / "budget" / "v1" / "fixtures"
NOW = datetime.datetime(2026, 12, 8, 10, 10, 0, tzinfo=datetime.timezone.utc)


def load(area, name):
    return json.loads((FIX / area / f"{name}.json").read_text(encoding="utf-8"))


def tenant_policy():
    return load("budget-policy", "valid-01-tenant-hard-deny-and-soft-warning")


def run_policy():
    return load("budget-policy", "valid-02-agent-run-child-with-lease")


def usage(usage_id, kind="model_tokens", amount=1000, confidence="exact", source="provider_report", **extra):
    unit = policy.KIND_UNITS[kind]
    record = {
        "schema_version": "1.0.0", "usage_id": usage_id, "policy_id": "budget-tenant-acme-0001",
        "tenant_id": "tenant-acme", "scope": {"kind": "tenant", "id": "tenant-acme"}, "kind": kind,
        "unit": unit, "amount": amount, "source": source, "confidence": confidence,
        "observed_at": "2026-12-08T10:05:00Z",
    }
    record.update(extra)
    return record


class TestFixtures(unittest.TestCase):
    def test_every_valid_fixture_passes_the_semantic_validators(self):
        for path in sorted((FIX / "budget-policy").glob("valid-*.json")):
            self.assertEqual(policy.validate_policy(json.loads(path.read_text())), [], path.name)
        for path in sorted((FIX / "budget-usage-record").glob("valid-*.json")):
            self.assertEqual(policy.validate_usage(json.loads(path.read_text())), [], path.name)

    def test_every_invalid_fixture_fails(self):
        for path in sorted((FIX / "budget-policy").glob("invalid-*.json")):
            self.assertNotEqual(policy.validate_policy(json.loads(path.read_text())), [], path.name)
        for path in sorted((FIX / "budget-usage-record").glob("invalid-*.json")):
            self.assertNotEqual(policy.validate_usage(json.loads(path.read_text())), [], path.name)

    def test_fixture_policies_are_awcms_decided_and_name_an_enforcing_authority(self):
        for path in sorted((FIX / "budget-policy").glob("valid-*.json")):
            doc = json.loads(path.read_text())
            self.assertEqual(doc["deciding_authority"], "awcms")
            self.assertEqual(doc["quota_accounting"], "independent")
            for limit in doc["limits"]:
                self.assertIn(limit["enforcement"], ("hard_deny", "soft_warning"))
                self.assertIn("enforcing_authority", limit)


class TestSemanticValidation(unittest.TestCase):
    def test_kind_unit_mismatch_is_rejected(self):
        doc = tenant_policy()
        doc["limits"][0]["unit"] = "count"
        self.assertTrue(any("requires unit" in e for e in policy.validate_policy(doc)))

    def test_duplicate_limit_kind_is_rejected(self):
        doc = tenant_policy()
        doc["limits"].append(copy.deepcopy(doc["limits"][0]))
        self.assertTrue(any("duplicate" in e for e in policy.validate_policy(doc)))

    def test_concurrency_without_lease_is_rejected(self):
        doc = run_policy()
        del doc["lease"]
        self.assertTrue(any("lease: required" in e for e in policy.validate_policy(doc)))

    def test_expiry_must_follow_issue_and_dates_must_be_real(self):
        doc = tenant_policy()
        doc["expires_at"] = doc["issued_at"]
        self.assertTrue(any("after issued_at" in e for e in policy.validate_policy(doc)))
        doc = tenant_policy()
        doc["expires_at"] = "2026-02-31T00:00:00Z"
        self.assertTrue(policy.validate_policy(doc))

    def test_tenant_scope_has_no_parent(self):
        doc = tenant_policy()
        doc["scope"]["parent"] = {"kind": "worker", "id": "worker-eu-01"}
        self.assertTrue(any("no parent" in e for e in policy.validate_policy(doc)))

    def test_numeric_usage_needs_source_and_confidence(self):
        self.assertTrue(policy.validate_usage(usage("usage-0000001", source="none")))
        self.assertTrue(policy.validate_usage(usage("usage-0000002", confidence="none")))
        self.assertTrue(policy.validate_usage(usage("usage-0000003", amount="unknown")))  # confidence exact
        self.assertEqual(policy.validate_usage(usage("usage-0000004", amount="unknown", confidence="none", source="none")), [])

    def test_retry_shape_rules(self):
        self.assertTrue(policy.validate_usage(usage("usage-0000005", retry_of="usage-0000005", attempt=2)))
        self.assertTrue(policy.validate_usage(usage("usage-0000006", retry_of="usage-0000001", attempt=1)))

    def test_command_and_prompt_fields_are_forbidden(self):
        doc = tenant_policy()
        doc["command"] = "stop"
        self.assertTrue(policy.validate_policy(doc))
        record = usage("usage-0000007")
        record["prompt"] = "hello"
        self.assertTrue(policy.validate_usage(record))


class TestHardDenyVersusSoftWarning(unittest.TestCase):
    def test_hard_deny_crossed_is_deny_and_names_the_enforcing_authority(self):
        result = policy.evaluate(tenant_policy(), [usage("usage-0000001", amount=2000000)], NOW)
        self.assertEqual(result["decision"], "deny")
        self.assertIn("BUDGET_TOKENS_EXCEEDED", result["reason_codes"])
        item = next(i for i in result["limits"] if i["kind"] == "model_tokens")
        self.assertEqual((item["enforcement"], item["enforcing_authority"]), ("hard_deny", "hermes"))
        self.assertFalse(item["enforced_here"])  # OMES reports, Hermes enforces

    def test_soft_warning_crossed_is_warn_never_deny(self):
        records = [usage("usage-0000001", amount=10), usage("usage-0000002", kind="model_cost", amount=50000000)]
        result = policy.evaluate(tenant_policy(), records, NOW)
        self.assertEqual(result["decision"], "warn")
        self.assertNotIn("deny", [i["state"] for i in result["limits"]])

    def test_warn_threshold_before_the_ceiling(self):
        records = [usage("usage-0000001", amount=10), usage("usage-0000002", kind="model_cost", amount=40000000)]
        result = policy.evaluate(tenant_policy(), records, NOW)
        self.assertEqual(result["decision"], "warn")
        item = next(i for i in result["limits"] if i["kind"] == "model_cost")
        self.assertEqual(item["state"], "warn_threshold")

    def test_within_limits_is_allow(self):
        records = [usage("usage-0000001", amount=10), usage("usage-0000002", kind="model_cost", amount=1)]
        self.assertEqual(policy.evaluate(tenant_policy(), records, NOW)["decision"], "allow")

    def test_deny_outranks_warn(self):
        records = [usage("usage-0000001", amount=3000000), usage("usage-0000002", kind="model_cost", amount=50000000)]
        self.assertEqual(policy.evaluate(tenant_policy(), records, NOW)["decision"], "deny")


class TestUnknownUsageStaysUnknown(unittest.TestCase):
    def test_no_records_is_unknown_not_zero(self):
        result = policy.evaluate(tenant_policy(), [], NOW)
        for kind in ("model_tokens", "model_cost"):
            self.assertEqual(result["usage"][kind], {"state": "unknown", "amount": None, "ambiguous": False, "chains": 0})
        # hard_deny limit with unknown usage is unavailable, never allow-as-zero
        self.assertEqual(result["decision"], "unavailable")
        self.assertIn("USAGE_UNKNOWN", result["reason_codes"])

    def test_unknown_amount_record_is_unknown_not_zero(self):
        rec = usage("usage-0000001", amount="unknown", confidence="none", source="none")
        result = policy.evaluate(tenant_policy(), [rec], NOW)
        self.assertEqual(result["usage"]["model_tokens"]["state"], "unknown")
        self.assertIsNone(result["usage"]["model_tokens"]["amount"])

    def test_soft_warning_with_unknown_usage_warns_only(self):
        doc = tenant_policy()
        doc["limits"] = [doc["limits"][1]]
        result = policy.evaluate(doc, [], NOW)
        self.assertEqual(result["decision"], "warn")

    def test_partial_usage_is_a_lower_bound_that_can_still_cross(self):
        records = [usage("usage-0000001", amount=2500000),
                   usage("usage-0000002", amount="unknown", confidence="none", source="none")]
        result = policy.evaluate(tenant_policy(), records, NOW)
        self.assertEqual(result["usage"]["model_tokens"]["state"], "partial")
        self.assertEqual(result["decision"], "deny")

    def test_partial_usage_below_a_hard_limit_is_unavailable_not_allow(self):
        records = [usage("usage-0000001", amount=5),
                   usage("usage-0000002", amount="unknown", confidence="none", source="none")]
        doc = tenant_policy()
        doc["limits"] = [doc["limits"][0]]
        result = policy.evaluate(doc, records, NOW)
        self.assertEqual(result["decision"], "unavailable")
        self.assertIn("USAGE_PARTIAL", result["reason_codes"])


class TestRetriesNeverCountTwice(unittest.TestCase):
    def test_same_usage_id_replayed_counts_once(self):
        rec = usage("usage-0000001", amount=1500000)
        result = policy.evaluate(tenant_policy(), [rec, copy.deepcopy(rec)], NOW)
        self.assertEqual(result["usage"]["model_tokens"]["amount"], 1500000)
        self.assertEqual(result["decision"], "warn")  # tokens below ceiling; unknown soft cost usage only warns

    def test_ambiguous_retry_chain_counts_the_largest_attempt_once(self):
        first = usage("usage-0000001", amount=1200000, confidence="ambiguous", source="estimate")
        retry = usage("usage-0000002", amount=1200000, confidence="ambiguous", source="estimate",
                      retry_of="usage-0000001", attempt=2)
        result = policy.evaluate(tenant_policy(), [first, retry], NOW)
        agg = result["usage"]["model_tokens"]
        self.assertEqual(agg["amount"], 1200000)  # not 2400000, which would cross the 2000000 ceiling
        self.assertTrue(agg["ambiguous"])
        self.assertEqual(agg["chains"], 1)
        item = next(i for i in result["limits"] if i["kind"] == "model_tokens")
        self.assertNotEqual(item["state"], "limit_reached")

    def test_chain_with_an_exact_record_counts_the_latest_exact_amount(self):
        first = usage("usage-0000001", amount=900000, confidence="ambiguous", source="estimate")
        retry = usage("usage-0000002", amount=1000000, retry_of="usage-0000001", attempt=2,
                      observed_at="2026-12-08T10:06:00Z")
        result = policy.evaluate(tenant_policy(), [first, retry], NOW)
        self.assertEqual(result["usage"]["model_tokens"]["amount"], 1000000)

    def test_retry_of_a_record_that_is_absent_still_forms_one_chain(self):
        a = usage("usage-0000002", amount=700000, confidence="estimated", source="estimate",
                  retry_of="usage-0000001", attempt=2)
        b = usage("usage-0000003", amount=700000, confidence="estimated", source="estimate",
                  retry_of="usage-0000001", attempt=3)
        agg = policy.evaluate(tenant_policy(), [a, b], NOW)["usage"]["model_tokens"]
        self.assertEqual((agg["amount"], agg["chains"]), (700000, 1))

    def test_result_does_not_depend_on_record_order_and_input_is_not_mutated(self):
        recs = [usage("usage-0000001", amount=100, confidence="estimated", source="estimate"),
                usage("usage-0000002", amount=200, confidence="estimated", source="estimate",
                      retry_of="usage-0000001", attempt=2),
                usage("usage-0000003", amount=50)]
        before = copy.deepcopy(recs)
        forward = policy.evaluate(tenant_policy(), recs, NOW)["usage"]
        backward = policy.evaluate(tenant_policy(), list(reversed(recs)), NOW)["usage"]
        self.assertEqual(forward, backward)
        self.assertEqual(recs, before)


class TestRecordsAreScoped(unittest.TestCase):
    def test_other_tenant_policy_or_scope_is_rejected_not_counted(self):
        other_tenant = usage("usage-0000001", amount=3000000, tenant_id="tenant-other")
        other_policy = usage("usage-0000002", amount=3000000, policy_id="budget-tenant-other-0001")
        other_scope = usage("usage-0000003", amount=3000000, scope={"kind": "worker", "id": "worker-eu-01"})
        result = policy.evaluate(tenant_policy(), [other_tenant, other_policy, other_scope], NOW)
        self.assertEqual(len(result["rejected_usage"]), 3)
        self.assertEqual(result["usage"]["model_tokens"]["state"], "unknown")

    def test_malformed_record_is_rejected_not_counted(self):
        bad = usage("usage-0000001", amount=3000000, source="none")
        result = policy.evaluate(tenant_policy(), [bad, "not a record"], NOW)
        self.assertEqual(len(result["rejected_usage"]), 2)
        self.assertEqual(result["usage"]["model_tokens"]["state"], "unknown")


class TestLeaseAndConcurrency(unittest.TestCase):
    def test_valid_lease_under_ceiling_is_allow(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        result = policy.evaluate(doc, [], NOW, concurrency_in_use=1, holder_id="worker-eu-01")
        self.assertEqual(result["decision"], "allow")
        self.assertTrue(result["limits"][0]["enforced_here"])

    def test_at_ceiling_is_deny_for_a_hard_omes_limit(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        result = policy.evaluate(doc, [], NOW, concurrency_in_use=2)
        self.assertEqual(result["decision"], "deny")
        self.assertIn("BUDGET_CONCURRENCY_EXCEEDED", result["reason_codes"])

    def test_expired_lease_is_rejected(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        late = datetime.datetime(2026, 12, 8, 10, 15, 0, tzinfo=datetime.timezone.utc)  # == expires_at
        result = policy.evaluate(doc, [], late, concurrency_in_use=0)
        self.assertEqual(result["decision"], "deny")
        self.assertEqual(result["reason_codes"], ["LEASE_EXPIRED"])

    def test_holder_mismatch_is_rejected(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        result = policy.evaluate(doc, [], NOW, concurrency_in_use=0, holder_id="worker-other")
        self.assertEqual(result["reason_codes"], ["LEASE_HOLDER_MISMATCH"])

    def test_unknown_concurrency_is_unavailable_never_zero(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        for value in (None, -1, True):
            result = policy.evaluate(doc, [], NOW, concurrency_in_use=value)
            self.assertEqual(result["decision"], "unavailable", value)
            self.assertEqual(result["reason_codes"], ["CONCURRENCY_UNKNOWN"])

    def test_ceiling_is_the_lower_of_limit_and_lease(self):
        doc = run_policy()
        doc["limits"] = [doc["limits"][1]]
        doc["lease"]["max_concurrency"] = 1
        result = policy.evaluate(doc, [], NOW, concurrency_in_use=1)
        self.assertEqual(result["limits"][0]["ceiling"], 1)
        self.assertEqual(result["decision"], "deny")

    def test_expired_policy_is_unavailable_never_allow(self):
        later = datetime.datetime(2026, 12, 9, 0, 0, 0, tzinfo=datetime.timezone.utc)
        result = policy.evaluate(tenant_policy(), [usage("usage-0000001", amount=1)], later)
        self.assertEqual(result["decision"], "unavailable")
        self.assertIn("POLICY_EXPIRED", result["reason_codes"])

    def test_invalid_policy_is_unavailable_and_never_raises(self):
        for bad in (None, [], {}, {"schema_version": "2.0.0"}):
            result = policy.evaluate(bad, [], NOW)
            self.assertEqual(result["decision"], "unavailable")
            self.assertEqual(result["reason_codes"], ["POLICY_INVALID"])

    def test_host_cgroup_limits_are_not_evaluated_here(self):
        doc = load("budget-policy", "valid-03-worker-host-limits")
        result = policy.evaluate(doc, [], NOW)
        self.assertEqual({i["state"] for i in result["limits"]}, {"not_evaluated_here"})
        self.assertEqual(result["decision"], "allow")


class TestPurity(unittest.TestCase):
    def test_naive_now_is_rejected(self):
        with self.assertRaises(ValueError):
            policy.evaluate(tenant_policy(), [], datetime.datetime(2026, 12, 8, 10, 0, 0))

    def test_module_has_no_io_or_process_imports(self):
        source = (REPO_ROOT / "lib" / "omes" / "py" / "observability" / "budget_policy.py").read_text(encoding="utf-8")
        for needle in ("subprocess", "socket", "urllib", "requests", "os.system", "open("):
            self.assertNotIn(needle, source)


if __name__ == "__main__":
    unittest.main()
