#!/usr/bin/env bash
# Stands in for apt-get: logs what it's asked in FAKE_APT_LOG, and installs a package by putting what claude-switch
# looks for in it where install.sh looks: its command in FAKE_APT_BIN, the one of the system in FAKE_APT_PATH or a
# stand-in, its file under CLAUDE_SWITCH_SYSTEM. With FAKE_APT_STALE set, install finds no package until update ran, as
# on a system that never read the lists of its packages.
printf '%s\n' "$*" >> "$FAKE_APT_LOG"
case " $* " in
    *" update "*)
        : > "$FAKE_APT_LOG.updated"
        exit 0
        ;;
    *" install "*) ;;
    *) exit 0 ;;
esac
if [ -n "${FAKE_APT_STALE:-}" ] && [ ! -e "$FAKE_APT_LOG.updated" ]; then
    printf 'E: Unable to locate package\n' >&2
    exit 100
fi
mkdir -p "$FAKE_APT_BIN"
for package in "$@"; do
    case $package in
        jq|python3) command=$package ;;
        util-linux) command=flock ;;
        strace|libnotify-bin)
            command=${package/libnotify-bin/notify-send}
            printf '#!/bin/sh\n' > "$FAKE_APT_BIN/$command"
            chmod +x "$FAKE_APT_BIN/$command"
            continue
            ;;
        ca-certificates) file=/etc/ssl/certs/ca-certificates.crt ;;
        bash-completion) file=/usr/share/bash-completion/bash_completion ;;
        *) continue ;;
    esac
    case $package in
        ca-certificates|bash-completion)
            mkdir -p "$CLAUDE_SWITCH_SYSTEM$(dirname "$file")"
            : > "$CLAUDE_SWITCH_SYSTEM$file"
            ;;
        *) ln -sf "$(PATH=$FAKE_APT_PATH command -v "$command")" "$FAKE_APT_BIN/$command" ;;
    esac
done
