#!/usr/bin/env python3
"""omes job <subcommand> - CLI entry point for the OMES control job runner
(invoked by lib/omes/cmd/job.sh). Stdlib only (ADR-0012).

Exit codes follow docs/cli.md's stable exit-code contract (0 ok, 1
general error, 2 usage error).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import cancel, correlation, reconcile, runner, schema, store

EX_OK = 0
EX_ERROR = 1
EX_USAGE = 2

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEPLOYMENT_REQUEST_SCHEMA = (
    _REPO_ROOT / "contracts" / "control-center" / "v1" / "deployment.request.schema.json"
)


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True))


def _job_summary(record: dict) -> dict:
    return {
        "job_id": record["job_id"],
        "tenant_id": record["tenant_id"],
        "operation": record["operation"],
        "state": record["state"],
        "target": record["target"],
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
        "error": record.get("error"),
    }


def cmd_submit(args: argparse.Namespace) -> int:
    try:
        with open(args.file, "r", encoding="utf-8") as fh:
            request = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: could not read/parse {args.file}: {exc}", file=sys.stderr)
        return EX_USAGE

    schema_doc = schema.load_json(_DEPLOYMENT_REQUEST_SCHEMA)
    errors = schema.validate(request, schema_doc)
    if errors:
        if args.json:
            _print_json({"error": "schema_validation_failed", "reasons": errors})
        else:
            print("error: request failed schema validation:", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
        return EX_ERROR

    try:
        record, replayed = store.submit(request)
    except store.TenantNotConfiguredError as exc:
        if args.json:
            _print_json({"error": "tenant_not_configured", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except store.CrossTenantError as exc:
        if args.json:
            _print_json({"error": "cross_tenant_rejected", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except store.InvalidCorrelationError as exc:
        if args.json:
            _print_json({"error": "invalid_correlation_id", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except (store.ValidationFailedError, store.PolicyDeniedError, store.PolicyUnavailableError) as exc:
        code = "policy_unavailable" if isinstance(exc, store.PolicyUnavailableError) else "policy_denied"
        if args.json:
            _print_json({"error": code, "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR

    if args.json:
        _print_json({**_job_summary(record), "replayed": replayed})
    else:
        verb = "replayed (idempotent)" if replayed else "submitted"
        print(f"{record['job_id']}: {verb}, state={record['state']}")
    return EX_OK


def cmd_approve(args: argparse.Namespace) -> int:
    try:
        record = store.load_job(args.job_id)
        store.approve(record, actor=args.actor)
    except store.JobsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    if args.json:
        _print_json(_job_summary(record))
    else:
        print(f"{record['job_id']}: approved by {args.actor}")
    return EX_OK


def cmd_run(args: argparse.Namespace) -> int:
    try:
        record = store.load_job(args.job_id)
        record = runner.run(record, actor=args.actor)
    except store.JobsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except runner.RunCancelledError as exc:
        # SIGTERM from `omes job cancel` (issue #395): the command was stopped
        # and the record is intentionally left `running`; the canceller
        # verifies this process is gone and records `cancelled`.
        if args.json:
            _print_json({"job_id": args.job_id, "state": "running", "interrupted": "cancellation_requested"})
        print(f"{args.job_id}: stopped on a cancellation request ({exc}); `omes job cancel` records the outcome", file=sys.stderr)
        return EX_ERROR
    if args.json:
        _print_json(_job_summary(record))
    else:
        print(f"{record['job_id']}: {record['state']}")
    return EX_OK if record["state"] in ("succeeded", "rolled_back") else EX_ERROR


def cmd_status(args: argparse.Namespace) -> int:
    try:
        record = store.load_job(args.job_id)
    except store.UnknownJobError:
        print(f"error: unknown job {args.job_id}", file=sys.stderr)
        return EX_ERROR
    if args.json:
        _print_json(record)
    else:
        print(f"{record['job_id']}: {record['state']} (operation={record['operation']})")
    return EX_OK


def cmd_list(args: argparse.Namespace) -> int:
    records = store.list_jobs()
    if args.state:
        records = [r for r in records if r["state"] == args.state]
    if args.json:
        _print_json({"jobs": [_job_summary(r) for r in records]})
    else:
        for r in records:
            print(f"{r['job_id']}  {r['state']}  {r['operation']}")
    return EX_OK


def _cancel_running(args: argparse.Namespace, record: dict) -> int:
    """`omes job cancel` on a `running` job (issue #395). Exit 0 only when the
    job is `cancelled` after the executor was proven stopped; exit 1 for every
    other outcome (not proven stopped, executor already gone and reconciled,
    job moved on, tenant refusal)."""
    try:
        result = cancel.cancel_running(record, actor=args.actor)
    except store.TenantNotConfiguredError as exc:
        if args.json:
            _print_json({"error": "tenant_not_configured", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except store.CrossTenantError as exc:
        if args.json:
            _print_json({"error": "cross_tenant_rejected", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except store.JobsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    if args.json:
        _print_json(result)
    elif result["outcome"] == "cancelled":
        print(f"{result['job_id']}: cancelled by {args.actor} (executor stop verified)")
    else:
        print(f"{result['job_id']}: not cancelled: {result['outcome']} (state={result['state']}, {result['reason']})")
        if result.get("error"):
            print(f"  {result['error']['code']}: {result['error']['message']}", file=sys.stderr)
    return EX_OK if result["outcome"] == "cancelled" else EX_ERROR


def cmd_cancel(args: argparse.Namespace) -> int:
    try:
        record = store.load_job(args.job_id)
        if record.get("state") == "running":
            return _cancel_running(args, record)
        store.cancel(record, actor=args.actor)
    except store.JobsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    if args.json:
        _print_json(_job_summary(record))
    else:
        print(f"{record['job_id']}: cancelled by {args.actor}")
    return EX_OK


def cmd_expire(args: argparse.Namespace) -> int:
    expired = store.expire_stale_jobs()
    if args.json:
        _print_json({"expired": expired})
    else:
        print(f"expired: {len(expired)}")
        for job_id in expired:
            print(f"  ! {job_id}")
    return EX_OK


def cmd_reconcile(args: argparse.Namespace) -> int:
    """Reconciles orphaned `running` jobs (issue #271). Exit 0 when the
    reconciliation itself completed - including when it moved a job to
    `failed` (that is the safe, intended outcome for an unverifiable run);
    exit 1 for an unknown job, a job outside the local tenant/server scope, or
    no configured local tenant (default-deny, #318; same `tenant_not_configured`
    / `cross_tenant_rejected` JSON errors as `submit`)."""
    try:
        result = reconcile.reconcile(job_id=args.job, actor=args.actor)
    except store.UnknownJobError:
        print(f"error: unknown job {args.job}", file=sys.stderr)
        return EX_ERROR
    except store.TenantNotConfiguredError as exc:
        if args.json:
            _print_json({"error": "tenant_not_configured", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    except store.CrossTenantError as exc:
        if args.json:
            _print_json({"error": "cross_tenant_rejected", "reason": str(exc)})
        else:
            print(f"error: {exc}", file=sys.stderr)
        return EX_ERROR
    if args.json:
        # stdout stays machine-readable; human-oriented logs go to stderr.
        for entry in result["reconciled"]:
            print(f"reconciled {entry['job_id']}: {entry['state']} ({entry['reason']}, {entry['classification']})", file=sys.stderr)
        _print_json(result)
    else:
        print(f"reconciled: {len(result['reconciled'])}  unchanged: {len(result['unchanged'])}")
        for entry in result["reconciled"]:
            print(f"  ! {entry['job_id']}  {entry['state']}  {entry['reason']}")
    return EX_OK


def cmd_envelopes(args: argparse.Namespace) -> int:
    """Read-only emitter (issue #356): prints the schema-valid correlation
    envelopes projected from one job record's own history. Evidence, not
    authority (ADR-0032 rule 5). Nothing is written, persisted or sent: the
    output is a rebuildable projection (`correlation.envelopes_for_job`) and
    can be regenerated at any time. Same default-deny tenant/server scope as
    `reconcile` (#318). Exit 1 for an unknown job, an out-of-scope job, no
    configured local tenant, or an identifier the envelope contract cannot
    express (never rewritten)."""
    from observability import envelope as envelope_mod

    def _fail(code: str, reason: str) -> int:
        if args.json:
            _print_json({"error": code, "reason": reason})
        else:
            print(f"error: {reason}", file=sys.stderr)
        return EX_ERROR

    try:
        record = store.load_job(args.job_id)
    except store.UnknownJobError:
        return _fail("unknown_job", f"unknown job {args.job_id}")
    try:
        store.assert_record_in_local_scope(record)
    except store.TenantNotConfiguredError as exc:
        return _fail("tenant_not_configured", str(exc))
    except store.CrossTenantError as exc:
        return _fail("cross_tenant_rejected", str(exc))
    try:
        events = correlation.envelopes_for_job(record)
    except correlation.CorrelationError as exc:
        return _fail("envelope_not_expressible", str(exc))

    reduced = envelope_mod.reduce_events(events)
    if args.json:
        _print_json(
            {
                "job_id": record["job_id"],
                "tenant_id": record["tenant_id"],
                "correlation_id": record["correlation_id"],
                "envelopes": events,
                "convergence": {
                    "ok": reduced["ok"],
                    "errors": reduced["errors"],
                    "projection": reduced["projection"],
                },
            }
        )
    else:
        for e in events:
            print(f"{e['event_id']}  {e['status']}  {e['event_type']}  {e['observed_at']}")
    return EX_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omes job")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_submit = sub.add_parser("submit", help="submit a deployment.request job")
    p_submit.add_argument("--file", required=True, help="path to a deployment.request JSON document")
    p_submit.add_argument("--json", action="store_true")
    p_submit.set_defaults(func=cmd_submit)

    p_approve = sub.add_parser("approve", help="approve a queued destructive job")
    p_approve.add_argument("job_id")
    p_approve.add_argument("--actor", required=True)
    p_approve.add_argument("--json", action="store_true")
    p_approve.set_defaults(func=cmd_approve)

    p_run = sub.add_parser("run", help="execute an approved (or auto-approvable) job")
    p_run.add_argument("job_id")
    p_run.add_argument("--actor", default="system")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_status = sub.add_parser("status", help="show a job's full record")
    p_status.add_argument("job_id")
    p_status.add_argument("--json", action="store_true")
    p_status.set_defaults(func=cmd_status)

    p_list = sub.add_parser("list", help="list jobs")
    p_list.add_argument("--state", choices=store.STATES, default=None)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_cancel = sub.add_parser(
        "cancel",
        help="cancel a queued/approved job, or stop a running one (reports cancelled only after the executor is proven stopped)",
    )
    p_cancel.add_argument("job_id")
    p_cancel.add_argument("--actor", required=True)
    p_cancel.add_argument("--json", action="store_true")
    p_cancel.set_defaults(func=cmd_cancel)

    p_expire = sub.add_parser("expire", help="expire queued/approved jobs older than the TTL")
    p_expire.add_argument("--json", action="store_true")
    p_expire.set_defaults(func=cmd_expire)

    p_reconcile = sub.add_parser(
        "reconcile",
        help="reconcile orphaned `running` jobs via read-back (never reports success without evidence)",
    )
    p_reconcile.add_argument("--job", default=None, help="reconcile only this job id (default: every running job in scope)")
    p_reconcile.add_argument("--actor", default="system")
    p_reconcile.add_argument("--json", action="store_true")
    p_reconcile.set_defaults(func=cmd_reconcile)

    p_env = sub.add_parser(
        "envelopes",
        help="emit a job's correlation envelopes (read-only, rebuildable projection; evidence, not authority)",
    )
    p_env.add_argument("job_id")
    p_env.add_argument("--json", action="store_true")
    p_env.set_defaults(func=cmd_envelopes)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
