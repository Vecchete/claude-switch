# Keeping the other accounts signed in

The access token of a Claude Code login lasts about 8 hours. The running sessions renew the login of the
account in use, and claude-switch does [before it reads with it](#the-account-in-use). An account that is
not active has no session to renew it. `claude-switch refresh` does it in the background, so a switch
never lands on an expired login.

## The timer

`install.sh` installs and enables a systemd user timer, `claude-switch-refresh.timer`. It runs
`claude-switch refresh` 2 and 15 minutes after boot, then every 4 hours, and catches up after a suspend
(`Persistent=true`). To see it and its last runs:

```bash
systemctl --user list-timers claude-switch-refresh.timer
journalctl --user -u claude-switch-refresh.service
```

`claude-switch refresh` can run by hand too. `--force` refreshes every account that is not active, also
the ones that are not due yet.

Where no systemd runs for the user, in a dev container for instance, `install.sh` installs everything else and
says the timers don't run. Run `claude-switch refresh` by hand then, before an account that is not active is
needed, or from a scheduler of your own. A long-lived token needs no refresh.

## How an account is refreshed

The refresh takes every saved claude.ai account that is not active and has less than 4.5 hours left on
its access token:

1. The login goes into a folder of its own, `~/.claude-accounts/.refresh.XXXXXX`, with an access token
   that expired a minute ago.
2. `claude auth status` runs on that folder through `CLAUDE_CONFIG_DIR`. It refreshes an expired login
   without a model request. When a later version stops doing that, the fallback is
   `claude -p --model haiku` with no tools, no MCP server and no session saved.
3. The rotated login goes back to the account file, but only while that file still holds the tokens the
   folder started from.

claude runs with every `CLAUDE*` and `ANTHROPIC*` variable removed, so nothing of a calling Claude Code
session or of an API key takes the place of the login. Offline, claude retries without end, so each call
gets 60 seconds. The service has `KillMode=mixed`: a stop at shutdown reaches the script only, the claude
it runs finishes, and the rotated login is kept. So does a Ctrl+C in a terminal, since claude has a session
of its own: `claude-switch refresh` ends once claude has.

The active account is never refreshed here, because its login belongs to the running sessions and the
stored copy is older than theirs. Gateway keys have no login to refresh, and Claude Desktop renews its
own sign-in while it runs, see [desktop.md](desktop.md).

## The account in use

A running session renews the login of the account in use when it sends a request. Where none sends one
for 8 hours, or where only Claude Desktop runs, which keeps a sign-in of its own, the access token runs
out, and what the account has left can't be read anymore. So claude-switch renews that login itself
before it reads: in `list`, in the list `claude-switch` opens and in `list --json --refresh`, and with
[automatic switching](auto.md) in `auto`, the watch and the hook.

`claude plugin list` renews it, on `~/.claude` itself, once the access token has less than 5 minutes left.
It does so as a session that starts does, under the locks Claude Code takes itself and with no request to
a model, so the sessions already open go on with the new login. The renewed login goes to its account too.
A Ctrl+C doesn't cut the renewal, which would lose the login: claude-switch ends once claude has. One limit
stays: `plugin list` waits 8 seconds for the sign-in server, where a session waits 30. A login whose answer
takes longer is lost, and its account needs a new sign-in.

When the login can't be renewed, offline for instance, claude-switch says so, and `LEFT` shows
[when it was last read](auto.md#what-list-shows). When the server refuses it, the account is
[signed out](#when-a-refresh-is-refused). A login file you can't write is left alone, as in a container
that binds the one of its host read-only: a login renewed there would be lost for the host too.

## The end of a sign-in

A refresh renews the access token, not the sign-in. A sign-in lasts about 28 days, and only a new
sign-in moves its end. claude-switch reminds you of it ahead of time:

- From 7 days before, `list`, the prompt and every switch print when it ends, with the command that
  renews it.
- From 3 days before, the refresh also shows a desktop notification, once a day.

```text
claude-switch: The sign-in of work ends on 09/12/2026, in 7 days. Sign in again before then: claude-switch login work
```

The days are days of the calendar, counted from noon to noon, so a change of the clock never shifts them.

## When a refresh is refused

When the server refuses a refresh, claude empties both tokens. The account is then marked signed out:
`list` says so, a switch to it is refused, and a desktop notification says to sign in again with the
`claude-switch login` of that account. A notification counts as shown only once `notify-send`
succeeded, so one lost at boot, before the desktop is up, comes again at the next run.

The sign-in of the account in use can end too, when you sign out of all devices for instance. A running session then
stops with `Login expired`, and Claude Code leaves both tokens empty in `~/.claude/.credentials.json`. claude-switch
sees that at its next run and marks the account signed out the same way. With [automatic switching](auto.md) on, that
run is the hook of the session: the machine moves to the next account and the session carries on there.
`claude-switch login NAME` puts the new sign-in in place at once when the machine is still on that account.

## Interrupted runs

A refresh killed after claude rotated the login leaves the new login in its folder, and the copy in the
store is already used up. Every command brings that login back first, a switch included, so a switch
never puts live a token that was already used.

A `claude-switch login` that was interrupted can leave its sign-in folder behind. After an hour, a
finished one is imported when it's newer than the stored login of its account, then removed. An
unfinished one is removed after a day.
