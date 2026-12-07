"""lib/omes/py/jobs/worker_keys.py - worker key rotation and local revocation (ADR-0027, issue #362).

`omes worker rotate-key` replaces the Ed25519 worker key; `omes worker revoke-key` retires it on this host.
Both are mutating operations, so each has a preflight (`--dry-run`), a closed set of allowlisted endpoints,
tenant/server/worker scope, a correlation id, an idempotency key, hash-chained audit evidence, a retry
classification and a post-mutation check. Only the OpenSSL helper in worker_signing.py is used: this module
adds no process-spawning call.

Rotation (`OMES-WORKER-ROTATE-V1`, see worker_signing.py)
---------------------------------------------------------
State is kept in `<state-dir>/worker/rotation.json` (mode 0600, no key material) and the pending key
`<key file>.next` (mode 0600, created like every other worker key, in the 0700 worker directory, in no backup).

    (none) --prepare--> prepared --send--> confirmed --switch--> (none)  rotated, old key file removed
                           |                  ^   (server_confirmed is persisted first, then rolled FORWARD)
                           |--rejected on the first attempt--> (none)    rejected, new key discarded
                           '--timeout / 5xx / bad or mismatching response / rejection of a retry-->
                                            outcome_unknown              both keys kept

* The switch happens only after a schema-valid success response whose echoed ids match this request
  (`rotated`, or `already_rotated` for a retry of a rotation the server had applied).
* A timeout or any answer that cannot be verified is never success: both keys stay, the record stays, and the
  next `omes worker rotate-key` resumes with the SAME new key, a fresh nonce/timestamp and the SAME
  idempotency key. A Control Center that already holds the new key answers `already_rotated`; the worker
  then finishes the local switch. A rejection that arrives after an earlier unknown attempt is itself unknown
  (the earlier attempt may have been applied), so the new key is not discarded.
* Once the server confirmed, the local switch is rolled forward only (`server_confirmed` is persisted, and the
  new key stays on disk until the credentials point at it). It makes no network request and `poll`/`heartbeat`
  finish it automatically.
* The rotation request carries no `X-OMES-*` headers: its authentication is the two body signatures (the old key
  proves continuity, the new key proves possession). The old private key file is removed with `unlink` after the
  switch; that is not a secure erase.

Revocation (`OMES-WORKER-REVOKE-V1`)
------------------------------------
The local marker `<key file>.revoked` is written FIRST, so a crash can never leave a usable revoked key;
`worker_signing.sign_bytes` refuses to sign while it exists and `omes worker enroll` (a new identity) clears it.
The server is told afterwards with a notice signed by the revoked key (the only credential the Control Center can
check). Unreachable, rejected or unknown: the host stays revoked and the result says the server was not notified;
re-running `omes worker revoke-key` resends the notice (idempotent).

Control Center verification of both requests, key registry updates and nonce storage are Not implemented yet
(tracked in #362). Stdlib only (ADR-0012).
"""
from __future__ import annotations

import dataclasses
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import audit, schema as schema_mod
from . import worker as w
from . import worker_signing as signing

ROTATE_ENDPOINT_PATH = "/api/v1/worker/rotate-key"
REVOKE_ENDPOINT_PATH = "/api/v1/worker/revoke-key"
# The only paths the worker ever talks to. A new one is added here, in a schema and in the docs together.
WORKER_ENDPOINT_PATHS = (
    "/api/v1/worker/enroll",
    "/api/v1/worker/poll",
    "/api/v1/worker/result",
    "/api/v1/worker/heartbeat",
    ROTATE_ENDPOINT_PATH,
    REVOKE_ENDPOINT_PATH,
)

REVOCATION_REASONS = ("operator_requested", "suspected_compromise", "decommission")

EX_OK = 0
EX_ERROR = 1
EX_USAGE = 2
EX_NETWORK = 8  # docs/cli.md section 2: a step that needs the network could not be established

ROTATION_RECORD_NAME = "rotation.json"
NEXT_KEY_SUFFIX = ".next"
_RECORD_VERSION = 1


