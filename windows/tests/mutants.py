#!/usr/bin/env python3
"""Breaks one guard of the Windows port at a time, in a copy, and runs the Windows suite that must catch it. A mutant
that stays green is a guard no test holds. Each suite first runs on its program as it is, laid out as a mutant is:
where that fails, its mutants prove nothing. Each one undoes something only Windows does, seen on the PC on 09/11/2026,
or a guard of the gateway keys, of automatic switching, of the list claude-switch opens and of their Tab completion,
which tests/test-keys.sh, tests/test-auto.sh and tests/test-prompt.sh can't check on Windows, of the hook and the waiter
Claude Code runs, of the models of an account, and of install.ps1 with its -Remove. A suite stops at its first check
that fails here (CLAUDE_SWITCH_FAIL_FAST). tests/mutants.py does the same for the Linux version. The suites end a
stand-in Desktop only, never the real one: every run that could reach taskkill gets a fake one. desktop.py and
localstorage.py are copied together, as desktop.py loads localstorage.py from its own folder, and so are wake.py and
usage.py. A mutant of completion.ps1 or of install.ps1 runs in a copy of the files its suite reads. Windows only.

Usage: py -3 -I windows\\tests\\mutants.py [-j JOBS] [NAME...]
"""
import argparse
import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

if os.name != "nt":
    print("skipped: the mutants of the Windows branches run on Windows only")
    sys.exit(0)

HERE = pathlib.Path(__file__).resolve().parent
WINDOWS = HERE.parent
TARGETS = {"switch": WINDOWS / "claude-switch.py", "desktop": WINDOWS / "desktop.py",
           "localstorage": WINDOWS / "localstorage.py", "host": WINDOWS / "chrome-host.py",
           "completion": WINDOWS / "completion.ps1", "usage": WINDOWS / "usage.py", "hook": WINDOWS / "hook.py",
           "wake": WINDOWS / "wake.py", "install": WINDOWS / "install.ps1"}
# The files a mutant of the first needs beside it.
TOGETHER = {"desktop": ("localstorage",), "localstorage": ("desktop",), "wake": ("usage",)}

