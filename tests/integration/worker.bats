#!/usr/bin/env bats
# tests/integration/worker.bats - `omes worker` extension command (ADR-0027, issue #192).

bats_require_minimum_version 1.5.0

setup() {
  load '../test_helper.bash'
  omes_test_setup
  OMES_BIN="${OMES_TEST_ROOT}/bin/omes"
}

teardown() {
  omes_test_teardown
}

@test "omes worker without args prints usage" {
  run "$OMES_BIN" worker
  [ "$status" -eq 2 ]
  [[ "$output" == *"usage: omes worker <enroll|poll|heartbeat|status|rotate-key|revoke-key>"* ]]
}

@test "omes worker enroll --help prints enroll options" {
  run "$OMES_BIN" worker enroll --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"--challenge CHALLENGE"* ]]
  [[ "$output" == *"--endpoint ENDPOINT"* ]]
}

@test "omes worker poll --help prints poll options" {
  run "$OMES_BIN" worker poll --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"--once"* ]]
}

@test "omes worker status before enrollment fails with unenrolled error" {
  run "$OMES_BIN" worker status
  [ "$status" -ne 0 ]
  [[ "$output" == *"Host is not enrolled"* ]]
}

@test "omes worker heartbeat before enrollment fails with unenrolled error" {
  run "$OMES_BIN" worker heartbeat
  [ "$status" -ne 0 ]
  [[ "$output" == *"Host is not enrolled"* ]]
}

@test "omes worker rotate-key --help prints rotate-key options (issue #362)" {
  run "$OMES_BIN" worker rotate-key --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"--dry-run"* ]]
  [[ "$output" == *"--json"* ]]
}

@test "omes worker rotate-key --json before enrollment is one refusal object, exit 1 (issue #362)" {
  run --separate-stderr "$OMES_BIN" worker rotate-key --json
  [ "$status" -eq 1 ]
  [ "$(printf "%s" "$output" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["outcome"], d["error"]["code"], d["ok"])')" = "refused not_enrolled False" ]
}

@test "omes worker revoke-key --dry-run --json before enrollment is refused and changes nothing (issue #362)" {
  run --separate-stderr "$OMES_BIN" worker revoke-key --dry-run --json
  [ "$status" -eq 1 ]
  [[ "$output" == *"not_enrolled"* ]]
  [ ! -e "${OMES_STATE_DIR}/worker" ]
}

@test "omes worker revoke-key rejects an unknown reason as a usage error (issue #362)" {
  run "$OMES_BIN" worker revoke-key --reason because
  [ "$status" -eq 2 ]
}