class KeyLifecycleError(w.WorkerError):
    """A key operation was refused or failed. `code` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- paths and small helpers
def _wdir(state_dir: Path | None) -> Path:
    return w._worker_dir(state_dir)


def _key_final(state_dir: Path | None) -> Path:
    return _wdir(state_dir) / signing.KEY_FILE_NAME


def _key_next(state_dir: Path | None) -> Path:
    return _wdir(state_dir) / (signing.KEY_FILE_NAME + NEXT_KEY_SUFFIX)


def _record_path(state_dir: Path | None) -> Path:
    return _wdir(state_dir) / ROTATION_RECORD_NAME


def _marker_path(state_dir: Path | None) -> Path:
    return signing.revoked_marker_path(_key_final(state_dir))


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def _write_private_json(path: Path, obj: dict[str, Any]) -> None:
    """Atomic write: temp file created 0600, fsync, rename, directory fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, indent=2, sort_keys=True))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    w._fsync_dir(path.parent)


def _read_private_json(path: Path, code: str, hint: str) -> dict[str, Any] | None:
    if not os.path.lexists(path):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KeyLifecycleError(code, f"{path.name} cannot be read ({type(exc).__name__}); {hint}") from exc
    if not isinstance(data, dict):
        raise KeyLifecycleError(code, f"{path.name} is not valid; {hint}")
    return data


_REENROLL = "re-enroll with 'omes worker enroll --endpoint <url> --tenant <id> --server <id> --challenge <token>'"


def _read_record(state_dir: Path | None) -> dict[str, Any] | None:
    return _read_private_json(_record_path(state_dir), "rotation_record_unreadable", _REENROLL)


def _audit(state_dir: Path | None, worker_id: str, event: str, correlation_id: str, **detail: Any) -> bool:
    """Append hash-chained evidence (public key ids and outcome codes only). Returns False when it could not."""
    try:
        audit.append(
            state_dir, actor="worker", job_id=f"worker-key-{worker_id}", event=event,
            detail={k: v for k, v in detail.items() if v is not None}, ids={"correlation_id": correlation_id},
        )
        return True
    except OSError:
        return False


def _validate(payload: dict[str, Any], schema_name: str, what: str) -> None:
    errors = schema_mod.validate(payload, w._load_schema(schema_name))
    if errors:
        raise KeyLifecycleError(f"{what}_schema_violation", f"{what} schema violation: {'; '.join(errors)}")


def reset_key_lifecycle(state_dir: Path | None = None) -> None:
    """Forget a pending rotation and a local revocation. Called after a successful (re-)enrollment."""
    for path in (
        _marker_path(state_dir), _record_path(state_dir), _key_next(state_dir),
        _key_final(state_dir).with_name(signing.KEY_FILE_NAME + ".stage"),
    ):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _drop_pending(state_dir: Path | None) -> None:
    for path in (_record_path(state_dir), _key_next(state_dir)):
        path.unlink(missing_ok=True)


def _require_active_credentials(state_dir: Path | None) -> w.WorkerCredentials:
    """Credentials whose key is present, private, matches credentials.json and is not revoked."""
    creds = w.load_credentials(state_dir)
    if creds is None:
        raise KeyLifecycleError("not_enrolled", "Host is not enrolled. Run 'omes worker enroll' first.")
    if os.path.lexists(_marker_path(state_dir)):
        raise KeyLifecycleError("key_revoked", f"the worker key is revoked on this host; {_REENROLL}")
    try:
        if signing.public_key_b64(creds.private_key_path) != creds.public_key:
            raise KeyLifecycleError(
                "key_mismatch", f"the worker key file does not match credentials.json; {_REENROLL}"
            )
    except signing.SigningError as exc:
        raise KeyLifecycleError("key_unusable", f"the worker key cannot be used ({exc}); {_REENROLL}") from exc
    return creds


# --------------------------------------------------------------------------- rotation
def _classify_http(exc: w.WorkerError) -> tuple[str, str]:
    """("rejected"|"unknown", code). Only a definite client-error refusal is a rejection."""
    if isinstance(exc, w.HttpStatusError):
        code = exc.status_code
        if 400 <= code < 500 and code not in (408, 429):
            return "rejected", f"http_{code}"
        return "unknown", f"http_{code}"
    return "unknown", "transport_error"


