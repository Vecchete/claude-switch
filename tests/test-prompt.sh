#!/usr/bin/env bash
# Usage: test-prompt.sh SCRIPT USAGE_PY. The prompt claude-switch opens in a terminal, driven by its keys on scratch
# HOMEs: the accounts in their order and how they move, the checkboxes of automatic switching, a, r, d and q, and how it
# draws. windows/tests/run.sh runs it against the Windows port too, and windows/tests/test-prompt.py drives that one in a
# console of Windows.
set -u
SCRIPT=$(readlink -f "$1")
USAGE_PY=$(readlink -f "$2")
HERE=$(dirname "$(readlink -f "$0")")
T=$(mktemp -d "${TMPDIR:-/tmp}/claude-switch-prompt.XXXXXX")
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
export SHELL=/bin/bash TZ=UTC TERM=xterm FAKE_STATE=$T FAKE_DESKTOP_LOG=$T/desktop.log \
    FAKE_SYSTEMCTL_LOG=$T/systemctl.log no_proxy=127.0.0.1
unset CLAUDE_CONFIG_DIR ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL CLAUDE_CODE_OAUTH_TOKEN \
    CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY ANTHROPIC_PROFILE http_proxy https_proxy \
    HTTP_PROXY HTTPS_PROXY
mkdir -p "$T/bin"
# claude runs here only for a sign-in, which this one logs and leaves without a login.
printf '#!/bin/sh\necho "$*" >> %q\n' "$T/calls" > "$T/bin/claude"
cp "$HERE/fake-systemctl.sh" "$T/bin/systemctl"
cp "$HERE/fake-notify.sh" "$T/bin/notify-send"
chmod +x "$T/bin/"*
export PATH=$T/bin:$PATH

