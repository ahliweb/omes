"""Contract and reference-semantics tests for contracts/browser-transfer/v1
wire contracts #300-#304 (parent #294).

Shape is checked by scripts/check-contracts.py over the fixtures; this module
pins what a schema cannot say: no command/credential channel, closed objects,
the one shared record state machine (including fencing and the
"no blind resubmit after an uncertain write" rule), approved-plan use, read-back
and reconciliation rules, and rollup/report totals. AWCMS owns the ledger,
approvals and reports and the Hermes adapter owns the browser; nothing here is
an OMES runtime (browser_transfer_reference.py is a test-side reference).
"""
import copy
import itertools
import json
import re
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401  (sets sys.path)
from . import browser_transfer_reference as ref

from jobs import schema as schema_mod  # noqa: E402

V1 = ref.V1
FIX = V1 / "fixtures"
NEW_SCHEMAS = (
    "site-profile", "workflow-template", "mapping-version", "ledger-transition-table", "ledger-transition",
    "approved-plan", "plan-use-claim", "readback-evidence", "reconciliation-class-table", "reconciliation-outcome",
    "transfer-progress-rollup", "transfer-export-report",
)
SCHEMAS = {name: json.loads((V1 / f"{name}.schema.json").read_text(encoding="utf-8")) for name in NEW_SCHEMAS}
EVENT = json.loads((V1 / "transfer-record-event.schema.json").read_text(encoding="utf-8"))
READINESS = json.loads((V1 / "browser-worker-readiness.schema.json").read_text(encoding="utf-8"))
TABLE = ref.load("ledger-transition-table.json")
CLASS_TABLE = ref.load("reconciliation-class-table.json")

C1_FORBIDDEN = frozenset({"command", "cmd", "shell", "script", "exec", "argv", "shell_command", "raw_command"})
# Property names that would carry browser state, prompts, credentials or page content.
BANNED_PROPERTY = re.compile(
    r"cookie|storage_?state|prompt|password|passphrase|credential|secret|token|authorization|api_?key|private_?key"
    r"|html|screenshot|selector|xpath|url|script|shell|argv|command|email|phone",
    re.IGNORECASE,
)


def fx(path):
    return json.loads((FIX / path).read_text(encoding="utf-8"))


def validate(doc, name):
    return schema_mod.validate(doc, SCHEMAS[name])


def property_names(node):
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            yield from props.keys()
        for value in node.values():
            yield from property_names(value)
    elif isinstance(node, list):
        for item in node:
            yield from property_names(item)


def all_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from all_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from all_keys(item)


def typed_objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from typed_objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from typed_objects(item)


class TestShape(unittest.TestCase):
    def test_schemas_use_only_the_supported_validator_subset(self):
        for schema in SCHEMAS.values():
            schema_mod.validate_schema(schema)

    def test_guard_c1_no_command_shell_or_argv_key_anywhere(self):
        for name, schema in SCHEMAS.items():
            self.assertEqual(C1_FORBIDDEN & set(all_keys(schema)), set(), name)

    def test_no_property_can_carry_credentials_browser_state_prompts_or_page_content(self):
        for name, schema in SCHEMAS.items():
            for prop in property_names(schema):
                self.assertIsNone(BANNED_PROPERTY.search(prop), f"{name}.{prop}")

    def test_every_object_is_closed(self):
        for name, schema in SCHEMAS.items():
            for obj in typed_objects(schema):
                self.assertIs(obj.get("additionalProperties"), False, name)

    def test_every_schema_has_valid_invalid_and_a_reason_for_each_invalid_fixture(self):
        for name in NEW_SCHEMAS:
            files = sorted((FIX / name).glob("*.json"))
            self.assertTrue([f for f in files if f.name.startswith("valid-")], name)
            invalid = [f for f in files if f.name.startswith("invalid-")]
            self.assertTrue(invalid, name)
            for f in invalid:
                self.assertTrue(f.with_suffix("").with_suffix(".reason.txt").is_file(), f)

    def test_fixtures_use_only_reserved_example_hosts_and_no_credential_urls(self):
        for path in [*FIX.rglob("*.json"), V1 / "ledger-transition-table.json", V1 / "reconciliation-class-table.json"]:
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"https?://([^/\s\"']+)", text):
                host = match.group(1).split(":")[0] if "@" not in match.group(1) else None
                self.assertIsNotNone(host, f"credential-style URL in {path}")
                self.assertRegex(host, r"(\.example\.test|\.example\.invalid|json-schema\.org)$|^json-schema\.org$|^192\.0\.2\.[0-9]+$", path)

    def test_existing_event_contract_is_untouched_and_states_agree(self):
        self.assertEqual(sorted(EVENT["properties"]["state_after"]["enum"]), sorted(ref.STATES))
        self.assertEqual(EVENT["properties"]["schema_version"]["const"], "1.0.0")
        self.assertEqual(
            sorted(SCHEMAS["ledger-transition"]["properties"]["state_after"]["enum"]), sorted(ref.STATES))

    def test_host_evidence_in_rollup_and_report_can_only_come_from_omes_readiness(self):
        for name in ("transfer-progress-rollup", "transfer-export-report"):
            host = SCHEMAS[name]["properties"]["host_evidence"]["properties"]
            self.assertEqual(host["producer"]["const"], "omes")
            self.assertEqual(host["contract"]["const"], "browser-worker-readiness")
            self.assertEqual(host["state"]["enum"], READINESS["properties"]["state"]["enum"])


