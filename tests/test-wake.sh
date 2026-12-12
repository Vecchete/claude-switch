#!/usr/bin/env bash
# Usage: test-wake.sh WAKE USAGE_PY. The waiter Claude Code runs in the background at the start of a session and at
# the end of each turn, on a scratch HOME, with stand-in Claude Code processes: one waits for each process, the words
# of /after-switch go on stderr with exit 2 once claude-switch hands them over, nothing else wakes it, and its files go
# when it ends.
set -u
WAKE=$(readlink -f "$1")
USAGE_PY=$(readlink -f "$2")
T=$(mktemp -d "${TMPDIR:-/tmp}/claude-switch-wake.XXXXXX")
# A waiter this suite started that still waits, as one of a broken wake.sh can, ends with it.
cleanup() {
    local pid
    kill $(jobs -p) 2>/dev/null
    for pid in $(pgrep -f -- "${WAKE##*/}"); do
        { tr '\0' '\n' < "/proc/$pid/environ"; } 2>/dev/null | grep -q "^HOME=$T/" && kill "$pid" 2>/dev/null
    done
    rm -rf "$T"
}
trap cleanup EXIT
export HOME=$T/home TZ=UTC CLAUDE_SWITCH_WAKE_CHECK=1
unset CLAUDE_PID CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_SESSION_ATTENDED CLAUDE_CONFIG_DIR TMUX TMUX_PANE
STORE=$HOME/.claude-accounts
DIR=$STORE/.wake
mkdir -p "$HOME/.claude/sessions" "$STORE" "$T/bin" "$T/run" "$T/desk" "$T/bare"
chmod 700 "$STORE"
fails=0 passes=0
check() {
    if eval "$2" >/dev/null 2>&1; then passes=$((passes + 1)); else fails=$((fails + 1)); printf 'FAIL %s\n' "$1"; fi
}
# True once CONDITION holds, within 5 seconds.
soon() {
    local _
    for _ in $(seq 50); do
        eval "$1" >/dev/null 2>&1 && return 0
        sleep 0.1
    done
    return 1
}

# A stand-in Claude Code: a process named claude, as Claude Code's own is, that runs until it's killed.
printf '#!/bin/bash\nwhile :; do sleep 1; done\n' > "$T/bin/claude"
# One that runs the command it's given as its child, as Claude Code runs a hook, here without CLAUDE_PID.
printf '#!/bin/bash\n"$@"\n' > "$T/run/claude"
# Claude Desktop, running a session of its own.
printf '#!/bin/bash\n"$@"\n' > "$T/desk/claude-desktop"
chmod +x "$T/bin/claude" "$T/run/claude" "$T/desk/claude-desktop"

start_of() { sed 's/.*) //' "/proc/$1/stat" | cut -d' ' -f20; }
# The CPU time process PID used, in ticks. PID
ticks() { sed 's/.*) //' "/proc/$1/stat" | awk '{ print $12 + $13 }'; }
# True when a process named claude runs this suite, a Claude Code session the suite was started from.
claude_above() {
    local pid=$$
    while [ "$pid" -gt 1 ]; do
        [ "$(cat "/proc/$pid/comm" 2>/dev/null)" != claude ] || return 0
        pid=$(sed 's/.*) //' "/proc/$pid/stat" | cut -d' ' -f2)
    done
    return 1
}
# What Claude Code gives a hook on stdin, for the session ID. ID [EVENT]
input() {
    jq -nc --arg id "$1" --arg event "${2:-SessionStart}" '{session_id: $id, transcript_path: ("/work/" + $id + ".jsonl"),
        cwd: "/work/project", hook_event_name: $event, source: "startup"}'
}
# The waiter, run as Claude Code runs the hook of session ID in the Claude Code of PID, in the background: its exit
# status in $T/rc.N and its stderr in $T/err.N, N the number of the run, in RUN. Its stdout goes nowhere, so a waiter
# that never ends doesn't hold the output of the suite. PID ID [EVENT]
run=0
waiter() {
    run=$((run + 1))
    (input "$2" "${3:-SessionStart}" | CLAUDE_PID=$1 CLAUDE_CODE_ENTRYPOINT=cli "$WAKE" 2> "$T/err.$run"
        echo $? > "$T/rc.$run") > /dev/null &
    WAITER=$!
}
ended() { [ -e "$T/rc.$1" ]; }
# The waiter of the last run, by the name of its file, which a mutant of tests/mutants.py changes.
waiter_pid() { pgrep -P "$WAITER" -f "${WAKE##*/}"; }
status() { cat "$T/rc.$1"; }
# Writes TEXT and a NUL in FIFO at once, as usage.py hands /after-switch over. Fails when nobody reads it. FIFO TEXT
hand() {
    python3 -I -c 'import os, sys
descriptor = os.open(sys.argv[1], os.O_WRONLY | os.O_NONBLOCK)
os.write(descriptor, sys.argv[2].encode() + b"\0")
os.close(descriptor)' "$1" "$2"
}

