"""Tests for the request-carried policy decisions and the run-time re-check
(issue #358): `policy_decisions` on the operation request flows into
`store.submit`'s external-decision path, and `runner.run` recomposes the
stored decisions before executing. Synthetic identifiers only; no network.
Fail closed everywhere: nothing here may ever turn a bad decision into allow."""
import copy
import datetime
import json
import unittest
from unittest import mock

from . import _pathfix  # noqa: F401

from jobs import decisions, runner, store  # noqa: E402

from .test_policy_decisions import _live_external  # noqa: E402
from .test_store import JobsStoreTestBase, make_request  # noqa: E402

UTC = datetime.timezone.utc
FMT = "%Y-%m-%dT%H:%M:%SZ"
OK_RUN = {"ok": True, "timed_out": False, "duration_seconds": 0.1, "exit_code": 0, "parsed": {}, "output_tail": ""}


def request_with(decs, **overrides):
    # The request correlation id is 8+ characters so the envelope uses it as is.
    fields = {"correlation_id": "corr-0000-0001", "idempotency_key": "idem-carried-0001"}
    fields.update(overrides)
    request = make_request(**fields)
    request["policy_decisions"] = decs
    return request


def carried(request, **overrides):
    return _live_external(request, **overrides)


class SubmitCase(JobsStoreTestBase):
    def assertNoJob(self):
        self.assertEqual(store.list_jobs(self.root), [])
        audit_path = store.paths.audit_log_path(self.root)
        self.assertFalse(audit_path.exists() and audit_path.read_text())

    def refused(self, request, exc, reason=None, **kwargs):
        with self.assertRaises(exc) as ctx:
            store.submit(request, root=self.root, **kwargs)
        if reason is not None:
            self.assertEqual(ctx.exception.reason_code, reason)
        self.assertNoJob()
        return ctx.exception


