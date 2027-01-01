# Tests

The tests run every part of claude-switch against the files of the checkout, never against the installed
ones, and each suite on a scratch `HOME`. They never read or change your own accounts.

## What they need

- bash, `jq`, `flock` and `script` from util-linux, Python 3, `node` for the suite of the extension,
  `strace` for the question about the account in the suite of the service of root, the `jsonschema` module of
  Python for the suite of the protocol, and `git` for the version `install.sh` writes.
- The native Claude Code binary at `~/.local/bin/claude`. `test-switch.sh` and `test-keys.sh` run its
  `claude auth status` on the scratch `HOME`, to check what Claude Code itself makes of the files a
  switch writes. It needs no network.

## Running them

```bash
tests/run.sh                 # every suite
tests/run.sh switch keys     # some of them
```

| Suite | Name for `run.sh` | What it covers |
|---|---|---|
| `test-switch.sh` | `switch` | The switch, the prompt, login and rename, with stand-in logins and the real `claude auth status`, and `~/.claude.json` and the login behind symbolic links, shared in a group |
| `test-refresh.sh` | `refresh` | The background refresh, with a stand-in claude |
| `test-keys.sh` | `keys` | Gateway keys and long-lived tokens: import, add, renew, remove, switches between keys and claude.ai accounts, how a key is told from another, `settings.json` as it can be found (empty, missing, a link, read-only, shared with a group), the warnings, with the real `claude auth status` |
| `test-usage.py` | `usage` | `usage.py`: readings from a stand-in usage endpoint, a stand-in gateway and the headers of a stand-in Anthropic API, Claude Code's own reading, the order of the accounts, refusals, open sessions, and the running sessions after a switch: Remote Control, `/after-switch` by its key or handed to a stand-in waiter, Yep Anywhere's sessions known by their waiter alone, the sessions with work to carry on after a switch to a token or a key and once their account has room again, the menu of a usage limit left in a stand-in tmux pane that draws it as 2.1.357 does, and `/model` that keeps each session's model through a switch, under the account's name for it at its version, never the model new sessions start on, and what a dry run would do to each, in stand-in tmux panes that take `/model` as 2.1.345 does, the first account with room whatever it serves, and what Claude Code asked Anthropic for, from the transcripts |
| `test-wake.sh` | `wake` | `wake.sh`, the waiter, with stand-in Claude Code processes: one waits for each, the words of `/after-switch` on stderr and exit 2 once they come, nothing else wakes it, its files go with it, Claude Desktop left out, and `usage.py remote restore` handing `/after-switch` to it |
| `test-auto.sh` | `auto` | Automatic switching: `LEFT` in `list` and the prompt, `auto on`, `off`, `order` and `5-hour`, an order of your own with `claude-switch order`, the watch, the hook Claude Code runs, a request under way at the switch and those of a session's subagents included, also with a stand-in for the date of Ubuntu 26.04, the sessions that carry on, the wait at a limit in `settings.json`, Desktop restarted without a question, one a switch left behind brought along by the watch, and the login in use renewed before a read, with a stand-in claude that renews as 2.1.358 does |
| `test-protocol.py` | `protocol` | The protocol other programs drive claude-switch with: every answer of a command with `--json` against `docs/protocol.schema.json`, its exit status and its code, `add` and its refusals, the groups `own` and `proxy` and the entries of `settings.json` each owns both ways of a mode switch and back, ids, a store another run holds, a store of an earlier version, the sign-in `login start` leads, with a stand-in `claude auth login` on a pseudo-terminal, and the models: `set`, a key's default model and rows of `/model` in `settings.json`, the person's own kept aside, and rotation by room, a move writing the default of the account it goes to, `waiting` when no account has room, in a home without a model of the person's too, and what `--dry-run` answers, with nothing changed, and the person's own model and rows a program gives with `own` |
| `test-model-sets.py` | `model-sets` | The cases of model sets dev-ai shares, `tests/fixtures/model_sets/cases.json`, a copy of dev-ai's, which its decision function answers: each case of claude-switch's on a scratch `HOME` of its own, its list as an order of your own, its event through claude-switch's own command, the timer's watch, the hook, `use`, `auto`, `order`, `set` or `group use`, and the account in use, rotation, the model of `settings.json`, `waiting` and the order compared with the case. A list of gateway keys alone runs in both groups. `CLAUDE_SWITCH_CASES=claude-0001,claude-0007` runs some cases alone, `CLAUDE_SWITCH_KEEP_HOMES=1` keeps the `HOME` of each case that fails, and a third argument runs another copy of the cases |
| `test-prompt.sh` | `prompt` | The list `claude-switch` opens in a terminal, driven by its keys through `script`: choosing, switching, moving the accounts and keeping their order, the checkboxes, `a`, `r` and `d`, Esc, Ctrl+D and Ctrl+C, how it draws over itself, in a narrow terminal and with `TERM=dumb` |
| `test-chrome-host.py` | `chrome-host` | The Chrome host, with a stand-in extension, a stand-in claude.ai and a cookie jar |
| `test-switch-chrome.py` | `switch-chrome` | claude-switch driving the Chrome host, end to end |
| `test-worker.mjs` | `worker` | The worker of the extension, with a stand-in `chrome` API |
| `test-desktop.py` | `desktop` | `desktop.py`, with a Desktop folder, a cookie database and stand-in Desktop processes, and the Code sessions that go over to the next account |
| `test-switch-desktop.sh` | `switch-desktop` | claude-switch driving `desktop.py` |
| `test-completion.sh` | `completion` | The bash completion, called directly and through readline in a real interactive bash |
| `test-install.sh` | `install` | `install.sh`, with a stand-in `systemctl`, one that fails as where no systemd runs, a stand-in `apt-get` and `sudo` for the packages it installs where they're missing, the service of root under a scratch root, and `--remove`, which leaves the accounts and what is the user's |
| `test-remote-keys.py` | `remote-keys` | `remote-keys.py`, the service of root, with stand-in sessions on pseudo-terminals of their own: who may ask, which session and terminal it presses in, the keys themselves, Claude Code's question about the account answered on what a stand-in of it draws, as 2.1.339 draws it, the menu of a usage limit left on what a stand-in of it draws, as 2.1.357 draws it, and `/model` typed at the prompt of a stand-in that draws it as 2.1.345 does |