def _judge_rotation_response(resp: Any, body: dict[str, Any]) -> tuple[str, str]:
    """("confirmed"|"rejected"|"unknown", code) for a response to this exact request."""
    if not isinstance(resp, dict):
        return "unknown", "invalid_response"
    if schema_mod.validate(resp, w._load_schema("worker-rotate-key.response")):
        return "unknown", "invalid_response"
    echoes = {
        "tenant_id": body["tenant_id"], "server_id": body["server_id"], "worker_id": body["worker_id"],
        "old_key_id": body["old_key_id"], "new_key_id": body["new_public_key"],
        "idempotency_key": body["idempotency_key"],
    }
    if any(resp.get(k) != v for k, v in echoes.items()):
        return "unknown", "response_mismatch"
    if resp["status"] == "rejected":
        return "rejected", str(resp.get("reason_code") or "server_rejected")
    return "confirmed", resp["status"]


def _base_result(command: str, creds: w.WorkerCredentials | None) -> dict[str, Any]:
    out: dict[str, Any] = {"command": command}
    if creds is not None:
        out.update({"worker_id": creds.worker_id, "tenant_id": creds.tenant_id, "server_id": creds.server_id})
    return out


def _state_snapshot(state_dir: Path | None, active: str) -> dict[str, Any]:
    return {
        "active": active,
        "pending_key_file_present": os.path.lexists(_key_next(state_dir)),
        "rollback_key_file_present": os.path.lexists(w._prev_key_path(state_dir)),
    }


def rotate_key(
    state_dir: Path | None = None, client: w.HttpClient | None = None, dry_run: bool = False,
) -> dict[str, Any]:
    """Rotate the worker key. Returns a result dict (never prints). Raises KeyLifecycleError when refused."""
    http = client or w.HttpClient()
    creds = _require_active_credentials(state_dir)
    rec = _read_record(state_dir)
    result = _base_result("worker rotate-key", creds)
    result["old_key_id"] = creds.public_key
    result["dry_run"] = dry_run

    if rec is not None:
        scope = (rec.get("worker_id"), rec.get("tenant_id"), rec.get("server_id"))
        if rec.get("new_key_id") == creds.public_key and scope == (creds.worker_id, creds.tenant_id, creds.server_id):
            # The switch had completed; only the cleanup of the record was missing.
            if not dry_run:
                _drop_pending(state_dir)
            result.update(outcome="rotated", ok=True, exit_code=EX_OK, new_key_id=creds.public_key,
                          resumed=True, state=_state_snapshot(state_dir, "new"),
                          next_step="none; the rotation was already complete")
            return result
        if rec.get("old_key_id") != creds.public_key or scope != (creds.worker_id, creds.tenant_id, creds.server_id):
            # A record of another key or identity (for example left before a re-enrollment) is stale.
            if not dry_run:
                _drop_pending(state_dir)
            rec = None

    if dry_run:
        return _dry_run(result, creds, rec, state_dir)

    if rec is not None and rec.get("phase") == "server_confirmed":
        return _finish_switch(result, creds, rec, state_dir)

    if rec is None:
        rec = _prepare(creds, state_dir)
        result["resumed"] = False
    else:
        _check_pending_key(rec, state_dir)
        result["resumed"] = True
    result["new_key_id"] = rec["new_key_id"]
    return _attempt(result, http, creds, rec, state_dir)


def _prepare(creds: w.WorkerCredentials, state_dir: Path | None) -> dict[str, Any]:
    key_next = _key_next(state_dir)
    w._worker_dir(state_dir).mkdir(parents=True, exist_ok=True)
    os.chmod(_wdir(state_dir), 0o700)
    key_next.unlink(missing_ok=True)  # an orphan of an interrupted preparation: ours, never used
    try:
        signing.generate_private_key(key_next)
        new_id = signing.public_key_b64(key_next)
    except signing.SigningError as exc:
        key_next.unlink(missing_ok=True)
        raise KeyLifecycleError("keygen_failed", f"cannot generate or use a local Ed25519 key: {exc}") from exc
    now = w._now_iso()
    rec = {
        "schema_version": _RECORD_VERSION, "phase": "prepared", "attempts": 0,
        "worker_id": creds.worker_id, "tenant_id": creds.tenant_id, "server_id": creds.server_id,
        "old_key_id": creds.public_key, "new_key_id": new_id, "new_key_file": key_next.name,
        "idempotency_key": _new_id("idem_rotate"), "created_at": now, "updated_at": now, "last_error": None,
    }
    try:
        _write_private_json(_record_path(state_dir), rec)
    except BaseException:
        key_next.unlink(missing_ok=True)
        raise
    _audit(state_dir, creds.worker_id, "worker_key_rotation_prepared", _new_id("corr"),
           old_key_id=creds.public_key, new_key_id=new_id)
    return rec