class TestCarriedDecisionsAtSubmit(SubmitCase):
    def test_carried_allow_is_composed_stored_and_audited(self):
        request = make_request(correlation_id="corr-0000-0001", idempotency_key="idem-carried-0001")
        request["policy_decisions"] = [carried(request)]
        record, replayed = store.submit(request, root=self.root, required_authorities=("awcms",))
        self.assertFalse(replayed)
        self.assertEqual(record["policy"]["composed"]["decision"], "allow")
        self.assertEqual(record["policy"]["composed"]["required_authorities"], ["awcms", "omes"])
        self.assertEqual(record["policy"]["external_decisions"], request["policy_decisions"])
        self.assertNotIn("policy_decisions", record)  # evidence lives under `policy` only
        line = json.loads(store.paths.audit_log_path(self.root).read_text().splitlines()[0])
        self.assertEqual(line["detail"]["policy"]["decision"], "allow")

    def test_carried_and_in_process_decisions_are_both_composed(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request)]
        extra = carried(request, authority="provider", decision="deny")
        self.refused(request, store.PolicyDeniedError, "FAKE_DENY", external_decisions=[extra])

    def test_carried_deny_blocks(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, decision="deny")]
        err = self.refused(request, store.PolicyDeniedError, "FAKE_DENY")
        self.assertEqual(err.authority, "awcms")

    def test_carried_unavailable_blocks(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, decision="unavailable")]
        self.refused(request, store.PolicyUnavailableError, "FAKE_UNAVAILABLE")

    def test_cross_tenant_substitution_is_refused(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, tenant_id="tenant-other")]
        self.refused(request, store.PolicyUnavailableError, "POLICY_DECISION_INVALID")

    def test_decision_for_another_correlation_or_action_is_refused(self):
        for field, value in (("correlation_id", "corr-someone-else-9"), ("requested_action", "backup")):
            request = request_with([])
            request["policy_decisions"] = [carried(request, **{field: value})]
            self.refused(request, store.PolicyUnavailableError, "POLICY_DECISION_INVALID")

    def test_request_tenant_other_than_local_still_denied_by_omes(self):
        request = request_with([], tenant_id="tenant-other")
        request["policy_decisions"] = [carried(request)]  # a perfectly valid allow for the wrong tenant
        self.refused(request, store.CrossTenantError)

    def test_missing_required_authority_is_refused(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, authority="provider")]
        err = self.refused(request, store.PolicyUnavailableError, "AUTHORITY_DECISION_MISSING", required_authorities=("awcms",))
        self.assertIn("AUTHORITY_DECISION_MISSING", str(err))

    def test_carried_decision_claiming_omes_is_refused(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, authority="omes")]
        self.refused(request, store.PolicyUnavailableError, "EXTERNAL_DECISION_CLAIMS_OMES_AUTHORITY")

    def test_carried_allow_cannot_override_an_omes_deny(self):
        request = request_with([], operation="run_shell")
        request["policy_decisions"] = [carried(request)]
        self.refused(request, store.ValidationFailedError)

    def test_stale_unknown_and_expired_evidence_is_refused(self):
        now = datetime.datetime.now(UTC)
        for label, mutate in (
            ("stale", lambda d: d["evidence"].update(freshness="stale")),
            ("unknown", lambda d: d["evidence"].update(freshness="unknown")),
            ("expired", lambda d: d.update(expires_at=(now - datetime.timedelta(seconds=30)).strftime(FMT))),
        ):
            request = request_with([])
            decision = carried(request)
            mutate(decision)
            if label == "expired":
                decision["evidence"]["observed_at"] = (now - datetime.timedelta(hours=1)).strftime(FMT)
            request["policy_decisions"] = [decision]
            expected = "DECISION_EXPIRED" if label == "expired" else "EVIDENCE_NOT_LIVE"
            self.refused(request, store.PolicyUnavailableError, expected)

    def test_unknown_shapes_are_refused(self):
        request = request_with([])
        good = carried(request)
        bad_values = (
            {**good, "command": "restart"},  # a command channel
            {**good, "reasoning": "free text"},
            {**good, "reason_code": "AI_EGRESS_ALLOW_EVERYTHING"},  # reserved namespace, not a real code
            {**good, "decision": "maybe"},
            {k: v for k, v in good.items() if k != "decision"},  # missing field
            "not an object",
            None,
        )
        for index, bad in enumerate(bad_values):
            request["policy_decisions"] = [bad]
            self.refused(request, store.PolicyUnavailableError, "POLICY_DECISION_INVALID")

    def test_non_list_and_oversize_arrays_are_refused(self):
        request = request_with([])
        good = carried(request)
        oversize = [{**good, "decision_id": f"awcms-bulk-{i:010d}"} for i in range(decisions.MAX_CARRIED_DECISIONS + 1)]
        for bad in (good, "x", 7, oversize):
            request["policy_decisions"] = bad
            self.refused(request, store.PolicyUnavailableError, "POLICY_DECISION_INVALID")

    def test_malformed_field_does_not_mask_omes_own_denials(self):
        request = request_with([], tenant_id="tenant-other")
        request["policy_decisions"] = "not a list"
        self.refused(request, store.CrossTenantError)

    def test_same_decision_id_with_different_content_is_refused(self):
        request = request_with([])
        first = carried(request)
        second = {**first, "policy_id": "awcms.other.policy"}
        request["policy_decisions"] = [first, second]
        self.refused(request, store.PolicyUnavailableError, "POLICY_DECISION_INVALID")

    def test_request_without_the_field_is_unchanged(self):
        record, _ = store.submit(make_request(), root=self.root)
        self.assertEqual(set(record["policy"]), {"composed", "omes_decisions"})
        empty = make_request(idempotency_key="idem-empty-0001")
        empty["policy_decisions"] = []
        record2, _ = store.submit(empty, root=self.root)
        self.assertEqual(set(record2["policy"]), {"composed", "omes_decisions"})
        self.assertEqual(record2["policy"]["composed"]["decision"], record["policy"]["composed"]["decision"])

    def test_policy_errors_do_not_echo_decision_values(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, decision_id="awcms-marker-xyz-0001", decision="deny")]
        err = self.refused(request, store.PolicyDeniedError)
        self.assertNotIn("awcms-marker-xyz-0001", str(err))


class TestCarriedDecisionsHelper(unittest.TestCase):
    def test_absent_empty_list_and_invalid(self):
        self.assertEqual(decisions.carried_decisions({}), [])
        self.assertEqual(decisions.carried_decisions({"policy_decisions": []}), [])
        self.assertEqual(decisions.carried_decisions({"policy_decisions": [{"a": 1}]}), [{"a": 1}])
        for bad in (None, {}, "x", 3, [{}] * (decisions.MAX_CARRIED_DECISIONS + 1)):
            self.assertIsNone(decisions.carried_decisions({"policy_decisions": bad}), repr(bad)[:20])

    def test_returned_list_is_a_copy(self):
        original = [{"a": 1}]
        got = decisions.carried_decisions({"policy_decisions": original})
        got.append({"b": 2})
        self.assertEqual(original, [{"a": 1}])


