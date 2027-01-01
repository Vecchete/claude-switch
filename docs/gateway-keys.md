# Gateway keys

Claude Code can reach Claude through an LLM gateway such as LiteLLM instead of a claude.ai login. The
key, the URL and the model names of the gateway go in the `env` of `~/.claude/settings.json`, and Claude
Code takes that key before the claude.ai login. claude-switch keeps such a key as an account, so a
switch moves between gateway keys and claude.ai accounts the same way. It keeps a
[long-lived token](#a-long-lived-token) of a subscription, which `claude setup-token` prints, the same way too,
and a switch makes that token the login.

## What a key holds

A gateway key account is the set of these entries of the `env`:

| Entry | What it is |
|---|---|
| `ANTHROPIC_AUTH_TOKEN` | The token, sent as `Authorization: Bearer` |
| `ANTHROPIC_API_KEY` | A token sent as `X-Api-Key` instead, a Claude Console API key for instance |
| `ANTHROPIC_BASE_URL` | The URL of the gateway |
| `ANTHROPIC_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL` | The models the gateway serves |
| `ANTHROPIC_DEFAULT_MODEL` | The model new sessions start on |
| `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_FABLE_MODEL` | What the aliases `haiku`, `sonnet`, `opus` and `fable` mean on that gateway |
| The same four with `_NAME`, `_DESCRIPTION` and `_SUPPORTED_CAPABILITIES` | What the `/model` picker shows of each |
| `ANTHROPIC_CUSTOM_MODEL_OPTION`, with its `_NAME`, `_DESCRIPTION` and `_SUPPORTED_CAPABILITIES` | One more model in the `/model` picker |
| `CLAUDE_CODE_AUTO_MODE_MODEL` | The model of auto mode's checks |
| `ANTHROPIC_CUSTOM_HEADERS` | Headers, for a gateway that takes its key in a header |
| `CLAUDE_CODE_OAUTH_TOKEN` | A long-lived token of a subscription, alone, see [A long-lived token](#a-long-lived-token) |

The other entries of `env` and the rest of `settings.json` are yours, not the key's, and a switch leaves
them alone. Each key is one file, `~/.claude-accounts/key_<name>.json`, mode 600. The model names are every one
Claude Code reads, as its [environment variables](https://code.claude.com/docs/en/env-vars) list them.

A key can also hold the models it serves, and its rows of the `/model` picker, which a switch to it writes as the
`modelPicker` of `settings.json`. `ANTHROPIC_DEFAULT_MODEL` is its default model: a switch to the key by hand starts
it. `claude-switch set NAME --field ID=VALUE` changes them, see [docs/protocol.md](protocol.md#models).

A key another program keeps can be in the group `proxy` instead, where it owns its token, its URL, its headers and
the model names `add` or `set` gave it, and the other model names stay the program's. See
[docs/protocol.md](protocol.md#groups).

## Saving a key

`key import` saves the key `settings.json` holds now:

```bash
claude-switch key import work-gw
```

`key add` saves another one. It asks for the token on the terminal, where it shows as you type or paste it,
or reads it from the standard input. It never takes it from the command line, where the shell history and
the process list would keep it:

```bash
claude-switch key add team-gw --like work-gw
claude-switch key add other-gw --base-url https://gw.example --env ANTHROPIC_DEFAULT_SONNET_MODEL=claude-sonnet
claude-switch key add console --api-key
pass show llm/ci-gw | claude-switch key add ci-gw --like work-gw
```

| Option | What it does |
|---|---|
| `--like KEY` | Takes the URL, the model names and the headers of the key `KEY`. The token goes in the same variable as the token of `KEY`. |
| `--api-key` | Puts the token in `ANTHROPIC_API_KEY`, sent as `X-Api-Key`, instead of `ANTHROPIC_AUTH_TOKEN`. A Claude Console API key needs it. |
| `--base-url URL` | Sets `ANTHROPIC_BASE_URL`. |
| `--env VAR=VALUE` | Sets another entry of the table above. Repeat it for more entries. |

A gateway that takes its key in `ANTHROPIC_CUSTOM_HEADERS` is saved with `key import`, since `key add`
asks for a token.

The Claude Console creates an API key for a person, `sk-ant-usr-...`, for a service account, `sk-ant-svc-...`, or for
a workspace, `sk-ant-api03-...`, the legacy kind. All three are Anthropic API keys here. A key of the first two kinds
can be scoped to the whole organization instead of one workspace, and then the API answers nothing until each request
names a workspace. Give such a key the ID of one, which the Workspaces page of the Console shows:

```bash
claude-switch key add console --api-key --env 'ANTHROPIC_CUSTOM_HEADERS=anthropic-workspace-id: wrkspc_...'
```

The prompt saves a key too. `claude-switch`, then `a`, asks for the kind of account:

```text
   s) A subscription, signed in with the browser
   k) An API key or a gateway key

Which kind of account? k
Name of the key: console
Gateway URL (Enter for the Anthropic API):
Switch to it once it's added? [y/N]
Gateway key for console:
```

An empty URL keeps an Anthropic API key, as `key add NAME --api-key` does, and a URL keeps a gateway key, as
`key add NAME --base-url URL` does. The name is checked before the URL is asked, and a URL must start with
`https://` or `http://`. Yes to `Switch to it once it's added?` switches to the key once it's kept, as
`key add NAME --switch` does. Without it the machine stays on its account, and
[automatic switching](auto.md#an-account-you-add), when it's on, goes to the new key only once no account before
it has room: a key you add [goes to the end of the order](auto.md#where-a-new-account-goes), so adding one bills
nothing by itself.

`key renew NAME` gives a key a new token, asked the same way, in the variable its token was in. Its URL
and model names stay. When the key is the active one, `settings.json` gets the new token too.

`key remove NAME` forgets a key. When it's the active one, its entries are emptied in `settings.json`
first, so Claude Code uses the claude.ai login again. `claude-switch delete NAME`, or `d` in the prompt,
does the same, and takes the key's readings with it.

## A long-lived token

`claude setup-token` signs in a Pro, Max, Ultra, Team or Enterprise subscription in the browser and prints a
token that lasts a year, `sk-ant-oat01-...`, for a machine where no browser can sign in, CI or a dev container
for instance. Claude Code takes it from `CLAUDE_CODE_OAUTH_TOKEN`, after a gateway token, an API key and
`apiKeyHelper`, and before the claude.ai login, see
[Claude Code's authentication](https://code.claude.com/docs/en/authentication#generate-a-long-lived-token).
claude-switch keeps it as a key whose one entry is `CLAUDE_CODE_OAUTH_TOKEN`:

```bash
claude setup-token                     # prints the token, in the browser of a machine that has one
claude-switch key add ci               # paste it: sk-ant-oat01-... is known as a long-lived token
pass show claude/ci | claude-switch key add ci2 --token
claude-switch ci                       # switch to it
```

A token that starts with `sk-ant-oat` is a long-lived token, and `--token` takes any other as one. It goes
to the Anthropic API as it is, so `--like`, `--base-url`, `--api-key` and `--env` are refused with it, and a
gateway key never takes it with `key renew`. In the prompt, `a` then `t` asks for one. `key renew NAME` gives it
a new token, `key remove NAME` forgets it, and `list` shows it as `token`, with `long-lived token` in place of an
email. Its `UNTIL` is the day it stops being valid: a year after claude-switch kept it, since nothing reads the
date from the token, so a token made earlier ends earlier. `key renew` gives a new token a new year. A token an
older claude-switch kept, without that day, gets a year from the last change of its file: it was written when the
token was kept and only changed after, so that's the latest the day can be.

A switch to it puts the token in `~/.claude/.credentials.json` as the login, in place of the claude.ai one, which
is saved to its account first. It goes there as a login without a refresh token: the token as the access token, a
year ahead, for inference only. It names the plan of the account the token
[backs up](auto.md#a-long-lived-token-as-a-backup), or of another account of its organization kept here, since Claude
Code's own default model is Opus on every plan and Sonnet where the login names none. A token whose account isn't kept
here names none: set your own `model` there. `~/.claude.json` names no claude.ai account then. The gateway entries of
`settings.json` are emptied, `CLAUDE_CODE_OAUTH_TOKEN` too, so nothing there goes before it. So the sessions that
read `.credentials.json` follow the switch, as they follow a switch between claude.ai accounts: one that runs at its
next request, and the ones a sandbox starts after the switch, also a sandbox that copied `settings.json` once, as Yep
Anywhere's does. A session that binds the file at its start, as Yep Anywhere's sandbox does, keeps the file it bound:
the switch puts a new file in place, as Claude Code's own renewal does, so that session follows once it starts again
or its runner binds the new file. `claude auth status` says `claude.ai` while the token is in use, checked with
Claude Code 2.1.340. A switch away puts the login of the other account in its place, and the token stays kept.

`key remove NAME` and `delete NAME` refuse the token Claude Code is signed in with, since the next run would keep
it again: switch to another account first. A token can back up the claude.ai account of its subscription, to take
its place while it can't sign in: `claude-switch backup NAME --of ACCOUNT`, or `key add NAME --backup-of ACCOUNT`
at once, see [auto.md](auto.md#a-long-lived-token-as-a-backup). A token another program writes in `settings.json`,
or an older claude-switch did, is still the account in use, and a switch to it moves it to the login.

What it has left is read from the `anthropic-ratelimit-unified-*` headers the Anthropic API answers with, since
the usage endpoint refuses such a token: a request with the token that asks for no output, which counts a few
tokens of input against its subscription. See [auto.md](auto.md#what-it-reads-and-from-where). It ranks as the
plan it was made on, Ultra or Max, never as a key.

Remote Control can't run on a long-lived token: the token can't start it, `/remote-control` needs the claude.ai
login. A session that has Remote Control on loses it some hours after the switch to the token, and claude-switch
brings it back there at the next switch to a claude.ai account, see [switch.md](switch.md#running-sessions). The
Claude app doesn't reach the session in between, so [automatic switching](auto.md) doesn't go to a better
long-lived token while a session has Remote Control on, until the account in use runs out. Its claude.ai
connectors don't load either. MCP servers of your own do.

The rest of a switch to a token is the one to any account: the running sessions go on with the token at their next
request, each on its model, and a session a usage limit stopped carries on with its work, however long ago it stopped,
see [switch.md](switch.md#the-last-reply-again).

Claude Code can also be signed in with a long-lived token in `~/.claude/.credentials.json`, as the login itself:
one without a refresh token. That token is no claude.ai account's login, even where `~/.claude.json` still names
an account, so claude-switch keeps it as a long-lived token, named `long-lived token`, and says so once. It's the
account in use while Claude Code is signed in with it, and a switch to it later puts it back there. A switch to a
claude.ai account writes its own login over the token there, which is why it's kept first. A login
there that no account keeps, and that claude-switch can't name, stops the switch instead:

```text
claude-switch: ~/.claude/.credentials.json holds a login no account keeps, which the switch would lose, nothing changed.
```

## Switching

```bash
claude-switch team-gw     # to a key
claude-switch personal    # to a claude.ai account
```

A switch to a key empties the gateway entries of `settings.json`, then puts in the ones of the key. A
switch to a claude.ai account switches the login, then empties the gateway entries, so Claude Code uses
the login again. claude.ai in Chrome and Claude Desktop stay on their account in both cases, and the
background refresh skips keys. A machine without gateway keys never gets `settings.json` rewritten.

The entries stay in `settings.json` as `""` rather than being taken out. Claude Code takes a change of
`env` into its running sessions, but a variable that is taken out stays set in a running session, so a
session started on a key would go on with it. Claude Code takes `""` as unset, so running sessions leave
the gateway too, and new sessions start on the login. `""` also cancels the same variable exported in
the shell.

Values of your own come back. A model name you set in `settings.json` on a claude.ai account, an
`ANTHROPIC_MODEL` for instance, is kept aside at the switch to a key, in `~/.claude-accounts/.own-env`, and
put back once no key is in use again: at a switch to a claude.ai account, or when the key in use is removed.
An entry you didn't have stays `""`. A switch from a key to another key keeps them aside, and a value you
change while a key is in use goes to that key.

Your `model` and `modelPicker` come back too. A switch by hand to a gateway key with a default model writes that
model as the `model` of `settings.json`, which Claude Code ranks before `ANTHROPIC_DEFAULT_MODEL`, and its rows
of the picker as the `modelPicker`; a key without rows takes `modelPicker` out. Automatic switching writes the
same, see [auto.md](auto.md#the-model-of-each-session): the default model is what new sessions start on, and no
running session moves to it. Yours are kept aside meanwhile, in `~/.claude-accounts/.own-model`, and put back once
a switch goes to an account of yours. A model you pick with `/model` while a gateway key is in use becomes the
default model of that key, and its rows of the picker the ones you change. A running session lists rows written or
taken out at once, checked with Claude Code 2.1.347.

The model new sessions start on follows a switch to a claude.ai account or a long-lived token, from a key or
from another claude.ai account, and the removal of the key in use. A `model` in `settings.json` that only a
gateway serves, one `/model` picked there for instance, becomes the claude.ai model of its family: the first
of `opus`, `fable`, `sonnet` and `haiku` its name holds, whatever its case. The `[1m]` that asks for the
longer context stays where Claude Code has it, `opus[1m]` and `sonnet[1m]`: `vertex_ai/claude-opus-5-5[1m]`
becomes `opus[1m]`, `vertex_ai/claude-haiku-5-5[1m]` becomes `haiku`. One whose name holds none, a router of
the gateway for instance, goes, and new sessions start on the account's default. An alias of Claude Code
(`default`, `best`, `opusplan`, `opus`, `fable`, `sonnet`, `haiku`) and a `claude-` model of Anthropic's
stay, and so does any `model` at a switch to a key. The switch says what it changed.

Running sessions follow the token and the URL a little more than a second after the switch, once Claude Code took in
`settings.json`. The model names follow at the next turn, through the aliases `sonnet`, `opus` and `haiku`. A session
on a model of the gateway that is not an alias, the `model` of `settings.json` it started on, an `ANTHROPIC_MODEL` or
one `/model` picked in it, keeps it whatever `settings.json` says: seen with Claude Code 2.1.345 against a stand-in
API, a session started on `opus` went from `vertex_ai/claude-opus-5-5` to `claude-opus-5-5` once the gateway's names
were emptied, one started on `vertex_ai/claude-opus-5-5[1m]` stayed on it. So after a switch to a claude.ai account or a
long-lived token, `claude-switch remote` types `/model` and the account's name for the same model at its version
at the prompt of each running session it reaches, the alias of its tier where Claude Code runs that version there,
else Anthropic's own name of it, in tmux and through the claude-switch-remote service outside it, and puts back
the `model` of `settings.json`, which `/model` changes too: [switch.md](switch.md#the-model-of-a-gateway) says
how. A session on a model the account doesn't serve gets nothing, and stops at its next request. Four things
don't follow:

- A turn already under way keeps the model it started with. Its next request fails on the gateway's model,
  and the session moves once it waits at its prompt, then carries on with `/after-switch`.
- A session claude-switch can't reach, outside tmux without the service or with text left at its prompt,
  keeps the gateway's model. A notification names it, and `/model` in that session picks one of the account.
- At a switch from a key to another key, a session that started with an `ANTHROPIC_MODEL` keeps that
  model. The switch says so, and `/model` in that session picks one of the new key.
- A conversation resumed with `claude --resume` or `claude --continue` goes on with the model it used,
  `vertex_ai/claude-opus-5-5` of a gateway for instance, which the account switched to may not serve: its
  request fails with `There's an issue with the selected model`. A switch that leaves model names behind
  names them, and `/model` in that conversation picks one of the new account.

These were seen with Claude Code 2.1.326 against a stand-in gateway, and again with 2.1.333 against a
stand-in gateway and a stand-in API, from a gateway's model names to an Anthropic API key.

## An Anthropic API key is approved

In an interactive session, Claude Code uses an `ANTHROPIC_API_KEY` only once the key is approved: the
question it asks at the start of a session, and the **Use custom API key** toggle of `/config`, keep the
last 20 characters of the key in `customApiKeyResponses` of `~/.claude.json`. A running session that a
switch brings a key to was never asked about it, so it goes on without a credential:

```text
Not logged in · Please run /login
ANTHROPIC_API_KEY not used here · turn on "Use custom API key" in /config
```

So a switch to a key in `ANTHROPIC_API_KEY` approves it first, as the toggle does: its last 20 characters go
in `approved`, and out of `rejected` when you had declined it, since switching to the key is choosing it.
`claude-switch NAME` on the active key approves it too, for a key put in `settings.json` some other way.
`key import` changes nothing there: the key is in use already, as you left it. Running sessions read the
approval at their next request. A bearer token, `ANTHROPIC_AUTH_TOKEN`, needs no approval, and
`claude -p` uses a key without one.

`~/.claude.json` is written as Claude Code writes it, under its own locks, aside and renamed. One that
can't be read as JSON stops the switch before anything changes. `claude auth status` doesn't show the
approval: it says `api_key` for a key approved, declined or never asked about.

## The question about the account

Claude Code 2.1.339 and later stop a session that goes on after a switch to another account than the one it
started on, and ask `This session belongs to another account`. Between two claude.ai accounts claude-switch
approves the move with each switch, see [switch.md](switch.md#a-switch-step-by-step), but Claude Code keeps
no such answer for a move to or from a key. So while a key is among the accounts, claude-switch sets
`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` to `1` in the `env` of `settings.json` when it keeps a key and at each
switch, which turns the question off in the sessions that start after it. A value you set yourself stays, in
`settings.json` or in the environment claude-switch runs in. A session already running may still ask once.
The entry stays once the keys are gone: take it out by hand to have the question back.

## How the active key is found

`list` and the prompt mark the key whose entries are those of `settings.json`. A key is known by its
credential first, its token or, without a token, its headers. Then by its URL, then by the rest:

1. A key whose entries all match wins.
2. Then the one with the same credential and the same URL.
3. Then the only one with the same credential.

So two keys may share a token at two gateways, and entries you change by hand in `settings.json` still
name their key. Before any command, claude-switch saves those changes to the active key, so a switch
never loses them. Two keys with exactly the same entries could not be told apart, so `key add`,
`key import` and `key renew` refuse a second one.

Only the keys of the group the machine is on count, see [the groups](protocol.md#groups): the group `proxy` may
keep the same key as an account of its own, which never takes the entries of yours, nor yours its own.

## A token no account keeps

A switch replaces the token in `settings.json`, so a token no account keeps would be lost. Another program may
write one there, the key of a gateway it keeps for instance, and so may you, by hand or by
deleting the file of the active key. Every command of claude-switch, the hook and the timers too, keeps such
a token first, as `key import` would, under the host of its gateway, and says so once:

```text
claude-switch: ~/.claude/settings.json held a gateway key no account kept: it is kept as llm-proxy.example.com. Rename it with: claude-switch rename llm-proxy.example.com NEW_NAME
```

A name already taken gets a number, `llm-proxy.example.com 2`, and a token without a gateway URL is named
after its kind, `gateway key` or `API key`. `claude-switch key import NAME` keeps it under a name of your
own instead. A token that comes while the prompt waits is kept at its next listing, or by the switch you
pick there.

From then on it's an account like the others: a switch leaves it saved, automatic switching ranks it, and
when its budget runs out the hook refuses it and moves the machine on, as it does for any key. Kept by no
account, it would leave the hook and the watch without an active account, and the machine on a spent key. A
token you don't need anymore goes with `claude-switch key remove NAME`, which also empties it in
`settings.json`.

Headers without a token are no key of their own: they stop no switch, since a proxy in front of claude.ai
may need headers too.

### A token several accounts keep

Two accounts may keep the same token, at two gateways or with other model names. When `settings.json`
holds such a token with entries changed by hand that match neither, a switch can't tell which account they
belong to, so it refuses rather than lose them, and `list` marks no account:

```text
claude-switch: ~/.claude/settings.json holds a gateway key several accounts keep, which a switch can't tell apart, nothing changed. Delete the one you don't use: claude-switch delete NAME
```

Once one of them is gone, the next command saves the entries changed by hand to the other.

## How settings.json is written

Running sessions read `settings.json` at any moment, so claude-switch writes it aside and renames it over
the old one, with the same mode, owner and group. When you can't give a file that owner or group,
claude-switch writes in place instead, which keeps them.

- A `settings.json` that is a symbolic link, from a dotfiles manager for instance, stays a link, and the
  file it points to is the one written.
- When that file sits in a folder you can't write, a read-only store for instance, the switch stops
  before anything changes.
- A missing or empty `settings.json` is taken as `{}`.
- A `settings.json` that is not valid JSON stops a switch to a key before anything changes.

## What goes before the account

Claude Code picks one credential, in this order (see its
[authentication docs](https://code.claude.com/docs/en/authentication)):

1. A cloud provider: `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY`.
2. `ANTHROPIC_AUTH_TOKEN`.
3. `ANTHROPIC_API_KEY`.
4. `apiKeyHelper`.
5. `CLAUDE_CODE_OAUTH_TOKEN`.
6. A profile named in `ANTHROPIC_PROFILE`.
7. The claude.ai login.

After a switch, and in `list` and the prompt, claude-switch names what `settings.json` sets that goes
before the active account:

```text
claude-switch: ~/.claude/settings.json sets apiKeyHelper, which claude uses before personal.
```

A value in `settings.json` goes before the same variable exported in the shell, `""` included. So a
switch warns about a variable of your shell only when it goes before the account switched to and
`settings.json` doesn't set it. `CLAUDE_CONFIG_DIR` gets a warning on every switch, since a claude started
with it reads another folder:

```text
claude-switch: ANTHROPIC_AUTH_TOKEN is set in this shell, a claude started from here doesn't follow the switch.
```

## What a key has left

`list` and the prompt show what a gateway key has left of its budget, read from the `/key/info` of its
gateway with the key itself, LiteLLM's: what it spent, its budget and when the budget resets. A temporary
increase of the budget counts too while it lasts, see [auto.md](auto.md#a-temporary-increase-of-a-budget).
Another gateway may not answer it, so `LEFT` shows `-` for its keys. No API gives out the credit an Anthropic
API key has left, so `LEFT` shows `not readable` for one: the Billing page of the Claude Console shows it.
[Automatic switching](auto.md) counts a key as having room while it's under its budget, and an Anthropic
API key until a request says its credit is too low. A long-lived token shows what its subscription has left
of its week, and counts as having room while it has some, as a claude.ai account does.

## Limits

- claude.ai in Chrome and Claude Desktop don't use gateway keys, so a switch to a key leaves them on
  their account.
- Remote Control and claude.ai connectors don't run on a long-lived token.
- The [Windows port](../windows/README.md) has gateway keys, long-lived tokens and their backups too. There
  Claude Desktop's Code sessions keep Desktop's own sign-in, so a switch to a token reaches the sessions of a terminal
  only. `settings.json` takes the ACL of its folder rather than a mode, owner and group, and one marked read-only
  stops a switch to or from a key before anything changes, see
  [What differs from Linux](../windows/README.md#what-differs-from-linux).