class TestSiteProfileTemplateMapping(unittest.TestCase):
    GOOD = ("https://source.example.test", "https://a.b.example.test:8443", "https://xn--abc.example.test")
    BAD = (
        "http://source.example.test", "https://source.example.test/", "https://source.example.test/path",
        "https://*.example.test", "https://user@source.example.test", "https://10.0.0.5", "https://10.0.0.5:8080",
        "https://localhost", "https://Source.Example.test", "file:///etc/passwd", "https://source.example.test?x=1",
        "https://source.example.test:99999999", "source.example.test",
    )

    def test_origin_allowlist_accepts_only_exact_https_origins(self):
        pattern = SCHEMAS["site-profile"]["properties"]["allowed_origins"]["items"]["pattern"]
        for origin in self.GOOD:
            self.assertRegex(origin, pattern)
        for origin in self.BAD:
            self.assertIsNone(re.search(pattern, origin), origin)

    def test_content_hashes_match_the_documents_and_refs_resolve(self):
        src, dst = fx("site-profile/valid-source.json"), fx("site-profile/valid-destination-opaque-auth-ref.json")
        mapping, template = fx("mapping-version/valid-approved.json"), fx("workflow-template/valid-deterministic.json")
        for doc, kind, id_field in ((src, "site-profile", "site_profile_id"), (dst, "site-profile", "site_profile_id"),
                                    (mapping, "mapping-version", "mapping_id"), (template, "workflow-template", "template_id")):
            self.assertEqual(ref.immutable_revision_conflicts([doc], id_field, kind), [])
        self.assertEqual(template["source_site_profile"]["content_hash"], src["content_hash"])
        self.assertEqual(template["destination_site_profile"]["content_hash"], dst["content_hash"])
        self.assertEqual(template["mapping_ref"]["content_hash"], mapping["content_hash"])
        self.assertEqual(mapping["source_site_profile"]["content_hash"], src["content_hash"])

    def test_a_published_revision_cannot_be_rewritten_but_state_changes_keep_the_hash(self):
        src = fx("site-profile/valid-source.json")
        rewritten = dict(src, allowed_origins=["https://other.example.test"])
        self.assertTrue(ref.immutable_revision_conflicts([src, rewritten], "site_profile_id", "site-profile"))
        retired = dict(src, revision_state="retired")
        self.assertEqual(ref.immutable_revision_conflicts([src, retired], "site_profile_id", "site-profile"), [])
        draft = fx("mapping-version/valid-draft-without-review.json")
        reviewed = dict(draft, revision_state="approved", preview_ref="preview-fixture-009",
                        review={"reviewer_ref": "reviewer-ref-fixture", "reviewed_at": "2026-12-08T05:00:00Z", "decision": "approved"})
        self.assertEqual(ref.immutable_revision_conflicts([draft, reviewed], "mapping_id", "mapping-version"), [])
        self.assertEqual(validate(reviewed, "mapping-version"), [])

    def test_template_actions_match_the_event_contract_action_allowlist(self):
        event_actions = set(EVENT["properties"]["action_type"]["enum"]) - {"none"}
        self.assertEqual(set(SCHEMAS["workflow-template"]["properties"]["allowed_actions"]["items"]["enum"]), event_actions)
        self.assertEqual(set(SCHEMAS["approved-plan"]["properties"]["allowed_actions"]["items"]["enum"]), event_actions)
        self.assertEqual(set(SCHEMAS["plan-use-claim"]["properties"]["requested_actions"]["items"]["enum"]), event_actions)

    def test_template_fields_and_locators_are_covered_by_the_mapping(self):
        mapping, template = fx("mapping-version/valid-approved.json"), fx("workflow-template/valid-deterministic.json")
        field_ids = {f["field_id"] for f in mapping["fields"]}
        self.assertEqual(set(template["permitted_field_ids"]), field_ids)
        locators = {f["source_locator_id"] for f in mapping["fields"]} | {f["destination_locator_id"] for f in mapping["fields"]}
        self.assertEqual(set(template["registered_locator_ids"]), locators)
        self.assertTrue(set(mapping["record_key_field_ids"]) <= field_ids)
        self.assertTrue(set(mapping["fingerprint_field_ids"]) <= field_ids)
        for fid in mapping["fingerprint_field_ids"]:
            self.assertIn(fid, field_ids)

    def test_unknown_or_missing_data_class_is_never_accepted(self):
        for name, fixture in (("site-profile", "site-profile/valid-source.json"), ("workflow-template", "workflow-template/valid-deterministic.json")):
            doc = fx(fixture)
            self.assertEqual(validate(doc, name), [])
            self.assertTrue(validate(dict(doc, data_class="UNKNOWN"), name))
            missing = dict(doc)
            del missing["data_class"]
            self.assertTrue(validate(missing, name))

    def test_uncertain_writes_and_approval_cannot_be_turned_off_in_a_template(self):
        template = fx("workflow-template/valid-deterministic.json")
        for field, bad in (("write_requires_approval", False), ("readback_required", False), ("uncertain_write_policy", "retry")):
            self.assertTrue(validate(dict(template, **{field: bad}), "workflow-template"), field)


