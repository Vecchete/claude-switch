# Checks of install.ps1 on a scratch profile: an install, -Check, an install again, the hooks claude-switch auto on
# writes with it, and -Remove, which takes out what the install put in place and what claude-switch wrote in Claude
# Code's own files, and leaves the accounts, the login and what is the user's. The checks of tests/test-install.sh, for
# Windows. Nothing here reaches the real profile: each run of install.ps1 has the scratch one as its HOME and its
# Documents, stand-ins of the cmdlets of scheduled tasks and of schtasks, and a registry of its own, under
# HKCU\Software\claude-switch-tests, which goes at the end.
# Usage: powershell -ExecutionPolicy Bypass -File windows\tests\test-install.ps1, or pwsh -File the same. Windows only.
param([string]$Repo = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)), [string]$Scratch, [string]$Mode)

$ErrorActionPreference = 'Stop'
$TestKey = 'HKEY_CURRENT_USER\Software\claude-switch-tests'

if ($Scratch) {
    # One run of install.ps1 with -MODE, in a PowerShell of its own whose environment is the scratch profile's.
    $TaskStandIns = Join-Path $Scratch 'tasks'
    function Get-TaskStandIn {
        param([string[]]$TaskName, $ErrorAction)
        foreach ($name in $TaskName) {
            $file = Join-Path $TaskStandIns "$name.json"
            if (Test-Path -LiteralPath $file) {
                Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
            }
        }
    }
    function Save-Task($Task) {
        New-Item -ItemType Directory -Force -Path $TaskStandIns | Out-Null
        ConvertTo-Json $Task -Depth 5 | Set-Content -LiteralPath (Join-Path $TaskStandIns "$($Task.TaskName).json")
    }
    function Register-TaskStandIn {
        param($TaskName, $Action, $Trigger, $Settings, $Principal, [switch]$Force, $Description)
        $task = [pscustomobject]@{ TaskName = $TaskName; State = 'Ready'; Triggers = @($Trigger).Count
            Actions = @([pscustomobject]@{ Execute = $Action.Execute; Arguments = $Action.Arguments }) }
        Save-Task $task
        $task
    }
    function Set-TaskState([string]$Name, [string]$State) {
        $task = Get-TaskStandIn -TaskName $Name
        $task.State = $State
        Save-Task $task
        $task
    }
    function Enable-TaskStandIn { param($TaskName) Set-TaskState $TaskName 'Ready' }
    function Disable-TaskStandIn { param($TaskName) Set-TaskState $TaskName 'Disabled' }
    function Unregister-TaskStandIn {
        param($TaskName, [switch]$Confirm)
        Remove-Item -LiteralPath (Join-Path $TaskStandIns "$TaskName.json")
    }
    # Aliases, which go before any function: the module of scheduled tasks loads at the first of its commands, and what
    # it brings would replace functions of the same names. Where PowerShell finds anything else than a stand-in, this
    # goes no further, as install.ps1 would change the tasks of whoever runs the suite.
    $verbs = 'Get', 'Register', 'Enable', 'Disable', 'Unregister'
    foreach ($verb in $verbs) {
        Set-Alias -Name "$verb-ScheduledTask" -Value "$verb-TaskStandIn" -Scope Global
    }
    Import-Module ScheduledTasks
    foreach ($verb in $verbs) {
        if ((Get-Command "$verb-ScheduledTask").Definition -ne "$verb-TaskStandIn") {
            throw "$verb-ScheduledTask is no stand-in here"
        }
    }
    Remove-PSDrive -Name HKCU
    New-PSDrive -Name HKCU -PSProvider Registry -Root "$TestKey\$(Split-Path -Leaf $Scratch)" -Scope Global | Out-Null
    $switches = @{}
    foreach ($name in ($Mode -split ',' | Where-Object { $_ -ne 'Install' })) {
        $switches[$name] = $true
    }
    if ((Get-Item -LiteralPath 'HKCU:\').Name -notlike "$TestKey\*") {
        throw 'HKCU: is no scratch key here'
    }
    & (Join-Path $Repo 'windows\install.ps1') @switches
    # Its exit status, 0 when it ends without one, as powershell -File has it.
    if ($?) {
        exit 0
    }
    exit $LASTEXITCODE
}

if ($PSVersionTable.PSEdition -ne 'Desktop' -and -not $IsWindows) {
    Write-Output 'skipped: install.ps1 is for Windows only'
    exit 0
}

$script:passes = 0
$script:failures = @()

function Check([string]$Name, [scriptblock]$Condition) {
    $met = $false
    try {
        $met = [bool](& $Condition)
    } catch {
        Write-Output "  ($_)"
    }
    if ($met) {
        $script:passes++
    } else {
        $script:failures += $Name
        Write-Output "FAIL $Name"
        $script:Out | Select-Object -Last 6 | ForEach-Object { Write-Output "  | $_" }
        if ($env:CLAUDE_SWITCH_FAIL_FAST) {
            exit 1
        }
    }
}

$Shell = (Get-Process -Id $PID).Path
$Top = Join-Path ([System.IO.Path]::GetTempPath()) ("claude-switch-install." + [System.IO.Path]::GetRandomFileName())
$Home_ = Join-Path $Top 'home'
$Share = Join-Path $Home_ '.local\share\claude-switch'
$Bin = Join-Path $Home_ '.local\bin'
$Store = Join-Path $Home_ '.claude-accounts'
$Claude = Join-Path $Home_ '.claude'
$Documents = Join-Path $Home_ 'My Documents'
$TestRegistry = "Registry::$TestKey\$(Split-Path -Leaf $Top)"
$HostKey = "$TestRegistry\Software\Google\Chrome\NativeMessagingHosts\com.lucasvecchete.claude_switch"
$script:Out = @()
$script:Status = 0
$saved = @{}
$realTasks = ''

# Runs install.ps1 with the switches MODE, 'Check' or 'Check,Remove' for instance.
function Install([string]$Mode = 'Install') {
    $ErrorActionPreference = 'Continue'
    $script:Out = @(& $Shell -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath -Repo $Repo -Scratch $Top `
            -Mode $Mode 2>&1 | ForEach-Object { "$_" })
    $script:Status = $LASTEXITCODE
}

# Runs the claude-switch installed in the scratch profile.
function ClaudeSwitch {
    $ErrorActionPreference = 'Continue'
    $script:Out = @(& py.exe -3 -I (Join-Path $Share 'claude-switch.py') @args 2>&1 | ForEach-Object { "$_" })
    $script:Status = $LASTEXITCODE
}

function Says([string]$Pattern) {
    [bool]($script:Out -match $Pattern)
}

function Write-Text([string]$Path, [string]$Text) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Path) | Out-Null
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding $false))
}

function Read-Text([string]$Path) {
    [System.IO.File]::ReadAllText($Path)
}

# The tasks of whoever runs this, which no check may change.
function Read-RealTasks {
    @(Get-ScheduledTask -TaskName 'claude-switch-*' -ErrorAction SilentlyContinue | Sort-Object TaskName |
        ForEach-Object { "$($_.TaskName) $($_.State -eq 'Disabled')"; $_ | Export-ScheduledTask }) -join "`n"
}

function Read-Task([string]$Name) {
    $file = Join-Path $Top "tasks\$Name.json"
    if (Test-Path -LiteralPath $file) {
        Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
    }
}

try {
    $realTasks = Read-RealTasks
    New-Item -ItemType Directory -Force -Path (Join-Path $Top 'bin'), $Claude, $Documents | Out-Null
    New-Item -Path $TestRegistry -Force | Out-Null
    Write-Text (Join-Path $Top 'bin\claude.cmd') "@exit /b 0`r`n"
    Write-Text (Join-Path $Top 'bin\schtasks.cmd') "@echo %*>> `"%~dp0..\schtasks.log`"`r`n"
    $environment = @{ USERPROFILE = $Home_; HOME = $Home_; HOMEDRIVE = $Home_.Substring(0, 2)
        HOMEPATH = $Home_.Substring(2); CLAUDE_SWITCH_DOCUMENTS = $Documents; PYTHONDONTWRITEBYTECODE = '1'
        APPDATA = (Join-Path $Home_ 'roaming'); LOCALAPPDATA = (Join-Path $Home_ 'local')
        Path = "$(Join-Path $Top 'bin');$env:Path" }
    foreach ($name in @($environment.Keys) + 'CLAUDE_CONFIG_DIR', 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN',
        'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN') {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $environment[$name])
    }

    # The user's own: a hook, a profile that isn't ASCII, a skill, an account, a login.
    $ownHook = '{"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}'
    Write-Text (Join-Path $Claude 'settings.json') $ownHook
    Write-Text (Join-Path $Claude '.credentials.json') '{"claudeAiOauth": {"accessToken": "live"}}'
    Write-Text (Join-Path $Claude 'skills\mine\SKILL.md') 'mine'
    Write-Text (Join-Path $Store 'work.json.kept') "an account`n"
    $profile5 = Join-Path $Documents 'WindowsPowerShell\profile.ps1'
    $profile7 = Join-Path $Documents 'PowerShell\profile.ps1'
    # In the code page of Windows, as an editor of old saves it: 0xE9 is no UTF-8.
    $ownProfile = [byte[]](0x23, 0x20, 0xE9, 0x74, 0xE9, 0x0D, 0x0A)
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $profile5) | Out-Null
    [System.IO.File]::WriteAllBytes($profile5, $ownProfile)

    Install 'Remove'
    Check 'remove: not installed, said' { $script:Status -eq 0 -and (Says '^claude-switch is not installed\.$') }
    Install 'Check,Remove'
    Check '-Check and -Remove together: usage' { $script:Status -eq 2 -and (Says '^Usage: install\.ps1') }
    Install 'Check'
    Check 'check: what an install would put in place, and nothing is there' { $script:Status -eq 1 -and
        (Says 'differs: .*claude-switch\.py$') -and -not (Test-Path -LiteralPath $Share) }

    Install
    Check 'install: exit 0' { $script:Status -eq 0 }
    if ((Read-RealTasks) -ne $realTasks) {
        throw 'The install reached the scheduled tasks of this user: run windows\install.ps1 to put them back'
    }
    foreach ($file in 'claude-switch.py', 'usage.py', 'wake.py', 'hook.py', 'signin.py', 'desktop.py',
        'localstorage.py', 'chrome-host.py', 'chrome-host.cmd', 'notify.ps1', 'completion.ps1') {
        Check "install: $file, as in the checkout" {
            (Get-FileHash -LiteralPath (Join-Path $Share $file)).Hash -eq
                (Get-FileHash -LiteralPath (Join-Path $Repo "windows\$file")).Hash
        }
    }
    Check 'install: the command, the extension and the version' { (Test-Path -LiteralPath "$Bin\claude-switch.cmd") -and
        (Test-Path -LiteralPath "$Share\chrome-extension\worker.js") -and
        (Read-Text "$Share\version") -match '\A([0-9a-f]+(-dirty)?|unknown)\n\z' }
    Check 'install: the Chrome host is registered' { $manifest = (Get-Item -LiteralPath $HostKey).GetValue('')
        $manifest -eq "$Share\com.lucasvecchete.claude_switch.json" -and
        (Read-Text $manifest | ConvertFrom-Json).path -eq "$Share\chrome-host.cmd" }
    Check 'install: the refresh task' { $task = Read-Task 'claude-switch-refresh'; $task.Triggers -eq 3 -and
        $task.Actions[0].Arguments -eq "-3 -I `"$Share\claude-switch.py`" refresh" -and
        $task.Actions[0].Execute -match '\\pyw?\.exe$' }
    Check 'install: the watch task, off while automatic switching is' { $task = Read-Task 'claude-switch-watch'
        $task.State -eq 'Disabled' -and $task.Actions[0].Arguments -eq "-3 -I `"$Share\claude-switch.py`" watch" }
    Check 'install: Tab completion in both profiles, after what is there' {
        (Read-Text $profile7).Contains(". `"$Share\completion.ps1`"") -and
        [System.IO.File]::ReadAllBytes($profile5)[2] -eq 0xE9 -and (Read-Text $profile5).Contains('completion.ps1') }
    Check 'install: no hook before automatic switching is on' { (Read-Text "$Claude\settings.json") -eq $ownHook }
    Install 'Check'
    Check 'check: everything matches' { $script:Status -eq 0 -and (Says '^Everything installed matches ') }
    Install
    Check 'install again: nothing to install' { $script:Status -eq 0 -and (Says '^Nothing to install, ') }
    Add-Content -LiteralPath "$Share\hook.py" -Value '# older'
    Install 'Check'
    Check 'check: an older hook differs' { $script:Status -eq 1 -and (Says 'differs: .*\\hook\.py$') }
    Install
    Check 'install: brings it up to date' { $script:Status -eq 0 -and (Says '^installed .*\\hook\.py$') }

    # Automatic switching on: its hooks, the keys and the skill of Claude Code's own files.
    ClaudeSwitch auto on
    Check 'auto on: exit 0' { $script:Status -eq 0 }
    ClaudeSwitch auto --group proxy on
    Check 'auto on: the hooks run what was installed, the keys and the skill are there' {
        $hooks = (Read-Text "$Claude\settings.json" | ConvertFrom-Json).hooks
        $hooks.StopFailure[-1].hooks[0].args -contains "$Share\hook.py" -and
        $hooks.SessionStart[-1].hooks[0].args -contains "$Share\wake.py" -and
        $hooks.Stop[-1].hooks[0].args -contains "$Share\wake.py" -and $hooks.Stop[0].hooks[0].command -eq 'mine' -and
        (Read-Text "$Claude\keybindings.json").Contains('after-switch') -and
        (Test-Path -LiteralPath "$Claude\skills\after-switch\SKILL.md") }
    Install
    Check 'install with automatic switching on: the watch task on' {
        (Read-Task 'claude-switch-watch').State -eq 'Ready' }

    # A settings.json whose hooks can't be taken out keeps everything: a hook that stayed would miss its program.
    $working = Read-Text "$Claude\settings.json"
    Write-Text "$Claude\settings.json" "{`"hooks`": broken $working"
    Install 'Remove'
    Check "remove: hooks that can't be taken out of settings.json keep everything, said" { $script:Status -eq 1 -and
        (Says '^The hooks of claude-switch could not be taken out') -and
        (Test-Path -LiteralPath "$Bin\claude-switch.cmd") -and
        (Test-Path -LiteralPath "$Claude\skills\after-switch\SKILL.md") -and (Read-Task 'claude-switch-watch') }
    Write-Text "$Claude\settings.json" $working
    ClaudeSwitch auto on
    ClaudeSwitch auto --group proxy on
    # Without Python the hooks can't go, so nothing does.
    $path = $env:Path
    $env:Path = "$(Join-Path $Top 'bin');$env:SystemRoot\System32;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    if (-not (Get-Command 'py.exe' -ErrorAction SilentlyContinue)) {
        Install 'Remove'
        Check "remove: without Python the hooks can't go, so nothing does, said" { $script:Status -eq 1 -and
            (Says 'needs Python 3') -and (Test-Path -LiteralPath "$Share\claude-switch.py") }
    }
    $env:Path = $path

    Install 'Remove'
    Check 'remove: succeeds' { $script:Status -eq 0 -and (Says '^claude-switch is removed\. Claude Code stays') }
    Check 'remove: nothing of the install is left' { -not (Get-ChildItem -LiteralPath $Home_ -Recurse -Force |
            Where-Object { $_.Name -like '*claude-switch*' -or $_.Name -like 'com.lucasvecchete*' }) }
    Check 'remove: the tasks and the Chrome host are gone' { -not (Read-Task 'claude-switch-refresh') -and
        -not (Read-Task 'claude-switch-watch') -and -not (Test-Path -LiteralPath $HostKey) }
    Check "remove: its hooks are out of settings.json, the user's and the rest stay" {
        $settings = Read-Text "$Claude\settings.json" | ConvertFrom-Json
        $settings.model -eq 'opus' -and @($settings.hooks.PSObject.Properties).Count -eq 1 -and
        @($settings.hooks.Stop).Count -eq 1 -and $settings.hooks.Stop[0].hooks[0].command -eq 'mine' }
    Check "remove: its keys and its skill are gone, the user's skills stay" {
        -not (Test-Path -LiteralPath "$Claude\keybindings.json") -and
        -not (Test-Path -LiteralPath "$Claude\skills\after-switch") -and
        (Test-Path -LiteralPath "$Claude\skills\mine\SKILL.md") }
    Check 'remove: the accounts and the login stay, and where they are is said' {
        (Test-Path -LiteralPath "$Store\work.json.kept") -and
        (Read-Text "$Claude\.credentials.json").Contains('live') -and
        (Says ([regex]::Escape("The accounts stay in $Store"))) }
    Check 'remove: says what Chrome keeps' { Says 'chrome://extensions' }
    Check 'remove: a profile gets its bytes back, one the install made goes with its folder' {
        [BitConverter]::ToString([System.IO.File]::ReadAllBytes($profile5)) -eq
            [BitConverter]::ToString($ownProfile) -and
        -not (Test-Path -LiteralPath (Split-Path -Parent $profile7)) }
    Install 'Remove'
    Check 'remove: twice, nothing to do, said' { $script:Status -eq 0 -and (Says '^claude-switch is not installed\.$') }
    Install
    Install 'Check'
    Check 'remove: an install after it puts everything back' { $script:Status -eq 0 }
    Check 'the scheduled tasks of this user: as they were' { (Read-RealTasks) -eq $realTasks }
} finally {
    foreach ($name in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name])
    }
    Remove-Item -LiteralPath $Top -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $TestRegistry -Recurse -Force -ErrorAction SilentlyContinue
    try {
        [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKey('Software\claude-switch-tests', $false)
    } catch {
        # Another run of this suite, a mutant say, has a key of its own there.
    }
}

Write-Output "$($script:passes) passed, $($script:failures.Count) failed"
exit ([int]($script:failures.Count -gt 0))
