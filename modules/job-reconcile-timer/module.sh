#!/usr/bin/env bash
# shellcheck shell=bash
# modules/job-reconcile-timer/module.sh - opt-in systemd --user timer that
# runs `omes job reconcile` periodically (issue #395, follow-up to #271).
#
# OFF by default: MODULE_PROFILES is intentionally empty (the same opt-in-only
# pattern as modules/hermes-backup and modules/hermes-gateway-system), so no
# profile installs it. An operator opts in with
#   OMES_JOBS_TENANT_ID=<tenant> omes install --module job-reconcile-timer
# and opts out with `omes uninstall --module job-reconcile-timer` (see
# docs/jobs.md section 7.3).
#
# What it manages (all under the invoking user's home, never root, never sudo):
#   ~/.config/systemd/user/omes-job-reconcile.service   (Type=oneshot)
#   ~/.config/systemd/user/omes-job-reconcile.timer
#   ~/.config/omes/job-reconcile.env                    (tenant/server/state dir)
# Every file carries a marker line; rollback removes only files that still
# carry it, and apply refuses to overwrite a same-named file that does not.
#
# The timer only runs `omes job reconcile`, which proves an orphan from the
# recorded executor identity and reports only what read-back proves (docs/
# jobs.md section 7.1). It never cancels, signals or runs a job. It does not
# enable lingering: without it a user timer only fires while the user has a
# session (documented; `loginctl enable-linger` stays an operator decision).

# shellcheck disable=SC2034
MODULE_NAME="job-reconcile-timer"
# shellcheck disable=SC2034
MODULE_DESCRIPTION="Opt-in systemd --user timer that runs 'omes job reconcile' (off by default; see docs/jobs.md)"
# shellcheck disable=SC2034
MODULE_SCOPE="user"
# shellcheck disable=SC2034
MODULE_REQUIRES=()
# Deliberately empty: never part of any profile (opt-in only).
# shellcheck disable=SC2034
MODULE_PROFILES=()

JRT_SERVICE_UNIT="omes-job-reconcile.service"
JRT_TIMER_UNIT="omes-job-reconcile.timer"
JRT_DEFAULT_INTERVAL_MIN=15
JRT_MIN_INTERVAL_MIN=5
JRT_MAX_INTERVAL_MIN=1440
JRT_MARKER="# Managed by OMES (module job-reconcile-timer, issue #395). Remove with the module rollback; see docs/jobs.md."

# ---------------------------------------------------------------------------
# Paths and rendering (pure)
# ---------------------------------------------------------------------------

_jrt_unit_dir() {
  printf '%s/.config/systemd/user\n' "${HOME}"
}

_jrt_service_file() {
  printf '%s/%s\n' "$(_jrt_unit_dir)" "$JRT_SERVICE_UNIT"
}

_jrt_timer_file() {
  printf '%s/%s\n' "$(_jrt_unit_dir)" "$JRT_TIMER_UNIT"
}

_jrt_env_file() {
  printf '%s/.config/omes/job-reconcile.env\n' "${HOME}"
}

_jrt_interval_min() {
  printf '%s\n' "${OMES_JOB_RECONCILE_INTERVAL_MIN:-$JRT_DEFAULT_INTERVAL_MIN}"
}

_jrt_env_content() {
  printf '%s\n' "$JRT_MARKER"
  printf 'OMES_JOBS_TENANT_ID=%s\n' "${OMES_JOBS_TENANT_ID}"
  if [[ -n "${OMES_JOBS_SERVER_ID:-}" ]]; then
    printf 'OMES_JOBS_SERVER_ID=%s\n' "${OMES_JOBS_SERVER_ID}"
  fi
  if [[ -n "${OMES_STATE_DIR:-}" ]]; then
    printf 'OMES_STATE_DIR=%s\n' "${OMES_STATE_DIR}"
  fi
}

_jrt_service_content() {
  printf '%s\n' "$JRT_MARKER"
  printf '[Unit]\n'
  printf 'Description=OMES: reconcile orphaned running host jobs (issue #395)\n'
  printf 'Documentation=https://github.com/ahliweb/omes/blob/main/docs/jobs.md\n'
  printf '\n[Service]\n'
  printf 'Type=oneshot\n'
  printf 'EnvironmentFile=%s\n' "$(_jrt_env_file)"
  printf 'ExecStart=%s/bin/omes job reconcile --actor omes-job-reconcile-timer\n' "${OMES_ROOT}"
  printf 'NoNewPrivileges=yes\n'
  printf 'PrivateTmp=yes\n'
  printf 'Nice=10\n'
  printf 'TimeoutStartSec=15min\n'
}

_jrt_timer_content() {
  printf '%s\n' "$JRT_MARKER"
  printf '[Unit]\n'
  printf 'Description=OMES: periodically reconcile orphaned running host jobs (issue #395, opt-in)\n'
  printf 'Documentation=https://github.com/ahliweb/omes/blob/main/docs/jobs.md\n'
  printf '\n[Timer]\n'
  printf 'Unit=%s\n' "$JRT_SERVICE_UNIT"
  printf 'OnBootSec=5min\n'
  printf 'OnUnitInactiveSec=%smin\n' "$(_jrt_interval_min)"
  printf 'AccuracySec=1min\n'
  printf 'RandomizedDelaySec=30s\n'
  printf '\n[Install]\n'
  printf 'WantedBy=timers.target\n'
}