class TestLedgerTable(unittest.TestCase):
    def test_canonical_table_is_valid_and_semantically_sound(self):
        self.assertEqual(validate(TABLE, "ledger-transition-table"), [])
        self.assertEqual(ref.check_table(TABLE), [])
        self.assertEqual(TABLE, fx("ledger-transition-table/valid-canonical.json"))

    def test_terminal_states_match_the_design(self):
        self.assertEqual({r["state"] for r in TABLE["states"] if r["terminal"]}, set(ref.TERMINAL))

    def mutated(self, fn):
        table = copy.deepcopy(TABLE)
        fn(table)
        return ref.check_table(table)

    def add(self, table, tid, src, dst, guards=("lease_fencing_required",)):
        table["transitions"].append({"transition_id": tid, "from": src, "to": dst, "guards": list(guards), "retry": "none"})

    def test_a_blind_resubmit_edge_is_rejected(self):
        errs = self.mutated(lambda t: self.add(t, "t_blind_a", "submitted_unknown", "ready"))
        self.assertTrue(any(e.startswith("TABLE_BLIND_RESUBMIT") for e in errs))
        errs = self.mutated(lambda t: self.add(t, "t_blind_b", "reconciliation_required", "ready"))
        self.assertTrue(any(e.startswith("TABLE_BLIND_RESUBMIT") for e in errs))
        for row in TABLE["transitions"]:
            if row["from"] in ref.UNCERTAIN and row["to"] in ref.PRE_WRITE:
                self.assertIn("absence_proof_required", row["guards"])
                self.assertEqual(row["from"], "reconciliation_required")

    def test_dropping_a_guard_or_adding_a_shortcut_is_rejected(self):
        def drop(table):
            for row in table["transitions"]:
                if row["transition_id"] == "t_resubmit_after_proof":
                    row["guards"].remove("absence_proof_required")
        self.assertTrue(any("BLIND_RESUBMIT" in e for e in self.mutated(drop)))

        def drop_readback(table):
            for row in table["transitions"]:
                if row["transition_id"] == "t_verify_after_submit":
                    row["guards"].remove("readback_match_required")
        self.assertTrue(any("VERIFIED_NEEDS_READBACK" in e for e in self.mutated(drop_readback)))
        self.assertTrue(any("VERIFIED_NEEDS_READBACK" in e for e in self.mutated(lambda t: self.add(t, "t_v", "ready", "verified_committed", ("lease_fencing_required", "readback_match_required")))))
        self.assertTrue(any("TERMINAL_HAS_EXIT" in e for e in self.mutated(lambda t: self.add(t, "t_exit", "verified_committed", "ready"))))
        self.assertTrue(any("SUBMIT_ONLY_FROM_PRE_SUBMIT_CHECKED" in e for e in self.mutated(lambda t: self.add(t, "t_sub", "ready", "submitted_unknown"))))
        self.assertTrue(any("UNCERTAIN_WRITE_SHORTCUT" in e for e in self.mutated(lambda t: self.add(t, "t_f", "submitted_unknown", "failed_nonretryable"))))
        self.assertTrue(any("MISSING_FENCING_GUARD" in e for e in self.mutated(lambda t: t["transitions"][0]["guards"].clear() or t["transitions"][0]["guards"].append("approved_plan_required"))))

    def test_every_table_row_is_expressible_as_a_schema_valid_ledger_transition(self):
        for row in TABLE["transitions"]:
            doc = ref_transition(row)
            self.assertEqual(validate(doc, "ledger-transition"), [], row["transition_id"])

    def test_the_schema_rejects_uncertain_to_pre_write_without_an_absence_proof(self):
        for before, after in itertools.product(sorted(ref.UNCERTAIN), sorted(ref.PRE_WRITE)):
            doc = ref_transition({"transition_id": "t_probe", "from": before, "to": after, "guards": ["lease_fencing_required"]})
            self.assertTrue(validate(doc, "ledger-transition"), (before, after))
            doc["guard_evidence"] = {"readback_evidence_id": "rbk-x", "readback_verdict": "absent", "absence_search_complete": False}
            self.assertTrue(validate(doc, "ledger-transition"), (before, after, "incomplete search"))
            doc["guard_evidence"]["absence_search_complete"] = True
            self.assertEqual(validate(doc, "ledger-transition"), [], (before, after, "proof"))

    def test_the_schema_requires_a_readback_match_for_verified_committed(self):
        for before in ("submitted_unknown", "reconciliation_required", "ready"):
            doc = ref_transition({"transition_id": "t_probe", "from": before, "to": "verified_committed", "guards": ["lease_fencing_required"]})
            self.assertTrue(validate(doc, "ledger-transition"))
            doc["guard_evidence"] = {"readback_evidence_id": "rbk-x", "readback_verdict": "match", "absence_search_complete": False}
            self.assertEqual(validate(doc, "ledger-transition"), [])