class TestRecheckHelper(unittest.TestCase):
    def test_nothing_to_recheck(self):
        now = datetime.datetime.now(UTC)
        self.assertIsNone(decisions.recheck(None, now=now))  # a record that predates #358
        policy = {"composed": {"required_authorities": ["omes"]}, "omes_decisions": [{"x": 1}]}
        self.assertIsNone(decisions.recheck(policy, now=now))

    def test_malformed_policy_evidence_fails_closed(self):
        now = datetime.datetime.now(UTC)
        for bad in ("x", [], {}, {"composed": {}, "omes_decisions": []}, {"composed": {"required_authorities": ["omes"]}, "omes_decisions": "x"},
                    {"composed": {"required_authorities": ["omes"]}, "omes_decisions": [{}], "external_decisions": "x"},
                    {"composed": {"required_authorities": [1]}, "omes_decisions": [{}]}):
            result = decisions.recheck(bad, now=now)
            self.assertEqual((result["decision"], result["winning_reason_code"]), ("unavailable", "POLICY_DECISION_INVALID"), repr(bad))


class RunCase(SubmitCase):
    def submit_carried(self, *, operation="status", expires_in=3600, authority="awcms", **overrides):
        request = request_with([], operation=operation, **overrides)
        now = datetime.datetime.now(UTC)
        decision = carried(request, authority=authority)
        decision["expires_at"] = (now + datetime.timedelta(seconds=expires_in)).strftime(FMT)
        request["policy_decisions"] = [decision]
        record, _ = store.submit(request, root=self.root, required_authorities=(authority,))
        return record, decision

    def events(self):
        lines = store.paths.audit_log_path(self.root).read_text().splitlines()
        return [json.loads(line)["event"] for line in lines]

    def run_at(self, record, when):
        with mock.patch.object(runner, "_utcnow", return_value=when), \
                mock.patch.object(runner, "_run_argv", return_value=OK_RUN) as run_argv:
            updated = runner.run(record, actor="op-1", root=self.root)
        return updated, run_argv


