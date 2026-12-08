#!/usr/bin/env bash
# Stands in for systemctl: logs what the installer asks of it. With FAKE_SYSTEMCTL_FAIL set it fails as where no systemd
# runs for the user, in a dev container for instance.
printf '%s\n' "$*" >> "$FAKE_SYSTEMCTL_LOG"
[ -z "${FAKE_SYSTEMCTL_FAIL:-}" ] || exit 1
