#!/usr/bin/env bash
# Installs claude-switch from this checkout into the places it runs from, and the packages it needs that aren't
# there, with apt-get on Debian and Ubuntu, Ubuntu on WSL among them. Run it again after any change here: it copies
# what differs and leaves the rest alone.
#
#   ./install.sh                  install
#   ./install.sh --no-packages    install without apt-get or sudo: when a package it needs is missing, say which and
#                                 change nothing, for a program that installs the packages its own way first
#   ./install.sh --check          say what differs from this checkout and what's missing, change nothing, fail when
#                                 something does
#   ./install.sh --remove         take claude-switch out again: what the install put in place, and the hooks, the
#                                 keys and the skill it wrote in ~/.claude. Claude Code stays on the account it's on
#   sudo ./install.sh --root      install the claude-switch-remote service, which brings Remote Control back in
#                                 the sessions outside tmux after a switch and answers Claude Code's question about
#                                 the account there, and runs as root to do it
#   sudo ./install.sh --remove-root
#                                 take that service out again
#   ./install.sh --check-root     say whether that service is installed as this checkout has it and runs, with strace
#                                 where apt-get can add it, change nothing: exit 0 when it is, 1 when --root is due,
#                                 3 where no systemd runs, so it can't
#
# The accounts, the saved sessions and every login stay in ~/.claude-accounts, never in this checkout.
set -euo pipefail
umask 022

ROOT=$(dirname "$(readlink -f "$0")")
BIN=$HOME/.local/bin
SHARE=$HOME/.local/share/claude-switch
UNITS=$HOME/.config/systemd/user
STORE=$HOME/.claude-accounts
# Where bash-completion looks for the completion of a command at its first Tab.
COMPLETIONS=${BASH_COMPLETION_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion}/completions
HOST_NAME=com.lucasvecchete.claude_switch
# The browsers that get the manifest of the native host, the ones installed here.
BROWSERS=(google-chrome-beta google-chrome)
# The claude-switch-remote service, root's. CLAUDE_SWITCH_SYSTEM puts it under a scratch folder, for the tests.
SYSTEM=${CLAUDE_SWITCH_SYSTEM:-}
SYSTEM_UNITS=$SYSTEM/etc/systemd/system
ROOT_SOURCES=("$ROOT/share/remote-keys.py" "$ROOT/systemd/system/claude-switch-remote.socket"
    "$ROOT/systemd/system/claude-switch-remote@.service")
ROOT_TARGETS=("$SYSTEM/usr/local/libexec/claude-switch/remote-keys.py" "$SYSTEM_UNITS/claude-switch-remote.socket"
    "$SYSTEM_UNITS/claude-switch-remote@.service")
ROOT_MODES=(755 644 644)
# What claude-switch runs, each as COMMAND:PACKAGE or /FILE:PACKAGE, with the package of Debian and Ubuntu: first what it
# can't do without, the certificates its requests to the Anthropic API check among them, then what it does more with,
# the notifications and Tab completion, and what the service of root reads a session with. A FILE is looked for under
# CLAUDE_SWITCH_SYSTEM too.
NEEDED=(jq:jq flock:util-linux python3:python3 /etc/ssl/certs/ca-certificates.crt:ca-certificates)
WANTED=(notify-send:libnotify-bin /usr/share/bash-completion/bash_completion:bash-completion)
ROOT_NEEDED=(strace:strace)

CHECK="" REMOVE="" ROOT_STEP="" NO_PACKAGES=""
for argument in "$@"; do
    case $argument in
        --check) [ -z "$CHECK$REMOVE$ROOT_STEP" ] && CHECK=yes ;;
        --remove) [ -z "$CHECK$REMOVE$ROOT_STEP" ] && REMOVE=yes ;;
        --root|--remove-root|--check-root) [ -z "$CHECK$REMOVE$ROOT_STEP" ] && ROOT_STEP=$argument ;;
        --no-packages) NO_PACKAGES=yes ;;
        *) false ;;
    esac || {
        printf 'Usage: %s [--no-packages] [--check | --remove | --root | --remove-root | --check-root]\n' "$0" >&2
        exit 2
    }
done
if [ -n "$ROOT_STEP" ] && [ "$ROOT_STEP" != --check-root ] && [ "$(id -u)" -ne 0 ] && [ -z "$SYSTEM" ]; then
    printf '%s needs root: sudo %s %s\n' "$ROOT_STEP" "$0" "$ROOT_STEP" >&2
    exit 1
