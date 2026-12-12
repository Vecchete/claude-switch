#!/usr/bin/env bash
# claude-switch's waiter. Claude Code runs it in the background at the start of each session and at the end of each
# turn, hooks of ~/.claude/settings.json with asyncRewake, which claude-switch auto on writes. It waits until
# claude-switch hands the session /after-switch after a switch, through a FIFO of its own, then puts the words on stderr
# and exits 2: that wakes the session at once when it waits at its prompt, and right after its turn when it's busy. One
# waits for each Claude Code process, the others exit at once. It exits 0 in every other case, so it never wakes a
# session in a loop.
set -u
STORE=$HOME/.claude-accounts
WAKE=$STORE/.wake
# How often it looks whether its Claude Code still runs, in seconds.
CHECK=${CLAUDE_SWITCH_WAKE_CHECK:-60}
[ -d "$STORE" ] || exit 0
input=$(head -c 1048576 2>/dev/null) || input=""

# The moment process PID started, as /proc has it, which Claude Code's records keep as procStart. Fails once it's gone.
# PID
start_of() {
    local stat
    read -r stat 2>/dev/null < "/proc/$1/stat" || return 1
    set -- ${stat##*) }
    [ $# -ge 20 ] || return 1
    printf '%s\n' "${20}"
}

# The Claude Code process of this hook, in CLAUDE: the one CLAUDE_PID names, which Claude Code gives its hooks, or the
# nearest process named claude above this one. Fails in a session of Claude Desktop, which goes on with the login of
# Desktop: woken, it would meet the limit again.
find_claude() {
    local pid=$$ steps stat name program
    CLAUDE=${CLAUDE_PID:-}
    for ((steps = 0; steps < 64 && pid > 1; steps++)); do
        read -r name 2>/dev/null < "/proc/$pid/comm" || break
        IFS= read -r -d '' program 2>/dev/null < "/proc/$pid/cmdline" || true
        [ "$name" != claude-desktop ] && [ "${program##*/}" != claude-desktop ] || return 1
        [ -n "$CLAUDE" ] || [ "$name" != claude ] || [ "$pid" = $$ ] || CLAUDE=$pid
        read -r stat 2>/dev/null < "/proc/$pid/stat" || break
        set -- ${stat##*) }
        pid=$2
    done
    [[ $CLAUDE =~ ^[0-9]+$ ]]
}

# True when the session of CLAUDE goes on taking messages: one a person attends in its terminal, or one a program shows
# a person as it's written, from messages it streams in, as Yep Anywhere does. A run of claude -p, or of the Agent SDK
# for one prompt, ends once it answered, and Claude Code waits for its background hooks before it ends: a waiter would
# hold it there.
lasting() {
    local arguments argument previous="" streamed="" partial="" printing=""
    [ "${CLAUDE_CODE_SESSION_ATTENDED-}" != 1 ] || return 0
    mapfile -d '' -t arguments 2>/dev/null < "/proc/$CLAUDE/cmdline" || return 1
    for argument in "${arguments[@]:1}"; do
        case $argument in
            --input-format=stream-json) streamed=yes ;;
            stream-json) [ "$previous" != --input-format ] || streamed=yes ;;
            --include-partial-messages) partial=yes ;;
            -p | --print) printing=yes ;;
        esac
        previous=$argument
    done
    [ -n "$streamed" ] && [ -n "$partial" ] && return 0
    # A Claude Code that doesn't say whether a person attends: its terminal session.
    [ -z "${CLAUDE_CODE_SESSION_ATTENDED+set}" ] && [ "${CLAUDE_CODE_ENTRYPOINT:-}" = cli ] && [ -z "$printing" ]
}

# Takes away what waiters of processes gone left behind, killed with their Claude Code.
tidy() {
    local file key
    for file in "$WAKE"/*.lock; do
        [ -e "$file" ] || continue
        key=${file##*/}
        key=${key%.lock}
        [ "$(start_of "${key%%-*}")" = "${key#*-}" ] || rm -f "$WAKE/$key.json" "$WAKE/$key.fifo" "$WAKE/$key.lock"
    done
}

leave() {
    rm -f "$BASE.fifo" "$BASE.json"
}

find_claude && lasting || exit 0
START=$(start_of "$CLAUDE") || exit 0
umask 077
mkdir -p "$WAKE" 2>/dev/null && chmod 700 "$WAKE" 2>/dev/null || exit 0
BASE=$WAKE/$CLAUDE-$START
# Each run writes the record, since the session id of a process changes with /clear.
jq -c -n --argjson pid "$CLAUDE" --arg start "$START" --arg entry "${CLAUDE_CODE_ENTRYPOINT:-}" '([inputs][0]
    | objects // {}) as $hook | {pid: $pid, start: $start, sessionId: ($hook.session_id // null),
    transcript: ($hook.transcript_path // null), cwd: ($hook.cwd // null),
    entrypoint: (if $entry == "" then null else $entry end)}' <<< "$input" > "$BASE.json.$$" 2>/dev/null \
    && mv -f "$BASE.json.$$" "$BASE.json" || { rm -f "$BASE.json.$$"; exit 0; }
# Not exec 9> ... 2>/dev/null, which would send the stderr Claude reads to /dev/null for good.
{ exec 9> "$BASE.lock"; } 2>/dev/null || exit 0
flock -n 9 || exit 0
trap 'leave; exit 0' TERM HUP INT
tidy
rm -f "$BASE.fifo"
mkfifo -m 600 "$BASE.fifo" 2>/dev/null || { leave; exit 0; }
# Open both ways, so a writer never waits and the FIFO never ends: claude-switch knows the waiter by it.
exec 3<> "$BASE.fifo" || { leave; exit 0; }
while :; do
    message=""
    IFS= read -r -d '' -t "$CHECK" message <&3
    status=$?
    if [ "$status" -eq 0 ]; then
        case $message in
            tell$'\n'?*)
                message=${message#tell$'\n'}
                while [ "${message%$'\n'}" != "$message" ]; do
                    message=${message%$'\n'}
                done
                leave
                printf '%s\n' "$message" >&2
                exit 2
                ;;
        esac
    elif [ "$status" -le 128 ] || [ "$(start_of "$CLAUDE")" != "$START" ]; then
        # The FIFO broke, or the process is gone.
        leave
        exit 0
    fi
done
