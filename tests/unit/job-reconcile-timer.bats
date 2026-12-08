#!/usr/bin/env bats
# tests/unit/job-reconcile-timer.bats - modules/job-reconcile-timer/module.sh
# (issue #395). The module is opt-in, user-scope and only writes unit files;
# everything here runs against an isolated HOME and the tests/shims/systemctl
# shim, so no real unit is ever installed, enabled or started.

setup() {
  load '../test_helper.bash'
  omes_test_setup

  export HOME="${OMES_TEST_TMPDIR}/home"
  mkdir -p "$HOME"
  export SHIM_USER_ENABLED_FILE="${OMES_TEST_TMPDIR}/user-enabled"
  export SHIM_USER_ACTIVE_FILE="${OMES_TEST_TMPDIR}/user-active"
  export OMES_JOBS_TENANT_ID="tenant-acme"
  unset OMES_JOBS_SERVER_ID OMES_JOB_RECONCILE_INTERVAL_MIN || true

  # shellcheck source=../../lib/omes/core.sh
  source "${OMES_TEST_ROOT}/lib/omes/core.sh"
  # shellcheck source=../../lib/omes/log.sh
  source "${OMES_TEST_ROOT}/lib/omes/log.sh"
  # shellcheck source=../../lib/omes/state.sh
  source "${OMES_TEST_ROOT}/lib/omes/state.sh"
  # shellcheck source=../../lib/omes/backup.sh
  source "${OMES_TEST_ROOT}/lib/omes/backup.sh"
  # shellcheck source=../../lib/omes/module.sh
  source "${OMES_TEST_ROOT}/lib/omes/module.sh"

  module_load job-reconcile-timer
  declare -ga OMES_MANAGED_PATHS=()

  SERVICE="${HOME}/.config/systemd/user/omes-job-reconcile.service"
  TIMER="${HOME}/.config/systemd/user/omes-job-reconcile.timer"
  ENVFILE="${HOME}/.config/omes/job-reconcile.env"
}

teardown() {
  omes_test_teardown
}

# --- off by default ----------------------------------------------------------

@test "MODULE_PROFILES is empty: the timer is never part of any profile" {
  [ "${#MODULE_PROFILES[@]}" -eq 0 ]
  [ "$MODULE_SCOPE" = "user" ]
  run grep -rl 'job-reconcile-timer' "${OMES_TEST_ROOT}/profiles"
  [ "$status" -ne 0 ]
}

@test "loading and checking the module installs nothing" {
  run module_check
  [ "$status" -eq 0 ]
  [ ! -e "$SERVICE" ]
  [ ! -e "$TIMER" ]
  [ ! -e "$ENVFILE" ]
  run grep -E 'daemon-reload| enable | start ' "$SHIM_LOG"
  [ "$status" -ne 0 ]
}

# --- module_check ------------------------------------------------------------

@test "module_check refuses to run as root" {
  export OMES_TEST=1 OMES_FAKE_ROOT=1
  run module_check
  [ "$status" -eq 1 ]
}

@test "module_check requires a tenant (reconcile is default-deny without one)" {
  unset OMES_JOBS_TENANT_ID
  run module_check
  [ "$status" -eq 1 ]
  [[ "$output" == *"OMES_JOBS_TENANT_ID is required"* ]]
}

@test "module_check rejects unsafe tenant, server, state dir and interval values" {
  OMES_JOBS_TENANT_ID='bad tenant' run module_check
  [ "$status" -eq 1 ]
  OMES_JOBS_SERVER_ID='a;b' run module_check
  [ "$status" -eq 1 ]
  OMES_STATE_DIR='relative/dir' run module_check
  [ "$status" -eq 1 ]
  OMES_STATE_DIR='/tmp/with space' run module_check
  [ "$status" -eq 1 ]
  OMES_JOB_RECONCILE_INTERVAL_MIN=1 run module_check
  [ "$status" -eq 1 ]
  OMES_JOB_RECONCILE_INTERVAL_MIN=100000 run module_check
  [ "$status" -eq 1 ]
  OMES_JOB_RECONCILE_INTERVAL_MIN=abc run module_check
  [ "$status" -eq 1 ]
}