fi
# sudo would install everything for root, in root's home, and take out root's.
if [ -z "$ROOT_STEP" ] && [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    printf 'Run %s as yourself. Only the service of root needs sudo: sudo %s --root\n' "$0" "$0" >&2
    exit 1
fi

DIFFERS=0
CHANGED=()
MANIFEST=$(mktemp)
VERSION=$(mktemp)
trap 'rm -f "$MANIFEST" "$VERSION"' EXIT

# The packages of ENTRY... whose command or file isn't here, on one line.
missing() {
    local entry what
    for entry in "$@"; do
        what=${entry%%:*}
        case $what in
            /*) [ -e "$SYSTEM$what" ] && continue ;;
            *) command -v "$what" >/dev/null 2>&1 && continue ;;
        esac
        printf '%s\n' "${entry#*:}"
    done | sort -u | paste -sd ' ' -
}

# Installs PACKAGE... with apt-get, as root, or through sudo, which asks for the password. False where there's no
# apt-get, or no sudo. A system that never read the lists of its packages, a new container or WSL, finds none until
# apt-get update did.
install_packages() {
    local as=()
    command -v apt-get >/dev/null 2>&1 || return 1
    if [ "$(id -u)" -ne 0 ]; then
        command -v sudo >/dev/null 2>&1 || return 1
        as=(sudo)
    fi
    printf 'Installing %s for claude-switch, with apt-get.\n' "$*"
    ${as[@]+"${as[@]}"} env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@" \
        >/dev/null 2>&1 && return 0
    ${as[@]+"${as[@]}"} env DEBIAN_FRONTEND=noninteractive apt-get update -qq >/dev/null \
        && ${as[@]+"${as[@]}"} env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "$@" \
            >/dev/null
}

# Installs the packages of ENTRY... that aren't here, unless --no-packages leaves them to whoever runs this.
provide() {
    local packages
    [ -z "$NO_PACKAGES" ] || return 0
    packages=$(missing "$@")
    # shellcheck disable=SC2086
    [ -z "$packages" ] || install_packages $packages || true
}

# The commit this checkout is at, -dirty when it has changes, which claude-switch protocol gives as its version. An
# archive git made of a commit, which has no .git, holds its commit in share/version, which git archive writes there.
# unknown when neither says.
version_of() {
    local commit top
    if top=$(git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null) && [ "$(readlink -f "$top")" = "$ROOT" ] \
        && commit=$(git -C "$ROOT" rev-parse --verify --quiet HEAD 2>/dev/null); then
        if [ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null)" ]; then
            commit+=-dirty
        fi
        printf '%s\n' "$commit"
        return 0
    fi
    commit=$(head -n 1 "$ROOT/share/version" 2>/dev/null || true)
    case $commit in
        *[!0-9a-f]*|"") printf 'unknown\n' ;;
        *) printf '%s\n' "$commit" ;;
    esac
}

# The id Chrome gives the extension, from the key in its manifest.
extension_id() {
    python3 -I -c '
import base64, hashlib, json, sys
key = json.load(open(sys.argv[1]))["key"]
digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
print("".join(chr(ord("a") + int(c, 16)) for c in digest))' "$ROOT/share/chrome-extension/manifest.json"
}

# Puts SOURCE at TARGET with MODE, or with --check says that it differs. SOURCE TARGET MODE
place() {
    local source=$1 target=$2 mode=$3
    if [ -f "$target" ] && cmp -s "$source" "$target" && [ "$(stat -c %a "$target")" = "$mode" ]; then
        return 0
    fi
    if [ -n "$CHECK" ]; then
        printf 'differs: %s\n' "$target"
        DIFFERS=1
        return 0
    fi
    install -D -m "$mode" "$source" "$target"
    CHANGED+=("$target")
    printf 'installed %s\n' "$target"
}

changed() {
    local path
    for path in "${CHANGED[@]}"; do
        case $path in
            $1) return 0 ;;
        esac
    done
    return 1
}

# The hosts Chrome runs from this install, as pids: the processes whose command line starts as Chrome starts the host,
# python3 -I and the file. Read in /proc, because a minimal Debian has no pgrep.
running_hosts() {
    local file words
    for file in /proc/[0-9]*/cmdline; do
        mapfile -d '' -t words 2>/dev/null < "$file" || continue
        if [ "${words[*]:0:3}" = "python3 -I $SHARE/chrome-host.py" ]; then
            file=${file#/proc/}
            printf '%s\n' "${file%/cmdline}"
        fi
    done
}

# Whether the service of root is installed as this checkout has it and runs, for a program that installs claude-switch
# and runs --root when it isn't. It needs no root. strace counts only where apt-get can add it, as --root does.
if [ "$ROOT_STEP" = --check-root ]; then
    if ! systemctl show-environment >/dev/null 2>&1; then
        printf "No systemd runs on this machine, so the claude-switch-remote service can't.\n"
        exit 3
    fi
    state=0
    for index in "${!ROOT_SOURCES[@]}"; do
        target=${ROOT_TARGETS[index]}
        if [ ! -e "$target" ]; then
            printf 'missing: %s\n' "$target"
            state=1
        elif ! cmp -s "${ROOT_SOURCES[index]}" "$target" || [ "$(stat -c %a "$target")" != "${ROOT_MODES[index]}" ]; then
            printf 'differs: %s\n' "$target"
            state=1
        fi
    done
    if command -v apt-get >/dev/null 2>&1; then
        for package in $(missing "${ROOT_NEEDED[@]}"); do
            printf 'missing: %s\n' "$package"
            state=1
        done
    fi
    if [ "$state" = 0 ] && ! { systemctl is-enabled --quiet claude-switch-remote.socket \
            && systemctl is-active --quiet claude-switch-remote.socket; }; then
        printf 'stopped: claude-switch-remote.socket\n'
        state=1
    fi
    exit "$state"
fi

# The service of root, and nothing else: it presses the keys that run /remote-control and /after-switch in a session
# outside tmux, which only root can.
if [ "$ROOT_STEP" = --root ]; then
    if ! systemctl show-environment >/dev/null 2>&1; then
        printf "No systemd runs on this machine, so the claude-switch-remote service can't. On WSL, set systemd=true\n" >&2
        printf 'under [boot] in /etc/wsl.conf, run wsl --shutdown in Windows, then sudo %s --root again.\n' "$0" >&2
        exit 1
    fi
    provide "${ROOT_NEEDED[@]}"
    if [ -n "$(missing "${ROOT_NEEDED[@]}")" ]; then
        printf "Without strace the service leaves Claude Code's question about the account to you outside tmux:\n"
        printf 'apt-get install strace adds it.\n'
    fi
    for index in "${!ROOT_SOURCES[@]}"; do
        place "${ROOT_SOURCES[index]}" "${ROOT_TARGETS[index]}" "${ROOT_MODES[index]}"
    done
    if changed "$SYSTEM_UNITS/*"; then
        systemctl daemon-reload
    fi
    systemctl enable --now claude-switch-remote.socket >/dev/null 2>&1 \
        || printf 'Could not start claude-switch-remote.socket: systemctl enable --now claude-switch-remote.socket\n'
    [ "${#CHANGED[@]}" -gt 0 ] || printf 'Nothing to install, the service matches %s.\n' "$ROOT"
    exit 0
fi
if [ "$ROOT_STEP" = --remove-root ]; then
    systemctl disable --now claude-switch-remote.socket >/dev/null 2>&1 || true
    for target in "${ROOT_TARGETS[@]}"; do
        if [ -e "$target" ]; then
            rm -f "$target"
            CHANGED+=("$target")
            printf 'removed %s\n' "$target"
        fi
    done
    rmdir "$(dirname "${ROOT_TARGETS[0]}")" 2>/dev/null || true
    if [ "${#CHANGED[@]}" -gt 0 ]; then
        systemctl daemon-reload
    else
        printf 'The service is not installed.\n'
    fi
    exit 0
fi

# Whether systemd runs for this user, which it doesn't in a dev container for instance.
user_systemd() {
    command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1
}

# Whether Claude Code's settings.json still runs claude-switch. One that isn't JSON counts by its text.
hooks_left() {
    local settings=$HOME/.claude/settings.json
    if jq -e . "$settings" >/dev/null 2>&1; then
        jq -e '[.hooks[]?[]?.hooks[]?.command? | strings | select(contains("claude-switch"))] != []' "$settings" >/dev/null 2>&1
    else
        grep -q claude-switch "$settings" 2>/dev/null
    fi
}

if [ -n "$REMOVE" ]; then
    found=""
    for file in "$BIN/claude-switch" "$BIN/claude-switch.sh" "$SHARE" "$COMPLETIONS/claude-switch" \
        "$UNITS"/claude-switch-*; do
        [ ! -e "$file" ] || found=yes
    done
    lacking=$(missing jq:jq flock:util-linux python3:python3)
    if [ -n "$lacking" ] && [ -n "$found" ]; then
        printf 'claude-switch needs %s to take its hooks out of ~/.claude/settings.json: nothing removed.\n' "$lacking" >&2
        exit 1
    fi
    if [ -z "$lacking" ]; then
        # Automatic switching off in each group takes the hooks out of settings.json, once the running switch is done.
        # A hook that stayed would miss its program at each turn of Claude Code, so then nothing else goes.
        if [ -d "$STORE" ] || hooks_left; then
            for group in own proxy; do
                "$ROOT/bin/claude-switch" auto --group "$group" off >/dev/null 2>&1 || true
            done
        fi
        if hooks_left; then
            printf 'The hooks of claude-switch could not be taken out of ~/.claude/settings.json: nothing removed.\n' >&2
            exit 1
        fi
        python3 -I "$ROOT/share/usage.py" remote unbind | sed 's/^/removed from /'
    fi
    if user_systemd; then
        systemctl --user disable --now claude-switch-refresh.timer claude-switch-watch.timer >/dev/null 2>&1 || true
    fi
    # Chrome keeps the host it started: it goes now, and the extension finds none to start.
    for pid in $(running_hosts); do
        kill "$pid" 2>/dev/null || true
    done
    extension=""
    for browser in "${BROWSERS[@]}"; do
        file=$HOME/.config/$browser/NativeMessagingHosts/$HOST_NAME.json
        [ ! -e "$file" ] || extension=yes
        rm -f "$file"
    done
    rm -f "$BIN/claude-switch" "$BIN/claude-switch.sh" "$COMPLETIONS/claude-switch"
    for unit in claude-switch-refresh claude-switch-watch; do
        rm -f "$UNITS/$unit.service" "$UNITS/$unit.timer"
    done
    # systemd's note of the last run, by which the timer catches up on one it missed.
    rm -f "$HOME/.local/share/systemd/timers/stamp-claude-switch-refresh.timer"
    rm -rf "$SHARE"
    ! user_systemd || systemctl --user daemon-reload >/dev/null 2>&1 || true
    if [ -z "$found" ]; then
        printf 'claude-switch is not installed.\n'
    else
        printf 'claude-switch is removed. Claude Code stays on the account it is on.\n'
        [ ! -d "$STORE" ] || printf 'The accounts stay in %s: delete that folder to forget them.\n' "$STORE"
        [ -z "$extension" ] || printf 'In Chrome, remove Claude account switch in chrome://extensions, when you added it.\n'
    fi
    if [ -e "${ROOT_TARGETS[1]}" ]; then
        printf 'The claude-switch-remote service stays. To take it out: sudo %s --remove-root\n' "$0"
    fi
    exit 0
fi

if [ -z "$CHECK" ]; then
    provide "${NEEDED[@]}" "${WANTED[@]}"
    lacking=$(missing "${NEEDED[@]}")
    if [ -n "$lacking" ]; then
        if [ -n "$NO_PACKAGES" ]; then
            for package in $lacking; do
                printf 'missing: %s\n' "$package"
            done
        fi
        printf 'claude-switch needs %s. On Debian and Ubuntu, run apt-get install %s as root, then\n' "$lacking" \
            "$lacking" >&2
        printf '%s again.\n' "$0" >&2
        exit 1
    fi
    for package in $(missing "${WANTED[@]}"); do
        case $package in
            libnotify-bin) what="desktop notifications" ;;
            *) what="Tab completion" ;;
        esac
        printf 'Without %s claude-switch has no %s: apt-get install %s as root adds it.\n' "$package" "$what" \
            "$package"
    done
