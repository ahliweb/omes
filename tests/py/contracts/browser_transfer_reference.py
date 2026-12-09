"""Reference semantics for contracts/browser-transfer/v1 (issues #300-#304).

The JSON Schemas in contracts/browser-transfer/v1 can only express shape. The
rules that need two documents, a clock or a table lookup live here as small,
stdlib-only reference checks, so that AWCMS (ledger, approvals, reports) and the
Hermes adapter can be tested against the same behaviour. This is a test-side
reference, NOT an OMES runtime: OMES does not run a ledger, a scheduler or a
browser (ADR-0033, AGENTS.md section 2), and nothing here is imported by
lib/omes.

Denial and error codes are stable strings; the contract tests pin them.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[3]
V1 = REPO_ROOT / "contracts" / "browser-transfer" / "v1"

STATES = (
    "discovered",
    "extracted",
    "validated",
    "ready",
    "pre_submit_checked",
    "submitted_unknown",
    "verified_committed",
    "duplicate_skipped",
    "reconciliation_required",
    "paused_manual",
    "failed_nonretryable",
)
TERMINAL = frozenset({"verified_committed", "duplicate_skipped", "failed_nonretryable"})
PRE_WRITE = frozenset({"discovered", "extracted", "validated", "ready", "pre_submit_checked"})
UNCERTAIN = frozenset({"submitted_unknown", "reconciliation_required"})
FAILURE_CLASSES = (
    "retryable_read",
    "nonretryable_input",
    "needs_login",
    "policy_denied",
    "destination_unknown",
    "manual_required",
)
BUCKETS = ("in_progress", "verified_committed", "duplicate_skipped", "rejected", "paused", "uncertain", "failed")

# Fields that are not part of a document's immutable content hash (they change
# when a revision is published, reviewed or retired, not when its content does).
HASH_OMIT = {
    "site-profile": ("content_hash", "revision_state"),
    "workflow-template": ("content_hash", "revision_state"),
    "mapping-version": ("content_hash", "revision_state", "review", "preview_ref"),
    "approved-plan": ("plan_hash",),
}


def canonical_hash(doc: dict[str, Any], kind: str) -> str:
    """sha256 over a sorted-key, compact JSON rendering. A consumer implementing
    RFC 8785 gets the same bytes for the ASCII/integer documents of this contract."""
    omit = HASH_OMIT[kind]
    body = {k: v for k, v in doc.items() if k not in omit}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def load(name: str) -> Any:
    return json.loads((V1 / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# #301 ledger transition table and fencing
# ---------------------------------------------------------------------------

def check_table(table: dict[str, Any]) -> list[str]:
    """Semantic checks of ledger-transition-table.json beyond its schema."""
    errors: list[str] = []
    state_rows = {row["state"]: row for row in table["states"]}
    if set(state_rows) != set(STATES) or len(table["states"]) != len(STATES):
        errors.append("TABLE_STATES_NOT_EXACT: states must list every record state exactly once")
        return errors
    for state, row in state_rows.items():
        if row["terminal"] != (state in TERMINAL):
            errors.append(f"TABLE_TERMINAL_MISMATCH: {state}")

    ids: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    outgoing: dict[str, int] = {state: 0 for state in STATES}
    outgoing["none"] = 0
    for tr in table["transitions"]:
        tid, src, dst, guards = tr["transition_id"], tr["from"], tr["to"], set(tr["guards"])
        if tid in ids:
            errors.append(f"TABLE_DUPLICATE_ID: {tid}")
        ids.add(tid)
        if (src, dst) in pairs:
            errors.append(f"TABLE_DUPLICATE_PAIR: {src}->{dst}")
        pairs.add((src, dst))
        outgoing[src] += 1
        if "lease_fencing_required" not in guards:
            errors.append(f"TABLE_MISSING_FENCING_GUARD: {tid}")
        if src == "none" and dst != "discovered":
            errors.append(f"TABLE_BAD_INITIAL: {tid}")
        if src in TERMINAL:
            errors.append(f"TABLE_TERMINAL_HAS_EXIT: {tid}")
        if dst == "submitted_unknown" and src != "pre_submit_checked":
            errors.append(f"TABLE_SUBMIT_ONLY_FROM_PRE_SUBMIT_CHECKED: {tid}")
        if dst == "verified_committed":
            if src not in UNCERTAIN or "readback_match_required" not in guards:
                errors.append(f"TABLE_VERIFIED_NEEDS_READBACK_AFTER_SUBMIT: {tid}")
        if src in UNCERTAIN and dst in PRE_WRITE | {"failed_nonretryable"}:
            # The "no blind resubmit after an uncertain write" invariant.
            if src == "submitted_unknown" or "absence_proof_required" not in guards:
                errors.append(f"TABLE_BLIND_RESUBMIT: {tid}")
        if src == "submitted_unknown" and dst in {"duplicate_skipped", "failed_nonretryable"}:
            errors.append(f"TABLE_UNCERTAIN_WRITE_SHORTCUT: {tid}")
        if dst == "duplicate_skipped" and src in UNCERTAIN and "readback_match_required" not in guards:
            errors.append(f"TABLE_DUPLICATE_NEEDS_READBACK: {tid}")
        if src == "paused_manual":
            for needed in ("human_resume_required", "resume_matches_paused_from"):
                if needed not in guards:
                    errors.append(f"TABLE_RESUME_MISSING_GUARD: {tid} lacks {needed}")
    for state in STATES:
        if state not in TERMINAL and outgoing[state] == 0:
            errors.append(f"TABLE_DEAD_END: {state} has no exit")
    # Reachability from "none".
    seen = {"none"}
    frontier = ["none"]
    while frontier:
        cur = frontier.pop()
        for tr in table["transitions"]:
            if tr["from"] == cur and tr["to"] not in seen:
                seen.add(tr["to"])
                frontier.append(tr["to"])
    for state in STATES:
        if state not in seen:
            errors.append(f"TABLE_UNREACHABLE: {state}")
    # Rollup buckets partition the states.
    covered: list[str] = []
    for bucket in table["rollup"]["buckets"]:
        covered.extend(bucket["states"])
    if sorted(covered) != sorted(STATES):
        errors.append("TABLE_ROLLUP_NOT_A_PARTITION: every state must be in exactly one bucket")
    return errors


def find_transition(table: dict[str, Any], transition_id: str) -> dict[str, Any] | None:
    for tr in table["transitions"]:
        if tr["transition_id"] == transition_id:
            return tr
    return None


def new_record() -> dict[str, Any]:
    return {"state": "none", "version": 0, "highest_epoch": 0, "paused_from": None, "idem": set()}


def apply_transition(record: dict[str, Any], tr: dict[str, Any], table: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Ledger-side acceptance of one ledger-transition document. Returns the
    (possibly unchanged) record and a stable code; "OK" means committed.
    A replayed idempotency key is a no-op, not an error (at-least-once delivery)."""
    if tr["idempotency_key_hash"] in record["idem"]:
        return record, "DUPLICATE_DELIVERY_NOOP"
    if tr["expected_record_version"] != record["version"]:
        return record, "STALE_RECORD_VERSION"
    lease = tr["lease"]
    if lease["fencing_epoch"] < record["highest_epoch"]:
        return record, "STALE_FENCING_EPOCH"
    if lease["expires_at"] <= tr["observed_at"]:
        return record, "LEASE_EXPIRED"
    if tr["state_before"] != record["state"]:
        return record, "STATE_BEFORE_MISMATCH"
    row = find_transition(table, tr["transition_id"])
    if row is None:
        return record, "UNKNOWN_TRANSITION"
    if row["from"] != tr["state_before"] or row["to"] != tr["state_after"]:
        return record, "ILLEGAL_TRANSITION"
    guards = set(row["guards"])
    evidence = tr.get("guard_evidence")
    if "readback_match_required" in guards and not (evidence and evidence["readback_verdict"] == "match"):
        return record, "GUARD_READBACK_MATCH_MISSING"
    if "absence_proof_required" in guards and not (
        evidence and evidence["readback_verdict"] == "absent" and evidence["absence_search_complete"] is True
    ):
        return record, "GUARD_ABSENCE_PROOF_MISSING"
    if "resume_matches_paused_from" in guards:
        paused_from = tr.get("paused_from_state")
        if paused_from != record["paused_from"]:
            return record, "PAUSED_FROM_MISMATCH"
        expected = "reconciliation_required" if paused_from in UNCERTAIN else paused_from
        if tr["state_after"] != expected:
            return record, "RESUME_TARGET_NOT_ALLOWED"
    updated = dict(record)
    updated["idem"] = set(record["idem"]) | {tr["idempotency_key_hash"]}
    updated["state"] = tr["state_after"]
    updated["version"] = record["version"] + 1
    updated["highest_epoch"] = max(record["highest_epoch"], lease["fencing_epoch"])
    if tr["state_after"] == "paused_manual":
        updated["paused_from"] = tr["state_before"]
    elif record["state"] == "paused_manual":
        updated["paused_from"] = None
    return updated, "OK"


