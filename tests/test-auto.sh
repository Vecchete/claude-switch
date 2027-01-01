#!/usr/bin/env bash
# Usage: test-auto.sh SCRIPT USAGE_PY. Automatic switching on a scratch HOME: what list shows, auto on and off,
# the watch and the hook Claude Code runs, against a stand-in usage endpoint and gateway on this machine.
set -u
SCRIPT=$(readlink -f "$1")
USAGE_PY=$(readlink -f "$2")
HERE=$(dirname "$(readlink -f "$0")")
T=$(mktemp -d "${TMPDIR:-/tmp}/claude-switch-auto.XXXXXX")
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
export HOME=$T/home SHELL=/bin/bash TZ=UTC FAKE_STATE=$T FAKE_DESKTOP_LOG=$T/desktop.log \
    FAKE_SYSTEMCTL_LOG=$T/systemctl.log no_proxy=127.0.0.1
unset CLAUDE_CONFIG_DIR ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL CLAUDE_CODE_OAUTH_TOKEN \
    CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY ANTHROPIC_PROFILE http_proxy https_proxy \
    HTTP_PROXY HTTPS_PROXY CLAUDE_PID CLAUDE_CODE_SESSION_ATTENDED CLAUDE_SWITCH_ALONE XDG_RUNTIME_DIR
SHARE=$HOME/.local/share/claude-switch
STORE=$HOME/.claude-accounts
SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE" "$T/bin"
chmod 700 "$STORE"
# claude runs here only for a sign-in, which the stand-in makes with STUB_EMAIL and STUB_TOKEN. Any other call is
# logged.
printf '#!/bin/sh\necho "$*" >> %q\n' "$T/calls" > "$T/bin/claude-log"
cp "$HERE/stub-claude.sh" "$T/bin/claude"
export REAL_CLAUDE=$T/bin/claude-log
cp "$HERE/fake-systemctl.sh" "$T/bin/systemctl"
cp "$HERE/fake-notify.sh" "$T/bin/notify-send"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/../share/wake.sh" "$SHARE/wake.sh"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$T/bin/"* "$SHARE/usage.py" "$SHARE/wake.sh" "$SHARE/desktop.py"
export PATH=$T/bin:$PATH
# The hook entry of claude-switch's waiter, as auto on writes it at the start of each session and the end of each turn.
WAITER=$(jq -cn --arg command "$(printf %q "$SHARE/wake.sh")" '{hooks: [{type: "command", command: $command,
    asyncRewake: true, timeout: 604800}]}')
# The entries of EVENT that run the waiter. EVENT
waiters() { jq -c --arg event "$1" '[.hooks[$event][]? | select(any(.hooks[]?; .command | endswith("claude-switch/wake.sh")))]' "$SETTINGS"; }

printf '{}\n' > "$T/answers.json"
python3 -I "$HERE/fake-usage.py" "$T/port" "$T/answers.json" "$T/requests" &
for _ in $(seq 100); do [ -s "$T/port" ] && break; sleep 0.1; done
PORT=$(cat "$T/port")
export CLAUDE_SWITCH_ANTHROPIC_URL=http://127.0.0.1:$PORT
# A key counts as taken in at once here, but in the checks of that wait.
export CLAUDE_SWITCH_TAKE_IN_MS=0

fails=0 passes=0
check() {
    if eval "$2" >/dev/null 2>&1; then passes=$((passes + 1)); else fails=$((fails + 1)); printf 'FAIL %s\n' "$1"; fi
}
now() { date +%s%3N; }
iso() { date -u -d "@$(($1 / 1000))" +%Y-%m-%dT%H:%M:%S+00:00; }
DAY=86400000
# What the stand-in answers for PATH and TOKEN. PATH TOKEN STATUS BODY
answer() {
    jq --arg key "$1 $2" --argjson status "$3" --argjson body "$4" '.[$key] = [$status, $body]' "$T/answers.json" \
        > "$T/answers.tmp" && mv "$T/answers.tmp" "$T/answers.json"
}
# A usage answer: the week at PERCENT until MS, and a 5-hour window at WINDOW percent when given. PERCENT MS [WINDOW]
week() {
    jq -n --argjson used "$1" --arg resets "$(iso "$2")" --arg window "${3:-}" '{seven_day: {utilization: $used,
        resets_at: $resets}, limits: ([{kind: "weekly_all", percent: $used, resets_at: $resets}] + (if $window == ""
        then [] else [{kind: "session", percent: ($window | tonumber), resets_at: $resets}] end))}'
}
budget() {
    jq -n --argjson spend "$1" --arg resets "$(iso "$2")" '{info: {spend: $spend, max_budget: 25, budget_reset_at: $resets}}'
}
requests() { grep -c . "$T/requests" 2>/dev/null || true; }
live_access() { jq -r .claudeAiOauth.accessToken "$HOME/.claude/.credentials.json"; }
env_token() { jq -r '.env // {} | (.ANTHROPIC_AUTH_TOKEN // "") + (.ANTHROPIC_API_KEY // "")' "$SETTINGS" 2>/dev/null; }
marked() { "$SCRIPT" list 2>/dev/null | grep -qE "^\* $1 "; }
calls() { tr '\n' '|' < "$T/desktop.log" 2>/dev/null; }
reading() { jq -r "$2" "$STORE/.usage/$1.json"; }
# Makes the reading of STEM say its week reset a moment ago, as it does once its reset time passed.
week_passed() {
    jq --argjson past $(($(now) - 1000)) '.weekly.resets = $past | .at = $past - 1000' "$STORE/.usage/$1.json" > "$T/r" \
        && mv "$T/r" "$STORE/.usage/$1.json"
}
# A Claude Code session open here: this shell, with the start time /proc gives it.
open_session() {
    jq -n --argjson pid $$ --arg started "$(sed 's/.*) //' "/proc/$$/stat" | cut -d' ' -f20)" \
        '{pid: $pid, procStart: $started, kind: "interactive", status: "busy"}' > "$HOME/.claude/sessions/$$.json"
}
close_session() { rm -f "$HOME/.claude/sessions/$$.json"; }
# Runs the hook as Claude Code does, with the JSON on stdin. The exit status in RC, stderr in $T/err.
hook() {
    printf '%s' "$1" | "$SCRIPT" hook > "$T/out" 2> "$T/err"
    RC=$?
}
refused() { [ -f "$STORE/.usage/$1.refused.json" ]; }
# The reading of STEM as old as the last run of the timer, so the next watch reads it again.
stale() { jq '.at = 0' "$STORE/.usage/$1.json" > "$T/r" && mv "$T/r" "$STORE/.usage/$1.json"; }
# The last switch, a minute ago: a hook's session failed after it.
old_switch() { printf '%s\n' $(($(now) - 60000)) > "$STORE/.switched"; }
# Puts the machine on the account NAME by hand, then turns automatic switching on again without moving the machine, as
# the checks after it need: a switch by hand turns it off (Lucas, 2026-12-16), and auto on would go to the best account.
by_hand() { "$SCRIPT" "$1" > /dev/null 2>&1; : > "$STORE/.auto"; }
# The same, and the account FILE held by hand, as an earlier claude-switch held a switch by hand. NAME FILE
held_before() { by_hand "$1"; printf '%s\n' "$2" > "$STORE/.hold"; }

# A machine on a@example.com (Max, with a 5-hour window), with an Ultra account, a gateway key with a budget
# and an Anthropic API key kept beside it.
jq -n '{claudeAiOauth: {accessToken: "A-token", refreshToken: "A-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "a@example.com", accountUuid: "acct-a", organizationUuid: "org-a-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
jq -n '{name: "ultra", login: {claudeAiOauth: {accessToken: "U-token", refreshToken: "U-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_20x"}},
        oauthAccount: {emailAddress: "u@example.com", accountUuid: "acct-u", organizationUuid: "org-u-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_20x"}}' > "$STORE/u@example.com_org-u-00.json"
jq -n --arg base "http://127.0.0.1:$PORT/gw" '{kind: "key", name: "gw", env: {ANTHROPIC_AUTH_TOKEN: "G-secret",
        ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_gw.json"
jq -n '{kind: "key", name: "api", env: {ANTHROPIC_API_KEY: "K-secret"}}' > "$STORE/key_api.json"
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
# Beside other hooks, the hook and the waiter of a claude-switch installed elsewhere before, and the hook as Windows
# writes it.
WINDOWS_HOOK='{matcher: "rate_limit", hooks: [{type: "command", command: "C:\\Python\\pyw.exe",
    args: ["-3", "-I", "C:\\Users\\me\\.local\\share\\claude-switch\\claude-switch.py", "hook"]}]}'
jq -n '{env: {ENABLE_TOOL_SEARCH: "true"}, hooks: {Stop: [{hooks: [{type: "command", command: "other-stop"}]}],
        SessionStart: [{hooks: [{type: "command", command: "/old/place/claude-switch/wake.sh", asyncRewake: true}]}],
        StopFailure: [{matcher: "server_error", hooks: [{type: "command", command: "other-failure"}]},
            {matcher: "rate_limit", hooks: [{type: "command", command: "/old/place/claude-switch hook"}]},
            '"$WINDOWS_HOOK"']}}' > "$SETTINGS"
chmod 600 "$SETTINGS"
A=a@example.com_org-a-00 U=u@example.com_org-u-00
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
answer /key/info G-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"

# What each account has left, in list.
"$SCRIPT" list > "$T/out" 2>&1
check "list: the LEFT column" 'head -1 "$T/out" | grep -qE "UNTIL +LEFT$"'
check "list: the week of the active account" 'grep -E "^\* a@example.com " "$T/out" | grep -qE " 40% until [A-Z][a-z]{2} [0-9]{2}:[0-9]{2}$"'
check "list: the week of another account" 'grep -E "^  ultra " "$T/out" | grep -qE " 70% until "'
check "list: a gateway budget" 'grep -E "^  gw " "$T/out" | grep -q "\$21.80 until "'
check "list: an Anthropic API key is not readable" 'grep -E "^  api " "$T/out" | grep -qE " not readable$"'
check "list: says once why it is not readable" \
    '[ "$(grep -c "^The credit an Anthropic API key has left is not readable: the Billing page of the Claude Console shows it.$" "$T/out")" = 1 ]'
check "list prints no token" '! grep -qE "secret|-token" "$T/out"'
check "list: the readings are private" '[ "$(stat -c %a "$STORE/.usage")" = 700 ] && [ "$(stat -c %a "$STORE/.usage/$U.json")" = 600 ]'
rm -rf "$STORE/.usage"
CLAUDE_SWITCH_ANTHROPIC_URL=http://127.0.0.1:9 "$SCRIPT" list > "$T/out" 2>&1; rc=$?
check "list offline: still a list" '[ "$rc" -eq 0 ] && grep -E "^  ultra " "$T/out" | grep -qE " -$"'
rm -rf "$STORE/.usage"
printf 'q\n' | script -qfc "$SCRIPT" /dev/null > "$T/out" 2>&1
check "the prompt: what each account has left" 'grep -a "ultra" "$T/out" | grep -q "70% until "'
check "the prompt: says why an API key is not readable" 'grep -aq "The credit an Anthropic API key has left is not readable" "$T/out"'

# auto on: the flag, the hook, the timer, and the best account at once.
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: off at first" 'grep -q "Automatic switching is off" "$T/out"'
rm -f "$T/desktop.log"
FAKE_DESKTOP_SWITCH=3,0 "$SCRIPT" auto on > "$T/out" 2>&1; rc=$?
check "auto on: exit 0" '[ "$rc" -eq 0 ]'
check "auto on: the flag" '[ -f "$STORE/.auto" ]'
check "auto on: the key of /after-switch and its skill there before the sessions that need them" \
    '[ "$(jq -r ".bindings[] | select(.context == \"Chat\") | .bindings[\"ctrl+x ctrl+r\"]" "$HOME/.claude/keybindings.json")" = command:after-switch ] \
    && grep -q "claude-switch moved this machine" "$HOME/.claude/skills/after-switch/SKILL.md"'
check "auto on: one hook of claude-switch" '[ "$(jq "[.hooks.StopFailure[] | select(.hooks[0].command | endswith(\" hook\"))] | length" "$SETTINGS")" = 1 ]'
check "auto on: the hook as Windows writes it is replaced too" '[ "$(jq "[.hooks.StopFailure[] | select(.hooks[0].args)] | length" "$SETTINGS")" = 0 ]'
check "auto on: the hook runs this claude-switch" '[ "$(jq -r ".hooks.StopFailure[-1].hooks[0].command" "$SETTINGS")" = "$(printf %q "$SCRIPT") hook" ]'
check "auto on: in the background, waking the session" '[ "$(jq -r ".hooks.StopFailure[-1].hooks[0].asyncRewake" "$SETTINGS")" = true ]'
check "auto on: on the errors a switch can help" '[ "$(jq -r ".hooks.StopFailure[-1].matcher" "$SETTINGS")" = "rate_limit|billing_error|authentication_failed|oauth_org_not_allowed|account_on_hold|unknown" ]'
check "auto on: the other hooks stay" '[ "$(jq -r ".hooks.Stop[0].hooks[0].command, .hooks.StopFailure[0].hooks[0].command" "$SETTINGS" | tr "\n" " ")" = "other-stop other-failure " ]'
check "auto on: the waiter at the start of each session, in the background, for a week, waking it" '[ "$(waiters SessionStart)" = "[$WAITER]" ]'
check "auto on: and at the end of each turn, after the other hooks" '[ "$(waiters Stop)" = "[$WAITER]" ] && [ "$(jq -c ".hooks.Stop[-1]" "$SETTINGS")" = "$WAITER" ]'
check "auto on: the rest of settings stays" '[ "$(jq -r .env.ENABLE_TOOL_SEARCH "$SETTINGS")" = true ] && [ "$(stat -c %a "$SETTINGS")" = 600 ]'
# Yep Anywhere has Claude Code wait out a limit inside its request, on the account it went out on: the turn never ended,
# and the hook never ran (2026-12-23).
limit_wait() { jq -r '.env.CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS // "none"' "$SETTINGS"; }
check "auto on: no request waits out a limit, in a program that has Claude Code do so" '[ "$(limit_wait)" = 60000 ]'
check "auto on: the watch timer" 'grep -qx -- "--user enable --now claude-switch-watch.timer" "$T/systemctl.log"'
check "auto on: to Ultra, the best" '[ "$(live_access)" = U-token ] && grep -q "Switched to ultra: ultra is the best account with room." "$T/out"'
check "auto on: Desktop restarted without a question" '[ "$(calls)" = "switch acct-u|quit|switch acct-u|start|" ]'
check "auto on: a notification" 'grep -q "Switched to ultra" "$T/notify"'
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" auto on > "$T/out" 2>&1
check "auto on again: settings unchanged" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
check "auto on again: stays" 'grep -q "It stays on ultra, the best account with room." "$T/out"'
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: says it's on, and the best" 'grep -q "Automatic switching is on" "$T/out" && grep -q "The best account with room now is ultra." "$T/out"'
check "auto: no warning while the hooks are there" '! grep -q "lost the" "$T/out"'
# The waiter's hooks taken out, as an older claude-switch left settings.json: said, and the next watch puts them back,
# beside the hook of the limits, with a session open or not: where Claude Code keeps no record of its sessions, in
# some containers, only a waiter shows one is open. Taken out with that hook, by hand, they stay out.
jq '.hooks.SessionStart = [] | .hooks.Stop |= map(select(any(.hooks[]?; .command | endswith("claude-switch/wake.sh")) | not))' \
    "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: says the waiter's hooks are gone" 'grep -q "lost the hooks that hand /after-switch to each session: claude-switch auto on puts them back." "$T/out"'
# A reading as old as the last run of the timer, which a watch that went on would read again.
stale "$U"
before=$(requests) LIVE=$(live_access)
"$SCRIPT" watch > "$T/out" 2>&1; rc=$?
check "watch, no session: puts the waiter's hooks of an older claude-switch back, and reads nothing" \
    '[ "$rc" -eq 0 ] && [ ! -s "$T/out" ] && [ "$(waiters SessionStart)" = "[$WAITER]" ] && [ "$(waiters Stop)" = "[$WAITER]" ] \
    && [ "$(jq -r ".hooks.Stop[0].hooks[0].command" "$SETTINGS")" = other-stop ] && [ "$(requests)" = "$before" ] \
    && [ "$(live_access)" = "$LIVE" ]'
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" watch > "$T/out" 2>&1
check "watch, no session: leaves settings.json alone once they're there" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
# An older claude-switch wrote no such wait: the next watch does, and leaves one of the user's as it is.
jq 'del(.env.CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS)' "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: the wait at a limit an older claude-switch didn't write" '[ "$(limit_wait)" = 60000 ]'
jq '.env.CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS = "21600000" | .hooks.StopFailure[-1].matcher = "rate_limit"' \
    "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: a wait of the user's stays where the hooks of an older claude-switch are written again" \
    '[ "$(limit_wait)" = 21600000 ] && [ "$(jq -r ".hooks.StopFailure[-1].matcher" "$SETTINGS")" != rate_limit ]'