class TestRunTimeRecheck(RunCase):
    def test_decision_still_valid_runs_normally(self):
        record, _ = self.submit_carried()
        updated, run_argv = self.run_at(record, datetime.datetime.now(UTC))
        self.assertEqual(updated["state"], "succeeded")
        run_argv.assert_called_once_with(["status", "--json"])

    def test_decision_expired_between_submit_and_run_does_not_run(self):
        record, decision = self.submit_carried(expires_in=600)
        later = datetime.datetime.now(UTC) + datetime.timedelta(hours=1)
        updated, run_argv = self.run_at(record, later)
        run_argv.assert_not_called()
        self.assertEqual(updated["state"], "failed")
        self.assertEqual(updated["error"]["code"], "policy_unavailable")
        self.assertFalse(updated["error"]["retryable"])
        self.assertIn("DECISION_EXPIRED", updated["error"]["message"])
        self.assertIn("did not run", updated["error"]["message"])
        self.assertEqual(updated["evidence"]["policy_recheck"]["reason_code"], "DECISION_EXPIRED")
        self.assertEqual(updated["attempts"], 0)
        self.assertNotIn("runner", updated)  # no executor identity: nothing was started
        self.assertNotIn("execute", updated["evidence"])
        self.assertEqual([h["to"] for h in updated["history"]], ["queued", "failed"])
        self.assertEqual(self.events(), ["submitted", "failed"])
        last = json.loads(store.paths.audit_log_path(self.root).read_text().splitlines()[-1])
        self.assertEqual(last["detail"]["error"]["code"], "policy_unavailable")
        self.assertEqual(last["detail"]["policy"]["reason_code"], "DECISION_EXPIRED")
        self.assertNotIn(decision["decision_id"], json.dumps(last["detail"]))
        persisted = store.load_job(record["job_id"], self.root)
        self.assertEqual((persisted["state"], persisted["error"]["code"]), ("failed", "policy_unavailable"))

    def test_refused_job_cannot_be_retried(self):
        record, _ = self.submit_carried(expires_in=600)
        later = datetime.datetime.now(UTC) + datetime.timedelta(hours=1)
        updated, _ = self.run_at(record, later)
        with self.assertRaises(store.InvalidTransitionError):
            self.run_at(updated, datetime.datetime.now(UTC))

    def test_approved_job_is_rechecked_too(self):
        record, _ = self.submit_carried(operation="restore", backup_id="bk-1", expires_in=600)
        store.approve(record, actor="approver-1", root=self.root)
        later = datetime.datetime.now(UTC) + datetime.timedelta(hours=1)
        updated, run_argv = self.run_at(record, later)
        run_argv.assert_not_called()
        self.assertEqual((updated["state"], updated["error"]["code"]), ("failed", "policy_unavailable"))
        self.assertEqual(self.events(), ["submitted", "approved", "failed"])

    def test_stored_deny_or_missing_required_authority_does_not_run(self):
        record, _ = self.submit_carried()
        tampered = copy.deepcopy(record)
        tampered["policy"]["external_decisions"][0]["decision"] = "deny"
        updated, run_argv = self.run_at(tampered, datetime.datetime.now(UTC))
        run_argv.assert_not_called()
        self.assertEqual((updated["state"], updated["error"]["code"]), ("failed", "policy_denied"))

        record2, _ = self.submit_carried(idempotency_key="idem-carried-0002")
        tampered2 = copy.deepcopy(record2)
        tampered2["policy"]["external_decisions"] = []  # the required authority no longer contributed
        updated2, run_argv2 = self.run_at(tampered2, datetime.datetime.now(UTC))
        run_argv2.assert_not_called()
        self.assertEqual(updated2["error"]["code"], "policy_unavailable")
        self.assertIn("AUTHORITY_DECISION_MISSING", updated2["error"]["message"])

    def test_malformed_policy_evidence_does_not_run(self):
        record, _ = store.submit(make_request(), root=self.root)
        record["policy"] = {"composed": "not an object"}
        updated, run_argv = self.run_at(record, datetime.datetime.now(UTC))
        run_argv.assert_not_called()
        self.assertEqual((updated["state"], updated["error"]["code"]), ("failed", "policy_unavailable"))
        self.assertIn("POLICY_DECISION_INVALID", updated["error"]["message"])

    def test_external_approval_required_stops_the_auto_approval_path(self):
        request = request_with([])
        request["policy_decisions"] = [carried(request, decision="approval_required")]
        record, _ = store.submit(request, root=self.root)
        self.assertEqual(record["policy"]["composed"]["decision"], "approval_required")
        with mock.patch.object(runner, "_run_argv", return_value=OK_RUN) as run_argv:
            with self.assertRaises(store.ApprovalRequiredError):
                runner.run(record, actor="op-1", root=self.root)
        run_argv.assert_not_called()
        self.assertEqual(store.load_job(record["job_id"], self.root)["state"], "queued")
        # The operator's own `omes job approve` is the existing approval step.
        store.approve(record, actor="approver-1", root=self.root)
        updated, run_argv = self.run_at(record, datetime.datetime.now(UTC))
        self.assertEqual(updated["state"], "succeeded")
        run_argv.assert_called_once()

    def test_legacy_record_without_policy_evidence_is_unchanged(self):
        record, _ = store.submit(make_request(), root=self.root)
        del record["policy"]
        far_future = datetime.datetime.now(UTC) + datetime.timedelta(days=3650)
        updated, run_argv = self.run_at(record, far_future)
        self.assertEqual(updated["state"], "succeeded")
        run_argv.assert_called_once()
        self.assertNotIn("policy_recheck", updated["evidence"])


class TestRunWithoutExternalDecisionsIsUnchanged(RunCase):
    def test_auto_approved_job_runs_and_is_not_rechecked(self):
        record, _ = store.submit(make_request(), root=self.root)
        self.assertEqual(set(record["policy"]), {"composed", "omes_decisions"})
        far_future = datetime.datetime.now(UTC) + datetime.timedelta(days=3650)
        with mock.patch.object(decisions, "evaluate", side_effect=AssertionError("must not recompose")):
            updated, run_argv = self.run_at(record, far_future)
        self.assertEqual(updated["state"], "succeeded")
        run_argv.assert_called_once_with(["status", "--json"])
        self.assertEqual(self.events(), ["submitted", "approved", "run_started", "succeeded"])
        self.assertNotIn("policy_recheck", updated["evidence"])

    def test_approval_required_operation_still_needs_approve(self):
        record, _ = store.submit(make_request(operation="restore", backup_id="bk-1"), root=self.root)
        with self.assertRaises(store.ApprovalRequiredError):
            runner.run(record, actor="op-1", root=self.root)
        store.approve(record, actor="approver-1", root=self.root)
        updated, _ = self.run_at(record, datetime.datetime.now(UTC))
        self.assertEqual(updated["state"], "succeeded")


if __name__ == "__main__":
    unittest.main()
