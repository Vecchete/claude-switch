# Security policy

claude-switch moves logins. It keeps the Claude Code login of every account, gateway and API keys, the
claude.ai session cookies of Chrome and the sign-in of Claude Desktop. A flaw in it can expose an
account, so please report one privately.

## Reporting a vulnerability

Use the private vulnerability reporting of GitHub: the Report a vulnerability button on the security
advisories page of the repository, or straight
<https://github.com/Vecchete/claude-switch/security/advisories/new>. Please don't open a public issue for
it.

Say what an attacker can do, how to reproduce it, and what you tested it on: the commit of claude-switch
and the output of `claude --version`. Never send a real token, cookie or key. A made-up one shows the
problem as well.

claude-switch is maintained in spare time, so answers come on a best effort basis. A confirmed problem is
fixed on `main`, and published as an advisory once the fix is out.

## Supported versions

Only the latest commit of `main` gets fixes. There are no releases yet.

## How claude-switch handles secrets

- Every login it saves is in `~/.claude-accounts`, a folder of mode 700 with files of mode 600. The
  Claude Code files it writes keep their own modes.
- It never prints a token, and never puts one on a command line, where the shell history and the process
  list would keep it. A gateway token is asked on the terminal, where it shows as you type or paste it, or
  read from the standard input, and tokens are compared inside jq.
- `claude` signs in and refreshes the logins. claude-switch itself asks for what an account has left,
  and gives a session of Remote Control back the name of its Claude Code session after a switch: the
  access token of a claude.ai account goes to `https://api.anthropic.com/api/oauth/usage` and
  `https://api.anthropic.com/v1/sessions/ID` only, never to `ANTHROPIC_BASE_URL`, a long-lived token to
  `https://api.anthropic.com/v1/messages` only, in a request that asks for no output, and a gateway key to the
  `/key/info` of its own gateway. The Chrome host sends the claude.ai cookies of the browser to
  `https://claude.ai/api/account` only, to learn which account a session belongs to.
- With automatic switching on, `~/.claude/settings.json` holds a hook that runs `claude-switch hook` when
  a Claude Code turn ends on an API error. What the hook prints goes to Claude, so it prints one sentence
  that names accounts and never a token, and says the rest in `~/.claude-accounts/.auto.log`.
- It also holds two hooks that run `~/.local/share/claude-switch/wake.sh`, the waiter, in the background at
  the start of each Claude Code session and at the end of each turn. It reads nothing but the session id,
  the folder and the transcript's path Claude Code gives it, and keeps them in `~/.claude-accounts/.wake`,
  only yours, beside a FIFO only you can write to. It sends nothing anywhere. It prints only the words
  claude-switch writes in that FIFO after a switch, those of `/after-switch`, and only after `tell`, then
  exits 2, which wakes the session. Anything else, and the end of its session, ends it with exit 0.
- After a switch to another claude.ai account, it brings Remote Control back in each session that had it,
  or had it before a stay on a long-lived token, at its prompt or busy with a turn, never while a dialog
  waits there, 3 times at most. It presses `Ctrl+X Ctrl+Q`, which it binds to `/remote-control` in
  `~/.claude/keybindings.json`, and nothing else in a busy session. At the empty prompt of a session that
  waits there it types `/remote-control` instead, when that key can't be bound or didn't take. Where nobody
  accepted the one-time confirmation of Remote Control yet, as it came on with the setting for all sessions, the
  switch accepts it in `~/.claude.json`, only when a session had Remote Control on. Once Remote
  Control is back, it renames its session on claude.ai to the name you gave the session, through the endpoint
  Claude Code renames a session with. Then it gives every running session
  `/after-switch`, once and 3 times at most, never one that started a turn meanwhile: through the waiter of
  the session, or by pressing `Ctrl+X Ctrl+R` the same way where none waits. That key runs `/after-switch`, a
  skill it writes in `~/.claude/skills/after-switch/SKILL.md` when it isn't there, and one Claude never runs on
  its own. In tmux it presses it only at the prompt of the session's own pane, out of copy mode. After a switch to a
  long-lived token or a key only a session with work to carry on gets it, one an error of its account stopped for
  instance, and also with no switch, once that account has room again, 3 times in 6 hours at most.
- In a session that goes on so, it leaves the menu Claude Code opens in a terminal at a usage limit, with Enter on
  `Stop and wait for limit to reset`, only while that row is the one chosen, below the title of the menu, in the
  session's own pane, out of copy mode. Another row of that menu signs in again for a higher plan.
