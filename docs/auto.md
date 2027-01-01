# Automatic switching

With automatic switching on, claude-switch keeps the machine on the best account that has room left. When a
Claude Code session meets a limit, the machine moves to the next account and the session carries on by itself,
without a `continue` typed. When a better account has room again, the machine goes back to it.

```bash
claude-switch auto on            # turn it on
claude-switch auto               # how it stands
claude-switch order work home    # work first, then home, then the others
claude-switch auto order max     # Max and the other plans first, on this machine
claude-switch auto 5-hour on     # count the 5-hour limit too
claude-switch auto off           # turn it off
```

It's off until you turn it on. The list `claude-switch` opens in a terminal turns it on and off too, with
its first checkbox, and the 5-hour limit with the second, see [README.md](../README.md#the-list).

## The best account with room

The best account is the first one with room in the order of the accounts, which `list` and the list
`claude-switch` opens show. The order is the one the accounts were added in, until you move one: an account you add
goes to the end, so the machine moves to it only once none before it has room. The [kinds](#by-kind) of account
rank only if you ask for them.

### An order of your own

Move an account up or down in the list `claude-switch` opens, with Shift+Up and Shift+Down, or set the order
with `claude-switch order NAME...`, which puts those accounts first, in the order given, and the others after
them in the order they had. From then on the order is yours: automatic switching takes the first account with
room in it, whatever its kind, and the account in use doesn't stay before the ones above it. One deleted leaves the
order. `claude-switch order` alone prints the order.

A move in the list is kept at once. With automatic switching on, the machine goes to the first account with
room in the new order when the list ends, not at each move, since each switch between two claude.ai accounts
restarts Claude Desktop. `claude-switch order NAME...` goes there at once.

`claude-switch order --by-kind` and `claude-switch auto order KIND...` rank the accounts by kind again, in place of
your order.

### Where a new account goes

An account you add goes to the end of the order of its group: with `login`, `key add`, `key import`, `add`, the
sign-in another program leads, or `group move`, which makes it new in the group it goes to. The accounts that were
there keep the order rotation took them in at that moment, and from then on it is the group's own order. Only an
add counts: an account signed in again, a key renewed or a name changed doesn't move. Neither does an account
claude-switch keeps because it found it in use, after a `/login` in Claude Code for instance, which ranks after the
accounts the order names.

Several accounts kept by an earlier claude-switch with no order set go on ranking [by kind](#by-kind). The next
account you add fixes the order they have then, and goes after them. The first account of a group has nothing to
come after. A long-lived token kept as a [backup](#a-long-lived-token-as-a-backup) stays right after its account.
An account another program added with `add --last` is no exception: what you add after it goes behind it, and the
order names both. Move it where you want it.

### By kind

With `claude-switch order --by-kind` or `claude-switch auto order KIND...`, the accounts rank by kind, those added
later too. So do several accounts with no order set yet. The accounts are of three kinds, ranked by default in this
order:

| Kind | What it is |
|---|---|
| `ultra` | A subscription with no 5-hour limit: Ultra, once the account is verified |
| `key` | An API key or a [gateway key](gateway-keys.md) |
| `max` | Max, Pro, Team and the other plans, which have a 5-hour limit |

A subscription counts as `ultra` when its plan is Ultra, or when its usage shows no 5-hour window. An Ultra
account that isn't verified yet still has a 5-hour limit, and when it meets it, it's refused like any other. A
[long-lived token](gateway-keys.md#a-long-lived-token) is the login of a subscription, so it's of the kind of its
plan, never `key`: `ultra` when its reading shows no 5-hour window, `max` when it shows one.

`claude-switch auto order KIND...` puts those kinds first, in the order given, on this machine. The kinds left
out follow in the default order, so `claude-switch auto order max` ranks Max and the other plans first, then
Ultra, then keys. `api` is taken as `key`. Without kinds, `claude-switch auto order` prints the order, and
`claude-switch order --by-kind` keeps the kinds as they are, so that the next account added ranks by its kind too.

A key another program adds as a fallback, with [`add --last`](protocol.md#add), ranks after all of them, whatever
the kinds, while no order names it: rotation goes to it only once the others have no room. An order that names it
puts it where it says.

Within a kind, the account the machine is on stays while it has room, so one account is used up before the next
one starts. Between the others of that kind, the allowance that expires first goes first, so nothing that resets
goes unused:

- for subscriptions, the one whose week resets soonest,
- for keys, a gateway budget that resets, the soonest first, then a budget that never resets, then a gateway
  key with no budget, then a gateway that didn't answer, then a key whose credit nobody can read, an Anthropic
  API key for instance.

### A long-lived token as a backup

A [long-lived token](gateway-keys.md#a-long-lived-token) is a login of its subscription, so it can stand in for
the claude.ai account of that subscription when that account can't sign in. `claude-switch backup TOKEN --of
ACCOUNT` keeps it as the backup of ACCOUNT, and `claude-switch backup TOKEN --none` ends that.
`claude-switch key add NAME --backup-of ACCOUNT` keeps a new token so at once. In the list, `a` then `t` asks which
account a new token backs up, `b` on a token changes it, and the token's row says `backup of ACCOUNT`:

- It ranks right after ACCOUNT, in your order or by kind, wherever it would rank itself.
- While ACCOUNT can't sign in, signed out or its sign-in refused, automatic switching takes the token in its
  place, before the next account. Once ACCOUNT signs in again, it goes back to ACCOUNT.
- A sign-in again of ACCOUNT, `claude-switch login` or another program's `login start --renew`, takes the machine
  off the token at once, with automatic switching on or off: Remote Control and the connectors of claude.ai run
  on the claude.ai login, never on a token. A `/login` in Claude Code puts the login in place itself.
- A token an earlier claude-switch held by hand holds the machine while ACCOUNT can't sign in. Once ACCOUNT can
  take requests again, the hold goes to ACCOUNT, and the machine with it: the subscription chosen stays. A switch by
  hand turns automatic switching off now, see [A switch you make yourself](#a-switch-you-make-yourself).
- They share one subscription, so a limit either one meets, or a reading that shows it used up, holds for both:
  automatic switching goes on to the next account, and comes back to ACCOUNT once the subscription has room again.

A token backs up no account until you say so: one alone, on a server with no claude.ai account for instance,
ranks by its kind as any account does.

`claude setup-token` makes the token of whichever claude.ai account the browser is signed in to, so sign in there
as ACCOUNT first. Every answer of the Anthropic API names the organization of the token it answers, so claude-switch
asks it once and refuses a token of another organization than ACCOUNT's, which would spend that other
subscription. The members of a Team or Enterprise plan share one organization: there it tells the plan apart, not
the member. A token the API names no organization for, offline for instance, is kept unchecked, and said. Such a
link, and one kept before claude-switch checked them, is checked at the token's first reading, by `list`, the
list's prompt or the watch: one of another organization goes, and a note says so. `list` and its prompt say it from
then on, with the account the token backed up, until you link the token to the account that made it, or say it backs
up none: `claude-switch backup TOKEN --of ACCOUNT` or `--none`, or `b` on its row in the list.

With a Max and an Ultra, each with its token as its backup, and the order Max, then Ultra: the machine is on Max,
on its token while Max can't sign in, on Ultra or its token once Max is used up, and back on Max once it resets.

### The model of each session

Automatic switching goes to the first account with room in the order, whatever models it serves. A move writes in
`settings.json` what a switch by hand there writes: a session you open from then on starts with the default of the
account it goes to, the default model of a gateway key that has one, see
[gateway-keys.md](gateway-keys.md#what-a-key-holds), or the one `claude-switch set` gave any other account, else your
own `model`, else Claude Code's own default, Opus on every plan and on the Anthropic API, which claude-switch writes
nowhere: on an Enterprise plan the organization's default model applies, which a `model` in `settings.json` would go
before.

Each running session keeps its model, at its version, through every switch, automatic or by hand: where the account
gives it another name, claude-switch types `/model` and that name in the sessions it reaches, see
[switch.md](switch.md#the-model-of-a-gateway). `opus` where the account runs that same Opus under it, else the
account's own name for that version: a gateway's `vertex_ai/claude-opus-5-5` is `claude-opus-5-5` on a claude.ai
account whose `opus` is newer. A session on a model the account doesn't serve, a gateway's GPT on a claude.ai account
for instance, or on a version it doesn't run, gets nothing typed and stops at its next request: `/model` in it picks
one of the account, or the session ends. The default of an account never moves a running session.

- A claude.ai account, a long-lived token and an Anthropic API key serve every model of Anthropic's. What `opus`,
  `sonnet` or `haiku` resolves to there is what Claude Code last asked Anthropic for, which each check reads in the
  transcripts of the running sessions. Until a tier has been seen, a session's model goes there under Anthropic's
  own name of its version.
- A gateway key serves what its names hold, the models `claude-switch set` gave it, else its model names: an
  alias through its name for that tier. For a model of Anthropic's it must name a Haiku too, which Claude Code's
  background work goes to. A key that names no model at all serves Anthropic's models under their own names.
- Two names are one model when their words and their version numbers agree, once the route of a gateway, a date,
  a revision and `[1m]` are set aside: `vertex_ai/claude-opus-5-5` is `claude-opus-5-5`, not `claude-opus-5-6`.

When no account has room, the machine stays where it is, and a notification says so, once a day, with the first
account to have room again. `claude-switch auto on`, a new order and `claude-switch group use` with automatic
switching on move the machine at once, as each check does; where it stays, nothing changes.

### Room

An account has room while:

- its week is under 100%, or a gateway key is under its budget, a temporary increase included while it lasts,
- with the 5-hour limit counted, its 5 hours are under 100% too,
- it's still signed in, and its sign-in hasn't ended,
- no session met one of its limits since that limit last reset, see below.

Only the week counts by default: a plan whose 5 hours are used up keeps the machine, and a session that meets
that limit moves it on, see [When it switches](#when-it-switches). `claude-switch auto 5-hour on` counts the
5-hour limit of Max, Pro, Team and the other plans too: an account that used up its 5 hours has no room until
they reset, so the watch moves the machine away from it within 5 minutes, even when it was spent on claude.ai
or on another machine, never goes to it, and comes back once its 5 hours reset and it comes first. An Ultra
account has no 5-hour limit, once verified. `claude-switch auto 5-hour off` counts the week alone again.

No API gives out the credit an Anthropic API key has left, so such a key counts as having room until a request
answers that its credit is too low.

### A limit reset

Claude gives eligible plans a limit reset now and then: `Reset for free` in Settings > Usage on claude.ai, in
Claude Desktop or in the mobile apps, or `/limit-reset` in Claude Code where Anthropic turned it on. It refills
the 5 hours, the week or both right away, and the week keeps its reset day. claude-switch never uses one, that's
your call, but it counts on it: each check reads every account again, a full one too, so the next one, within 5
minutes, sees the room a reset gave back. The account has room again from then on, and the machine goes back to it
when it comes first. A session that met one of its limits doesn't keep it out either: that wait ends as soon as a
reading shows every limit that stopped the session with room again.

### A temporary increase of a budget

A gateway can give a key more budget for a while, until a set time: LiteLLM's temporary budget increase, which an
admin or a tool that hands out budgets grants. LiteLLM keeps it in the metadata of the key, `temp_budget_increase`
until `temp_budget_expiry`, a time in UTC, and adds it to the budget until then, while its `/key/info` goes on
giving the budget without it. claude-switch adds it the same way: `LEFT`, the room of the key and `list --json`
count it while it lasts, and the budget alone once it ended, which the spend made meanwhile counts against until
the reset. A key a session found spent doesn't stay out either: once a reading shows it under its own budget again,
with an increase or a higher budget, its wait ends. A key that another budget stopped, its team's, waits until its
reset. A key an earlier claude-switch refused for a budget counts as stopped by its own.

### A switch you make yourself

A switch you type, `claude-switch NAME`, `claude-switch use NAME` or Enter on an account in the list, turns
automatic switching off in the list of that account, and says so. The machine stays on the account you chose, also
once it runs out, and the hook and the timer go as with `claude-switch auto off`. `claude-switch auto on`, or the
first checkbox of the list, turns it on again and goes at once to the first account with room that serves the model
of the list. To keep an account with automatic switching on, move it up in your order.

A switch you typed with an earlier claude-switch, while automatic switching was on, still holds its account until it
runs out: the list shows a line under its checkboxes, `Let go of NAME, chosen by hand`, and Enter there gives the
machine back to automatic switching at once, as `claude-switch auto on` does.

### An account you add

Adding an account, with `claude-switch login`, `claude-switch key add` or `a` in the prompt, doesn't switch to
it. It [goes to the end of the order](#where-a-new-account-goes), or ranks by its kind where you chose the kinds.
With automatic switching on, the new account is read and the accounts are ranked at once, so the machine goes to
it only when none before it has room. Added with `--switch`, or with yes to `Switch to it once it's added?` in the
prompt, the machine goes to it right away, and nothing holds it there, not even an account an earlier
claude-switch held by hand: the next check moves the machine on when an account before it has room.

The same goes for an account you sign in again with `claude-switch login NAME`, once its sign-in ended or was
refused: automatic switching couldn't take it while it was signed out, and the account in use may have met its
limit meanwhile. So it's read and ranked with the others as soon as its login is renewed, and the machine
goes to it when it comes first, without waiting for the next check or for a switch by hand.

## When it switches

Two things move the machine:

- **The watch.** The `claude-switch-watch` timer runs `claude-switch watch` every 5 minutes. It does nothing
  unless automatic switching is on, and reads nothing unless Claude Code has a session open:
  `~/.claude/sessions` lists one whose process still runs, or the [waiter](switch.md#the-waiter) of one waits,
  in Yep Anywhere for instance. Then it reads what the accounts have left and moves the machine when the best
  account isn't the active one, which is how it goes back to a better account once its limit resets. With no
  session open it only brings the hooks of claude-switch up to date, so the sessions that start next have their
  waiter: where Claude Code keeps no record of its sessions, in some containers, only the waiter shows one is
  open. A program that runs Claude Code sessions for you as other users, whose sessions this user can't see,
  says one is open with `claude-switch watch --open`, and the rest goes the same way.
- **The hook.** `claude-switch auto on` adds a `StopFailure` hook to `~/.claude/settings.json`. Claude Code runs
  it when a turn ends on an API error. On a usage limit, an empty credit, a refused sign-in, an account on hold at
  Anthropic, an organization that doesn't allow Claude Code, or an unknown error whose text says a budget ran out,
  which is how LiteLLM answers, the hook marks the active account as refused, moves the machine to the best account
  with room, and wakes the session. It adds the two hooks of the [waiter](switch.md#the-waiter) too, which hands a
  session `/after-switch` from inside after a switch, and the [wait at a limit](#a-program-that-waits-a-limit-out),
  and `claude-switch auto off` takes all of it out. The watch brings the hooks an older claude-switch wrote up to
  date while its `StopFailure` hook is there, and `claude-switch auto` says when the waiter's are gone.

A run of `claude -p`, or of a program that gives Claude Code a single prompt, ends with the error, and Claude Code
kills the hook it has just started. So claude-switch does the work of such a hook in a process of its own: the machine
moves on a few seconds after the run ended, and the next run goes out on the new account. The run that met the limit
isn't sent again.

A gateway key another program wrote in `settings.json`, the key of a gateway it keeps for instance, is
the active account too: every command, the hook's and the watch's included, keeps it first as an account
named after its gateway, see [gateway-keys.md](gateway-keys.md#a-token-no-account-keeps). So its spent
budget is refused as any account's, and the machine moves on.

Two failures don't come from the active account, so the hook refuses nothing of it and only wakes the session:

- **A key a gateway names that isn't the active one.** LiteLLM names the key it refused by its last 4 characters,
  `Key=team (sk-...m2Kp)`. Another key than the active one means the request went out before the session took in
  a switch: that key is refused, when it's kept here, and the session goes out again on the active account.
- **Not logged in, on a key.** The session found no credential, so the key never went out. Claude Code does that
  with an `ANTHROPIC_API_KEY` it hasn't [approved](gateway-keys.md#an-anthropic-api-key-is-approved), so the
  key is approved again, as a switch does. On a claude.ai account, Not logged in is about its sign-in, which is
  refused as before.

A refused account waits until the limit that stopped the session resets. That's the reset time of the limit its
usage shows at 100%, the latest when several are, a model's weekly limit included, or sooner when a
[limit reset](#a-limit-reset) gives them back, or a [temporary increase](#a-temporary-increase-of-a-budget) gives a
key room again. Where its usage can't be read, when its access token ran out while only Claude Desktop runs for
instance, it's the reset time Claude Code notes beside the error in the transcript of the session. When nothing says
when:

| What stopped the session | How long the account waits |
|---|---|
| A usage limit of a subscription, without a reading | 15 minutes |
| The rate limit of a key | 5 minutes |
| Credit too low | A day, or until `claude-switch key renew` |
| A gateway budget without a reset date | An hour |
| A refused sign-in | An hour, or until a new sign-in with `claude-switch login` |
| A sign-in that ended | Until a new sign-in with `claude-switch login`, see [refresh.md](refresh.md#when-a-refresh-is-refused) |
| An account on hold, or an organization that doesn't allow Claude Code | A day, or until a new sign-in with `claude-switch login` |

### The session carries on

The hook runs in the background, with `asyncRewake`. Its exit status 2 wakes the session, even an idle one, and
Claude reads this sentence:

```text
claude-switch moved this machine to work-gw: personal reached its weekly limit, until Fri 22:00. The request that failed can go out again now: carry on with the task where it stopped.
```

The session sends its request again, on the new account. A running session reads a new login at its next request. A key
is in `settings.json`, which Claude Code takes in a little more than a second after the switch wrote it. So after a
switch to or from a key, the hook waits 2 seconds before it wakes the session. A request that went out within them still
asked the account the machine left, and its limit counts for that one. Everything else claude-switch says while it
switches goes to `~/.claude-accounts/.auto.log`, since Claude reads what the hook says.

At a usage limit, Claude Code can hold the turn a hook starts: it first asks the API what the account has left. After
the next limit of the same session it doesn't ask again for about 10 minutes, and starts no turn, whatever account the
machine is on by then. The words then wait in the conversation. So claude-switch looks at the session it woke. When no
request went out 8 seconds after the words, it presses the key of
[`/after-switch`](switch.md#the-last-reply-again) there, which Claude Code takes for a message of yours. Where no key
reaches the session, a notification names it: write in it, `continue` for instance, and it carries on.

When several sessions meet the limit together, the first hook switches. The others see that their own request went
out before the switch, on the account the machine left, so they only wake their session. The requests of a session's
subagents fail with its own, and one wake does for them all. A session is woken 3 times in 10 minutes at most, so one
every account refuses doesn't go round in circles.

In a terminal, Claude Code opens a menu when the limit resets more than 24 hours later, `What do you want to do?`, and
the words of the hook wait behind it. claude-switch leaves it for you once the session goes on, see
[switch.md](switch.md#the-menu-of-a-usage-limit).

When no account has room, nothing switches and the session isn't woken. It carries on once an account has room
again, see below. claude-switch shows a desktop notification, once a day, naming the account that has room again
first.

The other sessions a limit stopped earlier, on the account the machine left or on one before it, carry on after a
switch too, whatever account it goes to: a claude.ai account, a long-lived token or a key. They get
[`/after-switch`](switch.md#the-last-reply-again).

### Once the account has room again

A session can wait for a limit with no switch to come, on the only account there is for instance. Claude Code goes on
by itself when the limit resets, in a terminal, with the reset 24 hours away at most, and never with Remote Control
on, on a key, or in a program that runs its sessions with the Agent SDK, as Yep Anywhere does. So when the machine
stays where it is, the watch looks at what the account in use has left. Once a reading taken after the error shows it
with room again, its week, its 5 hours and its budget, the sessions an error of their account stopped get
[`/after-switch`](switch.md#the-last-reply-again) and carry on: at the reset of the limit, after a
[limit reset](#a-limit-reset), or once a gateway gave the key more budget.

- A limit of some models alone holds until its own reset, which Claude Code notes with the error: the room of the
  account says nothing of it.
- Where Claude Code waits for the reset itself, the session is left to it for 10 minutes after the reset.
- A session is woken this way 3 times in 6 hours at most.
- A session where you cancelled the wait with Esc, `Automatic continue cancelled`, stays stopped until you write in it.
- `autoContinueAtUsageLimit` set to `false` in `~/.claude/settings.json`, which turns off what Claude Code does by
  itself at a reset, turns this off too. A switch still wakes the session a limit stopped.

### A program that waits a limit out

A program can have Claude Code wait for the reset of a limit inside the request itself, with
`CLAUDE_CODE_RETRY_WATCHDOG`, as Yep Anywhere does. That request keeps the account it went out on, and its turn never
ends, so the hook never runs: a session waited 7 hours on an account the machine had left (2026-12-23). So
`claude-switch auto on` also writes `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS`, 60000, in the `env` of
`~/.claude/settings.json`: with a reset more than a minute away the request fails at once, the turn ends, and the
hook moves the machine and the session on. Claude Code takes it in from 2.1.301 on, and does nothing with it in a
terminal, where no request waits a limit out. A value you set yourself stays, and `claude-switch auto off` takes out
the one claude-switch wrote. The watch adds it where an older claude-switch didn't.

### What moves with an automatic switch

The same as with a switch you type, see [switch.md](switch.md), except for one thing: Claude Desktop restarts
without asking when the switch goes from one claude.ai account to another. Its Code and Cowork tasks stop with
it. A switch to or from a key leaves Desktop and Chrome alone. Every automatic switch shows a desktop
notification. Remote Control comes back by itself in the sessions that had it, at their prompt or in the middle
of a turn: in tmux, and outside tmux once the claude-switch-remote service is installed. Then every running
session gets `/after-switch`, which tells it the account changed: the session a limit stopped carries on with its
work, wrapped up or cut off, and another sends its last reply again. While a session nothing can reach has
Remote Control on, the machine doesn't go to a better claude.ai account until the one in use runs out, since
nothing could bring Remote Control back there. See [switch.md](switch.md#running-sessions). Remote Control can't
run on a long-lived token at all, so while any session has it on, in tmux too, the machine doesn't go to a better
long-lived token either until the account in use runs out. The sessions that had it then get it back at the next
switch to a claude.ai account. Everything else goes to a long-lived token as to any account: the sessions follow it
at their next request, each on its model, and the ones a limit stopped carry on.

When the session that met the limit runs in Claude Desktop, in its Code tab, the hook runs inside Desktop, and
closing Desktop would end the hook with the session. So the machine moves on, and Desktop stays on its account
for the moment. That session isn't woken: it goes on with the login of Desktop, which only a restart of Desktop
changes. The watch runs outside Desktop. It restarts it on the account of the machine at its next run, within 5
minutes, once none of its Code sessions is in the middle of a turn, and the notification of the switch says so.
Its [Code sessions](desktop.md#the-code-sessions) go along, and the one the limit stopped goes on there by itself.
The watch does the same for a Desktop that didn't close at an automatic switch, or that `desktop.py` couldn't
switch. It tries once for each switch, and a notification says whether Desktop followed.

## What it reads, and from where

| Account | What it reads | From |
|---|---|---|
| claude.ai subscription | The week, the 5-hour window and the weekly limits of models, with their reset times | `https://api.anthropic.com/api/oauth/usage`, the endpoint the `/usage` of Claude Code reads, with the access token of that account. For the account Claude Code is on, Claude Code's own last reading in `~/.claude.json` first, when it's the newer one |
| Long-lived token | The week, the 5-hour window and the weekly limits of models, with their reset times | The `anthropic-ratelimit-unified-*` headers of `https://api.anthropic.com/v1/messages`, answered to a request with the token itself that asks for no output, `max_tokens` 0, of Claude Haiku. The usage endpoint refuses such a token |
| Gateway key | What the key spent, its budget, a temporary increase of it with its end, and when it resets | `<gateway>/key/info`, then `/key/info` at the root of the gateway, with the key itself. LiteLLM answers it, other gateways may not |
| Anthropic API key, key in headers | Nothing | |

A login goes to Anthropic only, never to `ANTHROPIC_BASE_URL`, a long-lived token too, and a key only to its own
gateway. Anthropic doesn't document the usage endpoint and refuses frequent calls, so it's read at most every 4
minutes per account while the watch runs, a full account too, since a limit reset can give it room before its
reset time. `list` and the prompt read it again when the last reading is older than 5 minutes. A long-lived token
is read as often, and each reading counts a few tokens of input against its subscription, about 30 on Claude
Haiku. A limit used up answers `429` with the same headers, which are read too. When the access token of the
account in use ran out, its login is [renewed first](refresh.md#the-account-in-use). The other accounts are left to
the background refresh. A reading that fails keeps what was known. A long-lived token the API refuses, revoked, past
its year or of a plan that ended, is never chosen until a reading takes it again: `claude-switch key renew NAME`
gives it a new one.

## What list shows

`list` and the prompt have a `LEFT` column:

| `LEFT` | Means |
|---|---|
| `49% until Fri 22:00` | 49% of the week is left, and the week resets on Friday at 22:00 |
| `none until Fri 22:00` | The week is used up until then |
| `17% until Fri 22:00, read 30/12 00:25` | The account can't be read now. This is what it had left when it last was, more than an hour ago |
| `$21.80 until 01/12` | What the gateway budget has left, a temporary increase included, and when it resets |
| `no limit` | The gateway key has no budget |
| `refused until 17:20` | A session met a limit of this account, which waits until then |
| `5-hour limit until 17:20` | With the 5-hour limit counted, its 5 hours are used up until then, while its week still has room |
| `signed out` | It needs a new sign-in, see [refresh.md](refresh.md) |
| `token refused` | The API refused the long-lived token at its last reading: `claude-switch key renew NAME` gives it a new one |
| `not readable` | An Anthropic API key: no API gives out the credit it has left, the Billing page of the Claude Console shows it |
| `-` | Nothing to read: a key in headers only, or no answer |

When an Anthropic API key is among the accounts, a line under the table says so once.

A time today shows as `17:20`, one this week as `Fri 22:00`, one later as `01/12`.

## Turning it on and off

`claude-switch auto on`:

1. adds the hooks and the [wait at a limit](#a-program-that-waits-a-limit-out) to `~/.claude/settings.json`, beside
   your other hooks, once, and the rest of the file stays as it is, with the same care as a
   [key switch](gateway-keys.md#how-settingsjson-is-written). A hook of claude-switch installed elsewhere before, or
   written the way the Windows version writes it, gives way to it. The sessions already open take them in too,
2. starts the `claude-switch-watch` timer,
3. moves the machine to the best account with room right away.

`claude-switch auto off` takes them out and stops the timer. A `settings.json` in a folder you can't write
stops `auto on` before anything changes. `install.sh` installs the timer and starts it again only while automatic
switching is on.

### Groups

Your accounts are in the group `own`. Gateway keys another program keeps can be in a group of their own, `proxy`,
which that program goes to with `claude-switch group use proxy`, see [protocol.md](protocol.md#groups). Automatic
switching goes within the group the machine is on, and each group has its own: `auto`, `auto order`, `order` and
`auto 5-hour` take `--group GROUP`. The hook and the timer stay while it's on in a group. Without `proxy`, nothing of
this shows.

## Files

Beside the accounts, in `~/.claude-accounts`, mode 600 in a folder of mode 700:

| Path | What it holds |
|---|---|
| `.auto` | There while automatic switching is on |
| `.auto-order` | The order of `claude-switch auto order` |
| `.order` | An order of your own, one account file a line |
| `.auto-5-hour` | There while the 5-hour limit counts |
| `.usage/<account>.json` | The last reading of an account |
| `.usage/<account>.refused.json` | Until when the account waits after a session met its limit |
| `.hold` | The account a switch typed with an earlier claude-switch holds, while the 5-hour limit doesn't count |
| `.switched`, `.woken/` | From when the sessions ask the account of the last switch, and when each session was woken |
| `.desktop-left` | There while Claude Desktop is on the account an automatic switch left, until the watch brings it along |
| `.remote.json` | The running sessions of the last switch, until `claude-switch remote` is done with them |
| `.remote-aside.json` | The sessions that had Remote Control on when the machine went to a long-lived token, until the next switch to a claude.ai account |
| `.wake/` | The waiter of each running Claude Code process: what it knows of its session, and the FIFO it waits on |
| `.auto.log` | What the automatic switches did, cut to its last 2000 lines once it passes 1 MB |
| `.group` | The group the machine is on, when it isn't `own` |
| `.last` | The account the machine was on when it left the group, which `group use` goes back to |
| `.groups/proxy/` | The same files of the group `proxy`: `.auto`, `.auto-order`, `.order`, `.auto-5-hour`, `.hold`, `.last` |
| `.flows/` | The sign-ins `login start` leads, an hour after they end at most |
| `.own-model`, `.model-written` | Your own `model` and `modelPicker` of `settings.json`, while claude-switch has others there, and the ones it wrote last |
| `.own-values` | Your own `model` and `modelPicker` as a program that wrote its own in `settings.json` gave them (`own`), until the next switch writes them there or keeps them aside |
| `.anthropic.json` | What each tier of Claude Code resolved to on Anthropic's own accounts, as the last check read it |

Outside it, `~/.claude/keybindings.json` gets `Ctrl+X Ctrl+Q` bound to `/remote-control`, the key that
brings Remote Control back, and `Ctrl+X Ctrl+R` to `/after-switch`, which
`~/.claude/skills/after-switch/SKILL.md` holds, see [switch.md](switch.md#running-sessions).

## Limits

- Claude Code documents that it ignores the exit status of a `StopFailure` hook. The wake through `asyncRewake`
  was checked with Claude Code 2.1.329, and a later version could stop it. The watch still switches then, and a
  session stopped on a limit needs a `continue`.
- The waiter's wake through `asyncRewake` was checked with Claude Code 2.1.341, and with the 2.1.337 of Yep
  Anywhere 0.14.1. A session Yep Anywhere starts with instructions of its own drops the hooks of
  `settings.json`, so it starts no waiter, and one of its sandboxes was not checked.
- The usage endpoint isn't documented. When it changes or refuses, `list` shows `-` and only a limit a session
  meets switches.
- The watch reads the accounts only while a Claude Code session is open, or a program says one is with
  `--open`. Claude Desktop alone, or claude.ai in Chrome, doesn't count.
- A turn under way keeps the account it started on until its next request.
- Vertex and Bedrock are not kinds of account.