def ref_transition(row):
    """A schema-shaped ledger-transition for one table row (with the evidence its guards need)."""
    doc = {
        "schema_version": "1.0.0", "event_id": "evt-probe", "transition_id": row["transition_id"], "tenant_id": "tenant-fixture",
        "workflow_id": "wf-fixture", "run_id": "run-fixture-001", "job_id": "job-fixture-001", "record_key_hash": "a" * 64,
        "state_before": row["from"], "state_after": row["to"], "expected_record_version": 1,
        "lease": {"lease_id": "lease-x", "worker_id": "worker-fixture", "fencing_epoch": 1,
                  "issued_at": "2026-12-09T01:00:00Z", "expires_at": "2026-12-09T03:00:00Z"},
        "step_id": "step-1", "correlation_id": "corr-1", "idempotency_key_hash": "b" * 64, "reason_code": "PROBE",
        "observed_at": "2026-12-09T02:00:00Z",
    }
    guards = set(row["guards"])
    if "readback_match_required" in guards:
        doc["guard_evidence"] = {"readback_evidence_id": "rbk-x", "readback_verdict": "match", "absence_search_complete": False}
    if "absence_proof_required" in guards:
        doc["guard_evidence"] = {"readback_evidence_id": "rbk-x", "readback_verdict": "absent", "absence_search_complete": True}
    if row["from"] == "paused_manual":
        doc["paused_from_state"] = "submitted_unknown" if row["to"] == "reconciliation_required" else row["to"]
    return doc