else
    wanted=("${NEEDED[@]}" "${WANTED[@]}")
    [ ! -e "${ROOT_TARGETS[1]}" ] || wanted+=("${ROOT_NEEDED[@]}")
    for package in $(missing "${wanted[@]}"); do
        printf 'missing: %s\n' "$package"
        DIFFERS=1
    done
    # Without what it needs, the rest can't be compared.
    [ -z "$(missing "${NEEDED[@]}")" ] || exit 1
fi

place "$ROOT/bin/claude-switch" "$BIN/claude-switch" 755
place "$ROOT/share/chrome-host.py" "$SHARE/chrome-host.py" 755
place "$ROOT/share/desktop.py" "$SHARE/desktop.py" 755
place "$ROOT/share/usage.py" "$SHARE/usage.py" 755
place "$ROOT/share/wake.sh" "$SHARE/wake.sh" 755
place "$ROOT/share/signin.py" "$SHARE/signin.py" 755
version_of > "$VERSION"
place "$VERSION" "$SHARE/version" 644
place "$ROOT/share/completion.bash" "$COMPLETIONS/claude-switch" 644
for file in manifest.json worker.js; do
    place "$ROOT/share/chrome-extension/$file" "$SHARE/chrome-extension/$file" 644
done
for unit in claude-switch-refresh.service claude-switch-refresh.timer claude-switch-watch.service \
    claude-switch-watch.timer; do
    place "$ROOT/systemd/$unit" "$UNITS/$unit" 644
