# Checks of the PowerShell files of windows/: they parse, they are ASCII, the extension id install.ps1 computes, and
# the Tab completion through TabExpansion2 on a scratch profile. They run in Windows PowerShell 5.1 and PowerShell 7,
# on Windows and on Linux, and never touch the real ~\.claude-accounts.
# Usage: powershell -ExecutionPolicy Bypass -File windows\tests\test-powershell.ps1, or pwsh -File the same.
param([string]$Repo = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))

$ErrorActionPreference = 'Stop'
$script:passes = 0
$script:failures = @()

function Check([string]$Name, [bool]$Condition) {
    if ($Condition) {
        $script:passes++
    } else {
        $script:failures += $Name
        Write-Output "FAIL $Name"
        if ($env:CLAUDE_SWITCH_FAIL_FAST) {
            exit 1
        }
    }
}

foreach ($file in 'install.ps1', 'completion.ps1', 'notify.ps1', 'tests/run.ps1', 'tests/test-install.ps1') {
    $tokens = $null
    $parseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Repo "windows/$file"), [ref]$tokens,
        [ref]$parseErrors) | Out-Null
    Check "$file parses" ($parseErrors.Count -eq 0)
    foreach ($parseError in $parseErrors) {
        Write-Output "  line $($parseError.Extent.StartLineNumber): $($parseError.Message)"
    }
}

# Windows PowerShell 5.1 reads a script without a BOM in the ANSI code page, and cmd.exe reads a batch file in the
# OEM one: only ASCII reads the same in all of them.
foreach ($file in 'install.ps1', 'completion.ps1', 'notify.ps1', 'tests/run.ps1', 'tests/test-install.ps1',
    'claude-switch.cmd', 'chrome-host.cmd') {
    $bytes = [System.IO.File]::ReadAllBytes((Join-Path $Repo "windows/$file"))
    Check "$file is ASCII" (-not ($bytes | Where-Object { $_ -gt 127 }))
}

# The extension id that install.ps1 writes in the host manifest, from its own function.
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Repo 'windows/install.ps1'), [ref]$null,
    [ref]$null)
$function = $ast.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Get-ExtensionId'
    }, $true)
$Root = $Repo
. ([scriptblock]::Create($function.Extent.Text))
Check 'extension id: the one Chrome gives the extension' ((Get-ExtensionId) -eq 'klclebpiaondgkoelekdoimhcboaenal')

# The version install.ps1 records, from its own function: the commit of this checkout, -dirty when it has changes, as
# git says it, else what share\version of an archive holds, else unknown.
$function = $ast.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Get-Version'
    }, $true)