class TestLedgerFencing(unittest.TestCase):
    def setUp(self):
        self.n = 0

    def step(self, record, tid, epoch=3, version=None, expires="2026-12-09T03:00:00Z", observed="2026-12-09T02:00:00Z", **extra):
        row = ref.find_transition(TABLE, tid)
        doc = ref_transition(row)
        self.n += 1
        doc["lease"] = dict(doc["lease"], fencing_epoch=epoch, expires_at=expires)
        doc["expected_record_version"] = record["version"] if version is None else version
        doc["idempotency_key_hash"] = f"{self.n:064x}"
        doc["observed_at"] = observed
        doc.update(extra)
        return doc

    def run_path(self, tids, epoch=3):
        record = ref.new_record()
        for tid in tids:
            record, code = ref.apply_transition(record, self.step(record, tid, epoch=epoch), TABLE)
            self.assertEqual(code, "OK", tid)
        return record

    HAPPY = ("t_discover", "t_extract", "t_validate", "t_mark_ready", "t_pre_submit_check", "t_submit")

    def test_happy_path_to_verified_committed_only_via_readback(self):
        record = self.run_path(self.HAPPY + ("t_verify_after_submit",))
        self.assertEqual((record["state"], record["version"]), ("verified_committed", 7))

    def test_duplicate_delivery_is_a_noop_not_a_second_write(self):
        record = self.run_path(self.HAPPY)
        doc = self.step(record, "t_to_reconciliation")
        once, code = ref.apply_transition(record, doc, TABLE)
        twice, code2 = ref.apply_transition(once, doc, TABLE)
        self.assertEqual((code, code2), ("OK", "DUPLICATE_DELIVERY_NOOP"))
        self.assertEqual(once, twice)

    def test_a_stale_worker_cannot_overwrite_after_a_newer_lease(self):
        record = self.run_path(self.HAPPY, epoch=3)
        newer, code = ref.apply_transition(record, self.step(record, "t_to_reconciliation", epoch=4), TABLE)
        self.assertEqual(code, "OK")
        late = self.step(newer, "t_pause_reconciliation_required", epoch=3)
        unchanged, code = ref.apply_transition(newer, late, TABLE)
        self.assertEqual(code, "STALE_FENCING_EPOCH")
        self.assertEqual(unchanged, newer)

    def test_stale_version_expired_lease_and_state_mismatch_are_denied(self):
        record = self.run_path(self.HAPPY)
        self.assertEqual(ref.apply_transition(record, self.step(record, "t_to_reconciliation", version=2), TABLE)[1], "STALE_RECORD_VERSION")
        self.assertEqual(ref.apply_transition(record, self.step(record, "t_to_reconciliation", expires="2026-12-09T02:00:00Z"), TABLE)[1], "LEASE_EXPIRED")
        self.assertEqual(ref.apply_transition(record, self.step(record, "t_discover"), TABLE)[1], "STATE_BEFORE_MISMATCH")
        self.assertEqual(ref.apply_transition(record, dict(self.step(record, "t_to_reconciliation"), transition_id="t_nope"), TABLE)[1], "UNKNOWN_TRANSITION")
        self.assertEqual(ref.apply_transition(record, dict(self.step(record, "t_to_reconciliation"), state_after="ready"), TABLE)[1], "ILLEGAL_TRANSITION")

    def test_no_blind_resubmit_after_an_uncertain_write(self):
        record = self.run_path(self.HAPPY)
        for tid in ("t_resubmit_after_proof", "t_pre_submit_check", "t_submit"):
            doc = self.step(record, tid)
            self.assertNotEqual(ref.apply_transition(record, doc, TABLE)[1], "OK", tid)
        record = self.run_path(self.HAPPY + ("t_to_reconciliation",))
        no_proof = self.step(record, "t_resubmit_after_proof")
        del no_proof["guard_evidence"]
        self.assertEqual(ref.apply_transition(record, no_proof, TABLE)[1], "GUARD_ABSENCE_PROOF_MISSING")
        weak = self.step(record, "t_resubmit_after_proof")
        weak["guard_evidence"] = dict(weak["guard_evidence"], absence_search_complete=False)
        self.assertEqual(ref.apply_transition(record, weak, TABLE)[1], "GUARD_ABSENCE_PROOF_MISSING")
        wrong = self.step(record, "t_resubmit_after_proof")
        wrong["guard_evidence"] = dict(wrong["guard_evidence"], readback_verdict="match")
        self.assertEqual(ref.apply_transition(record, wrong, TABLE)[1], "GUARD_ABSENCE_PROOF_MISSING")
        proven, code = ref.apply_transition(record, self.step(record, "t_resubmit_after_proof"), TABLE)
        self.assertEqual((code, proven["state"]), ("OK", "pre_submit_checked"))

    def test_verified_committed_needs_a_readback_match(self):
        record = self.run_path(self.HAPPY)
        doc = self.step(record, "t_verify_after_submit")
        del doc["guard_evidence"]
        self.assertEqual(ref.apply_transition(record, doc, TABLE)[1], "GUARD_READBACK_MATCH_MISSING")
        doc["guard_evidence"] = {"readback_evidence_id": "rbk-x", "readback_verdict": "absent", "absence_search_complete": True}
        self.assertEqual(ref.apply_transition(record, doc, TABLE)[1], "GUARD_READBACK_MATCH_MISSING")

    def test_a_paused_uncertain_record_resumes_only_to_reconciliation(self):
        record = self.run_path(self.HAPPY)
        paused, code = ref.apply_transition(record, self.step(record, "t_pause_submitted_unknown"), TABLE)
        self.assertEqual((code, paused["paused_from"]), ("OK", "submitted_unknown"))
        wrong = self.step(paused, "t_resume_to_pre_submit_checked", paused_from_state="submitted_unknown")
        self.assertEqual(ref.apply_transition(paused, wrong, TABLE)[1], "RESUME_TARGET_NOT_ALLOWED")
        lying = self.step(paused, "t_resume_to_reconciliation_required", paused_from_state="ready")
        self.assertEqual(ref.apply_transition(paused, lying, TABLE)[1], "PAUSED_FROM_MISMATCH")
        resumed, code = ref.apply_transition(paused, self.step(paused, "t_resume_to_reconciliation_required", paused_from_state="submitted_unknown"), TABLE)
        self.assertEqual((code, resumed["state"], resumed["paused_from"]), ("OK", "reconciliation_required", None))

    def test_a_pre_write_pause_resumes_to_where_it_paused(self):
        record = self.run_path(self.HAPPY[:3])
        paused, _ = ref.apply_transition(record, self.step(record, "t_pause_validated"), TABLE)
        resumed, code = ref.apply_transition(paused, self.step(paused, "t_resume_to_validated", paused_from_state="validated"), TABLE)
        self.assertEqual((code, resumed["state"]), ("OK", "validated"))
        skip = self.step(paused, "t_resume_to_ready", paused_from_state="validated")
        self.assertEqual(ref.apply_transition(paused, skip, TABLE)[1], "RESUME_TARGET_NOT_ALLOWED")