cp -a "$HOME" "$T/off-home"
HOME=$T/off-home "$SCRIPT" auto off > "$T/out" 2>&1
check "auto off: a wait of the user's stays too" \
    '[ "$(jq -r .env.CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS "$T/off-home/.claude/settings.json")" = 21600000 ]'
rm -rf "$T/off-home"
jq '.env.CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS = "60000"' "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
jq '.hooks.SessionStart = [] | .hooks.Stop |= map(select(any(.hooks[]?; .command | endswith("claude-switch/wake.sh")) | not))' \
    "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
open_session
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: puts the waiter's hooks of an older claude-switch back" '[ "$(waiters SessionStart)" = "[$WAITER]" ] && [ "$(waiters Stop)" = "[$WAITER]" ] && [ "$(jq -r ".hooks.Stop[0].hooks[0].command" "$SETTINGS")" = other-stop ]'
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: leaves settings.json alone once they're there" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
jq '.hooks.SessionStart = [] | .hooks.Stop |= map(select(any(.hooks[]?; .command | endswith("claude-switch/wake.sh")) | not))
    | .hooks.StopFailure |= map(select(any(.hooks[]?; .command | endswith(" hook")) | not))' "$SETTINGS" > "$T/s" \
    && cat "$T/s" > "$SETTINGS"
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: nothing written where the hook of the limits was taken out too" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
close_session
"$SCRIPT" watch > "$T/out" 2>&1
check "watch, no session: nothing written there either" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
"$SCRIPT" auto on > "$T/out" 2>&1
check "auto on: puts all three back" '[ "$(waiters SessionStart)" = "[$WAITER]" ] && [ "$(waiters Stop)" = "[$WAITER]" ] && [ "$(jq "[.hooks.StopFailure[] | select(.hooks[0].command | endswith(\" hook\"))] | length" "$SETTINGS")" = 1 ]'

# The watch: nothing without an open session, then the best account with room.
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
stale "$U"
before=$(requests)
"$SCRIPT" watch > "$T/out" 2>&1; rc=$?
check "watch, no session: nothing read" '[ "$rc" -eq 0 ] && [ "$(requests)" = "$before" ] && [ "$(live_access)" = U-token ]'
# A program that runs sessions as other users, whose records this user can't read, says one is open: the rest as
# watch does. In a copy of this home, which this suite goes on without.
cp -a "$HOME" "$T/open-home"
HOME=$T/open-home "$SCRIPT" watch --open > "$T/out" 2>&1; rc=$?
check "watch --open: a session the caller vouches for, then the best account with room" \
    '[ "$rc" -eq 0 ] && [ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$T/open-home/.claude/settings.json")" = G-secret ] \
    && grep -qE "^Switched to gw: ultra reached its weekly limit, until " "$T/out"'
HOME=$T/open-home "$SCRIPT" watch --opened > "$T/out" 2>&1; rc=$?
check "watch with another option: refused" '[ "$rc" -ne 0 ] && grep -q "Usage: claude-switch watch \[--open\]" "$T/out"'
rm -rf "$T/open-home"
open_session
rm -f "$T/desktop.log"
stale "$U"
"$SCRIPT" watch > "$T/out" 2>&1; rc=$?
check "watch: a full week goes to the next rank, a key" '[ "$rc" -eq 0 ] && [ "$(env_token)" = G-secret ]'
check "watch: says why" 'grep -qE "^Switched to gw: ultra reached its weekly limit, until " "$T/out"'
check "watch: a key leaves Desktop alone" '[ ! -s "$T/desktop.log" ]'
before=$(requests)
# The log past 1 MB keeps its last lines.
yes "$(printf '%0600d' 0)" | head -n 2200 > "$STORE/.auto.log"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: on the best already, nothing to say" '[ ! -s "$T/out" ] && marked gw'
check "watch: a log past 1 MB keeps its last lines" '[ "$(grep -c "^0" "$STORE/.auto.log")" = 2000 ]'
stale "$U"
before=$(requests)
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: a full week is read again, as a limit reset can give it back" \
    'tail -n +$((before + 1)) "$T/requests" | grep -q U-token && [ ! -s "$T/out" ] && marked gw'
jq --argjson at $(($(now) - 250000)) '.at = $at' "$STORE/.usage/key_gw.json" > "$T/r" && mv "$T/r" "$STORE/.usage/key_gw.json"
before=$(requests)
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: what the last run read is read again" 'tail -n +$((before + 1)) "$T/requests" | grep -q G-secret'
answer /api/oauth/usage U-token 200 "$(week 5 $(($(now) + 7 * DAY)))"
week_passed "$U"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: back to Ultra once its week reset" '[ "$(live_access)" = U-token ] && [ -z "$(env_token)" ] && marked ultra'

# The sessions a limit stopped before go on, through their waiter: after the watch moved the machine to a key, where no
# Remote Control comes back, and once the account in use has room again without a switch (Lucas, 2026-12-23: "I want that
# claude-switch switch the long live token as well"). The session is this shell.
export CLAUDE_SWITCH_REMOTE_SETTLE=0.5
WAITS=$STORE/.wake/$$-$(sed 's/.*) //' "/proc/$$/stat" | cut -d' ' -f20)
# Its last turn stopped at a limit an hour ago, and its waiter waits.
stopped_session() {
    mkdir -p "$STORE/.wake" "$HOME/.claude/projects/-work"
    open_session
    jq --arg id 00000000-0000-4000-8000-000000000001 '. + {sessionId: $id, status: "idle"}' "$HOME/.claude/sessions/$$.json" \
        > "$T/session" && mv "$T/session" "$HOME/.claude/sessions/$$.json"
    jq -cn --arg at "$(date -u -d "1 hour ago" +%Y-%m-%dT%H:%M:%S.000Z)" '{type: "assistant", timestamp: $at,
        isApiErrorMessage: true, error: "rate_limit", message: {content: [{type: "text", text: "You have hit your limit"}]}}' \
        > "$HOME/.claude/projects/-work/00000000-0000-4000-8000-000000000001.jsonl"
    rm -f "$WAITS.fifo"
    mkfifo "$WAITS.fifo"
    exec 8<> "$WAITS.fifo"
    jq -n --argjson pid $$ --arg start "${WAITS##*-}" '{pid: $pid, start: $start}' > "$WAITS.json"
}
# True once the waiter was handed /after-switch, within SECONDS: the session starts a turn then. SECONDS
handed() {
    local words=""
    IFS= read -r -d '' -t "$1" words <&8
    [[ $words == tell$'\n'*"carry on with that work now"* ]] || return 1
    jq --argjson at "$(now)" '.statusUpdatedAt = $at' "$HOME/.claude/sessions/$$.json" > "$T/session" \
        && mv "$T/session" "$HOME/.claude/sessions/$$.json"
}
# Waits for the end of claude-switch remote, which the switch and the watch leave in the background.
settled() { for _ in $(seq 100); do [ -e "$STORE/.remote.json" ] || return 0; sleep 0.1; done; return 1; }
stopped_session
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: the account has room again, the session its limit stopped goes on" 'handed 15 && marked ultra && [ ! -s "$T/out" ]'
check "watch: done with it once it started a turn" settled
check "watch: that wake noted" '[ "$(grep -c . "$STORE/.woken/00000000-0000-4000-8000-000000000001")" = 1 ]'
stopped_session
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
stale "$U"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: moved to a key, the session the limit stopped before goes on there" 'marked gw && handed 15'
check "watch: done with it there too, told once" 'settled && ! handed 1'
rm -f "$WAITS".* "$HOME/.claude/projects/-work/"*.jsonl
exec 8<&-
answer /api/oauth/usage U-token 200 "$(week 5 $(($(now) + 7 * DAY)))"
stale "$U"
open_session
"$SCRIPT" watch > /dev/null 2>&1
check "watch: on Ultra again" 'marked ultra'

# A switch typed by hand turns automatic switching off, and says so (Lucas, 2026-12-16: "when a provider is manually
# selected by the auto rotate should be disabled"). auto on goes back to the first account with room at once.
old_switch
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "by hand: switched" 'marked a@example.com'
check "by hand: automatic switching off, and said, nothing held" '[ ! -e "$STORE/.auto" ] && [ ! -e "$STORE/.hold" ] \
    && grep -qx "Automatic switching is off now, since you chose a@example.com yourself: claude-switch auto on turns it on again." "$T/out"'
check "by hand: the time of the switch, for the hook" '[ "$(cat "$STORE/.switched")" -gt $(($(now) - 30000)) ]'
check "by hand: the hook and the timer go" '! jq -e ".hooks.StopFailure[]? | select(.hooks[0].command | endswith(\" hook\"))" \
    "$SETTINGS" >/dev/null && [ "$(tail -n 1 "$T/systemctl.log")" = "--user disable --now claude-switch-watch.timer" ]'
answer /api/oauth/usage A-token 200 "$(week 100 $(($(now) + 3 * DAY)) 10)"
stale "$A"
"$SCRIPT" watch > "$T/out" 2>&1
check "by hand: the machine stays, also once that account runs out" 'marked a@example.com && [ ! -s "$T/out" ]'
"$SCRIPT" auto on > "$T/out" 2>&1
check "by hand: auto on goes to the first account with room at once" 'marked ultra && grep -q "^Switched to ultra: " "$T/out"'
# A hold an earlier claude-switch made with automatic switching on keeps its account while that has room, and goes once
# it runs out.
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
stale "$A"
held_before a@example.com "$A.json"
"$SCRIPT" watch > "$T/out" 2>&1
check "held before: the watch keeps it" 'marked a@example.com && [ ! -s "$T/out" ] && [ -f "$STORE/.hold" ]'
answer /api/oauth/usage A-token 200 "$(week 100 $(($(now) + 3 * DAY)) 10)"
stale "$A"
"$SCRIPT" watch > "$T/out" 2>&1
check "held before: let go once it runs out" 'marked ultra && [ ! -e "$STORE/.hold" ]'
"$SCRIPT" auto on > /dev/null 2>&1

# Nothing has room: the machine stays, one notification a day.
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
week_passed "$U"
answer /key/info G-secret 200 "$(budget 25.5 $(($(now) + 10 * DAY)))"
stale key_gw
"$SHARE/usage.py" refuse "$STORE/key_api.json" billing_error >/dev/null
: > "$T/notify"
"$SCRIPT" watch > "$T/out" 2>&1; rc=$?
check "nothing has room: stays" '[ "$rc" -eq 0 ] && marked ultra'
check "nothing has room: a notification" 'grep -q "No Claude account has room" "$T/notify"'
check "nothing has room: says which comes back first" 'grep -q "The first to have room again: api" "$T/notify"'
"$SCRIPT" watch > "$T/out" 2>&1
check "nothing has room: once a day" '[ "$(grep -c "No Claude account" "$T/notify")" = 1 ]'

