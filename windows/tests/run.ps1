# Runs the Windows suites of the port on the PC, several at the same time: the smoke tests, the gateway keys, the models
# of each account, automatic switching, the waiter of a session, the protocol with --json and its sign-in on a pseudo
# console, the list in a console, the Desktop and Chrome branches, the install, the PowerShell checks, in Windows
# PowerShell and in PowerShell 7 when it is installed, and the cases of model sets of tests\. They use scratch profiles,
# stand-in processes, consoles with no window and a pipe of their own, and never touch the real accounts, the scheduled
# tasks, Chrome or Claude Desktop.
# windows\tests\mutants.py then says whether they still catch every guard.
# Usage: powershell -ExecutionPolicy Bypass -File windows\tests\run.ps1 [-Jobs N], a quarter of the processors by default
param([int]$Jobs = [Math]::Max(1, [Math]::Floor([Environment]::ProcessorCount / 4)))

$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Logs = Join-Path ([System.IO.Path]::GetTempPath()) ("claude-switch-suites." + [System.IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

# Each suite with the program that runs it and its arguments, the longest ones first.
$waiting = New-Object System.Collections.Generic.Queue[object]
function Add-Suite([string]$Name, [string]$Program, [string]$Arguments) {
    $waiting.Enqueue([pscustomobject]@{ Name = $Name; Program = $Program; Arguments = $Arguments })
}
Add-Suite 'auto' 'py.exe' "-3 -I `"$PSScriptRoot\test-auto.py`""
Add-Suite 'model-sets' 'py.exe' ("-3 -I `"$Repo\tests\test-model-sets.py`" `"$Repo\windows\claude-switch.py`" " +
    "`"$Repo\windows\usage.py`"")
foreach ($name in 'keys', 'prompt', 'protocol', 'models', 'wake', 'switch', 'desktop', 'chrome') {
    Add-Suite $name 'py.exe' "-3 -I `"$PSScriptRoot\test-$name.py`""
}
foreach ($name in 'install', 'powershell') {
    Add-Suite $name 'powershell.exe' "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\test-$name.ps1`""
}
if (Get-Command 'pwsh' -ErrorAction SilentlyContinue) {
    Add-Suite 'powershell 7' 'pwsh' "-NoProfile -File `"$PSScriptRoot\test-powershell.ps1`""
}

$passed = @()
$failed = @()
$running = @()
try {
    while ($waiting.Count -gt 0 -or $running.Count -gt 0) {
        while ($waiting.Count -gt 0 -and $running.Count -lt $Jobs) {
            $suite = $waiting.Dequeue()
            $log = Join-Path $Logs $suite.Name
            $process = Start-Process -FilePath $suite.Program -ArgumentList $suite.Arguments -NoNewWindow -PassThru `
                -RedirectStandardOutput "$log.out" -RedirectStandardError "$log.err"
            # Its exit status is only there later when its handle was asked for while it ran.
            $process.Handle | Out-Null
            $running += [pscustomobject]@{ Name = $suite.Name; Process = $process; Log = $log; Started = Get-Date }
        }
        foreach ($suite in @($running | Where-Object { $_.Process.HasExited })) {
            $suite.Process.WaitForExit()
            Write-Output "== $($suite.Name), $([int]((Get-Date) - $suite.Started).TotalSeconds) s"
            Get-Content -LiteralPath "$($suite.Log).out", "$($suite.Log).err" -Encoding UTF8
            if ($suite.Process.ExitCode -eq 0) {
                $passed += $suite.Name
            } else {
                $failed += $suite.Name
            }
            $running = @($running | Where-Object { $_.Name -ne $suite.Name })
        }
        Start-Sleep -Milliseconds 200
    }
} finally {
    # Ctrl+C ends the suites that run with this one.
    $running | ForEach-Object { Stop-Process -Id $_.Process.Id -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $Logs -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Output ''
Write-Output ('Passed: ' + $(if ($passed.Count -gt 0) { $passed -join ', ' } else { 'none' }))
if ($failed.Count -gt 0) {
    Write-Output ('Failed: ' + ($failed -join ', '))
    exit 1
}
exit 0
