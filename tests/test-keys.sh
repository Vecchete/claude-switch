#!/usr/bin/env bash
# Usage: test-keys.sh SCRIPT. Gateway key accounts beside claude.ai accounts, on scratch HOMEs, with the real
# claude for auth status.
set -u
SCRIPT=$(readlink -f "$1")
T=$(mktemp -d "${TMPDIR:-/tmp}/claude-switch-keys.XXXXXX")
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
REAL_CLAUDE=$(readlink -f "$HOME/.local/bin/claude")
export HOME=$T/home SHELL=/bin/bash
unset CLAUDE_CONFIG_DIR ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL CLAUDE_CODE_OAUTH_TOKEN \
    CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY ANTHROPIC_PROFILE \
    CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG
mkdir -p "$HOME/.claude" "$T/bin"
# claude is never run for a key: this one logs any call.
printf '#!/bin/sh\necho "$*" >> %q\n' "$T/calls" > "$T/bin/claude"
chmod +x "$T/bin/claude"
export PATH=$T/bin:$PATH

jq -n '{claudeAiOauth: {accessToken: "A-access", refreshToken: "A-refresh", expiresAt: 4102444800000,
        refreshTokenExpiresAt: 4102444800000, scopes: ["user:inference", "user:profile"], subscriptionType: "max"}}' \
    > "$HOME/.claude/.credentials.json"
jq -n '{oauthAccount: {emailAddress: "a@example.com", accountUuid: "acct-a", organizationUuid: "org-of-a-0000"},
        hasCompletedOnboarding: true}' > "$HOME/.claude.json"
SETTINGS=$HOME/.claude/settings.json
jq -n '{env: {ANTHROPIC_AUTH_TOKEN: "G1-secret", ANTHROPIC_BASE_URL: "https://gw1.example",
        ANTHROPIC_DEFAULT_SONNET_MODEL: "vertex/sonnet", ENABLE_TOOL_SEARCH: "true"},
    hooks: {Stop: [{hooks: [{type: "command", command: "x"}]}]}, model: "opus"}' > "$SETTINGS"
chmod 660 "$SETTINGS"

fails=0 passes=0
check() {
    if eval "$2" >/dev/null 2>&1; then passes=$((passes + 1)); else fails=$((fails + 1)); printf 'FAIL %s\n' "$1"; fi
}
env_of() { jq -r ".env.$1 // \"none\"" "$SETTINGS"; }
# The gateway entries NAMES are in settings.json, emptied. NAME...
emptied() {
    local name
    for name in "$@"; do
        [ "$(jq -c --arg name "$name" '.env[$name]' "$SETTINGS")" = '""' ] || return 1
    done
}
no_secret() { ! grep -q -- '-secret' "$T/out"; }
marked() { "$SCRIPT" list 2>/dev/null | grep -qE "^\* $1 "; }
# What the real claude takes to authenticate with this HOME.
auth_method() { (cd / && "$REAL_CLAUDE" auth status </dev/null 2>/dev/null | jq -r .authMethod); }
CREDS=$(md5sum < "$HOME/.claude/.credentials.json")

# key import keeps the token settings.json holds under the name it's given, before any other command keeps it under
# the name of its gateway.
"$SCRIPT" key import gw1 > "$T/out" 2>&1
check "import keeps it" '[ -f "$HOME/.claude-accounts/key_gw1.json" ]'
check "import says so" 'grep -q "Kept the gateway key gw1" "$T/out"'
check "the key file is private" '[ "$(stat -c %a "$HOME/.claude-accounts/key_gw1.json")" = 600 ]'
check "import takes the gateway entries" '[ "$(jq -r .env.ANTHROPIC_DEFAULT_SONNET_MODEL "$HOME/.claude-accounts/key_gw1.json")" = vertex/sonnet ]'
check "import leaves the other entries" '[ "$(jq -r ".env.ENABLE_TOOL_SEARCH // \"none\"" "$HOME/.claude-accounts/key_gw1.json")" = none ]'
check "import prints no token" no_secret
check "claude takes the key before the login" '[ "$(auth_method)" = oauth_token ]'
"$SCRIPT" key import again > "$T/out" 2>&1
check "the same key twice is refused" 'grep -q "already kept as gw1" "$T/out"'
"$SCRIPT" list > "$T/out" 2>&1
check "the key is the active one" 'grep -qE "^\* gw1 +https://gw1.example +key" "$T/out"'
check "the login is not marked active" 'grep -qE "^  a@example.com" "$T/out"'
check "list prints no token" no_secret

printf 'G2-secret\n' | "$SCRIPT" key add gw2 --like gw1 --base-url https://gw2.example > "$T/out" 2>&1
check "add keeps it" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw2.json")" = G2-secret ]'
check "add takes the URL given" '[ "$(jq -r .env.ANTHROPIC_BASE_URL "$HOME/.claude-accounts/key_gw2.json")" = https://gw2.example ]'
check "add --like takes its model names" '[ "$(jq -r .env.ANTHROPIC_DEFAULT_SONNET_MODEL "$HOME/.claude-accounts/key_gw2.json")" = vertex/sonnet ]'
check "add does not switch" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G1-secret ]'
check "add prints no token" no_secret
printf 'x\n' | "$SCRIPT" key add gw3 --env ANTHROPIC_AUTH_TOKEN=x > "$T/out" 2>&1
check "a token on the command line is refused" '[ ! -e "$HOME/.claude-accounts/key_gw3.json" ]'
printf 'x\n' | "$SCRIPT" key add gw3 --env PATH=/x > "$T/out" 2>&1
check "an entry that is not a gateway one is refused" '[ ! -e "$HOME/.claude-accounts/key_gw3.json" ]'
printf 'x\n' | "$SCRIPT" key add gw3 --env ANTHROPIC_MODEL= > "$T/out" 2>&1
check "an entry without a value is refused" '[ ! -e "$HOME/.claude-accounts/key_gw3.json" ]'
printf 'x\n' | "$SCRIPT" key add gw3 --like a@example.com > "$T/out" 2>&1
check "--like a claude.ai account is refused" '[ ! -e "$HOME/.claude-accounts/key_gw3.json" ]'
printf '\n' | "$SCRIPT" key add gw3 > "$T/out" 2>&1
check "an empty key is refused" '[ ! -e "$HOME/.claude-accounts/key_gw3.json" ]'
printf 'x\n' | "$SCRIPT" key add key > "$T/out" 2>&1
check "a command as a name is refused" '[ ! -e "$HOME/.claude-accounts/key_key.json" ]'
printf 'x\n' | "$SCRIPT" key add gw2 > "$T/out" 2>&1
check "a name already used is refused" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw2.json")" = G2-secret ]'

(cd / && "$SCRIPT" gw2) > "$T/out" 2>&1
check "switch to a key reports it" 'grep -q "Switched to gw2, a gateway key" "$T/out"'
check "its token is in settings" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-secret ]'
check "its URL is in settings" '[ "$(env_of ANTHROPIC_BASE_URL)" = https://gw2.example ]'
check "the other env entries stay" '[ "$(env_of ENABLE_TOOL_SEARCH)" = true ]'
check "the rest of settings stays" '[ "$(jq -r .model "$SETTINGS")" = opus ] && [ "$(jq -r ".hooks.Stop[0].hooks[0].command" "$SETTINGS")" = x ]'
check "settings keeps its mode" '[ "$(stat -c %a "$SETTINGS")" = 660 ]'
check "the claude.ai login is untouched" '[ "$(md5sum < "$HOME/.claude/.credentials.json")" = "$CREDS" ]'
check "no temp file left" '[ ! -e "$SETTINGS.switch" ]'
check "switch prints no token" no_secret
"$SCRIPT" gw2 > "$T/out" 2>&1
check "the same key again" 'grep -q "Already on gw2" "$T/out"'

"$SCRIPT" a@example.com > "$T/out" 2>&1
check "switch to the login reports it" 'grep -q "Switched to a@example.com" "$T/out"'
# Running sessions keep a variable that is gone from settings.json, and take in one that changes.
check "the gateway entries are emptied, not taken out" 'emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_DEFAULT_SONNET_MODEL'
check "the other env entries stay after" '[ "$(env_of ENABLE_TOOL_SEARCH)" = true ]'
check "claude takes the emptied entries as unset" '[ "$(auth_method)" = claude.ai ]'
"$SCRIPT" list > "$T/out" 2>&1
check "the login is active again" 'grep -qE "^\* a@example.com" "$T/out"'
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "already on the login" 'grep -q "Already on a@example.com" "$T/out"'
check "settings not rewritten for nothing" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'