## Running them in a container

The suites never touch your accounts, but they run your claude binary and a lot of shell. To keep all of
it off your machine, run them in a throwaway container. The second group of the user lets
`test-keys.sh` check that `settings.json` keeps its group:

```bash
docker build -t claude-switch-tests - <<'EOF'
FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends bash jq python3 python3-jsonschema nodejs util-linux procps \
    bash-completion strace git \
 && rm -rf /var/lib/apt/lists/*
RUN groupadd shared && useradd -m -G shared tester
USER tester
EOF

docker run --rm --network none \
    -v "$PWD:/work:ro" \
    -v "$(readlink -f ~/.local/bin/claude):/usr/local/bin/claude:ro" \
    claude-switch-tests \
    bash -c 'mkdir -p ~/.local/bin && ln -s /usr/local/bin/claude ~/.local/bin/claude && /work/tests/run.sh'
```

Ubuntu 22.04 and 26.04 and Debian 12 and 13 work the same way, with their image in `FROM`, except for the suite of
the extension on 22.04, whose `node` is too old there.

As another user than root, `test-remote-keys.py` runs every check of the service up to the press, which
the kernel refuses. As root with `CAP_SYS_ADMIN` the keys reach the stand-in sessions, and the checks that
need a second user run too. With `CAP_SYS_PTRACE` as well, `strace` reads what the stand-in of the question
draws, and the service answers it:

```bash
docker run --rm --network none --user root --cap-add SYS_ADMIN --cap-add SYS_PTRACE \
    --security-opt apparmor=unconfined -v "$PWD:/work:ro" claude-switch-tests \
    python3 -I /work/tests/test-remote-keys.py /work/share/remote-keys.py
```

`--security-opt apparmor=unconfined` lets the suite mount a devpts of its own, as a container has, for the
checks that a process on a terminal of the same number there doesn't hold the keys back, and that the keys
of a session there don't go to the terminal of that number here. Without it those checks are skipped, and so
are the mutants they kill.

## Mutants

`tests/mutants.py` breaks one guard at a time, in a copy, and runs the suite that must catch it. Every
mutant undoes something a review or a real incident asked for, so a mutant that stays green is a guard no
test holds. Every one of them must end `killed`.