printf '{}\n' > "$T/answers.json"
python3 -I "$HERE/fake-usage.py" "$T/port" "$T/answers.json" "$T/requests" &
for _ in $(seq 100); do [ -s "$T/port" ] && break; sleep 0.1; done
PORT=$(cat "$T/port")
export CLAUDE_SWITCH_ANTHROPIC_URL=http://127.0.0.1:$PORT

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
week() {
    jq -n --argjson used "$1" --arg resets "$(iso "$2")" '{seven_day: {utilization: $used, resets_at: $resets},
        limits: [{kind: "weekly_all", percent: $used, resets_at: $resets}, {kind: "session", percent: 0, resets_at: $resets}]}'
}
budget() {
    jq -n --argjson spend "$1" --arg resets "$(iso "$2")" '{info: {spend: $spend, max_budget: 25, budget_reset_at: $resets}}'
}
env_token() { jq -r '.env // {} | (.ANTHROPIC_AUTH_TOKEN // "") + (.ANTHROPIC_API_KEY // "")' "$SETTINGS" 2>/dev/null; }
marked() { "$SCRIPT" list 2>/dev/null | grep -qE "^\* $1 "; }
set_env() { jq "$1" "$SETTINGS" > "$SETTINGS.edit" && mv "$SETTINGS.edit" "$SETTINGS"; }
no_secret() { ! grep -qE -- '-secret' "$T/out"; }
# The output of the prompt as the screen shows it line by line: without its escape sequences and returns.
plain() { sed -E 's/\x1b\[[0-9;?]*[A-Za-z]//g; s/\r//g' "$T/out"; }
# How many times the prompt listed the accounts.
listings() { plain | grep -c '^Claude Code accounts$'; }
# The rows of the accounts as the prompt drew them, in order, by their name: the first COUNT, or the last COUNT,
# those of the last block drawn. first|last COUNT
rows() { plain | grep -E '^ [ >] +[0-9]+\) ' | "$([ "$1" = first ] && echo head || echo tail)" -n "$2"; }
names() { rows "$@" | sed -E 's/^ [ >] +[0-9]+\) ([^ ]+).*/\1/' | tr '\n' ' '; }
# The account chosen in the first or the last block. first|last COUNT
chosen() { rows "$@" | grep -E '^ > ' | sed -E 's/^ > +[0-9]+\) ([^ ]+).*/\1/'; }
# TEXT shows in the output of the prompt past its first SEEN bytes, within 10 s, or longer where PATIENCE says so. TEXT SEEN
shows() {
    local _
    for _ in $(seq $((70 + PATIENCE * 10))); do
        tail -c +$(($2 + 1)) "$T/out" 2>/dev/null | grep -aqF -- "$1" && return 0
        sleep 0.1
    done
    return 1
}
# Runs the prompt in a terminal of COLUMNS_ columns, 100 unless set, and types each KEYS once TEXT shows past what the
# keys before it showed: KEYS as printf %b writes them, so \n is Enter and \e an escape. KEYS that start with ! run as a
# command here instead, and an empty TEXT is waited for by nobody. EXITED says whether the prompt ended by itself within
# PATIENCE seconds of the last KEYS, with the input still open. The input ends then, or at a TEXT that doesn't show, and
# a prompt that runs on 7 s longer than that is stopped. [TEXT KEYS]...
drive() {
    local seen=0 pid _
    rm -f "$T/in" "$T/out"
    mkfifo "$T/in"
    # A command put in the background here ignores Ctrl+C, and a shell can't trap what it was started ignoring, so the
    # prompt gets it back, as it has it in a terminal.
    python3 -I -c 'import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp("script", sys.argv)' \
        -qfc "stty cols ${COLUMNS_:-100} rows 40; exec $(printf %q "$SCRIPT")" /dev/null < "$T/in" > "$T/out" 2>&1 &
    pid=$!
    exec 7> "$T/in"
    while [ $# -ge 2 ]; do
        [ -z "$1" ] || shows "$1" "$seen" || break
        seen=$(stat -c %s "$T/out")
        if [ "${2:0:1}" = "!" ]; then
            eval "${2:1}"
        else
            printf '%b' "$2" >&7
        fi
        shift 2
    done
    EXITED=""
    for _ in $(seq $((PATIENCE * 10))); do
        kill -0 "$pid" 2>/dev/null || { EXITED=yes; break; }
        sleep 0.1
    done
    exec 7>&-
    for _ in $(seq $((70 + PATIENCE * 10))); do
        kill -0 "$pid" 2>/dev/null || break
        sleep 0.1
    done
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
}
KEYS="q: quit"
KIND='Which kind of account? ' NAME='Name of the key: ' URL='Gateway URL (Enter for the Anthropic API): '
SWITCH="Switch to it once it's added? [y/N] "

# A claude.ai account kept on this HOME. EMAIL ORGANIZATION UUID [NAME [TIER [TOKEN]]]
kept() {
    jq -n --arg email "$1" --arg org "$2" --arg uuid "$3" --arg name "${4:-}" --arg tier "${5:-default_claude_pro}" \
        --arg token "${6:-$1-access}" '{name: $name, login: {claudeAiOauth: {accessToken: $token,
        refreshToken: ($email + "-refresh"), expiresAt: 4102444800000, refreshTokenExpiresAt: 4102444800000,
        rateLimitTier: $tier, subscriptionType: (if $tier == "default_claude_pro" then "pro" else "max" end)}},
        oauthAccount: {emailAddress: $email, accountUuid: $uuid, organizationUuid: $org,
        organizationRateLimitTier: $tier}}' > "$STORE/$1_${2:0:8}.json"
    chmod 600 "$STORE/$1_${2:0:8}.json"
}
# A new HOME: the claude.ai account a@example.com live, b@example.com and p1@example.com kept, the gateway keys gw1 and
# gw2 kept, and settings.json with no key. Without usage.py, as on a machine where only the script was copied: the
# accounts keep the order of their files. NAME
fresh() {
    export HOME=$T/$1
    STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json
    mkdir -p "$HOME/.claude/sessions" "$STORE"
    chmod 700 "$STORE"
    jq -n '{claudeAiOauth: {accessToken: "A-access", refreshToken: "A-refresh", expiresAt: 4102444800000,
            refreshTokenExpiresAt: 4102444800000, subscriptionType: "max"}}' > "$HOME/.claude/.credentials.json"
    jq -n '{oauthAccount: {emailAddress: "a@example.com", accountUuid: "acct-a", organizationUuid: "org-of-a-0000"},
            hasCompletedOnboarding: true}' > "$HOME/.claude.json"
    kept b@example.com org-of-b-0000 22222222-0000-0000-0000-000000000000
    kept p1@example.com org-of-p-0000 33333333-0000-0000-0000-000000000000
    jq -n '{kind: "key", name: "gw1", env: {ANTHROPIC_AUTH_TOKEN: "G1-secret", ANTHROPIC_BASE_URL: "https://gw1.example"}}' \
        > "$STORE/key_gw1.json"
    jq -n '{kind: "key", name: "gw2", env: {ANTHROPIC_AUTH_TOKEN: "G2-secret", ANTHROPIC_BASE_URL: "https://gw2.example"}}' \
        > "$STORE/key_gw2.json"
    printf '{}\n' > "$SETTINGS"
    chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$SETTINGS" "$STORE"/*.json
    # The seconds the prompt has for what a key asks: 3, and a few looks at the accounts where one takes that long, as on
    # a busy computer with jq 1.6, which starts slowly.
    SECONDS=0
    "$SCRIPT" list > /dev/null 2>&1
    PATIENCE=$((3 + SECONDS * 4))
}
# The number the prompt gives FILE without usage.py: the order of the files.
row_of() {
    local row=0 file
    for file in "$STORE"/*.json; do
        row=$((row + 1))
        [ "$file" != "$1" ] || break
    done
    printf '%s\n' "$row"
}

# What it shows, and q.
fresh shows
drive "$KEYS" q
check "q: ends it" '[ -n "$EXITED" ] && [ "$(listings)" = 1 ]'
check "the accounts, in the order of their files without usage.py" \
    '[ "$(names first 5)" = "a@example.com b@example.com gw1 gw2 p1@example.com " ]'
check "it opens on the active account, marked" \
    '[ "$(chosen first 5)" = a@example.com ] && rows first 5 | grep "a@example.com" | grep -qE " active$"'
check "a row: the plan and until when the sign-in lasts" 'rows first 5 | grep " b@example.com " | grep -qE " pro +until [0-9]{2}/"'
check "a key: its URL and its kind" 'rows first 5 | grep " gw1 " | grep -q "https://gw1.example  key"'
check "the checkboxes" 'plain | grep -qx "   \[ \] Switch automatically to the first account with room" \
    && plain | grep -qx "       \[ \] Switch at the 5-hour limit too"'
check "the keys" 'plain | grep -q "Enter: switch to it    Up/Down: choose    Shift+Up/Down or +/-: move it" \
    && plain | grep -q "a: add an account    r: rename it    d: delete it    q: quit"'
check "the chosen row shows in reverse" 'grep -qaF $'"'"'\e[7m > 1) a@example.com'"'"' "$T/out"'
check "the cursor hidden while it waits, and shown again at the end" \
    '[ "$(grep -ao $'"'"'\e\[?25[lh]'"'"' "$T/out" | head -1)" = $'"'"'\e[?25l'"'"' ] \
    && [ "$(grep -ao $'"'"'\e\[?25[lh]'"'"' "$T/out" | tail -1)" = $'"'"'\e[?25h'"'"' ]'
drive "$KEYS" '\e[B' "$KEYS" '\e[B' "$KEYS" '\e[A' "$KEYS" q
check "Down and Up choose, drawn over the block before" \
    '[ "$(chosen last 5)" = b@example.com ] && grep -qaF $'"'"'\e[11A'"'"' "$T/out" && [ "$(listings)" = 1 ]'
drive "$KEYS" j "$KEYS" j "$KEYS" k "$KEYS" 4 "$KEYS" q
check "j and k choose, and a number" '[ "$(chosen last 5)" = gw2 ]'
drive "$KEYS" '\e[F' "$KEYS" q
check "End: the last checkbox, with its keys" \
    'plain | grep -qx "     > \[ \] Switch at the 5-hour limit too" && plain | grep -q "Enter or Space: turn it on or off"'
drive "$KEYS" '\e'
check "Esc ends it" '[ -n "$EXITED" ]'
drive "$KEYS" '\x04'
check "Ctrl+D ends it" '[ -n "$EXITED" ]'
drive "$KEYS" '\x03'
check "Ctrl+C ends it, and the cursor shows again" \
    '[ -n "$EXITED" ] && [ "$(grep -ao $'"'"'\e\[?25[lh]'"'"' "$T/out" | tail -1)" = $'"'"'\e[?25h'"'"' ]'
drive "$KEYS" x "$KEYS" q
check "another key does nothing" '[ -n "$EXITED" ] && [ "$(listings)" = 1 ] && marked a@example.com'

# Enter switches to the account chosen, as a number and Enter did, and ends the prompt.
drive "$KEYS" 2 "$KEYS" '\n'
check "a number and Enter: switched to that row, the prompt ends" \
    '[ -n "$EXITED" ] && marked b@example.com && plain | grep -q "^Switched to b@example.com.$"'
drive "$KEYS" '\e[A' "$KEYS" '\n'
check "Up and Enter: switched" 'marked a@example.com'
drive "$KEYS" 4 "$KEYS" ' ' "$KEYS" q
check "Space on an account switches nothing" 'marked a@example.com'

# r renames the account chosen, d deletes it, no by default. A refusal ends that, not the prompt.
B_FILE=$STORE/b@example.com_org-of-b.json P_FILE=$STORE/p1@example.com_org-of-p.json
drive "$KEYS" "$(row_of "$B_FILE")" "$KEYS" r "New name for b@example.com (Enter to keep it): " 'second\n' "$KEYS" q
check "r: the account chosen renamed, and back to the list" \
    '[ "$(jq -r .name "$B_FILE")" = second ] && plain | grep -q "^Renamed b@example.com to second.$" && [ "$(listings)" = 2 ]'
check "r: it stays chosen" '[ "$(chosen last 5)" = second ]'
drive "$KEYS" "$(row_of "$B_FILE")" "$KEYS" r "New name for second (Enter to keep it): " '\n' "$KEYS" q
check "r, Enter: the name stays" '[ "$(jq -r .name "$B_FILE")" = second ]'
drive "$KEYS" "$(row_of "$B_FILE")" "$KEYS" r "(Enter to keep it): " 'gw1\n' "$KEYS" q
check "r, a name another account has: refused, the prompt goes on" \
    'plain | grep -q "Another account is already called gw1" && [ "$(jq -r .name "$B_FILE")" = second ] && [ "$(listings)" = 2 ]'
drive "$KEYS" '\e[F' "$KEYS" r "$KEYS" d "$KEYS" '\e[A' "$KEYS" '\e[A' "$KEYS" q
check "r and d on a checkbox: nothing, the prompt goes on" \
    '! plain | grep -qE "New name|Delete " && [ "$(listings)" = 1 ] && [ "$(chosen last 5)" = p1@example.com ]'
drive "$KEYS" "$(row_of "$P_FILE")" "$KEYS" d "Delete p1@example.com? [y/N] " '\n' "$KEYS" q
check "d, Enter: kept, and back to the list" '[ -e "$P_FILE" ] && [ "$(listings)" = 2 ]'
drive "$KEYS" "$(row_of "$P_FILE")" "$KEYS" d "Delete p1@example.com? [y/N] " 'y\n' "$KEYS" q
check "d, y: deleted, and back to the list" \
    'plain | grep -q "^Deleted p1@example.com.$" && [ ! -e "$P_FILE" ] && [ "$(listings)" = 2 ]'
drive "$KEYS" d "Delete a@example.com? [y/N] " 'y\n' "$KEYS" q
check "d on the account Claude Code is on: refused, the prompt goes on" \
    'plain | grep -q "a@example.com is the account Claude Code is on" && ls "$STORE"/a@example.com_*.json && [ "$(listings)" = 2 ]'
mkdir -p "$T/nobody/.claude"
HOME=$T/nobody drive "$KEYS" d "$KEYS" q
check "no account: said, and d says there is none to delete" \
    'plain | grep -q "No account yet: a adds one." && plain | grep -q "^There is no account to delete.$"'

# Without usage.py too, a move is kept and shown.
drive "$KEYS" '\e[1;2B' "$KEYS" q
check "without usage.py: a move kept" \
    '[ "$(head -n 2 "$STORE/.order" | tr "\n" " ")" = "b@example.com_org-of-b.json a@example.com_org-of-a.json " ]'
drive "$KEYS" q
check "without usage.py: the next listing in that order" '[ "$(names first 4)" = "second a@example.com gw1 gw2 " ]'

# a asks the kind of a new account: s signs a subscription in, k keeps a key. Each answer is typed once its question
# shows, as a person would. The key shows as it's typed or pasted.
fresh add
drive "$KEYS" a "$KIND" 'k\n' "$NAME" 'k9\n' "$URL" '\n' "$SWITCH" '\n' "Gateway key for k9: " 'K9-secret\n' "$KEYS" q
check "a: the question" 'plain | grep -q "Which kind of account? " \
    && plain | grep -q "s) A subscription, signed in with the browser" && plain | grep -q "k) An API key or a gateway key"'
check "a, k without a URL: an Anthropic API key" \
    '[ "$(jq -r .env.ANTHROPIC_API_KEY "$STORE/key_k9.json")" = K9-secret ] \
    && [ "$(jq -r ".env.ANTHROPIC_BASE_URL // \"none\"" "$STORE/key_k9.json")" = none ]'
check "a, k: kept, and back to the list" 'plain | grep -q "Kept the gateway key k9" && [ "$(listings)" = 2 ]'
check "a, k: the key shows as it's pasted" 'plain | grep "Gateway key for k9: " | grep -q "K9-secret"'
check "a, k and Enter: says how to switch to it, and stays" \
    'plain | grep -q "Switch to it with: claude-switch k9" && marked a@example.com'
drive "$KEYS" a "$KIND" 'K\n' "$NAME" 'k10\n' "$URL" 'https://gw10.example\n' "$SWITCH" 'n\n' "Gateway key for k10: " \
    'G10-secret\n' "$KEYS" q
check "a, k with a URL: a gateway key at that URL" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$STORE/key_k10.json")" = G10-secret ] \
    && [ "$(jq -r .env.ANTHROPIC_BASE_URL "$STORE/key_k10.json")" = https://gw10.example ]'
check "a, k and n: not switched to" 'marked a@example.com'
drive "$KEYS" a "$KIND" 'k\n' "$NAME" 'gw1\n' "$KEYS" q
check "a, a name already used: refused before the URL" 'plain | grep -q "Another account is already called gw1" && ! plain | grep -q "Gateway URL"'
drive "$KEYS" a "$KIND" 'k\n' "$NAME" 'k11\n' "$URL" 'ftp://gw11.example\n' "$KEYS" q
check "a, a URL without http: refused" 'plain | grep -q "A gateway URL starts with https:// or http://." && [ ! -e "$STORE/key_k11.json" ]'
drive "$KEYS" a "$KIND" '\n' "$KEYS" q
check "a, Enter: back to the list, nothing said" '! plain | grep -q "Type s, k or t" && [ "$(listings)" = 2 ]'
drive "$KEYS" a "$KIND" 'x\n' "$KEYS" q
check "a, another answer: says what to type" 'plain | grep -q "Type s, k or t."'
# t keeps a long-lived token of a subscription, which claude setup-token prints, asked as one.
drive "$KEYS" a "$KIND" 't\n' 'Name of the token: ' 'tk1\n' 'Its number (Enter for none): ' '\n' "$SWITCH" '\n' \
    "Long-lived token for tk1: " 'tk1-secret\n' "$KEYS" q
check "a: the question offers a long-lived token" 'plain | grep -q "t) A long-lived token of a subscription, from claude setup-token"'
check "a, t: kept as a long-lived token, whatever it starts with" \
    '[ "$(jq -c .env "$STORE/key_tk1.json")" = "{\"CLAUDE_CODE_OAUTH_TOKEN\":\"tk1-secret\"}" ] \
    && plain | grep -q "Kept the long-lived token tk1" && [ "$(listings)" = 2 ]'
check "a, t: its row says token, and until when it's valid, a year from the moment it was kept" \
    'until=$(date -d "@$(( $(jq -e .valid_until "$STORE/key_tk1.json") / 1000 ))" +%d/%m/%Y) && [ -n "$until" ] \
    && plain | grep -E "^ [ >] +[0-9]+\) tk1 " | tail -n 1 | grep " token " | grep -q "until $until"'
jq -n '{kind: "key", name: "old", env: {CLAUDE_CODE_OAUTH_TOKEN: "old-secret"}}' > "$STORE/key_old.json"
chmod 600 "$STORE/key_old.json"
OLD_CHANGED=$(( $(date +%s) - 3 * 86400 ))
touch -d "@$OLD_CHANGED" "$STORE/key_old.json"
drive "$KEYS" q
check "a token kept by an older claude-switch: its row says until when, a year from the last change of its file" \
    'until=$(date -d "@$(( OLD_CHANGED + 31536000 ))" +%d/%m/%Y) && [ -n "$until" ] \
    && rows last 20 | grep " old " | tail -n 1 | grep " token" | grep -q "until $until"'
rm -f "$STORE/key_old.json"
# t asks which claude.ai account the token is the backup of, the one of its subscription, Enter for none. b on the row
# of a token changes it. The kinds rank from here, which the accounts added above no longer did: row_of counts rows in
# the order of the files, as the list shows accounts of one kind.
"$SCRIPT" order --by-kind > /dev/null 2>&1
ADD_B=$STORE/b@example.com_org-of-b.json TK1=$STORE/key_tk1.json
drive "$KEYS" a "$KIND" 't\n' 'Name of the token: ' 'tk2\n' 'Its number (Enter for none): ' '2\n' "$SWITCH" '\n' \
    "Long-lived token for tk2: " 'tk2-secret\n' "$KEYS" q
check "a, t: asks the account it backs up, among the claude.ai accounts" \
    'plain | grep -qx "   2) b@example.com" && ! plain | grep -qE "^   [0-9]+\) gw1$"'
check "a, t, a number: kept as the backup of that account, said, and its row says so" \
    '[ "$(jq -r .backup_of "$STORE/key_tk2.json")" = "$(jq -r .id "$ADD_B")" ] \
    && plain | grep -q "Kept the long-lived token tk2, the backup of b@example.com." \
    && rows last 20 | grep " tk2 " | tail -n 1 | grep -q " backup of b@example.com "'
drive "$KEYS" "$(row_of "$TK1")" "$KEYS" b 'Its number (Enter to keep it as it is, 0 for none): ' '3\n' "$KEYS" q
check "b on a token: the account it backs up now, said, and its row says so" \
    '[ "$(jq -r .backup_of "$TK1")" = "$(jq -r .id "$STORE"/p1@example.com_*.json)" ] \
    && plain | grep -q "^tk1 backs up p1@example.com now" \
    && rows last 20 | grep " tk1 " | tail -n 1 | grep -q " backup of p1@example.com "'
check "b on a token: the keys say it" 'plain | grep -q "a: add an account    r: rename it    b: backs up    d: delete it    q: quit"'
drive "$KEYS" "$(row_of "$TK1")" "$KEYS" b '(Enter to keep it as it is, 0 for none): ' '\n' "$KEYS" q
check "b, Enter: as it was" '[ "$(jq -r .backup_of "$TK1")" = "$(jq -r .id "$STORE"/p1@example.com_*.json)" ]'
drive "$KEYS" "$(row_of "$TK1")" "$KEYS" b '(Enter to keep it as it is, 0 for none): ' '0\n' "$KEYS" q
check "b, 0: it backs up no account" \
    '[ "$(jq -r ".backup_of // \"none\"" "$TK1")" = none ] && plain | grep -q "^tk1 backs up no account now."'
drive "$KEYS" 1 "$KEYS" b "$KEYS" q
check "b on a claude.ai account: nothing" '! plain | grep -q "Its number" && [ "$(listings)" = 1 ]'
drive "$KEYS" a "$KIND" 'T\n' 'Name of the token: ' 'gw1\n' "$KEYS" q
check "a, t, a name already used: refused at once" \
    'plain | grep -q "Another account is already called gw1" && ! plain | grep -q "Long-lived token for"'
rm -f "$T/calls"
drive "$KEYS" a "$KIND" 's\n' "$SWITCH" '\n' "$KEYS" q
check "a, s: a sign-in" 'grep -qx "auth login" "$T/calls"'
drive "$KEYS" a "$KIND" 'k\n' "$NAME" 'k12\n' "$URL" 'https://gw12.example\n' "$SWITCH" 'y\n' "Gateway key for k12: " \
    'K12-secret\n' "$KEYS" q
check "a, k and y: the machine is on the new key" 'plain | grep -q "Switched to k12, a gateway key" && marked k12'

# A key another tool writes in settings.json while the prompt waits: the next listing keeps it, and so does a switch
# from the list it showed before.
fresh waits
"$SCRIPT" gw1 > /dev/null 2>&1
drive "$KEYS" '!set_env ".env.ANTHROPIC_AUTH_TOKEN = \"G9-secret\""' "" a "$KIND" '\n' "$KEYS" q
check "a key written while it waits: the next listing keeps it" \
    'plain | grep -q "it is kept as gw1.example" && rows last 6 | grep " gw1.example " | grep -qE " active$"'
fresh waits-switch
"$SCRIPT" gw1 > /dev/null 2>&1
GW2_ROW=$(row_of "$STORE/key_gw2.json")
drive "$KEYS" '!set_env ".env.ANTHROPIC_AUTH_TOKEN = \"G9-secret\""' "" "$GW2_ROW" "$KEYS" '\n'
check "a key written while it waits: a switch from its list keeps it first" \
    '[ "$(env_token)" = G2-secret ] && [ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$STORE/key_gw1.example.json")" = G9-secret ]'
check "the prompt prints no token" no_secret

# Ten accounts and more: a second digit right after the first makes a number of two.
fresh many
for number in 01 02 03 04 05 06 07 08 09 10 11; do
    jq -n --arg number "$number" '{kind: "key", name: ("k" + $number), env: {ANTHROPIC_AUTH_TOKEN: ("K" + $number + "-secret"),
        ANTHROPIC_BASE_URL: "https://k.example"}}' > "$STORE/key_k$number.json"
done
rm -f "$STORE/key_gw1.json" "$STORE/key_gw2.json" "$STORE"/[bp]*.json
drive "$KEYS" '11\n'
check "two digits: row 11" '[ "$(env_token)" = K10-secret ]'
drive "$KEYS" '1\n'
check "one digit, then Enter: row 1" '[ -z "$(env_token)" ] && marked a@example.com'

# With usage.py: the accounts in the order automatic switching takes them, which a move makes your own.
export HOME=$T/order
STORE=$HOME/.claude-accounts SETTINGS=$HOME/.claude/settings.json SHARE=$HOME/.local/share/claude-switch
mkdir -p "$HOME/.claude/sessions" "$STORE" "$SHARE"
chmod 700 "$STORE"
cp "$USAGE_PY" "$SHARE/usage.py"
cp "$HERE/fake-desktop.sh" "$SHARE/desktop.py"
chmod +x "$SHARE/usage.py" "$SHARE/desktop.py"
printf '{}\n' > "$SETTINGS"
jq -n '{claudeAiOauth: {accessToken: "A-token", refreshToken: "A-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, rateLimitTier: "default_claude_max_5x"}}' > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "a@example.com", accountUuid: "acct-a", organizationUuid: "org-a-0000",
        organizationType: "claude_max", organizationRateLimitTier: "default_claude_max_5x"}, hasCompletedOnboarding: true}' \
    > "$HOME/.claude.json"
kept u@example.com org-u-0000 acct-u ultra default_claude_max_20x U-token
kept p1@example.com org-p-0000 acct-p "" default_claude_pro P-token
jq -n --arg base "http://127.0.0.1:$PORT/gw" '{kind: "key", name: "gw", env: {ANTHROPIC_AUTH_TOKEN: "G-secret",
        ANTHROPIC_BASE_URL: $base}}' > "$STORE/key_gw.json"
chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$STORE"/*.json
answer /api/oauth/usage A-token 200 "$(week 60 $(($(now) + 3 * DAY)))"
answer /api/oauth/usage U-token 200 "$(jq -n --arg resets "$(iso $(($(now) + 2 * DAY)))" '{seven_day: {utilization: 30,
    resets_at: $resets}, limits: [{kind: "weekly_all", percent: 30, resets_at: $resets}]}')"
answer /api/oauth/usage P-token 200 "$(week 10 $(($(now) + DAY)))"
answer /key/info G-secret 200 "$(budget 3.2 $(($(now) + 10 * DAY)))"
A=a@example.com_org-a-00.json U=u@example.com_org-u-00.json P=p1@example.com_org-p-00.json
order_file() { tr '\n' ' ' < "$STORE/.order"; }
drive "$KEYS" q
check "with usage.py: the accounts in the order automatic switching takes them" \
    '[ "$(names first 4)" = "ultra gw a@example.com p1@example.com " ] && [ ! -e "$STORE/.order" ]'
check "with usage.py: what each account has left" 'rows first 4 | grep " ultra " | grep -q " 70% until "'
drive "$KEYS" '\e[1;2A' "$KEYS" q
check "Shift+Up: the account chosen up one, drawn over the block before" \
    '[ "$(names last 4)" = "ultra a@example.com gw p1@example.com " ] && [ "$(chosen last 4)" = a@example.com ] \
    && grep -qaF $'"'"'\e[10A'"'"' "$T/out" && [ "$(listings)" = 1 ]'
check "a move: kept at once as your order" '[ "$(order_file)" = "$U $A key_gw.json $P " ] && [ "$(stat -c %a "$STORE/.order")" = 600 ]'
check "a move: list shows your order" '"$SCRIPT" list | sed -n 2p | grep -q "^  ultra "'
check "a move without automatic switching: nothing more said" '! plain | grep -q "Automatic switching takes"'
drive "$KEYS" - "$KEYS" q
check "-: down one" '[ "$(order_file)" = "$U key_gw.json $A $P " ]'
drive "$KEYS" + "$KEYS" '\e[1;3A' "$KEYS" q
check "+ and Alt+Up: up one each, to the top" '[ "$(order_file)" = "$A $U key_gw.json $P " ]'
drive "$KEYS" '\e[1;2A' "$KEYS" q
check "Shift+Up at the top: nothing moves" '[ "$(order_file)" = "$A $U key_gw.json $P " ]'
drive "$KEYS" '\e[1;5B' "$KEYS" '\e\e[B' "$KEYS" '\e[b' "$KEYS" q
check "Ctrl+Down and the older forms of Alt and Shift: down one each, to the bottom" \
    '[ "$(order_file)" = "$U key_gw.json $P $A " ] && [ "$(chosen last 4)" = a@example.com ]'
drive "$KEYS" '\e[a' "$KEYS" '\e\e[A' "$KEYS" q
check "the older forms of Shift and Alt with Up" '[ "$(order_file)" = "$U $A key_gw.json $P " ]'

# The checkboxes: Enter or Space on them turns automatic switching and the 5-hour limit on or off.
drive "$KEYS" '\e[F' "$KEYS" '\e[A' "$KEYS" '\n' "$KEYS" q
check "Enter on the first checkbox: automatic switching on" \
    '[ -f "$STORE/.auto" ] && plain | grep -q "^Automatic switching is on" \
    && plain | grep -qx " > \[x\] Switch automatically to the first account with room"'
check "automatic switching on: to the first with room in your order" 'marked ultra'
drive "$KEYS" '\e[F' "$KEYS" ' ' "$KEYS" q
check "Space on the second checkbox: the 5-hour limit counts" \
    '[ -f "$STORE/.auto-5-hour" ] && plain | grep -q "^The 5-hour limit counts now" \
    && plain | grep -qx "     > \[x\] Switch at the 5-hour limit too"'
# A switch from the list turns automatic switching off, while the 5-hour limit counts too (Lucas, 2026-12-16).
drive "$KEYS" 3 "$KEYS" '\n'
check "a switch from the list: automatic switching off, and said" \
    '[ "$(env_token)" = G-secret ] && [ ! -e "$STORE/.auto" ] && [ ! -e "$STORE/.hold" ] \
    && plain | grep -qx "Automatic switching is off now, since you chose gw yourself: claude-switch auto on turns it on again."'
drive "$KEYS" '\e[F' "$KEYS" '\n' "$KEYS" q
check "Enter on the second checkbox again: only the week counts" '[ ! -e "$STORE/.auto-5-hour" ]'
# Automatic switching on again, the machine left where it is, for the checks below.
: > "$STORE/.auto"
# Moves with automatic switching on: it goes by the new order once, as the prompt ends.
drive "$KEYS" 2 "$KEYS" '\e[1;2A' "$KEYS" q
check "moves with automatic switching on: the order said, and the machine on its first with room, once" \
    'plain | grep -qx "Automatic switching takes the first account with room in your order now: a@example.com, then ultra, then gw, then p1@example.com." \
    && [ "$(plain | grep -c "^Switched to ")" = 1 ] && plain | grep -q "^Switched to a@example.com: " && marked a@example.com'
# An account held by hand, as an earlier claude-switch held a switch by hand while automatic switching was on.
"$SCRIPT" gw > /dev/null 2>&1
: > "$STORE/.auto"
printf 'key_gw.json\n' > "$STORE/.hold"
drive "$KEYS" q
check "an account held by hand with automatic switching on: shown" 'rows first 4 | grep " gw " | grep -qE " active, chosen by hand$"'
COLUMNS_=110 drive "$KEYS" q
check "rows a little wider than the terminal: the URL cut first" \
    'rows first 4 | grep " gw " | grep -qF "http://127.0.0...  key " && rows first 4 | grep " ultra " | grep -q " u@example.com  " \
    && rows first 4 | grep " gw " | grep -qE " active, chosen by hand$"'
COLUMNS_=80 drive "$KEYS" q
check "an 80-column terminal: what is left and the active mark stay" \
    'rows first 4 | grep " gw " | grep -qE "[$]21.80 until .* active, chosen by hand$" && [ -z "$(plain | awk "length > 79")" ]'
drive "$KEYS" '\e[1;2B' "$KEYS" q
check "the prompt doesn't move the machine while a switch by hand holds it" '[ "$(env_token)" = G-secret ]'
# A line under the checkboxes lets go of the account a switch by hand holds. Enter gives the machine back to automatic
# switching, which goes to the first account with room. Space does nothing there, since it could switch.
check "a switch by hand: a line under the checkboxes lets go of it" 'plain | grep -qx "       Let go of gw, chosen by hand"'
drive "$KEYS" '\e[F' "$KEYS" ' ' "$KEYS" '!cp "$STORE/.hold" "$T/held"' "" '\n' "$KEYS" q
check "End: the line that lets go, with its keys" \
    'plain | grep -qx "     > Let go of gw, chosen by hand" && plain | grep -q "Enter: switch automatically again"'
check "Space on it: nothing" '[ "$(cat "$T/held")" = key_gw.json ]'
check "Enter on it: the hold goes, and the machine to the first account with room" \
    '[ ! -e "$STORE/.hold" ] && marked a@example.com \
    && plain | grep -qx "gw no longer holds the machine: automatic switching takes over again." \
    && plain | grep -q "^Switched to a@example.com: "'
check "let go: the line goes from the list" '! plain | tac | sed "/^Claude Code accounts$/q" | grep -q "Let go of"'
drive "$KEYS" 1 "$KEYS" '\n'
check "a switch from the prompt turns automatic switching off, nothing held" '[ ! -e "$STORE/.auto" ] \
    && [ ! -e "$STORE/.hold" ] && marked a@example.com \
    && plain | grep -qx "Automatic switching is off now, since you chose a@example.com yourself: claude-switch auto on turns it on again."'

# Drawing: without a terminal that takes escape sequences, each block goes below the last one. In a narrow terminal each
# line is cut to its width, so none wraps.
TERM=dumb drive "$KEYS" '\e[B' "$KEYS" q
check "TERM=dumb: no escape sequence, a block for each key" '! grep -q $'"'"'\e'"'"' "$T/out" && [ "$(plain | grep -c "q: quit")" = 2 ]'
COLUMNS_=40 drive "$KEYS" q
check "a narrow terminal: every line cut to its width" '[ -z "$(plain | awk "length > 39")" ] && plain | grep -q "^ > 1) a@example.com"'

# A long-lived token kept as the backup of an account, as an older claude-switch kept it, which the Anthropic API
# answers for another organization: the prompt's first reading of it takes the link away, and says so above the list
# until the token backs up an account again, or none (dev-ai, 2026-12-10).
jq -n --arg of "$(jq -r .id "$STORE/$A")" '{kind: "key", name: "wt", backup_of: $of,
    env: {CLAUDE_CODE_OAUTH_TOKEN: "WT-secret"}}' > "$STORE/key_wt.json"
chmod 600 "$STORE/key_wt.json"
jq --arg resets "$(( $(now) / 1000 + 3 * 86400 ))" '.["/v1/messages WT-secret"] = [200, {},
    {"anthropic-ratelimit-unified-7d-utilization": "0.1", "anthropic-ratelimit-unified-7d-reset": $resets,
     "anthropic-ratelimit-unified-7d-status": "allowed", "anthropic-organization-id": "org-other-0000"}]' \
    "$T/answers.json" > "$T/answers.tmp" && mv "$T/answers.tmp" "$T/answers.json"
drive "$KEYS" q
check "the prompt: a link of another organization goes at the token's first reading, said once" \
    '[ "$(jq -r ".backup_of // \"none\"" "$STORE/key_wt.json")" = none ] && [ "$(plain | grep -c "another claude.ai account")" = 1 ] \
    && plain | grep -qxF "wt backs up no account since $(date +%d/%m/%Y): it was made by another claude.ai account than a@example.com. b on its row links it to the one that made it, 0 to none."'
WT_ROW=$(rows last 20 | grep -E '^ [ >] +[0-9]+\) wt ' | tail -n 1 | sed -E 's/^ [ >] +([0-9]+)\).*/\1/')
drive "$KEYS" "$WT_ROW" "$KEYS" b '(Enter to keep it as it is, 0 for none): ' '0\n' "$KEYS" q
check "b, 0 on that token: no more said" \
    '[ "$(jq -r "has(\"backup_dropped\")" "$STORE/key_wt.json")" = false ] \
    && ! plain | tac | sed "/^Claude Code accounts$/q" | grep -q "^wt backs up no account since"'
rm -f "$STORE/key_wt.json"

printf '%d passed, %d failed\n' "$passes" "$fails"
[ "$fails" -eq 0 ]