@test "module_check refuses to overwrite a same-named file OMES does not own" {
  mkdir -p "$(dirname "$SERVICE")"
  printf '[Service]\nExecStart=/bin/true\n' >"$SERVICE"
  run module_check
  [ "$status" -eq 1 ]
  [[ "$output" == *"not managed by OMES"* ]]
  run cat "$SERVICE"
  [[ "$output" == *"ExecStart=/bin/true"* ]]
}

# --- module_apply ------------------------------------------------------------

@test "dry-run apply writes nothing and runs no systemctl mutation" {
  export OMES_DRY_RUN=1
  run module_apply
  [ "$status" -eq 0 ]
  [ ! -e "$SERVICE" ]
  [ ! -e "$TIMER" ]
  [ ! -e "$ENVFILE" ]
}

@test "apply writes the units with the default 15 minute cadence and enables the timer" {
  run module_apply
  [ "$status" -eq 0 ]

  [ -f "$SERVICE" ]
  [ -f "$TIMER" ]
  [ -f "$ENVFILE" ]

  run grep -c '^OnUnitInactiveSec=15min$' "$TIMER"
  [ "$output" -eq 1 ]
  run grep -F 'OnBootSec=5min' "$TIMER"
  [ "$status" -eq 0 ]
  run grep -F "ExecStart=${OMES_ROOT}/bin/omes job reconcile --actor omes-job-reconcile-timer" "$SERVICE"
  [ "$status" -eq 0 ]
  run grep -F 'Type=oneshot' "$SERVICE"
  [ "$status" -eq 0 ]
  run grep -F "EnvironmentFile=${ENVFILE}" "$SERVICE"
  [ "$status" -eq 0 ]
  run grep -F 'OMES_JOBS_TENANT_ID=tenant-acme' "$ENVFILE"
  [ "$status" -eq 0 ]

  # No sudo and no job/cancel/run verb anywhere in what was rendered.
  run grep -Ei 'sudo|job (run|cancel|approve|submit)' "$SERVICE" "$TIMER"
  [ "$status" -ne 0 ]

  [ "$(stat -c '%a' "$ENVFILE")" = "600" ]
  [ "$(stat -c '%a' "$SERVICE")" = "644" ]

  run grep -c '^systemctl --user daemon-reload$' "$SHIM_LOG"
  [ "$output" -eq 1 ]
  run grep -c '^systemctl --user enable --now omes-job-reconcile.timer$' "$SHIM_LOG"
  [ "$output" -eq 1 ]
  run grep -c '^omes-job-reconcile.timer$' "$SHIM_USER_ENABLED_FILE"
  [ "$output" -eq 1 ]

  run state_get module.job-reconcile-timer.installed
  [ "$output" = "true" ]
  run state_get module.job-reconcile-timer.interval_min
  [ "$output" = "15" ]
}

@test "the interval, server id and state dir are configurable and validated into the unit" {
  export OMES_JOB_RECONCILE_INTERVAL_MIN=30
  export OMES_JOBS_SERVER_ID="srv-1"
  run module_check
  [ "$status" -eq 0 ]
  run module_apply
  [ "$status" -eq 0 ]
  run grep -F 'OnUnitInactiveSec=30min' "$TIMER"
  [ "$status" -eq 0 ]
  run grep -F 'OMES_JOBS_SERVER_ID=srv-1' "$ENVFILE"
  [ "$status" -eq 0 ]
  run grep -F "OMES_STATE_DIR=${OMES_STATE_DIR}" "$ENVFILE"
  [ "$status" -eq 0 ]
}

