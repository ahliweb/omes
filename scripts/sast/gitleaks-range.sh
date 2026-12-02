#!/usr/bin/env bash
# shellcheck shell=bash
#
# scripts/sast/gitleaks-range.sh - secret scan of a commit range with a pinned
# gitleaks binary (issue #411).
#
# The gitleaks release tarball is pinned by version and SHA256. It is downloaded
# to a file, verified, and only then extracted and run (never piped to a shell).
# The repository's own .gitleaks.toml is used, and findings are redacted.
#
# Range (what is scanned):
#   pull_request  <base sha>..<head sha>
#   push          <before sha>..<after sha>; the single tip commit when there is
#                 no usable "before" (first push, new branch)
#   otherwise     origin/main..HEAD when origin/main exists, else the tip commit
#
# Inputs come from the environment so event values are never interpolated into
# shell code: SAST_EVENT, SAST_PR_BASE, SAST_PR_HEAD, SAST_BEFORE, SAST_AFTER.
#
# Usage: scripts/sast/gitleaks-range.sh
# Exit: 0 clean, 1 leaks found, 2 tool error (fails closed).
set -Eeuo pipefail

GITLEAKS_VERSION="8.30.1"
# SHA256 of the release tarballs (digests published by the GitHub release).
GITLEAKS_SHA256_X64="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
GITLEAKS_SHA256_ARM64="e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080"

TMP_DIR=""

err() { printf 'gitleaks-range: %s\n' "$*" >&2; }

is_zero_sha() { [[ "$1" =~ ^0+$ ]]; }
is_sha() { [[ "$1" =~ ^[0-9a-f]{40}$ ]]; }

# compute_range - print the argument for gitleaks --log-opts.
compute_range() {
  local event="${SAST_EVENT:-}"
  case "$event" in
    pull_request)
      if is_sha "${SAST_PR_BASE:-}" && is_sha "${SAST_PR_HEAD:-}"; then
        printf '%s..%s' "$SAST_PR_BASE" "$SAST_PR_HEAD"
        return 0
      fi
      err "pull_request event without valid base/head SHAs"
      return 2
      ;;
    push)
      if is_sha "${SAST_AFTER:-}"; then
        if is_sha "${SAST_BEFORE:-}" && ! is_zero_sha "${SAST_BEFORE}"; then
          printf '%s..%s' "$SAST_BEFORE" "$SAST_AFTER"
        else
          printf -- '-1 %s' "$SAST_AFTER"
        fi
        return 0
      fi
      err "push event without a valid after SHA"
      return 2
      ;;
    "")
      if git rev-parse --verify --quiet origin/main >/dev/null; then
        printf 'origin/main..HEAD'
      else
        printf -- '-1 HEAD'
      fi
      return 0
      ;;
    *)
      # workflow_dispatch and anything else: the tip commit only.
      printf -- '-1 HEAD'
      return 0
      ;;
  esac
}

pinned_asset() {
  case "$(uname -m)" in
    x86_64 | amd64) printf '%s %s' "gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" "$GITLEAKS_SHA256_X64" ;;
    aarch64 | arm64) printf '%s %s' "gitleaks_${GITLEAKS_VERSION}_linux_arm64.tar.gz" "$GITLEAKS_SHA256_ARM64" ;;
    *)
      err "no pinned gitleaks binary for $(uname -m) (linux x86_64 and aarch64 only)"
      return 2
      ;;
  esac
}

# fetch_gitleaks DIR - leave a verified gitleaks binary at DIR/gitleaks.
fetch_gitleaks() {
  local dir="$1" asset sha tarball cache pair
  pair="$(pinned_asset)" || return 2
  read -r asset sha <<<"$pair"
  cache="${XDG_CACHE_HOME:-$HOME/.cache}/omes/gitleaks/${GITLEAKS_VERSION}"
  mkdir -p "$cache"
  tarball="${cache}/${asset}"
  if [[ ! -f "$tarball" ]] || ! printf '%s  %s\n' "$sha" "$tarball" | sha256sum -c --status -; then
    rm -f "${tarball}.part"
    curl -fsSL --retry 3 -o "${tarball}.part" \
      "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${asset}" || {
      err "download of ${asset} failed"
      return 2
    }
    if ! printf '%s  %s\n' "$sha" "${tarball}.part" | sha256sum -c --status -; then
      rm -f "${tarball}.part"
      err "checksum mismatch for ${asset}; binary rejected"
      return 2
    fi
    mv -f "${tarball}.part" "$tarball"
  fi
  tar -xzf "$tarball" -C "$dir" gitleaks || {
    err "could not extract gitleaks from ${asset}"
    return 2
  }
}

main() {
  local root range rc=0
  root="$(git rev-parse --show-toplevel)"
  cd "$root"
  range="$(compute_range)" || return 2
  TMP_DIR="$(mktemp -d)"
  trap 'rm -rf "$TMP_DIR"' EXIT
  fetch_gitleaks "$TMP_DIR" || return 2
  printf 'gitleaks %s, range: %s\n' "$GITLEAKS_VERSION" "$range"
  # --redact keeps secret values out of the log; --exit-code=1 is gitleaks' own
  # "leaks found" status, so any other status is a tool error.
  "$TMP_DIR/gitleaks" git --no-banner --redact --verbose --exit-code=1 \
    --config "${root}/.gitleaks.toml" --log-opts="$range" . || rc=$?
  case "$rc" in
    0) return 0 ;;
    1) return 1 ;;
    *)
      err "gitleaks exited ${rc}"
      return 2
      ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