"$SCRIPT" gw1 > "$T/out" 2>&1
check "back to the first key" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G1-secret ] && [ "$(env_of ANTHROPIC_DEFAULT_SONNET_MODEL)" = vertex/sonnet ]'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "a key to a key leaves no entry of the first" '[ "$(env_of ANTHROPIC_BASE_URL)" = https://gw2.example ]'

"$SCRIPT" rename gw2 second > "$T/out" 2>&1
check "a key renamed" 'marked second'

rm -f "$T/calls"
"$SCRIPT" refresh > "$T/out" 2>&1
status=$?
check "refresh runs beside keys" '[ "$status" -eq 0 ]'
check "refresh never runs claude for a key" '[ ! -e "$T/calls" ]'
check "refresh says nothing of a key" '! grep -qE "^(gw1|second):" "$T/out"'

# A new HOME: the claude.ai account a live, b kept, and settings.json with the gateway key G1, kept as gw1,
# and G2 at another URL kept as gw2. NAME
fresh() {
    export HOME=$T/$1
    SETTINGS=$HOME/.claude/settings.json
    mkdir -p "$HOME/.claude" "$HOME/.claude-accounts"
    chmod 700 "$HOME/.claude-accounts"
    jq -n '{claudeAiOauth: {accessToken: "A-access", refreshToken: "A-refresh", expiresAt: 4102444800000,
            refreshTokenExpiresAt: 4102444800000, scopes: ["user:inference", "user:profile"], subscriptionType: "max"}}' \
        > "$HOME/.claude/.credentials.json"
    jq -n '{oauthAccount: {emailAddress: "a@example.com", accountUuid: "acct-a", organizationUuid: "org-of-a-0000"},
            hasCompletedOnboarding: true}' > "$HOME/.claude.json"
    jq -n '{name: "", login: {claudeAiOauth: {accessToken: "B-access", refreshToken: "B-refresh",
            expiresAt: 4102444800000, refreshTokenExpiresAt: 4102444800000, scopes: ["user:inference", "user:profile"],
            subscriptionType: "pro"}},
            oauthAccount: {emailAddress: "b@example.com", accountUuid: "acct-b", organizationUuid: "org-of-b-0000"}}' \
        > "$HOME/.claude-accounts/b@example.com_org-of-b.json"
    chmod 600 "$HOME/.claude/.credentials.json" "$HOME/.claude.json" "$HOME"/.claude-accounts/*.json
    jq -n '{env: {ANTHROPIC_AUTH_TOKEN: "G1-secret", ANTHROPIC_BASE_URL: "https://gw1.example",
            ANTHROPIC_DEFAULT_SONNET_MODEL: "vertex/sonnet", ENABLE_TOOL_SEARCH: "true"}, model: "opus"}' > "$SETTINGS"
    chmod 600 "$SETTINGS"
    "$SCRIPT" key import gw1 >/dev/null 2>&1
    printf 'G2-secret\n' | "$SCRIPT" key add gw2 --like gw1 --base-url https://gw2.example >/dev/null 2>&1
}
live_access() { jq -r .claudeAiOauth.accessToken "$HOME/.claude/.credentials.json"; }
set_env() { jq "$1" "$SETTINGS" > "$SETTINGS.edit" && mv "$SETTINGS.edit" "$SETTINGS"; }

# From a key to a claude.ai account other than the live login: the login changes and the key goes out.
fresh to-other
"$SCRIPT" gw2 >/dev/null 2>&1
"$SCRIPT" b@example.com > "$T/out" 2>&1
check "key to another login: switched" '[ "$(live_access)" = B-access ]'
check "key to another login: the key is emptied" 'emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL'
check "key to another login: marked" 'marked b@example.com'
check "key to another login: claude takes the login" '[ "$(auth_method)" = claude.ai ]'
check "key to another login: the moves between the logins are approved, none of a key" \
    '[ "$(jq -c ".approvedAccountMoves | keys" "$HOME/.claude.json")" \
        = "[\"login:acct-a:org-of-a-0000>login:acct-b:org-of-b-0000\",\"login:acct-b:org-of-b-0000>login:acct-a:org-of-a-0000\"]" ]'

# Claude Code keeps no "don't ask again" for a session that moves to or from a key, so while a key is among the
# accounts its question is turned off for the sessions that start after, unless the user set it.
fresh dialog
check "a key kept: the account question is off for new sessions" '[ "$(env_of CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)" = 1 ]'
set_env '.env.CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG = "0"'
"$SCRIPT" b@example.com >/dev/null 2>&1
check "the account question: a value of the user's stays" \
    '[ "$(live_access)" = B-access ] && [ "$(env_of CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)" = 0 ]'
set_env 'del(.env.CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)'
CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG= "$SCRIPT" gw2 >/dev/null 2>&1
check "the account question: set where claude-switch runs, not put in settings.json" \
    'marked gw2 && [ "$(env_of CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)" = none ]'
"$SCRIPT" b@example.com >/dev/null 2>&1
check "the account question: else the next switch turns it off" \
    'marked b@example.com && [ "$(env_of CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)" = 1 ]'

# A token no account keeps, as another tool writes one there: it's kept first, under the host of its gateway, so a
# switch neither loses it nor stops, nor automatic switching after it.
fresh unkept
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G9-secret"'
UNKEPT=$HOME/.claude-accounts/key_gw1.example.json
"$SCRIPT" gw2 > "$T/out" 2>&1; rc=$?
check "unkept: kept under the host of its gateway" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$UNKEPT")" = G9-secret ]'
check "unkept: with its URL and model names" \
    '[ "$(jq -r ".env.ANTHROPIC_BASE_URL, .env.ANTHROPIC_DEFAULT_SONNET_MODEL" "$UNKEPT" | tr "\n" " ")" = "https://gw1.example vertex/sonnet " ]'
check "unkept: not the other entries of env" '[ "$(jq -r ".env.ENABLE_TOOL_SEARCH // \"none\"" "$UNKEPT")" = none ]'
check "unkept: the key file is private" '[ "$(stat -c %a "$UNKEPT")" = 600 ]'
check "unkept: the switch goes on" '[ "$rc" -eq 0 ] && [ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-secret ]'
check "unkept: says so, and how to rename it" \
    'grep -q "held a gateway key no account kept: it is kept as gw1.example. Rename it with: claude-switch rename gw1.example NEW_NAME" "$T/out"'
check "unkept: prints no token" no_secret
"$SCRIPT" gw1.example > "$T/out" 2>&1
check "unkept: back to it" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G9-secret ] && marked gw1.example'
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G8-secret"'
"$SCRIPT" list > "$T/out" 2>&1
check "unkept: a name taken gets a number" \
    '[ "$(jq -r .name "$HOME/.claude-accounts/key_gw1.example_2.json")" = "gw1.example 2" ] && marked "gw1.example 2"'
check "unkept: list keeps it before it lists" 'grep -q "it is kept as gw1.example 2" "$T/out"'
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G7-secret"'
"$SCRIPT" key import named > "$T/out" 2>&1
check "unkept: key import names it itself" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_named.json")" = G7-secret ] && [ ! -e "$HOME/.claude-accounts/key_gw1.example_3.json" ]'
# A rename leaves the file of an account where it is.
"$SCRIPT" rename gw1.example first >/dev/null 2>&1
"$SCRIPT" rename "gw1.example 2" second >/dev/null 2>&1
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G6-secret"'
"$SCRIPT" list > /dev/null 2>&1
check "unkept: a file a renamed account holds gets a number" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$UNKEPT")" = G9-secret ] && [ "$(jq -r .name "$UNKEPT")" = first ] \
    && [ "$(jq -r .name "$HOME/.claude-accounts/key_gw1.example_3.json")" = "gw1.example 3" ]'
"$SCRIPT" rename b@example.com gw3.example >/dev/null 2>&1
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G5-secret" | .env.ANTHROPIC_BASE_URL = "http://user@gw3.example:4000/anthropic"'
"$SCRIPT" list > /dev/null 2>&1
check "unkept: the host alone names it, with a number when an account has that name" \
    '[ "$(jq -r .name "$HOME/.claude-accounts/key_gw3.example_2.json")" = "gw3.example 2" ] && marked "gw3.example 2"'
# No number makes a name of these: one that hung on them would hang every command, the hook too.
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G4-secret" | .env.ANTHROPIC_BASE_URL = "https://-gw4.example"'
timeout 60 "$SCRIPT" list > /dev/null 2>&1
check "unkept: a host that starts with - gives way to its kind" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gateway_key.json")" = G4-secret ]'
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G3-secret" | .env.ANTHROPIC_BASE_URL = "https://gw\tx.example"'
timeout 60 "$SCRIPT" list > /dev/null 2>&1
check "unkept: a host with a control character gives way to its kind" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gateway_key_2.json")" = G3-secret ]'
set_env '.env |= (del(.ANTHROPIC_AUTH_TOKEN, .ANTHROPIC_BASE_URL) | .ANTHROPIC_API_KEY = "K9-secret")'
"$SCRIPT" list > /dev/null 2>&1
check "unkept: an API key without a gateway is kept as API key" \
    '[ "$(jq -r .env.ANTHROPIC_API_KEY "$HOME/.claude-accounts/key_API_key.json")" = K9-secret ]'

# A token several accounts keep, with what tells them apart changed by hand: a switch would lose that change and
# can't say which account it belongs to, so it refuses.
fresh several
printf 'G1-secret\n' | "$SCRIPT" key add twin --like gw1 --env ANTHROPIC_DEFAULT_SONNET_MODEL=vertex/other >/dev/null 2>&1
set_env '.env.ANTHROPIC_DEFAULT_SONNET_MODEL = "vertex/third"'
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" gw2 > "$T/out" 2>&1; rc=$?
check "several: a switch to a key refuses" \
    '[ "$rc" -ne 0 ] && grep -q "holds a gateway key several accounts keep, which a switch can.t tell apart, nothing changed" "$T/out"'
check "several: settings unchanged" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
check "several: no key kept for it" '[ "$(ls "$HOME/.claude-accounts"/key_*.json | wc -l)" = 3 ]'
"$SCRIPT" b@example.com > "$T/out" 2>&1; rc=$?
check "several: a switch to a login refuses too" '[ "$rc" -ne 0 ] && [ "$(live_access)" = A-access ]'
"$SCRIPT" list > "$T/out" 2>&1
check "several: list says so" 'grep -q "several accounts keep, which can.t be told apart" "$T/out"'
check "several: list marks no account" '! grep -q "^\*" "$T/out"'
printf 'q\n' | script -qfc "$SCRIPT" /dev/null > "$T/out" 2>&1
check "several: the prompt says so" 'grep -aq "several accounts keep" "$T/out"'

# Two keys with the same token at two gateways are two accounts.
fresh same-token
printf 'G1-secret\n' | "$SCRIPT" key add gw3 --like gw1 --base-url https://gw3.example > "$T/out" 2>&1
check "same token: kept" '[ -f "$HOME/.claude-accounts/key_gw3.json" ]'
"$SCRIPT" gw3 >/dev/null 2>&1
check "same token: the one switched to is marked" 'marked gw3'
"$SCRIPT" gw1 > "$T/out" 2>&1
check "same token: a switch back is no 'Already on'" 'grep -q "Switched to gw1" "$T/out"'
check "same token: its URL is back" '[ "$(env_of ANTHROPIC_BASE_URL)" = https://gw1.example ]'
printf 'G1-secret\n' | "$SCRIPT" key add gw4 --like gw1 > "$T/out" 2>&1
check "the same key twice under two names is refused" 'grep -q "already kept as gw1" "$T/out"'
check "and not kept" '[ ! -e "$HOME/.claude-accounts/key_gw4.json" ]'

# Entries changed by hand in settings.json belong to the active key.
fresh edits
set_env '.env.ANTHROPIC_DEFAULT_SONNET_MODEL = "vertex/sonnet-2"'
check "hand edit: the key stays active" 'marked gw1'
check "hand edit: saved to the key" '[ "$(jq -r .env.ANTHROPIC_DEFAULT_SONNET_MODEL "$HOME/.claude-accounts/key_gw1.json")" = vertex/sonnet-2 ]'
"$SCRIPT" gw2 >/dev/null 2>&1
"$SCRIPT" gw1 >/dev/null 2>&1
check "hand edit: back after a round trip" '[ "$(env_of ANTHROPIC_DEFAULT_SONNET_MODEL)" = vertex/sonnet-2 ]'
set_env '.env.ANTHROPIC_BASE_URL = "https://gw1-moved.example"'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "a moved URL: the switch goes on" 'grep -q "Switched to gw2" "$T/out"'
"$SCRIPT" gw1 >/dev/null 2>&1
check "a moved URL: kept by its key" '[ "$(env_of ANTHROPIC_BASE_URL)" = https://gw1-moved.example ]'

# A running session keeps the ANTHROPIC_MODEL it started on: at a switch to another key the switch says so, and on a
# login claude-switch remote moves it to the login's model.
fresh model
set_env '.env.ANTHROPIC_MODEL = "vertex/main" | .env.ANTHROPIC_DEFAULT_OPUS_MODEL = "vertex/opus[1m]"'
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "a key's ANTHROPIC_MODEL: nothing said at a switch to a login, where running sessions follow" \
    '! grep -q "started on the model vertex/main keeps it" "$T/out"'
# claude --resume and --continue bring back the model of the conversation, without the [1m].
check "a gateway's model names: a switch says resumed conversations keep theirs" \
    'grep -qF "A conversation resumed with claude --resume or --continue keeps the model it used, vertex/main, vertex/opus, vertex/sonnet: /model in it picks another." "$T/out"'
"$SCRIPT" gw1 > "$T/out" 2>&1
check "to a key with ANTHROPIC_MODEL: nothing said" '! grep -q "keeps it" "$T/out" && ! grep -q "claude --resume" "$T/out"'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "from it to a key without: said" 'grep -q "started on the model vertex/main keeps it" "$T/out"'

# The model new sessions start on follows the claude.ai login (Lucas, 2026-12-11): a gateway's model name in the model
# of settings.json becomes the alias of its family, the first of opus, fable, sonnet and haiku its name holds, the
# [1m] kept, or goes when it holds none. An alias and a claude- model stay, and a key leaves the model as it is.
fresh login-model
set_env '.model = "vertex_ai/claude-opus-5-5[1m]"'
chmod 640 "$SETTINGS"
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "a gateway's model: the login's of its family, its [1m] kept" '[ "$(jq -r .model "$SETTINGS")" = "opus[1m]" ]'
check "a gateway's model: said" \
    'grep -qxF "claude-switch: New sessions start on opus[1m], the claude.ai model of the gateway'"'"'s vertex_ai/claude-opus-5-5[1m]." "$T/out"'
check "a gateway's model: the rest of settings.json stays, and its mode" \
    '[ "$(jq -r .env.ENABLE_TOOL_SEARCH "$SETTINGS")" = true ] && [ "$(stat -c %a "$SETTINGS")" = 640 ]'
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "a gateway's model: a second run changes nothing and says nothing of it" \
    '[ "$(jq -r .model "$SETTINGS")" = "opus[1m]" ] && ! grep -q "New sessions start" "$T/out"'
"$SCRIPT" gw1 >/dev/null 2>&1
set_env '.model = "vertex_ai/claude-sonnet-5-5"'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "to another key: the model stays" '[ "$(jq -r .model "$SETTINGS")" = vertex_ai/claude-sonnet-5-5 ] && ! grep -q "New sessions start" "$T/out"'
"$SCRIPT" b@example.com >/dev/null 2>&1
check "to another login: sonnet" '[ "$(jq -r .model "$SETTINGS")" = sonnet ]'
# Claude Code has the longer context as opus[1m] and sonnet[1m] only.
for pair in "Bedrock.Anthropic.Claude-Haiku-5:haiku" "gw/claude-fable-5-2:fable" "proxy/opus-or-sonnet:opus" \
    "vertex_ai/claude-sonnet-5-5[1m]:sonnet[1m]" "vertex_ai/claude-haiku-5-5[1m]:haiku" "gw/fable[1m]:fable"; do
    set_env ".model = \"${pair%:*}\""
    "$SCRIPT" a@example.com >/dev/null 2>&1
    "$SCRIPT" b@example.com >/dev/null 2>&1
    check "between two logins: ${pair%:*} becomes ${pair#*:}" "[ \"\$(jq -r .model \"\$SETTINGS\")\" = \"${pair#*:}\" ]"
done
set_env '.model = "router/auto"'
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "a model of no family: it goes, for the login's default" '[ "$(jq -r ".model // \"none\"" "$SETTINGS")" = none ]'
check "a model of no family: said" \
    'grep -qF "New sessions start on the account'"'"'s default model, as the gateway'"'"'s router/auto names no family of Claude." "$T/out"'
for kept in sonnet "opus[1m]" opusplan default claude-sonnet-5-5 "claude-opus-5-5[1m]"; do
    set_env ".model = \"$kept\""
    "$SCRIPT" b@example.com > "$T/out" 2>&1
    check "$kept stays" "[ \"\$(jq -r .model \"\$SETTINGS\")\" = \"$kept\" ] && ! grep -q 'New sessions start' \"\$T/out\""
    "$SCRIPT" a@example.com >/dev/null 2>&1
done
"$SCRIPT" gw1 >/dev/null 2>&1
set_env '.model = "vertex_ai/claude-opus-5-5"'
"$SCRIPT" key remove gw1 > "$T/out" 2>&1
check "the key in use removed: the login's opus" '[ "$(jq -r .model "$SETTINGS")" = opus ]'

# Running sessions follow too, at their prompt (Lucas, 2026-12-11): each switch, to a login, a long-lived token or a
# key, has the usage helper remember them with the model settings.json had before, and the key it went to, for
# claude-switch remote to keep each one's model under that account's name, and starts it. No switch moves them to the
# model new sessions start on (Lucas, 2026-12-17). A stand-in of the helper logs what it's asked, and apart from when on
# the sessions ask the account the machine went to.
fresh model-follow
mkdir -p "$HOME/.local/share/claude-switch"
printf '#!/bin/sh\necho "$*" | sed "s/ --from=[0-9]*//" >> %q\necho "$*" | sed -n "s/.* --from=\\([0-9]*\\).*/\\1/p" >> %q\n' \
    "$T/helper" "$T/from" > "$HOME/.local/share/claude-switch/usage.py"