```bash
tests/mutants.py               # all of them, one at a time
tests/mutants.py desktop       # the mutants of one file: switch, host, install, desktop, worker, completion, usage
                               # or remote-keys
tests/mutants.py key-twin-kept # one mutant, by name
```

Run them one at a time. The suite of the Chrome host depends on timing, and a run under load that fails
for that reason counts a mutant as killed when it is not. `-j` runs several at once, which is fine for
the mutants of `switch`. The mutants of `remote-keys` are all killed only as root with `CAP_SYS_ADMIN` and
`CAP_SYS_PTRACE`, in the container above, with `--security-opt apparmor=unconfined`, and
`bash -c 'cd /work && python3 -I tests/mutants.py remote-keys'`.

A new guard comes with its mutant, and with the test that kills it.

## Windows

`windows/tests/run.sh` runs the suites above against the Windows port, on Linux. On Windows,
`windows\tests\run.ps1` runs those of `windows/tests`, several at once: what only Windows does, as Desktop's folders
and processes, its Local Storage read and written as LevelDB does, the named pipes of the Chrome host and of the
waiter, the list `claude-switch` opens driven by its keys in a console with no window, `install.ps1` and its
`-Remove`, and the checks of the bash suites, which can't run there, with a stand-in claude and a stand-in usage
endpoint. `test-model-sets.py` runs there as it is. They use scratch profiles, stand-in processes, consoles with no
window and pipes of their own, and never touch the real Desktop or the real scheduled tasks.
`windows\tests\mutants.py` breaks the guards of the port one at a time.
[windows/README.md](../windows/README.md#tests) has the details.

```powershell
powershell -ExecutionPolicy Bypass -File windows\tests\run.ps1
py -3 -I windows\tests\mutants.py
```

## Checked on the real thing

A suite can't show what Claude Code, claude.ai and Desktop do on their side, so these were checked on the
real services and apps:

- Claude Code 2.1.314: `claude auth status` refreshes an expired login without a model request, a refused
  refresh empties both tokens, and `/logout` revokes the refresh token.
- Claude Code 2.1.326, against a stand-in gateway: a running session follows a switch between gateway keys
  and from a key to a claude.ai account once the entries are `""`, and a new session then uses the login.
- Claude Code 2.1.329, in a container without network against a stand-in API: a `StopFailure` hook with
  `asyncRewake` that exits 2 wakes the session a usage limit or an empty credit stopped, and when the hook
  replaced `~/.claude/.credentials.json` first, the woken request carries the new login. With
  `claude-switch auto on`, run before the session started or while it was open, a session that met the weekly
  limit of its account carried on by itself on the next account.
- Claude Code 2.1.333, in a container without network against a stand-in gateway and a stand-in API: a
  running session that a switch moves from a gateway to an `ANTHROPIC_API_KEY` it never approved answers
  `Not logged in · Please run /login`, and `ANTHROPIC_API_KEY not used here · turn on "Use custom API key" in
  /config`, and a new session asks whether to use the key. With the last 20 characters of the key in
  `customApiKeyResponses.approved` of `~/.claude.json`, written by claude-switch while the session runs, its
  next request goes out with the key, and the alias `opus` moves from the gateway's `vertex_ai/claude-opus-5-5`
  to `claude-opus-5-5`. The session didn't write over the approval.
- Claude Code 2.1.333: `claude --resume` and `claude --continue` send the model of the conversation, here the
  gateway's `vertex_ai/claude-opus-5-5` after a switch to the API, which answers 404. A variable taken out of
  `settings.json` stays set in a running session, one set to `""` doesn't.
- Claude Code 2.1.345, in a container without network against a stand-in API: a running session started on
  the `model` `vertex_ai/claude-opus-5-5[1m]` of `settings.json` goes on asking for `vertex_ai/claude-opus-5-5`
  once that `model` is `opus[1m]` and the gateway's names are `""`. One started on `opus` moves to
  `claude-opus-5-5`.
- Claude Code 2.1.345, the same way: its transcript writes an `api-request` with `querySource`
  `repl_main_thread` and the model of the request before each request of the conversation, a failed one too,
  whose `There's an issue with the selected model` leaves the hint `Once fixed, resend your message` at the
  prompt, the cursor at its start. `/model opus` typed there, then Enter, first opened `Switch model?`, with
  `1. Yes, switch to Opus 5.5` chosen above `2. No, go back`, while the conversation was cached for the model it
  left, and Enter there said `Set model to Opus 5.5 and saved as your default for new sessions`, wrote `opus` as
  the `model` of `settings.json`, kept its `env` as it was, and wrote the command and what it said in the
  transcript. The next request asked for `claude-opus-5-5`. `/model default` took the `model` out of
  `settings.json`. `usage.py remote restore` moved such a session in a tmux pane, put back `opus[1m]`, sent
  `/after-switch`, left one on `opus` alone, and took back what it typed in front of text at another prompt.
  The claude-switch-remote service did the same outside tmux, the next request on `claude-opus-5-5`, and over
  text at the prompt took back what it typed and sent nothing. Each move along the prompt draws from the column
  it changes, the row below the one marked in the dialog from past the column of its mark.
- Claude Code 2.1.333: `claude auth status` says `api_key` for an `ANTHROPIC_API_KEY` approved, declined or never
  asked about, so the suites read the approval in `~/.claude.json` itself.
- Claude Code 2.1.329 keeps its last reading of the usage of the account it's on in
  `cachedUsageUtilization` of `~/.claude.json`, and lists its running sessions in `~/.claude/sessions`.
- Claude Code 2.1.327 and 2.1.330: `ctrl+x ctrl+q` bound to `command:remote-control` in the `Chat` context
  of `~/.claude/keybindings.json` turns Remote Control on and leaves the text at the prompt as it was, in
  a session that started before the file existed too. Put in its terminal with `TIOCSTI` by root, on Linux
  7.0 with `dev.tty.legacy_tiocsti` at 0, the two keys do the same. The claude-switch-remote service,
  installed under systemd 255 on Ubuntu 24.04 with its sandbox, brought Remote Control back that way in a
  session that ran outside tmux for Claude Code, and refused a shell and PID 1.
- Claude Code 2.1.332: after a switch to another claude.ai account, a session keeps Remote Control on with
  its error for 10 seconds after it dropped it, while its record in `~/.claude/sessions` already has no
  `bridgeSessionId`. In those seconds `/remote-control`, by its key too, opens the dialog `Remote Control
  isn't connected.` instead, and the session waits on it, with `status` at `waiting` and `waitingFor` at
  `dialog open` in its record. Esc closes it as its `Continue` does. The key then turned Remote Control on,
  in a session whose dialog had stayed open for 26 minutes. 2.1.334 keeps the 10 seconds and the dialog.
- Claude Code 2.1.337: `Ctrl+X Ctrl+Q` pressed in a session busy with a turn for 17 minutes turned Remote
  Control on within a second, and the turn went on, its record still at `busy`: `/remote-control` is a
  command Claude Code runs at once, mid-turn too. A session that waits on a permission prompt records
  `waiting`, with `waitingFor` at `permission prompt`. After a switch to another claude.ai account, two
  sessions started with `--name myhost-project` came back in Remote Control by that key as
  `myhost-project-expressive-pnueli`, the prefix of their sessions and two random words, and as
  `Commit and push changes`, words of the next message. A `PATCH` of `/v1/sessions/ID` with the title, the
  login of the account, its organization and `anthropic-beta: ccr-byoc-2025-07-29` answered 200, and a
  `GET` of the same session then gave `myhost-project` for both. At the next switch, a session in tmux got
  `/remote-control myhost-project` typed and came back under that name, and one outside tmux got the key
  from the claude-switch-remote service, then the rename, and kept its name past its next message.
- Claude Code 2.1.348: `/remote-control NAME` typed at an empty prompt turned Remote Control on and sent `NAME`
  to Claude, which started a turn, and the app named the session after that message, as the changelog of 2.1.347
  says. The key sends nothing. Three sessions that came over from another account came back by it as `Chat on`
  and the prefix of their sessions, and the `PATCH` gave each its own name. With 2.1.353, a session whose
  conversation another sign-in owns kept that name through its next two messages.
- Claude Code 2.1.348 and 2.1.349: seven sessions kept Remote Control after a switch to a long-lived token, and
  lost it 3 and a half to 9 and a half hours later, with `Claude.ai login expired`. Once the machine was on a
  claude.ai account again, the key turned it on within 2 seconds. With 2.1.353, in a dev container, sessions that
  had it at the switch to the token, where it was turned off by hand, got it back 17 seconds after the switch to
  the claude.ai account, under their names, then `/after-switch`, one cleared with `/clear` meanwhile too. One
  that still had it on kept it, and one that never had it got `/after-switch` alone. A minute and a half on a
  gateway key left it on.
- Claude Code 2.1.351, in a dev container where Remote Control came on by `remoteControlAtStartup` and nobody had run
  `/remote-control`: the key opened the one-time confirmation, `Enable Remote Control` or `Never mind`, at each press,
  with `waiting` and `dialog open` in the session's record. `remoteDialogSeen` written in `~/.claude.json` then did
  for a session that ran since before: the key turned Remote Control on there, 3 seconds later, without the dialog.
- Claude Code 2.1.346 to 2.1.353, in the same container and in a fresh one of its image: with `~/.claude/sessions`
  owned by another user, open to its group, a session kept no record there, `register failed: EPERM: operation not
  permitted, chmod`. It kept one once the folder was its user's.
- Claude Code 2.1.339: after a switch to another claude.ai account, a session that started on the account the
  machine left stopped its next message, `/after-switch` or a background update, with `This session belongs to
  another account` (`Exit Claude Code` chosen, Esc exits), turned its Remote Control off, and waited, `status`
  at `waiting` and `waitingFor` at `dialog open` in its record. Its list wraps on `Ctrl+N` from the last row to
  `Exit`. With `approvedAccountMoves` for both moves between the two accounts written in `~/.claude.json`, at
  the next switch the seven sessions all got Remote Control back and none asked, among them one that started on
  the account the machine moved away from, busy with a turn whose requests kept going out. Claude Code checks
  the owner before each request, so without the approval that turn would have stopped.
- Claude Code 2.1.341, in a dev container with its own login, and the 2.1.337 Yep Anywhere 0.14.1 runs through
  the Agent SDK: a hook of `SessionStart` and `Stop` with `asyncRewake` and a timeout of 86400 that waited on a
  file and then exited 2 woke an idle session within a second, in tmux, outside tmux on a pseudo-terminal of
  `script` with `TERM=dumb`, and in Yep Anywhere, whose session showed the reply. A session busy writing a reply
  got it right after its turn, as a turn of its own. The waiters still waited after 649 seconds, past the default
  timeout of 600, and woke their sessions then. The end of each woken turn started the next waiter. `/exit`
  ended the waiter of its session with a signal. `/clear` started a second `SessionStart` in the same process,
  with another session id, and the two waiters woke it twice: one waits for each process now. A hook added to
  the settings of a running session ran at its next prompt. Claude reads the words as `Stop hook blocking error
  from command "Stop": ...` and the session shows `Stop hook feedback`. With such a waiter at `SessionStart`,
  `claude -p` never answered, and a single prompt of the Agent SDK ended 30 seconds after its answer, when Claude
  Code ended the hook. Hooks see `CLAUDE_CODE_SESSION_ATTENDED` at 1 in a terminal session and at 0 in both, and
  in Yep Anywhere's sessions, whose Claude Code runs with `--input-format stream-json` and
  `--include-partial-messages`, which a single prompt of the Agent SDK leaves out by default. Yep Anywhere stopped
  an idle session's process after an hour, its waiter with it. Then with `wake.sh` itself, `claude -p` answered in
  2 seconds and a single prompt of the SDK ended at once, and `usage.py remote save` and `remote restore` handed
  `/after-switch` to the waiters of three sessions whose last request an API error stopped, one in tmux, one
  outside tmux and one of Yep Anywhere, which each took a turn with its words, and left a fourth alone, whose turn
  ended on a reply. Claude Code kept no record in `~/.claude/sessions` of any of them in that container.
- `install.sh`, in fresh containers of Ubuntu 22.04, 24.04 and 26.04 and Debian 12 and 13 whose lists of packages
  were emptied, as a user with sudo: `apt-get update`, then `jq`, `python3`, `ca-certificates`, `libnotify-bin` and
  `bash-completion` installed, claude-switch after them, and `--check` clean. `sudo ./install.sh --root` installed
  `strace` as root, and where no systemd ran it said how WSL turns it on. Python's HTTPS requests then verified the
  certificate of the Anthropic API on 22.04.
- Claude Code 2.1.339, outside tmux: each move along the list of its question about the account writes two rows,
  the one it left and the one it marks with `❯`, each in full in the colours of the theme, after `\x1b[H` and moves
  of the cursor, and Enter on `Continue, and don't ask again for ...` opens the confirmation on `Go Back`. `strace`,
  run as root, read that from the writes of two sessions, and `Ctrl+N`, Enter, `Ctrl+P` and Enter put in their
  terminals with `TIOCSTI`, one at a time on what the one before drew, answered the question in both. Under
  systemd 255 with its sandbox, `CAP_SYS_PTRACE` and `ptrace` added, the claude-switch-remote service answered
  the stand-in of its suite, which draws the question the same way, and refused another dialog and a move from
  an account not kept.
- Claude Code 2.1.340, offline in a container, with a long-lived token as the login of `.credentials.json`, no
  refresh token, a year ahead, `user:inference`, and no account in `.claude.json`: `claude auth status` says
  `loggedIn` and `claude.ai`. Another token in `CLAUDE_CODE_OAUTH_TOKEN` of `settings.json` goes before it,
  `oauth_token`, and `""` there leaves the login in use. `test-keys.sh` checks the first with the real `claude`.
- Claude Code 2.1.357 in a terminal, offline in a container against a stand-in API, on a long-lived token whose week
  ran out. With the reset 3 hours away it waited for it itself, on a token too, and wrote `Usage limit reached · set to
  continue automatically at 3:43pm` in the conversation, a `system` entry. Esc at the empty prompt ended that wait, with
  `Automatic continue cancelled · /rate-limit-options to wait again` there. A session the hook of claude-switch woke
  meanwhile worked on, showed the wait until the reset, and 76 seconds after it Claude Code asked Claude once more to go
  on. With the reset 3 days away it opened its menu, `What do you want to do?`, within 50 ms of the error, `waiting` and
  `dialog open` in the record of the session, and the words of the hook waited behind it until it closed: Enter on `Stop
  and wait for limit to reset`, the row it opens on, or Esc, and the turn began within a second. `Ctrl+N` and `Ctrl+P`
  move along its rows, around from the last to the first, and write the two rows they change. Enter on `Upgrade your
  plan` began a new sign-in. claude-switch had the session at work on the other token 4 seconds after the error in tmux,
  and 5 seconds after it through the service of root outside tmux, under `script`. Where neither was there the
  notification named the session.
- The same Claude Code, woken by a hook while its account was at its limit: it asked what the account had left with a
  request of its own first, and held the turn, the words of the hook in the conversation and no error after them. The
  Claude Code of Yep Anywhere sent the request and got the error. Both write an `api-request` entry in the transcript as
  a request goes out, before its answer.
- Claude Code 2.1.358, in a container without network against stand-ins for the Anthropic API and a gateway, in tmux
  and outside it with the service of root: a session at work carried on by itself after a weekly and a 5-hour limit, an
  empty credit, an account on hold, a sign-in that ended, with three sessions at one limit, once the only account had
  room again, and on the way to a long-lived token or a gateway key and back. A draft at the prompt stayed.
- The same Claude Code, at work with several requests a second: after a new key was written to `settings.json` the
  requests went out on the old one for 0.87 to 1.09 seconds more, and on the new one from 1.02 to 1.31 seconds on,
  64 of 64 times, with half a processor too. A new login in `.credentials.json` went out with the next request, 10
  of 10 times. Woken 0.3 seconds after a switch off a spent key, a session asked that key again. Woken after 2
  seconds it asked the next account, in a terminal and in Yep Anywhere 0.15.1.
- The same Claude Code, woken by a hook at a usage limit: it asked the API for the quota with a request of its own, then
  started the turn. After the next limit of the same session, 5 minutes later, it asked nothing and started no turn, on
  another account too, and the words of the hook stayed in the conversation. With 10 minutes of work between the two
  limits it asked again. The key of `/after-switch` started the turn, and so did a message typed there.
- The same Claude Code, once the API refused to renew the sign-in in use: it emptied both tokens in `.credentials.json`,
  kept the account in `.claude.json`, and ran the `StopFailure` hook with `authentication_failed` after that.
- The same Claude Code with `-p`: it ended less than a second after a limit and killed its `StopFailure` hook, each time
  of 8, and in 2 of 4 runs given one message with `--input-format stream-json`. A hook that `setsid -f` started in a
  session of its own went on, each time of 8.
- The same Claude Code on its own default model asked for Opus with a login that names the plan Pro, Team, Enterprise or
  Max, and for Sonnet with one that names none, as the login of a long-lived token did.
- The same Claude Code, started in a `~/.claude` with no `skills` folder: `Ctrl+X Ctrl+R` answered `Unknown command:
  /after-switch` once a switch had written the skill.
- Claude Code 2.1.355 and 2.1.358, in a container without network against a stand-in sign-in server, on a profile in
  use: `claude auth status` left a login that ran out as it was, and `claude plugin list` renewed one with less than 5
  minutes left in 0.1 seconds, with no request to a model, and changed nothing else in the profile. It waited 8 seconds
  for a slow server, `mcp list` and `doctor` 2, a session 30, and a login whose answer came later was lost, as with a
  Ctrl+C before the answer. In a session of its own claude went on after the Ctrl+C. Five at once sent one request for
  a login, and a session open since before took the new one at its next message. With `.credentials.json` bound
  read-only the login was used up all the same.
- Claude Code 2.1.357 with a pipe as its input: it read its keys from `/dev/tty`, and the terminal stayed its output
  and its error. After a limit it went on by itself, in tmux and through the service of root outside it.
- Yep Anywhere 0.15.1 with its Claude Code 2.1.346, offline against the same stand-in API, which has it wait a limit out
  with `CLAUDE_CODE_RETRY_WATCHDOG`: with `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS` at 60000 in the `env` of
  `settings.json`, written by `claude-switch auto on` before the session started or while it worked, the request failed at
  once, and the session carried on with the other long-lived token within 4 seconds. Without it the request waited for the
  reset, hours away, on the token the machine had left. With three subagents at work too, one wake did for their failures
  and the session's own.
- A file bound on its own, as a sandbox binds `.credentials.json` at a session's start, keeps the file it was bound
  to: once a new file is renamed over the path, as a switch and Claude Code's own renewal do, the path shows the new
  login and the bind the old one, and `/proc/self/mountinfo` names it `//deleted` (Ubuntu 24.04, as root in a
  container).
- Claude Code 2.1.339, with a long-lived token of `claude setup-token` in a configuration folder of its own: an
  interactive session started on `CLAUDE_CODE_OAUTH_TOKEN` in the `env` of its `settings.json` answered, said
  `Not logged in` at its next message once the entry was emptied to `""`, and answered again once the token was
  back, without a restart. `claude auth status` says `oauth_token` for the token, before a claude.ai login, and
  `claude.ai` once it's emptied. With the token, `/api/oauth/usage` and `/api/oauth/profile` answer 403,
  `claude remote-control` can't start, and a `POST /v1/messages` with `max_tokens` 0, Claude Code's system prompt
  and `anthropic-beta: oauth-2025-04-20` answers 200 with no output and the `anthropic-ratelimit-unified-*`
  headers: the 5-hour and the 7-day windows, each with its utilization, a fraction, its reset in seconds and its
  status. A model that doesn't exist answers 404 without them.
- Claude Code 2.1.327 and 2.1.330: `ctrl+x ctrl+r` bound to `command:<name>` runs a skill of
  `~/.claude/skills` with `disable-model-invocation: true`, written after the session started, as a prompt
  typed at the prompt, and leaves the text at the prompt as it was. The record of the session in
  `~/.claude/sessions` shows the turn in `status` and `statusUpdatedAt` within a second.
- claude.ai: a made-up session gets a 403 JSON answer with `account_session_invalid` from `/api/account`,
  saved sessions swap without a sign-in, and a page that sends half a swapped session gets it revoked.
- claude.ai: the first Remote Control session of an account in Chrome or Desktop asks for a fresh sign-in,
  then sets `__Host-ant_trusted_device` and a device key in its IndexedDB, kept per account.
- Claude Desktop 4.4212.0: TERM closes it cleanly in under a second, and it removes its `SingletonLock`.