"$T/bin/claude" &
S1=$!
B1=$DIR/$S1-$(start_of $S1)
waiter $S1 s1
FIRST=$run
check "arms: a FIFO of its own for the Claude Code process" 'soon "[ -p \"$B1.fifo\" ]"'
check "arms: private" '[ "$(stat -c %a "$DIR")" = 700 ] && [ "$(stat -c %a "$B1.fifo")" = 600 ]'
check "arms: the record of the session, private" '[ "$(jq -c "[.pid, .start, .sessionId, .transcript, .cwd, .entrypoint]" "$B1.json")" = "[$S1,\"$(start_of $S1)\",\"s1\",\"/work/s1.jsonl\",\"/work/project\",\"cli\"]" ] && [ "$(stat -c %a "$B1.json")" = 600 ]'
W=$(waiter_pid)
T0=$(ticks "$W")
check "arms: it waits without polling, no process of its own and no CPU" 'sleep 2; ! ended $FIRST && [ -z "$(pgrep -P "$W")" ] && [ $(($(ticks "$W") - T0)) -le 1 ]'

# The end of a turn, and /clear, which gives the process another session id.
waiter $S1 s2 Stop
check "one waits for each process: the next run exits 0 at once" 'soon "ended $run" && [ "$(status $run)" = 0 ]'
check "the record follows the session id the process is on, as after /clear" '[ "$(jq -r .sessionId "$B1.json")" = s2 ]'
check "the first still waits" '! ended $FIRST && [ -p "$B1.fifo" ]'
hand "$B1.fifo" "hello"
hand "$B1.fifo" "tell"
check "nothing but tell and its words wakes it" 'sleep 1.5; ! ended $FIRST'

hand "$B1.fifo" $'tell\nWords of the switch.\nSecond line.\n'
check "tell: exit 2, which wakes the session" 'soon "ended $FIRST" && [ "$(status $FIRST)" = 2 ]'
check "tell: the words on stderr, which Claude reads" '[ "$(cat "$T/err.$FIRST")" = "$(printf "Words of the switch.\nSecond line.")" ]'
check "tell: its FIFO and record go" '[ ! -e "$B1.fifo" ] && [ ! -e "$B1.json" ]'
check "tell: nothing waits there any more" '! hand "$B1.fifo" x'

# The end of the turn the words started.
waiter $S1 s2 Stop
AGAIN=$run
check "the end of the turn it woke arms it again" 'soon "[ -p \"$B1.fifo\" ]" && ! ended $AGAIN'
kill $S1
check "ends once its Claude Code is gone, exit 0" 'soon "ended $AGAIN" && [ "$(status $AGAIN)" = 0 ]'
check "ends: its FIFO and record go" '[ ! -e "$B1.fifo" ] && [ ! -e "$B1.json" ]'

"$T/bin/claude" &
S2=$!
B2=$DIR/$S2-$(start_of $S2)
waiter $S2 t1
check "arms for another process" 'soon "[ -p \"$B2.fifo\" ]"'
kill -TERM "$(waiter_pid)"
check "TERM, as Claude Code ends its hooks with the session: exit 0" 'soon "ended $run" && [ "$(status $run)" = 0 ]'
check "TERM: its FIFO and record go" '[ ! -e "$B2.fifo" ] && [ ! -e "$B2.json" ]'
check "TERM: stderr says nothing" '[ ! -s "$T/err.$run" ]'

# The files of a process gone, left by a waiter killed with it, go when another one arms.
touch "$DIR/99999999-1.json" "$DIR/99999999-1.lock"
mkfifo "$DIR/99999999-1.fifo"
waiter $S2 t2
check "the files of a process gone go when the next waiter arms" 'soon "[ -p \"$B2.fifo\" ]" && [ ! -e "$DIR/99999999-1.json" ] && [ ! -e "$DIR/99999999-1.fifo" ] && [ ! -e "$DIR/99999999-1.lock" ]'
kill -TERM "$(waiter_pid)"
soon "ended $run"

