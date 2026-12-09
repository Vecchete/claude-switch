#!/usr/bin/env bash
# Stands in for sudo: logs what it's asked in FAKE_SUDO_LOG and runs it as the same user. With FAKE_SUDO_REFUSE set it
# refuses, as on Debian for a user it doesn't know.
printf '%s\n' "$*" >> "$FAKE_SUDO_LOG"
if [ -n "${FAKE_SUDO_REFUSE:-}" ]; then
    printf '%s is not in the sudoers file.\n' "$(id -un)" >&2
    exit 1
fi
exec "$@"