# _jrt_file_matches <path> <renderer-function>
# True (0) when <path> exists and equals the rendered content.
_jrt_file_matches() {
  local path="$1" renderer="$2"
  [[ -f "$path" ]] || return 1
  [[ "$(cat "$path")" == "$("$renderer")" ]]
}

# _jrt_is_ours <path>
# True (0) when <path> exists and carries the OMES marker on its first line.
_jrt_is_ours() {
  local path="$1"
  [[ -f "$path" ]] || return 1
  [[ "$(head -n 1 "$path")" == "$JRT_MARKER" ]]
}

# _jrt_write <path> <mode> <renderer-function>
# Writes the rendered content through a temp file in the same directory, so
# a reader never sees a half-written unit. Registers the path for the
# runner's backup first (omes_manage_path).
_jrt_write() {
  local path="$1" mode="$2" renderer="$3" tmp
  omes_manage_path "$path"
  mkdir -p "$(dirname "$path")"
  tmp="$(mktemp "$(dirname "$path")/.omes-jrt.XXXXXX")"
  "$renderer" >"$tmp"
  chmod "$mode" "$tmp"
  mv -f "$tmp" "$path"
}

# ---------------------------------------------------------------------------
# Module contract
# ---------------------------------------------------------------------------

# module_check is read-only: it validates inputs and refuses to clobber a
# same-named file that OMES does not own.
module_check() {
  if omes_is_root; then
    log_error "job-reconcile-timer: must not run as root - this module manages a per-user systemd --user timer; re-run as the target user without sudo"
    return 1
  fi
  if ! command -v systemctl >/dev/null 2>&1; then
    log_error "job-reconcile-timer: systemctl not found (required to manage the --user timer)"
    return 1
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    log_error "job-reconcile-timer: python3 not found (required by 'omes job')"
    return 1
  fi
  if [[ ! -x "${OMES_ROOT}/bin/omes" ]]; then
    log_error "job-reconcile-timer: ${OMES_ROOT}/bin/omes is not executable"
    return 1
  fi
  if [[ ! "${OMES_ROOT}" =~ ^/[A-Za-z0-9_./+-]*$ ]]; then
    log_error "job-reconcile-timer: OMES_ROOT contains characters that are unsafe in a systemd unit; install OMES under a plain path"
    return 1
  fi
  # Tenant scope is default-deny in 'omes job reconcile' (issue #318): a timer
  # without a tenant would refuse on every run, so refuse to install it.
  if [[ -z "${OMES_JOBS_TENANT_ID:-}" ]]; then
    log_error "job-reconcile-timer: OMES_JOBS_TENANT_ID is required (reconcile is tenant-scoped, default-deny); re-run as: OMES_JOBS_TENANT_ID=<tenant> omes install --module job-reconcile-timer"
    return 1
  fi
  if [[ ! "${OMES_JOBS_TENANT_ID}" =~ ^[A-Za-z0-9_.:-]{1,128}$ ]]; then
    log_error "job-reconcile-timer: OMES_JOBS_TENANT_ID has characters outside [A-Za-z0-9_.:-] or is too long"
    return 1
  fi
  if [[ -n "${OMES_JOBS_SERVER_ID:-}" ]] && [[ ! "${OMES_JOBS_SERVER_ID}" =~ ^[A-Za-z0-9_.:-]{1,128}$ ]]; then
    log_error "job-reconcile-timer: OMES_JOBS_SERVER_ID has characters outside [A-Za-z0-9_.:-] or is too long"
    return 1
  fi
  if [[ -n "${OMES_STATE_DIR:-}" ]] && [[ ! "${OMES_STATE_DIR}" =~ ^/[A-Za-z0-9_./+-]*$ ]]; then
    log_error "job-reconcile-timer: OMES_STATE_DIR must be an absolute path of plain characters to be written into the unit environment"
    return 1
  fi
  local interval
  interval="$(_jrt_interval_min)"
  if [[ ! "$interval" =~ ^[0-9]{1,4}$ ]] || ((10#$interval < JRT_MIN_INTERVAL_MIN || 10#$interval > JRT_MAX_INTERVAL_MIN)); then
    log_error "job-reconcile-timer: OMES_JOB_RECONCILE_INTERVAL_MIN must be an integer between ${JRT_MIN_INTERVAL_MIN} and ${JRT_MAX_INTERVAL_MIN} (got '${interval}')"
    return 1
  fi
  local f
  for f in "$(_jrt_service_file)" "$(_jrt_timer_file)" "$(_jrt_env_file)"; do
    if [[ -e "$f" ]] && ! _jrt_is_ours "$f"; then
      log_error "job-reconcile-timer: ${f} exists and is not managed by OMES; refusing to overwrite it"
      return 1
    fi
  done
  if ! systemctl --user is-enabled "$JRT_TIMER_UNIT" >/dev/null 2>&1; then
    log_info "job-reconcile-timer: ${JRT_TIMER_UNIT} is not enabled yet (this run will enable it)"
  fi
  log_info "job-reconcile-timer: note: a user timer only fires while a session exists; on a headless host an operator may run 'loginctl enable-linger \$USER' (this module never does)"
  return 0
}

module_apply() {
  if omes_dry_run; then
    log_info "[dry-run] would write $(_jrt_service_file), $(_jrt_timer_file) and $(_jrt_env_file) (interval $(_jrt_interval_min) min)"
    log_info "[dry-run] would run: systemctl --user daemon-reload && systemctl --user enable --now ${JRT_TIMER_UNIT}"
    return 0
  fi

  local changed=0
  if ! _jrt_file_matches "$(_jrt_env_file)" _jrt_env_content; then
    _jrt_write "$(_jrt_env_file)" 600 _jrt_env_content
    changed=1
  fi
  if ! _jrt_file_matches "$(_jrt_service_file)" _jrt_service_content; then
    _jrt_write "$(_jrt_service_file)" 644 _jrt_service_content
    changed=1
  fi
  if ! _jrt_file_matches "$(_jrt_timer_file)" _jrt_timer_content; then
    _jrt_write "$(_jrt_timer_file)" 644 _jrt_timer_content
    changed=1
  fi

  if [[ "$changed" -eq 1 ]]; then
    log_info "job-reconcile-timer: wrote unit files"
    if ! omes_run systemctl --user daemon-reload; then
      log_error "job-reconcile-timer: systemctl --user daemon-reload failed"
      return 1
    fi
  else
    log_info "job-reconcile-timer: unit files already up to date"
  fi

  if ! systemctl --user is-enabled "$JRT_TIMER_UNIT" >/dev/null 2>&1 \
    || ! systemctl --user is-active "$JRT_TIMER_UNIT" >/dev/null 2>&1; then
    if ! omes_run systemctl --user enable --now "$JRT_TIMER_UNIT"; then
      log_error "job-reconcile-timer: failed to enable/start ${JRT_TIMER_UNIT}"
      return 1
    fi
  fi

  state_set "module.job-reconcile-timer.installed" "true"
  state_set "module.job-reconcile-timer.interval_min" "$(_jrt_interval_min)"
  return 0
}

module_verify() {
  if omes_dry_run; then
    log_info "[dry-run] would verify: unit files match, ${JRT_TIMER_UNIT} enabled and active"
    return 0
  fi
  local rc=0
  _jrt_file_matches "$(_jrt_env_file)" _jrt_env_content || {
    log_error "job-reconcile-timer: $(_jrt_env_file) is missing or differs from what OMES renders"
    rc=1
  }
  _jrt_file_matches "$(_jrt_service_file)" _jrt_service_content || {
    log_error "job-reconcile-timer: $(_jrt_service_file) is missing or differs from what OMES renders"
    rc=1
  }
  _jrt_file_matches "$(_jrt_timer_file)" _jrt_timer_content || {
    log_error "job-reconcile-timer: $(_jrt_timer_file) is missing or differs from what OMES renders"
    rc=1
  }
  if ! systemctl --user is-enabled "$JRT_TIMER_UNIT" >/dev/null 2>&1; then
    log_error "job-reconcile-timer: ${JRT_TIMER_UNIT} is not enabled"
    rc=1
  fi
  if ! systemctl --user is-active "$JRT_TIMER_UNIT" >/dev/null 2>&1; then
    log_error "job-reconcile-timer: ${JRT_TIMER_UNIT} is not active"
    rc=1
  fi
  return "$rc"
}

# module_rollback disables the timer and removes ONLY the files this module
# wrote (marker still present). It never touches the job store, job records
# or the audit log, and does not signal anything: a reconcile run already in
# progress finishes on its own.
module_rollback() {
  log_warn "job-reconcile-timer: rollback disables ${JRT_TIMER_UNIT} and removes OMES's unit files; job records and the audit log are untouched"

  if omes_dry_run; then
    log_info "[dry-run] would disable --now ${JRT_TIMER_UNIT}, remove $(_jrt_timer_file), $(_jrt_service_file), $(_jrt_env_file) (only if OMES-managed), daemon-reload"
    return 0
  fi

  systemctl --user disable --now "$JRT_TIMER_UNIT" >/dev/null 2>&1 || true

  local f
  for f in "$(_jrt_timer_file)" "$(_jrt_service_file)" "$(_jrt_env_file)"; do
    if [[ ! -e "$f" ]]; then
      continue
    fi
    if _jrt_is_ours "$f"; then
      rm -f "$f"
      log_info "job-reconcile-timer: removed ${f}"
    else
      log_warn "job-reconcile-timer: left ${f} in place (not managed by OMES)"
    fi
  done
  systemctl --user daemon-reload >/dev/null 2>&1 || true

  state_unset "module.job-reconcile-timer.installed"
  state_unset "module.job-reconcile-timer.interval_min"
  return 0
}
