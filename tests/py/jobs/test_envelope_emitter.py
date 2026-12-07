"""tests/py/jobs/test_envelope_emitter.py - `omes job envelopes`, the read-only
correlation-envelope emitter (issue #356). Fakes only: an in-memory Control
Center (via the worker's mock handlers), a `true` argv override, no network,
no host. The emitter is evidence, not authority (ADR-0032): these tests also
pin that it writes nothing and emits only the envelope's allowed fields."""
from __future__ import annotations

import contextlib
import io
import json
import os
import random
from pathlib import Path
from typing import Any

from . import _pathfix  # noqa: F401
from jobs import cli, correlation, schema, store
from observability import envelope

from .test_correlation import CAUSE, CORR, SPAN, TRACE, _Base, _job

SECOND_JOB_IDEM = "idem-356-second-0001"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent

# Strings that must never reach an envelope, whichever job-record field
# carries them: prompt/transcript text, tool arguments/results, auth headers,
# credentials and free-text errors.
POISON = {
    "prompt": "PROMPT-TEXT-IGNORE-PREVIOUS-INSTRUCTIONS",
    "transcript": "TRANSCRIPT-USER-SAID-HELLO",
    "tool_args": "TOOLARGS-rm-rf-slash",
    "tool_result": "TOOLRESULT-secret-file-contents",
    "authorization": "Bearer sk-live-AUTHHEADER-SUPERSECRET",
    "password": "PASSWORD-hunter2-hunter2",
    "error_text": "ERRORTEXT-stack-trace-with-path",
}


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def tree_snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class TestEnvelopesCli(_Base):
    def _run_job(self, **extra: Any) -> str:
        res, _ = self.poll(_job(**extra))
        self.assertEqual(res["state"], "succeeded")
        return res["job_id"]

    def test_json_output_is_schema_valid_and_carries_correlation(self) -> None:
        job_id = self._run_job(causation_id=CAUSE, trace_id=TRACE, span_id=SPAN)
        code, out, _ = run_cli("envelopes", job_id, "--json")
        self.assertEqual(code, cli.EX_OK)
        doc = json.loads(out)
        self.assertEqual((doc["job_id"], doc["tenant_id"], doc["correlation_id"]), (job_id, "tenant-acme", CORR))
        self.assertEqual([e["status"] for e in doc["envelopes"]], ["pending", "pending", "running", "succeeded"])
        env_schema = schema.load_json(envelope.SCHEMA_PATH)
        for e in doc["envelopes"]:
            self.assertEqual(schema.validate(e, env_schema), [])
            self.assertEqual(envelope.validate(e), [])
            self.assertEqual((e["correlation_id"], e["trace_id"], e["span_id"]), (CORR, TRACE, SPAN))
        self.assertTrue(doc["convergence"]["ok"])
        self.assertEqual(doc["convergence"]["projection"][0]["status"], "succeeded")

    def test_human_output_one_line_per_event(self) -> None:
        job_id = self._run_job()
        code, out, _ = run_cli("envelopes", job_id)
        self.assertEqual(code, cli.EX_OK)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[0].startswith(f"{job_id}.0000  pending  job.queued"))
        self.assertIn("succeeded  job.succeeded", lines[-1])

    def test_emitter_is_read_only(self) -> None:
        job_id = self._run_job()
        before = tree_snapshot(self.root)
        for argv in (("envelopes", job_id, "--json"), ("envelopes", job_id)):
            self.assertEqual(run_cli(*argv)[0], cli.EX_OK)
        self.assertEqual(tree_snapshot(self.root), before)

    def test_output_is_deterministic(self) -> None:
        job_id = self._run_job()
        self.assertEqual(run_cli("envelopes", job_id, "--json")[1], run_cli("envelopes", job_id, "--json")[1])

    def test_unknown_job_is_an_error(self) -> None:
        code, out, _ = run_cli("envelopes", "job-does-not-exist", "--json")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertEqual(json.loads(out)["error"], "unknown_job")

    def test_tenant_not_configured_is_refused(self) -> None:
        job_id = self._run_job()
        os.environ.pop("OMES_JOBS_TENANT_ID")
        code, out, _ = run_cli("envelopes", job_id, "--json")
        self.assertEqual(code, cli.EX_ERROR)
        doc = json.loads(out)
        self.assertEqual(doc["error"], "tenant_not_configured")
        self.assertNotIn("envelopes", doc)

    def test_cross_tenant_job_is_not_emitted(self) -> None:
        job_id = self._run_job()
        os.environ["OMES_JOBS_TENANT_ID"] = "tenant-evil"
        code, out, _ = run_cli("envelopes", job_id, "--json")
        self.assertEqual(code, cli.EX_ERROR)
        doc = json.loads(out)
        self.assertEqual(doc["error"], "cross_tenant_rejected")
        self.assertNotIn("envelopes", doc)

    def test_unexpressible_identifier_is_an_error_not_rewritten(self) -> None:
        record, _ = store.submit(_job(correlation_id="short"), root=self.root)
        code, out, _ = run_cli("envelopes", record["job_id"], "--json")
        self.assertEqual(code, cli.EX_ERROR)
        doc = json.loads(out)
        self.assertEqual(doc["error"], "envelope_not_expressible")
        self.assertNotIn("envelopes", doc)