def bucket_counts(latest: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate from the latest state of each record (never from event counts).
    Each item: {state, paused_from?, failure_class?}."""
    by_state = {state: 0 for state in STATES}
    paused_unconfirmed = 0
    rejected = 0
    for rec in latest:
        by_state[rec["state"]] += 1
        if rec["state"] == "paused_manual" and rec.get("paused_from") in UNCERTAIN:
            paused_unconfirmed += 1
        if rec["state"] == "failed_nonretryable" and rec.get("failure_class") in ("nonretryable_input", "policy_denied"):
            rejected += 1
    total = sum(by_state.values())
    buckets = {
        "in_progress": sum(by_state[s] for s in PRE_WRITE),
        "verified_committed": by_state["verified_committed"],
        "duplicate_skipped": by_state["duplicate_skipped"],
        "rejected": rejected,
        "paused": by_state["paused_manual"] - paused_unconfirmed,
        "uncertain": by_state["submitted_unknown"] + by_state["reconciliation_required"] + paused_unconfirmed,
        "failed": by_state["failed_nonretryable"] - rejected,
    }
    return {
        "total_discovered": total,
        "by_state": by_state,
        "paused_manual_with_unconfirmed_write": paused_unconfirmed,
        "buckets": buckets,
    }


def latest_record_states(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replay-safe fold: the highest record_version per record wins, so duplicate
    and out-of-order delivery produce the same counters."""
    latest: dict[str, dict[str, Any]] = {}
    for ev in events:
        cur = latest.get(ev["record_key_hash"])
        if cur is None or ev["record_version"] > cur["record_version"]:
            latest[ev["record_key_hash"]] = ev
    return [{"state": e["state"], "paused_from": e.get("paused_from"), "failure_class": e.get("failure_class")}
            for e in latest.values()]


# ---------------------------------------------------------------------------
# #304 rollup and report invariants
# ---------------------------------------------------------------------------

TERMINAL_RUN_STATES = frozenset({"completed", "completed_with_exceptions", "failed", "cancelled"})


def check_counts(doc: dict[str, Any]) -> list[str]:
    """totals = sum of per-state counts, and buckets derive from them."""
    errors: list[str] = []
    by_state = doc["by_state"]
    buckets = doc["buckets"]
    total = doc["total_discovered"]
    if sum(by_state.values()) != total:
        errors.append("COUNTS_TOTAL_NOT_SUM_OF_STATES")
    if sum(buckets.values()) != total:
        errors.append("COUNTS_TOTAL_NOT_SUM_OF_BUCKETS")
    unconfirmed = doc["paused_manual_with_unconfirmed_write"]
    if unconfirmed > by_state["paused_manual"]:
        errors.append("COUNTS_UNCONFIRMED_PAUSED_EXCEEDS_PAUSED")
        return errors
    if buckets["in_progress"] != sum(by_state[s] for s in PRE_WRITE):
        errors.append("COUNTS_IN_PROGRESS_MISMATCH")
    if buckets["verified_committed"] != by_state["verified_committed"]:
        errors.append("COUNTS_VERIFIED_MISMATCH")
    if buckets["duplicate_skipped"] != by_state["duplicate_skipped"]:
        errors.append("COUNTS_DUPLICATE_MISMATCH")
    if buckets["paused"] != by_state["paused_manual"] - unconfirmed:
        errors.append("COUNTS_PAUSED_MISMATCH")
    if buckets["uncertain"] != by_state["submitted_unknown"] + by_state["reconciliation_required"] + unconfirmed:
        errors.append("COUNTS_UNCERTAIN_MISMATCH")
    if buckets["rejected"] + buckets["failed"] != by_state["failed_nonretryable"]:
        errors.append("COUNTS_FAILED_SPLIT_MISMATCH")
    return errors


def check_run_outcome(doc: dict[str, Any]) -> list[str]:
    """A partially failed, uncertain or incompletely observed run must never read as a clean success."""
    errors: list[str] = []
    buckets = doc["buckets"]
    state = doc["run_state"]
    exceptions = buckets["rejected"] + buckets["failed"] + buckets["paused"] + buckets["uncertain"]
    gaps = doc["unreconciled_event_gaps"]
    if state == "completed":
        if buckets["verified_committed"] + buckets["duplicate_skipped"] != doc["total_discovered"] or gaps:
            errors.append("PARTIAL_FAILURE_SHOWN_AS_SUCCESS")
    if state == "completed_with_exceptions":
        if buckets["in_progress"] or exceptions == 0:
            errors.append("COMPLETED_WITH_EXCEPTIONS_INCONSISTENT")
    return errors


def check_rollup(doc: dict[str, Any]) -> list[str]:
    errors = check_counts(doc)
    if not errors:
        errors.extend(check_run_outcome(doc))
    return errors


def check_report(doc: dict[str, Any]) -> list[str]:
    totals = doc["totals"]
    errors = check_counts(totals)
    if errors:
        return errors
    view = {"run_state": doc["run_state"], "unreconciled_event_gaps": doc["unreconciled_event_gaps"], **totals}
    errors.extend(check_run_outcome(view))
    buckets = totals["buckets"]
    exception_total = buckets["rejected"] + buckets["failed"] + buckets["paused"] + buckets["uncertain"]
    if not doc["exceptions_truncated"] and len(doc["exceptions"]) != exception_total:
        errors.append("REPORT_EXCEPTION_COUNT_MISMATCH")
    if len(doc["exceptions"]) > exception_total:
        errors.append("REPORT_MORE_EXCEPTIONS_THAN_BUCKETS")
    if doc["run_state"] in TERMINAL_RUN_STATES and "finished_at" not in doc:
        errors.append("REPORT_TERMINAL_WITHOUT_FINISHED_AT")
    return errors


# ---------------------------------------------------------------------------
# #302 approved-plan use
# ---------------------------------------------------------------------------

def verify_plan_use(
    plan: dict[str, Any],
    claim: dict[str, Any],
    now: str,
    revoked_plan_ids: Iterable[str] = (),
    seen_claim_ids: Iterable[str] = (),
    approval_bindings: dict[str, str] | None = None,
) -> list[str]:
    """Every reason a worker's claim to act under an approved plan must be denied
    (empty list means allowed). The checks are deterministic and run outside any model."""
    denials: list[str] = []
    if canonical_hash(plan, "approved-plan") != plan["plan_hash"] or claim["plan_hash"] != plan["plan_hash"]:
        denials.append("PLAN_HASH_MISMATCH")
    if plan["plan_id"] in set(revoked_plan_ids):
        denials.append("PLAN_REVOKED")
    if now < plan["issued_at"]:
        denials.append("PLAN_NOT_YET_VALID")
    if now >= plan["expires_at"]:
        denials.append("PLAN_EXPIRED")
    if claim["tenant_id"] != plan["tenant_id"]:
        denials.append("PLAN_TENANT_MISMATCH")
    if claim["plan_id"] != plan["plan_id"] or claim["run_id"] != plan["run_id"] or claim["workflow_id"] != plan["workflow_id"]:
        denials.append("PLAN_RUN_MISMATCH")
    bound = (approval_bindings or {}).get(plan["approval"]["approval_id"])
    if bound is not None and bound != plan["plan_id"]:
        denials.append("PLAN_APPROVAL_REUSED")
    if claim["claim_id"] in set(seen_claim_ids):
        denials.append("PLAN_CLAIM_REPLAYED")
    for label, name in (("source_site_profile", "PLAN_SITE_PROFILE_CHANGED"), ("destination_site_profile", "PLAN_SITE_PROFILE_CHANGED")):
        if claim[label] != plan[label] and name not in denials:
            denials.append(name)
    if claim["mapping_ref"] != plan["mapping_ref"]:
        denials.append("PLAN_MAPPING_CHANGED")
    if not set(claim["requested_actions"]) <= set(plan["allowed_actions"]):
        denials.append("PLAN_ACTION_ESCALATION")
    if not set(claim["requested_field_ids"]) <= set(plan["allowed_field_ids"]):
        denials.append("PLAN_FIELD_ESCALATION")
    if claim["cumulative_record_count"] > plan["max_records"]:
        denials.append("PLAN_RECORD_CAP_EXCEEDED")
    return denials


# ---------------------------------------------------------------------------
# #303 read-back evidence and reconciliation outcome
# ---------------------------------------------------------------------------

def check_readback(ev: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    verdict = ev["verdict"]
    results = [fr["result"] for fr in ev["field_results"]]
    same = ev.get("destination_fingerprint") == ev["source_fingerprint"]
    if verdict == "match":
        if not same or not results or any(r != "match" for r in results):
            errors.append("READBACK_MATCH_NOT_PROVEN")
    if verdict == "mismatch" and same and all(r == "match" for r in results) and results:
        errors.append("READBACK_MISMATCH_WITHOUT_DIFFERENCE")
    if verdict == "absent" and ("destination_fingerprint" in ev or "destination_record_ref_hash" in ev):
        errors.append("READBACK_ABSENT_WITH_DESTINATION_DATA")
    if verdict != "absent" and ev["absence_search_complete"]:
        errors.append("READBACK_COMPLETE_SEARCH_ONLY_FOR_ABSENT")
    return errors


def is_absence_proof(ev: dict[str, Any]) -> bool:
    """The only evidence that permits a fresh submit after an uncertain write."""
    return (
        ev["verdict"] == "absent"
        and ev["absence_search_complete"] is True
        and ev["independent_of_submit_path"] is True
        and not check_readback(ev)
    )


CLASS_ACTIONS = {
    "retryable_read": ("retry_read",),
    "nonretryable_input": ("fail_nonretryable",),
    "needs_login": ("pause_for_login",),
    "policy_denied": ("deny_policy",),
    "destination_unknown": ("keep_reconciliation_required",),
    "manual_required": ("route_manual_review",),
}
RESOLVED_ACTIONS = ("mark_verified_committed", "skip_as_duplicate", "resubmit_after_absence_proof")


def check_outcome(out: dict[str, Any], evidence: dict[str, Any] | None = None) -> list[str]:
    errors: list[str] = []
    action = out["next_action"]
    cls = out.get("failure_class")
    if action in RESOLVED_ACTIONS:
        if cls is not None:
            errors.append("OUTCOME_RESOLVED_WITH_FAILURE_CLASS")
        if evidence is None or evidence["evidence_id"] != out.get("readback_evidence_id"):
            errors.append("OUTCOME_EVIDENCE_NOT_LINKED")
        elif action == "resubmit_after_absence_proof" and not is_absence_proof(evidence):
            errors.append("OUTCOME_BLIND_RESUBMIT")
        elif action in ("mark_verified_committed", "skip_as_duplicate") and (
            evidence["verdict"] != "match" or check_readback(evidence)
        ):
            errors.append("OUTCOME_COMMIT_WITHOUT_READBACK_MATCH")
    else:
        if cls is None or action not in CLASS_ACTIONS.get(cls, ()):
            errors.append("OUTCOME_ACTION_NOT_ALLOWED_FOR_CLASS")
        if out["write_uncertain"] and action in ("fail_nonretryable", "deny_policy"):
            errors.append("OUTCOME_FAIL_ON_UNCERTAIN_WRITE")
    return errors


def check_class_table(table: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    names = [row["failure_class"] for row in table["classes"]]
    if sorted(names) != sorted(FAILURE_CLASSES):
        errors.append("CLASSES_NOT_EXACT")
        return errors
    for row in table["classes"]:
        cls = row["failure_class"]
        if row["automatic_retry_allowed"] != (cls == "retryable_read"):
            errors.append(f"CLASSES_AUTOMATIC_RETRY_ONLY_FOR_READS: {cls}")
        if tuple(row["next_actions"]) != CLASS_ACTIONS[cls]:
            errors.append(f"CLASSES_ACTIONS_DIFFER_FROM_OUTCOME_SCHEMA: {cls}")
    return errors


def immutable_revision_conflicts(docs: Iterable[dict[str, Any]], id_field: str, kind: str) -> list[str]:
    """A published revision never changes: the same (id, revision) with another content hash is a conflict."""
    seen: dict[tuple[str, int], str] = {}
    conflicts: list[str] = []
    for doc in docs:
        key = (doc[id_field], doc["revision"])
        digest = canonical_hash(doc, kind)
        if doc["content_hash"] != digest:
            conflicts.append(f"HASH_DOES_NOT_MATCH_CONTENT: {key}")
        if key in seen and seen[key] != digest:
            conflicts.append(f"REVISION_REWRITTEN: {key}")
        seen.setdefault(key, digest)
    return conflicts