(input none | HOME=$T/bare CLAUDE_PID=$S2 "$WAKE"; echo $? > "$T/rc.bare") > /dev/null &
check "no store of accounts: exit 0 at once, nothing written" 'soon "[ -e \"$T/rc.bare\" ]" && [ "$(cat "$T/rc.bare")" = 0 ] && [ -z "$(ls -A "$T/bare")" ]'
# Run from a Claude Code session, the suite has one above it.
if ! claude_above; then
    (input none | env -u CLAUDE_PID "$WAKE"; echo $? > "$T/rc.none") > /dev/null &
    check "no Claude Code above it: exit 0 at once" 'soon "[ -e \"$T/rc.none\" ]" && [ "$(cat "$T/rc.none")" = 0 ]'
fi
(input gone | CLAUDE_PID=99999999 "$WAKE"; echo $? > "$T/rc.gone") > /dev/null &
check "a Claude Code that isn't there: exit 0 at once" 'soon "[ -e \"$T/rc.gone\" ]" && [ "$(cat "$T/rc.gone")" = 0 ]'
check "nothing armed for either" '[ -z "$(ls "$DIR"/*.fifo 2>/dev/null)" ]'

(input child | env -u CLAUDE_PID CLAUDE_CODE_ENTRYPOINT=cli "$T/run/claude" "$WAKE" 2> "$T/err.child"
    echo $? > "$T/rc.child") > /dev/null &