- With automatic switching on, the `env` of `~/.claude/settings.json` holds
  `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS`, so that no request waits hours for the reset of a limit on the
  account it went out on. A value of yours stays.
- After a switch that leaves a gateway for a claude.ai account or a long-lived token, it moves each running
  session on a model only the gateway serves to the claude.ai model of its family: at its prompt, with nothing
  typed there, it types `/model` and `opus`, `fable`, `sonnet`, `haiku` or `default`, letters alone, then Enter,
  and Enter again only in the dialog that asks whether to switch while the conversation is cached, with its
  `Yes, switch to ...` chosen. Where the prompt held text it takes back what it typed with Backspace and sends
  nothing. `/model` also saves the model for new sessions, so it puts back the `model` of `settings.json` the
  switch gave it, behind its link, with its mode, owner and group, unless another program changed it since.
- Outside tmux, the optional claude-switch-remote service presses those keys. It runs as root, since only
  root can put a key in a terminal that isn't one's own, and anyone on the machine can ask it. It presses
  `Ctrl+X` then `Ctrl+Q`, or `Ctrl+X` then `Ctrl+R`, or answers Claude Code's question about the account, or leaves
  the menu of a usage limit, with `Ctrl+N`, `Ctrl+P` and Enter, or types `/model`, a space and one of `opus`, `fable`,
  `sonnet`, `haiku` and `default`, Enter and Backspace as below, and nothing else, only when all of these hold:
  - the session runs as the user who asks, read from the socket, is called `claude`, and started when
    the request says, so a pid used again is never taken for it,
  - its controlling terminal is a pseudo-terminal of that user, where it is the foreground, in raw mode. The
    service opens the terminal the session holds, not one by its number, since a container has pseudo-terminals
    of its own under the same numbers,
  - every process on that terminal runs as that user, so no program of another user, a root shell the
    session runs under for one, ever reads the keys. A process on a terminal of the same number in a
    container, which has pseudo-terminals of its own, is on another terminal, of another session,
  - it didn't do the same in that session in the last 20 seconds.

  For the question, `strace`, run by the service as root, reads what the session draws on its terminal, and
  each key goes on what the key before drew: Enter only on `Continue, and don't ask again for ...` once that
  row names two of the accounts claude-switch keeps, then on `Continue` beside `Go Back`, and only once the
  screen stayed as it was read. In another dialog it takes its one key back with `Ctrl+P`. It never presses
  Esc, and what it reads goes nowhere but into the choice of the next key.

  For the menu of a usage limit it reads the same way. `Ctrl+N` must draw `Stop and wait for limit to reset` as the row
  it left, `Ctrl+P` must mark it again, and Enter goes on it only once the screen stayed as it was read. In another
  dialog, or on another row of the menu, `Ctrl+P` puts the choice back and nothing more goes.

  For `/model` it reads the same way. `/model` must show at the start of an empty prompt, with `/model` chosen
  in the list of commands Claude Code shows, and the alias right after it, or every letter it typed is taken
  back with Backspace and nothing is sent. Enter goes once the screen stayed as it was read, and a second
  Enter only on `Yes, switch to ...` in the dialog that asks whether to switch, beside `No, go back`.

  systemd runs it with no capability but `CAP_SYS_ADMIN`, `CAP_SYS_PTRACE` and `CAP_DAC_OVERRIDE`, no
  network, no home folders, a read-only system and pseudo-terminals as its only devices. Every press, every
  answer and every refusal goes to the journal.
- Another program drives claude-switch through [the protocol](docs/protocol.md), with the rights of the user who
  runs it, as that user would. A key comes on the standard input there too, and shows in an answer as its prefix,
  `…` and its last 4 characters. A sign-in it leads with `login start` runs `claude auth login` in a folder of its
  own beside the store, with no display and a browser that opens nothing. The code `login input` gives goes in a
  file of mode 600 in `~/.claude-accounts/.flows` until the sign-in takes it, and in no other file. The answer of a
  sign-in holds the link to open, never the code.
- The Chrome extension sees claude.ai only, and talks to the host through the native messaging of Chrome.
  claude-switch reaches the host through a Unix socket in `~/.claude-accounts`.
- The Claude Desktop sign-in is saved as Desktop encrypted it, and never decrypted.

## What it doesn't protect against

- Anyone who can read your files as you can read the saved logins, as they can read the
  `~/.claude/.credentials.json` of Claude Code itself.
- Deleting `~/.claude-accounts` doesn't revoke the logins it held. To end the login of an account on the
  server, switch to it and run `/logout` in Claude Code.