def _check_pending_key(rec: dict[str, Any], state_dir: Path | None) -> None:
    key_next = _key_next(state_dir)
    try:
        if signing.public_key_b64(key_next) != rec.get("new_key_id"):
            raise KeyLifecycleError(
                "pending_key_mismatch",
                f"the pending key file does not match rotation.json; both keys are kept; {_REENROLL}",
            )
    except signing.SigningError as exc:
        raise KeyLifecycleError(
            "pending_key_lost",
            f"the pending new key cannot be used ({exc}); both keys are kept; {_REENROLL}",
        ) from exc


def _build_request(
    creds: w.WorkerCredentials, rec: dict[str, Any], new_key_path: Path, correlation_id: str,
) -> dict[str, Any]:
    nonce = signing.new_nonce()
    timestamp = w._now_iso()
    msg = signing.rotation_message(
        creds.worker_id, creds.tenant_id, creds.server_id, creds.public_key, rec["new_key_id"],
        rec["idempotency_key"], correlation_id, nonce, timestamp,
    )
    old_sig, new_sig = signing.sign_rotation(creds.private_key_path, new_key_path, msg)
    body = {
        "tenant_id": creds.tenant_id, "server_id": creds.server_id, "worker_id": creds.worker_id,
        "old_key_id": creds.public_key, "new_public_key": rec["new_key_id"],
        "public_key_algorithm": signing.ALGORITHM,
        "idempotency_key": rec["idempotency_key"], "correlation_id": correlation_id,
        "nonce": nonce, "timestamp": timestamp,
        "old_key_signature": old_sig, "new_key_signature": new_sig,
    }
    _validate(body, "worker-rotate-key.request", "rotation request")
    return body


def _dry_run(
    result: dict[str, Any], creds: w.WorkerCredentials, rec: dict[str, Any] | None, state_dir: Path | None,
) -> dict[str, Any]:
    """Preflight without a write or a request: signs a request with the old key and a throwaway new key."""
    steps: list[str]
    if rec is not None and rec.get("phase") == "server_confirmed":
        steps = ["finish the local switch to the already confirmed new key (no network request)"]
        request_valid: bool | None = None
    else:
        steps = []
        if rec is None:
            steps.append("generate a new Ed25519 key in a new 0600 file next to the current one")
        else:
            steps.append(f"resume the pending rotation (attempt {int(rec.get('attempts', 0)) + 1}) with its new key")
        steps += [
            f"send an OMES-WORKER-ROTATE-V1 request signed by the old and the new key to {ROTATE_ENDPOINT_PATH}",
            "switch to the new key only after a verified success response, then remove the old key file",
            "on timeout or an unverifiable answer keep both keys and report outcome_unknown",
        ]
        try:
            with tempfile.TemporaryDirectory(prefix="omes-rotate-dry-") as td:
                throwaway = Path(td) / "k"
                signing.generate_private_key(throwaway)
                probe = {"new_key_id": signing.public_key_b64(throwaway),
                         "idempotency_key": (rec or {}).get("idempotency_key") or _new_id("idem_rotate")}
                _build_request(creds, probe, throwaway, _new_id("corr"))
            request_valid = True
        except signing.SigningError as exc:
            raise KeyLifecycleError("keygen_failed", f"preflight failed, no Ed25519-capable OpenSSL: {exc}") from exc
    result.update(
        outcome="dry_run", ok=True, exit_code=EX_OK, request_valid=request_valid,
        endpoint=f"{creds.control_center_endpoint.rstrip('/')}{ROTATE_ENDPOINT_PATH}",
        pending_rotation=None if rec is None else {
            "phase": rec.get("phase"), "attempts": rec.get("attempts"), "new_key_id": rec.get("new_key_id"),
        },
        would=steps, state=_state_snapshot(state_dir, "old"),
        next_step="run again without --dry-run to rotate",
    )
    return result


