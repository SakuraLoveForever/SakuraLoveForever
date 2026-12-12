param(
    [switch]$Publish,
    [switch]$InstallTask,
    [switch]$RemoveTask,
    [switch]$CodexActivity
)

$ErrorActionPreference = 'Stop'
# Scheduled jobs must fail cleanly rather than open an authentication prompt.
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'Never'
$taskName = 'SakuraLoveForever-ProfileStats'
$logName = 'profile-sync.log'
if ($CodexActivity) {
    $taskName = 'SakuraLoveForever-CodexActivity'
    $logName = 'codex-activity-sync.log'
}
$repoRoot = Split-Path -Parent $PSScriptRoot
$stateRoot = Join-Path $env:LOCALAPPDATA 'SakuraLoveForever'
New-Item -ItemType Directory -Path $stateRoot -Force | Out-Null

if ($RemoveTask) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Output "Removed $taskName"
    exit 0
}

if ($InstallTask) {
    $launcher = Join-Path $PSScriptRoot 'sync-profile-background.vbs'
    if (-not (Test-Path -LiteralPath $launcher)) { throw 'Background launcher is missing.' }
    $arguments = '//B //Nologo "' + $launcher + '"'
    if ($Publish) { $arguments += ' -Publish' }
    if ($CodexActivity) { $arguments += ' -CodexActivity' }
    $action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\wscript.exe') `
        -Argument $arguments -WorkingDirectory $repoRoot
    $retry = @{}
    $schedule = 'every hour'
    if ($CodexActivity) {
        $tomorrow = [DateTimeOffset]::UtcNow.AddHours(8).Date.AddDays(1)
        $trigger = New-ScheduledTaskTrigger -Daily -At $tomorrow
        $trigger.StartBoundary = $tomorrow.ToString("yyyy-MM-dd'T'00:00:00", [CultureInfo]::InvariantCulture) + '+08:00'
        $retry = @{ RestartCount = 3; RestartInterval = (New-TimeSpan -Minutes 10) }
        $schedule = 'daily at 00:00 Beijing time'
    } else {
        $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
            -RepetitionInterval (New-TimeSpan -Hours 1)
    }
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -Hidden `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries @retry
    $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) `
        -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Force | Out-Null
    Write-Output "Installed $taskName ($schedule while logged in; publish=$Publish)"
    exit 0
}

$logFile = Join-Path $stateRoot $logName

function Invoke-NativeLogged {
    param([string]$Command, [string[]]$Arguments, [string]$Failure, [switch]$AllowFailure)
    # Windows PowerShell 5.1 turns native stderr progress into error records.
    # Capture it with Continue, then use the process exit code to detect failure.
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $Command @Arguments 2>&1 | Out-File -FilePath $logFile -Append -Encoding utf8
        $nativeExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($nativeExit -ne 0 -and -not $AllowFailure) { throw $Failure }
}

$lock = $null
try {
    # This lock protects both manual and scheduled invocations on this PC.
    $lock = [System.IO.File]::Open((Join-Path $stateRoot 'profile-sync.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    Set-Location -LiteralPath $repoRoot
    if ($Publish) {
        $branch = & git branch --show-current
        if ($LASTEXITCODE -ne 0 -or $branch -ne 'main') { throw 'Publishing requires the main branch.' }
        # Avoid committing or rebasing work the user is editing in this checkout.
        $dirty = & git status --porcelain
        if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect the Git working tree.' }
        if ($dirty) { throw 'Working tree is not clean; scheduled publication skipped.' }
    }
    $collectionFailures = @()
    if ($CodexActivity) {
        $artifacts = @()
        $collectors = @(
            @{ Script = 'codex_activity.py'; Assets = @('assets/codex-activity-daily.svg', 'assets/codex-activity-weekly.svg', 'assets/codex-activity-cumulative.svg') },
            @{ Script = 'codex_plans.py'; Assets = @('assets/codex-plan-timeline.svg') }
        )
        foreach ($collector in $collectors) {
            try {
                Invoke-NativeLogged 'python' @((Join-Path $PSScriptRoot $collector.Script)) "$($collector.Script) failed; inspect the local log."
                $artifacts += $collector.Assets
            } catch {
                $collectionFailures += $_.Exception.Message
                "$(Get-Date -Format o) $($_.Exception.Message)" | Out-File -FilePath $logFile -Append -Encoding utf8
            }
        }
        $commitMessage = 'chore: refresh Codex activity and plan timeline [skip ci]'
    } else {
        Invoke-NativeLogged 'python' @((Join-Path $PSScriptRoot 'profile_stats.py'), 'collect', '--codex-only') 'Collection failed; inspect the local log.'
        $artifacts = @('data/ai-usage.json', 'data/badges/codex-tokens.json', 'data/badges/codex-time.json', 'data/badges/updated.json', 'assets/ai-usage.png', 'assets/codex-overview.svg')
        $commitMessage = 'chore: refresh local Codex usage [skip ci]'
    }
    if ($Publish -and $artifacts.Count -gt 0) {
        & git add -- @artifacts
        if ($LASTEXITCODE -ne 0) { throw 'Cannot stage aggregate assets.' }
        & git diff --cached --quiet
        if ($LASTEXITCODE -eq 1) {
            Invoke-NativeLogged 'git' @('commit', '-m', $commitMessage) 'Cannot commit aggregate assets.'
        } elseif ($LASTEXITCODE -ne 0) { throw 'Cannot inspect staged changes.' }
        # Existing cloud metrics jobs own different files, so their commits can be rebased.
        try {
            Invoke-NativeLogged 'git' @('pull', '--rebase', 'origin', 'main') 'Rebase failed.'
        } catch {
            Invoke-NativeLogged 'git' @('rebase', '--abort') '' -AllowFailure
            throw 'Rebase failed; retained the local aggregate commit for review.'
        }
        Invoke-NativeLogged 'git' @('push', 'origin', 'main') 'Push failed; retained the local aggregate commit for the next run.'
    }
    if ($collectionFailures.Count -gt 0) { throw ($collectionFailures -join ' ') }
    "$(Get-Date -Format o) Profile statistics refreshed (publish=$Publish)" |
        Out-File -FilePath $logFile -Append -Encoding utf8
    Write-Output "Profile statistics refreshed. Local log: $logFile"
} catch {
    "$(Get-Date -Format o) $($_.Exception.Message)" | Out-File -FilePath $logFile -Append -Encoding utf8
    Write-Error $_.Exception.Message
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
}