# The hook: a session meets the limit of the active account.
rm -f "$STORE/.usage"/*.refused.json
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
answer /key/info G-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
rm -rf "$STORE/.usage"
"$SCRIPT" watch > /dev/null 2>&1
check "hook setup: on Ultra" 'marked ultra'
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
# A log past 1 MB, cut before the hook writes to it.
yes "$(printf '%0600d' 0)" | head -n 2200 > "$STORE/.auto.log"
old_switch
FAILED_AT=$(now)
ANTHROPIC_AUTH_TOKEN=from-the-session CLAUDE_CODE_OAUTH_TOKEN=from-the-session \
    hook '{"session_id": "s1", "hook_event_name": "StopFailure", "error": "rate_limit", "last_assistant_message": "You'"'"'ve hit your weekly limit"}'
check "hook: exit 2 wakes the session" '[ "$RC" -eq 2 ]'
check "hook: the account that stopped is refused until its week resets" 'refused "$U" && [ "$(jq -r .until "$STORE/.usage/$U.refused.json")" -gt $(($(now) + DAY)) ]'
check "hook: the next account is live" '[ "$(env_token)" = G-secret ]'
check "hook: one sentence for Claude" '[ "$(grep -c . "$T/err")" = 1 ] && grep -qE "^claude-switch moved this machine to gw: ultra reached its weekly limit, until .*\. The request that failed can go out again now: carry on with the task where it stopped\.$" "$T/err"'
check "hook: nothing on stdout" '[ ! -s "$T/out" ]'
check "hook: claude-switch said the rest in its log" 'grep -q "Switched to gw, a gateway key" "$STORE/.auto.log"'
check "hook: a log past 1 MB keeps its last lines" '[ "$(grep -c "^0" "$STORE/.auto.log")" = 2000 ]'
check "hook: a wake counted" '[ "$(grep -c . "$STORE/.woken/s1")" = 1 ]'

# A run of claude -p, or one a program gives a single prompt, ends on the error of its turn, and kills the hook it has
# just started: the machine moves on for the next run all the same. The store is held for longer than the run lasts, so
# its hook can't be done before. In a session that goes on, the hook wakes it.
limit='{"session_id": "p1", "hook_event_name": "StopFailure", "error": "rate_limit", "last_assistant_message": "You'"'"'ve hit your weekly limit"}'
# Waits until another run holds the store.
held() { for _ in $(seq 100); do flock -n "$STORE/.lock" true || return 0; sleep 0.05; done; }
at_the_limit() {
    by_hand ultra
    old_switch
    rm -f "$STORE/.usage"/*.refused.json
}
for run in "-p question" "-p --output-format stream-json question" "-p --input-format stream-json"; do
    at_the_limit
    flock "$STORE/.lock" sleep 3 &
    held
    HOOK="$(printf %q "$SCRIPT") hook" python3 -I "$HERE/fake-one-prompt.py" $run <<< "$limit"
    check "hook: claude $run ended before its hook was done" '[ "$(live_access)" = U-token ] && [ -z "$(env_token)" ]'
    for _ in $(seq 100); do [ "$(env_token)" = G-secret ] && break; sleep 0.1; done
    check "hook: claude $run ended with its hook, and the machine moved on all the same" '[ "$(env_token)" = G-secret ] && refused "$U"'
    wait $!
done
for options in "" --include-partial-messages; do
    at_the_limit
    python3 -I -c 'import time; time.sleep(60)' -p --input-format stream-json $options &
    STREAMS=$!
    CLAUDE_PID=$STREAMS CLAUDE_CODE_SESSION_ATTENDED=0 hook "${limit/p1/streams$options}"
    check "hook: a session that goes on with the messages a program streams in is woken $options" \
        '[ "$RC" -eq 2 ] && [ ! -s "$T/out" ] && [ "$(grep -c . "$T/err")" = 1 ] && grep -q "^claude-switch moved this machine to gw: " "$T/err"'
    kill "$STREAMS"
done
# Nothing to say to a session no switch helps: what claude-switch says of it is for its log.
at_the_limit
CLAUDE_PID=$$ CLAUDE_CODE_SESSION_ATTENDED=0 hook "${limit/rate_limit/overloaded}"
check "hook: no word for a session nothing moved for" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ] && marked ultra'
mv "$STORE" "$STORE.aside"
: > "$STORE"
CLAUDE_PID=$$ CLAUDE_CODE_SESSION_ATTENDED=0 hook "$limit"
rm "$STORE"
mv "$STORE.aside" "$STORE"
check "hook: nor what goes wrong before that log is open" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ]'
at_the_limit
CLAUDE_PID=$$ CLAUDE_CODE_SESSION_ATTENDED=0 hook "${limit/p1/s1}"

# A second session failed before that switch: it only has to send its request again.
printf '{"type":"assistant","isApiErrorMessage":true,"timestamp":"%s"}\n' "$(date -u -d "@$((FAILED_AT / 1000 - 5))" +%Y-%m-%dT%H:%M:%S.000Z)" \
    > "$T/transcript.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s2", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
check "a second session: woken" '[ "$RC" -eq 2 ] && grep -q "has moved this machine to gw since the request went out" "$T/err"'
check "a second session: the new account isn't refused for it" '! refused key_gw && [ "$(env_token)" = G-secret ]'
# A request under way at the switch, which failed after it: its limit is the one of the account it went out on. Claude
# Code is writing the last line of the transcript.
SWITCHED_AT=$(cat "$STORE/.switched")
stamp() { printf '%s.%03dZ\n' "$(date -u -d "@$(($1 / 1000))" +%Y-%m-%dT%H:%M:%S)" $(($1 % 1000)); }
printf '{"type":"api-request","timestamp":"%s"}\n{"type":"assistant","isApiErrorMessage":true,"timestamp":"%s"}\n{"type":"system","timestamp":"%s"}\n' \
    "$(stamp $((SWITCHED_AT - 400)))" "$(stamp $((SWITCHED_AT + 600)))" "$(stamp $((SWITCHED_AT + 600)))" > "$T/transcript.jsonl"
printf '{"type":"assistant","isApiErr' >> "$T/transcript.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s2b", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
check "a request under way at the switch: woken, the new account not refused for it" \
    '[ "$RC" -eq 2 ] && ! refused key_gw && grep -q "has moved this machine to gw since the request went out" "$T/err"'
# Its subagents' requests failed with it, and each runs the hook too: one wake for them all, and 3 in 10 minutes left.
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s2b", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
check "a request of the same session that went out before it was woken: not woken again" \
    '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ] && [ "$(grep -c . "$STORE/.woken/s2b")" = 1 ]'
# Its session waits at the menu Claude Code opens in a terminal at a limit that resets more than 24 hours later, where
# nothing can press a key here: the notification says so. The switch before was done with the session already.
: > "$T/notify"
open_session
jq '. + {sessionId: "00000000-0000-4000-8000-00000000002c", status: "waiting", waitingFor: "dialog open", name: "at the menu"}' "$HOME/.claude/sessions/$$.json" \
    > "$T/session" && mv "$T/session" "$HOME/.claude/sessions/$$.json"
mkdir -p "$HOME/.claude/projects/-work"
head -n 3 "$T/transcript.jsonl" | jq -c 'if .isApiErrorMessage then .error = "rate_limit" else . end' > "$HOME/.claude/projects/-work/00000000-0000-4000-8000-00000000002c.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "00000000-0000-4000-8000-00000000002c", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
for _ in $(seq 100); do grep -q "menu is open" "$T/notify" && break; sleep 0.1; done
check "a session at the menu of a limit, out of reach: woken, and named once" \
    '[ "$RC" -eq 2 ] && [ "$(grep -c "A usage limit.s menu is open in at the menu" "$T/notify")" = 1 ]'
# At its prompt, Claude Code can hold the turn the words of the hook start. Nothing can press a key here, so the
# notification says so.
jq '. + {sessionId: "00000000-0000-4000-8000-00000000002d", status: "idle", name: "held at its prompt"} | del(.waitingFor)' \
    "$HOME/.claude/sessions/$$.json" > "$T/session" && mv "$T/session" "$HOME/.claude/sessions/$$.json"
{
    head -n 3 "$T/transcript.jsonl" | jq -c 'if .isApiErrorMessage then .error = "rate_limit" else . end'
    printf '{"type":"user","timestamp":"%s","origin":{"kind":"task-notification"},"message":{"role":"user","content":"Stop hook feedback"}}\n' \
        "$(stamp $((SWITCHED_AT + 700)))"
} > "$HOME/.claude/projects/-work/00000000-0000-4000-8000-00000000002d.jsonl"
CLAUDE_SWITCH_REMOTE_SETTLE=1 CLAUDE_SWITCH_REMOTE_HOLD=1 \
    hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "00000000-0000-4000-8000-00000000002d", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
for _ in $(seq 150); do grep -q "limit stopped held" "$T/notify" && break; sleep 0.1; done
check "a session that Claude Code holds at its prompt, out of reach: woken, and named once" \
    '[ "$RC" -eq 2 ] && [ "$(grep -c "A usage limit stopped held at its prompt" "$T/notify")" = 1 ]'
rm -rf "$HOME/.claude/projects/-work"
open_session
# The date of Ubuntu 26.04 gives 690 for 69 ms, which put a request that went out 300 ms before the switch after it.
cp "$HERE/fake-date.sh" "$T/bin/date"
SECOND=$(($(now) / 1000 - 5))
printf '%s369\n' "$SECOND" > "$STORE/.switched"
printf '{"type":"api-request","timestamp":"%s"}\n{"type":"assistant","isApiErrorMessage":true,"timestamp":"%s"}\n' \
    "$(stamp "${SECOND}069")" "$(stamp "${SECOND}969")" > "$T/transcript.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s2c", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
check "a request right before the switch, in the first 100 ms of a second: the new account not refused for it" \
    '[ "$RC" -eq 2 ] && ! refused key_gw && grep -q "has moved this machine to gw since the request went out" "$T/err"'
rm "$T/bin/date"
# A transcript whose last API error is an hour old doesn't say when this one failed.
printf '{"type":"assistant","isApiErrorMessage":true,"timestamp":"%s"}\n{"type":"user"}\n' \
    "$(date -u -d "1 hour ago" +%Y-%m-%dT%H:%M:%S.000Z)" > "$T/transcript.jsonl"
answer /key/info G-secret 200 "$(budget 25.5 $(($(now) + 10 * DAY)))"
old_switch
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s2", error: "unknown", last_assistant_message: "Budget has been exceeded!", transcript_path: $path}')"
check "an old error in the transcript: this failure still refuses" '[ "$RC" -eq 2 ] && refused key_gw'
rm -f "$STORE/.usage/key_gw.refused.json"
answer /key/info G-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"
by_hand gw

# A gateway's budget comes back as an unknown error.
hook '{"session_id": "s3", "error": "unknown", "last_assistant_message": "API Error: 500 something else"}'
check "unknown error: nothing" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ] && ! refused key_gw'
answer /key/info G-secret 200 "$(budget 25.5 $(($(now) + 10 * DAY)))"
old_switch
# Claude Code takes in a key once settings.json rested, 1.0 to 1.31 s after its last write with 2.1.358. Until then a
# session asks the key it had: one woken 0.3 s after the switch met the spent budget again, which passed for the
# limit of the account the machine went to. Nothing had room any more, and the session stayed stopped (2027-01-01).
unset CLAUDE_SWITCH_TAKE_IN_MS
hook '{"session_id": "s3", "error": "unknown", "last_assistant_message": "API Error: 422 Budget has been exceeded! Key=me Current cost: 25.5"}'
WROTE=$(python3 -c 'import os, sys; print(os.stat(sys.argv[1]).st_mtime_ns // 1000000)' "$SETTINGS")
check "a spent budget: refused until it resets" '[ "$RC" -eq 2 ] && refused key_gw && [ "$(jq -r .until "$STORE/.usage/key_gw.refused.json")" -gt $(($(now) + 9 * DAY)) ]'
check "a spent budget: the next key" '[ "$(env_token)" = K-secret ]'
check "a spent budget: woken once the session took in the next key" '[ "$(tail -n 1 "$STORE/.woken/s3")" -ge $((WROTE + 1500)) ]'
printf '{"type":"api-request","timestamp":"%s"}\n{"type":"assistant","isApiErrorMessage":true,"timestamp":"%s"}\n' \
    "$(stamp $((WROTE + 900)))" "$(stamp $((WROTE + 950)))" > "$T/transcript.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s3b", error: "unknown", last_assistant_message: "Budget has been exceeded!", transcript_path: $path}')"
check "a request right after the switch, on the key left: woken, the next key not refused for it" \
    '[ "$RC" -eq 2 ] && ! refused key_api && [ "$(env_token)" = K-secret ] && grep -q "has moved this machine to api since the request went out" "$T/err"'
export CLAUDE_SWITCH_TAKE_IN_MS=0
rm -f "$T/desktop.log"
old_switch
FAKE_DESKTOP_SWITCH=3,0 hook '{"session_id": "s4", "error": "billing_error", "last_assistant_message": "Credit balance is too low"}'
check "no credit: refused" '[ "$RC" -eq 2 ] && refused key_api && grep -q "api ran out of credit" "$T/err"'
check "no credit: on to the plan with a window" '[ "$(live_access)" = A-token ] && [ -z "$(env_token)" ]'
check "no credit: Desktop follows without a question" '[ "$(calls)" = "switch acct-a|quit|switch acct-a|start|inside|" ]'
"$SCRIPT" list > "$T/out" 2>&1
check "list: a refused API key says until when, and no note" \
    'grep -E "^  api " "$T/out" | grep -q " refused until " && ! grep -q "not readable" "$T/out"'
cp "$STORE/.usage/key_api.refused.json" "$T/api.refused"
printf 'K-secret\n' | "$SCRIPT" key renew api > "$T/out" 2>&1
check "no credit: a new key ends the wait" '! refused key_api'
cp "$T/api.refused" "$STORE/.usage/key_api.refused.json"

# Nothing left: no wake, Claude Code waits for the reset itself.
answer /api/oauth/usage A-token 200 "$(week 100 $(($(now) + 3 * DAY)) 10)"
old_switch
hook '{"session_id": "s5", "error": "rate_limit", "last_assistant_message": "x"}'
check "nothing left: no wake" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ]'

# A session every account refuses isn't woken more than 3 times in 10 minutes.
rm -f "$STORE/.usage"/*.refused.json
rm -rf "$STORE/.usage"
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
mkdir -p "$STORE/.woken"
for _ in 1 2 3; do now >> "$STORE/.woken/s6"; done
hook '{"session_id": "s6", "error": "rate_limit", "last_assistant_message": "x"}'
check "3 wakes in 10 minutes: no fourth" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ]'

# Not logged in: the session found no credential, so the API key never went out, as with a key Claude Code hasn't
# approved or whose approval a session wrote over. It is approved again and the session woken, never refused.
by_hand api
jq '.customApiKeyResponses = {approved: [], rejected: ["K-secret"]}' "$HOME/.claude.json" > "$T/c" && mv "$T/c" "$HOME/.claude.json"
old_switch
hook '{"session_id": "s10", "error": "authentication_failed", "last_assistant_message": "Not logged in · Please run /login"}'
check "not logged in on an API key: woken" \
    '[ "$RC" -eq 2 ] && grep -q "^claude-switch let Claude Code use the key api\. The request that failed can go out again now" "$T/err"'
check "not logged in on an API key: not refused, the machine stays on it" '! refused key_api && [ "$(env_token)" = K-secret ]'
check "not logged in on an API key: approved again" \
    'jq -e ".customApiKeyResponses | (.approved | index([\"K-secret\"]) != null) and (.rejected | index([\"K-secret\"]) == null)" "$HOME/.claude.json"'
# A gateway names the key it refused. One other than the active key failed before the session took in a switch: that
# key is refused, the active account isn't.
jq -n --arg base "http://127.0.0.1:$PORT/spent" '{kind: "key", name: "spent", env: {ANTHROPIC_AUTH_TOKEN: "S-secret-m2Kp",
        ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_spent.json"
chmod 600 "$STORE/key_spent.json"
SPENT='{"session_id": "s11", "error": "unknown", "last_assistant_message": "API Error: 422 Budget has been exceeded! Key=team (sk-...m2Kp) Current cost: 500.0, Max budget: 500.0"}'
old_switch
hook "$SPENT"
check "a budget another key spent: woken" \
    '[ "$RC" -eq 2 ] && grep -q "^The request went out with a key this machine had left: claude-switch has it on api\." "$T/err"'
check "a budget another key spent: the active key isn't refused" '! refused key_api && [ "$(env_token)" = K-secret ]'
check "a budget another key spent: that key is refused" 'refused key_spent'
rm -f "$STORE/.usage/key_spent.refused.json"
by_hand spent
old_switch
hook "$(jq -c '.session_id = "s12"' <<< "$SPENT")"
check "a budget the active key spent: refused, the machine moves on" \
    '[ "$RC" -eq 2 ] && refused key_spent && [ "$(env_token)" != S-secret-m2Kp ]'
# On a claude.ai account, Not logged in is about its sign-in: refused as before.
by_hand a@example.com
old_switch
hook '{"session_id": "s13", "error": "authentication_failed", "last_assistant_message": "Not logged in · Please run /login"}'
check "not logged in on a claude.ai account: refused" 'refused "$A"'
rm -f "$STORE/key_spent.json" "$STORE/.usage/key_spent.json" "$STORE/.usage"/*.refused.json
by_hand a@example.com
# A proxy key another tool wrote in settings.json, kept by no account, spent: kept first, then refused like any key,
# so it doesn't hold the machine.
jq --arg base "http://127.0.0.1:$PORT/proxy" '.env += {ANTHROPIC_AUTH_TOKEN: "P-secret-wxyz", ANTHROPIC_BASE_URL: $base}' \
    "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
old_switch
hook '{"session_id": "s14", "error": "unknown", "last_assistant_message": "API Error: 422 Budget has been exceeded! Key=team (sk-...wxyz) Current cost: 500.0, Max budget: 500.0"}'
check "an unkept proxy key: kept as an account" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$STORE/key_127.0.0.1.json")" = P-secret-wxyz ]'
check "an unkept proxy key: refused, the machine moves on, the session woken" \
    '[ "$RC" -eq 2 ] && refused key_127.0.0.1 && [ "$(env_token)" != P-secret-wxyz ]'
rm -f "$STORE/key_127.0.0.1.json" "$STORE/.usage/key_127.0.0.1.json" "$STORE/.usage"/*.refused.json
by_hand a@example.com
# An account Anthropic put on hold, or whose organization turned Claude Code off for subscriptions, takes no request: the
# machine moves on, and comes back a day later at the earliest.
for error in account_on_hold oauth_org_not_allowed; do
    old_switch
    hook "{\"session_id\": \"s15-$error\", \"error\": \"$error\", \"last_assistant_message\": \"x\"}"
    check "hook, $error: the account refused for a day, the machine moves on, the session woken" \
        '[ "$RC" -eq 2 ] && ! marked a@example.com && [ "$(jq -r .reason "$STORE/.usage/$A.refused.json")" = "$error" ] \
        && [ "$(jq -r .until "$STORE/.usage/$A.refused.json")" -gt $(($(now) + DAY - 60000)) ]'
    rm -f "$STORE/.usage"/*.refused.json
    by_hand a@example.com
done
# The sign-in ended while the machine was on it. Claude Code empties both tokens as Anthropic refuses to renew them, before
# it runs the hook, and ~/.claude.json goes on naming the account.
sign_in_ends() {
    jq '.claudeAiOauth += {accessToken: "", refreshToken: "", expiresAt: 0}' "$HOME/.claude/.credentials.json" > "$T/c" \
        && mv "$T/c" "$HOME/.claude/.credentials.json"
}
EXPIRED='{"session_id": "s16", "error": "authentication_failed", "last_assistant_message": "Login expired · Please run /login"}'
cp "$STORE/$A.json" "$T/a.json"
sign_in_ends
old_switch
: > "$T/notify"
hook "$EXPIRED"
check "an ended sign-in: the machine moves on, the session woken" \
    '[ "$RC" -eq 2 ] && [ -n "$(live_access)$(env_token)" ] && ! marked a@example.com \
    && grep -qE "^claude-switch moved this machine to .*: a@example.com is signed out\. The request that failed" "$T/err"'
check "an ended sign-in: the account is signed out, with no wait of an hour" 'jq -e .dead "$STORE/$A.json" && ! refused "$A"'
check "an ended sign-in: said on the desktop, once" '[ "$(grep -c "Claude account a@example.com is signed out" "$T/notify")" = 1 ]'
"$SCRIPT" a@example.com > "$T/out" 2>&1; rc=$?
check "an ended sign-in: no switch goes back to it" '[ "$rc" -ne 0 ] && grep -q "^claude-switch: a@example.com was signed out, nothing changed" "$T/out"'
# Without automatic switching, or with no other account with room, it stays the account in use, and nothing puts the login
# kept here back, which Anthropic refused too.
cp "$T/a.json" "$STORE/$A.json"
by_hand a@example.com
sign_in_ends
rm -f "$STORE/.auto"
"$SCRIPT" list > "$T/out" 2>&1
check "an ended sign-in: the list marks it, signed out" 'grep -qE "^\* a@example.com .* signed out +signed out$" "$T/out"'
check "an ended sign-in: the list says how to sign in again" \
    'grep -q "a@example.com is signed out. Sign in again: claude-switch login a@example.com" "$T/out"'
: > "$STORE/.auto"
order=$(cat "$STORE/.auto-order" 2>/dev/null)
"$SCRIPT" auto order max ultra key > /dev/null 2>&1
check "an ended sign-in: automatic switching never goes back to it" '! marked a@example.com && [ -n "$(live_access)$(env_token)" ]'
printf '%s\n' "$order" > "$STORE/.auto-order"
[ -n "$order" ] || rm -f "$STORE/.auto-order"
# A new sign-in of the account in use goes in place at once, as one of an account that is signed in does.
cp "$T/a.json" "$STORE/$A.json"
by_hand a@example.com
sign_in_ends
rm -f "$STORE/.auto"
STUB_EMAIL=a@example.com STUB_TOKEN=A2 STUB_ORG=org-a-0000 "$SCRIPT" login a@example.com > "$T/out" 2>&1; rc=$?
check "an ended sign-in: a new one of the account in use is the login at once" \
    '[ "$rc" -eq 0 ] && [ "$(live_access)" = A2-access ] && marked a@example.com && ! jq -e .dead "$STORE/$A.json"'
# Signed in again in Claude Code itself, by /login: the next command takes that login, and the account isn't signed out.
sign_in_ends
"$SCRIPT" list > /dev/null 2>&1
check "an ended sign-in: signed out again" 'jq -e .dead "$STORE/$A.json"'
jq '.claudeAiOauth += {accessToken: "A-token", refreshToken: "A-refresh", expiresAt: 4102444800000}' \
    "$HOME/.claude/.credentials.json" > "$T/c" && mv "$T/c" "$HOME/.claude/.credentials.json"
"$SCRIPT" list > "$T/out" 2>&1
check "an ended sign-in: signed in again with /login, it counts again" \
    '! jq -e .dead "$STORE/$A.json" && marked a@example.com && ! grep -q "signed out" "$T/out"'
# Signed out with /logout, which takes the login out whole: nobody is signed in, and no account's sign-in ended.
cp "$HOME/.claude/.credentials.json" "$T/credentials"
printf '{}\n' > "$HOME/.claude/.credentials.json"
"$SCRIPT" list > "$T/out" 2>&1
check "after /logout: no account in use, none signed out" '! grep -q "^\*" "$T/out" && ! jq -e .dead "$STORE/$A.json"'
cp "$T/credentials" "$HOME/.claude/.credentials.json"
rm -f "$STORE/.usage"/*.refused.json
by_hand ultra
cp "$T/a.json" "$STORE/$A.json"
by_hand a@example.com

# The order the kinds of account rank in.
"$SCRIPT" auto order > "$T/out" 2>&1
check "auto order: Ultra, then keys, then the other plans at first" \
    'grep -q "in this order: Ultra subscriptions, then API and gateway keys, then Max and the other plans." "$T/out"'
"$SCRIPT" auto order ultra > "$T/out" 2>&1
check "auto order ultra: to Ultra at once" 'marked ultra'
"$SCRIPT" auto order max > "$T/out" 2>&1
check "auto order max: kept, the others after" '[ "$(cat "$STORE/.auto-order")" = "max ultra key" ]'
check "auto order max: says it" 'grep -q "order now: Max and the other plans, then Ultra subscriptions, then API and gateway keys." "$T/out"'
check "auto order max: to the plan with a window at once" 'marked a@example.com'
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: says the order" 'grep -q "It ranks the accounts in this order: Max and the other plans, then" "$T/out"'
"$SCRIPT" auto order api ultra > "$T/out" 2>&1
check "auto order api: a key" '[ "$(cat "$STORE/.auto-order")" = "key ultra max" ]'
"$SCRIPT" auto order pro > "$T/out" 2>&1; rc=$?
check "auto order: an unknown kind is refused" '[ "$rc" -ne 0 ] && grep -q "pro is not a kind of account: ultra, max or key." "$T/out" && [ "$(cat "$STORE/.auto-order")" = "key ultra max" ]'
"$SCRIPT" auto order max max > "$T/out" 2>&1; rc=$?
check "auto order: a kind twice is refused" '[ "$rc" -ne 0 ] && grep -q "max is twice in the order." "$T/out"'
"$SCRIPT" auto order ultra key max > /dev/null 2>&1

# A session of Claude Desktop meets the limit: the machine moves on, Desktop keeps its account, and the session isn't
# woken, since only a restart of Desktop, which would end it, gives it another login.
"$SHARE/usage.py" refuse "$STORE/key_api.json" billing_error > /dev/null
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
old_switch
rm -f "$T/desktop.log"
: > "$T/notify"
FAKE_DESKTOP_SWITCH=6 FAKE_DESKTOP_INSIDE=0 hook '{"session_id": "s8", "error": "rate_limit", "last_assistant_message": "x"}'
check "a session of Desktop: the machine moves on" 'marked a@example.com'
check "a session of Desktop: Desktop left alone" '[ "$(calls)" = "switch acct-a|inside|" ]'
check "a session of Desktop: not woken" '[ "$RC" -eq 0 ] && [ ! -s "$T/err" ] && grep -q "it is not woken" "$STORE/.auto.log"'
check "a session of Desktop: the notification says Desktop follows" \
    'grep -q "Claude Desktop follows within 5 minutes, once none of its sessions is working." "$T/notify"'

# The watch runs outside Desktop and brings it along, once none of its Code sessions is in the middle of a turn: where
# only Desktop runs, every limit is met inside it, and it stayed on the account at its limit until someone closed it.
# A Code session of Desktop open here, at STATUS.
desktop_session() {
    open_session
    jq --arg status "$1" '.status = $status | .entrypoint = "claude-desktop"' "$HOME/.claude/sessions/$$.json" \
        > "$T/session" && mv "$T/session" "$HOME/.claude/sessions/$$.json"
}
# The watch, with what it asks of desktop.py and what it notifies alone in their logs. [VARIABLE=VALUE...]
watch_desktop() {
    rm -f "$T/desktop.log" "$T/notify"
    env "$@" "$SCRIPT" watch > "$T/out" 2>&1
}
desktop_session busy
watch_desktop
check "Desktop left behind: it waits for a session of Desktop in the middle of a turn" \
    '[ -z "$(calls)" ] && [ -e "$STORE/.desktop-left" ]'
desktop_session idle
watch_desktop FAKE_DESKTOP_SWITCH=3,0
check "Desktop left behind: the next watch restarts it on the account of the machine" \
    '[ "$(calls)" = "switch acct-a|quit|switch acct-a|start|" ] && marked a@example.com'
check "Desktop left behind: says it follows" 'grep -q "^Claude Desktop follows to a@example.com.$" "$T/out" &&
    grep -q "Claude Desktop follows to a@example.com" "$T/notify"'
watch_desktop
check "Desktop left behind: once" '[ -z "$(calls)" ]'
# A restart ends its sessions, and none has to be open for the next try.
close_session
: > "$STORE/.desktop-left"
watch_desktop FAKE_DESKTOP_SWITCH=3,5
check "Desktop left behind: with no session open too, and one that can't be switched is said" \
    '[ "$(calls)" = "switch acct-a|quit|switch acct-a|start|" ] && grep -q "Claude Desktop is not on a@example.com" "$T/notify"'
requested=$(requests)
watch_desktop
check "no session open, and Desktop where it belongs: the watch does nothing" \
    '[ -z "$(calls)" ] && [ "$(requests)" = "$requested" ]'
desktop_session idle
# Closed and switched by hand meanwhile: there is nothing to say.
: > "$STORE/.desktop-left"
watch_desktop
check "Desktop left behind: already where it belongs, nothing said" \
    '[ "$(calls)" = "switch acct-a|" ] && [ ! -s "$T/notify" ] && [ ! -e "$STORE/.desktop-left" ]'
# One that can't follow then either is said, and not restarted every 5 minutes.
: > "$STORE/.desktop-left"
watch_desktop FAKE_DESKTOP_SWITCH=3 FAKE_DESKTOP_QUIT=1
check "Desktop left behind: it doesn't close, said" '[ "$(calls)" = "switch acct-a|quit|" ] &&
    grep -q "Claude Desktop is not on a@example.com Close it and run claude-switch a@example.com to bring it along." "$T/notify"'
watch_desktop
check "Desktop left behind: tried once" '[ -z "$(calls)" ]'
# A switch typed in a session of Desktop turns automatic switching off, and leaves Desktop to whoever typed it.
by_hand ultra
FAKE_DESKTOP_SWITCH=6 "$SCRIPT" a@example.com > /dev/null 2>&1
check "a switch by hand in a session of Desktop: nothing left for the watch" \
    'marked a@example.com && [ ! -e "$STORE/.desktop-left" ]'
# A key has no claude.ai account for Desktop to follow to: it waits for one.
jq -n '{kind: "key", name: "other", env: {ANTHROPIC_API_KEY: "O-secret"}}' > "$STORE/key_other.json"
chmod 600 "$STORE/key_other.json"
by_hand other
printf 'key_other.json\n' > "$STORE/.order"
: > "$STORE/.desktop-left"
watch_desktop
check "Desktop left behind: nothing to follow to on a key" \
    '[ -z "$(calls)" ] && marked other && [ -e "$STORE/.desktop-left" ]'
rm -f "$STORE/.order" "$STORE/.desktop-left"
by_hand a@example.com
rm -f "$STORE/key_other.json"

# An account that can't be read, its access token having run out say, is refused until the reset Claude Code notes beside
# the error. A quarter of an hour alone would send the machine back to an account at its limit, by its last reading,
# and Desktop with it.
by_hand ultra
old_switch
rm -f "$STORE/.usage/$U.refused.json"
jq --argjson at $(($(now) - 29 * 3600000)) '.weekly.used = 83 | .at = $at' "$STORE/.usage/$U.json" > "$T/r" \
    && mv "$T/r" "$STORE/.usage/$U.json"
answer /api/oauth/usage U-token 500 '{}'
resets=$(($(now) / 1000 + 2 * 86400))
printf '{"type":"api-request","timestamp":"%s"}\n{"type":"assistant","isApiErrorMessage":true,"error":"rate_limit","timestamp":"%s","quotaLimits":{"resetsAt":%s,"rateLimitType":"seven_day"}}\n' \
    "$(stamp $(($(now) - 3000)))" "$(stamp $(($(now) - 2000)))" "$resets" > "$T/transcript.jsonl"
hook "$(jq -nc --arg path "$T/transcript.jsonl" '{session_id: "s9", error: "rate_limit", last_assistant_message: "x", transcript_path: $path}')"
check "a limit on an account that can't be read: refused until the reset the error names" \
    'marked a@example.com && [ "$(jq -r .until "$STORE/.usage/$U.refused.json")" = "${resets}000" ] &&
    grep -q "ultra reached its weekly limit" "$T/notify"'
# A reading that failed is tried again a few minutes later.
jq '.errorAt = 0' "$STORE/.usage/$U.json" > "$T/r" && mv "$T/r" "$STORE/.usage/$U.json"

# A limit reset gives the Ultra its week back before it resets: the next check reads it again, the refusal the session
# met there ends, and the machine goes back to it.
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
stale "$U"
"$SCRIPT" watch > "$T/out" 2>&1
check "a limit reset: back to the account a session met the limit of, before its week resets" \
    'marked ultra && grep -q "^Switched to ultra: " "$T/out" && ! "$SCRIPT" list 2>/dev/null | grep -E "^. ultra " | grep -q refused'

# Adding with automatic switching on: the new account ranks with the others at once, and between two accounts of the
# same kind the one the machine is on stays until it runs out. The kinds are chosen, which rank the new one too.
"$SCRIPT" order --by-kind > /dev/null 2>&1
rm -f "$STORE/.usage/$U.refused.json"
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
stale "$U"
"$SCRIPT" watch > /dev/null 2>&1
check "adding: on the Ultra first" 'marked ultra'
answer /api/oauth/usage U2-access 200 "$(week 10 $(($(now) + DAY)))"
before=$(requests)
rm -f "$T/desktop.log"
STUB_EMAIL=u2@example.com STUB_TOKEN=U2 STUB_ORG=org-u2-0000 "$SCRIPT" login > "$T/out" 2>&1; rc=$?
check "adding: the new account is read at once" '[ "$rc" -eq 0 ] && tail -n +$((before + 1)) "$T/requests" | grep -q U2-access'
check "adding: says the machine stays" 'grep -q "^Added u2@example.com. Automatic switching ranks it with the others:$" "$T/out" \
    && grep -q "^It stays on ultra, the best account with room.$" "$T/out"'
check "a tie: the Ultra in use stays before one whose week resets sooner" 'marked ultra && [ ! -s "$T/desktop.log" ]'
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
stale "$U"
"$SCRIPT" watch > /dev/null 2>&1
check "a tie: the next Ultra once the one in use runs out" 'marked u2@example.com'
answer /api/oauth/usage U-token 200 "$(week 5 $(($(now) + DAY / 2)))"
week_passed "$U"
"$SCRIPT" watch > "$T/out" 2>&1
check "a tie: the Ultra in use stays, though another resets sooner" 'marked u2@example.com && [ ! -s "$T/out" ]'

# An account added with --switch is used at once, and nothing holds it there, not even the account a switch by hand
# held before, with an earlier claude-switch: the next check moves the machine on when another account comes first.
held_before a@example.com "$A.json"
check "adding with --switch: a hold before" '[ -f "$STORE/.hold" ]'
answer /key/info G3-secret 200 "$(budget 1.0 $(($(now) + 10 * DAY)))"
printf 'G3-secret\n' | "$SCRIPT" key add gw3 --base-url "http://127.0.0.1:$PORT/gw3" --switch > "$T/out" 2>&1
check "adding with --switch: on the new key at once" '[ "$(env_token)" = G3-secret ] && grep -q "^Kept the gateway key gw3.$" "$T/out"'
check "adding with --switch: nothing holds it, nor the account held before" '[ ! -e "$STORE/.hold" ]'
check "adding with --switch: says the next check may move on" \
    'grep -q "at its next check it goes to the best account with room, which may be another one." "$T/out"'
# Neither Ultra is the one in use: the one whose week resets first goes first.
"$SCRIPT" watch > "$T/out" 2>&1
check "adding with --switch: the next check moves on to the best" \
    'marked ultra && [ -z "$(env_token)" ] && grep -q "^Switched to ultra: " "$T/out"'
# Added without a switch while an account is held, as an earlier claude-switch held it: it stays held.
held_before a@example.com "$A.json"
printf 'G4-secret\n' | "$SCRIPT" key add gw4 --base-url "http://127.0.0.1:$PORT/gw4" > "$T/out" 2>&1
check "adding while an account is held: it stays" \
    'marked a@example.com && grep -q "^It stays on a@example.com, chosen by hand, until it runs out.$" "$T/out"'

# auto off: the hook and the timer go, the rest stays, with a hook as Windows writes it.
jq ".hooks.StopFailure += [$WINDOWS_HOOK]" "$SETTINGS" > "$T/s" && cat "$T/s" > "$SETTINGS"
"$SCRIPT" auto off > "$T/out" 2>&1
check "auto off: the flag goes" '[ ! -e "$STORE/.auto" ]'
check "auto off: only the hook of claude-switch goes" '[ "$(jq -c "[.hooks.StopFailure[].hooks[0].command]" "$SETTINGS")" = "[\"other-failure\"]" ] && [ "$(jq -r ".hooks.Stop[0].hooks[0].command" "$SETTINGS")" = other-stop ]'
check "auto off: the waiter's hooks go too, and nothing empty is left of them" '[ "$(jq -c ".hooks.Stop" "$SETTINGS")" = "[{\"hooks\":[{\"type\":\"command\",\"command\":\"other-stop\"}]}]" ] && [ "$(jq ".hooks | has(\"SessionStart\")" "$SETTINGS")" = false ]'
check "auto off: the wait at a limit goes with the hooks, the rest of env stays" \
    '[ "$(limit_wait)" = none ] && [ "$(jq -r .env.ENABLE_TOOL_SEARCH "$SETTINGS")" = true ]'
check "auto off: the timer stops" 'grep -qx -- "--user disable --now claude-switch-watch.timer" "$T/systemctl.log"'
before=$(live_access)
hook '{"session_id": "s7", "error": "rate_limit", "last_assistant_message": "x"}'
check "auto off: the hook does nothing" '[ "$RC" -eq 0 ] && [ "$(live_access)" = "$before" ]'
# The Ultra has room again: a watch that ran would switch to it.
rm -f "$STORE/.usage/$U.refused.json"
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
stale "$U"
"$SCRIPT" watch > "$T/out" 2>&1
check "auto off: the watch does nothing" '[ ! -s "$T/out" ] && [ "$(live_access)" = "$before" ]'
# Off, the watch leaves before it would wait for the store another run holds, --open or not.
flock -o "$STORE/.lock" sleep 30 &
HELD=$!
for _ in $(seq 200); do
    flock -n "$STORE/.lock" true || break
    sleep 0.05
done
timeout 10 "$SCRIPT" watch --open > "$T/out" 2>&1; rc=$?
kill "$HELD" 2>/dev/null
wait "$HELD" 2>/dev/null
check "auto off: the watch leaves before it waits for the store" '[ "$rc" -eq 0 ] && [ ! -s "$T/out" ]'
"$SCRIPT" auto off > "$T/out" 2>&1
check "auto off twice: settings left alone" '[ "$(jq "[.hooks.StopFailure[]] | length" "$SETTINGS")" = 1 ]'

# A settings.json in a folder this user can't write: auto on refuses before anything changes.
mkdir -p "$HOME/store"
mv "$SETTINGS" "$HOME/store/settings.json"
ln -s "$HOME/store/settings.json" "$SETTINGS"
chmod 555 "$HOME/store"
"$SCRIPT" auto on > "$T/out" 2>&1; rc=$?
check "read-only settings: refused" '[ "$rc" -ne 0 ] && grep -q "can.t write" "$T/out"'
check "read-only settings: automatic switching stays off" '[ ! -e "$STORE/.auto" ]'
chmod 755 "$HOME/store"
close_session

# Remote Control after a switch to another claude.ai account: claude-switch remote presses Ctrl+X Ctrl+Q, which it binds
# to /remote-control, in the tmux pane of the session that had it, once Claude Code dropped it there and the session
# waits idle at its prompt, then Ctrl+X Ctrl+R, which it binds to /after-switch. No root service here.
cp "$HERE/fake-tmux.py" "$T/bin/tmux"
chmod +x "$T/bin/tmux"
export FAKE_TMUX=$T/tmux CLAUDE_SWITCH_REMOTE_DROP=10 CLAUDE_SWITCH_REMOTE_BACK=10 CLAUDE_SWITCH_REMOTE_WAIT=20 \
    CLAUDE_SWITCH_REMOTE_SETTLE=1 CLAUDE_SWITCH_REMOTE_OFF=1 CLAUDE_SWITCH_REMOTE_SOCKET=$T/remote.sock
mkdir -p "$FAKE_TMUX"
sleep 300 &
RC_PID=$!
RC_RECORD=$HOME/.claude/sessions/$RC_PID.json
jq -n --argjson pid "$RC_PID" --arg started "$(sed 's/.*) //' "/proc/$RC_PID/stat" | cut -d' ' -f20)" \
    '{pid: $pid, procStart: $started, kind: "interactive", status: "idle", name: "rc-session",
      bridgeSessionId: "session_old", tmux: "claude-rc:@1.%1"}' > "$RC_RECORD"
jq -n --argjson pid "$RC_PID" --arg record "$RC_RECORD" \
    '{"%1": {pane_pid: $pid, x: 2, y: 40, mode: "0", line: ([10095, 160] | implode), record: $record, reconnects: true}}' \
    > "$FAKE_TMUX/panes.json"
# Whether the one-time confirmation of Remote Control is accepted: until then /remote-control opens a dialog.
confirmed() { jq -e '.remoteDialogSeen == true' "$HOME/.claude.json"; }
# The switches above had a session open, without Remote Control.
check "remote: its confirmation left to the user while no session has it on" '! confirmed'
# Claude Code drops it once the store was looked at below, which takes several seconds on a busy computer with jq 1.6.
CLAUDE_SWITCH_REMOTE_DROP=60 CLAUDE_SWITCH_REMOTE_WAIT=80 "$SCRIPT" ultra > "$T/out" 2>&1
check "remote: the session with Remote Control is remembered at the switch" \
    'grep -q "^Switched to ultra" "$T/out" && jq -e ".sessions[] | select(.name == \"rc-session\")" "$STORE/.remote.json"'
check "remote: its confirmation accepted, where the key would leave the session waiting in that dialog" 'confirmed'
check "remote: the store isn't held while it waits" 'timeout 30 "$SCRIPT" list'
# Claude Code drops Remote Control within seconds of the switch.
jq '.bridgeSessionId = null' "$RC_RECORD" > "$T/r" && mv "$T/r" "$RC_RECORD"
for _ in $(seq 300); do grep -q "Remote Control is back" "$T/notify" 2>/dev/null && break; sleep 0.2; done
# What keybindings.json binds KEY to in the Chat context.
bound_to() { jq -r ".bindings[] | select(.context == \"Chat\") | .bindings[\"$1\"]" "$HOME/.claude/keybindings.json"; }
check "remote: the key bound to /remote-control" '[ "$(bound_to "ctrl+x ctrl+q")" = command:remote-control ]'
check "remote: the key bound to /after-switch, and /after-switch written" \
    '[ "$(bound_to "ctrl+x ctrl+r")" = command:after-switch ] \
    && grep -q "^disable-model-invocation: true\$" "$HOME/.claude/skills/after-switch/SKILL.md"'
check "remote: Ctrl+X, then Ctrl+Q, in its pane, then Ctrl+X Ctrl+R" \
    '[ "$(jq -r "select(.args[0] == \"send-keys\") | .args[2:] | join(\" \")" "$FAKE_TMUX/log" | tr "\n" " ")" \
    = "%1 C-x %1 C-q %1 C-x %1 C-r " ]'
check "remote: says it's back, and under which account" 'grep -q "Remote Control is back In 1 session, under ultra: " "$T/notify"'
"$SCRIPT" rename ultra remote > "$T/out" 2>&1; rc=$?
check "remote is no name" '[ "$rc" -ne 0 ] && grep -q "remote is a command of this script" "$T/out"'
kill "$RC_PID" 2>/dev/null

# A session outside tmux with Remote Control on, without the root service: nothing can press the key there, so going
# to a better claude.ai account waits for it while the account in use has room. A switch typed by hand or forced by a
# limit goes.
# A session with Remote Control on, outside tmux. NAME
plain_session() {
    sleep 300 &
    PLAIN_PID=$!
    PLAIN_RECORD=$HOME/.claude/sessions/$PLAIN_PID.json
    jq -n --argjson pid "$PLAIN_PID" --arg started "$(sed 's/.*) //' "/proc/$PLAIN_PID/stat" | cut -d' ' -f20)" \
        --arg name "$1" '{pid: $pid, procStart: $started, kind: "interactive", status: "idle", name: $name,
        bridgeSessionId: "session_plain"}' > "$PLAIN_RECORD"
}
end_plain_session() { kill "$PLAIN_PID" 2>/dev/null; rm -f "$PLAIN_RECORD"; }
rm -f "$STORE"/.usage/*.refused.json "$STORE/.hold"
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
answer /api/oauth/usage U-token 200 "$(week 30 $(($(now) + 2 * DAY)))"
answer /api/oauth/usage U2-access 200 "$(week 10 $(($(now) + DAY)))"
for reading in "$STORE"/.usage/*@*.json; do
    case $reading in *.refused.json) ;; *) stale "$(basename "${reading%.json}")" ;; esac
done
"$SCRIPT" a@example.com > /dev/null 2>&1
plain_session plain-terminal
"$SCRIPT" auto on > "$T/out" 2>&1
check "outside tmux: a better account waits" 'marked a@example.com \
    && grep -qx "It stays on a@example.com while Remote Control is on in plain-terminal, where a switch would take it for good." "$T/out"'
"$SCRIPT" watch > "$T/out" 2>&1
"$SCRIPT" watch >> "$T/out" 2>&1
check "outside tmux: the watch waits too, quietly" 'marked a@example.com && [ ! -s "$T/out" ]'
check "outside tmux: said once a day" '[ "$(grep -c "It stays on a@example.com Remote Control is on in plain-terminal, where claude-switch can.t bring it back" "$T/notify")" = 1 ]'
"$SCRIPT" auto > "$T/out" 2>&1
check "outside tmux: auto says what it waits for" \
    'grep -qx "It waits to go there while Remote Control is on in plain-terminal, where a switch would take it for good." "$T/out"'
end_plain_session
open_session
"$SCRIPT" watch > "$T/out" 2>&1
check "outside tmux: once the session ends, the better account" '! marked a@example.com && grep -q "^Switched to " "$T/out"'
close_session
plain_session plain-terminal-2
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "outside tmux: a switch typed by hand goes" 'marked a@example.com'
: > "$STORE/.auto"
old_switch
hook '{"session_id": "s9", "error": "rate_limit", "last_assistant_message": "You have hit your limit"}'
check "outside tmux: a switch the limit forces goes" '[ "$RC" -eq 2 ] && ! marked a@example.com'
# A key leaves the login, and Remote Control with it, as they are: going to one doesn't wait.
rm -f "$STORE"/.usage/*.refused.json
by_hand a@example.com
answer /api/oauth/usage U-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
answer /api/oauth/usage U2-access 200 "$(week 100 $(($(now) + DAY)))"
answer /key/info G-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"
for reading in "$STORE"/.usage/*.json; do
    case $reading in *.refused.json) ;; *) stale "$(basename "${reading%.json}")" ;; esac
done
"$SCRIPT" watch > "$T/out" 2>&1
check "outside tmux: going to a key doesn't wait" '! marked a@example.com && grep -qE "^Switched to gw[0-9]*: " "$T/out"'
end_plain_session

# An order of your own and the 5-hour limit, on a machine of their own: m@example.com, a Max with a 5-hour window, is
# on; ultra2 and the key gw5 are kept beside it.
export HOME=$T/home2
SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py"
printf '{}\n' > "$SETTINGS"
jq -n '{claudeAiOauth: {accessToken: "M5-token", refreshToken: "M5-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "m@example.com", accountUuid: "acct-m", organizationUuid: "org-m-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
jq -n '{name: "ultra2", login: {claudeAiOauth: {accessToken: "V-token", refreshToken: "V-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_20x"}},
        oauthAccount: {emailAddress: "v@example.com", accountUuid: "acct-v", organizationUuid: "org-v-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_20x"}}' > "$STORE/v@example.com_org-v-00.json"
jq -n --arg base "http://127.0.0.1:$PORT/gw5" '{kind: "key", name: "gw5", env: {ANTHROPIC_AUTH_TOKEN: "G5-secret",
        ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_gw5.json"
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
M=m@example.com_org-m-00 V=v@example.com_org-v-00
# A usage answer with the week at PERCENT until MS, and the 5-hour window at WINDOW percent until WINDOW_MS.
# PERCENT MS WINDOW WINDOW_MS
windowed() {
    jq -n --argjson used "$1" --arg resets "$(iso "$2")" --argjson window "$3" --arg ends "$(iso "$4")" \
        '{seven_day: {utilization: $used, resets_at: $resets}, five_hour: {utilization: $window, resets_at: $ends},
        limits: [{kind: "weekly_all", percent: $used, resets_at: $resets},
            {kind: "session", percent: $window, resets_at: $ends}]}'
}
# The time MS, as list writes it: 17:20 today, Fri 22:00 later in the week.
at_time() {
    if [ "$(date -d "@$(($1 / 1000))" +%F)" = "$(date +%F)" ]; then
        date -d "@$(($1 / 1000))" +%H:%M
    else
        date -d "@$(($1 / 1000))" "+%a %H:%M"
    fi
}
# The accounts of list, in the order it shows them, by the first word of each row.
rows() { "$SCRIPT" list 2>/dev/null | tail -n +2 | grep -E '^[* ] ' | sed -E 's/^[* ] //' | awk '{print $1}' | tr '\n' ' '; }
WINDOW_ENDS=$(($(now) + 2 * 3600000))
answer /api/oauth/usage M5-token 200 "$(windowed 40 $(($(now) + 3 * DAY)) 30 "$WINDOW_ENDS")"
answer /api/oauth/usage V-token 200 "$(week 20 $(($(now) + 2 * DAY)))"
answer /key/info G5-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"
"$SCRIPT" auto on > "$T/out" 2>&1
check "order setup: by kind, to the Ultra" 'marked ultra2'
by_hand m@example.com
"$SCRIPT" order > "$T/out" 2>&1
check "order: by kind until you set one" \
    'grep -qx "Automatic switching takes the first account with room in this order, by kind: ultra2, then gw5, then m@example.com." "$T/out"'
check "list: by kind until you set one" '[ "$(rows)" = "ultra2 gw5 m@example.com " ]'
"$SCRIPT" order m@example.com > "$T/out" 2>&1; rc=$?
check "order NAME: kept, the others after it in the order they had" \
    '[ "$rc" -eq 0 ] && [ "$(cat "$STORE/.order")" = "$(printf "%s\n" "$M.json" "$V.json" key_gw5.json)" ] \
    && [ "$(stat -c %a "$STORE/.order")" = 600 ]'
check "order NAME: says it, and the machine stays on the first with room" \
    'grep -qx "Automatic switching takes the first account with room in your order now: m@example.com, then ultra2, then gw5." "$T/out" \
    && ! grep -q "^Switched" "$T/out" && marked m@example.com'
check "list: in your order" '[ "$(rows)" = "m@example.com ultra2 gw5 " ]'
"$SCRIPT" auto order > "$T/out" 2>&1
check "auto order: says your order is the one" \
    'grep -qx "Automatic switching takes the first account with room in your order: m@example.com, then ultra2, then gw5." "$T/out"'
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: your order, the week only" 'grep -qx "It takes the first account with room in your order: m@example.com, then ultra2, then gw5." "$T/out" \
    && grep -q "^Only the weekly limit counts" "$T/out"'
open_session
stale "$V"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: your order before the kinds" 'marked m@example.com && [ ! -s "$T/out" ]'
"$SCRIPT" order gw5 ultra2 > "$T/out" 2>&1
check "order NAME...: the first with room at once" \
    '[ "$(env_token)" = G5-secret ] && grep -q "^Switched to gw5: gw5 is the best account with room.$" "$T/out"'
"$SCRIPT" order m@example.com ultra2 > /dev/null 2>&1
check "order NAME: back to it at once" 'marked m@example.com && [ -z "$(env_token)" ] && [ "$(rows)" = "m@example.com ultra2 gw5 " ]'

# The 5 hours of m used up: they count only once turned on.
answer /api/oauth/usage M5-token 200 "$(windowed 40 $(($(now) + 3 * DAY)) 100 "$WINDOW_ENDS")"
stale "$M"
"$SCRIPT" watch > "$T/out" 2>&1
check "5-hour limit off: the machine stays" 'marked m@example.com && [ ! -s "$T/out" ]'
"$SCRIPT" auto 5-hour > "$T/out" 2>&1
check "auto 5-hour: off at first" 'grep -qx "Only the weekly limit counts. Count the 5-hour limit too with: claude-switch auto 5-hour on" "$T/out"'
"$SCRIPT" auto 5-hour on > "$T/out" 2>&1; rc=$?
check "auto 5-hour on: the flag" '[ "$rc" -eq 0 ] && [ -f "$STORE/.auto-5-hour" ] && [ "$(stat -c %a "$STORE/.auto-5-hour")" = 600 ]'
check "auto 5-hour on: to the next in your order at once, and why" \
    'marked ultra2 && grep -qx "The 5-hour limit counts now: an account that used up its 5 hours waits until they reset." "$T/out" \
    && grep -qx "Switched to ultra2: m@example.com reached its 5-hour limit, until $(at_time "$WINDOW_ENDS")." "$T/out"'
"$SCRIPT" list > "$T/out" 2>&1
check "list: a 5-hour limit used up, and until when" \
    'grep -E "^  m@example.com " "$T/out" | grep -q " 5-hour limit until $(at_time "$WINDOW_ENDS")$"'
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: the 5-hour limit counts" 'grep -qx "The 5-hour limit counts too: an account that used up its 5 hours waits until they reset." "$T/out"'
# While the 5-hour limit counts too, a switch typed by hand turns automatic switching off, and auto on brings it back.
"$SCRIPT" ultra2 > "$T/out" 2>&1
check "5-hour limit: a switch by hand turns automatic switching off, and says so" '[ ! -e "$STORE/.auto" ] \
    && [ ! -e "$STORE/.hold" ] && marked ultra2 \
    && grep -qx "Automatic switching is off now, since you chose ultra2 yourself: claude-switch auto on turns it on again." "$T/out"'
"$SCRIPT" auto on > /dev/null 2>&1
check "5-hour limit: auto on keeps the machine where the 5 hours steer" 'marked ultra2 && [ -f "$STORE/.auto-5-hour" ]'
before=$(requests)
jq '.at = (.at - 300000)' "$STORE/.usage/$M.json" > "$T/r" && mv "$T/r" "$STORE/.usage/$M.json"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: stays off the account while its 5 hours are used up, reading it again" \
    'marked ultra2 && [ ! -s "$T/out" ] && tail -n +$((before + 1)) "$T/requests" | grep -q M5-token'
# A hold left from before the 5 hours counted, on the Ultra, which has no 5-hour limit: it kept the machine there long
# after the 5 hours of the Max before it came back, until the week of the Ultra would run out (07/12/2026).
printf '%s.json\n' "$V" > "$STORE/.hold"
"$SCRIPT" auto > "$T/out" 2>&1
check "5-hour limit: auto says nothing of a hold" '! grep -q "chosen by hand" "$T/out"'
# A limit reset gives the 5 hours back before they reset.
answer /api/oauth/usage M5-token 200 "$(windowed 41 $(($(now) + 3 * DAY)) 0 "$WINDOW_ENDS")"
stale "$M"
"$SCRIPT" watch > "$T/out" 2>&1
check "watch: back to the first in your order once a limit reset gives its 5 hours back" \
    'marked m@example.com && grep -q "^Switched to m@example.com: " "$T/out"'
check "watch: a hold goes while the 5-hour limit counts" '[ ! -e "$STORE/.hold" ]'
"$SCRIPT" auto 5-hour off > "$T/out" 2>&1
check "auto 5-hour off: the flag goes" '[ ! -e "$STORE/.auto-5-hour" ] && grep -qx "Only the weekly limit counts now." "$T/out"'
"$SCRIPT" auto 5-hour maybe > "$T/out" 2>&1; rc=$?
check "auto 5-hour: another word is refused" '[ "$rc" -ne 0 ] && grep -q "Usage: claude-switch auto 5-hour \[on|off\]" "$T/out"'

# An account added later comes last in your order. Delete takes an account out of it.
answer /key/info G6-secret 200 "$(budget 1.0 $(($(now) + DAY)))"
printf 'G6-secret\n' | "$SCRIPT" key add gw6 --base-url "http://127.0.0.1:$PORT/gw6" > "$T/out" 2>&1
check "an account added: last in your order" '[ "$(rows)" = "m@example.com ultra2 gw5 gw6 " ] && marked m@example.com'
"$SCRIPT" delete gw5 > /dev/null 2>&1
check "delete: out of your order" '! grep -q key_gw5 "$STORE/.order" && [ "$(rows)" = "m@example.com ultra2 gw6 " ]'
"$SCRIPT" order nobody > "$T/out" 2>&1; rc=$?
check "order: an unknown name is refused, nothing changed" \
    '[ "$rc" -ne 0 ] && grep -q "No account called nobody" "$T/out" && [ "$(rows)" = "m@example.com ultra2 gw6 " ]'
"$SCRIPT" order ultra2 v@example.com > "$T/out" 2>&1; rc=$?
check "order: an account twice is refused" '[ "$rc" -ne 0 ] && grep -q "v@example.com is twice in the order." "$T/out"'
"$SCRIPT" rename gw6 order > "$T/out" 2>&1; rc=$?
check "order is no name" '[ "$rc" -ne 0 ] && grep -q "order is a command of this script" "$T/out"'
# The kinds again: auto order KIND takes the place of your order.
"$SCRIPT" auto order ultra > "$T/out" 2>&1
check "auto order KIND: your order goes, and the kinds rank again at once" \
    '[ ! -e "$STORE/.order" ] && marked ultra2 \
    && grep -qx "Automatic switching ranks the accounts by kind again, in this order now: Ultra subscriptions, then API and gateway keys, then Max and the other plans." "$T/out"'
"$SCRIPT" order > "$T/out" 2>&1
check "order: by kind again" 'grep -q "in this order, by kind: ultra2, then gw6, then m@example.com.$" "$T/out"'

# An account signed in again comes back among those automatic switching takes at once, as one added does: here the Max
# in use used up its week while the Ultra was signed out, and the key spent its budget.
by_hand m@example.com
jq '.dead = "07/12/2026"' "$STORE/$V.json" > "$T/v" && mv "$T/v" "$STORE/$V.json"
answer /api/oauth/usage M5-token 200 "$(windowed 100 $(($(now) + 3 * DAY)) 0 $(($(now) + 5 * 3600000)))"
answer /key/info G6-secret 200 "$(budget 25.0 $(($(now) + DAY)))"
stale "$M"
stale key_gw6
"$SCRIPT" watch > /dev/null 2>&1
check "a login renewed: no account with room before" 'marked m@example.com'
answer /api/oauth/usage V2-access 200 "$(week 20 $(($(now) + 2 * DAY)))"
STUB_EMAIL=v@example.com STUB_TOKEN=V2 STUB_ORG=org-v-0000 "$SCRIPT" login > "$T/out" 2>&1; rc=$?
check "a login renewed: ranked with the others at once" '[ "$rc" -eq 0 ] \
    && grep -qx "ultra2 was already here, its login is renewed. Automatic switching ranks it with the others:" "$T/out"'
check "a login renewed: the machine goes to it when it comes first" \
    'marked ultra2 && grep -q "^Switched to ultra2: " "$T/out"'
close_session

# A long-lived token, on a machine of its own: read from the headers the Anthropic API answers, and ranked as the plan
# it was made on, an Ultra here, with no 5-hour window. Remote Control can't run on it, so going there waits while a
# session has Remote Control on, in tmux too, as long as the account in use has room. A limit a session meets goes.
export HOME=$T/home3
SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py"
printf '{}\n' > "$SETTINGS"
jq -n '{claudeAiOauth: {accessToken: "P3-token", refreshToken: "P3-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "p@example.com", accountUuid: "acct-p", organizationUuid: "org-p-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
jq -n '{kind: "key", name: "tok", env: {CLAUDE_CODE_OAUTH_TOKEN: "T3-secret"}}' > "$STORE/key_tok.json"
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
# The headers the Anthropic API answers a subscription with: its week at FRACTION until MS. FRACTION MS [STATUS]
unified() {
    jq -n --arg used "$1" --arg resets "$(($2 / 1000))" --arg status "${3:-allowed}" \
        '{"anthropic-ratelimit-unified-7d-utilization": $used, "anthropic-ratelimit-unified-7d-reset": $resets,
        "anthropic-ratelimit-unified-7d-status": $status, "anthropic-ratelimit-unified-status": $status}'
}
# What the stand-in answers for PATH and TOKEN, with HEADERS. PATH TOKEN STATUS HEADERS
answer_headers() {
    jq --arg key "$1 $2" --argjson status "$3" --argjson headers "$4" '.[$key] = [$status, {}, $headers]' \
        "$T/answers.json" > "$T/answers.tmp" && mv "$T/answers.tmp" "$T/answers.json"
}
answer /api/oauth/usage P3-token 200 "$(week 40 $(($(now) + 3 * DAY)) 10)"
answer_headers /v1/messages T3-secret 200 "$(unified 0.2 $(($(now) + 2 * DAY)))"
"$SCRIPT" list > "$T/out" 2>&1
check "token: what it has left, from the headers of the Anthropic API" \
    'grep -E "^  tok " "$T/out" | grep -qE " 80% until " && grep -qx "/v1/messages T3-secret" "$T/requests"'
sleep 300 &
TOK_PID=$!
TOK_RECORD=$HOME/.claude/sessions/$TOK_PID.json
jq -n --argjson pid "$TOK_PID" --arg started "$(sed 's/.*) //' "/proc/$TOK_PID/stat" | cut -d' ' -f20)" \
    '{pid: $pid, procStart: $started, kind: "interactive", status: "idle", name: "in-tmux",
      bridgeSessionId: "session_tmux", tmux: "claude-t:@1.%1"}' > "$TOK_RECORD"
jq -n --argjson pid "$TOK_PID" --arg record "$TOK_RECORD" \
    '{"%1": {pane_pid: $pid, x: 2, y: 40, mode: "0", line: ([10095, 160] | implode), record: $record, reconnects: true}}' \
    > "$FAKE_TMUX/panes.json"
"$SCRIPT" auto on > "$T/out" 2>&1
check "token: going there waits while a session has Remote Control on, in tmux too" \
    'marked p@example.com \
    && grep -qx "It stays on p@example.com while Remote Control is on in in-tmux, where a switch would take it for good." "$T/out"'
kill "$TOK_PID" 2>/dev/null
rm -f "$TOK_RECORD"
open_session
"$SCRIPT" watch > "$T/out" 2>&1
check "token: once no session has Remote Control on, the machine goes to it, as the login" \
    'marked tok && [ "$(jq -r .claudeAiOauth.accessToken "$HOME/.claude/.credentials.json")" = T3-secret ] \
    && ! grep -q T3-secret "$SETTINGS" && grep -q "^Switched to tok: " "$T/out"'
check "token: nothing to bring Remote Control back there, where it can't run" '[ ! -e "$STORE/.remote.json" ]'
answer_headers /v1/messages T3-secret 429 "$(unified 1.0 $(($(now) + 2 * DAY)) rejected)"
old_switch
hook '{"session_id": "t1", "error": "rate_limit", "last_assistant_message": "You have hit your limit"}'
check "token: a limit a session meets on it moves the machine on, the login of the account in place of the token" \
    '[ "$RC" -eq 2 ] && marked p@example.com && refused key_tok \
    && [ "$(jq -r .claudeAiOauth.accessToken "$HOME/.claude/.credentials.json")" = P3-token ]'
check "token: refused until its week resets, as its headers say" \
    '[ "$(jq -r .phrase "$STORE/.usage/key_tok.refused.json")" = "reached its weekly limit" ]'
# Claude Code drops Remote Control some hours into the stay on a token. The switch back to a claude.ai account brings it
# back in the session that had it when the machine went to the token.
sleep 300 &
TOK_PID=$!
TOK_RECORD=$HOME/.claude/sessions/$TOK_PID.json
jq -n --argjson pid "$TOK_PID" --arg started "$(sed 's/.*) //' "/proc/$TOK_PID/stat" | cut -d' ' -f20)" \
    '{pid: $pid, procStart: $started, kind: "interactive", status: "idle", name: "over-the-token",
      bridgeSessionId: "session_tmux", tmux: "claude-t:@1.%1"}' > "$TOK_RECORD"
jq -n --argjson pid "$TOK_PID" --arg record "$TOK_RECORD" \
    '{"%1": {pane_pid: $pid, x: 2, y: 40, mode: "0", line: ([10095, 160] | implode), record: $record, reconnects: true}}' \
    > "$FAKE_TMUX/panes.json"
rm -f "$FAKE_TMUX/log"
: > "$T/notify"
"$SCRIPT" tok > "$T/out" 2>&1
for _ in $(seq 100); do [ -e "$STORE/.remote.json" ] || break; sleep 0.2; done
check "token: a switch there by hand, nothing pressed in a session with Remote Control on" \
    'grep -q "^Switched to tok, a long-lived token" "$T/out" && [ ! -e "$STORE/.remote.json" ] \
    && ! grep -q send-keys "$FAKE_TMUX/log"'
check "token: the confirmation of Remote Control left to the user there, where no key opens it" '! confirmed'
jq '.bridgeSessionId = null' "$TOK_RECORD" > "$T/r" && mv "$T/r" "$TOK_RECORD"
"$SCRIPT" p@example.com > "$T/out" 2>&1
check "token: it's accepted at the switch that brings Remote Control back" 'confirmed'
for _ in $(seq 100); do grep -q "Remote Control is back" "$T/notify" 2>/dev/null && break; sleep 0.2; done
check "token: Remote Control back in that session once the machine is on a claude.ai account again" \
    'grep -q "^Switched to p@example.com" "$T/out" \
    && grep -q "Remote Control is back In 1 session, under p@example.com: " "$T/notify" \
    && [ "$(jq -r "select(.args[0] == \"send-keys\") | .args[2:] | join(\" \")" "$FAKE_TMUX/log" | tr "\n" " ")" \
    = "%1 C-x %1 C-q %1 C-x %1 C-r " ]'
kill "$TOK_PID" 2>/dev/null
rm -f "$TOK_RECORD"
close_session

# A long-lived token kept as the backup of its account stands in for it: once the account signs in again, the machine
# leaves the token for it, with rotation on or off, and the hold of a token chosen by hand goes to the account, as it
# does once the account can take requests again. A token that backs up no account stays where it's put.
export HOME=$T/home-backup
SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py"
printf '{}\n' > "$SETTINGS"
jq -n '{claudeAiOauth: {accessToken: "Q-token", refreshToken: "Q-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
# The stand-in signs in the accountUuid acct, so the account is the same one, with the same id, when it signs in again.
jq -n '{oauthAccount: {emailAddress: "q@example.com", accountUuid: "acct", organizationUuid: "org-q-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
jq -n '{kind: "key", name: "qtok", env: {CLAUDE_CODE_OAUTH_TOKEN: "QT-secret"}}' > "$STORE/key_qtok.json"
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
Q=q@example.com_org-q-00
for access in Q-token Q2-access Q3-access Q4-access; do
    answer /api/oauth/usage "$access" 200 "$(week 20 $(($(now) + 3 * DAY)) 10)"
done
# What the Anthropic API answers the token TOKEN, made for the organization ORG. TOKEN ORG
answer_made() {
    answer_headers /v1/messages "$1" 200 "$(unified 0.2 $(($(now) + 3 * DAY)) | jq --arg org "$2" \
        '. + {"anthropic-organization-id": $org}')"
}
answer_made QT-secret org-q-0000
"$SCRIPT" backup qtok --of q@example.com > /dev/null 2>&1
"$SCRIPT" auto on > /dev/null 2>&1
held_before qtok key_qtok.json
check "backup: the token chosen by hand, which holds it" 'marked qtok && [ "$(cat "$STORE/.hold")" = key_qtok.json ]'
# q signed out, as a login that ended leaves it.
sign_out_q() { jq '.dead = "10/12/2026"' "$STORE/$Q.json" > "$T/q" && cat "$T/q" > "$STORE/$Q.json"; }
sign_out_q
STUB_EMAIL=q@example.com STUB_TOKEN=Q2 STUB_ORG=org-q-0000 "$SCRIPT" login > "$T/out" 2>&1; rc=$?
check "backup: its account signed in again, rotation on: the machine leaves the token for it" \
    '[ "$rc" -eq 0 ] && marked q@example.com && [ "$(live_access)" = Q2-access ] \
    && grep -qx "q@example.com was already here, its login is renewed, so the machine leaves qtok, its backup:" "$T/out"'
check "backup: the hold of the token by hand goes to its account" '[ "$(cat "$STORE/.hold")" = "$Q.json" ]'
"$SCRIPT" auto off > /dev/null 2>&1
"$SCRIPT" qtok > /dev/null 2>&1
sign_out_q
STUB_EMAIL=q@example.com STUB_TOKEN=Q3 STUB_ORG=org-q-0000 "$SCRIPT" login > "$T/out" 2>&1; rc=$?
check "backup: its account signed in again, rotation off: the machine leaves the token for it too" \
    '[ "$rc" -eq 0 ] && marked q@example.com && [ "$(live_access)" = Q3-access ]'
"$SCRIPT" backup qtok --none > /dev/null 2>&1
"$SCRIPT" qtok > /dev/null 2>&1
check "a token that backs up no account: its login names the plan of the account of its organization kept here" \
    '[ "$(jq -c ".claudeAiOauth | [.accessToken, .subscriptionType]" "$HOME/.claude/.credentials.json")" = "[\"QT-secret\",\"max\"]" ]'
STUB_EMAIL=q@example.com STUB_TOKEN=Q4 STUB_ORG=org-q-0000 "$SCRIPT" login > "$T/out" 2>&1; rc=$?
check "a token that backs up no account: the machine stays on it when an account signs in again" \
    '[ "$rc" -eq 0 ] && marked qtok && grep -qx "q@example.com was already here, its login is renewed." "$T/out"'
"$SCRIPT" backup qtok --of q@example.com > /dev/null 2>&1
"$SCRIPT" auto on > /dev/null 2>&1
held_before qtok key_qtok.json
open_session
"$SCRIPT" watch > "$T/out" 2>&1
check "backup: a token held by hand gives way to its account once that one can take requests, the hold with it" \
    'marked q@example.com && [ "$(cat "$STORE/.hold")" = "$Q.json" ] && grep -q "^Switched to q@example.com: " "$T/out"'
close_session
# claude setup-token signs in whichever account the browser holds. Every answer of the Anthropic API names the
# organization of the token it answers, so a token made for another account than the one it is to back up is refused,
# by backup, key add and add. One it names no organization for is kept, and said.
jq -n '{kind: "key", name: "xtok", env: {CLAUDE_CODE_OAUTH_TOKEN: "XT-secret"}}' > "$STORE/key_xtok.json"
chmod 600 "$STORE/key_xtok.json"
answer_made XT-secret org-x-0000
"$SCRIPT" backup xtok --of q@example.com > "$T/out" 2>&1; rc=$?
check "backup: a token another account made is refused, nothing changed" \
    '[ "$rc" -ne 0 ] && grep -q "xtok was made by another claude.ai account than q@example.com" "$T/out" \
    && [ "$(jq -r ".backup_of // \"none\"" "$STORE/key_xtok.json")" = none ]'
answer_made XT-secret org-q-0000
"$SCRIPT" backup xtok --of q@example.com > "$T/out" 2>&1; rc=$?
check "backup: a token the account made is kept as its backup, checked" \
    '[ "$rc" -eq 0 ] && [ "$(jq -r .backup_of "$STORE/key_xtok.json")" = "$(jq -r .id "$STORE/$Q.json")" ] \
    && ! grep -q unchecked "$T/out"'
answer_made sk-ant-oat01-YT-secret org-y-0000
printf 'sk-ant-oat01-YT-secret\n' | "$SCRIPT" key add ytok --backup-of q@example.com > "$T/out" 2>&1; rc=$?
check "key add --backup-of: a token another account made is refused, and not kept" \
    '[ "$rc" -ne 0 ] && [ ! -e "$STORE/key_ytok.json" ] \
    && grep -q "ytok was made by another claude.ai account than q@example.com" "$T/out"'
answer_made sk-ant-oat01-WT-secret org-w-0000
printf 'sk-ant-oat01-WT-secret\n' | "$SCRIPT" add --method long-lived-token --name wtok \
    --backup-of "$(jq -r .id "$STORE/$Q.json")" --json > "$T/out" 2>/dev/null; rc=$?
check "add --backup-of: a token another account made is refused, invalid, and not kept" \
    '[ "$rc" -eq 1 ] && [ "$(jq -r .error.code "$T/out")" = invalid ] && [ ! -e "$STORE/key_wtok.json" ]'
printf 'sk-ant-oat01-ZT-secret\n' | "$SCRIPT" key add ztok --backup-of q@example.com > "$T/out" 2>&1; rc=$?
check "key add --backup-of: a token the API names no organization for is kept as the backup, and said" \
    '[ "$rc" -eq 0 ] && [ "$(jq -r .backup_of "$STORE/key_ztok.json")" = "$(jq -r .id "$STORE/$Q.json")" ] \
    && grep -q unchecked "$T/out"'
# A link kept before claude-switch checked them, or while the token couldn't be read, is checked at the token's first
# reading, by list, list --json --refresh and the watch: one of another organization goes, and that's said. One of the
# account's organization stays.
# A token kept as the backup of q, as an older claude-switch kept it, the API answering it for the organization ORG.
# NAME SECRET ORG
linked_before() {
    jq -n --arg name "$1" --arg secret "$2" --arg of "$(jq -r .id "$STORE/$Q.json")" '{kind: "key", name: $name,
        backup_of: $of, env: {CLAUDE_CODE_OAUTH_TOKEN: $secret}}' > "$STORE/key_$1.json"
    chmod 600 "$STORE/key_$1.json"
    answer_made "$2" "$3"
}
unlinked() { [ "$(jq -r ".backup_of // \"none\"" "$STORE/key_$1.json")" = none ]; }
linked_before vtok VT-secret org-v-0000
: > "$T/notify"
"$SCRIPT" list > "$T/out" 2>&1
# Said under the list until the token is linked again or set to back up none, with the account it backed up and since
# when (dev-ai, 2026-12-10). The list says it once, and no notification: it's in front of you.
DROPPED="vtok backs up no account since $(date +%d/%m/%Y): it was made by another claude.ai account than q@example.com."
check "list: a link of another organization, kept before, goes at the token's first reading, said once under the list" \
    'unlinked vtok && grep -qxF "$DROPPED claude-switch backup vtok --of ACCOUNT links it to the one that made it, --none to none." \
        "$T/out" && [ "$(grep -c "another claude.ai account" "$T/out")" = 1 ] && ! grep -q vtok "$T/notify"'
check "list: a link of the account's organization stays" \
    '[ "$(jq -r .backup_of "$STORE/key_xtok.json")" = "$(jq -r .id "$STORE/$Q.json")" ]'
check "the token keeps which account it backed up, and when the link went" \
    '[ "$(jq -r .backup_dropped.of "$STORE/key_vtok.json")" = "$(jq -r .id "$STORE/$Q.json")" ] \
    && [ "$(jq -r .backup_dropped.name "$STORE/key_vtok.json")" = q@example.com ] \
    && at=$(jq -e .backup_dropped.at "$STORE/key_vtok.json") && [ "$at" -le "$(now)" ] && [ "$at" -gt $(($(now) - 600000)) ]'
jq '.backup_dropped.name = "then"' "$STORE/key_vtok.json" > "$T/v" && cat "$T/v" > "$STORE/key_vtok.json"
"$SCRIPT" list > "$T/out" 2>&1
check "list again: still said, with the name the account has now" 'grep -qF "$DROPPED" "$T/out"'
jq '.backup_dropped.of = "0123456789ab"' "$STORE/key_vtok.json" > "$T/v" && cat "$T/v" > "$STORE/key_vtok.json"
"$SCRIPT" list > "$T/out" 2>&1
check "...of an account deleted since: with the name it had then" \
    'grep -q "^vtok backs up no account since .*: it was made by another claude.ai account than then\. " "$T/out"'
"$SCRIPT" backup vtok --none > /dev/null 2>&1
"$SCRIPT" list > "$T/out" 2>&1
check "backup --none: no more said" \
    '! grep -q "^vtok backs up" "$T/out" && [ "$(jq -r "has(\"backup_dropped\")" "$STORE/key_vtok.json")" = false ]'
linked_before rtok RT-secret org-r-0000
"$SCRIPT" list --json --refresh > "$T/out" 2>/dev/null
check "list --json --refresh: the same, said in a note" \
    'unlinked rtok && jq -e "any(.notes[]; contains(\"rtok was made by another claude.ai account\"))" "$T/out"'
check "...and on the token's row, with the account it backed up" \
    '[ "$(jq -r ".accounts[] | select(.name == \"rtok\") | .backup_dropped.of" "$T/out")" = "$(jq -r .id "$STORE/$Q.json")" ]'
"$SCRIPT" backup rtok --of q@example.com > /dev/null 2>&1
check "linked again to that account, refused: still said" \
    '[ "$(jq -r .backup_dropped.of "$STORE/key_rtok.json")" = "$(jq -r .id "$STORE/$Q.json")" ]'
linked_before utok UT-secret org-u-0000
: > "$T/notify"
open_session
"$SCRIPT" watch > /dev/null 2>&1
close_session
check "the watch: the same, with a notification" 'unlinked utok && grep -q "utok backs up no account now" "$T/notify"'

# A watch that waits for the store while another run takes the machine to proxy, where rotation is off, goes on in
# proxy: it switches nothing, in either group.
export HOME=$T/watch-proxy
SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py"
printf '{}\n' > "$SETTINGS"
jq -n '{claudeAiOauth: {accessToken: "W-token", refreshToken: "W-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "w@example.com", accountUuid: "acct-w", organizationUuid: "org-w-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
jq -n '{name: "vee", login: {claudeAiOauth: {accessToken: "V-token", refreshToken: "V-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}},
        oauthAccount: {emailAddress: "v@example.com", accountUuid: "acct-v", organizationUuid: "org-v-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}}' > "$STORE/v@example.com_org-v-00.json"
for key in p1 p2; do
    jq -n --arg name "$key" --arg token "${key^^}-secret" --arg base "http://127.0.0.1:$PORT/proxy-w" '{kind: "key",
        name: $name, id: ("00000000000" + ($name | ltrimstr("p"))), group: "proxy",
        env: {ANTHROPIC_AUTH_TOKEN: $token, ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_$key.json"
done
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
# Rotation on in own, where w is spent and vee has room; off in proxy, where p1 is spent and p2 has room.
: > "$STORE/.auto"
answer /api/oauth/usage W-token 200 "$(week 100 $(($(now) + 2 * DAY)))"
answer /api/oauth/usage V-token 200 "$(week 10 $(($(now) + 2 * DAY)))"
answer /key/info P1-secret 200 "$(budget 25 $(($(now) + 10 * DAY)))"
answer /key/info P2-secret 200 "$(budget 1 $(($(now) + 10 * DAY)))"
open_session
# True once the run PID waits for the store: its flock runs. PID
waits_for_store() {
    local stat
    for stat in /proc/[0-9]*/stat; do
        [ "$(sed 's/.*) //' "$stat" 2>/dev/null | cut -d' ' -f2)" = "$1" ] || continue
        [ "$(tr '\0' ' ' 2>/dev/null < "${stat%/stat}/cmdline" | cut -d' ' -f1)" != flock ] || return 0
    done
    return 1
}
# flock waits for sleep with the lock, which goes with flock: sleep has no copy of it.
flock -o "$STORE/.lock" sleep 30 &
HOLDER=$!
for _ in $(seq 200); do
    flock -n "$STORE/.lock" true || break
    sleep 0.05