def _attempt(
    result: dict[str, Any], http: w.HttpClient, creds: w.WorkerCredentials, rec: dict[str, Any],
    state_dir: Path | None,
) -> dict[str, Any]:
    correlation_id = _new_id("corr")
    body = _build_request(creds, rec, _key_next(state_dir), correlation_id)  # signing failures send nothing
    rec["attempts"] = int(rec.get("attempts", 0)) + 1
    rec["updated_at"] = w._now_iso()
    rec["last_error"] = None
    _write_private_json(_record_path(state_dir), rec)  # before the send: a crash mid-send is "unknown"
    audit_ok = _audit(state_dir, creds.worker_id, "worker_key_rotation_sent", correlation_id,
                      old_key_id=creds.public_key, new_key_id=rec["new_key_id"], attempt=rec["attempts"])
    result.update(correlation_id=correlation_id, idempotency_key=rec["idempotency_key"], attempt=rec["attempts"])

    url = f"{creds.control_center_endpoint.rstrip('/')}{ROTATE_ENDPOINT_PATH}"
    http_status: int | None = None
    try:
        resp = http.post_json(url, body)  # no X-OMES-* headers: the two body signatures authenticate it
    except w.WorkerError as exc:
        verdict, code = _classify_http(exc)
        http_status = exc.status_code if isinstance(exc, w.HttpStatusError) else None
    except Exception:  # noqa: BLE001 - anything that is not a verified answer is "unknown", never success
        verdict, code = "unknown", "transport_error"
    else:
        verdict, code = _judge_rotation_response(resp, body)

    result["server"] = {"verdict": verdict, "code": code, "http_status": http_status}
    if verdict == "rejected" and int(rec["attempts"]) > 1:
        # An earlier attempt may have been applied: a refusal now does not prove the server kept the old key.
        verdict, code = "unknown", "rejected_after_earlier_attempt"
        result["server"]["code"] = code

    if verdict == "confirmed":
        rec["phase"] = "server_confirmed"
        rec["updated_at"] = w._now_iso()
        _write_private_json(_record_path(state_dir), rec)
        _audit(state_dir, creds.worker_id, "worker_key_rotation_confirmed", correlation_id,
               old_key_id=creds.public_key, new_key_id=rec["new_key_id"], server_status=code)
        return _finish_switch(result, creds, rec, state_dir)

    if verdict == "rejected":
        _drop_pending(state_dir)
        _audit(state_dir, creds.worker_id, "worker_key_rotation_rejected", correlation_id,
               old_key_id=creds.public_key, new_key_id=rec["new_key_id"], code=code)
        result.update(outcome="rejected", ok=False, exit_code=EX_ERROR, audit_recorded=audit_ok,
                      state=_state_snapshot(state_dir, "old"),
                      next_step="the Control Center refused the rotation and the old key is unchanged; "
                                "fix the cause and run 'omes worker rotate-key' again")
        return result

    rec["phase"] = "outcome_unknown"
    rec["last_error"] = code
    rec["updated_at"] = w._now_iso()
    _write_private_json(_record_path(state_dir), rec)
    _audit(state_dir, creds.worker_id, "worker_key_rotation_outcome_unknown", correlation_id,
           old_key_id=creds.public_key, new_key_id=rec["new_key_id"], code=code)
    result.update(
        outcome="outcome_unknown", ok=False, exit_code=EX_NETWORK, audit_recorded=audit_ok,
        state=_state_snapshot(state_dir, "old"),
        next_step="both keys are kept and the Control Center may or may not have applied the rotation; run "
                  "'omes worker rotate-key' again (same new key and idempotency key; a server that already "
                  "rotated answers already_rotated and the switch is finished); if it keeps failing, "
                  f"{_REENROLL}",
    )
    return result