chmod +x "$HOME/.local/share/claude-switch/usage.py"
asked() { grep -c -xF -- "$1" "$T/helper" 2>/dev/null || true; }
asked_from() { tail -n 1 "$T/from"; }
set_env '.model = "vertex_ai/claude-opus-5-5[1m]"'
BEFORE=$(date +%s%3N)
"$SCRIPT" a@example.com >/dev/null 2>&1
check "a key left for the login: the sessions remembered to follow, with the model before" \
    '[ "$(asked "remote save --model=vertex_ai/claude-opus-5-5[1m] --moved --left=$HOME/.claude-accounts/key_gw1.json")" = 1 ] && ! grep -q -- --by-hand "$T/helper"'
# Claude Code takes in settings.json, where a key is, 1.0 to 1.31 s after its last write, and reads a login at each
# request (2.1.358).
check "a key left for the login: the sessions ask it 2 seconds later" '[ "$(asked_from)" -ge $((BEFORE + 2000)) ]'
: > "$T/helper"
"$SCRIPT" b@example.com >/dev/null 2>&1
check "between two logins: remembered too, here with the model of a login" \
    '[ "$(asked "remote save --model=opus[1m] --moved --left=$HOME/.claude-accounts/a@example.com_org-of-a.json")" = 1 ] && [ "$(asked "remote save")" = 1 ]'
check "between two logins: the sessions ask the next one at once" '[ "$(asked_from)" -le "$(date +%s%3N)" ]'
: > "$T/helper"
BEFORE=$(date +%s%3N)
"$SCRIPT" gw1 >/dev/null 2>&1
check "to a key: the sessions ask it 2 seconds later" '[ "$(asked_from)" -ge $((BEFORE + 2000)) ]'
check "to a key that keeps the model: remembered to follow too, with the key" \
    '[ "$(asked "remote save --model=opus[1m] --account=$HOME/.claude-accounts/key_gw1.json --moved --left=$HOME/.claude-accounts/b@example.com_org-of-b.json")" = 1 ]'