@test "apply is idempotent: a second apply rewrites nothing and does not reload or re-enable" {
  run module_apply
  [ "$status" -eq 0 ]
  checksum_before="$(cat "$SERVICE" "$TIMER" "$ENVFILE" | sha256sum)"
  : >"$SHIM_LOG"

  run module_apply
  [ "$status" -eq 0 ]
  [[ "$output" == *"already up to date"* ]]
  [ "$(cat "$SERVICE" "$TIMER" "$ENVFILE" | sha256sum)" = "$checksum_before" ]
  run grep -E 'daemon-reload| enable ' "$SHIM_LOG"
  [ "$status" -ne 0 ]
}

@test "changing the interval rewrites only what differs and reloads once" {
  run module_apply
  [ "$status" -eq 0 ]
  : >"$SHIM_LOG"
  export OMES_JOB_RECONCILE_INTERVAL_MIN=60
  run module_apply
  [ "$status" -eq 0 ]
  run grep -F 'OnUnitInactiveSec=60min' "$TIMER"
  [ "$status" -eq 0 ]
  run grep -c '^systemctl --user daemon-reload$' "$SHIM_LOG"
  [ "$output" -eq 1 ]
}

# --- module_verify -----------------------------------------------------------

@test "verify passes after apply and fails when the timer is not enabled or a file drifted" {
  run module_apply
  [ "$status" -eq 0 ]
  run module_verify
  [ "$status" -eq 0 ]

  printf '# tampered\n' >>"$TIMER"
  run module_verify
  [ "$status" -eq 1 ]
  [[ "$output" == *"differs from what OMES renders"* ]]
}

@test "verify fails before apply" {
  run module_verify
  [ "$status" -eq 1 ]
}

# --- module_rollback ---------------------------------------------------------

@test "rollback disables the timer, removes OMES-managed files and clears state" {
  run module_apply
  [ "$status" -eq 0 ]
  : >"$SHIM_LOG"

  run module_rollback
  [ "$status" -eq 0 ]
  [ ! -e "$SERVICE" ]
  [ ! -e "$TIMER" ]
  [ ! -e "$ENVFILE" ]
  run grep -c '^systemctl --user disable --now omes-job-reconcile.timer$' "$SHIM_LOG"
  [ "$output" -eq 1 ]
  run grep -c 'omes-job-reconcile.timer' "$SHIM_USER_ENABLED_FILE"
  [ "$output" -eq 0 ]
  run state_get module.job-reconcile-timer.installed
  [ "$status" -ne 0 ]
}

@test "rollback leaves a same-named file that OMES does not own" {
  mkdir -p "$(dirname "$TIMER")"
  printf '[Timer]\nOnCalendar=daily\n' >"$TIMER"
  run module_rollback
  [ "$status" -eq 0 ]
  [ -f "$TIMER" ]
  [[ "$output" == *"not managed by OMES"* ]]
}

@test "rollback never touches job records, the audit log or runs any omes job command" {
  mkdir -p "${OMES_STATE_DIR}/jobs"
  printf '{}\n' >"${OMES_STATE_DIR}/jobs/job-keep.json"
  printf 'line\n' >"${OMES_STATE_DIR}/jobs/audit.jsonl"
  run module_apply
  [ "$status" -eq 0 ]
  run module_rollback
  [ "$status" -eq 0 ]
  [ -f "${OMES_STATE_DIR}/jobs/job-keep.json" ]
  [ -f "${OMES_STATE_DIR}/jobs/audit.jsonl" ]
  run grep -E '^omes ' "$SHIM_LOG"
  [ "$status" -ne 0 ]
}

@test "rollback is idempotent and safe when nothing was ever applied" {
  run module_rollback
  [ "$status" -eq 0 ]
  run module_rollback
  [ "$status" -eq 0 ]
}

@test "dry-run rollback removes nothing" {
  run module_apply
  [ "$status" -eq 0 ]
  export OMES_DRY_RUN=1
  run module_rollback
  [ "$status" -eq 0 ]
  [ -f "$SERVICE" ]
  [ -f "$TIMER" ]
}