class TestApprovedPlan(unittest.TestCase):
    def load(self, rel):
        return fx(rel)

    def test_valid_plans_have_matching_hashes_and_a_forward_validity_window(self):
        for name in ("write-plan", "read-only-plan"):
            plan = fx(f"approved-plan/valid-{name}.json")
            self.assertEqual(ref.canonical_hash(plan, "approved-plan"), plan["plan_hash"])
            self.assertLess(plan["issued_at"], plan["expires_at"])
            self.assertLessEqual(plan["approval"]["decided_at"], plan["issued_at"])
        plan = fx("approved-plan/valid-write-plan.json")
        template = fx("workflow-template/valid-deterministic.json")
        self.assertEqual(plan["template_ref"]["content_hash"], template["content_hash"])
        self.assertTrue(set(plan["allowed_actions"]) <= set(template["allowed_actions"]))
        self.assertTrue(set(plan["allowed_field_ids"]) <= set(template["permitted_field_ids"]))
        self.assertLessEqual(plan["max_records"], template["max_records"])

    def test_scenarios_deny_replay_escalation_expiry_and_changed_payload(self):
        paths = sorted((FIX / "scenarios").glob("plan-use-*.json"))
        self.assertGreaterEqual(len(paths), 10)
        seen_codes = set()
        for path in paths:
            sc = json.loads(path.read_text(encoding="utf-8"))
            plan = dict(fx(sc["plan"]), **sc["plan_patch"])
            claim = dict(fx(sc["claim"]), **sc["claim_patch"])
            if not sc["plan_patch"]:
                self.assertEqual(validate(plan, "approved-plan"), [], path.name)
            self.assertEqual(validate(claim, "plan-use-claim"), [], path.name)
            denials = ref.verify_plan_use(plan, claim, sc["now"], sc["revoked_plan_ids"], sc["seen_claim_ids"], sc["approval_bindings"])
            self.assertEqual(denials, sc["expected_denials"], path.name)
            seen_codes.update(denials)
        for code in ("PLAN_CLAIM_REPLAYED", "PLAN_ACTION_ESCALATION", "PLAN_FIELD_ESCALATION", "PLAN_EXPIRED",
                     "PLAN_HASH_MISMATCH", "PLAN_REVOKED", "PLAN_RECORD_CAP_EXCEEDED", "PLAN_TENANT_MISMATCH",
                     "PLAN_MAPPING_CHANGED", "PLAN_SITE_PROFILE_CHANGED", "PLAN_APPROVAL_REUSED", "PLAN_RUN_MISMATCH"):
            self.assertIn(code, seen_codes)

    def test_expiry_boundary_is_exclusive(self):
        plan, claim = fx("approved-plan/valid-write-plan.json"), fx("plan-use-claim/valid-within-plan.json")
        self.assertEqual(ref.verify_plan_use(plan, claim, "2026-12-09T12:59:59Z"), [])
        self.assertEqual(ref.verify_plan_use(plan, claim, plan["expires_at"]), ["PLAN_EXPIRED"])

    def test_the_approver_is_an_opaque_reference_not_pii(self):
        pattern = SCHEMAS["approved-plan"]["properties"]["approval"]["properties"]["approver_ref"]["pattern"]
        for bad in ("person@example.test", "Full Name", "+628123456789", "a" * 129):
            self.assertIsNone(re.search(pattern, bad), bad)
        self.assertRegex("approver-ref-fixture", pattern)


