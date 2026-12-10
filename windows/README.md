# claude-switch on Windows

The Windows 11 port of claude-switch. It is experimental: it was tested on one Windows 11 machine, and a
few things were never run there for real yet, see [Status](#status) and
[Not verified yet](#not-verified-yet).

The port follows `bin/claude-switch`, `share/chrome-host.py`, `share/desktop.py` and `share/usage.py` as of
commit dc91b1e, [gateway keys](../docs/gateway-keys.md), [automatic switching](../docs/auto.md), an order of
your own, the 5-hour limit and the list of the accounts driven by the arrow keys included. It also has what the Linux
version gained up to commit b0706c8 about the [long-lived token](../docs/gateway-keys.md#a-long-lived-token) of
`claude setup-token`: `key add --token` and `t` in the list, a switch that makes the token the login, the token Claude
Code signs in with kept as one, every model name Claude Code reads as an entry of a key, your own values of those
entries put back once no key is in use, and `backup`, a token as the [backup](../docs/auto.md#a-long-lived-token-as-a-backup)
of a claude.ai account, by the id each account keeps. It speaks the [protocol](../docs/protocol.md) of the Linux version
as of b0706c8 too: `--json` on every command, the groups `own` and `proxy` with a key kept once in each, `add`, `renew`,
`use`, `group`, `add --last`, `watch --open` and the sign-in of `login start`, which runs on a pseudo console of
Windows. When the Linux version changes, the port changes with it: `windows/tests/run.sh` says on Linux whether it still behaves the
same, and `windows\tests\run.ps1` checks on Windows what only Windows does. The service `claude-switch-remote`
of Linux has no part on Windows, see [Where things are](#where-things-are).

A switch moves the same things as on Linux: the login of Claude Code, the claude.ai session in Chrome,
the sign-in of Claude Desktop, and with the last two the Remote Control registration of each account. A
gateway key goes in and out of the `env` of `%USERPROFILE%\.claude\settings.json`, as on Linux. After a
switch to another claude.ai account, the sessions that lost Remote Control get it back: Ctrl+X Ctrl+Q,
which claude-switch binds to `/remote-control`, is pressed in their console, where Linux presses it in
their tmux pane or through a service of root. Then Ctrl+X Ctrl+R, bound to `/after-switch`, asks each
running session for its last reply again, which the Claude app may miss. On Windows a switch also brings
along a Remote Control server started with `claude remote-control`, and the settings Claude Desktop keeps
per account, which go over to the next account.

## Status

| Part | Files | State |
|---|---|---|
| The command | `claude-switch.py`, `claude-switch.cmd` | Runs on Windows: the store, `list` and `rename`. No real switch yet |
| The list | `claude-switch.py` | Driven by its keys in consoles of their own with no window, Shift, Alt and Ctrl with the arrows included, also in a console a program left sending the sequences of a terminal: it redraws in place, hides the cursor while it waits, and gives the console its modes back. Not opened by hand in Windows Terminal or the console of Windows yet |
| Signing in | `claude-switch.py`, `signin.py` | `login` runs `claude auth login` on a pseudo console of its own, prints the link, and asks for the code the browser shows where it shows as it's pasted, then types it into Claude Code, whose own prompt hides it. In the list, `l` signs the account chosen in again, and Enter on one whose sign-in is over asks to. Passes with a stand-in Claude Code in a console of its own. Not run with a real sign-in yet |
| Gateway keys | `claude-switch.py` | `key import`, `add`, `renew` and `remove` and the switches to and from a key pass on scratch profiles, on Windows and on Linux. An Anthropic API key was kept for real from the prompt on the test machine. Not tried against a real gateway yet. Every model name Claude Code reads is an entry of a key, and your own values of those entries, kept in `.own-env` while a key is in use, come back once none is: both pass in `test-keys.py` |
| Long-lived tokens | `claude-switch.py`, `completion.ps1` | `key add NAME` keeps a token that starts with `sk-ant-oat`, or any with `--token`, as a key whose one entry is `CLAUDE_CODE_OAUTH_TOKEN`, asked with `input()` so it shows as it's typed or pasted, and `t` in the list asks for one. A switch to it writes it in `.credentials.json` as the login, with no refresh token, a year ahead and the scope `user:inference`, the claude.ai login saved to its account first, `oauthAccount` out of `.claude.json` and the gateway entries and `CLAUDE_CODE_OAUTH_TOKEN` of `settings.json` emptied. `key renew` of the token in use writes the login again, `key remove` and `delete` refuse it, the token Claude Code signs in with is kept as one, and a switch over a login no account keeps refuses. `backup TOKEN --of ACCOUNT` and `--none` write or remove `backup_of`, the id the account keeps, and a call that changes nothing says so. These pass on scratch profiles in `test-keys.py` and `test-switch.py`, the readings, the Remote Control wait, the limit and the backup in `test-auto.py` against a stand-in Anthropic API. No real long-lived token was kept or switched to on Windows yet |
| The protocol | `claude-switch.py`, `signin.py`, `install.ps1`, `completion.ps1` | Every command takes `--json` and answers one JSON object on one line of the standard output, its words on the standard error, exits 0, 1, 2 or 75 with the codes of [docs/protocol.md](../docs/protocol.md), and says `"changed": false` when it changed nothing. `protocol` gives the commit `install.ps1` recorded in `version` and lists every capability, since the port does each: `groups`, `copies`, `login`, `add`, `renew`, `usage`, `auto`, `five-hour`, `order`, `rename`, `refresh`, `last`, `watch-open`, `backup`. `login start` runs `signin.py` in a worker that outlives the call, with no console, which leads `claude auth login` on a pseudo console of its own with `BROWSER=true`, so no browser opens: `login state`, `input` and `cancel` follow it. `tests/test-protocol.py`, the contract, passes against the port on Linux but for one check of the bash version's own lock, and `windows/tests/test-protocol.py` runs the answers and the sign-in on Windows with a stand-in claude. Not driven by a real program, nor with a real sign-in, yet |
| Automatic switching | `claude-switch.py`, `usage.py`, the scheduled task `claude-switch-watch` | `auto on` and `off`, `auto order`, `order`, `auto 5-hour`, the LEFT column, the watch and the hook, the login in use renewed before they read, pass on a scratch profile against a stand-in usage endpoint and gateway. On the test machine `list` read both subscriptions, `auto on` wrote the hook and turned the task on, and the task ran from Task Scheduler with result 0. No real session has met a limit with it on Windows yet |
| claude.ai in Chrome | `chrome-host.py`, `chrome-host.cmd`, and the extension of `share/chrome-extension` as it is | The named pipe works end to end with a stand-in extension, a second host and the pending file. Not tried with the extension loaded in Chrome yet |
| Claude Desktop | `desktop.py`, `localstorage.py` | Finds the folder, the main process and the account of a running Desktop. Switch, quit and the carrying over pass on a scratch profile, and the carrying over ran both ways on a copy of real Desktop data. An automatic switch doesn't restart Desktop into an account whose kept sign-in wouldn't take (`desktop.py ready`), and a move to a better account waits while a Code session of Desktop is in the middle of a turn (`usage.py busy`, which named a real busy session). A quit asks Desktop first as Windows asks a program before an installer replaces it, through the Restart Manager, so Desktop quits as from its menu and marks the turns it cuts, which it continues at its next start: the Restart Manager's messages, with the reason Desktop reads as close-app, reached a stand-in's hidden window. The Code sessions of the account left active in the last day are copied to the next account's list, the later copy of a session winning, so the work goes on there. Neither tried on a real Desktop yet |
| Remote Control | `claude-switch.py`, `usage.py`, `chrome-host.py`, `desktop.py` | The registration cookie moves with Chrome and Desktop, as on Linux. A `claude remote-control` server is stopped when you answer yes. After a switch, Ctrl+X Ctrl+Q, bound to `/remote-control` in `keybindings.json`, is pressed in the console of each session that had Remote Control, a draft at its prompt or a turn under way included, 15 seconds after the drop, then Ctrl+X Ctrl+R, bound to `/after-switch`, in every running session: both pass with stand-in sessions in consoles of their own, Esc into the dialog a key opened too early, a session whose record says `shell` and one at a permission prompt included, and Claude Code 2.1.302 took an Enter written the same way in its own console. A session given a name keeps it: `/remote-control NAME` at an empty prompt, a rename on claude.ai through a stand-in endpoint otherwise. Neither key was pressed in a real Claude Code yet. While a session nothing can reach has Remote Control on, a Code session of Desktop for instance, automatic switching doesn't go to a better claude.ai account, unless the 5-hour limit counts. Never run after a real switch yet |
| Background refresh | The scheduled task `claude-switch-refresh`, registered by `install.ps1` | Ran from Task Scheduler with result 0, and wrote its log |
| Notifications | `notify.ps1` | The toast shows, and it's in the notification center |
| Tab completion | `completion.ps1` | Windows PowerShell 5.1 and PowerShell 7.6.9. `backup`, its tokens, `--of` and `--none`, the gateway keys alone after `--like`, `use` and `group` with `use`, `move` and the groups, in Windows PowerShell 5.1 only so far: `pwsh` wasn't in the PATH of the test machine on 2026-12-10 |
| Install | `install.ps1` | A second run found nothing to install, and `-Check` nothing that differs |

## Requirements

- Windows 11, Python 3 with `py.exe` and `pyw.exe` (`winget install Python.Python.3.12`), and Claude
  Code, with `%USERPROFILE%\.local\bin` in the `PATH`.
- Optional: Google Chrome for claude.ai, and Claude Desktop from the Microsoft Store.

## Install

1. From a checkout of the repository, in a terminal of your own and without administrator rights:

   ```powershell
   powershell -ExecutionPolicy Bypass -File windows\install.ps1
   ```

   Don't run it from a Claude Desktop session. Those run in the MSIX container of the app, where the
   registry key of the Chrome host lands in a copy that Chrome never reads. Run it again after a
   `git pull`. `-Check` says what differs and changes nothing.

2. For claude.ai in Chrome, load the extension once: open `chrome://extensions`, turn on Developer mode,
   click Load unpacked and pick `%USERPROFILE%\.local\share\claude-switch\chrome-extension`.

3. Run `claude-switch login` once for each account, then `claude-switch NAME`. A gateway key is kept with
   `claude-switch key import NAME` or `claude-switch key add NAME`, see
   [Gateway keys](../docs/gateway-keys.md). `claude-switch` alone opens the list of the accounts, as on
   Linux (see [The list](../README.md#the-list)): Up and Down choose, Enter switches, Shift+Up and Shift+Down
   move the account chosen in the order automatic switching takes them, and so do Alt or Ctrl with the arrows
   and `+` and `-`. In it `a` asks for the kind of account first: `s` signs in a subscription, `k` keeps
   an API key or a gateway key, and `t` a long-lived token of `claude setup-token`. For a key it asks for a name,
   the URL of the gateway (Enter for the Anthropic API) and then the key, which shows as you paste it. For a token
   it asks for a name, then the token, which shows as you paste it too. Last it asks whether to switch to the new account once it's
   added, no by default. `r` renames the account chosen, `d` deletes it after a question that says no by
   default, and `q` or Esc quits. `claude-switch help` has the rest.

## Where things are

The places of the Linux version, under the user profile:

| Linux | Windows | What |
|---|---|---|
| `~/.local/bin/claude-switch` | `%USERPROFILE%\.local\bin\claude-switch.cmd` | The command. `claude.exe` can be in that folder (the native installer) or in `%LOCALAPPDATA%\Microsoft\WinGet\Links` (winget), it only has to be in the `PATH` |
| `~/.local/share/claude-switch/` | `%USERPROFILE%\.local\share\claude-switch\` | `claude-switch.py`, the helpers (`usage.py` and `signin.py` among them), `notify.ps1`, `completion.ps1`, the extension, the host manifest, and `version`, the commit `install.ps1` installed from |
| `~/.claude/.credentials.json`, `~/.claude.json` | `%USERPROFILE%\.claude\.credentials.json`, `%USERPROFILE%\.claude.json` | The login and the account a switch moves |
| `~/.claude/settings.json` | `%USERPROFILE%\.claude\settings.json` | Where the entries of a gateway key go, in its `env` |
| `~/.claude/keybindings.json` | `%USERPROFILE%\.claude\keybindings.json` | Where Ctrl+X Ctrl+Q is bound to `/remote-control` and Ctrl+X Ctrl+R to `/after-switch`, beside the keys of the user |
| `~/.claude/skills/after-switch/SKILL.md` | `%USERPROFILE%\.claude\skills\after-switch\SKILL.md` | `/after-switch`, what each running session is asked after a switch, written when it isn't there |
| `~/.claude-accounts/` | `%USERPROFILE%\.claude-accounts\` | The accounts, each with an `id` that stays across renames, the gateway keys and long-lived tokens (`key_<name>.json`, a token with `backup_of`, the id of the account it backs up), `.own-env`, your own values of the gateway entries while a key is in use, the saved sessions, the lock, `.task.log`, what automatic switching keeps: `.auto`, `.auto-order`, `.order` (an order of your own, UTF-8 with LF line ends), `.auto-5-hour`, `.usage\`, `.hold`, `.switched`, `.woken\` and `.auto.log`, and `.remote.json`, the running sessions of the last switch |
| `~/.claude-accounts/.group`, `.groups/proxy/`, `.flows/` | `%USERPROFILE%\.claude-accounts\.group`, `.groups\proxy\`, `.flows\` | The group the machine is on when it isn't `own`, the settings of the group `proxy`, kept as those of `own` are in the store itself, with `.last`, the account it was on when it left, and the sign-ins `login start` leads, a file each, with the code `login input` gives beside it until the sign-in typed it |
| | `%USERPROFILE%\.claude-accounts\.desktop\<accountUuid>.web\` | The storage of Desktop's window as each account left it, from which what the account lost comes back |
| The systemd timer `claude-switch-refresh` | The scheduled task `claude-switch-refresh` | 2 and 15 minutes after logon, then every 4 hours |
| The systemd timer `claude-switch-watch` | The scheduled task `claude-switch-watch` | Every 5 minutes, turned on only while automatic switching is |
| The `StopFailure` hook `~/.local/bin/claude-switch hook` | `pyw.exe -3 -I %USERPROFILE%\.local\share\claude-switch\claude-switch.py hook`, a program and its arguments | What Claude Code runs when a turn ends on a limit |
| `NativeMessagingHosts/` of each Chrome | `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.lucasvecchete.claude_switch` | Where Chrome and Chrome Beta find the host |
| `~/.config/Claude` | `%LOCALAPPDATA%\Claude-Data\claude_<package id>`, else `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude`, else `%APPDATA%\Claude` | The data of Claude Desktop. A folder Desktop moved out of keeps only a `.user-data-left.*` file and is skipped |
| The bash completion | A line in each PowerShell profile | Tab completion |
| `flock` on `.lock` | A byte range lock on the same file | One switch, sign-in or refresh at a time |
| The socket `.chrome.sock` | The pipe `\\.\pipe\claude-switch-chrome-USERNAME` | claude-switch to the Chrome host |
| `notify-send` | A toast through Windows PowerShell 5.1 | Notifications |
| The terminal, read with `read -rsn1` | The console, read with `ReadConsoleInputW` | Where the list `claude-switch` opens reads its keys |
| The tmux pane of a session | The console of the session | Where Ctrl+X Ctrl+Q and Ctrl+X Ctrl+R are pressed after a switch, and Esc into the dialog of Remote Control |
| The service `claude-switch-remote`, run as root | None | What presses the keys in a session outside tmux. A console takes key presses from any process of the same user |
| `systemd-run --user --scope` | A process with no console, out of the job of the task or the hook | Where `claude-switch remote` runs after a switch |

## Why Python

- The Linux version is bash and jq. Git Bash has neither jq nor `flock`, and Claude Code doesn't need Git
  for Windows anymore.
- Two of its three parts are Python already, and the cookies of Desktop are a SQLite database. Python
  reads it with nothing to install, while PowerShell needs a library for it.
- The json module of Python keeps `~/.claude.json` as claude wrote it. `ConvertFrom-Json` of PowerShell 7
  turns the dates in it into DateTime values and writes them back as other text, and Windows PowerShell
  5.1 writes UTF-8 with a BOM.
- The suites of the Linux version run against the port, so the Windows suites only test what Windows
  does.

PowerShell does what only PowerShell does: the install, the Tab completion and the toast.

## What differs from Linux

- Desktop is closed differently. Its windows are asked to close first, and after 5 seconds its process
  tree ends, since it stays in the tray otherwise. The helpers that outlive it go too, and the switch
  waits until the files of Desktop are free.
- `desktop.py` never quits the Desktop that runs it, through one of its Code sessions or its terminal, as on
  Linux: `switch` exits 6 there and says how to bring Desktop along. On Windows any Desktop among the parents
  of the process counts, where Linux looks for the Desktop that holds the folder.
- Claude Desktop keeps one storage of its window for every account (Local Storage, Session Storage,
  IndexedDB, WebStorage), and settings files beside it. Much of what they hold is named after the account:
  the sections and groups of the sidebar, the order of the projects, the presets of the Code tab and their
  defaults. A switch copies that to the next account, so it starts where the last one was. The pins and
  the starred sessions are kept for every account, so they stay as they are.
- Each account keeps its own bypass permissions gate and what auto mode and the permission modes warned
  it of, the connectors it connected on claude.ai and what claude.ai found it may use. The permission mode
  picked for each folder goes over, and the gate still decides whether bypass is offered. A setting carried
  over keeps the defaults of the next account's own environments.
- What an account can't hand over stays its own and is never deleted: its sign-in, its Code sessions and
  their results, its drafts. A switch saves the storage of the window with the account it leaves, and what
  went missing while the account was away comes back when it does. Desktop resets part of that storage
  when it starts signed out. IndexedDB and WebStorage can't be merged, and claude.ai keeps the trusted
  device key of Remote Control there, so they belong to the account: each account gets its own back with
  its sign-in, put in place with it and undone with it. A switch made in the menu of Desktop saves
  nothing, so what comes back is what the last switch of claude-switch saved.
- Local Storage is a LevelDB database. `localstorage.py` reads it as LevelDB does, and adds the changes as
  one record at the end of its log, which LevelDB replays at its next start. It never rewrites a file of
  the database. A database with a checksum that fails is left as it is, and the switch goes on and says
  what it left.
- A Remote Control server started with `claude remote-control` outside Desktop stays registered with the
  account it started on. In a terminal the switch asks whether to stop it, and what keeps it running
  starts it again on the new account. A server started by hand needs to be started again.
- After a switch to another claude.ai account, `claude-switch remote` presses Ctrl+X Ctrl+Q in the console
  of each session that had Remote Control, where Linux presses it in its tmux pane. `remote save` binds
  that key to `/remote-control` in `%USERPROFILE%\.claude\keybindings.json` first, beside the keys of the
  user, unless one of them takes Ctrl+X or Ctrl+Q or the file isn't one Claude Code reads. The key runs
  `/remote-control` with text typed at the prompt too, and leaves the text there. When the key isn't bound
  or didn't take, `/remote-control` is typed at an empty prompt instead, then Enter half a second later, 3
  tries in all. So a session in Windows Terminal, in the console of Windows or in the terminal of an editor
  gets it the same way. A session counts as one of a terminal when its record in `~/.claude/sessions` says
  its entrypoint is `cli`. A short helper, `usage.py remote console`, attaches to that console with no
  console of its own, since a process is attached to one console at most. It reads the line the cursor is
  on, as tmux gives it on Linux, and writes key presses into the input of the console, with Ctrl down and
  up around each letter of the key, as a keyboard sends them. A console only shows the program that owns
  it and has no copy mode for keys to go to, so those two checks of Linux have nothing to check there.
- As on Linux, the key goes 15 seconds after the drop: Claude Code keeps Remote Control on for 10 seconds
  after it dropped it, and until then `/remote-control` opens the dialog `Remote Control isn't connected.`
  instead. A session takes the key when its record says `idle`, or `shell`, which Claude Code records while
  a command of its own runs in the background, a Monitor for one, or `busy`: Claude Code runs
  `/remote-control` at once in the middle of a turn, and the turn goes on. Text and Enter go only at a
  prompt, never in a busy session, where a permission prompt opened meanwhile would take the Enter. A
  session given a name, with `--name` or `/rename`, keeps it: at an empty prompt `/remote-control NAME` is
  typed in its console, as Linux types it in tmux. A busy session, one with text at its prompt, and one whose
  name holds a character that can't be typed are renamed on claude.ai once Remote Control is back, with the
  login of the account the machine is on. On Windows that also takes a name with a character past U+FFFF,
  since a key in a console carries one UTF-16 unit. A session that waits on you, at a permission prompt or
  a question, is waited for as long as it waits, and gets the key once you answered. When the key opened
  that dialog anyway, Esc closes it in the console of the session, once a try, where Linux sends it in
  tmux: `usage.py remote console` reads the lines of the window of the console, and Esc goes only when the
  record says the session waits on a dialog and one of those lines is the one of that dialog.
- The list `claude-switch` opens reads each key from the console as it's pressed, with
  `ReadConsoleInputW`, and makes of it the sequence a terminal sends, so Shift, Alt and Ctrl with the arrows
  move the account chosen in Windows Terminal and in the console of Windows alike. A console that another
  program left with `ENABLE_VIRTUAL_TERMINAL_INPUT` on hands each key over as that sequence already, a
  character at a time, and the list puts it back together as on Linux, the console left in that mode. Turning
  the mode off wouldn't help a key already typed: the console makes the sequence as the key comes in, not as
  it's read. The list draws with the virtual terminal processing of the console, turned on for it and back to
  what it was at the end: the block redraws in place, the row chosen in reverse video, the cursor hidden
  while it waits. Where the console can't take it, before Windows 10, a new block goes below the last one, as
  with `TERM=dumb`: Windows seldom sets `TERM`, so only `dumb` counts there. Ctrl+C ends it as a stop, also
  in a console a program left without processed input.
- `keybindings.json` is read and written as UTF-8 with LF line ends. Windows can't replace a file marked
  read-only, so one marked that way stays as it is, `/remote-control` is typed at an empty prompt, and
  `/after-switch` goes nowhere.
- `/after-switch` goes the same way, a few seconds after Remote Control is back, or right after the switch
  in a session that didn't have it: Ctrl+X Ctrl+R in the console of each running session of a terminal,
  text typed or not. `remote save` writes the skill in `%USERPROFILE%\.claude\skills\after-switch\SKILL.md`
  when it isn't there, as UTF-8 with LF line ends, and binds its key beside the other one. Whether the key
  took, or the session was used meanwhile, shows in `status` and `statusUpdatedAt` of the record of the
  session. A session of Desktop never gets it.
- A session of Claude Desktop has no console to press a key in. When it loses Remote Control, the
  notification names it, as Linux names a session outside tmux it can't reach. So while such a session has
  Remote Control on, automatic switching doesn't go to a better claude.ai account as long as the account in
  use has room, unless the 5-hour limit counts. On Windows that's every open Code session of Desktop with
  Remote Control on, and a session of a terminal whose console can't be read from claude-switch, an elevated
  one for instance. A switch typed by hand, one a limit forces and one to a key still go. Linux reaches a
  session outside tmux through `claude-switch-remote`, a service of root, since there only root can put a
  key in a terminal that isn't its own. Windows needs no such service: a console takes key presses from any
  process of the same user.
- `claude-switch remote` itself runs as a process with no console, out of the job of the task or the hook
  when that job lets it go, where Linux gives it a scope of its own in systemd. Microsoft says the console
  functions it uses may not work as expected for a terminal reached through SSH, so a session there may
  only be named, after 15 minutes.
- Claude Code keeps the login in `.credentials.json` on Windows, as on Linux (see its authentication
  docs). Its flag `tengu_windows_credman` moves it to the Credential Manager instead. While that flag is on
  in `~/.claude.json`, every command but `list` stops and says why, since the files a switch moves would
  not be the login anymore.
- Desktop encrypts on Windows with AES-256-GCM, under a key that DPAPI protects in its `Local State`, with
  a new nonce at each encryption. The saved sign-ins still go back as they are, but the same cookie no
  longer gives the same bytes, so a session Desktop wrote again is named by `lastKnownAccountUuid` rather
  than by its cookies. A saved sign-in only opens for the same Windows account on the same machine.
- Windows can't replace a file another program holds open. The switch tries again for 5 seconds, then
  stops, and the next command completes a switch cut between its two renames, as on Linux.
- A switch to or from a gateway key writes `settings.json` aside and renames it into place, as on Linux.
  Windows has no mode, owner and group to keep: the new file takes the ACL of its folder, as
  `.claude.json` does at a switch. Windows can't rename a file over one marked read-only, so a
  `settings.json` with that attribute stops such a switch before anything changes, with the `attrib`
  command that clears it. A folder an ACL keeps you from writing in stops it too, but the read-only
  attribute of a folder means nothing on Windows and such an ACL only shows when a file is made, so the
  switch makes and removes one there first. It doesn't use Python's `tempfile` for that, which takes the
  access denied of Windows for a name already in use and tries other names without end.
- A gateway token or a long-lived token piped into `key add` or `key renew` from Windows PowerShell can come with a
  BOM in front, which is dropped, and a Windows line end goes with the other whitespace. Typed or pasted at the
  prompt, the token shows in the console, so a paste can be checked, as on Linux: it's asked with `input()`, never
  with a hidden prompt.
- A switch to a long-lived token makes it the login in `.credentials.json`, which Claude Code reads in a terminal.
  Claude Desktop and its Code sessions use Desktop's own sign-in, not that file, so they stay on their account, as
  claude.ai in Chrome does, on Windows as on Linux.
- `backup TOKEN --of ACCOUNT` or `backup TOKEN --none` that changes nothing, a token that backs up that account
  already or none, writes nothing and says `TOKEN backs up ACCOUNT already, nothing changed.` or `TOKEN backs up no
  account already, nothing changed.` Both versions answer `"changed": false` with `--json`, and the Linux version
  repeats its first words to people.
- Under `--json` the port puts the standard output its helpers inherit on the file of the words, as the Linux version
  does with its file descriptors, and writes the answer on a copy of the standard output no helper inherits. It writes
  the answer as UTF-8, `…` included, as `jq -c` does.
- The store is held with a byte range lock taken by claude-switch itself, where the Linux version runs `flock`: a run
  that waits for the store has no `flock` process to see. So the check of `tests/test-protocol.py` that looks for that
  process fails against the port, while the one after it, that the run which waited goes on in the group another run
  put the machine in, passes.
- Windows ends a process another one stops without letting it run any code, so a run of `--json` stopped from outside
  answers nothing, where the Linux version answers `internal` on a TERM.
- The worker of `login start` is a process with no console, out of the job of the caller when that job lets it go
  (`DETACHED_PROCESS`, `CREATE_NEW_PROCESS_GROUP`, `CREATE_BREAKAWAY_FROM_JOB`), where the Linux version starts it in a
  session of its own. It runs `signin.py FLOW CODE DEADLINE -- claude auth login`, which leads Claude Code on a pseudo
  console 500 columns wide, as `share/signin.py` does on a pseudo-terminal, and `signin.py -- COMMAND` stays the
  terminal's own sign-in of `claude-switch login`. Claude Code 2.1.302 opens a link with `$BROWSER` when it's set, else
  with `rundll32 url,OpenURL`, as its binary reads, so `BROWSER=true`, which the Linux version sets too, opens nothing.
  A worker counts as running while the process its file names runs and was created at the moment it recorded, where
  Linux reads its command line in `/proc`.
- `login cancel` can't send the worker a TERM, which on Linux ends it with its cleanup. It marks the sign-in cancelled,
  the worker sees that within a tenth of a second, ends Claude Code and itself, and takes its sign-in folder along. A
  worker still running 10 seconds later is ended with its tree, `taskkill /T /F`.
- The ids are made as the Linux version makes them: the first 12 hex digits of the SHA-256 of
  `accountUuid/organizationUuid` and a newline for a claude.ai account, so it has the same id on both, and 12 random
  hex digits for a key. A store of an earlier version gets them at its first run, and an account named like a command,
  `backup` for one, is renamed `backup 2` and said, as on Linux.
- The file of a gateway key replaces what a file name can't hold with `_`, as on Linux. On NTFS that
  matters more: a colon would name a stream of another file. NTFS also takes `key_GW.json` and
  `key_gw.json` for the same file, so a key named like another but for the case is refused.
- The pipe: the first host keeps it, and a second one waits until the first is gone, where on Linux the
  newest host takes the socket over. It has the default security of a named pipe, which lets the other
  users of the machine open it for reading.
- A Claude Desktop session runs in the MSIX container of the app, where a new file in `%LOCALAPPDATA%` and
  a write in HKCU land in the container's own copy. claude-switch keeps its files under the profile,
  outside AppData, so it works from such a session too, and Desktop then stays on its account. But
  `install.ps1` has to run outside.
- Ctrl+C in `claude-switch.cmd` gets the "Terminate batch job (Y/N)?" of cmd once the script stopped.
- A claude installed with npm is `claude.cmd`, so its arguments go through cmd.exe. The native
  `claude.exe` doesn't have that problem.
- Nothing gets a chmod on Windows. The store is private through the ACL of the profile, as the
  `.credentials.json` of Claude Code is.
- PowerShell completes file names where claude-switch has nothing to offer, after `list` or a name for
  instance.
- Under the execution policy Restricted, PowerShell runs no profile, so there is no Tab completion.
  `install.ps1` says so and changes nothing.
- The `StopFailure` hook of automatic switching is a program and its arguments in `settings.json`, with no
  shell between: the hooks reference says a `.cmd` can't be started that way on Windows, and a command line
  would go to Git Bash or to PowerShell, whichever is installed. The program is the `pyw.exe` of the py
  launcher, so no console window opens, else the `pythonw.exe` of the Python that runs claude-switch.
  `auto on` writes it again when it finds the hook of another path or another form.
- The watch is the scheduled task `claude-switch-watch`, every 5 minutes, and a run lasts 5 minutes at
  most. `install.ps1` registers it turned off unless automatic switching is on, and `claude-switch auto on`
  and `off` turn it on and off with `schtasks`.
- Before automatic switching reads what each account has left, in `auto`, `auto on`, the watch and the
  hook, the port renews the login the machine is on when its access token has less than 5 minutes left.
  `claude auth status` runs on `%USERPROFILE%\.claude` itself, as a session that starts there does, under
  the locks Claude Code takes itself, and the renewed login goes to its account. The Linux version leaves
  that login to the sessions that run on it, and so does the refresh of the port. But where only Claude
  Desktop runs, which keeps a sign-in of its own, no session runs on it: its access token runs out within 8
  hours, and what its account has left can't be read anymore. On 2026-12-07 that kept a machine on an
  account at its limit, with a reading 12 days old, until a switch by hand. A login the server refused
  comes back with its tokens emptied: its account is marked signed out, as the refresh marks one, so
  automatic switching goes on to another account and never puts it back.
- With the 5-hour limit counted, a switch typed by hand holds nothing, and a hold from before goes at the
  next check: automatic switching goes by the 5-hour windows, to an Ultra when the 5 hours of a Max are
  used up and back to the Max once they're back. A hold on an Ultra, which has no 5-hour window, would keep
  the machine there for the rest of its week, as it did on 2026-12-07. With only the weekly limit counted,
  the account chosen by hand holds until it runs out, as on Linux, and a row below the checkboxes of the
  list releases it: Enter there switches to the first account with room. With the 5-hour limit counted, a
  session nothing can reach with Remote Control on doesn't hold the move back either: Remote Control goes
  from it, and the notification names it.
- A session counts as open while the process its file in `~/.claude/sessions` names runs and was created at
  the moment its `procStart` says. Claude Code writes the creation time of the process there on Windows, in
  units of 100 ns since 1601, where Linux has the start time `/proc` gives.
- A hook of a Code session of Claude Desktop runs inside Desktop, so an automatic switch there leaves Desktop
  on its account, as a switch typed in such a session does, and the notification says how to bring it along.
  That session isn't woken: it goes on with the login of Desktop, which only a restart of Desktop changes.
  The watch runs outside Desktop and restarts it.
- In a hook, what the helpers of claude-switch say goes to `.auto.log` too. Windows hands a program its
  standard handles rather than the files Python writes to, so claude-switch gives them the log.
- `usage.py` reads JSON as UTF-8 whatever the code page of Windows, and writes what it says in UTF-8, so a
  profile path or a name that isn't ASCII comes through to claude-switch whole. A reading another run has
  open is replaced once that run lets go of it.

## Tests

In WSL on the test machine (Ubuntu 26.04.1, Python 3.14.4, `jq` 1.8.1), on 2026-12-07, `windows/tests/run.sh`
ran the suites of the Linux version of commit dc91b1e against the port, each started with no controlling
terminal, with what only Linux does in place of what only Windows does:

| Suite | Run against | Checks |
|---|---|---|
| `tests/test-switch.sh` | `claude-switch.py` | 96 passed |
| `tests/test-refresh.sh` | `claude-switch.py` | 85 passed |
| `tests/test-keys.sh` | `claude-switch.py` | 168 passed |
| `tests/test-usage.py` | `usage.py` | 177 passed |
| `tests/test-auto.sh` | `claude-switch.py` and `usage.py` | 157 passed |
| `tests/test-prompt.sh` | `claude-switch.py` | 71 passed |
| `tests/test-switch-desktop.sh` | `claude-switch.py` | 17 passed |
| `tests/test-switch-chrome.py` | `claude-switch.py` and `chrome-host.py` | 11 passed |
| `tests/test-chrome-host.py` | `chrome-host.py` | 57 passed |
| `tests/test-desktop.py` | `desktop.py` | 60 passed |
| `windows/tests/test-switch.py` | `claude-switch.py` | 51 passed |
| `windows/tests/test-keys.py` | `claude-switch.py` | 191 passed |
| `windows/tests/test-auto.py` | `claude-switch.py` and `usage.py` | 155 passed |

WSL has no `pwsh`, so `test-powershell.ps1` runs on Windows only. On 2026-11-23, started from a shell with a
terminal, 2 root-service checks of `tests/test-usage.py` failed against `share/usage.py` as well: the processes
it starts inherit that terminal.

On Windows 11 Pro 26300, with Python 3.14.3 and Windows PowerShell 5.1, on 2026-12-07,
`windows\tests\run.ps1` ran:

| Suite | Run against | Checks |
|---|---|---|
| `windows/tests/test-switch.py` | `claude-switch.py` | 56 passed |
| `windows/tests/test-keys.py` | `claude-switch.py` | 192 passed |
| `windows/tests/test-auto.py` | `claude-switch.py` and `usage.py` | 228 passed |
| `windows/tests/test-prompt.py` | `claude-switch.py` | 39 passed |
| `windows/tests/test-desktop.py` | `desktop.py` and `localstorage.py` | 88 passed |
| `windows/tests/test-chrome.py` | `claude-switch.py` and `chrome-host.py` | 16 passed |
| `windows/tests/test-powershell.ps1` | `install.ps1`, `completion.ps1`, `notify.ps1`, `tests/run.ps1` | 53 passed |

On 2026-12-10, with Python 3.14.3 and Windows PowerShell 5.1, the suites the long-lived tokens changed ran on their own,
with `usage.py` merged with `share/usage.py` of b0706c8:

| Suite | Run against | Checks |
|---|---|---|
| `windows/tests/test-switch.py` | `claude-switch.py` | 69 passed |
| `windows/tests/test-keys.py` | `claude-switch.py` | 256 passed, 2 failed |
| `windows/tests/test-auto.py` | `claude-switch.py` and `usage.py` | 245 passed, 2 failed |
| `windows/tests/test-powershell.ps1` | `install.ps1`, `completion.ps1`, `notify.ps1`, `tests/run.ps1` | 60 passed |

The 2 checks of `test-keys.py` that fail, `empty settings: a login switch leaves it alone` and `headers no account
keeps: left alone`, failed the same way with `claude-switch.py` of 0a0e57c. So did the 2 of `test-auto.py`, `hook: a
Reset ends the refusal its limit caused` and `5-hour limit on: back to the first in your order once its 5 hours are
back, a hold from before let go`, with `claude-switch.py` of 0a0e57c and the merged `usage.py`, while with the `usage.py`
of 0a0e57c all 236 checks of that suite passed: the merged `usage.py` no longer deletes a refusal that a reading shows
over, it reads it as ended, and the first of them looks for the file.

In WSL on the same day, `tests/test-keys.sh` and `tests/test-switch.sh` of b0706c8 ran against the port: 219 passed and
6 failed, and 97 passed and 10 failed. Every check of the long-lived tokens, the model names and your own values
passed. The 6 are the groups of the protocol and the `~/.claude.json` behind a symbolic link of d327387, neither in the
port then. The 10 failed the same way against `claude-switch.py` of 0a0e57c.

Once the protocol came, later that day, the suites ran again, on Windows:

| Suite | Run against | Checks |
|---|---|---|
| `windows/tests/test-protocol.py` | `claude-switch.py`, `signin.py` and `usage.py` | 102 passed |
| `windows/tests/test-keys.py` | `claude-switch.py` | 256 passed, 2 failed |
| `windows/tests/test-switch.py` | `claude-switch.py` | 69 passed |
| `windows/tests/test-auto.py` | `claude-switch.py` and `usage.py` | 247 passed |
| `windows/tests/test-prompt.py` | `claude-switch.py` | 46 passed, 1 failed |
| `windows/tests/test-powershell.ps1` | `install.ps1`, `completion.ps1`, `notify.ps1`, `tests/run.ps1` | 69 passed |

and in WSL, the suites of b0706c8:

| Suite | Run against | Checks |
|---|---|---|
| `tests/test-protocol.py` | `claude-switch.py`, `usage.py` and `share/signin.py` | 181 passed, 1 failed |
| `tests/test-keys.sh` | `claude-switch.py` | 224 passed, 1 failed |
| `tests/test-switch.sh` | `claude-switch.py` | 97 passed, 10 failed |
| `tests/test-auto.sh` | `claude-switch.py` and `usage.py` | 168 passed, 4 failed |

The 2 of `test-keys.py` are the ones above. The one of `test-prompt.py`, `Ctrl+C ends it as a stop, and the cursor shows
again`, failed the same way with `claude-switch.py` and `test-prompt.py` of 81239af. The one of `tests/test-protocol.py`
looks for the `flock` process of a run that waits for the store, which the port doesn't run, see
[What differs from Linux](#what-differs-from-linux). The one of `tests/test-keys.sh` is the `~/.claude.json` behind a
symbolic link of d327387, and the 10 of `tests/test-switch.sh` are those above. Of the 4 of `tests/test-auto.sh`, `auto
on: Desktop restarted without a question`, `no credit: Desktop follows without a question` and `5-hour limit: a switch
by hand doesn't hold, and says so` failed against `claude-switch.py` of 81239af too, which failed 8 more. The fourth, `a
watch that waited while the machine went to proxy`, waits for the `flock` of the run that waits for the store, 200
times, each a pass over `/proc` that took about half a second in WSL: 94 seconds, while the run that holds the store
lets it go after 30, before the machine goes to proxy. With that run holding it 200 seconds, the check passes.

`windows/tests/mutants.py` breaks the Windows guards, those of the gateway keys, those of automatic switching,
those that bring Remote Control back after a switch, those of the list and those of their Tab completion
one at a time, in a copy. On 2026-12-06 the 254 mutants of `claude-switch.py`, `usage.py`, `completion.ps1`
and `chrome-host.py` were all killed. The guards of the long-lived tokens, of `backup` and of the ids have no mutants
of their own yet. `desktop.py` and `localstorage.py` haven't changed since 2026-11-23,
when their 66 mutants were all killed. Four runs of `test-keys.py` at once, the load of `mutants.py -j 4`,
passed, and so did four of `test-auto.py` and four of `test-prompt.py`, so no mutant was killed by a check
that fails under load. The 3 mutants of `chrome-host.py` ran one at a time, as the suite of the Chrome host
depends on timing.

`test-desktop.py` writes and reads the Local Storage of Desktop with its own code, after the formats of
LevelDB, so a mistake of `localstorage.py` can't hide behind the same mistake in the test. On a copy of a
real Local Storage, `localstorage.py` read every record of its log and MANIFEST and every block of its
tables with their checksums, and a write read back with the other keys unchanged. The carrying over then
ran on a copy of real Desktop data, from one account to the other and back: only the log grew, and no key
and no setting was lost.

The suites of `tests/` drive bash, symbolic links and `/proc`, so they stay on Linux. On Windows,
`test-keys.py`, `test-auto.py`, `test-protocol.py`, `test-prompt.py`, `test-desktop.py` and `test-chrome.py` take their
place, with a scratch profile, a stand-in usage endpoint, gateway and Anthropic API, which answers a long-lived token with
the headers of its limits, on the machine itself, a stand-in claude,
stand-in processes that hold files the way Desktop does, and a pipe named after a user of their own.
`test-protocol.py` checks each answer against `docs/protocol.schema.json` with a validator of its own, since
`jsonschema` isn't installed there, and leads `login start` to its end on a pseudo console with the stand-in claude,
which shows a link and takes a code at its prompt. Every
run that could end a process gets a stand-in taskkill, so they never touch the real accounts, Chrome or
Desktop. `test-keys.py` and `test-auto.py` give a folder of their scratch profile an ACL that denies making
files, and remove it again before they delete the folder. `test-auto.py` keeps its
profile under a path that isn't ASCII. It also starts stand-in sessions of Claude Code in consoles of their
own with no window (`fake-session.py`), lets a switch type in them, and reads what each one got and when.
`test-prompt.py` opens the list in consoles of their own with no window, writes key presses into them and
reads their screen back (`console-keys.py`), also in a console a program left sending the sequences of a
terminal.

## Behavior seen on Windows

These were read on the test machine, without changing anything:

- Desktop holds `lockfile` in its folder while it runs, for itself alone, and Windows removes it when
  Desktop ends. Its main process names no folder on its command line, its helpers do in
  `--user-data-dir`, so the main process is the parent of a helper that names the folder.
- A running Desktop holds `Network\Cookies` for itself alone, reading included. `config.json` stays
  readable, so the account of a running Desktop is the one it names there.
- Desktop from the Store moved its folder to `%LOCALAPPDATA%\Claude-Data\claude_pzs8sxrjxfjjc`, and the
  old folder keeps only `.user-data-left.claude_pzs8sxrjxfjjc`. Get-StartApps names that build
  `Claude_pzs8sxrjxfjjc!Claude`.
- Closing the window of Desktop sends it to the tray, so `taskkill` without `/F` doesn't quit it.
- claude 2.1.302 keeps the login in `.credentials.json`: its flag `tengu_windows_credman` is off and the
  Credential Manager holds no Claude entry. It takes the lock folders of the Linux version,
  `.oauth_refresh.lock` through the `<file>.lock` folders of proper-lockfile.
- Windows PowerShell 5.1 never runs a native completer for a word that is only a dash, so Tab after
  `claude-switch -` offers nothing there. PowerShell 7 offers `-h` and `--help`.
- The task repeats every 4 hours with no end, and each run writes `.task.log`. The toast shows with the
  app id of Windows PowerShell.
- Desktop keeps the persisted preferences of its window twice: in Local Storage (`LSS-persisted.*`), and
  in `epitaxyPrefs` of `claude_desktop_config.json`, named after the account
  (`code-projects-order.<accountUuid>`) or kept under its scope (`<accountUuid>/<organizationUuid>`).
- The defaults of the presets of the Code tab name the environments of the account (`bridge:env_<id>`,
  `cloud:environment:env_<id>`).
- Desktop keeps the Code sessions of an account under
  `claude-code-sessions\<accountUuid>\<organizationUuid>`, and that organization is the one the saved
  login of the account names.
- Windows refuses to rename a file over one marked read-only ("Access is denied"), and `os.access` of
  Python says such a file can't be written.
- In a folder whose ACL keeps you from making files, `tempfile.mkstemp` of Python 3.14 takes the access
  denied for a name already in use and tries other names without end. A switch to a key hung there in
  `windows/tests/test-keys.py` until claude-switch made its own test file instead.
- Anthropic renamed Max 5x to Max and Max 20x to Ultra on 2026-10-30. Claude Code 2.1.302 still says
  `max` for both, in the login and in the profile, and tells Ultra by the rate limit tier
  `default_claude_max_20x`. A token refresh keeps the tier the login was given, while the profile in
  `oauthAccount` is fetched again at each start of Claude Code, so the two can differ.
- A process with no console of its own (`DETACHED_PROCESS`) can attach to the console of another
  program, read the line its cursor is on and write key presses into its input. `AttachConsole` refuses a
  process that already has a console. Claude Code 2.1.302 took an Enter written that way on its first
  screen, in a console with no window, and went on to the next one.
- In a console that is not Windows Terminal, Claude Code 2.1.302 drew the pointer of that first menu as
  `>`. claude-switch takes `>` for the prompt as well as `❯`.
- In a console Windows started with no window, once its virtual terminal processing was on, `ESC[?25l` hid
  the cursor as `GetConsoleCursorInfo` reads it, and what was drawn after `ESC[7m` read back with
  `COMMON_LVB_REVERSE_VIDEO` in its attributes. Key events written with Shift, Alt or Ctrl in their control
  key state came back that way to `ReadConsoleInputW`. With `ENABLE_VIRTUAL_TERMINAL_INPUT` on, Shift+Down
  came back as `ESC[1;2B` instead, a key event for each character with no virtual key, and only its release
  as the key itself. Turning that mode off after the key was written and before the read changed nothing.
- Each session Claude Code runs writes a record in `~/.claude/sessions`, named after its process id, with
  its `entrypoint` (`cli` in a terminal, `claude-desktop` for a Code session of Desktop), its `status`
  (`busy` or `idle`) and, while Remote Control is on, its `bridgeSessionId`. The records of Claude Code
  2.1.330, which Desktop runs, also have `statusUpdatedAt`, when the status last changed. The CLI there,
  2.1.302, wasn't checked for it.

## Not verified yet

What a tester on Windows can still check:

1. Load the extension in Chrome, step 2 of [Install](#install).
2. Run `claude-switch login` for each account, then switch back and forth with a session open, and check
   with `claude auth status` that the session follows.
3. Switch with Desktop open, from a terminal outside Desktop: answer y, n, and nothing for 60 seconds.
   Then check that the sidebar, the presets and the pins came along, and after the switch back that the
   drafts of the first account are still there.
4. Switch with Chrome open, then with Chrome closed (the pending file), and run `chrome-host.py --status`.
5. Switch while `claude remote-control` runs.
6. Keep a gateway key with `claude-switch key add` in PowerShell and in cmd, pasting the token at the
   prompt: it should show as it's pasted. Then switch to it and back with a session open, and check with
   `claude auth status` that the session follows.
7. With automatic switching on, let a session in a terminal meet the weekly limit of its account: the
   machine should move to the next account and the session carry on by itself. Then let the watch task
   bring the machine back once that limit resets, with Desktop open.
8. Add a subscription from the prompt and answer no to the switch, with Chrome open and the extension
   loaded: once the sign-in is done, claude.ai in Chrome should be on the active account again.
9. With Claude Code sessions in Windows Terminal that have Remote Control on, one with text typed at its
   prompt, switch to another claude.ai account: once each waits idle, Ctrl+X Ctrl+Q should run
   `/remote-control` there and leave the text as it was, then Ctrl+X Ctrl+R should run `/after-switch`,
   and each session should send its last reply again. A notification should say Remote Control is back
   under the new account.
10. With automatic switching on and a Code session of Desktop that has Remote Control on, let a better
    account have room: the machine should stay, say so once a day, and say what it waits for in
    `claude-switch auto`. It should move on once that session ends or the account in use runs out.
11. Open `claude-switch` in Windows Terminal, in the console of Windows and in the terminal of an editor:
    Up and Down, Shift, Alt and Ctrl with the arrows, `+` and `-`, both checkboxes, `a`, `r`, `d`, `q` and
    Esc. The block should redraw in place, and the cursor show again at the end.
12. After a switch to another claude.ai account, in a session where Ctrl+X Ctrl+Q came too early and opened
    `Remote Control isn't connected.`, Esc should close it and Remote Control come back 15 seconds later. A
    session with a Monitor running should get both keys.
13. Keep a real long-lived token of `claude setup-token` with `claude-switch key add NAME`, pasting it at the prompt:
    it should show as it's pasted. Switch to it with a session open in Windows Terminal and check with `claude auth
    status` that the session follows, and that Claude Desktop stays on its account. Then `claude-switch backup NAME
    --of ACCOUNT` with the claude.ai account of the same subscription, and `claude-switch list`: the token should
    come right after that account.
14. Drive the port with a program that speaks the protocol: `protocol --json` should name the commit installed, and a
    `login start --method claude-ai --json` should answer the link of a real `claude auth login`, with no browser opened
    and no console window, then take the code from `login input` and keep the account.

## Sources

- Claude Code keeps the login in `%USERPROFILE%\.claude\.credentials.json` on Windows:
  https://code.claude.com/docs/en/authentication#credential-management
- `claude.exe` is in `%USERPROFILE%\.local\bin`, and Git for Windows is optional:
  https://code.claude.com/docs/en/setup, https://code.claude.com/docs/en/troubleshoot-install
- The Credential Manager flag, first read by a third party and then in the 2.1.302 binary:
  https://github.com/Vernum-Projecten/cc-shift/issues/103
- Native messaging on Windows (the registry key, a relative path, O_BINARY):
  https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging
- A batch file as the host, with `@echo off`:
  https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Native_messaging
- Python has no AF_UNIX socket on Windows: https://github.com/python/cpython/issues/77589
- The data of Desktop in the MSIX package: https://github.com/anthropics/claude-code/issues/25579
- The safeStorage of Electron on Windows (a DPAPI key in `Local State`, `v10`, AES-256-GCM):
  https://github.com/tddworks/ClaudeBar/pull/656, https://github.com/Lectern-HQ/lectern-cookie-reader/pull/62
- Register-ArgumentCompleter:
  https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/register-argumentcompleter
- Max 20x is called Ultra since 2026-10-30, and existing subscribers moved to it:
  https://support.claude.com/en/articles/17728952-what-is-the-ultra-plan
- WinRT toasts work in Windows PowerShell 5.1 and not in PowerShell 7:
  https://smsagent.blog/2024/10/29/popping-toast-notifications-in-powershell-core/
- A hook with `args` is a program started with no shell, which on Windows has to be a real executable, and
  `asyncRewake` wakes the session on exit code 2: https://code.claude.com/docs/en/hooks
- A process is attached to one console at most, `AttachConsole` refuses one that has a console, and the
  functions that write the input of a console and read its screen may not work through SSH:
  https://learn.microsoft.com/en-us/windows/console/attachconsole,
  https://learn.microsoft.com/en-us/windows/console/writeconsoleinput,
  https://learn.microsoft.com/en-us/windows/console/readconsoleoutputcharacter
- `DETACHED_PROCESS` starts a console program with no console, and `CREATE_BREAKAWAY_FROM_JOB` needs a job
  that allows it: https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags
- A key event carries the state of Shift, Alt and Ctrl, and Ctrl+C isn't put in the input buffer in processed
  mode: https://learn.microsoft.com/windows/console/key-event-record-str,
  https://learn.microsoft.com/windows/console/console-input-buffer
- `ENABLE_VIRTUAL_TERMINAL_PROCESSING` draws the sequences written to the console,
  `ENABLE_VIRTUAL_TERMINAL_INPUT` turns the keys typed into sequences, and `ESC[?25l` and `ESC[?25h` hide
  and show the cursor:
  https://learn.microsoft.com/windows/console/setconsolemode,
  https://learn.microsoft.com/windows/console/console-virtual-terminal-sequences
- Claude Code reads `~/.claude/keybindings.json` again when it changes, runs `/<name>` for
  `command:<name>`, waits 3 seconds for the next key of a chord, and at the prompt types a key only when no
  binding takes it: https://code.claude.com/docs/en/keybindings
- A skill in `~/.claude/skills/<name>/SKILL.md` is the command `/<name>`, `disable-model-invocation: true`
  keeps Claude from running it on its own, and a skill added there is picked up within the sessions already
  open: https://code.claude.com/docs/en/skills