. ([scriptblock]::Create($function.Extent.Text))
$expected = $null
if (Get-Command 'git' -ErrorAction SilentlyContinue) {
    $expected = (& git -C $Repo rev-parse HEAD)
    if (& git -C $Repo status --porcelain) {
        $expected = "$expected-dirty"
    }
}
Check 'version: the commit of the checkout, as git says it' ((-not $expected) -or ((Get-Version) -eq $expected))
$archive = Join-Path ([System.IO.Path]::GetTempPath()) ("claude-switch-archive." + [System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Force -Path (Join-Path $archive 'share') | Out-Null
try {
    $Root = $archive
    [System.IO.File]::WriteAllText((Join-Path $archive 'share\version'), "0123456789abcdef0123456789abcdef01234567`n")
    Check 'version: an archive without .git, its share\version' ((Get-Version) -eq '0123456789abcdef0123456789abcdef01234567')
    [System.IO.File]::WriteAllText((Join-Path $archive 'share\version'), "`$Format:%H`$`n")
    Check 'version: a share\version git never filled, unknown' ((Get-Version) -eq 'unknown')
} finally {
    $Root = $Repo
    Remove-Item -LiteralPath $archive -Recurse -Force
}
# A scratch checkout, with a git that names its top as the one of MobaXterm does.
$realGit = Get-Command 'git' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($realGit) {
    function git {
        if ($args -contains '--show-toplevel') {
            $global:LASTEXITCODE = 0
            return '/drives/c/somewhere'
        }
        & $realGit.Source @args
    }
    $checkout = Join-Path ([System.IO.Path]::GetTempPath()) (
        "claude-switch-checkout." + [System.IO.Path]::GetRandomFileName())
    New-Item -ItemType Directory -Force -Path (Join-Path $checkout 'below\share') | Out-Null
    $archived = '0123456789abcdef0123456789abcdef01234567'
    try {
        & git -C $checkout -c init.defaultBranch=main init --quiet
        [System.IO.File]::WriteAllText((Join-Path $checkout 'file'), "one`n")
        [System.IO.File]::WriteAllText((Join-Path $checkout 'below\share\version'), "$archived`n")
        & git -C $checkout -c core.autocrlf=false add --all
        & git -C $checkout -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false `
            commit --quiet -m one
        $commit = & git -C $checkout rev-parse HEAD
        $Root = $checkout
        Check 'version: a checkout whose git writes the paths of Cygwin' ($commit -and (Get-Version) -eq $commit)
        [System.IO.File]::WriteAllText((Join-Path $checkout 'another'), "two`n")
        Check 'version: -dirty when the checkout has changes' ((Get-Version) -eq "$commit-dirty")
        $Root = Join-Path $checkout 'below'
        Check 'version: an archive unpacked in another checkout, its own' ((Get-Version) -eq $archived)
    } finally {
        $Root = $Repo
        Remove-Item -LiteralPath 'Function:\git'
        Remove-Item -LiteralPath $checkout -Recurse -Force
    }
}

# The completion, on the accounts of a scratch profile.
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ("claude-switch-completion." + [System.IO.Path]::GetRandomFileName())
$store = Join-Path $scratch '.claude-accounts'
New-Item -ItemType Directory -Force -Path $store | Out-Null
$userProfile = $env:USERPROFILE
$here = Get-Location
try {
    $env:USERPROFILE = $scratch
    Set-Location -LiteralPath $scratch
    function Add-Account([string]$File, [string]$Name, [string]$Email) {
        $json = @{ name = $Name; login = @{}; oauthAccount = @{ emailAddress = $Email } } | ConvertTo-Json -Depth 5
        [System.IO.File]::WriteAllText((Join-Path $store $File), $json, (New-Object System.Text.UTF8Encoding $false))
    }
    Add-Account 'lucas@example.com_aaaaaaaa.json' '' 'lucas@example.com'
    Add-Account 'lucas@example.org_bbbbbbbb.json' 'work' 'lucas@example.org'
    Add-Account 'other@example.net_cccccccc.json' 'my laptop' 'other@example.net'
    Add-Account 'x@example.com_dddddddd.json' "it's `$(New-Item -ItemType File PWNED)" 'x@example.com'
    Add-Account 'y@example.com_eeeeeeee.json' 'a,b' 'y@example.com'
    $key = @{ kind = 'key'; name = 'gw'; env = @{ ANTHROPIC_AUTH_TOKEN = 'secret' } } | ConvertTo-Json -Depth 5
    [System.IO.File]::WriteAllText((Join-Path $store 'key_gw.json'), $key, (New-Object System.Text.UTF8Encoding $false))
    Set-Content -LiteralPath (Join-Path $store 'broken.json') -Value '{not json'

    . (Join-Path $Repo 'windows/completion.ps1')

    function Complete([string]$Line) {
        @((TabExpansion2 -inputScript $Line -cursorColumn $Line.Length).CompletionMatches | ForEach-Object { $_.CompletionText })
    }
    function Offers-Ours([string[]]$Completions) {
        [bool]($Completions | Where-Object { $_ -in 'list', 'login', 'key', 'import', 'work', 'gw', 'lucas@example.com',
                '--force' })
    }

    $first = Complete 'claude-switch '
    Check 'first word: the commands' (($first -contains 'list') -and ($first -contains 'login') -and
        ($first -contains 'set') -and ($first -contains 'rename') -and ($first -contains 'refresh') -and
        ($first -contains 'help'))
    Check 'first word: the accounts by email' ($first -contains 'lucas@example.com')
    Check 'first word: the accounts by name' ($first -contains 'work')
    Check 'first word: no empty name' (-not ($first -contains "''"))
    $lu = Complete 'claude-switch lu'
    Check 'a prefix: only what matches' (($lu -contains 'lucas@example.com') -and ($lu -contains 'lucas@example.org') -and
        $lu.Count -eq 2)
    Check 'a prefix: the commands too' ((Complete 'claude-switch li') -contains 'list')
    # Windows PowerShell 5.1 never runs a native completer for a word that is only a dash (seen 2026-11-09, 5.1.26100):
    # it offers nothing there, PowerShell 7 offers the options.
    if ($PSVersionTable.PSEdition -eq 'Desktop') {
        Check 'options: nothing in Windows PowerShell' ((Complete 'claude-switch -').Count -eq 0)
    } else {
        Check 'options' (((Complete 'claude-switch -') -join ',') -eq '-h,--help')
    }
    Check 'login: the accounts' (((Complete 'claude-switch login wo') -join ',') -eq 'work')
    Check 'rename: the accounts' ((Complete 'claude-switch rename ') -contains 'other@example.net')
    Check 'refresh: --force' (((Complete 'claude-switch refresh ') -join ',') -eq '--force')
    # The gateway keys.
    Check 'first word: key' ($first -contains 'key')
    Check 'first word: the gateway keys by name' ($first -contains 'gw')
    $login = Complete 'claude-switch login '
    Check 'login: the claude.ai accounts only' (($login -contains 'lucas@example.com') -and -not ($login -contains 'gw'))
    Check 'rename: every account, the keys too' ((Complete 'claude-switch rename ') -contains 'gw')
    Check 'first word: delete' ((Complete 'claude-switch ') -contains 'delete')
    Check 'delete: every account, the keys too' (((Complete 'claude-switch delete ') -contains 'gw') -and
        ((Complete 'claude-switch delete ') -contains 'other@example.net'))
    Check 'key: import, add, renew and remove' (((Complete 'claude-switch key ') -join ',') -eq 'import,add,renew,remove')
    Check 'key remove: the gateway keys only' (((Complete 'claude-switch key remove ') -join ',') -eq 'gw')
    Check 'key renew: the gateway keys only' (((Complete 'claude-switch key renew ') -join ',') -eq 'gw')
    Check 'key add --like: the gateway keys only' (((Complete 'claude-switch key add new --like ') -join ',') -eq 'gw')
    Check 'key add, another option: nothing of ours' (-not (Offers-Ours (Complete 'claude-switch key add new --base-url ')))
    Check 'key import: nothing of ours for the new name' (-not (Offers-Ours (Complete 'claude-switch key import ')))
    Check 'set: the gateway keys' (((Complete 'claude-switch set ') -join ',') -eq 'gw')
    Check 'set NAME: --field' (((Complete 'claude-switch set gw ') -join ',') -eq '--field')
    Check 'set --field: nothing of ours, its value is free text' (
        -not (Offers-Ours (Complete 'claude-switch set gw --field ')))
    # Automatic switching.
    Check 'first word: auto' ($first -contains 'auto')
    Check 'auto: on, off, order and 5-hour' (((Complete 'claude-switch auto ') -join ',') -eq 'on,off,order,5-hour')
    Check 'auto on: --now, which it takes' (((Complete 'claude-switch auto on ') -join ',') -eq '--now')
    Check 'auto on --now: nothing of ours' (-not (Offers-Ours (Complete 'claude-switch auto on --now ')))
    Check 'auto order: the kinds of account' (((Complete 'claude-switch auto order ') -join ',') -eq 'ultra,max,key')
    Check 'auto order: the next kind' (((Complete 'claude-switch auto order max u') -join ',') -eq 'ultra')
    Check 'auto 5-hour: on and off' (((Complete 'claude-switch auto 5-hour ') -join ',') -eq 'on,off')
    Check 'auto 5-hour on: nothing of ours' (-not (Offers-Ours (Complete 'claude-switch auto 5-hour on ')))
    # An order of your own takes accounts, as many as it is given.
    Check 'first word: order' ($first -contains 'order')
    $order = Complete 'claude-switch order '
    Check 'order: every account, the keys too' (($order -contains 'work') -and ($order -contains 'gw') -and
        ($order -contains 'other@example.net'))
    $after = Complete 'claude-switch order work '
    Check 'order: every account after another' (($after -contains 'lucas@example.com') -and ($after -contains 'gw'))
    # A long-lived token backs up the sign-in of its subscription, and is no gateway key another one is like.
    $token = @{ kind = 'key'; name = 'tk'; env = @{ CLAUDE_CODE_OAUTH_TOKEN = 'secret' } } | ConvertTo-Json -Depth 5
    [System.IO.File]::WriteAllText((Join-Path $store 'key_tk.json'), $token, (New-Object System.Text.UTF8Encoding $false))
    Check 'first word: backup' ((Complete 'claude-switch ') -contains 'backup')
    Check 'backup: the long-lived tokens only' (((Complete 'claude-switch backup ') -join ',') -eq 'tk')
    Check 'backup NAME: --of or --none' (((Complete 'claude-switch backup tk ') -join ',') -eq '--of,--none')
    $of = Complete 'claude-switch backup tk --of '
    Check 'backup NAME --of: the claude.ai accounts only' (($of -contains 'work') -and ($of -contains 'lucas@example.com') -and
        -not ($of -contains 'gw') -and -not ($of -contains 'tk'))
    Check 'backup NAME --none: nothing of ours' (-not (Offers-Ours (Complete 'claude-switch backup tk --none ')))
    Check 'key renew: a long-lived token too' (((Complete 'claude-switch key renew ') -join ',') -eq 'gw,tk')
    Check 'key add --like: no long-lived token' (((Complete 'claude-switch key add new --like ') -join ',') -eq 'gw')
    $of = Complete 'claude-switch key add new --token --backup-of '
    Check 'key add --backup-of: the claude.ai accounts only' (($of -contains 'work') -and
        ($of -contains 'lucas@example.com') -and -not ($of -contains 'gw') -and -not ($of -contains 'tk'))
    Remove-Item -LiteralPath (Join-Path $store 'key_tk.json')
    # use and group, the commands of the protocol a person types too.
    Check 'first word: use and group' (((Complete 'claude-switch ') -contains 'use') -and
        ((Complete 'claude-switch ') -contains 'group'))
    Check 'use: every account' (((Complete 'claude-switch use ') -contains 'work') -and
        ((Complete 'claude-switch use ') -contains 'gw'))
    Check 'group: use and move' (((Complete 'claude-switch group ') -join ',') -eq 'use,move')
    Check 'group use: the groups' (((Complete 'claude-switch group use ') -join ',') -eq 'own,proxy')
    Check 'group move: the accounts, then the groups' (((Complete 'claude-switch group move ') -contains 'gw') -and
        (((Complete 'claude-switch group move gw ') -join ',') -eq 'own,proxy'))
    Check 'group use own: nothing of ours' (-not (Offers-Ours (Complete 'claude-switch group use own ')))
    # A profile may turn on Set-StrictMode, where reading a property an object lacks throws.
    Set-StrictMode -Version Latest
    try {
        $strict = Complete 'claude-switch '
        Check 'under Set-StrictMode: the accounts and the keys' (($strict -contains 'lucas@example.com') -and
            ($strict -contains 'gw'))
        Check 'under Set-StrictMode: login without the keys' (-not ((Complete 'claude-switch login ') -contains 'gw'))
    } finally {
        Set-StrictMode -Off
    }
    # Past what it completes, PowerShell offers file names, never a command or an account.
    Check 'nothing of ours after list' (-not (Offers-Ours (Complete 'claude-switch list ')))
    Check 'nothing of ours after a name' (-not (Offers-Ours (Complete 'claude-switch work ')))
    Check 'a name with a space: quoted' (((Complete 'claude-switch my') -join ',') -eq "'my laptop'")
    Check 'a quoted word: matched without its quotes' (((Complete "claude-switch 'my l") -join ',') -eq "'my laptop'")
    Check 'a name with a quote and a $: quoted, never run' (
        ((Complete 'claude-switch it') -join ',') -eq "'it''s `$(New-Item -ItemType File PWNED)'" -and
        -not (Test-Path -LiteralPath (Join-Path $scratch 'PWNED')))
    Check 'a name with a comma: quoted' (
        (((Complete 'claude-switch a') | Where-Object { $_ -ne 'auto' }) -join ' ') -eq "'a,b'")
    Check 'claude-switch.cmd: the same' ((Complete 'claude-switch.cmd lu').Count -eq 2)
    Check 'the case of the typed word: ignored' ((Complete 'claude-switch LU').Count -eq 2)
} finally {
    $env:USERPROFILE = $userProfile
    Set-Location -LiteralPath $here
    Remove-Item -LiteralPath $scratch -Recurse -Force
}

Write-Output "$($script:passes) passed, $($script:failures.Count) failed"
exit ([int]($script:failures.Count -gt 0))
