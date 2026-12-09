#!/usr/bin/env bash
# Stands in for jq: fails, as jq does on a file it can't read, when an argument holds FAKE_JQ_FAIL, and runs the jq
# FAKE_JQ_REAL names otherwise, never itself.
[ -n "${FAKE_JQ_REAL:-}" ] && [ "$(readlink -f "$FAKE_JQ_REAL")" != "$(readlink -f "$0")" ] || exit 3
for argument; do
    [[ $argument != *"$FAKE_JQ_FAIL"* ]] || exit 2
done
exec "$FAKE_JQ_REAL" "$@"