class TestReadbackAndReconciliation(unittest.TestCase):
    MATCH = fx("readback-evidence/valid-match-after-toast.json")
    ABSENT = fx("readback-evidence/valid-absent-complete-search.json")
    AMBIGUOUS = fx("readback-evidence/valid-ambiguous-incomplete-search.json")

    def test_fixture_evidence_is_semantically_consistent(self):
        for ev in (self.MATCH, self.ABSENT, self.AMBIGUOUS):
            self.assertEqual(ref.check_readback(ev), [])
        self.assertTrue(ref.is_absence_proof(self.ABSENT))
        self.assertFalse(ref.is_absence_proof(self.AMBIGUOUS))
        self.assertFalse(ref.is_absence_proof(self.MATCH))

    def test_a_toast_or_timeout_alone_never_proves_anything(self):
        self.assertEqual(self.MATCH["submit_signal"], "toast")
        # The toast is recorded; the match rests on independent fingerprints and field results.
        broken = dict(self.MATCH, destination_fingerprint="9" * 64)
        self.assertEqual(ref.check_readback(broken), ["READBACK_MATCH_NOT_PROVEN"])
        partial = copy.deepcopy(self.MATCH)
        partial["field_results"][1]["result"] = "mismatch"
        self.assertEqual(ref.check_readback(partial), ["READBACK_MATCH_NOT_PROVEN"])
        empty = dict(self.MATCH, field_results=[])
        self.assertEqual(ref.check_readback(empty), ["READBACK_MATCH_NOT_PROVEN"])

    def test_absence_is_a_proof_only_after_a_complete_independent_search(self):
        self.assertFalse(ref.is_absence_proof(dict(self.ABSENT, absence_search_complete=False)))
        self.assertTrue(ref.check_readback(dict(self.AMBIGUOUS, absence_search_complete=True)))
        self.assertTrue(ref.check_readback(dict(self.ABSENT, destination_record_ref_hash="d" * 64)))

    def test_outcomes_link_to_evidence_and_never_commit_or_resubmit_without_it(self):
        commit = fx("reconciliation-outcome/valid-verified-after-readback-match.json")
        resub = fx("reconciliation-outcome/valid-resubmit-after-absence-proof.json")
        self.assertEqual(ref.check_outcome(commit, self.MATCH), [])
        self.assertEqual(ref.check_outcome(resub, self.ABSENT), [])
        self.assertEqual(ref.check_outcome(resub, self.AMBIGUOUS), ["OUTCOME_EVIDENCE_NOT_LINKED"])
        weak = dict(self.ABSENT, absence_search_complete=False)
        self.assertEqual(ref.check_outcome(resub, weak), ["OUTCOME_BLIND_RESUBMIT"])
        self.assertEqual(ref.check_outcome(resub, None), ["OUTCOME_EVIDENCE_NOT_LINKED"])
        self.assertEqual(ref.check_outcome(commit, dict(self.ABSENT, evidence_id=commit["readback_evidence_id"])),
                         ["OUTCOME_COMMIT_WITHOUT_READBACK_MATCH"])
        for path in sorted((FIX / "reconciliation-outcome").glob("valid-*.json")):
            out = json.loads(path.read_text(encoding="utf-8"))
            evidence = {"rbk-fixture-001": self.MATCH, "rbk-fixture-002": self.ABSENT}.get(out.get("readback_evidence_id"))
            self.assertEqual(ref.check_outcome(out, evidence), [], path.name)

    def test_schema_makes_a_blind_resubmit_inexpressible(self):
        base = fx("reconciliation-outcome/valid-resubmit-after-absence-proof.json")
        for verdict, complete, performed, uncertain, with_evidence in itertools.product(
            ("match", "absent", "ambiguous", "unavailable"), (True, False), (True, False), (True, False), (True, False)
        ):
            doc = dict(base, readback_verdict=verdict, absence_search_complete=complete,
                       destination_check_performed=performed, write_uncertain=uncertain)
            if not with_evidence:
                doc.pop("readback_evidence_id")
            ok = validate(doc, "reconciliation-outcome") == []
            proven = verdict == "absent" and complete and performed and with_evidence
            self.assertEqual(ok, proven, (verdict, complete, performed, uncertain, with_evidence))

    def test_class_table_is_consistent_with_the_outcome_schema(self):
        self.assertEqual(validate(CLASS_TABLE, "reconciliation-class-table"), [])
        self.assertEqual(CLASS_TABLE, fx("reconciliation-class-table/valid-canonical.json"))
        self.assertEqual(ref.check_class_table(CLASS_TABLE), [])
        pairs = {}
        for br in SCHEMAS["reconciliation-outcome"]["oneOf"]:
            props = br.get("properties", {})
            if "failure_class" in props:
                pairs[props["failure_class"]["enum"][0]] = props["next_action"]["enum"][0]
        self.assertEqual(pairs, {row["failure_class"]: row["next_actions"][0] for row in CLASS_TABLE["classes"]})
        self.assertEqual(set(SCHEMAS["reconciliation-outcome"]["properties"]["failure_class"]["enum"]), set(ref.FAILURE_CLASSES))
        self.assertEqual(set(SCHEMAS["ledger-transition"]["properties"]["failure_class"]["enum"]), set(ref.FAILURE_CLASSES))

    def test_class_table_mutations_are_caught(self):
        bad = copy.deepcopy(CLASS_TABLE)
        bad["classes"][2]["automatic_retry_allowed"] = True
        self.assertTrue(ref.check_class_table(bad))
        bad = copy.deepcopy(CLASS_TABLE)
        bad["classes"][0]["next_actions"] = ["resubmit_after_absence_proof"]
        self.assertTrue(ref.check_class_table(bad))
        bad = copy.deepcopy(CLASS_TABLE)
        bad["classes"][5]["failure_class"] = "destination_unknown"
        self.assertEqual(ref.check_class_table(bad), ["CLASSES_NOT_EXACT"])

    def test_target_states_of_the_classes_are_reachable_in_the_state_table(self):
        for row in CLASS_TABLE["classes"]:
            target = row["target_state"]
            if target == "unchanged":
                continue
            self.assertTrue(any(tr["to"] == target for tr in TABLE["transitions"]), target)
        states = {s["state"] for s in TABLE["states"]}
        self.assertTrue({row["target_state"] for row in CLASS_TABLE["classes"]} - {"unchanged"} <= states)