def _finish_switch(
    result: dict[str, Any], creds: w.WorkerCredentials, rec: dict[str, Any], state_dir: Path | None,
) -> dict[str, Any]:
    """Roll the local state forward to the new key the Control Center confirmed. No network request."""
    key_final = _key_final(state_dir)
    key_next = _key_next(state_dir)
    new_id = rec["new_key_id"]
    try:
        if signing.public_key_b64(key_next) != new_id:
            raise KeyLifecycleError("pending_key_mismatch", f"the pending key does not match; {_REENROLL}")
    except signing.SigningError as exc:
        raise KeyLifecycleError(
            "pending_key_lost",
            f"the Control Center confirmed the new key but its key file cannot be used ({exc}); {_REENROLL}",
        ) from exc
    new_creds = dataclasses.replace(creds, public_key=new_id)
    try:
        w._install_key_and_credentials(new_creds, key_next, key_final, state_dir, keep_pending=True)
    except w.EnrollmentError as exc:
        _audit(state_dir, creds.worker_id, "worker_key_rotation_switch_failed",
               str(result.get("correlation_id") or _new_id("corr")), new_key_id=new_id)
        raise KeyLifecycleError(
            "local_switch_failed",
            "the Control Center already accepted the new key but this host could not switch to it "
            f"({type(exc.__cause__ or exc).__name__}); the old key and the new key are kept; run "
            "'omes worker rotate-key' again to finish the switch (it sends no request)",
        ) from exc

    # Post-mutation check: the credentials name the new key, the key file is that key, nothing stale is left.
    reloaded = w.load_credentials(state_dir)
    verified = bool(
        reloaded is not None and reloaded.public_key == new_id
        and signing.public_key_b64(key_final) == new_id
        and not os.path.lexists(w._prev_key_path(state_dir))
    )
    if not verified:
        raise KeyLifecycleError(
            "post_switch_verification_failed",
            f"the switch to the new key could not be verified; {_REENROLL}",
        )
    _drop_pending(state_dir)
    audit_ok = _audit(state_dir, creds.worker_id, "worker_key_rotation_switched",
                      str(result.get("correlation_id") or _new_id("corr")),
                      old_key_id=creds.public_key, new_key_id=new_id)
    result.update(
        outcome="rotated", ok=True, exit_code=EX_OK, new_key_id=new_id, verified=True, audit_recorded=audit_ok,
        old_key_file_removed=not os.path.lexists(w._prev_key_path(state_dir)),
        secure_erase=False, state=_state_snapshot(state_dir, "new"),
        next_step="run 'omes worker heartbeat' to confirm the Control Center accepts the new key",
    )
    return result


def settle_pending_switch(state_dir: Path | None = None) -> bool:
    """Finish a switch the Control Center already confirmed (crash or write failure after the answer)."""
    rec = _read_record(state_dir)
    if rec is None or rec.get("phase") != "server_confirmed":
        return False
    creds = w.load_credentials(state_dir)
    if creds is None:
        return False
    if rec.get("new_key_id") == creds.public_key:
        _drop_pending(state_dir)
        return True
    if rec.get("old_key_id") != creds.public_key:
        return False
    _finish_switch({"command": "worker rotate-key"}, creds, rec, state_dir)
    return True


# --------------------------------------------------------------------------- revocation
def _read_marker(state_dir: Path | None) -> dict[str, Any] | None:
    return _read_private_json(_marker_path(state_dir), "revocation_marker_unreadable", _REENROLL)


def _judge_revocation_response(resp: Any, body: dict[str, Any]) -> tuple[str, str]:
    if not isinstance(resp, dict):
        return "unknown", "invalid_response"
    if schema_mod.validate(resp, w._load_schema("worker-revoke-key.response")):
        return "unknown", "invalid_response"
    echoes = {
        "tenant_id": body["tenant_id"], "server_id": body["server_id"], "worker_id": body["worker_id"],
        "key_id": body["key_id"], "idempotency_key": body["idempotency_key"],
    }
    if any(resp.get(k) != v for k, v in echoes.items()):
        return "unknown", "response_mismatch"
    if resp["status"] == "rejected":
        return "rejected", str(resp.get("reason_code") or "server_rejected")
    return "confirmed", resp["status"]