done

jq -n --arg name "$HOST_NAME" --arg path "$SHARE/chrome-host.py" --arg origin "chrome-extension://$(extension_id)/" \
    '{name: $name, description: "claude-switch: claude.ai in Chrome follows the Claude account switch",
      path: $path, type: "stdio", allowed_origins: [$origin]}' > "$MANIFEST"
for browser in "${BROWSERS[@]}"; do
    [ -d "$HOME/.config/$browser" ] || continue
    place "$MANIFEST" "$HOME/.config/$browser/NativeMessagingHosts/$HOST_NAME.json" 644
done

# The service of root, when it's installed, is checked too. Only sudo ./install.sh --root updates it.
ROOT_DIFFERS=""
if [ -e "${ROOT_TARGETS[1]}" ]; then
    for index in "${!ROOT_SOURCES[@]}"; do
        if [ -n "$CHECK" ]; then
            place "${ROOT_SOURCES[index]}" "${ROOT_TARGETS[index]}" "${ROOT_MODES[index]}"
        elif ! cmp -s "${ROOT_SOURCES[index]}" "${ROOT_TARGETS[index]}"; then
            ROOT_DIFFERS=yes
        fi
    done
fi

# The command was claude-switch.sh until 2026-10-31.
OLD=$BIN/claude-switch.sh
if [ -n "$CHECK" ]; then
    if [ -e "$OLD" ]; then
        printf 'left over: %s\n' "$OLD"
        DIFFERS=1
    fi
    [ "$DIFFERS" -eq 1 ] || printf 'Everything installed matches %s.\n' "$ROOT"
    exit "$DIFFERS"