# (name, target, suite, text of the target, what replaces it)
MUTANTS = [
    # Where Desktop's folder is, and what an open Desktop holds.
    ("left-folder-taken", "desktop", "desktop",
     '    candidates = [folder for folder in candidates if folder.is_dir() and not any(folder.glob(".user-data-left*"))]\n',
     "    candidates = [folder for folder in candidates if folder.is_dir()]\n"),
    ("cookies-read-while-open", "desktop", "desktop",
     "        if running() is not None:\n            return open_on_windows(account, config, who)\n", ""),
    ("status-reads-cookies", "desktop", "desktop",
     "    if WINDOWS and pid is not None:\n        account = config.get(ACCOUNT)\n",
     "    if False:\n        account = config.get(ACCOUNT)\n"),
    ("any-folder-is-ours", "desktop", "desktop",
     '        if folder and "--type=" in command and same_folder(folder.group(1) or folder.group(2), DESKTOP):\n',
     '        if folder and "--type=" in command:\n'),
    # Closing Desktop.
    ("inside-not-refused", "desktop", "desktop",
     "    if inside_desktop():\n        raise inside_refusal(who)\n    raise Refused(RUNNING,",
     "    if False:\n        raise inside_refusal(who)\n    raise Refused(RUNNING,"),
    ("quit-from-inside", "desktop", "desktop",
     '    if inside_desktop():\n        print("This runs inside Claude Desktop: close it by hand.", file=sys.stderr)\n'
     "        return 1\n", ""),
    ("inside-never-said", "desktop", "desktop",
     "            return 0 if inside_desktop() else 1\n", "            return 1\n"),
    ("forced-at-once", "desktop", "desktop",
     "    if not close_gracefully(pid, max(seconds, GRACEFUL_SECONDS)) and end_process(pid, force=False):\n"
     "        gone_within(min(seconds, 5))\n",
     ""),
    ("tray-not-forced", "desktop", "desktop",
     "    if lock_held():\n        end_process(pid, force=True)\n", "    if False:\n        end_process(pid, force=True)\n"),
    ("helper-left", "desktop", "desktop",
     '    for helper in folder_helpers(windows_processes("claude.exe") or []):\n'
     '        end_process(helper["ProcessId"], force=True)\n', ""),
    ("files-not-waited", "desktop", "desktop", "    while busy := busy_files():\n", "    while busy := []:\n"),
    # What goes over to the next account.
    ("nothing-carried", "desktop", "desktop",
     "    carried = carry_over(current, current or config.get(ACCOUNT), account)\n", '    carried = ""\n'),
    ("bypass-gate-carried", "desktop", "desktop",
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")',
     'NOT_CARRIED = ("epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")'),
    ("auto-mode-carried", "desktop", "desktop",
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")',
     'NOT_CARRIED = ("bypassPermissions", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")'),
    ("permission-acks-carried", "desktop", "desktop",
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")',
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "ultrathinkAvailable", "autoResumeRateLimit")'),
    ("what-claude-found-carried", "desktop", "desktop",
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")',
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "autoResumeRateLimit")'),
    ("auto-resume-carried", "desktop", "desktop",
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable", "autoResumeRateLimit")',
     'NOT_CARRIED = ("bypassPermissions", "epitaxy-auto-", "perm-mode-ack", "ultrathinkAvailable")'),
    ("connections-carried", "desktop", "desktop",
     'CARRIED = ("LSS-persisted.", "persisted.ccd-session-presets.")',
     'CARRIED = ("LSS-persisted.", "persisted.ccd-session-presets.", "customize-connectors-rows:")'),
    ("presets-not-carried", "desktop", "desktop",
     'CARRIED = ("LSS-persisted.", "persisted.ccd-session-presets.")', 'CARRIED = ("LSS-persisted.",)'),
    ("named-keys-not-carried", "desktop", "desktop",
     "            if retargetable(key, mapping):\n", '            if "." not in key and retargetable(key, mapping):\n'),
    ("own-environments-dropped", "desktop", "desktop",
     "            own = copy.deepcopy(item) if BOUND.search(key) else bound_part(item)\n", "            own = None\n"),
    ("own-environments-dropped-deeper", "desktop", "desktop",
     "            own = copy.deepcopy(item) if BOUND.search(key) else bound_part(item)\n",
     "            own = copy.deepcopy(item) if BOUND.search(key) else None\n"),
    ("every-own-entry-kept", "desktop", "desktop",
     "            own = copy.deepcopy(item) if BOUND.search(key) else bound_part(item)\n",
     "            own = copy.deepcopy(item)\n"),
    ("scopes-replaced-whole", "desktop", "desktop",
     "                carried = carried_value(value.get(new), value[key])\n",
     "                carried = copy.deepcopy(value[key])\n"),
    ("settings-replaced-whole", "desktop", "desktop",
     "                    merged = carried_value(kept_data, data)\n", "                    merged = data\n"),
    ("organization-of-the-login-ignored", "desktop", "desktop",
     '            if oauth["accountUuid"] == account and UUID.fullmatch(oauth["organizationUuid"]):\n',
     "            if False:\n"),
    ("one-organization-not-mapped", "desktop", "desktop",
     "        if old and new:\n", "        if old and new and old != new:\n"),
    ("ids-partly-mapped", "desktop", "desktop",
     "    return bool(ids) and all(found in mapping for found in ids)\n",
     "    return any(found in mapping for found in ids)\n"),
    ("files-not-carried", "desktop", "desktop",
     "    for name in CARRIED_FILES if mapping else ():\n", "    for name in ():\n"),
    ("layout-lost", "desktop", "desktop",
     "            write_file(path, json.dumps(data, indent=indent.group(1) if indent else None, ensure_ascii=False)\n",
     "            write_file(path, json.dumps(data, ensure_ascii=False)\n"),
    ("half-written-file-left", "desktop", "desktop",
     "    finally:\n        temporary.unlink(missing_ok=True)\n", "    finally:\n        pass\n"),
    ("one-file-stops-the-rest", "desktop", "desktop",
     '        except OSError as error:\n            failed.append(f"Not carried over, left as it was: {name} ({error}).")\n',
     '        except ValueError as error:\n            failed.append(f"Not carried over, left as it was: {name} ({error}).")\n'),
    # What an account finds again when it comes back.
    ("copy-not-saved", "desktop", "desktop", "        save_web(current)\n", ""),
    ("nothing-put-back", "desktop", "desktop",
     "    if kept:\n        own = {target, organization(target), *sessions_of(target)} - {None}\n",
     "    if False:\n        own = {target, organization(target), *sessions_of(target)} - {None}\n"),
    ("key-of-nobody-put-back", "desktop", "desktop", "                if owned(key, own):\n", "                if True:\n"),
    ("entries-not-put-back", "desktop", "desktop",
     "            if isinstance(data, dict) and restore_entries(data, as_json(value), own):\n", "            if False:\n"),
    ("entry-of-nobody-put-back", "desktop", "desktop",
     "            elif OWNED.fullmatch(key) and owned(key, own):\n", "            elif OWNED.fullmatch(key):\n"),
    ("put-back-over-carried", "desktop", "desktop",
     "            now = changes.get(key, live.get(key))\n", "            now = live.get(key)\n"),
    ("sessions-unknown", "desktop", "desktop",
     '    return {found for path in (DESKTOP / "claude-code-sessions" / account).rglob("local_*.json")\n'
     "            for found in UUID.findall(path.stem)}\n", "    return set()\n"),
    ("unreadable-copy-stops-all", "desktop", "desktop",
     "            problems.append(f\"Not put back, its saved copy can't be read: the window's storage ({error}).\")\n",
     "            raise\n"),
    ("local-storage-not-put-back", "desktop", "desktop", "    for unit in missing:\n", "    for unit in []:\n"),
    ("copy-drops-lost-databases", "desktop", "desktop",
     "    for unit in KEPT:\n        if not any((fresh / path).exists() for path in unit):\n",
     "    for unit in ():\n        if not any((fresh / path).exists() for path in unit):\n"),
    # IndexedDB and WebStorage, which go with the sign-in.
    ("databases-not-swapped", "desktop", "desktop",
     "    if not WINDOWS or not source.is_dir():\n        return []\n", "    if True:\n        return []\n"),
    ("no-repair", "desktop", "desktop", "    if WINDOWS:\n        repair_web()\n", ""),
    ("swap-not-undone", "desktop", "desktop",
     "    except BaseException:\n        unswap_web(aside)\n        raise\n    return aside\n",
     "    except BaseException:\n        raise\n    return aside\n"),
    ("config-left-aside", "desktop", "desktop",
     "        drop_staged(staged)\n        temporary.unlink(missing_ok=True)\n", "        drop_staged(staged)\n"),
    # Desktop starting in the middle of a switch.
    ("written-while-open", "desktop", "desktop",
     "    if changes and running() is not None:\n"
     '        raise Refused(RUNNING, "Claude Desktop started during the switch, nothing changed.")\n', ""),
    ("local-storage-put-back-while-open", "desktop", "desktop",
     "    if missing and running() is not None:\n", "    if False:\n"),
    ("refusal-swallowed", "desktop", "desktop", "        except Refused:\n            raise\n", ""),
    # The Code sessions that go along: the open ones whatever their age, and one a limit stopped goes on by itself.
    ("open-sessions-left", "desktop", "desktop", "        if was_open or now - last_activity(record)",
     "        if now - last_activity(record)"),
    ("open-sessions-unnoted", "desktop", "desktop", "        note_open_sessions(pid)\n", "        pass\n"),
    ("sessions-of-a-signed-out-left", "desktop", "desktop", "carry_over(current, current or config.get(ACCOUNT), account)",
     "carry_over(current, current, account)"),
    ("closed-sessions-noted", "desktop", "desktop", '            if record.get("pid") in pids:\n', "            if True:\n"),
    ("terminal-sessions-noted", "desktop", "desktop",
     '                if DESKTOP_PROGRAM.search(process.get("ExecutablePath") or "")}\n    else', "                }\n    else"),
    ("open-sessions-of-a-failed-switch-forgotten", "desktop", "desktop", "    found = open_sessions()\n",
     "    found = set()\n"),
    ("open-sessions-noted-for-good", "desktop", "desktop", "    OPEN.unlink(missing_ok=True)\n", ""),
    ("stopped-session-left-at-its-limit", "desktop", "desktop", "        copy_there = goes_on(record, now)\n",
     "        copy_there = record\n"),
    ("stopped-session-of-the-account-left-marked", "desktop", "desktop",
     "            write_file(there, text if copy_there is record else json.dumps(copy_there))\n",
     "            write_file(there, text if copy_there is record else json.dumps(copy_there))\n"
     "            write_file(path, json.dumps(copy_there))\n"),
    ("session-that-went-on-marked", "desktop", "desktop", '    if not record.get("error") or limit is None or ',
     "    if limit is None or "),
    ("session-with-another-error-marked", "desktop", "desktop", 'record.get("errorAt") != mark.get("at")', "False"),
    ("session-whose-limit-reset-marked", "desktop", "desktop", "isinstance(resets, (int, float)) and resets <= now",
     "False"),
    ("session-held-for-a-person-marked", "desktop", "desktop", ' or record.get("stoppedUntilPersonSends"):\n', ":\n"),
    # The journal of config.json a quit cut short leaves.
    ("journal-left", "desktop", "desktop", "        finish_journal()\n        config = read_config()\n", ""),
    ("journal-finished-under-an-open-desktop", "desktop", "desktop",
     "        if running() is not None:\n            return open_on_windows(account, config, who)\n        finish_journal()\n",
     "        finish_journal()\n        if running() is not None:\n            return open_on_windows(account, config, who)\n"),
    ("journal-torn-taken", "desktop", "desktop", "    if hashlib.sha256(settings).hexdigest() == digest and here in over:\n",
     "    if here in over:\n"),
    ("journal-over-another-taken", "desktop", "desktop",
     "    if hashlib.sha256(settings).hexdigest() == digest and here in over:\n",
     "    if hashlib.sha256(settings).hexdigest() == digest:\n"),
    ("journal-one-digest-read", "desktop", "desktop", "digest and here in over:\n", "digest and here == over[0]:\n"),
    ("journal-without-settings-taken", "desktop", "desktop",
     '            if isinstance(json.loads(settings.decode("utf-8")), dict):\n', "            if True:\n"),
    ("journal-unknown-dropped", "desktop", "desktop", "    if not JOURNAL.fullmatch(head):\n        return\n", ""),
    # Reading Desktop's Local Storage as LevelDB does.
    ("deletions-ignored", "localstorage", "desktop",
     "    def _put(self, key, sequence, value):\n        if key not in self.values or sequence >= self.values[key][0]:\n",
     "    def _put(self, key, sequence, value):\n"
     "        if value is not None and (key not in self.values or sequence >= self.values[key][0]):\n"),
    ("tables-not-read", "localstorage", "desktop",
     "            for key, sequence, value in table_entries(path.read_bytes()):\n"
     "                self._put(key, sequence, value)\n", "            list(table_entries(path.read_bytes()))\n"),
    ("old-log-read", "localstorage", "desktop",
     "if path.stem.isdigit() and (int(path.stem) >= log_number or int(path.stem) == previous))",
     "if path.stem.isdigit())"),
    ("deleted-table-kept", "localstorage", "desktop", "                live.discard(number)\n", "                pass\n"),
    ("compact-pointer-misread", "localstorage", "desktop",
     "            elif tag == 5:\n                _, at = varint(record, at)\n                size, at = varint(record, at)\n"
     "                at += size\n", "            elif tag == 5:\n                _, at = varint(record, at)\n"),
    ("log-checksums-not-read", "localstorage", "desktop",
     "            records, _ = read_log(data, verify=True)\n", "            records, _ = read_log(data, verify=False)\n"),
    ("table-checksums-not-read", "localstorage", "desktop",
     '    if masked(crc32c(data[offset:offset + size + 1])) != struct.unpack_from("<I", data, offset + size + 1)[0]:\n',
     "    if False:\n"),
    ("checksum-without-kind", "localstorage", "desktop",
     "    return masked(crc32c(payload, crc32c(bytes([kind]))))\n", "    return masked(crc32c(payload))\n"),
    ("short-copy-misread", "localstorage", "desktop",
     "            length, offset = 4 + ((tag >> 2) & 7), ((tag >> 5) << 8) | data[at]\n",
     "            length, offset = 5 + ((tag >> 2) & 7), ((tag >> 5) << 8) | data[at]\n"),
    ("long-copy-misread", "localstorage", "desktop",
     '            length, offset = 1 + (tag >> 2), int.from_bytes(data[at:at + 2], "little")\n',
     '            length, offset = 2 + (tag >> 2), int.from_bytes(data[at:at + 2], "little")\n'),
    ("long-literal-misread", "localstorage", "desktop",
     "                count = length - 59\n", "                count = length - 58\n"),
    ("utf16-misread", "localstorage", "desktop",
     '        return raw[1:].decode("utf-16-le", errors="surrogatepass")\n', '        return raw[1:].decode("latin-1")\n'),
    # Writing it as LevelDB does.
    ("torn-log-written", "localstorage", "desktop", "        if any(data[end:]):\n", "        if False:\n"),
    ("sequence-reused", "localstorage", "desktop", "        sequence = self.last + 1\n", "        sequence = self.last\n"),
    ("record-kinds-wrong", "localstorage", "desktop",
     "        kind = (FULL if not body else FIRST) if first else (LAST if not body else MIDDLE)\n",
     "        kind = FULL if not body else FIRST\n"),
    ("block-end-not-padded", "localstorage", "desktop",
     "        if left < 7:\n            out += bytes(left)\n            continue\n", ""),
    ("surrogates-refused", "localstorage", "desktop",
     '        return b"\\x00" + text.encode("utf-16-le", errors="surrogatepass")\n',
     '        return b"\\x00" + text.encode("utf-16-le")\n'),
    # The command.
    ("ultra-not-named", "switch", "switch",
     '    return "ultra" if plan == "max" and tier == ULTRA_TIER else str(plan)\n', "    return str(plan)\n"),
    ("login-tier-first", "switch", "switch",
     '    tier = alt(dig(data, "oauthAccount", "organizationRateLimitTier"), dig(login, "rateLimitTier"))\n',
     '    tier = alt(dig(login, "rateLimitTier"), dig(data, "oauthAccount", "organizationRateLimitTier"))\n'),
    ("profile-plan-ignored", "switch", "switch",
     '    plan = organization[len("claude_"):] if isinstance(organization, str) and organization.startswith("claude_") '
     'else ""\n', '    plan = ""\n'),
    ("credman-ignored", "switch", "switch",
     '    return WINDOWS and dig(load_or_none(CONFIG), "cachedGrowthBookFeatures", "tengu_windows_credman") is True\n',
     "    return False\n"),
    ("remote-control-in-desktop", "switch", "switch",
     '            and not DESKTOP_PROGRAM.search(process.get("ExecutablePath") or "")]\n', "]\n"),
    ("any-claude-is-a-server", "switch", "switch",
     'REMOTE_CONTROL = re.compile(r"\\sremote-control(\\s|$)")', 'REMOTE_CONTROL = re.compile(r".")'),
    # The gateway keys, which tests/test-keys.sh can't check on Windows.
    ("key-several-switched-over", "switch", "keys",
     '    if live_key()[0] == 2:\n        die("~/.claude/settings.json holds a gateway key several accounts keep,',
     '    if False:\n        die("~/.claude/settings.json holds a gateway key several accounts keep,'),
    # A gateway key no account keeps, as dev-ai's managed mode writes its LLM proxy key: kept as an account first.
    ("key-unkept-not-kept", "switch", "keys", '    if arguments[:2] != ["key", "import"]:\n        keep_unkept_key()\n', ""),
    ("key-unkept-named-by-import", "switch", "keys",
     '    if arguments[:2] != ["key", "import"]:\n        keep_unkept_key()\n', "    keep_unkept_key()\n"),
    ("key-unkept-not-before-switch", "switch", "keys",
     "    keep_unkept_key()\n"
     "    keep_live_token()\n"
     "    if live_key()[0] == 2:\n",
     "    keep_live_token()\n"
     "    if live_key()[0] == 2:\n"),
    ("key-prompt-forgets-to-keep", "switch", "keys",
     "    save_live_key()\n"
     "    keep_unkept_key()\n"
     "    keep_live_token()\n"
     "    renew_live(quiet=True)\n"
     "    unlock_store()\n",
     "    save_live_key()\n"
     "    keep_live_token()\n"
     "    renew_live(quiet=True)\n"
     "    unlock_store()\n"),
    ("key-unkept-kept-twice", "switch", "keys",
     "    if any(is_key(file) and group_of(file) == group\n"
     '           and key_credential(key_set(dig(load_or_none(file), "env"))) == credential for file in accounts()):\n'
     "        return\n",
     ""),
    ("key-unkept-file-taken", "switch", "keys", "    while name_problem(name) is not None or key_file(name).exists():\n",
     "    while name_problem(name) is not None:\n"),
    ("key-unkept-name-taken", "switch", "keys", "    while name_problem(name) is not None or key_file(name).exists():\n",
     "    while key_file(name).exists():\n"),
    ("key-unkept-whole-env", "switch", "keys",
     '"env": owned_set(settings_env(), owned_env(group))}))\n',
     '"env": settings_env()}))\n'),
    ("key-unkept-scheme-kept", "switch", "keys",
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")',
     '    for pattern in (r"[/?#].*$", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")'),
    ("key-unkept-path-kept", "switch", "keys",
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")',
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")'),
    ("key-unkept-user-kept", "switch", "keys",
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")',
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")'),
    ("key-unkept-port-kept", "switch", "keys",
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@", r":[0-9]*$"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")',
     '    for pattern in (r"^[A-Za-z][A-Za-z0-9+.-]*://", r"[/?#].*$", r"^.*@"):\n'
     '        host = re.sub(pattern, "", host)\n'
     '    if host.startswith("-")'),
    ("key-unkept-dash-host", "switch", "keys", '    if host.startswith("-") or not all(', "    if not all("),
    ("key-unkept-control-host", "switch", "keys",
     '    if host.startswith("-") or not all(ord(char) > 32 and not 127 <= ord(char) <= 159 for char in host):\n',
     '    if host.startswith("-"):\n'),
    ("key-unkept-kind-swapped", "switch", "keys",
     '    base = host or ("gateway key" if filled(live.get("ANTHROPIC_AUTH_TOKEN"))\n'
     '                    else "API key" if filled(live.get("ANTHROPIC_API_KEY")) else "long-lived token")\n',
     '    base = host or "API key"\n'),
    ("key-other-env-dropped", "switch", "keys",
     '    env = {key: "" if key in emptied else value for key, value in current.items()}\n',
     '    env = {key: "" for key in current if key in emptied}\n'),
    ("key-entries-taken-out", "switch", "keys",
     '    env = {key: "" if key in emptied else value for key, value in current.items()}\n',
     "    env = {key: value for key, value in current.items() if key not in emptied}\n"),
    ("key-empty-is-a-value", "switch", "keys",
     '    return {key: value for key, value in env.items() if key in KEY_ENV and value != ""}\n',
     "    return {key: value for key, value in env.items() if key in KEY_ENV}\n"),
    ("key-link-replaced", "switch", "keys",
     "    return pathlib.Path(os.path.realpath(path))\n",
     "    return path\n"),
    ("key-no-settings-not-created", "switch", "keys",
     "    if not target.exists() or kept_owner(target, aside):\n        replace(aside, target)\n",
     "    if not target.exists():\n        aside.unlink()\n    elif kept_owner(target, aside):\n        replace(aside, target)\n"),
    ("key-unreadable-settings-unsaid", "switch", "keys",
     "    if not isinstance(current, dict):\n        die(\"~/.claude/settings.json can't be read as JSON, nothing changed.\")\n",
     "    if not isinstance(current, dict):\n        settings, current = {}, {}\n"),
    ("key-left-on-login", "switch", "keys",
     "        if key is not None:\n"
     "            set_key_env(models_file=file)\n"
     "            CHANGED = True\n",
     "        if key is not None:\n"
     "            CHANGED = True\n"),
    ("key-left-on-other-login", "switch", "keys",
     "        follow_model(before)\n"
     "    else:\n"
     "        set_key_env(models_file=file)\n",
     "        follow_model(before)\n"),
    # Lucas (2026-12-11): the model new sessions start on follows the switch from a gateway's to the login's.
    ("model-of-the-gateway-kept-on-the-login", "switch", "keys",
     "        apply_models(models_file or live_file() or live_token())\n"
     "        follow_model(before)\n",
     "        apply_models(models_file or live_file() or live_token())\n"),
    ("model-of-the-gateway-kept-between-logins", "switch", "keys",
     "        apply_models(file)\n"
     "        follow_model(before)\n"
     "    else:\n",
     "        apply_models(file)\n"
     "    else:\n"),
    ("model-family-order", "switch", "keys", 'for family in ("opus", "fable", "sonnet", "haiku")',
     'for family in ("sonnet", "opus", "fable", "haiku")'),
    ("model-longer-context-dropped", "switch", "keys", 'return f"{family}[1m]" if family in', 'return f"{family}" if family in'),
    ("model-of-the-login-moved", "switch", "keys",
     '    if name in ("default", "best", "opusplan", "opus", "fable", "sonnet", "haiku") or name.startswith("claude-"):\n',
     '    if name in ("default", "best", "opusplan"):\n'),
    # A running session follows too, at its prompt, by claude-switch remote (usage.py, shared with the shell script).
    ("model-sessions-left-behind", "switch", "keys",
     "    model_follow(model if before is None else before, moved=True)\n",
     ""),
    ("model-followed-without-before", "switch", "keys",
     '    options = [f"--model={before}"]\n',
     '    options = ["--model="]\n'),
    ("key-half-switch-on-read-only", "switch", "keys", "    if key is not None:\n        require_writable_settings()\n", ""),
    ("key-unkept-overwritten-by-key", "switch", "keys",
     "def switch_to_key(file, account, previous=None):\n"
     "    global CHANGED\n"
     "    require_kept_key()\n",
     "def switch_to_key(file, account, previous=None):\n"
     "    global CHANGED\n"),
    ("key-refreshed", "switch", "keys",
     "        # A gateway key has no login to refresh.\n        if is_key(file):\n            continue\n", ""),
    ("key-known-by-token", "switch", "keys",
     '        score = 3 if key == live else 2 if key.get("ANTHROPIC_BASE_URL") == live.get("ANTHROPIC_BASE_URL") else 1\n',
     "        score = 1\n"),
    ("key-headers-block", "switch", "keys", "    return (2, None) if key_in_settings() else (1, None)\n", "    return 2, None\n"),
    ("key-edits-lost", "switch", "keys",
     "    note_ended()\n"
     "    save_live_key()\n"
     "    save_live_model()\n",
     "    note_ended()\n"
     "    save_live_model()\n"),
    ("key-twin-kept", "switch", "keys", "    twin = key_twin(data, file)\n    if twin is not None:\n",
     "    twin = key_twin(data, file)\n    if False:\n"),
    ("key-file-overwritten", "switch", "keys",
     "    if file.exists():\n"
     '        fail("exists", f"Another account is kept as {file.name}, choose another name.")\n'
     "    switch = False\n",
     "    switch = False\n"),
    ("key-login-signs-in", "switch", "keys",
     "        if is_key(wanted):\n"
     '            die(f"{arguments[0]} is a {key_noun(wanted)}',
     "        if False:\n"
     '            die(f"{arguments[0]} is a {key_noun(wanted)}'),
    ("key-like-bearer", "switch", "keys", '(like_env.get("ANTHROPIC_API_KEY") is not None\n', "(False\n"),
    ("key-add-holds-lock", "switch", "keys", '    unlock_store()\n    token = ""\n', '    token = ""\n'),
    ("key-renew-not-live", "switch", "keys", "    if active:\n        set_key_env(file)\n", "    if active:\n"),
    ("key-remove-leaves-entries", "switch", "keys", "    if active:\n        set_key_env()\n", ""),
    # claude --resume and --continue bring back the model of the conversation (2.1.333).
    ("key-resume-model-unsaid", "switch", "keys", "    if gone:\n        warn(f\"A conversation resumed",
     "    if False:\n        warn(f\"A conversation resumed"),
    ("key-model-kept-unsaid", "switch", "keys",
     '        warn(f"A running session that started on the model {model} keeps it: /model in it picks another.")\n',
     "        pass\n"),
    # An interactive Claude Code leaves an ANTHROPIC_API_KEY it hasn't approved unused: "Not logged in" (2.1.333).
    ("key-api-key-unapproved", "switch", "keys",
     "    if file is not None:\n        # Approved before it is in settings.json, so no running session meets the key unapproved.\n"
     "        approve_api_key(file)\n", ""),
    ("key-approval-keeps-refusal", "switch", "keys",
     '        "rejected": [item for item in listed(answers.get("rejected")) if item != key]}',
     '        "rejected": listed(answers.get("rejected"))}'),
    ("key-approval-whole-key", "switch", "keys", "    key = token[-20:]\n", "    key = token\n"),
    ("key-already-on-unapproved", "switch", "keys",
     "        # A key put in settings.json some other way may never have been approved.\n        approve_api_key(file)\n", ""),
    ("key-shell-ranks-ignored", "switch", "keys",
     '        if isinstance(account, dict) and filled(alt(account.get(var), "")):\n            break\n', ""),
    ("key-shell-settings-ignored", "switch", "keys", "        if var in settings:\n            continue\n", ""),
    ("key-switch-no-env-warning", "switch", "keys",
     "    warn_environment(file)\n"
     "    remind_overrides(file)\n"
     '    print(f"Switched to {account.label}, a gateway key.',
     "    remind_overrides(file)\n"
     '    print(f"Switched to {account.label}, a gateway key.'),
    ("key-overrides-unsaid", "switch", "keys",
     "    if live is not None:\n        remind_overrides(live)\n    remind_signins()\n", "    remind_signins()\n"),
    ("key-overrides-unranked", "switch", "keys",
     "            rank = 2\n",
     "            rank = 7\n"),
    ("key-prompt-forgets-unkept", "switch", "keys", "    remind_unkept_key()\n    if menu.live is not None:\n",
     "    if menu.live is not None:\n"),
    ("key-prompt-marks-login", "switch", "keys", "    menu.live = active_file()\n    read_left()\n",
     "    menu.live = live_file()\n    read_left()\n"),
    ("key-unkept-marks-login", "switch", "keys",
     "    return (live_file() or live_token() or ended_file()) if status == 1 else None\n",
     "    return live_file() or live_token() or ended_file()\n"),
    # What a in the prompt asks first.
    ("key-prompt-add-no-key", "switch", "keys", '        elif kind in ("k", "K"):\n', "        elif False:\n"),
    ("key-prompt-add-no-subscription", "switch", "keys", '        if kind in ("s", "S"):\n', "        if False:\n"),
    ("key-prompt-add-name-unchecked", "switch", "keys",
     "            if problem is not None:\n"
     "                print(problem)\n"
     "                return\n"
     "            url = input(",
     "            url = input("),
    ("key-prompt-add-url-unchecked", "switch", "keys",
     '            if url and not re.match(r"https?://", url, re.IGNORECASE):\n', "            if False:\n"),
    ("key-prompt-add-bearer-for-anthropic", "switch", "keys", 'if url else ["--api-key"])', "if url else [])"),
    # What a in the prompt asks last, and what an add does with the answer.
    ("prompt-add-switch-not-asked", "switch", "keys",
     '        if input("Switch to it once it\'s added? [y/N] ").strip() in ("y", "Y", "yes", "Yes", "YES"):\n'
     '            command.append("--switch")\n', ""),
    ("key-add-switch-ignored", "switch", "keys", '            if options[0] == "--switch":\n                switch = True\n',
     '            if options[0] == "--switch":\n                switch = False\n'),
    ("add-switches-without-asking", "switch", "switch", "    if switch:\n        print(done)\n",
     "    if True:\n        print(done)\n"),
    ("login-switch-passed-on", "switch", "switch",
     '    arguments = [argument for argument in arguments if argument != "--switch"]\n', ""),
    ("login-chrome-left-on-the-new-account", "switch", "switch",
     "    elif not known and not switch:\n"
     "        web_restore()\n"
     "    if known:\n"
     "        if file ==",
     "    if known:\n"
     "        if file =="),
    ("chrome-back-signs-out", "host", "chrome", '        if argv[1] == "--back" and load(account) is None:\n',
     "        if False:\n"),
    # The key shows as it's pasted, an account can be deleted, and an API key's credit is not readable.
    ("key-pasted-unseen", "switch", "keys",
     '            token = input(f"{what} for {label}: ")\n',
     '            token = __import__("getpass").getpass(f"{what} for {label}: ")\n'),
    ("delete-not-in-the-prompt", "switch", "keys", '        elif key in ("d", "D"):\n', "        elif False:\n"),
    ("delete-nothing-unsaid", "switch", "keys", '                print("There is no account to delete.")\n',
     "                pass\n"),
    ("delete-unasked", "switch", "keys",
     '    if answer.strip() not in ("y", "Y", "yes", "Yes", "YES"):\n        return\n    try:\n        lock_store()\n'
     "        delete_account(file)\n",
     "    try:\n        lock_store()\n        delete_account(file)\n"),
    ("delete-the-live-login", "switch", "switch",
     "        if file == live_file():\n"
     '            fail("active", in_use)\n',
     "        if False:\n"
     '            fail("active", in_use)\n'),
    ("delete-keeps-saved-sessions", "switch", "switch",
     "            for path in (WEB_SAVED / f\"{uuid}.json\", DESKTOP_SAVED / f\"{uuid}.json\"):\n"
     "                path.unlink(missing_ok=True)\n", ""),
    ("delete-keeps-window-storage", "switch", "switch", '            for suffix in (".web", ".web.tmp", ".web.old"):\n',
     "            for suffix in ():\n"),
    ("delete-takes-a-shared-login", "switch", "switch",
     '                and not any(not isinstance(data, dict) or dig(data, "oauthAccount", "accountUuid") == uuid\n'
     "                            for data in kept):\n",
     ":\n"),
    ("delete-past-a-broken-account", "switch", "switch",
     'not isinstance(data, dict) or dig(data, "oauthAccount", "accountUuid") == uuid',
     'dig(data, "oauthAccount", "accountUuid") == uuid'),
    ("delete-a-path-for-any-uuid", "switch", "switch", "        if isinstance(uuid, str) and UUID.fullmatch(uuid) \\\n",
     "        if isinstance(uuid, str) \\\n"),
    ("delete-keeps-readings", "switch", "switch",
     '    for suffix in (".json", ".refused.json"):\n        (STORE / ".usage" / f"{file.stem}{suffix}").unlink(missing_ok=True)\n',
     ""),
    ("delete-keeps-the-hold", "switch", "switch",
     '    for marker in (".hold", LAST):\n',
     "    for marker in (LAST,):\n"),
    ("delete-active-key-unsaid", "switch", "keys", "        emptied = forget_key(file)\n",
     "        forget_key(file)\n        emptied = False\n"),
    ("api-key-left-unsaid", "usage", "auto", '"not readable" if anthropic_api_key(account) else "-"', '"-"'),
    ("api-key-note-missing", "switch", "auto", '    if "not readable" in LEFT_OF.values():\n', "    if False:\n"),
    ("temp-files-of-others-removed", "switch", "keys", "    for path in WRITING:\n",
     '    for path in (f"{CREDENTIALS}.switch", f"{CONFIG}.switch", f"{settings_target()}.switch"):\n'),
    ("temp-files-left", "switch", "keys",
     '    for path in {f"{file}.switch" for path in (CREDENTIALS, CONFIG, SETTINGS) for file in (path, '
     "real_path(path))}:\n"
     "        with contextlib.suppress(OSError):\n"
     "            os.remove(path)\n"
     "    recover_refreshes()\n",
     "    recover_refreshes()\n"),
    # What only Windows does to the gateway keys.
    ("key-read-only-attribute-ignored", "switch", "keys",
     "    if WINDOWS and target.is_file() and not os.access(target, os.W_OK):\n", "    if False:\n"),
    ("key-folder-acl-ignored", "switch", "keys", "    if not WINDOWS:\n        return os.access(folder, os.W_OK)\n",
     "    if True:\n        return os.access(folder, os.W_OK)\n"),
    ("key-token-bom-kept", "switch", "keys",
     '            token = sys.stdin.buffer.readline().decode("utf-8-sig", errors="replace")\n',
     '            token = sys.stdin.buffer.readline().decode("utf-8", errors="replace")\n'),
    ("settings-bom-unread", "switch", "keys",
     '    return json.loads(pathlib.Path(path).read_text(encoding="utf-8-sig"))\n',
     '    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))\n'),
    ("key-name-unsafe", "switch", "keys", '    return STORE / ("key_" + re.sub(r"[^\\w@.-]", "_", name) + ".json")\n',
     '    return STORE / ("key_" + name + ".json")\n'),
    # Automatic switching, which tests/test-auto.sh can't check on Windows.
    ("auto-hold-ignored", "switch", "auto", "    hold = held_file()\n    if FIVE_HOUR_FLAG.exists():\n",
     "    hold = None\n    if FIVE_HOUR_FLAG.exists():\n"),
    # An account added, and two of the same kind.
    ("auto-added-not-ranked", "switch", "auto",
     '        print(f"{done} Automatic switching {ranking_words(file, new)}:")\n'
     "        lock_store()\n"
     "        route_and_say(apply=True)\n",
     '        print(f"{done} Automatic switching {ranking_words(file, new)}:")\n'),
    ("auto-added-switch-held", "switch", "auto",
     "        switch_to(file)\n"
     "        if auto_on():\n"
     "            HOLD.unlink(missing_ok=True)\n",
     "        switch_to(file)\n"
     "        if auto_on():\n"),
    ("auto-tie-active-unsent", "switch", "auto", "    best = best_of(files, hold, active)\n",
     "    best = best_of(files, hold)\n"),
    ("usage-tie-to-what-expires-first", "usage", "auto", "0 if active is not None and file == active else 1", "1"),
    ("auto-hold-outlives-its-room", "switch", "auto",
     '            write_text(HOLD, f"{best.name}\\n")\n'
     "        else:\n"
     "            HOLD.unlink(missing_ok=True)\n",
     '            write_text(HOLD, f"{best.name}\\n")\n'),
    # With the 5-hour limit counted nothing holds: automatic switching goes back to an account once its 5 hours are back.
    # On 2026-12-07 a hold on an Ultra, which has no 5-hour window, kept a machine off the Max after its 5 hours were
    # back.
    ("auto-held-with-five-hour", "switch", "auto",
     "    if not auto_on() or FIVE_HOUR_FLAG.exists():\n"
     "        return None\n"
     "    try:\n",
     "    if not auto_on():\n"
     "        return None\n"
     "    try:\n"),
    ("auto-hold-from-before-kept", "switch", "auto",
     "        # A hold from before the 5-hour limit counted goes, so it doesn't come back if the limit stops counting.\n"
     "        HOLD.unlink(missing_ok=True)\n", "        pass\n"),
    ("auto-watch-without-session", "switch", "auto",
     '        if arguments[1:] != ["--open"] and not DESKTOP_LEFT.exists() and usage_helper("sessions")[0] != 0:\n',
     "        if False:\n"),
    ("auto-watch-when-off", "switch", "auto",
     "        if not auto_on() or helper_command(USAGE_HELPER) is None:\n"
     "            return 0\n"
     '        if arguments[1:] != ["--open"]',
     "        if helper_command(USAGE_HELPER) is None:\n"
     "            return 0\n"
     '        if arguments[1:] != ["--open"]'),
    ("auto-watch-reads-too-seldom", "switch", "auto",
     "so each run reads.\n"
     '    usage_helper("read", "--max-age", "240"',
     "so each run reads.\n"
     '    usage_helper("read", "--max-age", "300"'),
    ("auto-watch-task-untouched", "switch", "auto", "        if not watch_enable(True):\n", "        if False:\n"),
    ("auto-hook-when-off", "switch", "auto",
     '    raw = sys.stdin.buffer.read(1048576) if sys.stdin is not None else b""\n    if not auto_on():\n        return 0\n',
     '    raw = sys.stdin.buffer.read(1048576) if sys.stdin is not None else b""\n'),
    ("auto-hook-any-unknown", "switch", "auto", "        if not BUDGET_WORDS.search(text.lower()):\n            return 0\n", ""),
    ("auto-hook-wakes-forever", "switch", "auto", "    if not may_wake(session):\n        return 0\n", ""),
    # A session that found no credential never sent the key: it is approved again, never refused.
    ("auto-hook-not-logged-in-refused", "switch", "auto",
     '    elif reason == "authentication_failed" and is_key(active) and "not logged in" in text.lower():\n',
     "    elif False:\n"),
    ("auto-hook-not-logged-in-spares-a-login", "switch", "auto",
     ' and is_key(active) and "not logged in" in text.lower():', ' and "not logged in" in text.lower():'),
    # A gateway's error that names another key than the active one: that key spent its budget, not the active account.
    ("auto-hook-other-key-blamed", "switch", "auto",
     "    elif named is not None and not token_ends_with(active, named):\n", "    elif False:\n"),
    ("auto-hook-named-key-not-refused", "switch", "auto",
     '                usage_helper("refuse", file, reason, text)\n', "                pass\n"),
    # The LLM proxy key dev-ai's managed mode writes, kept by no account: the hook found no account to refuse and left
    # the machine on it, spent (01/12/2026).
    ("auto-unkept-proxy-not-kept", "switch", "auto",
     '    if arguments[:2] != ["key", "import"]:\n        keep_unkept_key()\n', ""),
    ("auto-hook-refuses-the-next-account", "switch", "auto",
     "    if switched_at() > (STARTED - 1500 if asked is None else asked):\n",
     "    if False:\n"),
    ("auto-hook-trusts-an-old-error", "switch", "auto",
     "    if when is None or when <= STARTED - 60000:\n",
     "    if when is None:\n"),
    # A session asks the key it had until Claude Code took in settings.json: woken before, it met the spent key again,
    # the account the machine went to was refused for it, and the session stayed stopped (2027-01-01).
    ("auto-woken-on-the-key-left", "switch", "auto", "    wait_taken_in()\n    note_wake(session)\n", "    note_wake(session)\n"),
    ("auto-key-taken-in-at-once", "switch", "auto", "    KEY_MOVED = True\n", ""),
    ("auto-login-taken-in-late", "switch", "keys", "(TAKE_IN_MS if KEY_MOVED else 0)", "TAKE_IN_MS"),
    ("carry-on-from-the-switch", "switch", "keys", 'options += ["--moved", f"--from={asks_from()}"]', 'options.append("--moved")'),
    ("auto-hook-says-everything", "switch", "auto", "    sys.stdout = sys.stderr = LOGGING\n", ""),
    ("auto-hook-helpers-speak-to-claude", "switch", "auto",
     "            return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=LOGGING, stderr=subprocess.STDOUT,\n",
     "            return subprocess.run(command, stdin=subprocess.DEVNULL,\n"),
    ("auto-hook-old-entry-kept", "switch", "auto", "        if not hook_current():\n            set_auto_hook(True)\n",
     "        if not hook_in_settings():\n            set_auto_hook(True)\n"),
    ("auto-on-takes-every-failure-hook", "switch", "auto",
     "        entries = [kept for kept in hooks.get(event, []) if not own(kept)] + ([] if entry is None else "
     "[entry])\n",
     "        entries = [] if entry is None else [entry]\n"),
    ("auto-exec-hook-unknown", "switch", "auto",
     '        if isinstance(arguments, list) and arguments[-1:] == ["hook"] \\\n', "        if False \\\n"),
    ("auto-hook-through-a-shell", "switch", "auto",
     '    return {"type": "command", **windowless(script, "hook"), "asyncRewake": True, "timeout": 120}\n',
     '    run = windowless(script, "hook")\n'
     '    return {"type": "command", "command": " ".join([run["command"], *run["args"]]), "asyncRewake": True, '
     '"timeout": 120}\n'),
    ("auto-hook-console-window", "switch", "auto", '    launcher = shutil.which("pyw.exe")\n', "    launcher = None\n"),
    ("auto-switch-time-of-a-login-unnoted", "switch", "auto",
     "    note_switch()\n"
     "    dialog_off()\n"
     "    warn_environment(file)\n"
     "    remind_overrides(file)\n"
     "    check_login_keys()\n",
     "    dialog_off()\n"
     "    warn_environment(file)\n"
     "    remind_overrides(file)\n"
     "    check_login_keys()\n"),
    ("auto-switch-time-of-a-key-unnoted", "switch", "auto",
     "    note_switch()\n"
     "    dialog_off()\n"
     "    warn_environment(file)\n"
     "    remind_overrides(file)\n"
     '    print(f"Switched to {account.label}, a gateway key.',
     "    dialog_off()\n"
     "    warn_environment(file)\n"
     "    remind_overrides(file)\n"
     '    print(f"Switched to {account.label}, a gateway key.'),
    ("auto-order-ignored", "switch", "auto",
     '        order = ORDER_FILE.read_text(encoding="utf-8").splitlines()[0].split()\n', "        order = []\n"),
    ("auto-order-twice", "switch", "auto", '        if kind in order:\n            die(f"{kind} is twice in the order.")\n', ""),
    ("auto-order-not-routed", "switch", "auto",
     "        ACCOUNT_ORDER.unlink(missing_ok=True)\n"
     "        if auto_on() and not route(apply=True):\n",
     "        ACCOUNT_ORDER.unlink(missing_ok=True)\n"
     "        if False:\n"),
    ("auto-renewed-key-still-refused", "switch", "auto",
     "    store_key(file, token_dated(data))\n"
     "    forget_refusal(file)\n",
     "    store_key(file, token_dated(data))\n"),
    ("auto-list-without-left", "switch", "auto", "    live = active_file()\n    read_left()\n", "    live = active_file()\n"),
    # An order of your own, and the 5-hour limit when it counts.
    ("order-not-used-by-the-watch", "switch", "auto",
     '",".join(auto_order()), "--saved", ACCOUNT_ORDER, *window_flag(), *files)',
     '",".join(auto_order()), *window_flag(), *files)'),
    ("five-hour-flag-ignored", "switch", "auto", '    return ["--five-hour"] if FIVE_HOUR_FLAG.exists() else []\n',
     "    return []\n"),
    ("five-hour-not-routed", "switch", "auto",
     "    elif GROUP == ACTIVE_GROUP and not route():\n",
     "    elif False:\n"),
    ("order-not-routed", "switch", "auto",
     "    if CHANGED and GROUP == ACTIVE_GROUP and auto_on() and not route(apply=True):\n",
     "    if False:\n"),
    ("auto-order-keeps-your-order", "switch", "auto",
     "        # The kinds take the place of an order of your own.\n        ACCOUNT_ORDER.unlink(missing_ok=True)\n", ""),
    ("delete-keeps-its-place", "switch", "auto",
     "    kept = [line for line in lines if line != name]\n"
     "    if kept:\n"
     "        write_text(order,",
     "    kept = lines\n"
     "    if kept:\n"
     "        write_text(order,"),
    ("order-twice-allowed", "switch", "auto",
     "                if file in new:\n"
     '                    fail("invalid", f"{name} is twice in the order.")\n',
     ""),
    ("order-not-reserved", "switch", "auto",
     '"rename", "delete", "order", "backup",',
     '"rename", "delete", "backup",'),
    ("list-in-the-order-of-files", "switch", "auto", "    for file in ordered_accounts():\n",
     "    for file in accounts():\n"),
    ("order-without-usage-ignored", "switch", "prompt", "    for name in saved_names():\n", "    for name in []:\n"),
    ("usage-saved-order-ignored", "usage", "auto",
     "                                           saved_order(arguments.saved))\n              if accounts[file]",
     "                                           [])\n              if accounts[file]"),
    ("usage-order-command-without-saved", "usage", "auto",
     "                            saved_order(arguments.saved)):\n        print(file)\n",
     "                            []):\n        print(file)\n"),
    ("usage-saved-not-strict", "usage", "auto", "        if name in place:\n            return (0, place[name])\n", ""),
    ("usage-saved-order-in-the-code-page", "usage", "auto",
     '        text = pathlib.Path(path).read_text(encoding="utf-8-sig") if path else ""\n',
     '        text = pathlib.Path(path).read_text() if path else ""\n'),
    ("usage-window-ignored", "usage", "auto", 'spent(reading.get("window"), now) if window else None]', "None]"),
    ("usage-left-window-unsaid", "usage", "auto",
     '    until = spent(reading.get("window"), now) if window and remaining >= 1 else None\n', "    until = None\n"),
    ("usage-left-flag-ignored", "usage", "auto", "left_text(file, account, now, arguments.five_hour)",
     "left_text(file, account, now)"),
    ("usage-why-window-named-week", "usage", "auto",
     '    limit = "weekly" if spent(reading.get("weekly"), now) else "5-hour"\n', '    limit = "weekly"\n'),
    ("usage-best-window-ignored", "usage", "auto",
     "usable(file, accounts[file], now, window, shared.get(file, ()))]",
     "usable(file, accounts[file], now, False, shared.get(file, ()))]"),
    # The list claude-switch opens in a terminal, driven by its keys in a console of its own.
    ("prompt-move-not-kept", "switch", "prompt", "        save_order(files)\n", ""),
    ("prompt-five-hour-box-dead", "switch", "prompt",
     '                run([sys.executable, "-I", str(SELF), "auto", "5-hour", "off" if FIVE_HOUR_FLAG.exists() else "on"])\n',
     "                pass\n"),
    ("prompt-space-switches", "switch", "prompt",
     "                # Space switches nothing: it's too easy to hit.\n                if key == \" \":\n                    continue\n",
     ""),
    # A row releases the account chosen by hand, with Enter alone.
    ("prompt-release-unshown", "switch", "prompt", "    if menu.held is not None:\n        lines.append(",
     "    if False:\n        lines.append("),
    ("prompt-release-out-of-reach", "switch", "prompt",
     "            menu.selected = count + (1 if menu.held is None else 2)\n", "            menu.selected = count + 1\n"),
    ("prompt-release-keeps-the-hold", "switch", "prompt",
     "    HOLD.unlink(missing_ok=True)\n"
     '    print(f"{read_account(held).label} no longer holds the machine',
     '    print(f"{read_account(held).label} no longer holds the machine'),
    ("prompt-space-releases", "switch", "prompt",
     "                # Space lets go of nothing either: the machine could switch.\n"
     '                if key == " ":\n'
     "                    continue\n",
     ""),
    ("prompt-ctrl-d-ignored", "switch", "prompt", '        elif key in ("q", "Q", "\\x1b", "\\x04"):\n',
     '        elif key in ("q", "Q", "\\x1b"):\n'),
    ("prompt-esc-ignored", "switch", "prompt", '        elif key in ("q", "Q", "\\x1b", "\\x04"):\n',
     '        elif key in ("q", "Q", "\\x04"):\n'),
    ("prompt-cursor-left-hidden", "switch", "prompt", '            sys.stdout.write("\\x1b[?25h\\x1b[?7h")\n',
     "            pass\n"),
    ("prompt-not-in-place", "switch", "prompt", '        drawn.append(f"\\x1b[{menu.drawn}A")\n', "        pass\n"),
    ("prompt-escapes-on-a-dumb-terminal", "switch", "prompt",
     '        menu.fancy = os.environ.get("TERM") != "dumb" and console_escapes()\n',
     "        menu.fancy = console_escapes()\n"),
    ("prompt-opens-on-the-first", "switch", "prompt", "            if file == menu.live:\n                menu.selected = index\n",
     ""),
    ("prompt-chosen-lost-after-an-action", "switch", "prompt",
     "            if file == menu.chosen:\n                menu.selected = index\n", ""),
    ("prompt-rename-another", "switch", "prompt", "            prompt_rename(menu.chosen)\n",
     "            prompt_rename(menu.files[0])\n"),
    # What only Windows does in the list: the keys from the console, the modes it changes and gives back.
    ("prompt-shift-unread", "switch", "prompt", "            modifiers = 1 + shift + 2 * alt + 4 * ctrl\n",
     "            modifiers = 1 + 2 * alt + 4 * ctrl\n"),
    ("prompt-key-up-read", "switch", "prompt", " or record.EventType != 1 or not record.Event.KeyEvent.bKeyDown:",
     " or record.EventType != 1:"),
    ("prompt-console-sequence-cut", "switch", "prompt",
     "    return whole_sequence(key, lambda: console_event(0.05)[0])\n", "    return key\n"),
    ("prompt-console-sequence-unseen", "switch", "prompt", " else char), not key.wVirtualKeyCode\n",
     " else char), False\n"),
    ("prompt-console-modes-kept", "switch", "prompt", "    restore_console()\n    if STUB is not None:\n",
     "    if STUB is not None:\n"),
    ("prompt-escapes-unprocessed", "switch", "prompt", "and console_escapes()\n", "and False\n"),
    ("prompt-waits-past-a-stop", "switch", "prompt", "        wait = 100 if deadline is None else",
     "        wait = 0xFFFFFFFF if deadline is None else"),
    ("auto-desktop-asks", "switch", "auto",
     "    if AUTO or JSON:\n"
     "        # A Desktop restarted",
     "    if JSON:\n"
     "        # A Desktop restarted"),
    # Claude Desktop runs the hook of one of its Code sessions.
    ("auto-desktop-kept-unsaid", "switch", "auto", "    if status == 6:\n        desktop_left()\n",
     "    if status == 6:\n"),
    # The watch brings a Desktop left behind along, once none of its sessions is in the middle of a turn, one time.
    ("auto-desktop-left-behind", "switch", "auto", "        desktop_catches_up()\n        go_on_again()\n",
     "        go_on_again()\n"),
    ("auto-desktop-left-turn-cut", "switch", "auto", ' or is_key(active) or usage_helper("busy")[0] == 0:\n',
     " or is_key(active):\n"),
    ("auto-desktop-left-forgotten-on-a-key", "switch", "auto", ' or is_key(active) or usage_helper("busy")[0] == 0:\n',
     ' or usage_helper("busy")[0] == 0:\n'),
    ("auto-desktop-left-tried-again", "switch", "auto",
     "        AUTO = False\n        DESKTOP_LEFT.unlink(missing_ok=True)\n", "        AUTO = False\n"),
    ("auto-desktop-left-until-a-session-opens", "switch", "auto",
     'if arguments[1:] != ["--open"] and not DESKTOP_LEFT.exists() and ', 'if arguments[1:] != ["--open"] and '),
    ("auto-desktop-left-by-hand", "switch", "auto", '    if AUTO:\n        write_text(DESKTOP_LEFT, "")\n',
     '    write_text(DESKTOP_LEFT, "")\n'),
    ("auto-desktop-not-closed-unsaid", "switch", "auto",
     '    if run(helper + ["quit"]) != 0:\n        desktop_left()\n', '    if run(helper + ["quit"]) != 0:\n'),
    ("auto-desktop-not-switched-unsaid", "switch", "auto", "    if not moved:\n        desktop_left()\n", ""),
    ("auto-desktop-already-there-said", "switch", "auto", "    elif moved:\n", "    else:\n"),
    ("auto-desktop-follows-unsaid", "switch", "auto", "    if DESKTOP_KEPT and DESKTOP_LEFT.exists():\n",
     "    if False:\n"),
    ("auto-desktop-session-woken", "switch", "auto",
     '    if helper is not None and run(helper + ["inside"]) == 0:\n', "    if False:\n"),
    ("auto-log-not-cut-by-the-hook", "switch", "auto",
     "    make_store()\n"
     "    trim_log()\n"
     "    HOOK_ERR = ",
     "    make_store()\n"
     "    HOOK_ERR = "),
    ("auto-log-not-cut-by-the-watch", "switch", "auto",
     "    trim_log()\n"
     "    refresh_hooks()\n"
     "    learn_models()\n"
     "    route()\n",
     "    refresh_hooks()\n"
     "    learn_models()\n"
     "    route()\n"),
    ("auto-log-cut-after-the-hook-opens-it", "switch", "auto",
     "    trim_log()\n"
     '    HOOK_ERR = sys.stdout if os.environ.get("CLAUDE_SWITCH_ALONE") else sys.stderr\n'
     '    LOGGING = open(AUTO_LOG, "a", encoding="utf-8", errors="replace", buffering=1)\n',
     '    HOOK_ERR = sys.stdout if os.environ.get("CLAUDE_SWITCH_ALONE") else sys.stderr\n'
     '    LOGGING = open(AUTO_LOG, "a", encoding="utf-8", errors="replace", buffering=1)\n'
     "    trim_log()\n"),
    ("auto-hook-program-unknown", "switch", "auto", "for part in [command, *arguments]", "for part in arguments"),
    # An account signed in again is ranked with the others at once, as one added is: on 2026-12-07 the machine stayed on
    # an account at its limit after the other one was signed in again, until a switch by hand.
    ("auto-renewed-login-unranked", "switch", "auto",
     "        elif auto_on():\n"
     "            # A renewed login brings back an account automatic switching couldn't take while it was signed out, maybe\n"
     "            # the best one now: the account in use can have met its limit meanwhile.\n"
     "            after_adding(file, False, renewed)\n", ""),
    # Automatic switching renews the login the machine is on before it reads, where no session renews it: on 2026-12-07
    # a reading 12 days old kept a machine where only Claude Desktop runs on an account at its limit.
    ("auto-live-login-left-to-run-out", "switch", "auto", "    renew_live()\n    active = active_file()\n",
     "    active = active_file()\n"),
    ("auto-status-reads-a-stale-login", "switch", "auto",
     "    renew_live()\n"
     "    files = list(GROUP_FILES)\n"
     '    usage_helper("read", "--timeout", "5",',
     "    files = list(GROUP_FILES)\n"
     '    usage_helper("read", "--timeout", "5",'),
    # claude auth status renews no login once the migrations are done, and the list reads with the renewed one too: on
    # 2026-12-31 an account at its limit had 17% left by a reading 29 hours old, and the machine went back to it.
    ("auto-live-login-status-alone", "switch", "auto", '    live_claude(CLAUDE_SECONDS, "plugin", "list")\n',
     '    live_claude(CLAUDE_SECONDS, "auth", "status")\n'),
    ("auto-read-only-login-renewed", "switch", "auto", "    if os.access(CREDENTIALS, os.W_OK):\n        live_claude(",
     "    if True:\n        live_claude("),
    ("auto-login-not-renewed-unsaid", "switch", "auto", "    elif left <= READABLE_MS:\n", "    elif False:\n"),
    ("list-reads-a-stale-login", "switch", "auto", "    renew_live(quiet=True)\n    live = active_file()\n",
     "    live = active_file()\n"),
    ("prompt-reads-a-stale-login", "switch", "auto", "    renew_live(quiet=True)\n    unlock_store()\n",
     "    unlock_store()\n"),
    ("list-json-reads-a-stale-login", "switch", "auto", "    if refresh:\n        renew_live(quiet=True)\n", ""),
    ("list-says-a-login-renewed", "switch", "auto", "        if not quiet:\n            print(f\"{account.label}: refreshed",
     "        if True:\n            print(f\"{account.label}: refreshed"),
    ("list-old-reading-undated", "usage", "auto", "{old_reading(file, account, now) if text != '-' else ''}", ""),
    ("list-recent-reading-dated", "usage", "auto", "OLD_READING = 60 * MINUTE\n", "OLD_READING = 0\n"),
    # The error a session met says when its limit resets, where the account can't be read.
    ("hook-limit-of-the-error-ignored", "switch", "auto", 'usage_helper("refuse", f"--transcript={transcript}", active,',
     'usage_helper("refuse", active,'),
    ("usage-limit-of-an-old-error", "usage", "auto",
     '    if failed is None or (epoch_ms(failed.get("timestamp")) or 0) <= now - MINUTE:\n', "    if failed is None:\n"),
    ("usage-limit-that-reset", "usage", "auto", "    if resets is None or resets <= now:\n        return None\n    name = ",
     "    if resets is None:\n        return None\n    name = "),
    ("usage-limit-of-the-error-over-a-reading", "usage", "auto",
     'if not binding and reading.get("error") else None\n', "if not binding else None\n"),
    ("usage-limit-of-the-error-unnamed", "usage", "auto", "resets, [name] if name else []\n", "resets, []\n"),
    ("auto-renewed-ahead-of-time", "switch", "auto", "    if expires <= 0 or expires - now_ms() > RENEW_AHEAD_MS:\n",
     "    if expires <= 0:\n"),
    ("auto-renewed-once-run-out-alone", "switch", "auto", "RENEW_AHEAD_MS = 5 * 60 * 1000\n", "RENEW_AHEAD_MS = 0\n"),
    ("auto-renews-a-login-with-no-end", "switch", "auto",
     "    if expires <= 0 or expires - now_ms() > RENEW_AHEAD_MS:\n", "    if expires - now_ms() > RENEW_AHEAD_MS:\n"),
    ("auto-renews-the-login-beside-a-key", "switch", "auto", "    if file is None or active_file() != file:\n",
     "    if file is None:\n"),
    ("auto-renewal-with-the-session-environment", "switch", "auto",
     '    env = dict(claude_env(), DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",\n'
     '               ENABLE_CLAUDEAI_MCP_SERVERS="false", PWD=str(HOME))\n',
     '    env = dict(os.environ, DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",\n'
     '               ENABLE_CLAUDEAI_MCP_SERVERS="false", PWD=str(HOME))\n'),
    ("auto-renewal-unsaved", "switch", "auto", "    if left > RENEW_AHEAD_MS:\n        save_live()\n",
     "    if left > RENEW_AHEAD_MS:\n"),
    ("auto-renewal-said-when-nothing-changed", "switch", "auto", "    if left > RENEW_AHEAD_MS:\n", "    if True:\n"),
    ("auto-refused-login-unmarked", "switch", "auto",
     "        mark_signed_out(file)\n"
     '        print(f"{account.label}: the login was refused, sign in again: {login_hint(account.label)}")\n',
     '        print(f"{account.label}: the login was refused, sign in again: {login_hint(account.label)}")\n'),
    ("auto-refused-login-unsaid", "switch", "auto",
     '    notify_once(f"dead:{file.name}", f"Claude account {label} is signed out", f"Sign in again: '
     '{login_hint(label)}")\n',
     ""),
    ("auto-gone-login-refused", "switch", "auto",
     "    if not isinstance(login, dict):\n        return\n    account = read_account(file)\n",
     "    account = read_account(file)\n"),
    # What only Windows does in usage.py.
    ("usage-session-by-pid-alone", "usage", "auto",
     "    if running is not None and (started is None or running == str(started)):\n", "    if running is not None:\n"),
    ("usage-ended-process-runs", "usage", "auto",
     "            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:\n"
     "                return None\n", ""),
    ("usage-output-in-the-code-page", "usage", "auto",
     '                stream.reconfigure(encoding="utf-8", errors="replace")\n', "                pass\n"),
    # Remote Control comes back after a switch to another claude.ai account: what the switch starts.
    ("remote-not-remembered", "switch", "auto",
     '    remote_save("aside" if token else "save")\n'
     "    apply_account(file)\n",
     "    apply_account(file)\n"),
    ("remote-not-followed", "switch", "auto",
     '            apart([sys.executable, "-I", str(SELF), "remote"], scope=True)\n', "            pass\n"),
    ("remote-switch-waits-for-the-sessions", "switch", "auto",
     "                return subprocess.Popen(command, creationflags=flags, **streams)\n",
     "                process = subprocess.Popen(command, creationflags=flags, **streams)\n"
     "                process.wait()\n"
     "                return process\n"),
    ("remote-follower-holds-the-store", "switch", "auto",
     "        # It waits for the sessions for minutes, so it doesn't lock the store.\n",
     "        lock_store()\n"),
    ("remote-back-unsaid", "switch", "auto", '        notify("Remote Control is back", ',
     '        print("Remote Control is back", '),
    ("remote-lost-unsaid", "switch", "auto", '        notify(f"Remote Control is off in ', '        print(f"Remote Control is off in '),
    ("remote-name-free", "switch", "auto",
     '            "remote", "use", "add",',
     '            "use", "add",'),
    # A better account waits while Remote Control runs where nothing can bring it back.
    ("remote-held-ignored", "switch", "auto", "    if ROUTED_HELD:\n        staying, going",
     "    if False:\n        staying, going"),
    ("remote-held-when-needed", "switch", "auto",
     '    if usage_helper("why", *window_flag(), active)[0] == 0:\n'
     "        return None\n"
     '    status, output = usage_helper("remote", "held"',
     '    status, output = usage_helper("remote", "held"'),
    ("remote-held-for-a-key", "switch", "auto",
     "    if not every and (is_key(best) or best == live_file()):\n",
     "    if not every and best == live_file():\n"),
    # With the 5-hour limit counted, the machine goes back to an account once its 5 hours are back, Remote Control or not.
    ("remote-held-with-five-hour", "switch", "auto",
     "    # Control goes with it from those sessions.\n    if FIVE_HOUR_FLAG.exists():\n        return None\n",
     "    # Control goes with it from those sessions.\n"),
    # A full account is read again: the Reset of claude.ai gives its room back before its time.
    ("full-account-not-read-again", "usage", "auto", "        jobs.append((file, account, previous))\n",
     "        if full_until(previous, now, arguments.five_hour):\n            continue\n"
     "        jobs.append((file, account, previous))\n"),
    # The refusal a limit caused ends once a reading taken after it shows no limit reached, and only that refusal.
    ("limit-refusal-never-lifted", "usage", "auto",
     "        return None if room_again(refusal, load(reading_path(file)), now) else refusal\n",
     "        return refusal\n"),
    ("limit-refusal-lifted-while-shown", "usage", "auto",
     '        if not entry or entry.get("used") is None or entry["used"] >= 100:\n'
     "            return False\n"
     "    return True\n",
     '        if not entry or entry.get("used") is None:\n'
     "            return False\n"
     "    return True\n"),
    ("refusal-lifted-without-a-limit", "usage", "auto",
     "    if not isinstance(names, list) or not names or not reading:\n"
     "        return False\n",
     "    if not isinstance(names, list) or not names or not reading:\n"
     "        return bool(reading)\n"),
    ("refusal-lifted-by-an-older-reading", "usage", "auto",
     '    if (reading.get("at") or 0) <= (refusal.get("at") or 0):\n'
     "        return False\n",
     ""),
    ("limit-refusal-unmarked", "usage", "auto",
     "            limits = [name for _, _, name in used_up(reading, now)]\n",
     ""),
    ("remote-held-said-each-time", "switch", "auto", '        notify_once("remote-held", f"It stays on {staying}",\n',
     '        notify(f"It stays on {staying}",\n'),
    ("remote-held-unsaid-by-auto", "switch", "auto", '        if waiting:\n            print(f"It waits to go there',
     '        if False:\n            print(f"It waits to go there'),
    ("remote-held-unsaid-when-it-stays", "switch", "auto",
     "        elif ROUTED_HELD:\n",
     "        elif False:\n"),
    # What brings Remote Control back types only where it can't do harm, once, and in the console of the session.
    ("remote-held-every-session", "usage", "auto",
     '    return [session for session in running_sessions() if isinstance(session.get("bridgeSessionId"), str)]\n',
     "    return list(running_sessions())\n"),
    ("remote-saves-remote-control-alone", "usage", "auto", "        for session in running_sessions():\n",
     "        for session in with_remote_control():\n"),
    ("save-resets-a-waiting-session", "usage", "auto",
     "            if fresh or (remote and not following):\n",
     "            if True:\n"),
    ("remote-types-into-desktop", "usage", "auto",
     '        return "console" if session.get("entrypoint") == "cli" else None\n', '        return "console"\n'),
    ("remote-held-in-a-console-it-cant-read", "usage", "auto",
     '        return pane is not None and console(session.get("pid"), "line") is not None\n',
     "        return pane is not None\n"),
    ("remote-held-outside-a-terminal-unsaid", "usage", "auto",
     '            if arguments.all or (not in_its_pane(session) and not through_root(session, ("bound", "free")))]\n',
     "            if arguments.all]\n"),
    ("remote-keys-into-a-dialog", "usage", "auto",
     "    if status in TAKES_KEY and press(entry, tries, status in AT_PROMPT):\n",
     "    if press(entry, tries, status in AT_PROMPT):\n"),
    # Claude Code records shell, not idle, for a session at its prompt while a command of its own runs in the
    # background: a Monitor kept Remote Control off in such a session after the switch of 2026-12-04.
    ("remote-waits-for-idle-alone", "usage", "auto",
     "    if status in TAKES_KEY and press(entry, tries, status in AT_PROMPT):\n",
     '    if status == "idle" and press(entry, tries, status in AT_PROMPT):\n'),
    # A busy session takes the key, and its turn goes on: two sessions busy for a quarter of an hour kept Remote
    # Control off after the switch of 2026-12-07, and one of them lost it for good.
    ("remote-waits-for-the-prompt", "usage", "auto", 'TAKES_KEY = AT_PROMPT + ("busy",)\n', "TAKES_KEY = AT_PROMPT\n"),
    ("remote-types-while-busy", "usage", "auto",
     "    if status in TAKES_KEY and press(entry, tries, status in AT_PROMPT):\n",
     "    if status in TAKES_KEY and press(entry, tries, True):\n"),
    # Remote Control keeps the name of a session after a switch only when /remote-control runs with it: the sessions
    # named with --name came back under names Claude Code made up after the switch of 2026-12-07.
    ("remote-name-claude-code-made-kept", "usage", "auto",
     '    return name if session.get("nameSource") == "user" and name.isprintable() else None\n',
     "    return name if name.isprintable() else None\n"),
    # A key in a console carries one UTF-16 unit, so remote console can't type a letter past U+FFFF: the session would
    # wait for a key that never goes.
    # Elsewhere the session of Remote Control is renamed once it's back, through the endpoint Claude Code renames a
    # session with, with the login of the account the machine is on.
    ("remote-rename-left-out", "usage", "auto",
     '            entry["back"] = now\n'
     "            rename(session)\n",
     '            entry["back"] = now\n'),
    ("remote-rename-of-any-id", "usage", "auto", " or not BRIDGE_ID.fullmatch(bridge):\n", ":\n"),
    ("remote-rename-without-a-login", "usage", "auto",
     "    if not isinstance(token, str) or not token or not isinstance(organization, str) or not organization:\n"
     "        return\n", ""),
    ("remote-rename-outside-the-organization", "usage", "auto", ', "x-organization-uuid": organization})', "})"),
    # No login of Claude Code holds its organization on Windows: it's the one of the account in ~/.claude.json.
    ("remote-rename-without-the-organization-of-the-account", "usage", "auto",
     '    organization = organization or ((load(CLAUDE_JSON) or {}).get("oauthAccount") or {}).get("organizationUuid")\n',
     ""),
    ("remote-rename-not-where-v1-is-retired", "usage", "auto",
     "        if not retired(error):\n            return\n", "        return\n"),
    # A session that waits on you, at a permission prompt or a question, is waited for as long as it waits, but not one
    # that waits on a dialog of its own: a session left on a permission prompt was given up 15 minutes after the switch
    # of 2026-12-07.
    ("remote-asked-unnoticed", "usage", "auto", '        entry["asked"] = now\n', "        pass\n"),
    ("remote-asked-ignored", "usage", "auto",
     'now - max(entry.get("since", now), entry.get("asked") or 0) > REMOTE_WAIT * 1000:',
     'now - entry.get("since", now) > REMOTE_WAIT * 1000:'),
    ("remote-any-dialog-holds-the-wait", "usage", "auto",
     '    if session.get("status") == "waiting" and session.get("waitingFor") != OPEN_DIALOG:\n'
     "        # It waits on you, for as long as you're away maybe: the wait starts again once you answered.\n"
     '        entry["asked"]',
     '    if session.get("status") == "waiting":\n'
     '        entry["asked"]'),
    ("remote-types-over-text", "usage", "auto", '    if text in PROMPTS and x == len(text) + 1:\n        return "empty"\n',
     '    if True:\n        return "empty"\n'),
    ("remote-tries-at-once", "usage", "auto",
     '    if entry.get("typed") and now - entry["typed"] <= REMOTE_BACK * 1000:\n', "    if False:\n"),
    # Claude Code keeps Remote Control on for 10 seconds after it dropped it, and until then /remote-control opens a
    # dialog the session waits on, where the next key does nothing. Esc closes it in the console of the session.
    ("remote-before-it-is-off", "usage", "auto",
     '    if now - (entry.get("dropped") or entry.get("since", now)) < REMOTE_OFF * 1000:\n        return None\n', ""),
    ("remote-off-counted-from-the-switch", "usage", "auto", '            entry["dropped"] = now\n', ""),
    ("remote-dialog-left-open", "usage", "auto",
     '        if pane and session.get("status") == "waiting" and remote_dialog(pane, entry.get("pid")):\n',
     "        if False:\n"),
    ("remote-dialog-without-its-words", "usage", "auto",
     "    return any(line.endswith(DIALOG) for line in screen_of(pane, pid) or ())\n",
     "    return screen_of(pane, pid) is not None\n"),
    ("remote-dialog-at-a-prompt", "usage", "auto", 'if pane and session.get("status") == "waiting" and remote_dialog(',
     "if pane and remote_dialog("),
    ("remote-dialog-tried-again-at-once", "usage", "auto", '            entry["dropped"] = now_ms()\n', ""),
    ("remote-dialog-escape-again-and-again", "usage", "auto", '            entry["typed"] = None\n', ""),
    ("remote-console-without-escape", "usage", "auto", '        keys = {"enter": "\\r", "escape": "\\x1b", "text": given}',
     '        keys = {"enter": "\\r", "text": given}'),
    ("remote-console-screen-the-cursor-line-alone", "usage", "auto",
     "range(buffer.srWindow.Top, buffer.srWindow.Bottom + 1)",
     "range(buffer.dwCursorPosition.Y, buffer.dwCursorPosition.Y + 1)"),
    ("remote-tries-without-end", "usage", "auto", "    if tries >= REMOTE_TRIES or now - max(", "    if now - max("),
    ("remote-before-the-drop", "usage", "auto", '    if not entry.get("off"):\n', "    if False:\n"),
    ("remote-outside-a-console-said-late", "usage", "auto",
     '            return None if entry.get("pane") or through_root(session) else "lost"\n', "            return None\n"),
    ("remote-two-at-once", "usage", "auto", "        if not take(running, wait=False):\n            return 1\n", ""),
    ("remote-enter-with-the-text", "usage", "auto", '    time.sleep(0.5)\n    return send_keys(pane, pid, "Enter")\n',
     '    return send_keys(pane, pid, "Enter")\n'),
    ("remote-console-helper-in-a-console", "usage", "auto", "creationflags=subprocess.DETACHED_PROCESS)",
     "creationflags=subprocess.CREATE_NO_WINDOW)"),
    # Ctrl+X Ctrl+Q, bound to /remote-control beside the keys of the user, pressed at the prompt, a draft included.
    ("remote-key-not-bound", "usage", "auto",
     '    if key_bindings(write=True)[TELL] == "bound":\n',
     "    if False:\n"),
    ("remote-key-over-a-key-of-the-user", "usage", "auto",
     '                elif key == chord or key.startswith(f"{chord} ") \\\n'
     '                        or (key in ("ctrl+x", chord.split()[1]) and action is not None):\n',
     "                elif False:\n"),
    ("remote-key-over-the-second-key-of-the-user", "usage", "auto",
     '(key in ("ctrl+x", chord.split()[1]) and action is not None)', '(key == "ctrl+x" and action is not None)'),
    ("remote-key-in-a-broken-file", "usage", "auto",
     "    except (OSError, ValueError):\n        return dict.fromkeys(BINDINGS)\n    blocks = ",
     '    except (OSError, ValueError):\n        data = {"bindings": []}\n    blocks = '),
    ("remote-key-without-the-bindings-of-the-user", "usage", "auto",
     '    for chord in free:\n        chat["bindings"][chord] = BINDINGS[chord]\n',
     '    chat["bindings"] = {chord: BINDINGS[chord] for chord in free}\n'),
    ("remote-key-written-crlf", "usage", "auto",
     '                  newline="\\n") as handle:\n            handle.write(json.dumps(data, indent=2) + "\\n")\n',
     '                  newline=None) as handle:\n            handle.write(json.dumps(data, indent=2) + "\\n")\n'),
    ("remote-key-read-only-flag-copied", "usage", "auto", "        if not WINDOWS:\n            os.chmod(temporary, mode)\n",
     "        os.chmod(temporary, mode)\n"),
    ("remote-key-pressed-unbound", "usage", "auto",
     "    return bound and where is not None and press_chord(pane, pid)\n",
     "    return where is not None and press_chord(pane, pid)\n"),
    ("remote-typed-before-the-key", "usage", "auto",
     '    if typing and where == "empty" and (tries or not bound):\n',
     '    if typing and where == "empty":\n'),
    ("remote-never-typed-once-the-key-fails", "usage", "auto",
     '    if typing and where == "empty" and (tries or not bound):\n',
     '    if typing and where == "empty" and not bound:\n'),
    ("remote-chord-at-once", "usage", "auto", "    time.sleep(0.3)\n    return send_keys(pane, pid, key)\n",
     "    return send_keys(pane, pid, key)\n"),
    ("remote-chord-as-letters", "usage", "auto", "            keys = chr(ord(given.upper()) & 0x1F) if len(given) == 1",
     "            keys = given if len(given) == 1"),
    # /after-switch goes once to each running session, after Remote Control is back, only where nobody uses it.
    ("tell-before-remote-control", "usage", "auto",
     '    return entry.get("remote", True) and entry.get("back") is None and entry.get("ended") is None\n',
     "    return False\n"),
    ("tell-in-a-session-in-use", "usage", "auto",
     '    if told is None and session.get("status") not in AT_PROMPT:\n        return done\n', ""),
    ("tell-waits-for-idle-alone", "usage", "auto", '    if told is None and session.get("status") not in AT_PROMPT:\n',
     '    if told is None and session.get("status") != "idle":\n'),
    ("tell-without-its-key", "usage", "auto",
     '    if key_bindings()[TELL] != "bound" or not MESSAGE.exists():\n', "    if not MESSAGE.exists():\n"),
    ("tell-at-once", "usage", "auto", "    if now - ready < REMOTE_SETTLE * 1000:\n        return None\n", ""),
    ("tell-again-at-once", "usage", "auto",
     "    if told is not None and now - told <= REMOTE_BACK * 1000:\n        return None\n", ""),
    ("tell-without-end", "usage", "auto", "    if tells >= REMOTE_TRIES or now - ready > REMOTE_WAIT * 1000:\n",
     "    if now - ready > REMOTE_WAIT * 1000:\n"),
    ("tell-took-unseen", "usage", "auto",
     '    if told is not None and ((session.get("statusUpdatedAt") or 0) >= told\n'
     '                             or session.get("status") not in AT_PROMPT):\n', "    if False:\n"),
    ("tell-took-at-a-prompt-with-a-command", "usage", "auto",
     '                             or session.get("status") not in AT_PROMPT):\n',
     '                             or session.get("status") != "idle"):\n'),
    ("tell-timed-after-the-press", "usage", "auto",
     '        entry["told"] = pressed\n',
     '        entry["told"] = now_ms()\n'),
    ("tell-presses-the-other-key", "usage", "auto",
     '    return prompt_of(pane, pid) is not None and press_chord(pane, pid, "C-r")\n',
     "    return prompt_of(pane, pid) is not None and press_chord(pane, pid)\n"),
    ("tell-key-typed-as-text", "usage", "auto",
     '    key = text in ("Enter", "Escape", "C-x", "C-q", "C-r", "C-n", "C-p")\n',
     '    key = text in ("Enter", "Escape", "C-x", "C-q", "C-n", "C-p")\n'),
    ("message-not-written", "usage", "auto",
     '    if key_bindings(write=True)[TELL] == "bound":\n'
     "        write_message()\n",
     "    key_bindings(write=True)\n"),
    ("message-over-the-users", "usage", "auto",
     "        if MESSAGE.exists() and hashlib.sha256(MESSAGE.read_bytes()).hexdigest() not in EARLIER_MESSAGES:\n"
     "            return\n", ""),
    ("message-written-crlf", "usage", "auto",
     '                  newline="\\n") as handle:\n            handle.write(MESSAGE_TEXT)\n',
     "                  newline=None) as handle:\n            handle.write(MESSAGE_TEXT)\n"),
    ("message-run-by-claude", "usage", "auto", "disable-model-invocation: true\n---\n", "---\n"),
    # The Tab completion of the gateway keys.
    ("completion-key-missing", "completion", "powershell",
     "'login', 'key', 'set',",
     "'login', 'set',"),
    ("completion-no-auto", "completion", "powershell",
     "'backup', 'refresh', 'auto',",
     "'backup', 'refresh',"),
    ("completion-no-delete", "completion", "powershell",
     "'rename', 'delete', 'order', 'backup',",
     "'rename', 'order', 'backup',"),
    ("completion-delete-without-accounts", "completion", "powershell",
     " -or $command -eq 'delete' -or $command -eq 'order'",
     " -or $command -eq 'order'"),
    ("completion-no-auto-actions", "completion", "powershell", "$candidates = 'on', 'off', 'order', '5-hour'",
     "$candidates = @()"),
    # An order of your own, and the 5-hour limit.
    ("completion-no-order", "completion", "powershell",
     "'rename', 'delete', 'order', 'backup',",
     "'rename', 'delete', 'backup',"),
    ("completion-order-without-accounts", "completion", "powershell",
     " -or $command -eq 'order' -or $command -eq 'use') {",
     " -or $command -eq 'use') {"),
    ("completion-order-takes-one", "completion", "powershell", "} elseif ($before[1].Extent.Text -eq 'order') {",
     "} elseif ($false) {"),
    ("completion-no-five-hour", "completion", "powershell",
     "} elseif ($before.Count -eq 3 -and $before[2].Extent.Text -eq '5-hour') {", "} elseif ($false) {"),
    ("completion-no-kinds", "completion", "powershell", "$candidates = 'ultra', 'max', 'key'", "$candidates = @()"),
    ("completion-keys-after-login", "completion", "powershell",
     "        if ($command -eq 'login') {\n"
     "            $candidates = @(& $accounts 'logins')\n",
     "        if ($command -eq 'login') {\n"
     "            $candidates = @(& $accounts)\n"),
    ("completion-key-actions-missing", "completion", "powershell", "$candidates = 'import', 'add', 'renew', 'remove'",
     "$candidates = @()"),
    ("completion-keys-not-renewed", "completion", "powershell",
     "if ($before[2].Extent.Text -eq 'renew' -or $before[2].Extent.Text -eq 'remove') {", "if ($false) {"),
    ("completion-like-missing", "completion", "powershell", "} elseif ($before[-1].Extent.Text -eq '--like') {",
     "} elseif ($false) {"),
    ("completion-strict-mode-unsafe", "completion", "powershell",
     "$isKey = $properties['kind'] -and $account.kind -eq 'key'", "$isKey = $account.kind -eq 'key'"),
    # The pipe of the Chrome host.
    ("pending-not-followed", "host", "chrome",
     "    threading.Thread(target=follow_pending, daemon=True).start()\n    while True:\n        try:\n"
     "            client = server.accept()\n",
     "    while True:\n        try:\n            client = server.accept()\n"),
    ("second-host-gives-up", "host", "chrome",
     "        except PermissionError:\n            time.sleep(5)\n", "        except PermissionError:\n            raise\n"),
    # What came to the Linux version since: a switch by hand turns automatic switching off, the hook and the waiter as
    # this version writes them, a request under way at the switch, and a sign-in that ended.
    ("by-hand-keeps-switching", "switch", "auto",
     "    AUTO_FLAG.unlink(missing_ok=True)\n"
     "    HOLD.unlink(missing_ok=True)\n"
     "    CHANGED = True\n"
     "    if not any_auto():\n",
     "    CHANGED = True\n"
     "    if not any_auto():\n"),
    ("by-hand-leaves-the-hooks", "switch", "auto",
     "    if not any_auto():\n"
     "        if hook_in_settings():\n"
     "            set_auto_hook(False)\n"
     "        watch_enable(False)\n"
     "    print(",
     "    print("),
    ("hook-of-a-missing-file", "switch", "protocol",
     "    script = HOOK_HELPER if HOOK_HELPER.is_file() else SELF\n",
     "    script = HOOK_HELPER\n"),
    ("hook-errors-missed", "switch", "auto",
     '"rate_limit|billing_error|authentication_failed|oauth_org_not_allowed|account_on_hold|unknown"',
     '"rate_limit|billing_error|authentication_failed|unknown"'),
    ("waiter-not-written", "switch", "auto",
     "    waiter = waiter_entry() if on else None\n",
     "    waiter = None\n"),
    ("waiter-left-by-auto-off", "switch", "auto",
     "*((event, own_wake, waiter) for event in WAKE_EVENTS)):\n",
     "*((event, own_wake, waiter) for event in (WAKE_EVENTS if on else ()))):\n"),
    ("limit-wait-not-written", "switch", "auto",
     "        env[LIMIT_WAIT] = LIMIT_WAIT_MS\n",
     "        pass\n"),
    ("limit-wait-over-the-users", "switch", "auto",
     '    if on and alt(env.get(LIMIT_WAIT), "") == "":\n',
     "    if on:\n"),
    ("limit-wait-of-the-users-taken-out", "switch", "auto",
     "    elif not on and env.get(LIMIT_WAIT) == LIMIT_WAIT_MS:\n",
     "    elif not on and LIMIT_WAIT in env:\n"),
    ("old-hooks-left-with-no-session", "switch", "auto",
     "            if hook_in_settings() and not hook_current():\n",
     "            if False:\n"),
    ("request-timed-by-its-failure", "switch", "auto",
     '    return (iso_ms(entries[failed - 1]["timestamp"]) if failed > 0 else None) or when\n',
     "    return when\n"),
    ("subagents-wake-the-session-again", "switch", "auto",
     "    if session and asked is not None and max(woken_at(session)[-1:], default=0) > asked:\n"
     "        return 0\n",
     ""),
    ("ended-sign-in-unnoted", "switch", "auto",
     "    save_live()\n"
     "    note_ended()\n",
     "    save_live()\n"),
    ("logout-taken-for-an-ended-sign-in", "switch", "auto",
     '    if not isinstance(login, dict) or login.get("accessToken") != "" or login.get("refreshToken") != "":\n',
     "    if False:\n"),
    ("json-words-left", "switch", "protocol",
     "    with contextlib.suppress(OSError):\n        os.dup2(ANSWER_FD, 1)\n    shutil.rmtree(JSON_DIR, ignore_errors=True)\n",
     "    shutil.rmtree(JSON_DIR, ignore_errors=True)\n"),
    # hook.py, which Claude Code runs: a run of claude -p ends it with every process below it.
    ("hook-works-below-the-hook", "hook", "auto",
     '    command = f\'"{shell}" /d /s /c "start "" /b "{sys.executable}" -I "{MAIN}" hook"\'\n',
     '    command = f\'"{sys.executable}" -I "{MAIN}" hook\'\n'),
    ("hook-never-apart", "hook", "auto",
     '    if os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0" \\\n',
     "    if False \\\n"),
    ("hook-words-lost", "hook", "auto",
     '    with open(2, "wb", buffering=0, closefd=False) as claude_reads:\n'
     '        claude_reads.write(words + b"\\n")\n'
     "    return 2\n",
     "    return 0\n"),
    # wake.py, the waiter of a session.
    ("wake-any-word-wakes", "wake", "wake",
     '    return words if head == "tell" and newline and words else None\n',
     "    return words or head\n"),
    ("wake-taken-unsaid", "wake", "wake",
     '                    pipe.send_bytes(b"taken")\n',
     ""),
    ("wake-ends-at-the-first-word", "wake", "wake",
     "        except (OSError, EOFError):\n",
     "        except ZeroDivisionError:\n"),
    ("wake-outlives-its-claude", "wake", "wake",
     "    threading.Thread(target=end_with, args=(claude, start, base), daemon=True).start()\n",
     ""),
    ("wake-keeps-old-records", "wake", "wake",
     "    except OSError:\n"
     "        return None\n"
     "    tidy()\n",
     "    except OSError:\n"
     "        return None\n"),
    ("wake-tidies-the-living", "wake", "wake",
     "        if pid.isdigit() and USAGE.started_at(int(pid)) != start:\n",
     "        if pid.isdigit():\n"),
    ("wake-record-left", "wake", "wake",
     "    leave(base)\n"
     "    with open(2,",
     "    with open(2,"),
    ("wake-session-of-before-kept", "wake", "wake",
     '"sessionId": hook.get("session_id")',
     '"sessionId": hook.get("session_id") if not base.with_name(f"{base.name}.json").exists() else "s1"'),
    ("wake-in-a-print-run", "wake", "wake",
     '    if attended == "1":\n',
     "    if attended:\n"),
    ("wake-not-in-a-streamed-session", "wake", "wake",
     "    if streamed and partial:\n"
     "        return True\n",
     ""),
    ("wake-in-desktop-by-its-word", "wake", "wake",
     '    if WINDOWS and os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-desktop":\n'
     "        return None\n",
     ""),
    ("wake-in-desktop-by-its-program", "wake", "wake",
     "        if DESKTOP_PROGRAM.search(program) if WINDOWS \\\n",
     "        if False if WINDOWS \\\n"),
    ("wake-without-a-store", "wake", "wake",
     "    if not USAGE.STORE.is_dir():\n"
     "        return 0\n",
     ""),
    # The menu of a usage limit, in a console of Windows.
    ("menu-left-on-any-row", "usage", "auto",
     '    return len(chosen) == 1 and re.fullmatch(rf"(?:\\d+\\. )?{re.escape(MENU_STOP)}", chosen[0]) is not None\n',
     "    return len(chosen) == 1\n"),
    ("menu-mark-of-windows-unread", "usage", "auto",
     "    return next((line[len(mark) + 1:].strip() for mark in (PROMPTS if WINDOWS else PROMPTS[:1])\n",
     "    return next((line[len(mark) + 1:].strip() for mark in PROMPTS[:1]\n"),
    # The models of an account, and what a dry run leaves.
    ("dry-run-copy-left", "switch", "models",
     "    if DRY_HOME is not None:\n"
     "        shutil.rmtree(DRY_HOME, ignore_errors=True)\n",
     "    if DRY_HOME is not None:\n"),
    ("dry-run-on-the-real-profile", "switch", "models",
     '    env.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_SWITCH_DRY="1",\n',
     '    env.update(CLAUDE_SWITCH_DRY="1",\n'),
    ("dry-run-of-any-command", "switch", "models",
     '            fail("usage", "--dry-run goes with use, auto on, order, set and own.")\n',
     "            pass\n"),
    ("own-models-lost", "switch", "models",
     '        if isinstance(entry, dict) and entry.get("seen") == value:\n',
     "        if False:\n"),
    ("picked-model-not-kept", "switch", "models",
     "    if current == written:\n"
     "        return\n"
     "    picked =",
     "    return\n"
     "    picked ="),
    ("models-of-the-key-left", "switch", "models",
     "        apply_models(models_file or live_file() or live_token())\n        follow_model(before)\n",
     "        follow_model(before)\n"),
    # install.ps1, and what -Remove takes out.
    ("version-by-the-path-git-writes", "install", "powershell",
     "            $below = & git -C $Root rev-parse --show-prefix 2>$null\n"
     "            if ($LASTEXITCODE -eq 0 -and -not $below) {\n",
     "            $top = & git -C $Root rev-parse --show-toplevel 2>$null\n"
     "            if ($LASTEXITCODE -eq 0 -and $top -and [System.IO.Path]::GetFullPath($top) -eq $Root) {\n"),
    ("version-of-the-checkout-around", "install", "powershell",
     "            if ($LASTEXITCODE -eq 0 -and -not $below) {\n", "            if ($LASTEXITCODE -eq 0) {\n"),
    ("version-changes-unsaid", "install", "powershell", '                        return "$commit-dirty"\n',
     "                        return [string]$commit\n"),
    ("install-without-the-waiter", "install", "install",
     "'hook.py', 'wake.py', 'usage.py',",
     "'hook.py', 'usage.py',"),
    ("remove-with-its-hooks-left", "install", "install",
     "        if (Test-HooksLeft) {\n"
     "            Write-Refusal (",
     "        if ($false) {\n"
     "            Write-Refusal ("),
    ("remove-without-python", "install", "install",
     "    if (-not $Python -and $found) {\n",
     "    if ($false) {\n"),
    ("remove-leaves-automatic-switching", "install", "install",
     "            foreach ($group in 'own', 'proxy') {\n",
     "            foreach ($group in @('own')) {\n"),
    ("remove-leaves-the-tasks", "install", "install",
     "        Unregister-ScheduledTask -TaskName $task.TaskName -Confirm:$false\n",
     ""),
    ("remove-leaves-the-keys", "install", "install",
     "        & $Python.Source -3 -I (Join-Path $Windows 'usage.py') remote unbind 2>$null |\n"
     '            ForEach-Object { "removed from $_" }\n',
     ""),
    ("remove-leaves-the-chrome-host", "install", "install",
     "        Remove-Item -LiteralPath $HostKey -Recurse -Force\n",
     ""),
    ("remove-leaves-the-completion", "install", "install",
     "        Remove-ProfileLine $profilePath\n",
     ""),
    ("remove-rewrites-the-profile", "install", "install",
     "    $latin = [System.Text.Encoding]::GetEncoding(28591)\n",
     "    $latin = [System.Text.Encoding]::UTF8\n"),
]


def command(suite, files):
    if suite == "switch":
        return [sys.executable, "-I", str(HERE / "test-switch.py"), str(files["switch"])]
    if suite == "keys":
        return [sys.executable, "-I", str(HERE / "test-keys.py"), str(files["switch"])]
    if suite == "auto":
        return [sys.executable, "-I", str(HERE / "test-auto.py"), str(files["switch"]), str(files["usage"]),
                str(files["hook"])]
    if suite in ("protocol", "models"):
        return [sys.executable, "-I", str(HERE / f"test-{suite}.py"), str(files["switch"])]
    if suite == "wake":
        return [sys.executable, "-I", str(HERE / "test-wake.py"), str(files["wake"]), str(files["usage"])]
    if suite == "prompt":
        return [sys.executable, "-I", str(HERE / "test-prompt.py"), str(files["switch"])]
    if suite == "desktop":
        return [sys.executable, "-I", str(HERE / "test-desktop.py"), str(files["desktop"])]
    if suite in ("powershell", "install"):
        return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / f"test-{suite}.ps1"),
                "-Repo", str(files["repo"])]
    return [sys.executable, "-I", str(HERE / "test-chrome.py"), str(files["switch"]), str(files["host"])]