done
"$SCRIPT" watch > "$T/out" 2>&1 &
WATCH=$!
for _ in $(seq 200); do
    waits_for_store "$WATCH" && break
    sleep 0.05
done
# What group use proxy wrote meanwhile: the machine on p1, in proxy.
printf 'proxy\n' > "$STORE/.group"
jq -n --arg base "http://127.0.0.1:$PORT/proxy-w" '{env: {ANTHROPIC_AUTH_TOKEN: "P1-secret", ANTHROPIC_BASE_URL: $base}}' \
    > "$SETTINGS"
kill "$HOLDER"
wait "$WATCH"
check "a watch that waited while the machine went to proxy, where rotation is off: it stays on p1" \
    '[ "$(env_token)" = P1-secret ] && [ "$(live_access)" = W-token ] && ! grep -q "^Switched" "$T/out"'
check "...and own keeps no copy of p1" \
    '[ "$(jq -s "[.[] | select(.env.ANTHROPIC_AUTH_TOKEN == \"P1-secret\")] | length" "$STORE"/*.json)" = 1 ]'
close_session

# The login in use is renewed by the sessions that run on it, and the refresh leaves it to them. Where none sends a
# request, as where only Claude Desktop runs, which keeps a sign-in of its own, its access token runs out, and what its
# account has left can't be read anymore: a machine went back to an account at its weekly limit that way, by a reading
# 29 hours old (2026-12-31). So claude-switch renews it before it reads, with claude plugin list on the live login
# itself, as a session that starts does. claude auth status renews none there, where the migrations of Claude Code are
# done.
export HOME=$T/home-renew
SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
cp "$HERE/fake-claude.sh" "$T/bin/claude-renews"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py" "$T/bin/claude-renews"
export REAL_CLAUDE=$T/bin/claude-renews
printf '{}\n' > "$SETTINGS"
LOGIN=$HOME/.claude/.credentials.json R=r@example.com_org-r-00
jq -n '{claudeAiOauth: {accessToken: "R-token", refreshToken: "R-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$LOGIN"
jq -n '{oauthAccount: {emailAddress: "r@example.com", accountUuid: "acct-r", organizationUuid: "org-r-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true,
        migrationVersion: 15}' > "$HOME/.claude.json"
