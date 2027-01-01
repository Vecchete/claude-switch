# The protocol

claude-switch answers another program as well as it answers you. Each of its commands takes `--json`, and then
prints one JSON object that a program reads instead of words. This page is the contract, version 1:
what each command answers, the codes of a refusal, and the groups of accounts a program can keep apart.
[protocol.schema.json](protocol.schema.json) is the JSON Schema of every answer.

The same contract can be kept by a switch of another AI tool, so a program can drive them all alike. The last
sections say what is claude-switch's own: its kinds of accounts, the entries of Claude Code it writes, and what a
switch moves besides Claude Code.

## Principles

1. Your commands stay as they are. The protocol is the same commands with `--json`, and `protocol`, `add`,
   `renew`, `use`, `group` and the steps of `login`.
2. With `--json`, the standard output carries exactly one JSON object, on one line, and nothing else. The words
   for people go to the standard error. Nothing is asked and nothing waits for a terminal, whatever the standard
   input is.
3. A secret, a key, a token or the code of a sign-in, comes on the standard input, one line. Never on the command
   line, where the process list and sudo's log keep it, and never printed: a key shows as its prefix, `…` and its
   last 4 characters, `sk-…cdef`.
4. The switch owns its store and its locks. A program never reads or writes the files of the store.
5. Every write to a file of the AI tool keeps its mode, owner and group, follows a symbolic link to the file it
   names, and writes aside then renames.
6. Times are seconds since the epoch, UTC. Percentages are 0 to 100.
7. A command that changes nothing says so, `"changed": false`, and ends well: a program may repeat any call,
   but `add`, which refuses a second time with `exists`, and `login start`, with `in-progress`.

## Answers, exit statuses and refusals

An answer that ends well:

```json
{"protocol": 1, "ok": true, "changed": true, "message": "Switched to work.", "notes": [], "account": {...}}
```

`message` holds the words the command said to a person, `notes` its warnings, one each. A refusal:

```json
{"protocol": 1, "ok": false, "error": {"code": "not-found", "message": "No account called work."}}
```

| Exit status | `ok` | When |
|---|---|---|
| 0 | true | done, or nothing to do |
| 1 | false | refused: `error.code` says why, `error.message` says it to a person |
| 2 | false | a wrong call: a command or an option it doesn't have, `error.code` `usage` |
| 75 | false | busy: another run held the store past the wait, 20 seconds, `error.code` `busy`: try again |

| `error.code` | Means |
|---|---|
| `usage` | the call itself is wrong |
| `busy` | another run holds the store |
| `not-found` | no such account, group, method or sign-in |
| `exists` | that name is taken, or the group keeps that same credential already: `error.account` is the id of its account that keeps it |
| `invalid` | a secret, a field or a name doesn't do: `message` says how |
| `refused` | the vendor or the gateway refused it |
| `not-installed` | the AI tool the switch drives isn't installed |
| `unwritable` | a file of the AI tool can't be written as it must be, and nothing changed |
| `in-progress` | a sign-in of this switch is under way already |
| `expired` | the sign-in took too long |
| `active` | the account is the one in use: switch to another one first |
| `empty` | the group has no account: `group use` changes nothing |
| `signed-out` | the account's sign-in ended: `login start --renew ID` first |
| `unsupported` | the switch doesn't do that |
| `internal` | anything else, which `message` says |

Every command but `protocol` and the steps of a sign-in under way takes the store first, `list` too, since it
saves the login in use and keeps a key no account keeps. A `use` can hold it for more than a minute while claude.ai
in Chrome and Claude Desktop follow, so a `list` meanwhile answers 75 as well: poll `list` until it answers, and
never repeat the `use`.

## Commands