fi

# A machine where no systemd runs for this user, a dev container for instance, has no timer: the rest is installed, and
# that is said.
if user_systemd; then
    if changed "$UNITS/*"; then
        systemctl --user daemon-reload
    fi
    systemctl --user enable --now claude-switch-refresh.timer >/dev/null 2>&1 \
        || printf 'Could not enable claude-switch-refresh.timer: systemctl --user enable --now claude-switch-refresh.timer\n'
    # The watch timer runs while automatic switching is on in a group: claude-switch auto on and off start and stop it.
    if [ -f "$STORE/.auto" ] || compgen -G "$STORE/.groups/*/.auto" >/dev/null; then
        systemctl --user enable --now claude-switch-watch.timer >/dev/null 2>&1 \
            || printf 'Could not enable claude-switch-watch.timer: systemctl --user enable --now claude-switch-watch.timer\n'
    fi
else
    printf "No systemd runs for this user here, so the timers of claude-switch don't: claude-switch refresh renews the\n"
    printf "accounts not in use, and claude-switch watch is the check of automatic switching. With automatic switching\n"
    printf 'on, a session that meets a limit still moves the machine to another account. On WSL, systemd=true under\n'
    printf '[boot] in /etc/wsl.conf turns systemd on, after wsl --shutdown in Windows.\n'
fi

# The timer runs the new name from here on, so the old one can go.
if [ -e "$OLD" ]; then
    rm -f "$OLD"
    printf 'removed %s, the command is claude-switch now\n' "$OLD"
fi

# Chrome keeps running the host it started. A host stopped between two switches is started again by
# the extension within 10 seconds, with the new code.
if changed "$SHARE/chrome-host.py" && [ -n "$(running_hosts)" ]; then
    mkdir -p "$STORE"
    exec 9>>"$STORE/.lock"
    flock -w 300 9
    for pid in $(running_hosts); do
        kill "$pid" 2>/dev/null || true
    done
    exec 9>&-
    printf 'restarted the Chrome host, the extension starts the new one\n'
fi
if changed "$SHARE/chrome-extension/*"; then
    printf 'Chrome loads the new extension when it starts again. To load it now: chrome://extensions, Reload on Claude account switch.\n'
fi
if changed "$COMPLETIONS/claude-switch"; then
    printf 'Tab completes claude-switch in new shells. In an open one: source %q\n' "$COMPLETIONS/claude-switch"
fi
if [ -n "$ROOT_DIFFERS" ]; then
    printf 'The claude-switch-remote service differs from this checkout. Update it with: sudo %s --root\n' "$0"
fi
[ "${#CHANGED[@]}" -gt 0 ] || printf 'Nothing to install, everything matches %s.\n' "$ROOT"