"$SCRIPT" set gw2 --field default_model=openai/gpt-6.2-sol >/dev/null 2>&1
: > "$T/helper"
"$SCRIPT" use gw2 >/dev/null 2>&1
check "from a key to a key of another model: remembered once, with the model before and the key" \
    '[ "$(asked "remote save --model=opus[1m] --account=$HOME/.claude-accounts/key_gw2.json --moved --left=$HOME/.claude-accounts/key_gw1.json")" = 1 ] &&
    [ "$(grep -c -- --model "$T/helper")" = 1 ]'
# A long-lived token too, but for Remote Control, which can't run on one: the sessions that have it are set aside before
# the switch, and those with work to carry on remembered after it (Lucas, 2026-12-23).
printf 'sk-ant-oat01-F-secret\n' | "$SCRIPT" key add ftok >/dev/null 2>&1
"$SCRIPT" b@example.com >/dev/null 2>&1
: > "$T/helper"
"$SCRIPT" ftok >/dev/null 2>&1
check "to a long-lived token: Remote Control set aside, then the sessions remembered to follow and carry on" \
    '[ "$(grep "^remote \(aside\|save\)" "$T/helper" | tr "\n" "|")" \
        = "remote aside|remote save --model=opus[1m] --moved --left=$HOME/.claude-accounts/b@example.com_org-of-b.json|" ]'
: > "$T/helper"
"$SCRIPT" ftok >/dev/null 2>&1
check "the same token again: nothing remembered" '! grep -q "^remote" "$T/helper"'
"$SCRIPT" gw1 >/dev/null 2>&1
set_env 'del(.model)'
"$SCRIPT" key remove gw1 >/dev/null 2>&1
check "the key in use removed: remembered, with no model before" '[ "$(asked "remote save --model= --moved")" = 1 ]'
rm -f "$HOME/.local/share/claude-switch/usage.py"

# Every model name Claude Code reads belongs to the key: kept with it, emptied when the machine leaves it.
fresh every-model
set_env '.env.ANTHROPIC_DEFAULT_FABLE_MODEL = "vertex/fable" | .env.ANTHROPIC_DEFAULT_SONNET_MODEL_NAME = "Sonnet here"
    | .env.ANTHROPIC_CUSTOM_MODEL_OPTION = "vertex/custom" | .env.CLAUDE_CODE_AUTO_MODE_MODEL = "vertex/auto"
    | .env.ANTHROPIC_DEFAULT_MODEL = "vertex/default"'
"$SCRIPT" a@example.com > "$T/out" 2>&1
check "every model name: kept with the key" \
    '[ "$(jq -r ".env | [.ANTHROPIC_DEFAULT_FABLE_MODEL, .ANTHROPIC_DEFAULT_SONNET_MODEL_NAME, .ANTHROPIC_CUSTOM_MODEL_OPTION,
        .CLAUDE_CODE_AUTO_MODE_MODEL, .ANTHROPIC_DEFAULT_MODEL] | join(\",\")" "$HOME/.claude-accounts/key_gw1.json")" \
        = "vertex/fable,Sonnet here,vertex/custom,vertex/auto,vertex/default" ]'
check "every model name: emptied when the machine leaves the key" \
    'emptied ANTHROPIC_DEFAULT_FABLE_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL_NAME ANTHROPIC_CUSTOM_MODEL_OPTION \
        CLAUDE_CODE_AUTO_MODE_MODEL ANTHROPIC_DEFAULT_MODEL'
"$SCRIPT" gw1 > /dev/null 2>&1
check "every model name: back with the key" \
    '[ "$(env_of ANTHROPIC_DEFAULT_FABLE_MODEL)" = vertex/fable ] && [ "$(env_of CLAUDE_CODE_AUTO_MODE_MODEL)" = vertex/auto ]'

# A gateway key has no sign-in.
fresh login
rm -f "$T/calls"
"$SCRIPT" login gw1 > "$T/out" 2>&1
check "login with a key: refused" '! "$SCRIPT" login gw1'
check "login with a key: says what renews it" 'grep -q "key renew gw1" "$T/out"'
check "login with a key: claude not run" '[ ! -e "$T/calls" ]'

# A new token for a key.
fresh renew
"$SCRIPT" gw2 >/dev/null 2>&1
printf 'G2-new-secret\n' | "$SCRIPT" key renew gw2 > "$T/out" 2>&1
check "renew: the key has its new token" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw2.json")" = G2-new-secret ]'
check "renew: the active key's token is in settings too" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-new-secret ]'
check "renew: the rest stays" '[ "$(env_of ANTHROPIC_BASE_URL)" = https://gw2.example ]'
check "renew: the key is still active" 'marked gw2'
check "renew prints no token" no_secret
printf 'G1-new-secret\n' | "$SCRIPT" key renew gw1 > "$T/out" 2>&1
check "renew another key: its file only" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw1.json")" = G1-new-secret ] && [ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-new-secret ]'
printf 'x\n' | "$SCRIPT" key renew a@example.com > "$T/out" 2>&1
check "renew a claude.ai account: refused" 'grep -q "claude-switch login" "$T/out"'

# Forgetting a key.
fresh remove
"$SCRIPT" key remove gw2 > "$T/out" 2>&1
check "remove: the key is gone" '[ ! -e "$HOME/.claude-accounts/key_gw2.json" ]'
check "remove another key: settings stays" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G1-secret ]'
"$SCRIPT" key remove gw1 > "$T/out" 2>&1
check "remove the active key: gone" '[ ! -e "$HOME/.claude-accounts/key_gw1.json" ]'
check "remove the active key: emptied in settings" 'emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_DEFAULT_SONNET_MODEL'
check "remove the active key: the login is active" 'marked a@example.com'
"$SCRIPT" key remove b@example.com > "$T/out" 2>&1
check "remove a claude.ai account: refused" '[ -f "$HOME/.claude-accounts/b@example.com_org-of-b.json" ]'
fresh removed-by-hand
rm "$HOME/.claude-accounts/key_gw1.json"
"$SCRIPT" b@example.com > "$T/out" 2>&1
check "the active key's file removed by hand: kept again, and the switch goes on" \
    '[ "$(live_access)" = B-access ] && [ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw1.example.json")" = G1-secret ] \
    && emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL'
"$SCRIPT" key remove gw1.example > "$T/out" 2>&1
check "and key remove forgets it" '[ ! -e "$HOME/.claude-accounts/key_gw1.example.json" ] && marked b@example.com'

# settings.json as it can be found.
fresh empty
: > "$SETTINGS"
"$SCRIPT" b@example.com >/dev/null 2>&1
check "empty settings: a login switch puts no gateway entry there" \
    '[ "$(live_access)" = B-access ] && [ "$(jq -c ".env | keys" "$SETTINGS")" = "[\"CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG\"]" ]'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "empty settings: a key switch fills it" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-secret ]'
check "empty settings: then marked" 'marked gw2'
fresh missing
rm "$SETTINGS"
"$SCRIPT" gw2 >/dev/null 2>&1
check "no settings: a key switch creates it" '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G2-secret ]'
check "no settings: private" '[ "$(stat -c %a "$SETTINGS")" = 600 ]'
fresh invalid
printf '{"env": {' > "$SETTINGS"
"$SCRIPT" gw2 > "$T/out" 2>&1
check "invalid settings: a key switch refuses" 'grep -q "can.t be read as JSON" "$T/out" && [ "$(cat "$SETTINGS")" = "{\"env\": {" ]'
fresh link
mkdir -p "$HOME/dotfiles"
mv "$SETTINGS" "$HOME/dotfiles/settings.json"
ln -s "$HOME/dotfiles/settings.json" "$SETTINGS"
"$SCRIPT" gw2 >/dev/null 2>&1
check "a symbolic link stays one" '[ -L "$SETTINGS" ]'
check "the file it points to has the key" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/dotfiles/settings.json")" = G2-secret ]'
check "no temp file beside it" '[ -z "$(ls -A "$HOME/dotfiles" | grep -v "^settings.json$")" ]'
fresh read-only
mkdir -p "$HOME/store"
mv "$SETTINGS" "$HOME/store/settings.json"
ln -s "$HOME/store/settings.json" "$SETTINGS"
chmod 555 "$HOME/store"
"$SCRIPT" b@example.com > "$T/out" 2>&1
check "a link to a folder that can't be written: a login switch refuses first" '[ "$(live_access)" = A-access ] && grep -q "can.t write" "$T/out"'
"$SCRIPT" gw2 >/dev/null 2>&1
check "a link to a folder that can't be written: a key switch refuses" '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/store/settings.json")" = G1-secret ]'
chmod 755 "$HOME/store"
# By number: a group name can hold a space, as domain users does.
group=$(id -G | tr ' ' '\n' | grep -vxF "$(id -g)" | head -1)
if [ -n "$group" ]; then
    fresh group
    chgrp "$group" "$SETTINGS" && chmod 660 "$SETTINGS"
    "$SCRIPT" gw2 >/dev/null 2>&1
    check "settings keeps its group" '[ "$(stat -c "%a %g" "$SETTINGS")" = "660 $group" ]'
else
    printf 'skipped: settings keeps its group, this user is in no other group\n'
fi