check "without CLAUDE_PID, the Claude Code it runs under" 'soon "ls \"$DIR\"/*.fifo" && [ "$(cat "/proc/$(jq -r .pid "$DIR"/*.json)/comm")" = claude ]'
for fifo in "$DIR"/*.fifo; do
    hand "$fifo" $'tell\nCarry on.' 2>/dev/null
done
check "without CLAUDE_PID: tell wakes it too" 'soon "[ -e \"$T/rc.child\" ]" && [ "$(cat "$T/rc.child")" = 2 ] && [ "$(cat "$T/err.child")" = "Carry on." ]'

(input desk | env -u CLAUDE_PID CLAUDE_CODE_SESSION_ATTENDED=1 "$T/desk/claude-desktop" "$T/run/claude" "$WAKE"
    echo $? > "$T/rc.desk") > /dev/null &
check "a session of Claude Desktop, which keeps its own login: exit 0 at once, nothing armed" 'soon "[ -e \"$T/rc.desk\" ]" && [ "$(cat "$T/rc.desk")" = 0 ] && [ -z "$(ls "$DIR"/*.json 2>/dev/null)" ]'

# A session that ends once it answered: Claude Code waits for its background hooks before it ends, so a waiter would
# hold it. One that goes on taking messages: a terminal session a person attends, and one a program shows a person as
# it's written, Yep Anywhere's. As Claude Code 2.1.341 and the Agent SDK 0.3.337 start them and set their hooks, and
# without CLAUDE_CODE_SESSION_ATTENDED, as an older Claude Code, when ATTENDED is a dash.
# NAME ATTENDED ENTRYPOINT ARGUMENTS...
kind() {
    local name=$1 attended=(CLAUDE_CODE_SESSION_ATTENDED=$2) entry=$3 session
    shift 3
    [ "${attended[0]}" != CLAUDE_CODE_SESSION_ATTENDED=- ] || attended=()
    "$T/bin/claude" "$@" &
    session=$!
    (input "$name" | env "${attended[@]}" CLAUDE_PID=$session CLAUDE_CODE_ENTRYPOINT=$entry "$WAKE" 2> "$T/err.$name"
        echo $? > "$T/rc.$name") > /dev/null &
    KIND=$DIR/$session-$(start_of $session)
}
kind print 0 sdk-cli -p "Reply with OK."
check "claude -p, which ends once it answered: exit 0 at once, nothing armed" 'soon "[ -e \"$T/rc.print\" ]" && [ "$(cat "$T/rc.print")" = 0 ] && [ ! -e "$KIND.json" ]'
kind once 0 sdk-ts --output-format stream-json --verbose --input-format stream-json --model=haiku
check "one prompt of the Agent SDK: exit 0 at once, nothing armed" 'soon "[ -e \"$T/rc.once\" ]" && [ "$(cat "$T/rc.once")" = 0 ] && [ ! -e "$KIND.json" ]'
kind yep 0 sdk-ts --output-format stream-json --verbose --input-format stream-json --model=haiku \
    --permission-prompt-tool=stdio --include-partial-messages --session-id=cd49613f-dedb-41a2-8497-df8606668d3e
check "a session of Yep Anywhere, streamed to a person as it's written: it arms" 'soon "[ -p \"$KIND.fifo\" ]" && [ ! -e "$T/rc.yep" ]'
hand "$KIND.fifo" $'tell\nCarry on.'
check "a session of Yep Anywhere: tell wakes it" 'soon "[ -e \"$T/rc.yep\" ]" && [ "$(cat "$T/rc.yep")" = 2 ]'
kind attended 1 cli
check "a terminal session a person attends: it arms" 'soon "[ -p \"$KIND.fifo\" ]" && [ ! -e "$T/rc.attended" ]'
hand "$KIND.fifo" $'tell\nCarry on.'
soon "[ -e \"$T/rc.attended\" ]"
kind printed - cli -p "Reply with OK."
check "claude -p of a Claude Code that doesn't say whether a person attends: exit 0 at once" 'soon "[ -e \"$T/rc.printed\" ]" && [ "$(cat "$T/rc.printed")" = 0 ] && [ ! -e "$KIND.json" ]'

# usage.py remote restore hands /after-switch to the waiter itself: in a session outside tmux, where no key reaches it,
# and in one Claude Code keeps no record of, Yep Anywhere's, whose last turn a limit stopped.
mkdir -p "$HOME/.claude/skills/after-switch" "$HOME/.claude/projects/-work"
printf -- '---\ndescription: test\ndisable-model-invocation: true\n---\n\nCarry on, the account changed.\n' \
    > "$HOME/.claude/skills/after-switch/SKILL.md"
jq -n '{bindings: [{context: "Chat", bindings: {"ctrl+x ctrl+q": "command:remote-control",
    "ctrl+x ctrl+r": "command:after-switch"}}]}' > "$HOME/.claude/keybindings.json"
"$T/bin/claude" &
S4=$!
jq -n --argjson pid $S4 --arg start "$(start_of $S4)" '{pid: $pid, procStart: $start, kind: "interactive",
    status: "idle", name: "recorded", statusUpdatedAt: 0}' > "$HOME/.claude/sessions/$S4.json"
waiter $S4 aaaaaaaa-0000-4000-8000-000000000004
E4=$run
"$T/bin/claude" &
S5=$!
YA=bbbbbbbb-0000-4000-8000-000000000005
jq -nc '{type: "user", timestamp: "2026-12-12T00:00:00Z", message: {content: "go on"}},
    {type: "assistant", timestamp: "2026-12-12T00:00:01Z", isApiErrorMessage: true,
    message: {content: [{type: "text", text: "You have hit your limit"}]}}' > "$HOME/.claude/projects/-work/$YA.jsonl"
waiter $S5 $YA
E5=$run
soon "[ -p \"$DIR/$S4-$(start_of $S4).fifo\" ] && [ -p \"$DIR/$S5-$(start_of $S5).fifo\" ]"
export CLAUDE_SWITCH_REMOTE_SETTLE=1 CLAUDE_SWITCH_REMOTE_BACK=2 CLAUDE_SWITCH_REMOTE_WAIT=10 \
    CLAUDE_SWITCH_REMOTE_SOCKET=$T/none.sock
python3 -I "$USAGE_PY" remote save
timeout 60 python3 -I "$USAGE_PY" remote restore > "$T/restore.out"
check "restore: the waiter of a session outside tmux takes the words of /after-switch, and wakes it" \
    'soon "ended $E4" && [ "$(status $E4)" = 2 ] && [ "$(cat "$T/err.$E4")" = "Carry on, the account changed." ]'
check "restore: and the waiter of a session Claude Code keeps no record of, which a limit stopped" \
    'soon "ended $E5" && [ "$(status $E5)" = 2 ] && [ "$(cat "$T/err.$E5")" = "Carry on, the account changed." ]'
check "restore: done with both" '[ ! -e "$STORE/.remote.json" ]'

printf '%d passed, %d failed\n' "$passes" "$fails"
[ "$fails" -eq 0 ]
