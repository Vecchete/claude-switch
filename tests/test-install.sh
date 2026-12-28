#!/usr/bin/env bash
# Usage: test-install.sh INSTALL. The installer on a scratch HOME, with a fake systemctl, a fake apt-get and a fake
# sudo.
set -u
INSTALL=$(readlink -f "$1")
TESTS=$(dirname "$(readlink -f "$0")")
T=$(mktemp -d "${TMPDIR:-/tmp}/claude-switch-install.XXXXXX")
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
export HOME=$T/home
export FAKE_SYSTEMCTL_LOG=$T/systemctl.log
# What the fake apt-get installs goes there, and its commands are those of this PATH.
export FAKE_APT_LOG=$T/apt.log FAKE_APT_BIN=$T/installed FAKE_APT_PATH=$PATH FAKE_SUDO_LOG=$T/sudo.log
BASE_PATH=$PATH
# The files of root go there, never to /etc and /usr, and the files of the packages are looked for there.
export CLAUDE_SWITCH_SYSTEM=$T/system
# They move the folder bash-completion loads from, out of the scratch HOME.
unset BASH_COMPLETION_USER_DIR XDG_DATA_HOME
mkdir -p "$HOME/.local/bin" "$HOME/.config/google-chrome-beta" "$T/bin" "$T/tools" "$T/plain"
for tool in systemctl apt-get sudo; do
    cp "$TESTS/fake-$tool.sh" "$T/tools/$tool"