def revoke_key(
    reason: str = "operator_requested", state_dir: Path | None = None, client: w.HttpClient | None = None,
    notify: bool = True, dry_run: bool = False,
) -> dict[str, Any]:
    """Revoke the current worker key on this host and tell the Control Center if it can be reached."""
    if reason not in REVOCATION_REASONS:
        raise KeyLifecycleError("invalid_reason", f"reason must be one of {', '.join(REVOCATION_REASONS)}")
    creds = w.load_credentials(state_dir)
    if creds is None:
        raise KeyLifecycleError("not_enrolled", "Host is not enrolled. Run 'omes worker enroll' first.")
    http = client or w.HttpClient()
    marker = _read_marker(state_dir)
    result = _base_result("worker revoke-key", creds)
    result.update(key_id=creds.public_key, reason=reason, dry_run=dry_run, reenroll_required=True)
    already = marker is not None

    if dry_run:
        would = [] if already else ["write the local revocation marker first (the key then signs nothing more)"]
        if not already and os.path.lexists(_record_path(state_dir)):
            would.append("discard the pending key rotation and its new key file")
        would.append(
            "notify the Control Center with an OMES-WORKER-REVOKE-V1 notice" if notify
            else "skip the Control Center notification (--no-notify)"
        )
        result.update(outcome="dry_run", ok=True, exit_code=EX_OK, local_revoked=already, would=would,
                      endpoint=f"{creds.control_center_endpoint.rstrip('/')}{REVOKE_ENDPOINT_PATH}",
                      next_step="run again without --dry-run to revoke")
        return result

    if marker is None:
        marker = {
            "schema_version": _RECORD_VERSION, "key_id": creds.public_key, "worker_id": creds.worker_id,
            "tenant_id": creds.tenant_id, "server_id": creds.server_id, "revoked_at": w._now_iso(),
            "reason": reason, "idempotency_key": _new_id("idem_revoke"), "correlation_id": _new_id("corr"),
            "notification": "pending", "notified_at": None, "last_error": None,
        }
        _write_private_json(_marker_path(state_dir), marker)  # local revocation first, durable
        discarded = os.path.lexists(_record_path(state_dir)) or os.path.lexists(_key_next(state_dir))
        _drop_pending(state_dir)
        _audit(state_dir, creds.worker_id, "worker_key_revoked", marker["correlation_id"],
               key_id=creds.public_key, reason=reason, pending_rotation_discarded=discarded)
        result["pending_rotation_discarded"] = discarded
    result.update(
        local_revoked=True, correlation_id=marker["correlation_id"], idempotency_key=marker["idempotency_key"],
        reason=marker.get("reason", reason), already_revoked=already,
    )

    if marker.get("notification") == "confirmed":
        result.update(outcome="already_revoked", ok=True, exit_code=EX_OK, server_notification="confirmed",
                      server_notified=True,
                      next_step="none; re-enroll when a new challenge is available")
        return result
    if not notify:
        result.update(outcome="revoked", ok=True, exit_code=EX_OK, server_notification="skipped",
                      server_notified=False,
                      next_step="revoke the worker in the Control Center, then re-enroll with a new challenge")
        return result
    return _notify_revocation(result, http, creds, marker, state_dir)