def passes(name, target, suite, source):
    """True when SUITE passes with SOURCE in the place of TARGET, in a copy."""
    folder = pathlib.Path(tempfile.mkdtemp(prefix=f"claude-switch-mutant.{name}."))
    try:
        mutated = folder / TARGETS[target].name
        mutated.write_text(source, encoding="utf-8", newline="\n")
        files = dict(TARGETS, **{target: mutated})
        for other in TOGETHER.get(target, ()):
            files[other] = folder / TARGETS[other].name
            shutil.copy2(TARGETS[other], files[other])
        if suite in ("powershell", "install"):
            files["repo"] = folder / "repo"
            shutil.copytree(WINDOWS, files["repo"] / "windows", ignore=shutil.ignore_patterns("__pycache__"))
            shared = files["repo"] / "share"
            shutil.copytree(WINDOWS.parent / "share" / "chrome-extension", shared / "chrome-extension")
            shutil.copy2(WINDOWS.parent / "share" / "version", shared / "version")
            shutil.copy2(mutated, files["repo"] / "windows" / mutated.name)
        result = subprocess.run(command(suite, files), capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=900,
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", CLAUDE_SWITCH_FAIL_FAST="1"),
                                creationflags=subprocess.CREATE_NO_WINDOW)
        return result.returncode == 0
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(mutant, failing):
    name, target, suite, text, replacement = mutant
    if (target, suite) in failing:
        return name, "unproven"
    source = TARGETS[target].read_text(encoding="utf-8")
    if source.count(text) != 1:
        return name, f"not run: the text to break appears {source.count(text)} times"
    return name, "SURVIVED" if passes(name, target, suite, source.replace(text, replacement)) else "killed"


def unbroken(target, suite):
    """True when the suite passes on the target as it is, laid out as a mutant is."""
    return passes(f"unbroken-{suite}-{target}", target, suite, TARGETS[target].read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-j", "--jobs", type=int, default=4)
    parser.add_argument("names", nargs="*")
    arguments = parser.parse_args()
    chosen = [mutant for mutant in MUTANTS if not arguments.names or mutant[0] in arguments.names]
    results = []
    with concurrent.futures.ThreadPoolExecutor(arguments.jobs) as pool:
        pairs = sorted({(target, suite) for _, target, suite, _, _ in chosen})
        failing = [pair for pair, fine in zip(pairs, pool.map(lambda pair: unbroken(*pair), pairs)) if not fine]
        for target, suite in failing:
            print(f"The suite {suite} fails on {TARGETS[target].name} as it is: its mutants prove nothing.", flush=True)
        for name, outcome in pool.map(lambda mutant: run(mutant, failing), chosen):
            results.append((name, outcome))
            print(f"{name}: {outcome}" if outcome.startswith("not run") else f"{outcome:<10} {name}", flush=True)
    killed = sum(outcome == "killed" for _, outcome in results)
    print(f"mutants: {killed} of {len(results)} killed")
    return 0 if killed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
