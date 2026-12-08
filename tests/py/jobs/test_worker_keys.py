"""tests/py/jobs/test_worker_keys.py - worker key rotation and local revocation (ADR-0027, issue #362).

A fake Control Center verifies what the worker sends. Every key is minted at runtime in a temp dir through
OpenSSL 3; no key material is committed. Skipped when no Ed25519-capable openssl is installed.
"""
from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import logging
import os
import stat
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
PY_ROOT = REPO_ROOT / "lib" / "omes" / "py"
if str(PY_ROOT) not in sys.path:
    sys.path.insert(0, str(PY_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from jobs import audit  # noqa: E402
from jobs import schema as schema_mod  # noqa: E402
from jobs import worker, worker_keys  # noqa: E402
from jobs import worker_signing as signing  # noqa: E402
from tests.py.jobs import test_worker_signing as tws  # noqa: E402

CC = REPO_ROOT / "contracts" / "control-center" / "v1"
ROTATE = worker_keys.ROTATE_ENDPOINT_PATH
REVOKE = worker_keys.REVOKE_ENDPOINT_PATH


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


class FakeKeyServer:
    """What a Control Center must do for rotation and revocation: verify both signatures over the rebuilt
    canonical string, the freshness window, nonce replay and the registered key, answer idempotently."""

    def __init__(self, creds: worker.WorkerCredentials, now: datetime | None = None) -> None:
        self.creds = creds
        self.registered = creds.public_key  # key id (base64 of the raw public key) the server trusts
        self.previous: str | None = None
        self.revoked: set[str] = set()
        self.seen_nonces: set[str] = set()
        self.now = now
        self.requests: list[dict[str, Any]] = []
        self.verdicts: list[str] = []
        # Test hooks: apply the rotation but lose the answer, or fail without applying.
        self.apply_then_timeout = False
        self.fail_with: BaseException | None = None
        self.garbage: Any = None

    # ---- verification, reusable on a tampered body
    def check_rotation(self, body: dict[str, Any]) -> str:
        c = self.creds
        if (body["worker_id"], body["tenant_id"], body["server_id"]) != (c.worker_id, c.tenant_id, c.server_id):
            return "scope_mismatch"
        msg = signing.rotation_message(
            body["worker_id"], body["tenant_id"], body["server_id"], body["old_key_id"], body["new_public_key"],
            body["idempotency_key"], body["correlation_id"], body["nonce"], body["timestamp"],
        )
        old_ok = signing.verify_signature(
            base64.b64decode(body["old_key_id"]), msg, base64.b64decode(body["old_key_signature"]))
        new_ok = signing.verify_signature(
            base64.b64decode(body["new_public_key"]), msg, base64.b64decode(body["new_key_signature"]))
        if not (old_ok and new_ok):
            return "signature_invalid"
        ts = datetime.strptime(body["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        now = self.now or datetime.now(timezone.utc)
        if abs((now - ts).total_seconds()) > signing.MAX_CLOCK_SKEW_SECONDS:
            return "stale_timestamp"
        if body["nonce"] in self.seen_nonces:
            return "replayed_nonce"
        known = body["old_key_id"] == self.registered or (
            body["old_key_id"] == self.previous and body["new_public_key"] == self.registered)
        if not known:
            return "unknown_key"
        return "ok"

    def check_revocation(self, body: dict[str, Any]) -> str:
        c = self.creds
        if (body["worker_id"], body["tenant_id"], body["server_id"]) != (c.worker_id, c.tenant_id, c.server_id):
            return "scope_mismatch"
        msg = signing.revocation_message(
            body["worker_id"], body["tenant_id"], body["server_id"], body["key_id"], body["reason"],
            body["idempotency_key"], body["correlation_id"], body["nonce"], body["timestamp"],
        )
        if not signing.verify_signature(base64.b64decode(body["key_id"]), msg, base64.b64decode(body["key_signature"])):
            return "signature_invalid"
        ts = datetime.strptime(body["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        now = self.now or datetime.now(timezone.utc)
        if abs((now - ts).total_seconds()) > signing.MAX_CLOCK_SKEW_SECONDS:
            return "stale_timestamp"
        if body["nonce"] in self.seen_nonces:
            return "replayed_nonce"
        return "ok"

    # ---- HTTP handlers
    def _answer(self, body: dict[str, Any], status: str, reason: str | None = None) -> dict[str, Any]:
        out = {
            "status": status, "tenant_id": body["tenant_id"], "server_id": body["server_id"],
            "worker_id": body["worker_id"], "old_key_id": body["old_key_id"], "new_key_id": body["new_public_key"],
            "idempotency_key": body["idempotency_key"], "processed_at": "2026-12-08T10:00:01Z",
        }
        if reason:
            out["reason_code"] = reason
        return out

    def rotate(self, body: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(copy.deepcopy(body))
        if self.fail_with is not None:
            raise self.fail_with
        if self.garbage is not None:
            return self.garbage
        verdict = self.check_rotation(body)
        self.verdicts.append(verdict)
        if verdict != "ok":
            return self._answer(body, "rejected", verdict)
        self.seen_nonces.add(body["nonce"])
        already = body["old_key_id"] == self.previous
        if not already:
            self.previous, self.registered = self.registered, body["new_public_key"]
        if self.apply_then_timeout:
            self.apply_then_timeout = False
            raise worker.WorkerError("Request to rotate failed: timed out")
        return self._answer(body, "already_rotated" if already else "rotated")

    def revoke(self, body: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(copy.deepcopy(body))
        if self.fail_with is not None:
            raise self.fail_with
        verdict = self.check_revocation(body)
        self.verdicts.append(verdict)
        out = {
            "status": "rejected" if verdict != "ok" else "revoked", "tenant_id": body["tenant_id"],
            "server_id": body["server_id"], "worker_id": body["worker_id"], "key_id": body["key_id"],
            "idempotency_key": body["idempotency_key"], "processed_at": "2026-12-08T10:00:01Z",
        }
        if verdict != "ok":
            out["reason_code"] = verdict
            return out
        self.seen_nonces.add(body["nonce"])
        if body["key_id"] in self.revoked:
            out["status"] = "already_revoked"
        self.revoked.add(body["key_id"])
        return out


class _Keys(tws._Base):
    def setUp(self) -> None:
        super().setUp()
        self.creds, self.client = self.enroll()
        self.server = FakeKeyServer(self.creds)
        self.client.mock_handlers[ROTATE] = self.server.rotate
        self.client.mock_handlers[REVOKE] = self.server.revoke
        self.client.sent.clear()
        self.wdir = self.state / "worker"
        self.old_id = self.creds.public_key

    def rotate(self, **kw: Any) -> dict[str, Any]:
        return worker_keys.rotate_key(self.state, self.client, **kw)

    def revoke(self, **kw: Any) -> dict[str, Any]:
        return worker_keys.revoke_key(state_dir=self.state, client=self.client, **kw)

    def mode(self, p: Path) -> int:
        return stat.S_IMODE(p.stat().st_mode)

    def files(self) -> set[str]:
        return {p.name for p in self.wdir.iterdir()}

    def active_key_id(self) -> str:
        return signing.public_key_b64(self.wdir / signing.KEY_FILE_NAME)


class TestRotationSuccess(_Keys):
    def test_rotation_switches_to_a_new_key_after_a_verified_success(self) -> None:
        old_raw = signing.public_key_raw(self.creds.private_key_path)
        res = self.rotate()
        self.assertEqual((res["outcome"], res["ok"], res["exit_code"]), ("rotated", True, 0))
        self.assertEqual(self.server.verdicts, ["ok"])
        self.assertNotEqual(res["new_key_id"], self.old_id)
        self.assertEqual(res["old_key_id"], self.old_id)
        self.assertTrue(res["verified"])
        self.assertFalse(res["secure_erase"])
        # Local state: credentials and key file name the new key; nothing of the old key or the process is left.
        loaded = worker.load_credentials(self.state)
        assert loaded is not None
        self.assertEqual(loaded.public_key, res["new_key_id"])
        self.assertEqual(self.active_key_id(), res["new_key_id"])
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})
        self.assertEqual(self.mode(self.wdir / signing.KEY_FILE_NAME), 0o600)
        self.assertEqual(self.mode(self.wdir / "credentials.json"), 0o600)
        self.assertEqual(self.mode(self.wdir), 0o700)
        # The server registered the new key; the old key no longer signs anything for this worker.
        self.assertEqual(base64.b64decode(self.server.registered), signing.public_key_raw(loaded.private_key_path))
        self.assertNotEqual(old_raw, signing.public_key_raw(loaded.private_key_path))

    def test_later_requests_are_signed_by_the_new_key_only(self) -> None:
        res = self.rotate()
        creds = worker.load_credentials(self.state)
        assert creds is not None
        self.client.sent.clear()
        worker.send_heartbeat(creds, client=self.client)
        new_cc = tws.FakeControlCenter(base64.b64decode(res["new_key_id"]), creds.worker_id)
        old_cc = tws.FakeControlCenter(base64.b64decode(self.old_id), creds.worker_id)
        self.assertEqual(new_cc.verify(self.client.sent[0]), "ok")
        self.assertEqual(old_cc.verify(self.client.sent[0]), "bad_signature")

    def test_the_request_is_context_bound_contract_valid_and_not_header_signed(self) -> None:
        self.rotate()
        sent = self.client.sent[0]
        self.assertEqual((sent["method"], sent["path"]), ("POST", ROTATE))
        self.assertIn(sent["path"], worker_keys.WORKER_ENDPOINT_PATHS)
        self.assertEqual(sent["headers"], {})  # the two body signatures authenticate it
        body = json.loads(sent["body"])
        self.assertEqual(schema_mod.validate(body, schema_mod.load_json(CC / "worker-rotate-key.request.schema.json")), [])
        self.assertEqual(body["old_key_id"], self.old_id)
        self.assertEqual((body["tenant_id"], body["server_id"], body["worker_id"]),
                         (self.creds.tenant_id, self.creds.server_id, self.creds.worker_id))
        msg = signing.rotation_message(
            body["worker_id"], body["tenant_id"], body["server_id"], body["old_key_id"], body["new_public_key"],
            body["idempotency_key"], body["correlation_id"], body["nonce"], body["timestamp"])
        self.assertEqual(msg.decode().split("\n")[0], "OMES-WORKER-ROTATE-V1")
        self.assertEqual(len(msg.decode().split("\n")), 10)
        self.assertTrue(signing.verify_signature(base64.b64decode(body["old_key_id"]), msg, base64.b64decode(body["old_key_signature"])))
        self.assertTrue(signing.verify_signature(base64.b64decode(body["new_public_key"]), msg, base64.b64decode(body["new_key_signature"])))
        # Each key signs a different value: the old signature is not a valid new-key signature.
        self.assertFalse(signing.verify_signature(base64.b64decode(body["new_public_key"]), msg, base64.b64decode(body["old_key_signature"])))

    def test_each_rotation_is_a_distinct_key_and_chains(self) -> None:
        first = self.rotate()
        self.server.creds = worker.load_credentials(self.state)  # type: ignore[assignment]
        second = self.rotate()
        self.assertEqual(second["outcome"], "rotated")
        self.assertEqual(second["old_key_id"], first["new_key_id"])
        self.assertNotIn(second["new_key_id"], (self.old_id, first["new_key_id"]))
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})

    def test_audit_evidence_is_chained_and_carries_ids_only(self) -> None:
        res = self.rotate()
        audit.verify_chain(self.state)
        log = (self.state / "jobs" / "audit.jsonl").read_text()
        events = [json.loads(line)["event"] for line in log.splitlines()]
        self.assertEqual(events, ["worker_key_rotation_prepared", "worker_key_rotation_sent",
                                  "worker_key_rotation_confirmed", "worker_key_rotation_switched"])
        self.assertIn(res["new_key_id"], log)
        self.assertTrue(res["audit_recorded"])


class TestRotationRejectedByAVerifier(_Keys):
    """The fake verifier rejects every tampered or replayed variant of a request the worker really sent."""

    def sent_body(self) -> dict[str, Any]:
        self.rotate()
        return json.loads(self.client.sent[0]["body"])

    def fresh_server(self) -> FakeKeyServer:
        return FakeKeyServer(self.creds)

    def test_genuine_request_verifies_once_then_replay_is_rejected(self) -> None:
        body = self.sent_body()
        srv = self.fresh_server()
        self.assertEqual(srv.check_rotation(body), "ok")
        srv.seen_nonces.add(body["nonce"])
        self.assertEqual(srv.check_rotation(body), "replayed_nonce")

    def test_tampered_fields_are_rejected(self) -> None:
        body = self.sent_body()
        srv = self.fresh_server()
        other_pub = _b64(bytes(range(32)))
        for field, value in (
            ("new_public_key", other_pub), ("old_key_id", other_pub), ("worker_id", "wrk-other"),
            ("tenant_id", "tenant-evil"), ("server_id", "srv-other"), ("idempotency_key", "idem_rotate_tampered1"),
            ("correlation_id", "corr_tampered"), ("nonce", "nonce_tampered_0123456789"),
            ("timestamp", "2026-01-01T00:00:00Z"),
        ):
            tampered = {**body, field: value}
            self.assertNotEqual(srv.check_rotation(tampered), "ok", field)

    def test_wrong_old_key_signature_is_rejected(self) -> None:
        body = self.sent_body()
        intruder = self.wdir / "intruder.key"
        signing.generate_private_key(intruder)
        msg = signing.rotation_message(
            body["worker_id"], body["tenant_id"], body["server_id"], body["old_key_id"], body["new_public_key"],
            body["idempotency_key"], body["correlation_id"], body["nonce"], body["timestamp"])
        forged = {**body, "old_key_signature": _b64(signing.sign_bytes(intruder, msg))}
        self.assertEqual(self.fresh_server().check_rotation(forged), "signature_invalid")

    def test_wrong_new_key_signature_is_rejected(self) -> None:
        body = self.sent_body()
        intruder = self.wdir / "intruder.key"
        signing.generate_private_key(intruder)
        msg = signing.rotation_message(
            body["worker_id"], body["tenant_id"], body["server_id"], body["old_key_id"], body["new_public_key"],
            body["idempotency_key"], body["correlation_id"], body["nonce"], body["timestamp"])
        forged = {**body, "new_key_signature": _b64(signing.sign_bytes(intruder, msg))}
        self.assertEqual(self.fresh_server().check_rotation(forged), "signature_invalid")
        # Proof of possession cannot be skipped by reusing the old key's signature for the new key.
        reused = {**body, "new_key_signature": body["old_key_signature"]}
        self.assertEqual(self.fresh_server().check_rotation(reused), "signature_invalid")

    def test_stale_timestamp_is_rejected_both_ways(self) -> None:
        body = self.sent_body()
        for delta in (signing.MAX_CLOCK_SKEW_SECONDS + 60, -(signing.MAX_CLOCK_SKEW_SECONDS + 60)):
            srv = self.fresh_server()
            srv.now = datetime.now(timezone.utc) + timedelta(seconds=delta)
            self.assertEqual(srv.check_rotation(body), "stale_timestamp")

    def test_a_key_the_server_does_not_know_is_rejected(self) -> None:
        body = self.sent_body()
        srv = self.fresh_server()
        srv.registered = _b64(bytes(range(32)))
        self.assertEqual(srv.check_rotation(body), "unknown_key")

    def test_a_server_rejection_leaves_the_old_key_in_place(self) -> None:
        self.server.registered = _b64(bytes(range(32)))  # the server trusts another key: it refuses
        res = self.rotate()
        self.assertEqual((res["outcome"], res["ok"], res["exit_code"]), ("rejected", False, worker_keys.EX_ERROR))
        self.assertEqual(self.server.verdicts, ["unknown_key"])
        self.assertEqual(self.active_key_id(), self.old_id)
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})  # new key discarded
        worker.send_heartbeat(worker.load_credentials(self.state), client=self.client)  # type: ignore[arg-type]


class TestOutcomeUnknown(_Keys):
    def both_keys_kept(self, res: dict[str, Any]) -> None:
        self.assertEqual(res["outcome"], "outcome_unknown")
        self.assertEqual((res["ok"], res["exit_code"]), (False, worker_keys.EX_NETWORK))
        self.assertEqual(self.active_key_id(), self.old_id)
        self.assertEqual(worker.load_credentials(self.state).public_key, self.old_id)  # type: ignore[union-attr]
        self.assertEqual(
            self.files(),
            {"credentials.json", signing.KEY_FILE_NAME, signing.KEY_FILE_NAME + ".next", "rotation.json"})
        self.assertEqual(self.mode(self.wdir / (signing.KEY_FILE_NAME + ".next")), 0o600)
        self.assertEqual(self.mode(self.wdir / "rotation.json"), 0o600)
        rec = json.loads((self.wdir / "rotation.json").read_text())
        self.assertEqual(rec["phase"], "outcome_unknown")

    def test_timeout_keeps_both_keys_and_reports_unknown(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        res = self.rotate()
        self.both_keys_kept(res)
        self.assertEqual(res["server"]["code"], "transport_error")
        self.assertIn("run 'omes worker rotate-key' again", res["next_step"])
        # The worker still works with the old key.
        self.client.sent.clear()
        worker.send_heartbeat(worker.load_credentials(self.state), client=self.client)  # type: ignore[arg-type]
        self.assertEqual(len(self.client.sent), 1)

    def test_server_error_and_unverifiable_answers_are_unknown_not_success(self) -> None:
        cases: list[tuple[str, Any]] = [
            ("http_503", worker.HttpStatusError("HTTP 503 from x: busy", 503)),
            ("http_429", worker.HttpStatusError("HTTP 429 from x: slow", 429)),
        ]
        for code, exc in cases:
            with self.subTest(code=code):
                self.server.fail_with = exc
                res = self.rotate()
                self.assertEqual(res["server"]["code"], code)
                self.both_keys_kept(res)
        self.server.fail_with = None
        for label, garbage in (("not_json_object", "ok"), ("schema", {"status": "rotated"})):
            with self.subTest(garbage=label):
                self.server.garbage = garbage
                res = self.rotate()
                self.assertEqual(res["server"]["code"], "invalid_response")
                self.both_keys_kept(res)

    def test_an_answer_that_does_not_match_the_request_is_not_success(self) -> None:
        def wrong_key(body: dict[str, Any]) -> dict[str, Any]:
            out = self.server.rotate(body)
            return {**out, "new_key_id": _b64(bytes(range(32)))}

        self.client.mock_handlers[ROTATE] = wrong_key
        res = self.rotate()
        self.assertEqual(res["server"]["code"], "response_mismatch")
        self.both_keys_kept(res)

    def test_retry_resumes_with_the_same_key_and_idempotency_key_and_a_fresh_nonce(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        first = self.rotate()
        self.server.fail_with = None
        second = self.rotate()
        self.assertEqual(second["outcome"], "rotated")
        a, b = (json.loads(s["body"]) for s in self.client.sent)
        self.assertEqual(a["new_public_key"], b["new_public_key"])
        self.assertEqual(a["idempotency_key"], b["idempotency_key"])
        self.assertNotEqual(a["nonce"], b["nonce"])
        self.assertEqual((first["attempt"], second["attempt"]), (1, 2))
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})
        self.assertEqual(self.active_key_id(), a["new_public_key"])

    def test_a_rotation_the_server_applied_but_whose_answer_was_lost_is_reconciled(self) -> None:
        self.server.apply_then_timeout = True
        first = self.rotate()
        self.both_keys_kept(first)
        self.assertEqual(self.server.registered, first.get("new_key_id"))  # the server did switch
        second = self.rotate()  # same new key and idempotency key; the server answers already_rotated
        self.assertEqual(second["outcome"], "rotated")
        self.assertEqual(self.server.verdicts, ["ok", "ok"])
        self.assertEqual(self.active_key_id(), self.server.registered)
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})

    def test_a_rejection_after_an_unknown_attempt_does_not_discard_the_new_key(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        self.server.fail_with = worker.HttpStatusError("HTTP 401 from x: no", 401)
        res = self.rotate()
        self.assertEqual(res["server"]["code"], "rejected_after_earlier_attempt")
        self.both_keys_kept(res)

    def test_a_definite_rejection_on_the_first_attempt_discards_the_new_key(self) -> None:
        self.server.fail_with = worker.HttpStatusError("HTTP 403 from x: no", 403)
        res = self.rotate()
        self.assertEqual(res["outcome"], "rejected")
        self.assertEqual(res["server"]["code"], "http_403")
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})

    def test_unusable_pending_key_is_refused_and_both_keys_are_kept(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        (self.wdir / (signing.KEY_FILE_NAME + ".next")).unlink()
        with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
            self.rotate()
        self.assertEqual(ctx.exception.code, "pending_key_lost")
        self.assertIn("re-enroll", str(ctx.exception))
        self.assertEqual(self.active_key_id(), self.old_id)


class TestLocalSwitchRollsForward(_Keys):
    def test_a_local_failure_after_the_server_confirmed_is_finished_without_network(self) -> None:
        real_save = worker.save_credentials
        with mock.patch.object(worker, "save_credentials", side_effect=OSError("disk full")):
            with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
                self.rotate()
        self.assertEqual(ctx.exception.code, "local_switch_failed")
        self.assertIn("omes worker rotate-key", str(ctx.exception))
        self.assertEqual(self.active_key_id(), self.old_id)  # previous pair restored
        rec = json.loads((self.wdir / "rotation.json").read_text())
        self.assertEqual(rec["phase"], "server_confirmed")
        self.assertTrue((self.wdir / (signing.KEY_FILE_NAME + ".next")).exists())  # the only copy is not lost
        sent_before = len(self.client.sent)
        self.assertIs(worker.save_credentials, real_save)
        res = self.rotate()  # no network request
        self.assertEqual(len(self.client.sent), sent_before)
        self.assertEqual(res["outcome"], "rotated")
        self.assertEqual(self.active_key_id(), rec["new_key_id"])
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})

    def test_poll_and_heartbeat_finish_a_confirmed_switch_first(self) -> None:
        with mock.patch.object(worker, "save_credentials", side_effect=OSError("disk full")):
            with self.assertRaises(worker_keys.KeyLifecycleError):
                self.rotate()
        self.assertTrue(worker_keys.settle_pending_switch(self.state))
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})
        self.assertEqual(worker.load_credentials(self.state).public_key, self.active_key_id())  # type: ignore[union-attr]
        self.assertFalse(worker_keys.settle_pending_switch(self.state))

    def test_a_complete_switch_whose_record_was_not_cleaned_is_recognised(self) -> None:
        self.rotate()
        rec = {"schema_version": 1, "phase": "server_confirmed", "worker_id": self.creds.worker_id,
               "tenant_id": self.creds.tenant_id, "server_id": self.creds.server_id, "old_key_id": self.old_id,
               "new_key_id": self.active_key_id(), "attempts": 1}
        worker_keys._write_private_json(self.wdir / "rotation.json", rec)
        self.client.sent.clear()
        res = self.rotate()
        self.assertEqual((res["outcome"], res["resumed"]), ("rotated", True))
        self.assertEqual(self.client.sent, [])
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})

    def test_a_stale_record_of_another_key_is_dropped(self) -> None:
        rec = {"schema_version": 1, "phase": "outcome_unknown", "worker_id": self.creds.worker_id,
               "tenant_id": self.creds.tenant_id, "server_id": self.creds.server_id,
               "old_key_id": _b64(bytes(range(32))), "new_key_id": _b64(bytes(range(1, 33))), "attempts": 3}
        worker_keys._write_private_json(self.wdir / "rotation.json", rec)
        res = self.rotate()
        self.assertEqual(res["outcome"], "rotated")
        self.assertEqual(json.loads(self.client.sent[0]["body"])["idempotency_key"] != "", True)


