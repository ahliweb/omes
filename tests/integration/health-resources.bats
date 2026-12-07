#!/usr/bin/env bats
# tests/integration/health-resources.bats - `omes health resources` wiring
# (issue #404). The collection logic is covered by
# tests/py/health/test_resources.py against a fake /proc; these tests only
# assert the bash <-> python wiring on the real kernel interfaces of the test
# machine: dispatch, --json is exactly one schema-valid document on stdout,
# a secret in the environment never reaches the output, --previous delta,
# usage errors and exit codes. docker and systemctl are the shims on PATH
# (tests/shims), so no real container or unit is ever touched.

setup() {
  load '../test_helper.bash'
  omes_test_setup
  export OMES_BIN="${OMES_TEST_ROOT}/bin/omes"
  unset OMES_HOST_ALIAS || true
}

teardown() {
  omes_test_teardown
}

# _validate_snapshot: validates $OMES_TEST_JSON against the published contract.
_validate_snapshot() {
  OMES_TEST_JSON="$output" OMES_REPO="$OMES_TEST_ROOT" python3 -c '
import json
import os
import sys

repo = os.environ["OMES_REPO"]
sys.path.insert(0, os.path.join(repo, "lib", "omes", "py"))
from pathlib import Path
from jobs import schema

doc = json.loads(os.environ["OMES_TEST_JSON"])
sch = schema.load_json(Path(repo) / "contracts" / "control-center" / "v1" / "health-resources.snapshot.schema.json")
errors = schema.validate(doc, sch)
assert not errors, errors
assert doc["kind"] == "health_resources"
assert doc["schema_version"] == "1.0.0"
assert doc["collection"] in ("complete", "partial")
'
}

@test "health resources --json is exactly one schema-valid document and exits 0" {
  omes_run_stdout_only "$OMES_BIN" health resources --json
  [ "$status" -eq 0 ]
  _validate_snapshot
}

@test "health resources accepts the global --json flag between health and the target" {
  omes_run_stdout_only "$OMES_BIN" health --json resources
  [ "$status" -eq 0 ]
  _validate_snapshot
}

@test "health resources human output is not JSON and says what it is" {
  run "$OMES_BIN" health resources
  [ "$status" -eq 0 ]
  [[ "$output" == *"health resources: collection="* ]]
}

@test "health resources never prints a secret or environment value; only a well-shaped alias" {
  export OMES_API_TOKEN="tok-SENTINEL-1111"
  export HERMES_BOT_PASSWORD="pw-SENTINEL-2222"
  export AWS_SECRET_ACCESS_KEY="aws-SENTINEL-3333"
  export DATABASE_URL="postgres://user:SENTINEL-4444@db/app"
  export OMES_HOST_ALIAS="ws-01"
  omes_run_stdout_only "$OMES_BIN" health resources --json
  [ "$status" -eq 0 ]
  [[ "$output" != *SENTINEL* ]]
  [[ "$output" != *OMES_API_TOKEN* ]]
  [[ "$output" != *DATABASE_URL* ]]
  OMES_TEST_JSON="$output" run python3 -c 'import json, os; assert json.loads(os.environ["OMES_TEST_JSON"])["host"]["alias"] == "ws-01"'
  [ "$status" -eq 0 ]
  # the same holds in human mode, merged stdout+stderr
  run "$OMES_BIN" health resources
  [[ "$output" != *SENTINEL* ]]
}

@test "health resources reports an unshaped alias as unavailable instead of echoing it" {
  export OMES_HOST_ALIAS='postgres://u:SENTINEL-p@h/db'
  omes_run_stdout_only "$OMES_BIN" health resources --json
  [ "$status" -eq 0 ]
  [[ "$output" != *SENTINEL* ]]
  OMES_TEST_JSON="$output" run python3 -c '
import json, os
d = json.loads(os.environ["OMES_TEST_JSON"])
assert d["host"]["alias"] == "unavailable" and d["host"]["alias_reason"] == "alias_invalid"
'
  [ "$status" -eq 0 ]
}

@test "health resources --previous computes a delta; without it the delta is unavailable" {
  omes_run_stdout_only "$OMES_BIN" health resources --json
  [ "$status" -eq 0 ]
  local first="$output"
  OMES_TEST_JSON="$first" run python3 -c '
import json, os
d = json.loads(os.environ["OMES_TEST_JSON"])
assert d["delta"] == {"state": "unavailable", "reason": "no_previous_snapshot"}, d["delta"]
'
  [ "$status" -eq 0 ]

  # an older snapshot (observed one minute earlier) enables the delta
  local prev="${OMES_TEST_TMPDIR}/previous.json"
  printf '%s' "$first" | python3 -c '
import datetime, json, sys
d = json.load(sys.stdin)
d["observed_at"] = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
if d["host"]["uptime_seconds"] != "unavailable":
    d["host"]["uptime_seconds"] = max(0, d["host"]["uptime_seconds"] - 60)
print(json.dumps(d))
' >"$prev"
  omes_run_stdout_only "$OMES_BIN" health resources --json --previous "$prev"
  [ "$status" -eq 0 ]
  _validate_snapshot
  OMES_TEST_JSON="$output" run python3 -c '
import json, os
d = json.loads(os.environ["OMES_TEST_JSON"])
assert d["delta"]["state"] in ("available", "partial"), d["delta"]
assert d["delta"]["interval_seconds"] >= 59
'
  [ "$status" -eq 0 ]
}

@test "health resources with an unreadable --previous degrades the delta, never fails the snapshot" {
  omes_run_stdout_only "$OMES_BIN" health resources --json --previous "${OMES_TEST_TMPDIR}/does-not-exist.json"
  [ "$status" -eq 0 ]
  OMES_TEST_JSON="$output" run python3 -c '
import json, os
d = json.loads(os.environ["OMES_TEST_JSON"])
assert d["delta"] == {"state": "unavailable", "reason": "previous_unreadable"}, d["delta"]
'
  [ "$status" -eq 0 ]
}

@test "health resources rejects unknown arguments with a usage error and writes nothing" {
  run "$OMES_BIN" health resources --bogus
  [ "$status" -eq 2 ]
  [[ "$output" == *"unknown argument"* ]]
  run "$OMES_BIN" health resources --previous
  [ "$status" -eq 2 ]
}