def _notify_revocation(
    result: dict[str, Any], http: w.HttpClient, creds: w.WorkerCredentials, marker: dict[str, Any],
    state_dir: Path | None,
) -> dict[str, Any]:
    correlation_id = _new_id("corr")
    body: dict[str, Any] | None = None
    verdict, code, http_status = "not_sent", "signing_unavailable", None
    try:
        nonce, timestamp = signing.new_nonce(), w._now_iso()
        msg = signing.revocation_message(
            creds.worker_id, creds.tenant_id, creds.server_id, marker["key_id"], marker["reason"],
            marker["idempotency_key"], correlation_id, nonce, timestamp,
        )
        body = {
            "tenant_id": creds.tenant_id, "server_id": creds.server_id, "worker_id": creds.worker_id,
            "key_id": marker["key_id"], "public_key_algorithm": signing.ALGORITHM, "reason": marker["reason"],
            "idempotency_key": marker["idempotency_key"], "correlation_id": correlation_id,
            "nonce": nonce, "timestamp": timestamp,
            "key_signature": signing.sign_revocation_notice(creds.private_key_path, msg),
        }
        _validate(body, "worker-revoke-key.request", "revocation request")
    except signing.SigningError:
        body = None  # key missing or unusable: the host is revoked, the server cannot be told by this key
    if body is not None:
        url = f"{creds.control_center_endpoint.rstrip('/')}{REVOKE_ENDPOINT_PATH}"
        try:
            resp = http.post_json(url, body)
        except w.WorkerError as exc:
            verdict, code = _classify_http(exc)
            http_status = exc.status_code if isinstance(exc, w.HttpStatusError) else None
            if code == "transport_error":
                verdict = "unreachable"  # not proven delivered; the host is revoked either way
        except Exception:  # noqa: BLE001
            verdict, code = "unreachable", "transport_error"
        else:
            verdict, code = _judge_revocation_response(resp, body)

    notification = verdict if verdict in ("confirmed", "rejected", "unknown", "unreachable") else "not_sent"
    marker["notification"] = notification
    marker["last_error"] = None if verdict == "confirmed" else code
    marker["notified_at"] = w._now_iso() if verdict == "confirmed" else marker.get("notified_at")
    _write_private_json(_marker_path(state_dir), marker)
    audit_ok = _audit(state_dir, creds.worker_id, f"worker_key_revocation_{notification}", correlation_id,
                      key_id=marker["key_id"], code=None if verdict == "confirmed" else code)
    exit_code = {"confirmed": EX_OK, "rejected": EX_ERROR}.get(verdict, EX_NETWORK)
    result.update(
        outcome="revoked", ok=exit_code == EX_OK, exit_code=exit_code, server_notification=notification,
        server_notified=verdict == "confirmed",
        server={"code": code, "http_status": http_status}, audit_recorded=audit_ok,
        next_step=(
            "the Control Center confirmed the revocation; re-enroll when a new challenge is available"
            if verdict == "confirmed" else
            "this host is revoked but the Control Center was NOT told: run 'omes worker revoke-key' again "
            "when it is reachable, or revoke the worker in the Control Center directly"
        ),
    )
    return result


# --------------------------------------------------------------------------- CLI
def _render(result: dict[str, Any], as_json: bool) -> None:
    out = sys.stdout
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True), file=out)
        return
    cmd = result["command"].replace("worker ", "")
    line = f"[omes-worker] {cmd}: {result.get('outcome', 'error')}"
    if "error" in result:
        line += f" ({result['error']['code']}): {result['error']['message']}"
    print(line, file=out)
    for key in ("old_key_id", "new_key_id", "key_id", "server_notified", "server_notification", "attempt",
                "correlation_id"):
        if key in result:
            print(f"  {key}: {result[key]}", file=out)
    for step in result.get("would", []):
        print(f"  would: {step}", file=out)
    if result.get("next_step"):
        print(f"  next: {result['next_step']}", file=out)


def _error_result(command: str, exc: Exception, code: str) -> dict[str, Any]:
    return {
        "command": command, "ok": False, "outcome": "refused", "exit_code": EX_ERROR,
        "error": {"code": code, "message": str(exc)},
    }


def run_cli(args: Any, client: w.HttpClient | None = None, state_dir: Path | None = None) -> int:
    """Handle `omes worker rotate-key|revoke-key`; stdout carries only the result (one JSON object with --json)."""
    command = f"worker {args.subcommand}"
    try:
        if args.subcommand == "rotate-key":
            result = rotate_key(state_dir, client, dry_run=args.dry_run)
        else:
            result = revoke_key(args.reason, state_dir, client, notify=not args.no_notify, dry_run=args.dry_run)
    except KeyLifecycleError as exc:
        result = _error_result(command, exc, exc.code)
    except (w.LegacyCredentialsError, w.InconsistentCredentialsError) as exc:
        result = _error_result(command, exc, "credentials_unusable")
    except signing.SigningError as exc:
        result = _error_result(command, exc, "signing_failed")
    _render(result, args.json)
    return int(result["exit_code"])