# A gateway that takes its key in headers.
fresh headers
jq -n '{env: {ANTHROPIC_BASE_URL: "https://hdr.example", ANTHROPIC_CUSTOM_HEADERS: "x-portkey-api-key: H-secret",
        ENABLE_TOOL_SEARCH: "true", CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG: "1"}}' > "$SETTINGS"
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" b@example.com > "$T/out" 2>&1
check "headers no account keeps: no refusal" '[ "$(live_access)" = B-access ]'
check "headers no account keeps: left alone" '[ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
"$SCRIPT" key import hdr > "$T/out" 2>&1
check "headers: kept" '[ "$(jq -r .env.ANTHROPIC_CUSTOM_HEADERS "$HOME/.claude-accounts/key_hdr.json")" = "x-portkey-api-key: H-secret" ]'
check "headers: no date, which only a long-lived token keeps" '! jq -e "has(\"valid_until\")" "$HOME/.claude-accounts/key_hdr.json"'
check "headers: marked" 'marked hdr'
"$SCRIPT" a@example.com >/dev/null 2>&1
check "headers: emptied on a switch to a login" 'emptied ANTHROPIC_BASE_URL ANTHROPIC_CUSTOM_HEADERS'
"$SCRIPT" hdr >/dev/null 2>&1
check "headers: back" '[ "$(env_of ANTHROPIC_CUSTOM_HEADERS)" = "x-portkey-api-key: H-secret" ]'

# An Anthropic API key goes in ANTHROPIC_API_KEY, which gateways and the API take as x-api-key.
fresh api-key
jq -n '{env: {ANTHROPIC_API_KEY: "K1-secret", ANTHROPIC_BASE_URL: "https://xkey.example"}}' > "$SETTINGS"
"$SCRIPT" key import k1 >/dev/null 2>&1
printf 'K2-secret\n' | "$SCRIPT" key add k2 --like k1 >/dev/null 2>&1
check "--like an API key: the token goes in ANTHROPIC_API_KEY" '[ "$(jq -c ".env | keys" "$HOME/.claude-accounts/key_k2.json")" = "[\"ANTHROPIC_API_KEY\",\"ANTHROPIC_BASE_URL\"]" ]'
printf 'K3-secret\n' | "$SCRIPT" key add k3 --api-key --base-url https://api.example >/dev/null 2>&1
check "--api-key: the token goes in ANTHROPIC_API_KEY" '[ "$(jq -r .env.ANTHROPIC_API_KEY "$HOME/.claude-accounts/key_k3.json")" = K3-secret ]'
"$SCRIPT" gw1 >/dev/null 2>&1
"$SCRIPT" k1 >/dev/null 2>&1
check "an API key after a bearer token: the token is emptied" 'emptied ANTHROPIC_AUTH_TOKEN'
check "an API key after a bearer token: marked" 'marked k1'
check "an API key after a bearer token: claude takes the API key" '[ "$(auth_method)" = api_key ]'
# An interactive Claude Code uses an ANTHROPIC_API_KEY only once it approved the key, by its last 20 characters in
# ~/.claude.json, which claude auth status doesn't show: a switch to the key approves it.
approved() { jq -e --arg key "$1" '.customApiKeyResponses.approved | index([$key]) != null' "$HOME/.claude.json"; }
rejected() { jq -e --arg key "$1" '.customApiKeyResponses.rejected // [] | index([$key]) != null' "$HOME/.claude.json"; }
check "a switch to an API key approves it for Claude Code" 'approved K1-secret'
check "the approval keeps the rest of .claude.json" \
    '[ "$(jq -r ".oauthAccount.emailAddress, .hasCompletedOnboarding" "$HOME/.claude.json" | tr "\n" " ")" = "a@example.com true " ]'
check "a bearer token is never approved" '! approved G1-secret'
# claude auth status above leaves its locks behind, which a holder older than 15 seconds frees.
rm -rf "$HOME/.claude.json.lock" "$HOME/.claude.lock" "$HOME/.claude/.oauth_refresh.lock"
printf 'K4-secret-0123456789abcdefghijklmnop\n' | "$SCRIPT" key add k4 --api-key --switch > "$T/out" 2>&1
check "only the last 20 characters of a key are approved" 'approved 6789abcdefghijklmnop && ! grep -q K4-secret "$HOME/.claude.json"'
check "the approval leaves no file aside nor a lock of claude" \
    '[ ! -e "$HOME/.claude.json.switch" ] && [ ! -e "$HOME/.claude.json.lock" ] && [ ! -e "$HOME/.claude.lock" ] \
    && [ ! -e "$HOME/.claude/.oauth_refresh.lock" ] && [ "$(stat -c %a "$HOME/.claude.json")" = 600 ]'
check "approving prints no token" no_secret
jq '.customApiKeyResponses = {approved: ["other-key-answer"], rejected: ["K3-secret"]}' "$HOME/.claude.json" > "$T/c" \
    && mv "$T/c" "$HOME/.claude.json"
"$SCRIPT" k3 > "$T/out" 2>&1
check "a key refused in /config, switched to: approved" 'approved K3-secret && ! rejected K3-secret'
check "the other answers stay" 'approved other-key-answer'
jq '.customApiKeyResponses = {approved: [], rejected: []}' "$HOME/.claude.json" > "$T/c" && mv "$T/c" "$HOME/.claude.json"
"$SCRIPT" k3 > "$T/out" 2>&1
check "already on a key never approved: approved" 'grep -q "Already on k3" "$T/out" && approved K3-secret'
BEFORE=$(md5sum < "$HOME/.claude.json")
"$SCRIPT" k3 > "$T/out" 2>&1
check "a key approved already: .claude.json not rewritten" '[ "$(md5sum < "$HOME/.claude.json")" = "$BEFORE" ]'
printf 'K3-renewed-secret\n' | "$SCRIPT" key renew k3 > "$T/out" 2>&1
check "renewing the active API key approves the new one" 'approved K3-renewed-secret && no_secret'
cp "$HOME/.claude.json" "$T/claude.json.good"
printf '{' > "$HOME/.claude.json"
BEFORE=$(md5sum < "$SETTINGS")
"$SCRIPT" k1 > "$T/out" 2>&1; rc=$?
check "an unreadable .claude.json stops a switch to an API key" \
    '[ "$rc" -ne 0 ] && grep -q "claude.json can.t be read as JSON, nothing changed" "$T/out" && [ "$(md5sum < "$SETTINGS")" = "$BEFORE" ]'
check "and leaves no file aside nor a lock of claude" '[ ! -e "$HOME/.claude.json.switch" ] && [ ! -e "$HOME/.claude.json.lock" ]'
cp "$T/claude.json.good" "$HOME/.claude.json"
# A ~/.claude.json that is a link, to a file a dev container shares: the approval goes in that file, the link stays.
fresh linked-approval
mkdir -p "$HOME/shared"
mv "$HOME/.claude.json" "$HOME/shared/.claude.json"
ln -s "$HOME/shared/.claude.json" "$HOME/.claude.json"
printf 'K5-secret\n' | "$SCRIPT" key add k5 --api-key --switch > "$T/out" 2>&1
check "a linked ~/.claude.json: the approval in the file it stands for, the link kept" \
    '[ -L "$HOME/.claude.json" ] && jq -e ".customApiKeyResponses.approved | index([\"K5-secret\"]) != null" "$HOME/shared/.claude.json" \
    && [ "$(stat -c %a "$HOME/shared/.claude.json")" = 600 ] && marked k5'

# A key add waits for its token with the store unlocked.
fresh unlocked
mkfifo "$T/fifo"
"$SCRIPT" key add slow < "$T/fifo" > "$T/out-slow" 2>&1 &
exec 7>"$T/fifo"
# key add holds the store while it starts, then lets it go to wait for the token: on a busy machine that start can
# take more than a second.
held=""
for _ in $(seq 200); do
    if flock -n "$HOME/.claude-accounts/.lock" true; then
        [ -z "$held" ] || break
    else
        held=yes
    fi
    sleep 0.05
done
timeout 10 "$SCRIPT" list > "$T/out" 2>&1
status=$?
check "while a key add waits: list runs" '[ "$status" -eq 0 ] && ! grep -q Waiting "$T/out"'
printf 'S-secret\n' >&7
exec 7>&-
wait
check "then the key add goes on" '[ -f "$HOME/.claude-accounts/key_slow.json" ]'

# Each run removes only what it was writing itself, so other runs never break a switch.
fresh parallel
( while :; do "$SCRIPT" help >/dev/null 2>&1; done ) &
noise=$!
failed=0
for run in $(seq 1 30); do
    target=gw1
    [ $((run % 2)) -eq 0 ] || target=gw2
    "$SCRIPT" "$target" >/dev/null 2>&1 || failed=$((failed + 1))
done
kill "$noise"
wait "$noise" 2>/dev/null
check "switches beside other runs: none fails" '[ "$failed" -eq 0 ]'
check "switches beside other runs: settings whole" 'jq -e .env "$SETTINGS"'
# What a switch killed on the way left aside goes at the next run.
printf 'partial' > "$SETTINGS.switch"
printf 'partial' > "$HOME/.claude/.credentials.json.switch"
"$SCRIPT" list >/dev/null 2>&1
check "what a killed switch left aside is removed" '[ ! -e "$SETTINGS.switch" ] && [ ! -e "$HOME/.claude/.credentials.json.switch" ]'

