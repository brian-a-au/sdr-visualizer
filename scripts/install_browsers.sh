#!/usr/bin/env bash
# Install the Playwright browsers and their system packages for CI.
#
# A normal install takes under a minute. On rare runs the download stalls, and
# without a limit the job then waits for its own 20-minute timeout. This script
# stops each attempt after 150 seconds and tries once more before failing. In 99
# CI runs of December 2026, a normal install took 62 seconds at most.
#
# Playwright installs the system packages with apt-get as root. The timeout
# cannot stop that process, and it keeps the package lock, so a second attempt
# would always fail. The script stops it first. The downloaded packages stay in
# the cache. The second attempt also skips the first mirror, which is the one
# near the runner, because a slow mirror is the usual reason for a stall.
#
# BROWSERS names the browsers to install. The default is both of them.
#
# Usage: scripts/install_browsers.sh [uv run options...]
# e.g. scripts/install_browsers.sh --locked
set -euo pipefail

attempts=2
limit_seconds=150
read -r -a browsers <<< "${BROWSERS:-chromium webkit}"
mirror_list="${APT_MIRROR_LIST:-/etc/apt/apt-mirrors.txt}"

prepare_retry() {
  command -v apt-get > /dev/null || return 0
  sudo pkill -TERM -x 'apt-get|dpkg' || true
  for _ in $(seq 1 10); do
    pgrep -x 'apt-get|dpkg' > /dev/null || break
    sleep 1
  done
  sudo pkill -KILL -x 'apt-get|dpkg' || true
  # Finish a package that was stopped while it was being set up.
  sudo dpkg --configure -a || true
  if [[ -f "$mirror_list" ]] && grep -qv 'priority:1$' "$mirror_list"; then
    sudo sed -i.bak '/priority:1$/d' "$mirror_list"
  fi
}

for attempt in $(seq 1 "$attempts"); do
  status=0
  timeout --kill-after=30 "$limit_seconds" \
    uv run "$@" playwright install --with-deps "${browsers[@]}" || status=$?
  if [[ "$status" -eq 0 ]]; then
    exit 0
  fi
  if [[ "$status" -eq 124 ]]; then
    reason="timed out after ${limit_seconds}s"
  else
    reason="failed with exit status $status"
  fi
  echo "::warning::Browser install attempt $attempt of $attempts $reason"
  if [[ "$attempt" -lt "$attempts" ]]; then
    prepare_retry
    sleep 15
  fi
done

echo "::error::Browser install did not finish after $attempts attempts"
exit 1