class TestDryRun(_Keys):
    def snapshot(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.state)): p.read_bytes() for p in self.state.rglob("*") if p.is_file()}

    def test_rotate_dry_run_writes_nothing_and_sends_nothing(self) -> None:
        before = self.snapshot()
        res = self.rotate(dry_run=True)
        self.assertEqual((res["outcome"], res["ok"], res["request_valid"]), ("dry_run", True, True))
        self.assertTrue(res["dry_run"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.client.sent, [])
        self.assertTrue(res["endpoint"].endswith(ROTATE))
        self.assertGreaterEqual(len(res["would"]), 3)

    def test_rotate_dry_run_reports_a_pending_rotation_without_touching_it(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        before = self.snapshot()
        res = self.rotate(dry_run=True)
        self.assertEqual(res["pending_rotation"]["phase"], "outcome_unknown")
        self.assertEqual(self.snapshot(), before)

    def test_revoke_dry_run_changes_nothing(self) -> None:
        before = self.snapshot()
        res = self.revoke(dry_run=True)
        self.assertEqual((res["outcome"], res["local_revoked"]), ("dry_run", False))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.client.sent, [])
        self.assertFalse(signing.revoked_marker_path(self.creds.private_key_path).exists())


class TestRefusals(_Keys):
    def test_not_enrolled_is_refused(self) -> None:
        empty = self.state / "elsewhere"
        for fn in (lambda: worker_keys.rotate_key(empty, self.client), lambda: worker_keys.revoke_key(state_dir=empty)):
            with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
                fn()
            self.assertEqual(ctx.exception.code, "not_enrolled")

    def test_a_key_that_does_not_match_the_credentials_is_refused(self) -> None:
        key = self.wdir / signing.KEY_FILE_NAME
        key.unlink()
        signing.generate_private_key(key)
        with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
            self.rotate()
        self.assertEqual(ctx.exception.code, "key_mismatch")
        self.assertEqual(self.client.sent, [])

    def test_a_group_readable_key_is_refused(self) -> None:
        os.chmod(self.wdir / signing.KEY_FILE_NAME, 0o640)
        with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
            self.rotate()
        self.assertEqual(ctx.exception.code, "key_unusable")

    def test_missing_openssl_fails_closed_and_leaves_nothing_behind(self) -> None:
        with mock.patch.object(signing.shutil, "which", return_value=None):
            with self.assertRaises(worker_keys.KeyLifecycleError):
                self.rotate()
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME})
        self.assertEqual(self.client.sent, [])

    def test_a_signing_failure_sends_nothing(self) -> None:
        with mock.patch.object(signing, "sign_bytes", side_effect=signing.SigningError("boom")):
            with self.assertRaises(signing.SigningError):
                self.rotate()
        self.assertEqual(self.client.sent, [])