| Command | Reads the standard input | Answers |
|---|---|---|
| `protocol --json` | no | the versions, the switch, what it does, its kinds of accounts and the ways to add one |
| `list --json [--group G \| --all-groups] [--refresh]` | no | the groups and the accounts |
| `use ID [--dry-run] --json` | no | the account the AI tool uses now. With rotation on in its group, rotation off there, which `message` says; with rotation off already, `message` says nothing of it |
| `add --method M --name NAME [--group G] [--field K=V]... [--switch] [--last] [--backup-of ID] --json` | the secret | the account added |
| `renew ID --json` | the new secret | a key or a token with its new secret, its other entries kept |
| `set ID --field K=V... [--dry-run] --json` | no | a gateway key with those fields changed, its secret kept, see [Models](#models) |
| `own --field K=V... [--dry-run] --json` | no | the person's own `model` and rows of `/model`, see [The person's own](#the-persons-own-model-and-rows-own) |
| `login start --method M [--name NAME] [--group G] [--switch] --json` | no | a sign-in under way |
| `login start --renew ID --json` | no | a sign-in again to an account whose sign-in ends |
| `login state FLOW --json` | no | where it stands |
| `login input FLOW --json` | the code | where it stands |
| `login cancel FLOW --json` | no | cancelled |
| `delete ID --json` | no | forgotten here, never revoked at the vendor |
| `rename ID NEW --json` | no | renamed |
| `order [--group G] [ID...] [--dry-run] --json` | no | the order of the group, those accounts first |
| `order --by-kind [KIND...] [--group G] --json` | no | the order by kind, those kinds first, for accounts added later too |
| `backup ID --of ID --json`, `backup ID --none --json` | no | the long-lived token, the backup of that claude.ai account now, or of none |
| `auto [on [--now] [--dry-run] \| off] [--group G] --json` | no | rotation on or off in the group, on at once; `off` answers `changed` false where it was off already |
| `auto 5-hour [on \| off] [--group G] --json` | no | the 5-hour limit counted or not |
| `group --json` | no | the groups |
| `group use G --json` | no | G made the active group |
| `group move ID G --json` | no | the account moved to G, its readings kept |
| `refresh --json` | no | renews the sign-ins that need it, as the switch's own timer does |

`G` is the active group when it's left out. `ID` is an account's `id`, which stays across renames. Its name or its
email do too while one account alone has it. The words of this table are names no account can take, since
`claude-switch NAME` switches. An account named like one is renamed when claude-switch is updated, and a note says
so.

## `protocol`

```json
{"protocol": 1, "ok": true, "changed": false, "message": "...", "notes": [],
 "versions": [1],
 "tool": {"name": "claude-switch", "version": "0123456789abcdef0123456789abcdef01234567", "harness": "claude"},
 "capabilities": ["groups", "copies", "login", "add", "renew", "usage", "auto", "five-hour", "order", "rename",
                  "refresh", "last", "watch-open"],
 "groups": ["own", "proxy"],
 "kinds": [{"id": "claude-ai", "label": "Claude subscription"}, ...],
 "methods": [{"id": "gateway-key", "kind": "gateway-key", "label": "Gateway key",
              "hint": "An LLM gateway such as LiteLLM", "flow": "secret", "groups": ["own", "proxy"],
              "fields": [{"id": "secret", "label": "Key", "type": "secret"},
                         {"id": "base_url", "label": "Gateway URL", "type": "url"}, ...]}, ...]}
```

| Field | Means |
|---|---|
| `versions` | every version of the protocol the switch speaks: a program uses the highest it knows |
| `tool.harness` | the AI tool it drives, `claude` for Claude Code |
| `tool.version` | the commit `install.sh` installed it from, with `-dirty` when that checkout had changes, `unknown` when nothing said |
| `capabilities` | what it does: a program hides what's missing. `copies` says each group keeps a key once, so the same key can be an account of several groups, see [Groups](#groups). `last` says `add --last` is taken: the account ranks after the others of its group until an order names it. `watch-open` says `watch --open` is taken, see [Rotation for sessions of other users](#rotation-for-sessions-of-other-users). `backup` says a long-lived token can back up a claude.ai account, see [`add`](#add). `set`, `owns-models` and `session-models` say what [Models](#models) describes. `auto-now` says `auto on` moves the machine at once, and takes `--now`. `dry-run` says `use`, `auto on`, `order` and `set` take `--dry-run`, see [What an act would do](#what-an-act-would-do-dry-run). `own-values` says `own` is taken, see [The person's own](#the-persons-own-model-and-rows-own). `account-models` says every account has a default model `set` changes, see [`set`](#set). |
| `groups` | the groups it has |
| `kinds[]` | the kinds of its accounts, each with words for people |
| `methods[].flow` | `secret` goes through `add`, the secret on the standard input. `code` goes through `login`: a link to open, then the code it shows. `device` goes through `login` too: a code to type on the vendor's page |
| `methods[].groups` | the groups the method adds to |
| `methods[].fields[]` | what `add` takes: `secret` on the standard input, the others as `--field ID=VALUE`. A field with `prefix` must start with it, one with `optional` may be left out, one with `groups` goes in those groups only |

`protocol` answers even where the AI tool isn't installed, and while another run holds the store.

## `list`

```json
{"protocol": 1, "ok": true, "changed": false, "message": "3 accounts.", "notes": [],
 "group": "own", "read_at": 1797000000,
 "groups": [{"name": "own", "active": true, "auto": true, "five_hour": true, "order": "own", "accounts": 3,
             "waiting": null},
            {"name": "proxy", "active": false, "auto": false, "five_hour": false, "order": "kind", "accounts": 1,
             "waiting": null}],
 "active": "3f2a9c1e0b7d", "held": null,
 "accounts": [
   {"id": "3f2a9c1e0b7d", "name": "work", "group": "own", "kind": "claude-ai", "position": 1,
    "title": "Max", "detail": "me@example.com", "logo": "claude",
    "active": true, "held": false, "room": true, "state": "ok", "until": null, "words": "64% left until Fri 22:00",
    "limits": [{"id": "five_hour", "label": "5-hour limit", "used": 31.0, "resets_at": 1797010000},
               {"id": "weekly", "label": "Weekly limit", "used": 36.0, "resets_at": 1797300000}],
    "budget": null,
    "reading": {"at": 1796999900, "source": "endpoint", "error": null},
    "facts": [{"label": "Sign-in ends", "at": 1799000000}],
    "removable": false, "renamable": true}]}
```

| Field | Means |
|---|---|
| `group` | the active group, or the one `--group` asked for |
| `groups[]` | every group, with `auto` when rotation is on, `five_hour` when the 5-hour limit counts, `order`, `own` for an order of the accounts, which an [add](#add) makes too, or `kind`, how many `accounts` it has, and `waiting`: `""` while rotation is on and none of its accounts has room, the machine then staying where it is, else null, see [Models](#models) |
| `active` | the id of the account the AI tool uses now, or null |
| `held` | the account a switch by hand an earlier claude-switch made holds while rotation is on, or null: a switch by hand turns rotation off in its group now, `use` too |
| `accounts[]` | the accounts of the group asked, or of every group with `--all-groups`, each group in its order |
| `.position` | 1 for the first in the order of its group |
| `.last` | added with `add --last`, a fallback: it ranks after the other accounts of its group, whatever their kinds, until an order names it |
| `.backup_of` | the id of the claude.ai account a long-lived token backs up, else null |
| `.backup_dropped` | the link to a claude.ai account the switch took from a long-lived token another account made: `of` that account's id, `name` the name it has now, else the one it had then, and `at` since when. Null otherwise, and once the token backs up an account again, or none |
| `.title`, `.detail` | what a person reads: the plan or the kind, then an email, a masked key, a host |
| `.logo` | a mark to draw: `claude`, `anthropic`, `gateway` |
| `.room` | it could take requests now |
| `.state` | `ok`. `no-room`: a limit or a budget is used up until `until`. `refused`: a session met a limit there, until `until`. `signed-out`. `token-refused`: the vendor refused a long-lived token. `unreadable`: what it has left can't be read, as of an Anthropic API key. `unknown`: not read yet |
| `.words` | the switch's own words for the state, 8 at most |
| `.limits[]` | each limit with the share used and its reset, in the order to show them. `used` is null once its reset passed |
| `.budget` | the spend of a gateway key, its budget, null when it has none, its currency and its reset. `max` is what it may spend now: a temporary increase its gateway gives counts in it while it lasts, `increase` of it until `increase_ends_at`, else 0 and null |
| `.models` | the models its default can be: for a claude.ai account, a long-lived token, an Anthropic API key and a gateway key that names no model, which takes Claude Code's own names, the aliases of `/model`, `opus`, `sonnet`, `haiku` and `fable`, then the versions Claude Code was seen asking Anthropic for, `claude-opus-5-5`; else the names of a gateway key, its `models` when [`set`](#models) gave them, else the model names it has |
| `.default_model` | the model a session opened while the account is in use starts with, a gateway key's `default_model` or the one [`set`](#models) gave any other account, null without one |
| `.starts` | the model a session opened there starts with now: its default, else the person's own, else Claude Code's own default, an alias under the model it resolves to there, a gateway key's name for its tier or the version Claude Code was seen asking Anthropic for. Left out where that isn't known |
| `.reading` | when the limits were read, from where, and the last error |
| `.facts[]` | details, each with `value`, text, or `at`, a moment: `Sign-in ends` of a claude.ai account, `Valid until` of a long-lived token, a year after claude-switch kept it, or after its file last changed for one an older claude-switch kept, `Gateway` of a gateway key |

`--refresh` reads the accounts again first, the ones whose last reading is older than 5 minutes, and before that
[renews the login in use](refresh.md#the-account-in-use) when its access token ran out. Without it `list` answers from
the readings kept, and reads nothing.

## `add`

`add` keeps a credential the standard input gives:

```bash
printf '%s\n' "$KEY" | claude-switch add --method gateway-key --name team --field base_url=https://gw.example --json
```

It refuses a second account with the same credential in the same group, `exists`, naming the account of that group
that keeps it. The other group may keep the same key: each group keeps it once, as an account of its own. It
switches to the new account with `--switch` alone.

The new account goes to the end of the order of its group: the accounts there keep the order rotation takes them in
at that moment, which is the group's own order from then on, so its `order` is `own`. It names every account then,
the ones added `--last` too, and the new one is behind them. It stays `kind` for the first account of a group, for
one added `--last`, and where the person chose the kinds, which rank the new account too, see
[auto.md](auto.md#where-a-new-account-goes). With rotation on in the active group, and the account added there, the
accounts are ranked at once, and the machine goes to the new one only when none before it has room. The same holds
for an account `login start` signs in that wasn't kept yet, and for one `group move` brings to a group.

With `--last` the account is a fallback: it ranks after the other accounts of its group, whatever their kinds, so
rotation goes to it only once they have no room, and the add moves the machine to it only then. A program adds a
key of its own to the person's accounts this way, a copy of its LLM proxy key in `own` for instance. It ranks there
until an order names it: the person's own, `order ID...` or a move in claude-switch's list, which puts it where they
put it, or the one the next add without `--last` makes, which keeps it where it stands and puts the new account
behind it. `list` says so in `.last`.

Several such accounts stand among themselves in the order they were added, which the file of each keeps in
`added_at`, in milliseconds. One kept before that was written comes first among them. `add --last` makes no order
of its group and is put into none. While no order names them, an account claude-switch keeps because it found it in
use ranks before them.

With `--backup-of ID` a long-lived token is the backup of the claude.ai account ID, a login of the same
subscription: it ranks right after that account, rotation takes it in the account's place while the account can't
sign in, and a limit either one meets, or a reading that shows it used up, holds for both. `backup ID --of ID` does
the same for a token kept already, and `backup ID --none` ends it. Anything but a long-lived token backing up a
claude.ai account is refused, `invalid`. `list` gives the account's id in `.backup_of`. Once the account signs in
again, through `login start --renew` too, the machine leaves the token for it, with rotation on or off. A token the
Anthropic API says belongs to another organization than the account's is refused, `invalid`, and not kept:
`claude setup-token` made it signed in as another account. One the API names no organization for is kept, with a
note, and checked at its first reading, as a link kept before the check is: `list --refresh` takes away a link of
another organization, with a note. From then on `list` says it in the token's `.backup_dropped`, until `backup ID
--of ID` links the token again or `backup ID --none` says it backs up none, which answers `changed` then. See
[auto.md](auto.md#a-long-lived-token-as-a-backup).

## Rotation for sessions of other users

Rotation checks every 5 minutes, `claude-switch watch`, only while a Claude Code session of the user it runs as is
open: it reads `~/.claude/sessions`, and the waiters of `~/.claude-accounts/.wake`. With none open the watch only
brings the hooks of claude-switch in `~/.claude/settings.json` up to date. A program that runs Claude Code sessions
for that person as other users, whose records the person can't read, says one is open instead:
`claude-switch watch --open`, run as the person, every 5 minutes while such a session runs. The rest goes as the
timer's watch: nothing without rotation on, else the best account with room. It takes no other option, `usage`
otherwise.

## Models

Each gateway key can have a model of its own, its default, and the models it serves. A default is the model new
sessions start on while the machine is on that account, nothing else. Through every switch, by rotation or by hand,
each running session keeps the model it runs, under the account's name for it.

### `set`

```bash
claude-switch set team --field default_model=openai/gpt-6.2-sol \
    --field 'models=["openai/gpt-6.2-sol", "vertex_ai/claude-opus-5-5"]' --json
```

`set ID --field K=V...` changes what the gateway key `ID` holds besides its secret, and answers the account as
`use` does. An empty value takes a field away, and nothing to change answers `"changed": false`. It takes:

- every model name `add` takes: `default_model`, the model new sessions start on while the key is in use, the
  names of the tiers and the rest, see [What is claude-switch's own](#what-is-claude-switchs-own). `model` is
  `ANTHROPIC_MODEL`, which Claude Code ranks before everything but `--model` and `/model`, so a key that has it
  serves that model alone.
- `models`, a JSON array of the names of the models the key serves, `["openai/gpt-6.2-sol"]`.
- `model_picker`, the rows of the `/model` picker the key shows, as the value of `modelPicker` in `settings.json`:
  `{"options": [{"model": "openai/gpt-6.2-sol", "label": "GPT-6.2 Sol", "description": "..."}]}`.

It refuses the secret, `base_url`, `auth` and `custom_headers`, `invalid`. On an account that is no gateway key, a
claude.ai account, a long-lived token or an Anthropic API key, it takes `default_model` alone, which `protocol`
announces as `account-models`: the model a session opened while that account is in use starts with, a switch to it
writes, and a `/model` picked there becomes, as on a gateway key. It never moves a running session.
`add` takes `models` and `model_picker` too, and `protocol` lists both in the fields of `gateway-key`, of type
`json`.

The key in use has the new values in `settings.json` at once. With rotation on in the group the machine is on, the
machine first goes where rotation goes, see [Rotation and models](#rotation-and-models-session-models). Then, with
the machine on that key, its rows of the picker go in `settings.json`, and its default model when that one changed,
rotation on or off: new sessions start on it, and no running session moves to it. Otherwise the model stays as it
is: another key's default model counts from a switch to it on.

### What claude-switch owns, `owns-models`

- A key of `proxy` owns the model names `add` or `set` gave it, besides its token, URL and headers: a switch to it
  writes them, a switch to a key without them empties them, and they are saved to it when they change in
  `settings.json`. A key of `proxy` without any stays as it was, its model names the other program's.
- While a key is in use, claude-switch owns the `model` and the `modelPicker` of `settings.json`, which Claude Code
  ranks before `ANTHROPIC_DEFAULT_MODEL`: a switch, by hand or by rotation, writes the default model of a gateway
  key that has one, and a gateway key's `model_picker` is its `modelPicker`. A key without rows takes `modelPicker`
  out.
- It starts owning them at the first switch to a key that has a `default_model` or a `model_picker`, or at a `set`
  that gives the key in use one of them. What `settings.json` holds then is the person's own, kept aside and put
  back once a switch goes to an account of theirs again.
- A `model` or a `modelPicker` that changes in `settings.json` meanwhile, `/model` for instance, becomes the
  `default_model` or the `model_picker` of the gateway key in use, and on any other account the person's own.
- A program that wrote `model` or `modelPicker` itself gives the person's own with `own` before it gives a key those
  fields, so that its values are never kept aside as the person's: see below.

### The person's own model and rows, `own`

A switch can come before the program's first `set`, the watch's or the hook's: taking its values out of
`settings.json` first can't guarantee it. So the program gives the person's own instead, `own --field model=NAME
--field model_picker=JSON`, an empty value for none. Values given take the place of those kept aside. Where none are
kept yet, they count as the person's from then on, in place of what `settings.json` holds, unless it holds another
value by then than at `own`, a `/model` of the person's: the next switch writes them there, or keeps them aside.
`own` writes nothing in `settings.json`, refuses another field `invalid`, and keeps nothing with `--dry-run`. Its
answer, whose `changed` is false when claude-switch kept these already:

```json
{"protocol": 1, "ok": true, "changed": true, "message": "claude-switch keeps these as your own.", "notes": [],
 "own": {"model": "opus", "model_picker": null}}
```

`own` gives the person's own model and rows as claude-switch holds them then, null for none. A switch to an account
of the person's, by rotation or by hand, puts them back, the ones given included.

### Rotation and models, `session-models`

- Rotation goes to the first account with room in the order of its group, whatever models it serves, and back to an
  earlier one once that one has room again. `auto on`, a new order and `group use` with rotation on move the machine
  at once, as the checks every 5 minutes and the hook do. Where the machine stays, nothing changes.
- A move writes what a switch by hand there writes: a session opened from then on starts with the default of the
  account it goes to, a gateway key's `default_model` or the one `set` gave any other account, else the person's own
  `model`, else Claude Code's own default,
  `opus` on every plan and on the Anthropic API, which claude-switch writes nowhere, as a `model` of `settings.json`
  would go before an Enterprise organization's default model.
- Each running session keeps its model, at its version, through every switch, see
  [The running sessions](#the-running-sessions).
- Two names are one model at one version once these are set aside: the route of a gateway before the last `/`, an
  `@...` or a `:...` after it, a date, `20261101` or `2026-11-01`, a revision, `v1`, and `[1m]`. Then their words
  and their version numbers must agree: `vertex_ai/claude-opus-5-5` is `claude-opus-5-5`, and neither is
  `claude-opus-5-6`.
- An alias of Claude Code is what it resolves to on each account: on a gateway key, its name for that tier,
  `ANTHROPIC_DEFAULT_OPUS_MODEL` for `opus`; on a claude.ai account, a long-lived token or an Anthropic API key, the
  model Claude Code asked Anthropic for, which claude-switch reads in the transcripts of the running sessions at
  each check, the newest of each tier.
- A gateway key serves a model of Anthropic's when it has a name for that tier at that version, or lists one in
  `models`, and names a Haiku, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, for Claude Code's background work. A key that names
  no model at all takes Claude Code's own names, and serves Anthropic's models as an Anthropic API key does. Any
  other model, a key serves when its names hold it. A claude.ai account serves every model of Anthropic's,
  under Anthropic's own name.
- When none of its accounts has room, the machine stays where it is, `groups[].waiting` of `list` is `""`, and a
  notification says so once a day, with the first account to have room again.

### The running sessions

A running session keeps its model, whatever `settings.json` says, and keeps it through every switch, by rotation or
by hand: where the account it goes to gives that model another name, claude-switch types `/model` and that name in
each running session it reaches, at its empty prompt. That name is the alias of its tier where the account resolves
that alias to the same version, else the account's own name for that version: Anthropic's, `claude-opus-5-5`, on a
claude.ai account whose `opus` is newer, or that hasn't been seen there yet. A session on a model the account doesn't
serve, a gateway's GPT on a claude.ai account or a version the account doesn't run, gets nothing typed, and stops at
its next request. No choice moves a running session to the model new sessions start on: a default, set or changed,
is theirs alone. [switch.md](switch.md#a-new-default) says which session it reaches and how.

### What an act would do, `dry-run`

```bash
claude-switch use team --dry-run --json
```

```json
{"protocol": 1, "ok": true, "changed": false, "message": "", "notes": [], "account": {...},
 "would": {"account": "k7f3a9", "model": "openai/gpt-6.2-sol", "sessions": [
   {"name": "tests", "where": "terminal", "reached": true, "from": "claude-opus-5-5", "to": "opus",
    "stops": false},
   {"name": "/work/api", "where": "yep-anywhere", "reached": false, "from": "claude-fable-5-2", "to": null,
    "stops": true}]}}
```

`use`, `auto on`, `order` and `set` take `--dry-run` with `--json`: the act runs on a copy of the accounts and of
Claude Code's files, which goes, and nothing changes. The answer is the act's, with `"changed": false`, its notes,
and `would`:

- `account`, the id of the account the machine would be on, `model`, the model new sessions would start on, null
  for Claude Code's own default.
- `sessions`, each running session: its name, `where` it runs, `terminal`, or `yep-anywhere` for a session Claude
  Code keeps no record of, `reached`, whether claude-switch would type `/model` there, the model it runs, `from`,
  null when nothing tells, the account's name for that same model it would move to, `to`, null where it would
  stay, never the model new sessions start on, and `stops`, true where the account doesn't serve that model, so the
  session stops at its next request, false where it goes on and where `from` is null. claude-switch never reaches a
  session of Yep Anywhere: the program that runs it may move it, else its next request on a model the account
  doesn't serve fails.

A refusal is the act's own, `not-found` for an account that doesn't exist for instance, and a store another run holds
answers 75. The copy has the readings claude-switch has: the Anthropic API isn't asked during a dry run.

## `login`

`login start` signs in a new account away from the one in use, in a folder of the AI tool of its own, so the login
in use is never touched, logged out or revoked. It answers at once: a worker of its own leads the AI tool's own
sign-in and lives on after the call.

```json
{"protocol": 1, "ok": true, "changed": true, "message": "...", "notes": [],
 "flow": {"id": "5f2a9c1e0b7d4e33", "method": "claude-ai", "state": "enter-code",
          "url": "https://claude.ai/oauth/authorize?...", "code": null, "expires_at": 1797000900,
          "words": "Open the link, sign in, then give the code it shows.", "account": null}}
```

| `flow.state` | A program shows | Next |
|---|---|---|
| `starting` | that it starts | `login state` again |
| `enter-code` | the link to open and a field for the code | `login input`, the code on the standard input |
| `device-code` | the link and `code`, to type on the vendor's page | `login state` until it ends |
| `working` | that it signs in | `login state` again |
| `done` | the account kept, `account` its id | |
| `failed` | `words`, the AI tool's own when it said why | another `login start` |
| `cancelled`, `expired` | that it ended | |

One sign-in at a time, `in-progress` otherwise. A sign-in ends after 15 minutes, `expired`. The code goes in a file
only the user can read until the sign-in takes it, and in no other.

## Groups

The accounts are in groups, and the machine is on an account of one of them, the active group, where rotation
goes. A program keeps accounts of its own apart from yours that way, and goes from one group to the other without
changing either.

- An account is in one group. `add --group` and `login start --group` choose it, the active group when it's left
  out. `group move` moves one, with its readings.
- Each group keeps a key once, so the same key can be an account of both groups, each with its own id, its own
  readings and the entries its group owns. `add`, `group move` and the keeping of a key no account keeps refuse a
  key only where the group keeps it already, `exists`. `delete` of one leaves the other, and `renew` renews the
  one it names. A sign-in is kept once, in all the groups: its refresh token changes at each renewal, so a second
  copy would hold a stale one.
- The key in use is the account of the active group that keeps it, never one of the other group: a switch,
  the saving of entries changed by hand and `held` go to that account alone.
- A group exists once an account or a setting names it: `add`, `login start`, `auto`, `order` or `group move`.
- `group use G` makes G active, on its first account with room when rotation is on in G, else on the account the
  machine was on when it left G, else on the first in the order of G. A G without an account is refused, `empty`, and nothing
  changes: the files of the AI tool would keep an account of the other group, which its next switch would save
  with what another program wrote.
- `use ID` of an account of another group makes that group active.
- Leaving a group saves the entries of its account in use first, those the group owns.
- Values the person set of those entries on a claude.ai account, a model name for instance, are kept aside when the
  machine goes to a key, of either group, and put back once no key is in use again. An entry they didn't have
  stays `""`, which Claude Code takes as unset.
- A credential another program wrote that no account of the active group keeps is kept in the active group, with
  what that group owns of it, even when the other group keeps it. So a key in use that `group move` takes out of
  the active group is kept there again, and a note names it: `group use` then puts the machine on the group it
  went to.

### The groups of claude-switch

| Group | What it keeps | The entries of `settings.json` a key of it owns |
|---|---|---|
| `own` | your accounts: claude.ai accounts, long-lived tokens, Anthropic API keys, gateway keys | every entry of [a gateway key](gateway-keys.md#what-a-key-holds), the claude.ai login |
| `proxy` | gateway keys another program keeps | `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_CUSTOM_HEADERS`, and the model names `add` or `set` gave the key |

A switch to an account of `proxy`, the saving of its entries and the keeping of a key no account keeps touch only
the entries `proxy` owns: the model names in `settings.json` stay as the other program wrote them, unless `add` or
`set` gave the key its own, see [Models](#models). Before
there were groups, every account was in `own`, and stays there, a key another program wrote included, which that
program adds to `proxy` too.

So that neither side empties what the other just wrote, a program that writes the model names of `proxy` moves
the machine this way:

- to `proxy`: `group use proxy` first, which empties what `own` owns and puts the key of `proxy` in, then the
  program writes its model names;
- back to `own`: the program empties the model names it wrote first, then `group use own` puts the entries of
  the account of `own` back.

`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` is set to `1` while a key is kept, never over a value set already. A program
that sets it too leaves it set.

## What is claude-switch's own

The kinds of its accounts, and the ways to add each:

| Method | Kind | Flow | Groups | Fields |
|---|---|---|---|---|
| `claude-ai` | a Claude subscription, signed in on claude.ai | `code` | `own` | none |
| `long-lived-token` | the token `claude setup-token` prints | `secret` | `own` | the secret, which starts with `sk-ant-oat` |
| `api-key` | an Anthropic API key: of a person, `sk-ant-usr`, of a service account, `sk-ant-svc`, or of a workspace, `sk-ant-api`, the legacy kind | `secret` | `own` | the secret, which starts with `sk-ant-`. A long-lived token and an Admin API key, `sk-ant-admin`, are refused |
| `gateway-key` | a key of an LLM gateway such as LiteLLM | `secret` | `own`, `proxy` | the secret and `base_url`, then, optional, `auth`, `bearer` or `x-api-key`, `custom_headers`, each model name, named after its variable without `ANTHROPIC_`, in lower case: `model`, `small_fast_model`, `default_model`, `default_sonnet_model`, `default_sonnet_model_name`, ..., `claude_code_auto_mode_model`, and `models` and `model_picker`, see [Models](#models) |

`claude-switch key add` stays for people: it asks for the token on a terminal. Both keep a key the same way.

Claude Code signed in with a long-lived token in `~/.claude/.credentials.json`, a login without a refresh token, has
no account of claude.ai: claude-switch keeps that token as a `long-lived-token`, the account in use, and a note says
so. A switch to it later puts it back there. A switch never writes over a login there that no account keeps: it
refuses, `unwritable`.

A `use` of a long-lived token puts it in `~/.claude/.credentials.json` as the login, as for a claude.ai account,
and empties `CLAUDE_CODE_OAUTH_TOKEN` in `settings.json`. So the sessions that read `.credentials.json` follow it, as
they follow a switch between claude.ai accounts, also the ones a sandbox that copied `settings.json` once starts
after it. A session that binds the file at its start keeps the file it bound: the switch puts a new file in place, as
Claude Code's own renewal does, so that session follows once it starts again or its runner binds the new file.

The id of a claude.ai account comes from its account and its organization, so it's the same when the account is
signed in again after a `delete`. A key gets a random one when it's added.

A `use` of a claude.ai account moves claude.ai in Chrome and Claude Desktop with it, when their companions are
installed, as [a switch](switch.md) does. Under `--json` nobody answers the question about an open Desktop, so it
restarts, as on a switch claude-switch makes by itself. The answer comes once Claude Code's own files are switched;
Remote Control comes back in the sessions in the background after it, and a note names the sessions where nothing
can bring it back. What didn't follow is in `notes` too.

The sign-in of `login start` runs Claude Code's own, `claude auth login`, on a terminal of its own, wide enough
that its link is one line, with no display and a browser that opens nothing: the link is opened wherever the person
is. Once the account is kept, claude.ai in Chrome goes back to the account in use, as `claude-switch login` does,
so a page of claude.ai open there may reload. Claude Code sets no time limit of its own to the code: 2.1.340 still
took one after 14 minutes and a half.

## Versions

- A field may come in version 1 that this page doesn't name: a program ignores it.
- A field taken out or that comes to mean something else makes version 2. A switch keeps answering version 1 for
  a year after it speaks 2.
- [protocol.schema.json](protocol.schema.json) describes every answer, and `tests/test-protocol.py` checks each
  answer of claude-switch against it.