# A variable of the shell is only worth a warning when it goes before the account switched to.
fresh shell
ANTHROPIC_AUTH_TOKEN=shell-token "$SCRIPT" gw2 > "$T/out" 2>&1
check "a token in the shell, a key switch: no warning, settings goes first" '! grep -q "set in this shell" "$T/out"'
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" gw1 > "$T/out" 2>&1
check "an OAuth token in the shell, a key switch: no warning, the key goes first" '! grep -q "set in this shell" "$T/out"'
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" b@example.com > "$T/out" 2>&1
check "an OAuth token in the shell, a login switch: warned" 'grep -q "CLAUDE_CODE_OAUTH_TOKEN is set in this shell" "$T/out"'
ANTHROPIC_AUTH_TOKEN=shell-token "$SCRIPT" a@example.com > "$T/out" 2>&1
check "a token in the shell that the emptied entry cancels: no warning" '! grep -q "set in this shell" "$T/out"'
CLAUDE_CONFIG_DIR=/elsewhere "$SCRIPT" gw1 > "$T/out" 2>&1
check "CLAUDE_CONFIG_DIR: warned for a key too" 'grep -q "CLAUDE_CONFIG_DIR is set in this shell" "$T/out"'
fresh shell-api-key
jq -n '{env: {ANTHROPIC_API_KEY: "K1-secret"}}' > "$SETTINGS"
"$SCRIPT" key import k1 >/dev/null 2>&1
"$SCRIPT" b@example.com >/dev/null 2>&1
ANTHROPIC_AUTH_TOKEN=shell-token "$SCRIPT" k1 > "$T/out" 2>&1
check "a bearer token in the shell, a switch to an API key: warned" 'grep -q "ANTHROPIC_AUTH_TOKEN is set in this shell" "$T/out"'

# What settings.json sets that claude takes before the account.
fresh overrides
"$SCRIPT" b@example.com >/dev/null 2>&1
set_env '.apiKeyHelper = "echo helper"'
"$SCRIPT" list > "$T/out" 2>&1
check "apiKeyHelper before a login: list says so" 'grep -q "sets apiKeyHelper, which claude uses before b@example.com" "$T/out"'
"$SCRIPT" gw2 > "$T/out" 2>&1
check "apiKeyHelper after a gateway token: nothing said" '! grep -q apiKeyHelper "$T/out"'
set_env '.env.CLAUDE_CODE_USE_BEDROCK = "1"'
"$SCRIPT" list > "$T/out" 2>&1
check "a cloud provider before a key: list says so" 'grep -q "sets CLAUDE_CODE_USE_BEDROCK, which claude uses before gw2" "$T/out"'

# The prompt marks what list marks.
fresh prompt
"$SCRIPT" gw2 >/dev/null 2>&1
printf 'q\n' | script -qfc "$SCRIPT" /dev/null > "$T/out" 2>&1
check "the prompt marks the active key" 'grep -a "gw2" "$T/out" | grep -q active'
check "the prompt doesn't mark the login" '! grep -a "a@example.com" "$T/out" | grep -q active'
set_env '.env.ANTHROPIC_AUTH_TOKEN = "G9-secret"'
printf 'q\n' | script -qfc "$SCRIPT" /dev/null > "$T/out" 2>&1
check "the prompt keeps an unkept key first, and marks it" \
    'grep -aq "it is kept as gw2.example" "$T/out" && grep -a "gw2.example" "$T/out" | grep -q active'
check "the prompt prints no token" no_secret

# What a in the prompt asks for a new account is in test-prompt.sh.

# On the command line, key add --switch switches to the new key. key import has nothing to switch to.
printf 'S1-secret\n' | "$SCRIPT" key add sw1 --base-url https://sw1.example --switch > "$T/out" 2>&1
check "key add --switch: kept, then switched to" 'grep -q "^Kept the gateway key sw1.$" "$T/out" && marked sw1'
"$SCRIPT" key import other --switch > "$T/out" 2>&1; rc=$?
check "key import --switch: refused, it's the key in use already" \
    '[ "$rc" -ne 0 ] && grep -q "Usage: claude-switch key import NAME" "$T/out" && [ ! -e "$HOME/.claude-accounts/key_other.json" ]'

# delete: a gateway key goes as key remove does. The login in ~/.claude stays while a key is active, since the
# next run would keep it again.
"$SCRIPT" delete a@example.com > "$T/out" 2>&1; rc=$?
check "delete the login under a key: refused" \
    '[ "$rc" -ne 0 ] && grep -qx "claude-switch: a@example.com is the account Claude Code is on: switch to another one before you delete it." "$T/out" \
    && ls "$HOME"/.claude-accounts/a@example.com_*.json'
printf 'G10-secret\n' | "$SCRIPT" key add k10 --base-url https://gw10.example > /dev/null 2>&1
"$SCRIPT" delete k10 > "$T/out" 2>&1
check "delete a key: gone" 'grep -qx "Deleted k10." "$T/out" && [ ! -e "$HOME/.claude-accounts/key_k10.json" ] && marked sw1'
mkdir -p "$HOME/.claude-accounts/.usage"
printf '{}\n' > "$HOME/.claude-accounts/.usage/key_sw1.json"
printf 'key_sw1.json\n' > "$HOME/.claude-accounts/.hold"
"$SCRIPT" delete sw1 > "$T/out" 2>&1
check "delete the active key: its entries emptied" \
    'grep -qx "Deleted sw1, and emptied its entries in ~/.claude/settings.json." "$T/out" \
    && [ ! -e "$HOME/.claude-accounts/key_sw1.json" ] && emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL'
check "delete a key: its reading and the hold on it go too" \
    '[ ! -e "$HOME/.claude-accounts/.usage/key_sw1.json" ] && [ ! -e "$HOME/.claude-accounts/.hold" ]'
"$SCRIPT" delete > "$T/out" 2>&1; rc=$?
check "delete without a name: the usage" '[ "$rc" -ne 0 ] && grep -q "Usage: claude-switch delete NAME" "$T/out"'
"$SCRIPT" key remove a@example.com > "$T/out" 2>&1; rc=$?
check "key remove of a claude.ai account: says how to forget it" \
    '[ "$rc" -ne 0 ] && grep -q "a@example.com is a claude.ai account. To forget it: claude-switch delete a@example.com" "$T/out"'

# A key another tool writes while the prompt waits is in test-prompt.sh too.

# A long-lived token, which claude setup-token prints, is the login of a subscription. It's kept as a key, goes to the
# Anthropic API as it is, and a switch puts it in .credentials.json as the login, where every session reads it, a
# sandbox that copied settings.json once too.
fresh token
TOK=$HOME/.claude-accounts/key_tok.json
# The login of .credentials.json is the long-lived token TOKEN, as such a login comes: no refresh token, a year ahead,
# for inference only. TOKEN
token_login_is() {
    jq -e --arg token "$1" --argjson low "$(( $(date +%s%3N) + 364 * 86400000 ))" \
        --argjson high "$(( $(date +%s%3N) + 366 * 86400000 ))" '.claudeAiOauth
        | keys == ["accessToken", "expiresAt", "refreshToken", "scopes"] and .accessToken == $token
        and .refreshToken == null and .scopes == ["user:inference"] and .expiresAt > $low and .expiresAt < $high' \
        "$HOME/.claude/.credentials.json"
}
logged_in() { (cd / && "$REAL_CLAUDE" auth status </dev/null 2>/dev/null | jq -r .loggedIn); }
printf 'sk-ant-oat01-T1-secret\n' | "$SCRIPT" key add tok > "$T/out" 2>&1
check "token: known by its prefix, kept in CLAUDE_CODE_OAUTH_TOKEN alone" \
    '[ "$(jq -c ".env | keys" "$TOK")" = "[\"CLAUDE_CODE_OAUTH_TOKEN\"]" ] && [ "$(jq -r .env.CLAUDE_CODE_OAUTH_TOKEN "$TOK")" = sk-ant-oat01-T1-secret ]'
check "token: says what it kept" 'grep -q "^Kept the long-lived token tok. Switch to it with: claude-switch tok$" "$T/out"'
check "token: the file is private" '[ "$(stat -c %a "$TOK")" = 600 ]'
check "token: add prints no token" no_secret
# claude setup-token makes a token valid a year, a date nothing reads from the token: the year counts from the moment
# it's kept here, the moment it was made or after it. FILE
a_year_ahead() {
    jq -e --argjson low "$(( ($(date +%s) - 600) * 1000 + 31536000000 ))" \
        --argjson high "$(( ($(date +%s) + 5) * 1000 + 31536000000 ))" '.valid_until > $low and .valid_until < $high' "$1"
}
# Dated as it's kept, not by the next run, which dates only a token an older claude-switch kept.
check "token: valid a year from the moment it's kept" 'a_year_ahead "$TOK"'
"$SCRIPT" list > "$T/out" 2>&1
check "token: listed as a long-lived token" 'grep -qE "^  tok +long-lived token +token " "$T/out"'
check "token: list says until when" \
    'until=$(date -d "@$(( $(jq -e .valid_until "$TOK") / 1000 ))" +%d/%m/%Y) && [ -n "$until" ] \
    && grep -qE "^  tok +long-lived token +token +$until " "$T/out"'
check "a gateway key has no such date" '! jq -e "has(\"valid_until\")" "$HOME/.claude-accounts/key_gw1.json"'
# A token an older claude-switch kept has no such date. Its file was written when it was kept and only changed after,
# so it gets a year from the last change of its file, the latest that day can be, once.
OLD_TOK=$HOME/.claude-accounts/key_oldtok.json
jq -n '{kind: "key", name: "oldtok", env: {CLAUDE_CODE_OAUTH_TOKEN: "sk-ant-oat01-old-secret"}}' > "$OLD_TOK"
chmod 600 "$OLD_TOK"
OLD_CHANGED=$(( $(date +%s) - 3 * 86400 ))
touch -d "@$OLD_CHANGED" "$OLD_TOK"
"$SCRIPT" list > "$T/out" 2>&1
check "a token an older claude-switch kept: valid a year from the last change of its file" \
    '[ "$(jq -e .valid_until "$OLD_TOK")" = $(( OLD_CHANGED * 1000 + 31536000000 )) ]'