jq -n --arg base "http://127.0.0.1:$PORT/gw7" '{kind: "key", name: "gw7", env: {ANTHROPIC_AUTH_TOKEN: "G7-secret",
        ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_gw7.json"
chmod 600 "$LOGIN" "$HOME/.claude.json" "$STORE"/*.json
answer /api/oauth/usage R-token 200 "$(week 60 $(($(now) + 3 * DAY)) 10)"
answer /key/info G7-secret 200 "$(budget 1 $(($(now) + 10 * DAY)))"
# The access token of the login in use good for MS more, or run out MS ago when negative. asked says what claude is
# asked to do from then on. MS
expires_in() {
    jq --argjson at $(($(now) + $1)) '.claudeAiOauth.expiresAt = $at' "$LOGIN" > "$T/c" && cat "$T/c" > "$LOGIN"
    : > "$T/calls"
}
asked() { sed 's/.*|args=//' "$T/calls"; }
stored() { jq -r .login.claudeAiOauth.accessToken "$STORE/$R.json"; }
# The reading of the account from MS ago, and the last try that failed long ago, so the next one reads again. MS
read_ago() {
    jq --argjson at $(($(now) - $1)) '.at = $at | .errorAt = 0' "$STORE/.usage/$R.json" > "$T/r" \
        && mv "$T/r" "$STORE/.usage/$R.json"
}
# NEXT is the access token the next renewal gives, whose week is used up to PERCENT. PERCENT
renewed_next() {
    NEXT=acc-$(($(cat "$T/n" 2>/dev/null || echo 0) + 1))
    answer /api/oauth/usage "$NEXT" 200 "$(week "$1" $(($(now) + 3 * DAY)) 10)"
    read_ago $((29 * 3600000))
}
"$SCRIPT" auto order max > /dev/null 2>&1
"$SCRIPT" list > /dev/null 2>&1
expires_in -60000
renewed_next 100
ANTHROPIC_API_KEY=leak CLAUDECODE=1 "$SCRIPT" auto on > "$T/out" 2>&1
check "the login in use ran out: auto on renews it first, with claude plugin list on the live login itself" \
    '[ "$(asked)" = "[plugin][list]" ] && grep -qF "|cfg=|cwd=$HOME|" "$T/calls"'
check "the login in use ran out: no update, no extra traffic, no connectors, no API key, nothing of a calling session" \
    'grep -qF "|noupd=1|quiet=1|connectors=false|apikey=|claudeenv=0|" "$T/calls"'
check "the login in use ran out: the renewed login goes to its account" '[ "$(stored)" = "$NEXT" ]'
check "the login in use ran out: read with it, the machine leaves the account at its limit" \
    'marked gw7 && grep -q "^r@example.com: refreshed, access token good for " "$T/out" \
    && grep -q "^Switched to gw7: r@example.com reached its weekly limit, until " "$T/out"'
# A gateway key in use leaves the login beside it as it is.
expires_in -60000
"$SCRIPT" auto > "$T/out" 2>&1
check "a gateway key in use: the login beside it isn't renewed" '[ -z "$(asked)" ]'
# With room again the machine stays on it.
renewed_next 60
by_hand r@example.com
open_session
"$SCRIPT" watch > "$T/out" 2>&1
check "the watch: the login in use renewed first, and the machine stays on the account with room" \
    '[ "$(asked)" = "[plugin][list]" ] && [ "$(stored)" = "$NEXT" ] && marked r@example.com'
expires_in 600000
"$SCRIPT" watch > "$T/out" 2>&1
check "the login in use has 10 minutes left: not renewed" '[ -z "$(asked)" ]'
expires_in 120000
renewed_next 60
"$SCRIPT" watch > "$T/out" 2>&1
check "the login in use has less than 5 minutes left: renewed before the watch reads" \
    '[ "$(asked)" = "[plugin][list]" ] && [ "$(stored)" = "$NEXT" ]'
expires_in 0
jq 'del(.claudeAiOauth.expiresAt)' "$LOGIN" > "$T/c" && cat "$T/c" > "$LOGIN"
"$SCRIPT" auto > "$T/out" 2>&1
check "a login that says no end: not renewed" '[ -z "$(asked)" ]'
expires_in -60000
renewed_next 60
"$SCRIPT" auto > "$T/out" 2>&1
check "auto: the login in use renewed before it says the best account" \
    '[ "$(asked)" = "[plugin][list]" ] && grep -q "^r@example.com: refreshed, access token good for " "$T/out" \
    && grep -q "^The best account with room now is r@example.com.$" "$T/out"'
# list, its prompt and list --json --refresh show what the account has left now, not what it had before.
for command in list prompt "list --json --refresh"; do
    expires_in -3600000
    renewed_next 88
    if [ "$command" = prompt ]; then
        printf 'q\n' | script -qfc "$SCRIPT" /dev/null > "$T/out" 2>&1
    else
        "$SCRIPT" $command > "$T/out" 2>&1
    fi
    check "$command: the login in use renewed first, so it shows what the account has left now" \
        '[ "$(asked)" = "[plugin][list]" ] && grep -aqE "12% (left )?until " "$T/out" && ! grep -aq "refreshed" "$T/out" \
        && [ "$(stored)" = "$NEXT" ]'
done
: > "$T/calls"
"$SCRIPT" list > /dev/null 2>&1
check "list: a login in use with time left isn't renewed" '[ -z "$(asked)" ]'
expires_in -60000
"$SCRIPT" list --json > "$T/out" 2>/dev/null
check "list --json alone reads nothing, so it renews nothing" '[ -z "$(asked)" ] && jq -e .ok "$T/out"'
"$SCRIPT" auto on --dry-run --json > "$T/out" 2>/dev/null
check "a dry run renews nothing" '[ -z "$(asked)" ] && jq -e .ok "$T/out" && [ "$(live_access)" = "$NEXT" ]'
# One that can't be written back, as a container binds the login of its host read-only, would be used up for all.
chmod 400 "$LOGIN"
"$SCRIPT" list > "$T/out" 2>&1
check "a login that can't be written back isn't renewed" '[ -z "$(asked)" ] && grep -q "^\* r@example.com " "$T/out"'
chmod 600 "$LOGIN"
# Not renewed, offline say: said, and an old reading shows the time it's from, never as if it were read now.
FAKE_MODE=offline "$SCRIPT" watch > "$T/out" 2>&1
check "the login in use can't be renewed: the watch says so" \
    'grep -qx "r@example.com: its login wasn.t renewed this time, what it has left can.t be read until it is" "$T/out"'
# What LEFT shows for the account by a reading from MS ago that can't be renewed. MS
left_by() {
    read_ago "$1"
    FAKE_MODE=offline "$SCRIPT" list 2>/dev/null | sed -n 's/^\* r@example.com .* \(12% until .*\)$/\1/p'
}
LEFT=$(left_by $((30 * 3600000)))
TAKEN=$(date -d "30 hours ago" +%d/%m)
check "list: a reading more than an hour old shows the time it's from" \
    '[[ $LEFT =~ ^12%\ until\ [A-Z][a-z]{2}\ [0-9]{2}:[0-9]{2},\ read\ $TAKEN\ [0-9]{2}:[0-9]{2}$ ]]'
LEFT=$(left_by 1800000)
check "list: a reading of the last hour shows as it is" '[[ $LEFT =~ ^12%\ until\ [A-Z][a-z]{2}\ [0-9]{2}:[0-9]{2}$ ]]'
# claude stopped between its request for a new login and the answer has used the old one up, and the account would be
# signed out: a terminal that closes, as a Ctrl+C there, reaches claude-switch and never the claude it waits for.
expires_in -60000
renewed_next 60
FAKE_DELAY=2 setsid "$SCRIPT" list > "$T/out" 2>&1 &
PID=$!
for _ in $(seq 200); do [ ! -s "$T/calls" ] || break; sleep 0.05; done
kill -HUP -- -"$PID"
wait "$PID"
rc=$?
check "the terminal closes while the login in use is renewed: claude finishes, and the next run keeps the new login" \
    '[ "$rc" -ne 0 ] && [ "$(live_access)" = "$NEXT" ] && marked r@example.com && [ "$(stored)" = "$NEXT" ]'
# Refused: claude empties the tokens. The account is marked signed out, said with the command that signs it in again,
# and automatic switching goes on to another account.
expires_in -60000
: > "$T/notify"
FAKE_MODE=dead "$SCRIPT" watch > "$T/out" 2>&1
check "the login in use refused: its account marked signed out, said with the command" \
    '[ "$(jq -r .dead "$STORE/$R.json")" != null ] \
    && grep -qx "r@example.com: the login was refused, sign in again: claude-switch login r@example.com" "$T/out" \
    && grep -q "Claude account r@example.com is signed out Sign in again: claude-switch login r@example.com" "$T/notify"'
check "the login in use refused: the machine goes on to another account" 'marked gw7'
# A claude that keeps the login elsewhere takes it out of the file: nobody refused it.
jq 'del(.dead)' "$STORE/$R.json" > "$T/r" && cat "$T/r" > "$STORE/$R.json"
jq .login "$T/r" > "$LOGIN"
by_hand r@example.com
expires_in -60000
FAKE_MODE=moved "$SCRIPT" watch > "$T/out" 2>&1
check "the login in use gone from the file: not marked signed out" \
    '[ "$(asked)" = "[plugin][list]" ] && [ "$(jq -r .dead "$STORE/$R.json")" = null ] && ! grep -q refused "$T/out"'
close_session

# What is added comes last (Lucas, 2027-01-01: "Any new thing that is added should come after and not imediately
# started. It should be by default in the end of the priority list"). Each part on a home of its own: NAME.
new_home() {
    export HOME=$T/$1
    SHARE=$HOME/.local/share/claude-switch STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
    mkdir -p "$HOME/.claude/sessions" "$STORE" "$HOME/.local/share"
    chmod 700 "$STORE"
    cp -r "$T/home/.local/share/claude-switch" "$HOME/.local/share/"
    printf '{}\n' > "$SETTINGS"
    chmod 600 "$SETTINGS"
    open_session
}
# The machine on n@example.com, a Max plan with room.
on_max() {
    jq -n '{claudeAiOauth: {accessToken: "N-token", refreshToken: "N-refresh", expiresAt: 4102444800000,
            refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
    jq -n '{oauthAccount: {emailAddress: "n@example.com", accountUuid: "acct-n", organizationUuid: "org-n-0000",
            organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"},
            hasCompletedOnboarding: true}' > "$HOME/.claude.json"
    chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json"
    answer /api/oauth/usage N-token 200 "$(week 20 $(($(now) + 3 * DAY)) 10)"
}
N=n@example.com_org-n-00
order_of() { tr '\n' ' ' < "${1:-$STORE/.order}" 2>/dev/null; }
# Adds the gateway key NAME, with a budget. NAME [OPTIONS of key add]
add_key() {
    local name=$1
    shift
    answer /key/info "$name-secret" 200 "$(budget 1.0 $(($(now) + DAY)))"
    printf '%s-secret\n' "$name" | "$SCRIPT" key add "$name" --base-url "http://127.0.0.1:$PORT/$name" "$@" > "$T/out" 2>&1
}
add_api() { printf 'sk-ant-api03-new\n' | "$SCRIPT" add --method api-key --name api > "$T/out" 2>&1; }
# A fallback another program adds, --last.
add_fallback() {
    printf 'fb-secret\n' | "$SCRIPT" add --method gateway-key --name fb --last \
        --field "base_url=http://127.0.0.1:$PORT/fb" > "$T/out" 2>&1
}

new_home new-api
on_max
"$SCRIPT" auto on > /dev/null 2>&1
add_api
check "new last: an API key added beside a Max with room, the machine stays" 'marked n@example.com && [ -z "$(env_token)" ]'
check "new last: the key is last, in an order of the group" '[ "$(order_of)" = "$N.json key_api.json " ] \
    && [ "$(rows)" = "n@example.com api " ]'
check "new last: said to come after the others" 'grep -qx "Kept api. Automatic switching puts it after the others:" "$T/out" \
    && grep -qx "It stays on n@example.com, the best account with room." "$T/out"'
add_key gw
check "new last: a gateway key added with key add, the machine stays, the key last" \
    'marked n@example.com && [ -z "$(env_token)" ] && [ "$(rows)" = "n@example.com api gw " ]'
check "new last: key add says it comes after the others" \
    'grep -qx "Kept the gateway key gw. Automatic switching puts it after the others:" "$T/out"'
# An Ultra ranks first by kind: added after the keys, it stays after them.
answer /api/oauth/usage W2-access 200 "$(week 10 $(($(now) + DAY)))"
sign_in_w() { STUB_EMAIL=w@example.com STUB_TOKEN=W2 STUB_ORG=org-w-0000 "$SCRIPT" login > "$T/out" 2>&1; }
sign_in_w
check "new last: a second one added comes after the first, though its kind ranks first" \
    'marked n@example.com && [ "$(rows)" = "n@example.com api gw w@example.com " ]'
before=$(order_of)
sign_in_w
check "new last: the last one signed in again is said as before" '[ "$(order_of)" = "$before" ] \
    && grep -qx "w@example.com was already here, its login is renewed. Automatic switching ranks it with the others:" "$T/out"'
"$SCRIPT" order n@example.com api w@example.com gw > /dev/null 2>&1
before=$(order_of)
sign_in_w
check "new last: an account signed in again doesn't move" '[ "$(order_of)" = "$before" ]'
printf 'gw-secret2\n' | "$SCRIPT" key renew gw > /dev/null 2>&1
check "new last: a key renewed doesn't move" '[ "$(order_of)" = "$before" ]'
answer /api/oauth/usage N-token 200 "$(week 100 $(($(now) + 3 * DAY)) 10)"
stale "$N"
"$SCRIPT" watch > /dev/null 2>&1
check "new last: the one added is used once none before it has room" 'marked api'
answer /api/oauth/usage N-token 200 "$(week 20 $(($(now) + 3 * DAY)) 10)"
week_passed "$N"
"$SCRIPT" watch > /dev/null 2>&1
# The kinds chosen rank what is added later too, order --by-kind without a kind as well.
"$SCRIPT" order --by-kind > /dev/null 2>&1
check "new last: order --by-kind without a kind is kept" '[ "$(cat "$STORE/.auto-order" 2>/dev/null)" = "ultra key max" ] \
    && [ ! -e "$STORE/.order" ]'
add_key gw2
check "new last: with the kinds chosen, a new key ranks by kind" '[ ! -e "$STORE/.order" ] \
    && [[ $(rows) == "w@example.com "*" n@example.com " ]] \
    && grep -qx "Kept the gateway key gw2. Automatic switching ranks it with the others:" "$T/out"'
"$SCRIPT" auto order max > /dev/null 2>&1
"$SCRIPT" order --by-kind > /dev/null 2>&1
check "new last: order --by-kind keeps the kinds chosen before" '[ "$(cat "$STORE/.auto-order")" = "max ultra key" ]'
add_api_2() { printf 'sk-ant-api03-other\n' | "$SCRIPT" add --method api-key --name api2 > "$T/out" 2>&1; }
add_api_2
check "new last: auto order KIND chosen before an add ranks the new one by kind" '[ ! -e "$STORE/.order" ]'
# An order made after the kinds were chosen goes before them, and takes the new one at its end.
"$SCRIPT" order gw2 n@example.com > /dev/null 2>&1
add_key gw3
check "new last: last in an order set after the kinds" '[ "$(tail -n 1 "$STORE/.order")" = key_gw3.json ]'

new_home new-ultra
on_max
"$SCRIPT" auto on > /dev/null 2>&1
sign_in_w
check "new last: an Ultra signed in beside a Max with room, the machine stays" \
    'marked n@example.com && [ "$(rows)" = "n@example.com w@example.com " ] \
    && grep -qx "Added w@example.com. Automatic switching puts it after the others:" "$T/out"'

# A store an earlier claude-switch left, with two accounts and no order: by kind until the next add.
new_home new-before
on_max
jq -n '{kind: "key", name: "api", env: {ANTHROPIC_API_KEY: "K-secret"}}' > "$STORE/key_api.json"
chmod 600 "$STORE/key_api.json"
"$SCRIPT" auto on > /dev/null 2>&1
"$SCRIPT" watch > /dev/null 2>&1
check "new last: a store with no order ranks by kind until the next add" '[ ! -e "$STORE/.order" ] && marked api'
add_key gw
check "new last: the next add keeps the order there was, then the new one" \
    '[ "$(order_of)" = "key_api.json $N.json key_gw.json " ] && marked api'

# The key settings.json holds, kept with key import.
new_home new-import
on_max
"$SCRIPT" list > /dev/null 2>&1
jq -n --arg base "http://127.0.0.1:$PORT/imp" '{env: {ANTHROPIC_AUTH_TOKEN: "imp-secret", ANTHROPIC_BASE_URL: $base}}' \
    > "$SETTINGS"
"$SCRIPT" key import imp > /dev/null 2>&1
check "new last: key import comes last" '[ "$(order_of)" = "$N.json key_imp.json " ]'

new_home new-fallback
on_max
"$SCRIPT" auto on > /dev/null 2>&1
add_fallback
check "new last: a --last account makes no order, and is said to come after the others" '[ ! -e "$STORE/.order" ] \
    && grep -qx "Kept fb. Automatic switching puts it after the others:" "$T/out"'
add_api
check "new last: what is added later goes behind a --last account too, and the order names both" \
    '[ "$(order_of)" = "$N.json key_fb.json key_api.json " ] && [ "$(rows)" = "n@example.com fb api " ] \
    && grep -qx "Kept api. Automatic switching puts it after the others:" "$T/out"'
"$SCRIPT" order fb n@example.com > /dev/null 2>&1
add_key gw
check "new last: the order there was, then the new one" \
    '[ "$(order_of)" = "key_fb.json $N.json key_api.json key_gw.json " ]'
"$SCRIPT" key remove fb > /dev/null 2>&1
add_fallback
check "new last: a removed account added again doesn't get its old place back" \
    '! grep -q key_fb "$STORE/.order" && [ "$(rows)" = "n@example.com api gw fb " ]'

# A key added --last, then an Ultra signed in: the key first, then the Ultra, both named, and the machine stays.
new_home new-behind-fallback
"$SCRIPT" auto on > /dev/null 2>&1
add_fallback
sign_in_w
check "new last: an Ultra signed in after a --last key comes behind it, both named" \
    '[ "$(order_of)" = "key_fb.json w@example.com_org-w-00.json " ] && marked fb \
    && grep -qx "Added w@example.com. Automatic switching puts it after the others:" "$T/out"'

# A key claude-switch keeps because settings.json holds it ranks before the --last ones while no order names them.
new_home new-found
add_fallback
jq -n --arg base "http://127.0.0.1:$PORT/found" \
    '{env: {ANTHROPIC_AUTH_TOKEN: "found-secret", ANTHROPIC_BASE_URL: $base}}' > "$SETTINGS"
"$SCRIPT" list > /dev/null 2>&1
check "new last: an account found in use ranks before a --last one no order names" \
    '[ "$(rows)" = "127.0.0.1 fb " ] && [ ! -e "$STORE/.order" ]'

# The first account of a group has nothing to come after, nor has one with only fallbacks behind it.
new_home new-first
"$SCRIPT" auto on > /dev/null 2>&1
add_api
check "new last: the first account makes no order, said as before" '[ ! -e "$STORE/.order" ] \
    && grep -qx "Kept api. Automatic switching ranks it with the others:" "$T/out"'
new_home new-backup
on_max
"$SCRIPT" auto on > /dev/null 2>&1
add_api
printf 'sk-ant-oat01-new\n' | "$SCRIPT" add --method long-lived-token --name token --backup-of n@example.com \
    > "$T/out" 2>&1
check "new last: a backup follows its account, said as before" '[ "$(rows)" = "n@example.com token api " ] \
    && grep -qx "Kept token. Automatic switching ranks it with the others:" "$T/out"'

# Moved to a group with no order, a key goes to the end of its list, whatever it ranks by.
new_home new-move
on_max
for name in p1 p2; do
    jq -n --arg name "$name" --arg base "http://127.0.0.1:$PORT/$name" '{kind: "key", name: $name, group: "proxy",
        env: {ANTHROPIC_AUTH_TOKEN: ($name + "-secret"), ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_$name.json"
    chmod 600 "$STORE/key_$name.json"
done
add_key aa
"$SCRIPT" group move aa proxy > /dev/null 2>&1
check "new last: moved to another group, last in its list" \
    '[ "$(order_of "$STORE/.groups/proxy/.order")" = "key_p1.json key_p2.json key_aa.json " ]'

close_session

printf '%d passed, %d failed\n' "$passes" "$fails"
[ "$fails" -eq 0 ]
