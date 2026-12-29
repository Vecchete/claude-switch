# Tab completion of claude-switch in PowerShell: its commands, then the accounts in ~\.claude-accounts by name or
# email, and the gateway keys where a command takes one. install.ps1 loads it from the PowerShell profiles, Windows
# PowerShell 5.1 and PowerShell 7 alike. It reads the account files and never runs claude-switch, so a Tab changes
# nothing. Where it has nothing to offer, after list or a name for instance, PowerShell completes file names as it does
# for any program.

Register-ArgumentCompleter -Native -CommandName 'claude-switch', 'claude-switch.cmd' -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)

    # The words before the one under the cursor: the command, then its arguments.
    $before = @($commandAst.CommandElements | Where-Object { $_.Extent.EndOffset -lt $cursorPosition })
    # A word typed with an opening quote comes with its closing one too. It is matched without them, and quoted again
    # when it needs it.
    $typed = "$wordToComplete"
    if ($typed -match "^(['`"])") {
        $quote = $Matches[1]
        $typed = $typed.Substring(1)
        if ($typed.EndsWith($quote)) {
            $typed = $typed.Substring(0, $typed.Length - 1)
        }
    }

    # The profile folder as claude-switch finds it: USERPROFILE on Windows, HOME elsewhere.
    $store = Join-Path $(if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }) '.claude-accounts'
    # Each name and email of the accounts: of all of them, of the claude.ai ones (logins), or the names of the keys
    # (keys), of the long-lived tokens among them (tokens), or of the others (gateways). A long-lived token holds
    # CLAUDE_CODE_OAUTH_TOKEN and neither token claude takes before it. A property is looked for before it is read, so a
    # profile with Set-StrictMode completes them too.
    $accounts = {
        param([string]$Kind = 'all')
        Get-ChildItem -LiteralPath $store -Filter '*.json' -File -ErrorAction SilentlyContinue |
            ForEach-Object {
                try {
                    $account = Get-Content -LiteralPath $_.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
                    $properties = $account.PSObject.Properties
                    $isKey = $properties['kind'] -and $account.kind -eq 'key'
                    $isToken = $false
                    if ($isKey -and $properties['env'] -and $account.env -is [System.Management.Automation.PSCustomObject]) {
                        $entries = $account.env.PSObject.Properties
                        $isToken = ($entries['CLAUDE_CODE_OAUTH_TOKEN'] -and "$($account.env.CLAUDE_CODE_OAUTH_TOKEN)" -ne '' -and
                            -not ($entries['ANTHROPIC_AUTH_TOKEN'] -and "$($account.env.ANTHROPIC_AUTH_TOKEN)" -ne '') -and
                            -not ($entries['ANTHROPIC_API_KEY'] -and "$($account.env.ANTHROPIC_API_KEY)" -ne ''))
                    }
                    if (($Kind -eq 'keys' -and -not $isKey) -or ($Kind -eq 'logins' -and $isKey) -or
                        ($Kind -eq 'tokens' -and -not $isToken) -or ($Kind -eq 'gateways' -and -not ($isKey -and -not $isToken))) {
                        return
                    }
                    $account.name
                    if (-not $isKey) {
                        $account.oauthAccount.emailAddress
                    }
                } catch {
                }
            } |
            Where-Object { $_ -is [string] -and $_ }
    }

    $candidates = @()
    if ($before.Count -eq 1) {
        if ($typed.StartsWith('-')) {
            $candidates = '-h', '--help'
        } else {
            $candidates = @('list', 'login', 'key', 'set', 'rename', 'delete', 'order', 'backup', 'refresh', 'auto',
                'use', 'group', 'help') + @(& $accounts)
        }
    } elseif ($before.Count -eq 2) {
        $command = $before[1].Extent.Text
        if ($command -eq 'login') {
            $candidates = @(& $accounts 'logins')
        } elseif ($command -eq 'rename' -or $command -eq 'delete' -or $command -eq 'order' -or $command -eq 'use') {
            $candidates = @(& $accounts)
        } elseif ($command -eq 'group') {
            $candidates = 'use', 'move'
        } elseif ($command -eq 'backup') {
            # The long-lived token that backs up a claude.ai account.
            $candidates = @(& $accounts 'tokens')
        } elseif ($command -eq 'key') {
            $candidates = 'import', 'add', 'renew', 'remove'
        } elseif ($command -eq 'set') {
            $candidates = @(& $accounts 'keys')
        } elseif ($command -eq 'refresh') {
            $candidates = '--force'
        } elseif ($command -eq 'auto') {
            $candidates = 'on', 'off', 'order', '5-hour'
        }
    } elseif ($before[1].Extent.Text -eq 'order') {
        # order takes accounts, as many as it is given.
        $candidates = @(& $accounts)
    } elseif ($before[1].Extent.Text -eq 'group') {
        # The group to use, or the account to move then the group it goes to.
        if ($before.Count -eq 3 -and $before[2].Extent.Text -eq 'use') {
            $candidates = 'own', 'proxy'
        } elseif ($before.Count -eq 3 -and $before[2].Extent.Text -eq 'move') {
            $candidates = @(& $accounts)
        } elseif ($before.Count -eq 4 -and $before[2].Extent.Text -eq 'move') {
            $candidates = 'own', 'proxy'
        }
    } elseif ($before[1].Extent.Text -eq 'backup') {
        # After the token, --of and the claude.ai account it backs up, or --none and nothing more.
        if ($before.Count -eq 3) {
            $candidates = '--of', '--none'
        } elseif ($before.Count -eq 4 -and $before[3].Extent.Text -eq '--of') {
            $candidates = @(& $accounts 'logins')
        }
    } elseif ($before[1].Extent.Text -eq 'auto') {
        # The kinds of account after auto order, on or off after auto 5-hour, --now after auto on.
        if ($before[2].Extent.Text -eq 'order') {
            $candidates = 'ultra', 'max', 'key'
        } elseif ($before.Count -eq 3 -and $before[2].Extent.Text -eq '5-hour') {
            $candidates = 'on', 'off'
        } elseif ($before.Count -eq 3 -and $before[2].Extent.Text -eq 'on') {
            $candidates = '--now'
        }
    } elseif ($before[1].Extent.Text -eq 'set') {
        # set takes --field ID=VALUE, as many as it is given: the values are free text.
        if ($before[-1].Extent.Text -ne '--field') {
            $candidates = '--field'
        }
    } elseif ($before[1].Extent.Text -eq 'key') {
        # The key or long-lived token to renew or remove, the gateway key a new one is like, --like takes no token, and
        # the claude.ai account a new token backs up.
        if ($before.Count -eq 3) {
            if ($before[2].Extent.Text -eq 'renew' -or $before[2].Extent.Text -eq 'remove') {
                $candidates = @(& $accounts 'keys')
            }
        } elseif ($before[-1].Extent.Text -eq '--like') {
            $candidates = @(& $accounts 'gateways')
        } elseif ($before[-1].Extent.Text -eq '--backup-of') {
            $candidates = @(& $accounts 'logins')
        }
    }

    $pattern = [System.Management.Automation.WildcardPattern]::Escape($typed) + '*'
    $candidates | Where-Object { $_ -like $pattern } | Select-Object -Unique | ForEach-Object {
        # As it is when nothing in it means something to PowerShell or cmd, else in single quotes, as claude-switch
        # quotes the names in its hints.
        if ($_ -match '^[\w.:/=+-][\w@.:/=+-]*$') {
            $text = $_
        } else {
            $text = "'" + ($_ -replace "'", "''") + "'"
        }
        [System.Management.Automation.CompletionResult]::new($text, $_, 'ParameterValue', $_)
    }
}