check "a token an older claude-switch kept: list says until when" \
    'until=$(date -d "@$(( OLD_CHANGED + 31536000 ))" +%d/%m/%Y) && grep -qE "^  oldtok +long-lived token +token +$until " "$T/out"'
check "a token an older claude-switch kept: dating it prints no token" no_secret
"$SCRIPT" list > /dev/null 2>&1
check "a token an older claude-switch kept: dated once, a run after keeps the day" \
    '[ "$(jq -e .valid_until "$OLD_TOK")" = $(( OLD_CHANGED * 1000 + 31536000000 )) ]'
rm -f "$OLD_TOK" "$HOME/.claude-accounts/.usage/key_oldtok.json"
# A name or a URL longer than its column widens it, so every row of list stays in line with the header.
in_line() {
    awk 'NR == 1 { for (i = 1; i <= NF; i++) column[i] = index($0, $i); columns = NF; next }
        !/^[* ] [^ ]/ { exit bad || !columns }
        { for (i = 2; i <= columns; i++) if (substr($0, column[i] - 1, 1) != " " || substr($0, column[i], 1) == " ") bad = 1 }
        END { exit bad || !columns }' "$T/out"
}
printf 'GL-secret\n' | "$SCRIPT" key add a-gateway-key-with-a-long-name \
    --base-url https://gateway-with-a-rather-long-name.example/v1 > /dev/null 2>&1
"$SCRIPT" list > "$T/out" 2>&1
check "list: a name and a URL longer than their columns widen them, every row in line" \
    'grep -q "^  a-gateway-key-with-a-long-name  *https://gateway-with-a-rather-long-name.example/v1  *key " "$T/out" && in_line'
"$SCRIPT" key remove a-gateway-key-with-a-long-name > /dev/null 2>&1
# Beside the login, .credentials.json holds the logins of MCP servers, which are no account's.
jq '.mcpOAuth = {srv: {accessToken: "M-access"}} | .organizationUuid = "org-of-a-0000"' "$HOME/.claude/.credentials.json" \
    > "$T/credentials" && cat "$T/credentials" > "$HOME/.claude/.credentials.json"
(cd / && "$SCRIPT" tok) > "$T/out" 2>&1
check "token: switched, and said Remote Control doesn't run on it" \
    'grep -q "^Switched to tok, a long-lived token. Remote Control doesn.t run on one" "$T/out"'
check "token: the login of .credentials.json, as such a login comes" 'token_login_is sk-ant-oat01-T1-secret'
check "token: out of settings.json, the gateway entries there emptied" \
    '! grep -q sk-ant-oat "$SETTINGS" && emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_DEFAULT_SONNET_MODEL'
check "token: claude is signed in with it" '[ "$(auth_method)" = claude.ai ] && [ "$(logged_in)" = true ]'
check "token: marked, the login it replaced kept by its account, no account of claude.ai named" \
    'marked tok && [ "$(jq -r .login.claudeAiOauth.accessToken "$HOME"/.claude-accounts/a@example.com_*.json)" = A-access ] \
    && [ "$(jq -c "[.oauthAccount, .hasCompletedOnboarding]" "$HOME/.claude.json")" = "[null,true]" ]'
check "token: what is no login stays in .credentials.json, the rest of the login it replaced goes" \
    '[ "$(jq -c "[.mcpOAuth, .organizationUuid]" "$HOME/.claude/.credentials.json")" = "[{\"srv\":{\"accessToken\":\"M-access\"}},null]" ]'
check "token: the account question off for new sessions" '[ "$(env_of CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG)" = 1 ]'
check "token: the switch prints no token" no_secret
"$SCRIPT" tok > "$T/out" 2>&1
check "token: the same token again" 'grep -q "Already on tok" "$T/out"'
"$SCRIPT" b@example.com > "$T/out" 2>&1
check "token to a login: the login in its place, its account named, the token still kept" \
    '[ "$(live_access)" = B-access ] && [ "$(jq -r .oauthAccount.emailAddress "$HOME/.claude.json")" = b@example.com ] \
    && [ "$(jq -r .env.CLAUDE_CODE_OAUTH_TOKEN "$TOK")" = sk-ant-oat01-T1-secret ] && marked b@example.com'
check "token to a login: claude takes the login" '[ "$(auth_method)" = claude.ai ]'
"$SCRIPT" tok >/dev/null 2>&1
"$SCRIPT" gw1 > "$T/out" 2>&1
check "token to a gateway key: the key in settings.json, which claude takes before the token, still the login" \
    '[ "$(env_of ANTHROPIC_AUTH_TOKEN)" = G1-secret ] && marked gw1 && token_login_is sk-ant-oat01-T1-secret \
    && [ "$(auth_method)" = oauth_token ]'
printf 'sk-ant-oat01-T2-secret\n' | "$SCRIPT" key add tok2 --base-url https://gw.example > "$T/out" 2>&1
check "token: an option of a gateway is refused" \
    '[ ! -e "$HOME/.claude-accounts/key_tok2.json" ] && grep -q "A long-lived token goes to the Anthropic API as it is" "$T/out"'
printf 'other-T3-secret\n' | "$SCRIPT" key add tok3 --token > "$T/out" 2>&1
check "token: --token keeps one whatever it starts with" \
    '[ "$(jq -r .env.CLAUDE_CODE_OAUTH_TOKEN "$HOME/.claude-accounts/key_tok3.json")" = other-T3-secret ]'
printf 'x\n' | "$SCRIPT" key add like-tok --like tok > "$T/out" 2>&1
check "token: --like a token is refused" '[ ! -e "$HOME/.claude-accounts/key_like-tok.json" ] && grep -q "tok is a long-lived token" "$T/out"'
# A token kept as the backup of the claude.ai account of its subscription at once, as backup --of does after.
printf 'sk-ant-oat01-T9-secret\n' | "$SCRIPT" key add tb --backup-of b@example.com > "$T/out" 2>&1
check "key add --backup-of: kept as the backup of that account, said" \
    '[ "$(jq -r .backup_of "$HOME/.claude-accounts/key_tb.json")" = "$(jq -r .id "$HOME"/.claude-accounts/b@example.com_*.json)" ] \
    && grep -q "^Kept the long-lived token tb, the backup of b@example.com. " "$T/out"'
"$SCRIPT" list > "$T/out" 2>&1
check "list: a backup names the account it backs up" 'grep -qE "^  tb +backup of b@example.com +token " "$T/out"'
BEFORE_TB=$("$SCRIPT" list 2>/dev/null | sed -n 's/^\* \([^ ]*\) .*/\1/p')
"$SCRIPT" tb > /dev/null 2>&1
check "token kept as a backup: its login names the plan of that account, which claude takes its default model from" \
    '[ "$(jq -c ".claudeAiOauth | [.accessToken, .refreshToken, .subscriptionType, has(\"rateLimitTier\")]" "$HOME/.claude/.credentials.json")" \
    = "[\"sk-ant-oat01-T9-secret\",null,\"pro\",false]" ] && marked tb'
"$SCRIPT" "$BEFORE_TB" > /dev/null 2>&1
printf 'G9-secret\n' | "$SCRIPT" key add gb --base-url https://gb.example --backup-of b@example.com > "$T/out" 2>&1
check "key add --backup-of with a gateway key: refused" \
    '[ ! -e "$HOME/.claude-accounts/key_gb.json" ] && grep -q "Only a long-lived token backs up a claude.ai account" "$T/out"'
printf 'sk-ant-oat01-T10-secret\n' | "$SCRIPT" key add tb2 --backup-of gw1 > "$T/out" 2>&1
check "key add --backup-of a key: refused before the token is asked" \
    '[ ! -e "$HOME/.claude-accounts/key_tb2.json" ] && grep -q "gw1 is no claude.ai account" "$T/out"'
"$SCRIPT" key remove tb > /dev/null 2>&1
"$SCRIPT" tok > "$T/out" 2>&1
check "a gateway key to the token that is the login behind it: the key emptied, the login as it was" \
    'grep -q "^Switched to tok, a long-lived token" "$T/out" && emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL \
    && token_login_is sk-ant-oat01-T1-secret && marked tok'
jq '.valid_until = 1000' "$TOK" > "$T/tok" && cat "$T/tok" > "$TOK"
printf 'sk-ant-oat01-T4-secret\n' | "$SCRIPT" key renew tok > "$T/out" 2>&1
check "token renew: the new token in the same entry, and in the login" \
    '[ "$(jq -c ".env" "$TOK")" = "{\"CLAUDE_CODE_OAUTH_TOKEN\":\"sk-ant-oat01-T4-secret\"}" ] \
    && token_login_is sk-ant-oat01-T4-secret && ! grep -q sk-ant-oat "$SETTINGS" && marked tok \
    && grep -q "^Renewed tok. Running sessions take the new token at their next request.$" "$T/out"'
check "token renew: prints no token" no_secret
check "token renew: valid a year from the new token" 'a_year_ahead "$TOK"'
mkdir -p "$HOME/.claude-accounts/.usage"
printf '{"rejected": 1}\n' > "$HOME/.claude-accounts/.usage/key_tok3.json"
printf 'sk-ant-oat01-T5-secret\n' | "$SCRIPT" key renew tok3 > "$T/out" 2>&1
check "token renew: what the old token was read to have, a refusal of it, goes" \
    'grep -q "^Renewed the long-lived token tok3.$" "$T/out" && [ ! -e "$HOME/.claude-accounts/.usage/key_tok3.json" ]'