done
cp "$TESTS/fake-systemctl.sh" "$T/plain/systemctl"
cp "$T/tools"/* "$T/bin/"
# Every package claude-switch needs is there, a notify-send and the files of the packages too.
printf '#!/bin/sh\n' > "$T/bin/notify-send"
chmod +x "$T/bin"/* "$T/tools"/* "$T/plain"/*
for file in /etc/ssl/certs/ca-certificates.crt /usr/share/bash-completion/bash_completion; do
    mkdir -p "$T/system$(dirname "$file")"
    : > "$T/system$file"
done
export PATH=$T/bin:$PATH
printf 'the old script\n' > "$HOME/.local/bin/claude-switch.sh"

fails=0 passes=0
check() {
    if eval "$2" >/dev/null 2>&1; then passes=$((passes + 1)); else fails=$((fails + 1)); printf 'FAIL %s\n' "$1"; fi
}
SHARE=$HOME/.local/share/claude-switch
UNITS=$HOME/.config/systemd/user
MANIFEST=$HOME/.config/google-chrome-beta/NativeMessagingHosts/com.lucasvecchete.claude_switch.json
COMPLETION=$HOME/.local/share/bash-completion/completions/claude-switch

"$INSTALL" > "$T/out" 2>&1; rc=$?
check "install succeeds" '[ "$rc" -eq 0 ]'
check "nothing missing: no apt-get, no sudo" '[ ! -e "$FAKE_APT_LOG" ] && [ ! -e "$FAKE_SUDO_LOG" ]'
check "the command is claude-switch" '[ -x "$HOME/.local/bin/claude-switch" ]'
check "the old name is gone" '[ ! -e "$HOME/.local/bin/claude-switch.sh" ]'
check "the host is installed" '[ -x "$SHARE/chrome-host.py" ]'
check "the Desktop helper is installed" '[ -x "$SHARE/desktop.py" ]'
check "the usage helper is installed" '[ -x "$SHARE/usage.py" ] && cmp -s "$SHARE/usage.py" "$(dirname "$INSTALL")/share/usage.py"'
check "the sign-in helper is installed" '[ -x "$SHARE/signin.py" ] && cmp -s "$SHARE/signin.py" "$(dirname "$INSTALL")/share/signin.py"'
check "the waiter is installed" '[ -x "$SHARE/wake.sh" ] && cmp -s "$SHARE/wake.sh" "$(dirname "$INSTALL")/share/wake.sh"'
check "the watch runs claude-switch" 'grep -q "/.local/bin/claude-switch watch" "$UNITS/claude-switch-watch.service"'
check "the watch timer is installed" '[ -f "$UNITS/claude-switch-watch.timer" ]'
check "the end of the watch leaves what it started for the sessions" 'grep -qx "KillMode=process" "$UNITS/claude-switch-watch.service"'
check "the watch timer is left off while automatic switching is" '! grep -q "claude-switch-watch" "$T/systemctl.log"'
check "the extension is installed" '[ -f "$SHARE/chrome-extension/manifest.json" ] && [ -f "$SHARE/chrome-extension/worker.js" ]'
check "the completion is where bash-completion loads it" \
    '[ "$(stat -c %a "$COMPLETION")" = 644 ] && cmp -s "$COMPLETION" "$(dirname "$INSTALL")/share/completion.bash"'
check "the completion: how to load it in an open shell" 'grep -q "source $COMPLETION" "$T/out"'
check "the timer runs claude-switch" 'grep -q "/.local/bin/claude-switch refresh" "$UNITS/claude-switch-refresh.service"'
check "the timer is installed" '[ -f "$UNITS/claude-switch-refresh.timer" ]'
check "units reloaded, timer enabled" 'grep -qx -- "--user daemon-reload" "$T/systemctl.log" && grep -qx -- "--user enable --now claude-switch-refresh.timer" "$T/systemctl.log"'
check "host manifest: path" '[ "$(jq -r .path "$MANIFEST")" = "$SHARE/chrome-host.py" ]'
check "host manifest: the extension of the key" '[ "$(jq -r ".allowed_origins[0]" "$MANIFEST")" = chrome-extension://klclebpiaondgkoelekdoimhcboaenal/ ]'
check "no manifest for a browser that is not here" '[ ! -e "$HOME/.config/google-chrome" ]'
check "the version: a commit of this checkout, or unknown where git can't tell" \
    'grep -qxE "[0-9a-f]{40}(-dirty)?|unknown" "$SHARE/version" && [ "$(stat -c %a "$SHARE/version")" = 644 ]'

"$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check after install: clean" '[ "$rc" -eq 0 ]'
: > "$T/systemctl.log"
"$INSTALL" > "$T/out" 2>&1
check "a second install changes nothing" 'grep -q "Nothing to install" "$T/out"'
check "a second install reloads no unit" '! grep -q daemon-reload "$T/systemctl.log"'

printf '# an edit\n' >> "$HOME/.local/bin/claude-switch"
chmod 644 "$SHARE/chrome-host.py"
"$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check sees an edited file" '[ "$rc" -eq 1 ] && grep -qx "differs: $HOME/.local/bin/claude-switch" "$T/out"'
check "check sees a lost mode" 'grep -qx "differs: $SHARE/chrome-host.py" "$T/out"'
check "check changes nothing" '[ "$(tail -1 "$HOME/.local/bin/claude-switch")" = "# an edit" ]'
printf 'the old script\n' > "$HOME/.local/bin/claude-switch.sh"
"$INSTALL" --check > "$T/out" 2>&1
check "check sees the old name" 'grep -qx "left over: $HOME/.local/bin/claude-switch.sh" "$T/out"'
"$INSTALL" > "$T/out" 2>&1
check "install puts everything back" '"$INSTALL" --check'
mkdir -p "$HOME/.claude-accounts" && : > "$HOME/.claude-accounts/.auto"
: > "$T/systemctl.log"
"$INSTALL" > "$T/out" 2>&1
check "with automatic switching on, the watch timer is started" 'grep -qx -- "--user enable --now claude-switch-watch.timer" "$T/systemctl.log"'
# Automatic switching on in the group proxy alone needs the same watch.
mv "$HOME/.claude-accounts/.auto" "$T/auto"
mkdir -p "$HOME/.claude-accounts/.groups/proxy" && : > "$HOME/.claude-accounts/.groups/proxy/.auto"
: > "$T/systemctl.log"
"$INSTALL" > "$T/out" 2>&1
check "with automatic switching on in the group proxy alone, the watch timer is started too" \
    'grep -qx -- "--user enable --now claude-switch-watch.timer" "$T/systemctl.log"'
rm -r "$HOME/.claude-accounts/.groups"
mv "$T/auto" "$HOME/.claude-accounts/.auto"

# Where no systemd runs for the user, in a dev container for instance: installed all the same, and said.
mkdir -p "$T/container"
: > "$T/systemctl.log"
HOME=$T/container FAKE_SYSTEMCTL_FAIL=1 "$INSTALL" > "$T/out" 2>&1; rc=$?
check "no systemd for the user: installed all the same" \
    '[ "$rc" -eq 0 ] && [ -x "$T/container/.local/bin/claude-switch" ] && [ -x "$T/container/.local/share/claude-switch/usage.py" ]'
check "no systemd for the user: said, and no timer asked for" \
    'grep -q "^No systemd runs for this user here" "$T/out" && ! grep -q -- "--now" "$T/systemctl.log" \
    && ! grep -q daemon-reload "$T/systemctl.log"'

# The packages claude-switch needs, installed with apt-get where they're missing, through sudo for a user: Debian and
# Ubuntu, Ubuntu on WSL among them. A PATH with the commands of this one but apt-get, sudo, notify-send, systemctl and
# those named.
without() {
    local folder=$T/without-$1 dir command
    mkdir -p "$folder"
    for dir in ${BASE_PATH//:/ }; do
        [ -d "$dir" ] && ln -s "$dir"/* "$folder"/ 2>/dev/null
    done
    for command in apt-get sudo notify-send systemctl "$@"; do
        rm -f "$folder/$command"
    done
    printf '%s' "$folder"
}
afresh() {
    rm -rf "$FAKE_APT_BIN" "$FAKE_APT_LOG" "$FAKE_APT_LOG.updated" "$FAKE_SUDO_LOG" "$T/fresh" "$T/bare"
    mkdir -p "$T/fresh"
}
NOJQ=$(without jq)
NOTHING=$(without nothing)
afresh
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOJQ "$INSTALL" > "$T/out" 2>&1; rc=$?
check "dependencies: those missing installed with apt-get through sudo, then claude-switch" \
    '[ "$rc" -eq 0 ] && [ -x "$T/fresh/.local/bin/claude-switch" ] \
    && grep -qx "install -y -qq --no-install-recommends bash-completion ca-certificates jq libnotify-bin" "$FAKE_APT_LOG" \
    && grep -q "^env DEBIAN_FRONTEND=noninteractive apt-get install " "$FAKE_SUDO_LOG" \
    && grep -q "^Installing bash-completion ca-certificates jq libnotify-bin for claude-switch" "$T/out"'
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOJQ "$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "dependencies: check once they're in: clean" '[ "$rc" -eq 0 ]'
afresh
HOME=$T/fresh FAKE_APT_STALE=1 CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOJQ "$INSTALL" > "$T/out" 2>&1
rc=$?
check "dependencies: lists of packages never read, apt-get update, then the install again" \
    '[ "$rc" -eq 0 ] && [ "$(cut -d " " -f 1 "$FAKE_APT_LOG" | paste -sd " " -)" = "install update install" ]'
afresh
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$T/plain:$NOJQ "$INSTALL" > "$T/out" 2>&1; rc=$?
check "dependencies: no apt-get and jq missing: says how to install it, installs nothing" \
    '[ "$rc" -eq 1 ] && grep -q "^claude-switch needs ca-certificates jq. On Debian and Ubuntu, run apt-get install" "$T/out" \
    && [ ! -e "$T/fresh/.local/bin/claude-switch" ]'
afresh
HOME=$T/fresh FAKE_SUDO_REFUSE=1 CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOJQ "$INSTALL" > "$T/out" \
    2>&1; rc=$?
check "dependencies: sudo refused, as on Debian for a user it doesn't know: said, nothing installed" \
    '[ "$rc" -eq 1 ] && grep -q "^claude-switch needs" "$T/out" && [ ! -e "$T/fresh/.local/bin/claude-switch" ] \
    && [ ! -e "$FAKE_APT_LOG" ]'
afresh
mkdir -p "$T/bare$(dirname /etc/ssl/certs/ca-certificates.crt)" && : > "$T/bare/etc/ssl/certs/ca-certificates.crt"
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$T/plain:$NOTHING "$INSTALL" > "$T/out" 2>&1; rc=$?
check "dependencies: without notify-send and bash-completion, no apt-get: installed all the same, said" \
    '[ "$rc" -eq 0 ] && [ -x "$T/fresh/.local/bin/claude-switch" ] \
    && grep -q "^Without libnotify-bin claude-switch has no desktop notifications: apt-get install libnotify-bin" "$T/out" \
    && grep -q "^Without bash-completion claude-switch has no Tab completion" "$T/out"'
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$T/plain:$NOJQ "$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check: what's missing, and nothing installed" \
    '[ "$rc" -eq 1 ] && grep -qx "missing: jq" "$T/out" && grep -qx "missing: libnotify-bin" "$T/out" \
    && grep -qx "missing: bash-completion" "$T/out" && [ ! -e "$FAKE_APT_LOG" ]'

# --no-packages: never apt-get nor sudo, for a program that installs the packages its own way first.
afresh
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOJQ "$INSTALL" --no-packages > "$T/out" 2>&1
rc=$?
check "no packages: a needed one missing: named, nothing installed, no apt-get, no sudo" \
    '[ "$rc" -eq 1 ] && grep -qx "missing: jq" "$T/out" && grep -qx "missing: ca-certificates" "$T/out" \
    && ! grep -q "missing: libnotify-bin" "$T/out" && [ ! -e "$T/fresh/.local/bin/claude-switch" ] \
    && [ ! -e "$FAKE_APT_LOG" ] && [ ! -e "$FAKE_SUDO_LOG" ]'
afresh
mkdir -p "$T/bare$(dirname /etc/ssl/certs/ca-certificates.crt)" && : > "$T/bare/etc/ssl/certs/ca-certificates.crt"
HOME=$T/fresh CLAUDE_SWITCH_SYSTEM=$T/bare PATH=$FAKE_APT_BIN:$T/tools:$NOTHING "$INSTALL" --no-packages > "$T/out" \
    2>&1; rc=$?
check "no packages: only wanted ones missing: installed, said, no apt-get, no sudo" \
    '[ "$rc" -eq 0 ] && [ -x "$T/fresh/.local/bin/claude-switch" ] && grep -q "^Without libnotify-bin" "$T/out" \
    && [ ! -e "$FAKE_APT_LOG" ] && [ ! -e "$FAKE_SUDO_LOG" ]'
"$INSTALL" --bogus > "$T/out" 2>&1; rc=$?
check "an option it doesn't know: usage" '[ "$rc" -eq 2 ] && grep -q "^Usage: .*--no-packages" "$T/out"'
"$INSTALL" --check --root > "$T/out" 2>&1; rc=$?
check "--check and --root together: usage" '[ "$rc" -eq 2 ]'

# An update of the host stops the one Chrome runs, between two switches, and the extension starts the new one. The host
# is found by its command line in /proc, so on a PATH without pgrep and pkill too, which a minimal Debian doesn't have.
NOPGREP=$(without pgrep pkill)
HOSTED=$T/hosted/.local/share/claude-switch
HOME=$T/hosted PATH=$T/bin:$NOPGREP "$INSTALL" > "$T/out" 2>&1; rc=$?
check "without pgrep: installed, and no command it can't find" '[ "$rc" -eq 0 ] && ! grep -q "not found" "$T/out"'
check "no host runs: none restarted, the store left alone" \
    '! grep -q "restarted the Chrome host" "$T/out" && [ ! -e "$T/hosted/.claude-accounts" ]'
# Starts FILE as Chrome starts the host, once it holds what an earlier install left there: a program that says in READY
# that it runs, then waits. Its pid is in $!. FILE READY
earlier() {
    printf 'import pathlib, sys, time\npathlib.Path(sys.argv[1]).touch()\ntime.sleep(30)\n' > "$1"
    rm -f "$2"
    python3 -I "$1" "$2" &
    for _ in $(seq 200); do
        [ ! -e "$2" ] || break
        sleep 0.05
    done
}
# Ends the process PID where it still runs, and leaves in ENDED the signal that ended it: 15 is the install's, 9 the
# one sent here. PID
end() {
    kill -KILL "$1" 2>/dev/null
    wait "$1" 2>/dev/null
    ENDED=$(($? - 128))
}
earlier "$HOSTED/chrome-host.py" "$T/host.ready"
host=$!
cp "$(dirname "$INSTALL")/share/chrome-host.py" "$HOSTED/chrome-host.py"
HOME=$T/hosted PATH=$T/bin:$NOPGREP "$INSTALL" > "$T/out" 2>&1
end "$host"
check "the host as it was installed: the one that runs goes on" \
    '[ "$ENDED" -eq 9 ] && ! grep -q "restarted the Chrome host" "$T/out"'
earlier "$HOSTED/chrome-host.py" "$T/host.ready"
host=$!
earlier "$HOSTED/other.py" "$T/other.ready"
other=$!
# The store is held for a second, as a switch holds it.
mkdir -p "$T/hosted/.claude-accounts"
flock "$T/hosted/.claude-accounts/.lock" sh -c 'sleep 1; : > "$1"' sh "$T/let-go" &
for _ in $(seq 200); do
    flock -n "$T/hosted/.claude-accounts/.lock" true || break
    sleep 0.05
done
HOME=$T/hosted PATH=$T/bin:$NOPGREP "$INSTALL" > "$T/out" 2>&1; rc=$?
[ -e "$T/let-go" ]; waited=$?
end "$host"
check "an update of the host: the one that runs is stopped, and said" \
    '[ "$rc" -eq 0 ] && [ "$ENDED" -eq 15 ] \
    && grep -qx "restarted the Chrome host, the extension starts the new one" "$T/out"'
check "an update of the host: only once the store is let go" '[ "$waited" -eq 0 ]'
end "$other"
check "an update of the host: another program of its folder goes on" '[ "$ENDED" -eq 9 ]'

# The version claude-switch protocol gives: the commit of a git checkout, the one git archive wrote in an archive.
# A copy gets files of its own, which the checks change, even where the folders next to the installer are links, as
# tests/mutants.py lays out a mutant.
copy_of() {
    mkdir -p "$1"
    cp -rL "$(dirname "$INSTALL")"/{bin,share,systemd} "$1"/
    cp "$INSTALL" "$1/install.sh"
}
copy_of "$T/archive"
printf '0123456789abcdef0123456789abcdef01234567\n' > "$T/archive/share/version"
HOME=$T/from-archive "$T/archive/install.sh" > "$T/out" 2>&1
check "the version of an archive: the commit git archive wrote" \
    '[ "$(cat "$T/from-archive/.local/share/claude-switch/version")" = 0123456789abcdef0123456789abcdef01234567 ]'
printf '$Format:%%H$\n' > "$T/archive/share/version"
HOME=$T/from-copy "$T/archive/install.sh" > "$T/out" 2>&1
check "the version of a copy neither says: unknown" \
    '[ "$(cat "$T/from-copy/.local/share/claude-switch/version")" = unknown ]'
if command -v git >/dev/null; then
    copy_of "$T/repo"
    git -C "$T/repo" init -q && git -C "$T/repo" add -A \
        && git -C "$T/repo" -c user.name=t -c user.email=t@example.com commit -qm first
    HOME=$T/from-git "$T/repo/install.sh" > "$T/out" 2>&1
    check "the version of a git checkout: its commit" \
        '[ "$(cat "$T/from-git/.local/share/claude-switch/version")" = "$(git -C "$T/repo" rev-parse HEAD)" ]'
    printf '# a change\n' >> "$T/repo/share/usage.py"
    HOME=$T/from-git "$T/repo/install.sh" > "$T/out" 2>&1
    check "the version of a checkout with changes: -dirty" \
        '[ "$(cat "$T/from-git/.local/share/claude-switch/version")" = "$(git -C "$T/repo" rev-parse HEAD)-dirty" ]'
    mkdir -p "$T/outer" && git -C "$T/outer" init -q \
        && git -C "$T/outer" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m outer \
        && copy_of "$T/outer/inside"
    printf '$Format:%%H$\n' > "$T/outer/inside/share/version"
    HOME=$T/from-inside "$T/outer/inside/install.sh" > "$T/out" 2>&1
    check "a copy inside another repository: not that repository's commit" \
        '[ "$(cat "$T/from-inside/.local/share/claude-switch/version")" = unknown ]'
else
    printf 'SKIP the version of a git checkout: no git here\n'
fi

XDG_DATA_HOME=$T/data "$INSTALL" > "$T/out" 2>&1
check "the completion follows XDG_DATA_HOME" '[ -f "$T/data/bash-completion/completions/claude-switch" ]'
BASH_COMPLETION_USER_DIR=$T/user XDG_DATA_HOME=$T/data "$INSTALL" > "$T/out" 2>&1
check "and BASH_COMPLETION_USER_DIR before it" '[ -f "$T/user/completions/claude-switch" ]'

# The claude-switch-remote service of root, under a scratch root.
REPO=$(dirname "$INSTALL")
SERVICE=$T/system/usr/local/libexec/claude-switch/remote-keys.py
SOCKET_UNIT=$T/system/etc/systemd/system/claude-switch-remote.socket
SERVICE_UNIT=$T/system/etc/systemd/system/claude-switch-remote@.service
CLAUDE_SWITCH_SYSTEM= "$INSTALL" --root > "$T/out" 2>&1; rc=$?
check "the service of root needs root" '[ "$rc" -eq 1 ] && grep -q "needs root: sudo .* --root" "$T/out" \
    && [ ! -e "$T/system/usr/local" ] && [ ! -e "$T/system/etc/systemd" ]'
mkdir -p "$T/fakeroot"
printf '#!/bin/sh\n[ "$1" = -u ] && echo 0 || exec /usr/bin/id "$@"\n' > "$T/fakeroot/id"
chmod +x "$T/fakeroot/id"
PATH=$T/fakeroot:$PATH SUDO_USER=someone "$INSTALL" > "$T/out" 2>&1; rc=$?
check "sudo for everything is refused: it would install for root" '[ "$rc" -eq 1 ] && grep -q "as yourself" "$T/out"'
: > "$T/systemctl.log"
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --root > "$T/out" 2>&1; rc=$?
check "the service: installed" '[ "$rc" -eq 0 ] && cmp -s "$SERVICE" "$REPO/share/remote-keys.py" \
    && [ "$(stat -c %a "$SERVICE")" = 755 ] && [ "$(stat -c %a "$SOCKET_UNIT")" = 644 ] \
    && cmp -s "$SERVICE_UNIT" "$REPO/systemd/system/claude-switch-remote@.service"'
check "the service: its socket started, with systemd of the system" \
    'grep -qx daemon-reload "$T/systemctl.log" && grep -qx "enable --now claude-switch-remote.socket" "$T/systemctl.log"'
check "the service: nothing of the user installed with it" '! grep -q "$HOME" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --root > "$T/out" 2>&1
check "the service: a second install changes nothing" 'grep -q "Nothing to install, the service matches" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check: the service as installed" '[ "$rc" -eq 0 ]'
printf '# an edit\n' >> "$SERVICE"
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check sees an edited service" '[ "$rc" -eq 1 ] && grep -qx "differs: $SERVICE" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" > "$T/out" 2>&1
check "install says the service differs, and leaves it to sudo" \
    'grep -q "service differs from this checkout. Update it with: sudo .* --root" "$T/out" && [ "$(tail -1 "$SERVICE")" = "# an edit" ]'
: > "$T/systemctl.log"
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --remove-root > "$T/out" 2>&1; rc=$?
check "the service: removed" '[ "$rc" -eq 0 ] && [ ! -e "$SERVICE" ] && [ ! -e "$SOCKET_UNIT" ] && [ ! -e "$SERVICE_UNIT" ] \
    && grep -qx "disable --now claude-switch-remote.socket" "$T/systemctl.log" && grep -qx daemon-reload "$T/systemctl.log"'
CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --remove-root > "$T/out" 2>&1
check "the service: removed twice" 'grep -q "not installed" "$T/out"'

# The service reads what a session draws with strace, which it installs where it's missing, and runs only under
# systemd, which WSL starts once told to.
NOSTRACE=$(without strace)
afresh
CLAUDE_SWITCH_SYSTEM=$T/rooted PATH=$FAKE_APT_BIN:$T/tools:$NOSTRACE "$INSTALL" --root > "$T/out" 2>&1; rc=$?
check "the service: strace installed with apt-get where it's missing" \
    '[ "$rc" -eq 0 ] && grep -qx "install -y -qq --no-install-recommends strace" "$FAKE_APT_LOG" \
    && [ -e "$T/rooted/usr/local/libexec/claude-switch/remote-keys.py" ]'
afresh
CLAUDE_SWITCH_SYSTEM=$T/rooted PATH=$T/plain:$NOSTRACE "$INSTALL" --check > "$T/out" 2>&1; rc=$?
check "check: strace missing for the service" '[ "$rc" -eq 1 ] && grep -qx "missing: strace" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/stripped PATH=$T/plain:$NOSTRACE "$INSTALL" --root > "$T/out" 2>&1; rc=$?
check "the service without strace, no apt-get: installed all the same, said" \
    '[ "$rc" -eq 0 ] && grep -q "^Without strace the service leaves" "$T/out" \
    && [ -e "$T/stripped/usr/local/libexec/claude-switch/remote-keys.py" ]'
FAKE_SYSTEMCTL_FAIL=1 CLAUDE_SWITCH_SYSTEM=$T/nosystemd "$INSTALL" --root > "$T/out" 2>&1; rc=$?
check "the service where no systemd runs: how WSL starts it, said, nothing installed" \
    '[ "$rc" -eq 1 ] && grep -q "^No systemd runs on this machine" "$T/out" && grep -q "/etc/wsl.conf" "$T/out" \
    && [ ! -e "$T/nosystemd" ]'

# --check-root, for a program that installs claude-switch and its service: no root, nothing changed. 0 when the
# service is installed as this checkout has it and runs, 1 when sudo ./install.sh --root is due, 3 without systemd.
CHECKED_SERVICE=$T/checked/usr/local/libexec/claude-switch/remote-keys.py
CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: a service not installed is due, and nothing is installed" \
    '[ "$rc" -eq 1 ] && grep -qx "missing: $CHECKED_SERVICE" "$T/out" && [ ! -e "$T/checked" ]'
CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --root > /dev/null 2>&1
CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: the service as installed, and nothing said" '[ "$rc" -eq 0 ] && [ ! -s "$T/out" ]'
printf '# an edit\n' >> "$CHECKED_SERVICE"
CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: an edited service is due" '[ "$rc" -eq 1 ] && grep -qx "differs: $CHECKED_SERVICE" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --root > /dev/null 2>&1
FAKE_SYSTEMCTL_STOPPED=1 CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: a socket that doesn't run is due" \
    '[ "$rc" -eq 1 ] && grep -qx "stopped: claude-switch-remote.socket" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/checked PATH=$T/tools:$NOSTRACE "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: strace missing where apt-get adds it is due" '[ "$rc" -eq 1 ] && grep -qx "missing: strace" "$T/out"'
CLAUDE_SWITCH_SYSTEM=$T/checked PATH=$T/plain:$NOSTRACE "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: strace missing where nothing adds it is not due" '[ "$rc" -eq 0 ]'
FAKE_SYSTEMCTL_FAIL=1 CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --check-root > "$T/out" 2>&1; rc=$?
check "check-root: where no systemd runs it can't be" '[ "$rc" -eq 3 ] && grep -q "^No systemd runs on this machine" "$T/out"'
"$INSTALL" --check-root --root > "$T/out" 2>&1; rc=$?
check "--check-root and --root together: usage" '[ "$rc" -eq 2 ]'

# --remove takes out what the install put in place and what claude-switch wrote in Claude Code's own files, and
# leaves the accounts, the login and what is the user's.
gone=$T/gone
mkdir -p "$gone/.config/google-chrome-beta" "$gone/.config/google-chrome" "$gone/.claude/skills/mine" \
    "$gone/.claude-accounts/.groups/proxy" "$gone/.local/share/other"
remove() { HOME=$gone CLAUDE_SWITCH_SYSTEM=$T/system "$INSTALL" --remove "$@"; }
HOME=$gone "$INSTALL" > /dev/null 2>&1
printf '{"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}' > "$gone/.claude/settings.json"
printf '{"claudeAiOauth": {"accessToken": "live"}}' > "$gone/.claude/.credentials.json"
printf 'an account\n' > "$gone/.claude-accounts/work.json.kept"
mkdir -p "$gone/.local/share/systemd/timers"
: > "$gone/.local/share/systemd/timers/stamp-claude-switch-refresh.timer"
HOME=$gone "$gone/.local/bin/claude-switch" auto on > /dev/null 2>&1
HOME=$gone "$gone/.local/bin/claude-switch" auto --group proxy on > /dev/null 2>&1
# What a switch with a session open writes: the keys and the skill.
HOME=$gone python3 -I -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("usage", sys.argv[1])
usage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage)
usage.key_bindings(write=True)
usage.write_message()' "$REPO/share/usage.py"
check "remove: hooks, keys and the skill are there before" \
    'grep -q claude-switch "$gone/.claude/settings.json" && grep -q after-switch "$gone/.claude/keybindings.json" \
    && [ -f "$gone/.claude/skills/after-switch/SKILL.md" ]'
cp "$gone/.claude/settings.json" "$T/settings.json"
printf '{"hooks": broken %s' "$(jq -c .hooks "$T/settings.json")" > "$gone/.claude/settings.json"
remove > "$T/out" 2>&1; rc=$?
check "remove: hooks that can't be taken out of settings.json keep everything, said" \
    '[ "$rc" -eq 1 ] && grep -q "hooks of claude-switch could not be taken out" "$T/out" \
    && [ -x "$gone/.local/bin/claude-switch" ] && [ -f "$gone/.claude/skills/after-switch/SKILL.md" ]'
cp "$T/settings.json" "$gone/.claude/settings.json"
HOME=$gone "$gone/.local/bin/claude-switch" auto on > /dev/null 2>&1
HOME=$gone "$gone/.local/bin/claude-switch" auto --group proxy on > /dev/null 2>&1
: > "$T/systemctl.log"
remove > "$T/out" 2>&1; rc=$?
check "remove: succeeds" '[ "$rc" -eq 0 ]'
check "remove: nothing of the install is left" \
    '[ -z "$(find "$gone" -name "*claude-switch*" -o -name "com.lucasvecchete*")" ]'
check "remove: the timers stopped, the units reloaded" \
    'grep -q -- "--user disable --now .*claude-switch-refresh.timer" "$T/systemctl.log" \
    && grep -q -- "--user disable --now .*claude-switch-watch.timer" "$T/systemctl.log" \
    && grep -qx -- "--user daemon-reload" "$T/systemctl.log"'
check "remove: its hooks are out of settings.json, the others and the rest stay" \
    'jq -e ". == {model: \"opus\", hooks: {Stop: [{hooks: [{type: \"command\", command: \"mine\"}]}]}}" "$gone/.claude/settings.json"'
check "remove: its keys and its skill are gone, the others' skills stay" \
    '[ ! -e "$gone/.claude/keybindings.json" ] && [ ! -e "$gone/.claude/skills/after-switch" ] && [ -d "$gone/.claude/skills/mine" ]'
check "remove: the accounts and the login stay" \
    '[ -f "$gone/.claude-accounts/work.json.kept" ] && grep -q live "$gone/.claude/.credentials.json"'
check "remove: says where the accounts are, and what Chrome keeps" \
    'grep -q "The accounts stay in $gone/.claude-accounts" "$T/out" && grep -q "chrome://extensions" "$T/out"'
check "remove: nothing about a service of root that isn't there" '! grep -q remove-root "$T/out"'
remove > "$T/out" 2>&1; rc=$?
check "remove: twice, nothing to do, said" '[ "$rc" -eq 0 ] && grep -qx "claude-switch is not installed." "$T/out"'
HOME=$gone "$INSTALL" > "$T/out" 2>&1; rc=$?
check "remove: an install after it puts everything back" '[ "$rc" -eq 0 ] && HOME=$gone "$INSTALL" --check'
HOME=$gone CLAUDE_SWITCH_SYSTEM=$T/checked "$INSTALL" --remove > "$T/out" 2>&1
check "remove: the service of root stays, and how to take it out is said" \
    'grep -q "sudo .* --remove-root" "$T/out" && [ -e "$CHECKED_SERVICE" ]'
: > "$T/systemctl.log"
HOME=$T/container FAKE_SYSTEMCTL_FAIL=1 "$INSTALL" --remove > "$T/out" 2>&1; rc=$?
check "remove: where no systemd runs for the user too" \
    '[ "$rc" -eq 0 ] && [ ! -e "$T/container/.local/bin/claude-switch" ] && ! grep -q disable "$T/systemctl.log"'
PATH=$T/plain:$(without jq) "$INSTALL" --remove > "$T/out" 2>&1; rc=$?
check "remove: without jq the hooks can't go, so nothing does, said" \
    '[ "$rc" -eq 1 ] && grep -q "needs jq" "$T/out" && [ -x "$HOME/.local/bin/claude-switch" ]'
"$INSTALL" --remove --check > "$T/out" 2>&1; rc=$?
check "--remove and --check together: usage" '[ "$rc" -eq 2 ]'

printf '%d passed, %d failed\n' "$passes" "$fails"
[ "$fails" -eq 0 ]