class TestRevocation(_Keys):
    def test_revocation_stops_signing_and_notifies_the_server(self) -> None:
        res = self.revoke()
        self.assertEqual((res["outcome"], res["ok"], res["exit_code"]), ("revoked", True, 0))
        self.assertTrue(res["local_revoked"])
        self.assertTrue(res["server_notified"])
        self.assertEqual(res["server_notification"], "confirmed")
        self.assertTrue(res["reenroll_required"])
        self.assertEqual(self.server.verdicts, ["ok"])
        self.assertIn(self.old_id, self.server.revoked)
        marker = signing.revoked_marker_path(self.creds.private_key_path)
        self.assertEqual(self.mode(marker), 0o600)
        self.assertEqual(json.loads(marker.read_text())["notification"], "confirmed")
        sent = self.client.sent[0]
        self.assertEqual((sent["path"], sent["headers"]), (REVOKE, {}))
        body = json.loads(sent["body"])
        self.assertEqual(schema_mod.validate(body, schema_mod.load_json(CC / "worker-revoke-key.request.schema.json")), [])
        self.assertEqual(body["reason"], "operator_requested")

    def test_a_revoked_key_refuses_to_sign_anything(self) -> None:
        self.revoke()
        self.client.sent.clear()
        with self.assertRaises(signing.RevokedKeyError):
            signing.sign_bytes(self.creds.private_key_path, b"x")
        for fn in (
            lambda: worker.send_heartbeat(self.creds, client=self.client),
            lambda: worker.poll_and_dispatch_once(self.creds, state_dir=self.state, client=self.client),
            lambda: worker._submit_result(self.creds, self.client, {"correlation_id": "corr-1", "operation": "status"},
                                          "succeeded", 0, "ok"),
        ):
            with self.assertRaises(signing.RevokedKeyError):
                fn()
        self.assertEqual(self.client.sent, [])
        with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
            self.rotate()
        self.assertEqual(ctx.exception.code, "key_revoked")

    def test_the_revocation_bypass_signs_only_a_revocation_notice(self) -> None:
        self.revoke()
        with self.assertRaises(signing.SigningError):
            signing.sign_revocation_notice(self.creds.private_key_path, b"OMES-WORKER-SIG-V1\nPOST\n/x\nabc\nn\nt")
        with self.assertRaises(signing.SigningError):
            signing.sign_rotation(self.creds.private_key_path, self.creds.private_key_path, b"OMES-WORKER-REVOKE-V1\nx")

    def test_the_marker_is_checked_even_when_unreadable(self) -> None:
        marker = signing.revoked_marker_path(self.creds.private_key_path)
        marker.write_text("not json")
        with self.assertRaises(signing.RevokedKeyError):
            signing.sign_bytes(self.creds.private_key_path, b"x")
        with self.assertRaises(worker_keys.KeyLifecycleError) as ctx:
            self.revoke()
        self.assertEqual(ctx.exception.code, "revocation_marker_unreadable")

    def test_offline_revokes_locally_and_says_the_server_was_not_notified(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to revoke failed: connection refused")
        res = self.revoke(reason="suspected_compromise")
        self.assertTrue(res["local_revoked"])
        self.assertFalse(res["server_notified"])
        self.assertEqual(res["server_notification"], "unreachable")
        self.assertEqual((res["ok"], res["exit_code"]), (False, worker_keys.EX_NETWORK))
        self.assertIn("NOT told", res["next_step"])
        with self.assertRaises(signing.RevokedKeyError):
            signing.sign_bytes(self.creds.private_key_path, b"x")
        marker = json.loads(signing.revoked_marker_path(self.creds.private_key_path).read_text())
        self.assertEqual((marker["notification"], marker["reason"]), ("unreachable", "suspected_compromise"))

    def test_a_retry_resends_with_the_same_idempotency_key_and_is_then_idempotent(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to revoke failed: connection refused")
        first = self.revoke()
        self.server.fail_with = None
        second = self.revoke()
        self.assertTrue(second["server_notified"])
        self.assertTrue(second["already_revoked"])
        self.assertEqual(first["idempotency_key"], second["idempotency_key"])
        self.assertEqual(second["reason"], first["reason"])
        self.client.sent.clear()
        third = self.revoke()  # confirmed already: nothing is sent
        self.assertEqual((third["outcome"], third["server_notified"]), ("already_revoked", True))
        self.assertEqual(self.client.sent, [])

    def test_a_server_rejection_is_reported_and_the_host_stays_revoked(self) -> None:
        self.server.now = datetime.now(timezone.utc) + timedelta(hours=1)
        res = self.revoke()
        self.assertEqual((res["server_notification"], res["exit_code"]), ("rejected", worker_keys.EX_ERROR))
        self.assertTrue(res["local_revoked"])
        self.assertFalse(res["server_notified"])

    def test_no_notify_revokes_locally_without_any_request(self) -> None:
        res = self.revoke(notify=False)
        self.assertEqual((res["server_notification"], res["exit_code"], res["server_notified"]), ("skipped", 0, False))
        self.assertEqual(self.client.sent, [])
        self.assertTrue(signing.revoked_marker_path(self.creds.private_key_path).exists())

    def test_an_unmatching_answer_is_not_a_confirmation(self) -> None:
        self.client.mock_handlers[REVOKE] = lambda body: {**self.server.revoke(body), "key_id": _b64(bytes(range(32)))}
        res = self.revoke()
        self.assertEqual((res["server_notification"], res["server"]["code"]), ("unknown", "response_mismatch"))

    def test_revoking_discards_a_pending_rotation(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        self.server.fail_with = None
        res = self.revoke()
        self.assertTrue(res["pending_rotation_discarded"])
        self.assertEqual(self.files(), {"credentials.json", signing.KEY_FILE_NAME, signing.KEY_FILE_NAME + ".revoked"})

    def test_a_missing_key_file_still_revokes_locally(self) -> None:
        (self.wdir / signing.KEY_FILE_NAME).unlink()
        res = self.revoke()
        self.assertTrue(res["local_revoked"])
        self.assertEqual(res["server_notification"], "not_sent")
        self.assertEqual(self.client.sent, [])

    def test_reenrollment_clears_the_revocation_and_the_new_key_signs(self) -> None:
        self.revoke()
        creds, client = self.enroll(challenge="challenge_token_second1234567")
        self.assertNotEqual(creds.public_key, self.old_id)
        self.assertFalse(signing.revoked_marker_path(creds.private_key_path).exists())
        worker.send_heartbeat(creds, client=client)
        self.assertEqual(len(client.sent), 2)  # enroll + heartbeat

    def test_a_stale_marker_left_by_a_crash_does_not_block_the_new_key(self) -> None:
        creds, _client = self.enroll(challenge="challenge_token_second1234567")
        marker = signing.revoked_marker_path(creds.private_key_path)
        worker_keys._write_private_json(marker, {"key_id": self.old_id})
        self.assertIsNotNone(worker.load_credentials(self.state))
        self.assertFalse(marker.exists())


class TestNoKeyMaterialLeaks(_Keys):
    def test_private_key_never_appears_in_outputs_files_logs_or_errors(self) -> None:
        forms = self.secret_forms(self.creds.private_key_path)
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        out, err = io.StringIO(), io.StringIO()
        collected: list[str] = []
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
                collected.append(json.dumps(self.rotate()))
                forms += self.secret_forms(str(self.wdir / (signing.KEY_FILE_NAME + ".next")))
                self.server.fail_with = None
                collected.append(json.dumps(self.rotate()))
                new_creds = worker.load_credentials(self.state)
                assert new_creds is not None
                forms += self.secret_forms(new_creds.private_key_path)
                self.server.creds = new_creds
                collected.append(json.dumps(self.revoke()))
                with self.assertRaises(signing.RevokedKeyError) as ctx:
                    worker.send_heartbeat(new_creds, client=self.client)
                collected.append(str(ctx.exception))
                worker_keys._render(self.rotate_dry_result(), as_json=False)
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        blob = "".join(collected) + out.getvalue() + err.getvalue() + stream.getvalue()
        blob += json.dumps([{"path": s["path"], "body": s["body"].decode(), "headers": s["headers"]}
                            for s in self.client.sent])
        blob += (self.state / "jobs" / "audit.jsonl").read_text()
        blob += (self.wdir / "credentials.json").read_text()
        blob += signing.revoked_marker_path(self.wdir / signing.KEY_FILE_NAME).read_text()
        for form in forms:
            self.assertNotIn(form, blob)
        self.assertNotIn(str(self.wdir / signing.KEY_FILE_NAME), blob)

    def rotate_dry_result(self) -> dict[str, Any]:
        return {"command": "worker rotate-key", "outcome": "dry_run", "ok": True, "exit_code": 0,
                "would": ["x"], "next_step": "y"}

    def test_rotation_record_and_marker_hold_no_private_data(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        text = (self.wdir / "rotation.json").read_text()
        for form in self.secret_forms(str(self.wdir / (signing.KEY_FILE_NAME + ".next"))):
            self.assertNotIn(form, text)
        self.assertEqual(schema_mod.scan_for_raw_secrets(json.loads(text)), [])

    def test_key_files_are_private_and_outside_every_backup_scope(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        self.rotate()
        for name in (signing.KEY_FILE_NAME, signing.KEY_FILE_NAME + ".next", "rotation.json", "credentials.json"):
            self.assertEqual(self.mode(self.wdir / name), 0o600, name)
        self.assertEqual(self.mode(self.wdir), 0o700)
        # Backups copy explicit paths only and nothing names the worker directory or any key lifecycle file.
        needles = ("worker_ed25519", "rotation.json", "worker/credentials", ".revoked")
        for sh in (REPO_ROOT / "lib" / "omes").rglob("*.sh"):
            text = sh.read_text(errors="replace")
            for needle in needles:
                self.assertNotIn(needle, text, f"{sh}: {needle}")
        for py in (PY_ROOT / "hermesbackup").rglob("*.py"):
            text = py.read_text(errors="replace")
            for needle in needles:
                self.assertNotIn(needle, text, f"{py}: {needle}")


class TestCli(_Keys):
    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(worker, "HttpClient", lambda: self.client):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = worker.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_rotate_key_json_is_exactly_one_object_on_stdout(self) -> None:
        rc, out, err = self.run_main("rotate-key", "--json")
        doc = json.loads(out)  # exactly one JSON document, nothing else on stdout
        self.assertEqual((rc, doc["command"], doc["outcome"], doc["ok"], doc["exit_code"]),
                         (0, "worker rotate-key", "rotated", True, 0))
        self.assertEqual(err, "")
        self.assertEqual(set(doc["state"]), {"active", "pending_key_file_present", "rollback_key_file_present"})

    def test_rotate_key_dry_run_json(self) -> None:
        rc, out, _ = self.run_main("rotate-key", "--json", "--dry-run")
        doc = json.loads(out)
        self.assertEqual((rc, doc["outcome"], doc["dry_run"]), (0, "dry_run", True))
        self.assertEqual(self.client.sent, [])

    def test_rotate_key_timeout_exit_code_and_json(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        rc, out, _ = self.run_main("rotate-key", "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["outcome"], doc["ok"], doc["exit_code"]), (8, "outcome_unknown", False, 8))

    def test_revoke_key_json_and_status_afterwards(self) -> None:
        rc, out, _ = self.run_main("revoke-key", "--json", "--reason", "decommission")
        doc = json.loads(out)
        self.assertEqual((rc, doc["outcome"], doc["server_notified"], doc["reason"]), (0, "revoked", True, "decommission"))
        rc, out, _ = self.run_main("status")
        self.assertEqual(rc, 0)
        self.assertIn("Revoked:   yes", out)
        rc, _, err = self.run_main("heartbeat")
        self.assertEqual(rc, 1)
        self.assertIn("re-enroll", err)

    def test_refusals_are_json_with_a_reason_code_and_exit_1(self) -> None:
        self.run_main("revoke-key", "--json", "--no-notify")
        rc, out, _ = self.run_main("rotate-key", "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["ok"], doc["outcome"], doc["error"]["code"]), (1, False, "refused", "key_revoked"))

    def test_human_output_is_short_and_actionable(self) -> None:
        self.server.fail_with = worker.WorkerError("Request to rotate failed: timed out")
        rc, out, _ = self.run_main("rotate-key")
        self.assertEqual(rc, 8)
        self.assertIn("rotate-key: outcome_unknown", out)
        self.assertIn("next:", out)

    def test_invalid_reason_is_a_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            worker.main(["revoke-key", "--reason", "because"])
        self.assertEqual(ctx.exception.code, 2)


class TestMessagesAndContracts(unittest.TestCase):
    def test_exact_canonical_rotation_message(self) -> None:
        msg = signing.rotation_message(
            "wrk-1", "tenant-1", "srv-1", "OLDID", "NEWKEY", "idem_rotate_0001", "corr_0001",
            "nonce_0123456789abcdef", "2026-12-08T10:00:00Z")
        self.assertEqual(msg.decode(), "\n".join([
            "OMES-WORKER-ROTATE-V1", "wrk-1", "tenant-1", "srv-1", "OLDID", "NEWKEY", "idem_rotate_0001",
            "corr_0001", "nonce_0123456789abcdef", "2026-12-08T10:00:00Z"]))

    def test_exact_canonical_revocation_message(self) -> None:
        msg = signing.revocation_message(
            "wrk-1", "tenant-1", "srv-1", "KEYID", "decommission", "idem_revoke_0001", "corr_0001",
            "nonce_0123456789abcdef", "2026-12-08T10:00:00Z")
        self.assertEqual(msg.decode().split("\n")[:2], ["OMES-WORKER-REVOKE-V1", "wrk-1"])
        self.assertEqual(len(msg.decode().split("\n")), 10)

    def test_line_breaks_bad_nonce_and_bad_timestamp_are_rejected(self) -> None:
        good = dict(worker_id="w", tenant_id="t", server_id="s", old_key_id="o", new_public_key="n",
                    idempotency_key="idem_rotate_0001", correlation_id="c", nonce="nonce_0123456789abcdef",
                    timestamp="2026-12-08T10:00:00Z")
        for field in good:
            bad = {**good, field: good[field] + "\nINJECTED"}
            with self.assertRaises(signing.SigningError, msg=field):
                signing.rotation_message(**bad)
        with self.assertRaises(signing.SigningError):
            signing.rotation_message(**{**good, "nonce": "short"})
        with self.assertRaises(signing.SigningError):
            signing.rotation_message(**{**good, "timestamp": "2026-12-08 10:00:00"})

    def test_rotation_and_revocation_messages_cannot_be_confused_with_other_protocols(self) -> None:
        versions = {signing.SIGNATURE_VERSION, signing.ENROLL_PROOF_VERSION, signing.ROTATE_PROOF_VERSION,
                    signing.REVOKE_PROOF_VERSION}
        self.assertEqual(len(versions), 4)

    def test_endpoint_allowlist_is_closed_and_contract_backed(self) -> None:
        self.assertEqual(len(set(worker_keys.WORKER_ENDPOINT_PATHS)), 6)
        for path in worker_keys.WORKER_ENDPOINT_PATHS:
            self.assertRegex(path, r"^/api/v1/worker/[a-z-]+$")
        for name in ("worker-rotate-key.request", "worker-rotate-key.response",
                     "worker-revoke-key.request", "worker-revoke-key.response"):
            schema = schema_mod.load_json(CC / f"{name}.schema.json")
            schema_mod.validate_schema(schema)
            self.assertIs(schema["additionalProperties"], False)
            self.assertFalse({"command", "cmd", "shell", "script", "exec", "argv"} & set(schema["properties"]))

    def test_worker_keys_adds_no_subprocess_call_site(self) -> None:
        text = (PY_ROOT / "jobs" / "worker_keys.py").read_text()
        for needle in ("subprocess", "os.system", "os.popen", "shell=", "sudo"):
            self.assertNotIn(needle, text)
        self.assertEqual((PY_ROOT / "jobs" / "worker_signing.py").read_text().count("subprocess.run("), 2)


if __name__ == "__main__":
    unittest.main()