printf 'sk-ant-oat01-T6-secret\n' | "$SCRIPT" key renew gw2 > "$T/out" 2>&1
check "renew a gateway key with a long-lived token: refused" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_gw2.json")" = G2-secret ] && grep -q "gw2 is a gateway key, nothing changed" "$T/out"'
rm -f "$T/calls"
"$SCRIPT" login tok > "$T/out" 2>&1
check "login with a token: refused, says what renews it" \
    'grep -q "tok is a long-lived token, it has no sign-in" "$T/out" && grep -q "key renew tok" "$T/out" && [ ! -e "$T/calls" ]'
# The token Claude Code is signed in with would come back as an account at the next run: it goes once another is in use.
"$SCRIPT" key remove tok > "$T/out" 2>&1
check "token remove while it's the login: refused, it stays" \
    'grep -q "tok is the account Claude Code is on: switch to another one before you remove it." "$T/out" && [ -f "$TOK" ] \
    && token_login_is sk-ant-oat01-T4-secret'
"$SCRIPT" delete tok > "$T/out" 2>&1
check "token delete while it's the login: refused too" \
    'grep -q "tok is the account Claude Code is on: switch to another one before you delete it." "$T/out" && [ -f "$TOK" ]'
# A token another tool writes in settings.json, or one written there by hand: kept as an account first.
set_env '.env.CLAUDE_CODE_OAUTH_TOKEN = "sk-ant-oat01-T7-secret"'
"$SCRIPT" list > "$T/out" 2>&1
# Before marked, a run of its own, which would date a token kept without its day.
check "an unkept token: valid a year from the moment it's kept" 'a_year_ahead "$HOME/.claude-accounts/key_long-lived_token.json"'
check "an unkept token: kept as long-lived token" \
    '[ "$(jq -r .env.CLAUDE_CODE_OAUTH_TOKEN "$HOME/.claude-accounts/key_long-lived_token.json")" = sk-ant-oat01-T7-secret ] \
    && grep -q "held a long-lived token no account kept: it is kept as long-lived token" "$T/out" && marked "long-lived token"'
check "an unkept token in settings.json: its own entry there is no override" '! grep -q "which claude uses before" "$T/out"'
set_env '.apiKeyHelper = "echo helper"'
"$SCRIPT" list > "$T/out" 2>&1
check "an unkept token in settings.json: apiKeyHelper goes before it there, said" \
    'grep -q "sets apiKeyHelper, which claude uses before long-lived token" "$T/out"'
set_env 'del(.apiKeyHelper)'
check "an unkept token: prints no token" no_secret
"$SCRIPT" key remove "long-lived token" > "$T/out" 2>&1
check "token remove: the active one emptied in settings, the login behind it in use again" \
    'grep -q "^Removed the long-lived token long-lived token, and emptied its entries" "$T/out" && emptied CLAUDE_CODE_OAUTH_TOKEN \
    && marked tok'
# key import keeps a token settings.json holds the same way.
set_env '.env.CLAUDE_CODE_OAUTH_TOKEN = "sk-ant-oat01-T8-secret"'
"$SCRIPT" key import imported-tok > "$T/out" 2>&1
check "key import of a token: valid a year from the moment it's kept" \
    'a_year_ahead "$HOME/.claude-accounts/key_imported-tok.json"'
"$SCRIPT" key remove imported-tok > /dev/null 2>&1
# A token an older claude-switch put in settings.json goes to .credentials.json at the next switch to it.
"$SCRIPT" b@example.com >/dev/null 2>&1
set_env '.env.CLAUDE_CODE_OAUTH_TOKEN = "sk-ant-oat01-T4-secret"'
"$SCRIPT" tok > "$T/out" 2>&1
check "a token in settings.json, as an older version put it there: the login now, emptied there" \
    'grep -q "^Switched to tok, a long-lived token" "$T/out" && token_login_is sk-ant-oat01-T4-secret \
    && emptied CLAUDE_CODE_OAUTH_TOKEN && marked tok \
    && [ "$(jq -r .login.claudeAiOauth.accessToken "$HOME"/.claude-accounts/b@example.com_*.json)" = B-access ]'
# Behind a token, what settings.json sets that claude takes first: apiKeyHelper and a profile, which go before any
# login, not CLAUDE_CODE_OAUTH_TOKEN emptied.
"$SCRIPT" tok >/dev/null 2>&1
"$SCRIPT" list > "$T/out" 2>&1
check "token: its own entry is no override" '! grep -q "which claude uses before" "$T/out"'
set_env '.apiKeyHelper = "echo helper"'
"$SCRIPT" list > "$T/out" 2>&1
check "token: apiKeyHelper goes before it, said" 'grep -q "sets apiKeyHelper, which claude uses before tok" "$T/out"'
set_env 'del(.apiKeyHelper) | .env.ANTHROPIC_PROFILE = "work"'
"$SCRIPT" list > "$T/out" 2>&1
check "token: a profile goes before it, as before any login, said" \
    'grep -q "sets ANTHROPIC_PROFILE, which claude uses before tok" "$T/out"'
set_env 'del(.env.ANTHROPIC_PROFILE)'
ANTHROPIC_API_KEY=shell-key "$SCRIPT" b@example.com >/dev/null 2>&1
ANTHROPIC_API_KEY=shell-key "$SCRIPT" tok > "$T/out" 2>&1
check "token: an API key in the shell that settings.json doesn't cancel, warned" \
    'grep -q "ANTHROPIC_API_KEY is set in this shell" "$T/out"'
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" b@example.com >/dev/null 2>&1
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" tok > "$T/out" 2>&1
check "token: another token in the shell that settings.json empties, no warning" '! grep -q "set in this shell" "$T/out"'
set_env 'del(.env.CLAUDE_CODE_OAUTH_TOKEN)'
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" b@example.com >/dev/null 2>&1
CLAUDE_CODE_OAUTH_TOKEN=shell-token "$SCRIPT" tok > "$T/out" 2>&1
check "token: another token in the shell that nothing empties, warned: claude takes it before the login" \
    'grep -q "CLAUDE_CODE_OAUTH_TOKEN is set in this shell" "$T/out"'

# Each group keeps a key once: own and proxy keep the same key as accounts of their own.
fresh both-groups
proxy_key() {
    jq -n --arg name "$1" --arg token "$2" --arg base "$3" '{kind: "key", name: $name, id: ("0a0b0c0d0e0" + ($name | length
        | tostring)), group: "proxy", env: {ANTHROPIC_AUTH_TOKEN: $token, ANTHROPIC_BASE_URL: $base}}' \
        > "$HOME/.claude-accounts/key_$1.json"
    chmod 600 "$HOME/.claude-accounts/key_$1.json"
}
proxy_key px X-secret https://x.example
printf 'X-secret\n' | "$SCRIPT" key add mine --base-url https://x.example > "$T/out" 2>&1
check "key add of a key proxy keeps: kept in own too, proxy's stays" \
    '[ "$(jq -r "(.group // \"own\") + \" \" + .env.ANTHROPIC_AUTH_TOKEN" "$HOME/.claude-accounts/key_mine.json")" = "own X-secret" ] \
    && [ "$(jq -r .group "$HOME/.claude-accounts/key_px.json")" = proxy ]'
printf 'X-secret\n' | "$SCRIPT" key add again --base-url https://x.example > "$T/out" 2>&1
check "key add of it in own again: refused" \
    'grep -q "already kept as mine" "$T/out" && [ ! -e "$HOME/.claude-accounts/key_again.json" ]'
printf 'Y-secret\n' | "$SCRIPT" key renew mine > "$T/out" 2>&1
printf 'Y-secret\n' | "$SCRIPT" key renew px >> "$T/out" 2>&1
check "key renew of each copy: both take the new key" \
    '[ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_mine.json")" = Y-secret ] \
    && [ "$(jq -r .env.ANTHROPIC_AUTH_TOKEN "$HOME/.claude-accounts/key_px.json")" = Y-secret ]'
check "key renew of each copy: prints no token" no_secret
# key import keeps the key in use in own, where proxy alone keeps it.
proxy_key pz Z-secret https://z.example
printf 'proxy\n' > "$HOME/.claude-accounts/.group"
set_env '.env = {ANTHROPIC_AUTH_TOKEN: "Z-secret", ANTHROPIC_BASE_URL: "https://z.example"}'
"$SCRIPT" key import mine-z > "$T/out" 2>&1
check "key import of the key proxy keeps, in proxy: kept in own, proxy's still in use" \
    '[ "$(jq -r "(.group // \"own\") + \" \" + .env.ANTHROPIC_AUTH_TOKEN" "$HOME/.claude-accounts/key_mine-z.json")" = "own Z-secret" ] \
    && marked pz'
"$SCRIPT" key import mine-z2 > "$T/out" 2>&1
check "key import of it again: refused, own keeps it" \
    'grep -q "already kept as mine-z" "$T/out" && [ ! -e "$HOME/.claude-accounts/key_mine-z2.json" ]'

# A model name of yours, set on a claude.ai account: a switch to a key keeps it aside, and it's back once no key is in
# use, here once the key in use is removed.
fresh own-values
"$SCRIPT" b@example.com >/dev/null 2>&1
set_env '.env.ANTHROPIC_MODEL = "mine/main"'
"$SCRIPT" gw2 >/dev/null 2>&1
check "to a key: your model name unset there" '[ "$(env_of ANTHROPIC_MODEL)" = "" ] && marked gw2'
"$SCRIPT" key remove gw2 > "$T/out" 2>&1
check "the key in use removed: your model name back" \
    '[ "$(env_of ANTHROPIC_MODEL)" = mine/main ] && emptied ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL && marked b@example.com'

printf '%d passed, %d failed\n' "$passes" "$fails"
[ "$fails" -eq 0 ]