class TestRollupAndReport(unittest.TestCase):
    def test_valid_rollups_and_reports_satisfy_the_invariants(self):
        for path in sorted((FIX / "transfer-progress-rollup").glob("valid-*.json")):
            self.assertEqual(ref.check_rollup(json.loads(path.read_text(encoding="utf-8"))), [], path.name)
        for path in sorted((FIX / "transfer-export-report").glob("valid-*.json")):
            self.assertEqual(ref.check_report(json.loads(path.read_text(encoding="utf-8"))), [], path.name)

    def test_scenarios_catch_wrong_totals_hidden_uncertainty_and_fake_success(self):
        paths = sorted((FIX / "scenarios").glob("progress-*.json")) + sorted((FIX / "scenarios").glob("export-*.json"))
        self.assertGreaterEqual(len(paths), 9)
        for path in paths:
            sc = json.loads(path.read_text(encoding="utf-8"))
            doc = fx(sc["base"])
            for key, value in sc["patch"].items():
                if value is None:
                    doc.pop(key)
                else:
                    doc[key] = value
            name = "transfer-progress-rollup" if sc["kind"] == "transfer-progress-rollup" else "transfer-export-report"
            self.assertEqual(validate(doc, name), [], f"{path.name} must be schema-valid and fail only on semantics")
            check = ref.check_rollup if name == "transfer-progress-rollup" else ref.check_report
            self.assertEqual(check(doc), sc["expected_errors"], path.name)

    def events(self):
        def ev(key, version, state, **extra):
            return dict({"record_key_hash": key * 64, "record_version": version, "state": state}, **extra)
        return [
            ev("a", 1, "discovered"), ev("a", 2, "extracted"), ev("a", 3, "validated"), ev("a", 4, "ready"),
            ev("a", 5, "pre_submit_checked"), ev("a", 6, "submitted_unknown"), ev("a", 7, "verified_committed"),
            ev("b", 1, "discovered"), ev("b", 2, "failed_nonretryable", failure_class="nonretryable_input"),
            ev("c", 1, "discovered"), ev("c", 2, "submitted_unknown"), ev("c", 3, "paused_manual", paused_from="submitted_unknown"),
            ev("d", 1, "discovered"), ev("d", 2, "extracted"),
            ev("e", 1, "discovered"), ev("e", 2, "duplicate_skipped"),
        ]

    def test_replayed_duplicated_and_out_of_order_events_give_the_same_counters(self):
        events = self.events()
        expected = ref.bucket_counts(ref.latest_record_states(events))
        self.assertEqual(expected["total_discovered"], 5)
        self.assertEqual(expected["buckets"], {"in_progress": 1, "verified_committed": 1, "duplicate_skipped": 1, "rejected": 1,
                                                "paused": 0, "uncertain": 1, "failed": 0})
        self.assertEqual(expected["paused_manual_with_unconfirmed_write"], 1)
        for perm in (list(reversed(events)), events + events, events[7:] + events[:7]):
            self.assertEqual(ref.bucket_counts(ref.latest_record_states(perm)), expected)
        doc = dict(fx("transfer-progress-rollup/valid-running-fresh.json"), **expected)
        self.assertEqual(validate(doc, "transfer-progress-rollup"), [])
        self.assertEqual(ref.check_counts(doc), [])

    def test_totals_always_equal_the_sum_of_per_state_counts_for_generated_populations(self):
        for counts in itertools.product((0, 1, 5), repeat=3):
            latest = ([{"state": "verified_committed"}] * counts[0] + [{"state": "failed_nonretryable", "failure_class": "policy_denied"}] * counts[1]
                      + [{"state": "paused_manual", "paused_from": "reconciliation_required"}] * counts[2])
            agg = ref.bucket_counts(latest)
            self.assertEqual(agg["total_discovered"], sum(agg["by_state"].values()))
            self.assertEqual(agg["total_discovered"], sum(agg["buckets"].values()))
            self.assertEqual(ref.check_counts(agg), [])

    def test_stale_or_missing_evidence_is_never_fresh(self):
        doc = fx("transfer-progress-rollup/valid-running-fresh.json")
        for key in ("last_event_at", "last_worker_heartbeat_at"):
            freshness = {k: v for k, v in doc["freshness"].items() if k != key}
            self.assertTrue(validate(dict(doc, freshness=freshness), "transfer-progress-rollup"), key)
            self.assertEqual(validate(dict(doc, freshness=dict(freshness, status="unknown")), "transfer-progress-rollup"), [], key)

    def test_nothing_in_a_report_can_carry_a_record_value(self):
        report = SCHEMAS["transfer-export-report"]
        item = report["properties"]["exceptions"]["items"]["properties"]
        self.assertEqual(set(item), {"record_key_hash", "state", "reason_code", "failure_class", "operator_decision", "evidence_ref"})
        self.assertEqual(report["properties"]["masking"]["properties"]["record_values_included"]["const"], False)
        self.assertEqual(report["properties"]["masking"]["properties"]["applied"]["const"], True)


if __name__ == "__main__":
    unittest.main()