class TestProducerEmitsOnlyAllowedFields(_Base):
    def test_poison_in_job_record_never_reaches_an_envelope(self) -> None:
        res, _ = self.poll(_job(parameters={"note": POISON["prompt"], "transcript": POISON["transcript"]}))
        job_id = res["job_id"]
        # Plant free text / credentials in every kind of record field a future
        # change might be tempted to copy: top-level keys, nested output,
        # error text, actor and history notes.
        path = self.root / "jobs" / f"{job_id}.json"
        record = json.loads(path.read_text())
        record.update({
            "prompt": POISON["prompt"], "transcript": POISON["transcript"],
            "tool_args": [POISON["tool_args"]], "tool_result": POISON["tool_result"],
            "headers": {"Authorization": POISON["authorization"]},
            "password": POISON["password"],
            "error": {"code": "x", "message": POISON["error_text"]},
            "output": POISON["tool_result"],
        })
        record["actor"] = {"type": "service", "id": POISON["authorization"]}
        for entry in record["history"]:
            entry["note"] = POISON["transcript"]
            entry["actor"] = POISON["authorization"]
        path.write_text(json.dumps(record))

        events = correlation.envelopes_for_job(store.load_job(job_id, self.root))
        code, out, _ = run_cli("envelopes", job_id, "--json")
        self.assertEqual(code, cli.EX_OK)
        _, human, _ = run_cli("envelopes", job_id)
        blob = json.dumps(events) + out + human
        for label, needle in POISON.items():
            self.assertNotIn(needle, blob, label)

        allowed = set(schema.load_json(envelope.SCHEMA_PATH)["properties"])
        for e in events:
            self.assertLessEqual(set(e), allowed)
            self.assertEqual(envelope.validate(e), [])
            self.assertFalse(set(e) & envelope.FORBIDDEN_FIELD_NAMES)


class TestEndToEndFakeProvider(_Base):
    def test_one_correlation_id_survives_submit_poll_result_cli_envelope(self) -> None:
        res, sent = self.poll(_job(causation_id=CAUSE, trace_id=TRACE, span_id=SPAN))
        job_id = res["job_id"]
        self.assertEqual(sent["correlation_id"], CORR)
        self.assertEqual(store.load_job(job_id, self.root)["correlation_id"], CORR)
        self.assertTrue(all(line["correlation_id"] == CORR for line in self.audit_lines()))
        doc = json.loads(run_cli("envelopes", job_id, "--json")[1])
        self.assertEqual({e["correlation_id"] for e in doc["envelopes"]}, {CORR})
        self.assertEqual({e["tenant_id"] for e in doc["envelopes"]}, {"tenant-acme"})
        self.assertEqual(doc["envelopes"][0]["causation_id"], CAUSE)

    def test_cross_tenant_substitution_rejected_end_to_end(self) -> None:
        # A job for another tenant is rejected by the worker; nothing is
        # stored, so there is nothing to emit.
        _, sent = self.poll(_job(tenant_id="tenant-evil"))
        self.assertEqual(sent["error"]["code"], "tenant_mismatch")
        self.assertEqual(store.list_jobs(self.root), [])
        self.assertEqual(run_cli("envelopes", "job-anything", "--json")[0], cli.EX_ERROR)
        # A forged event for another tenant inside the same correlation_id is
        # rejected by the reducer.
        res, _ = self.poll(_job(**{"idempotency_key": SECOND_JOB_IDEM}))
        doc = json.loads(run_cli("envelopes", res["job_id"], "--json")[1])
        forged = dict(doc["envelopes"][1], tenant_id="tenant-evil", event_id="forged-event-0001")
        got = envelope.reduce_events(doc["envelopes"] + [forged])
        self.assertFalse(got["ok"])
        self.assertTrue(any("cross-tenant" in e for e in got["errors"]))


class TestEmitterOutputConverges(_Base):
    """Regression on the real producer output (the CLI's own JSON), not on
    hand-built fixtures: duplicate and out-of-order delivery converge."""

    def test_duplicate_and_out_of_order_delivery_converges(self) -> None:
        res, _ = self.poll(_job(trace_id=TRACE))
        doc = json.loads(run_cli("envelopes", res["job_id"], "--json")[1])
        events = doc["envelopes"]
        canonical = envelope.reduce_events(events)
        self.assertEqual(canonical["projection"], doc["convergence"]["projection"])
        rng = random.Random(356)
        for _ in range(25):
            delivery = events + events[:2] + list(reversed(events))
            rng.shuffle(delivery)
            got = envelope.reduce_events(delivery)
            self.assertTrue(got["ok"], got["errors"])
            self.assertEqual(got["projection"], canonical["projection"])
            self.assertEqual(got["stats"]["unique"], len(events))
        self.assertEqual(canonical["projection"][0]["status"], "succeeded")
        # A late-arriving older non-terminal event never reverts the terminal one.
        self.assertEqual(envelope.reduce_events([events[-1], events[0]])["projection"][0]["status"], "succeeded")

    def test_reprojecting_after_the_fact_yields_identical_events(self) -> None:
        res, _ = self.poll(_job())
        first = json.loads(run_cli("envelopes", res["job_id"], "--json")[1])["envelopes"]
        again = json.loads(run_cli("envelopes", res["job_id"], "--json")[1])["envelopes"]
        self.assertEqual(first, again)
        self.assertEqual(envelope.reduce_events(first + again)["stats"]["unique"], len(first))
