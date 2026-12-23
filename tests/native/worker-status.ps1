#Requires -Version 5.1
# Read only. This command intentionally excludes the account, paths, command line and log text.
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'DeskBox-P1A\Vault'
$boot = (Get-CimInstance -ClassName Win32_OperatingSystem).LastBootUpTime.ToUniversalTime()
foreach ($dir in Get-ChildItem -LiteralPath $base -Directory) {
    if ($dir.Name -cnotmatch '^[0-9a-f]{64}$') { continue }
    $idFile = Join-Path $dir.FullName 'worker.id'
    if (-not (Test-Path -LiteralPath $idFile)) { continue }
    $id = (Get-Content -LiteralPath $idFile -Raw).Trim()
    if ($id -cnotmatch '^[0-9a-f]{32}$') { throw 'Unexpected task identifier' }
    $name = "DeskBox-P1A-$id"
    $task = Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue
    $info = if ($task) { Get-ScheduledTaskInfo -InputObject $task }
    $file = Join-Path $dir.FullName 'worker.json'
    $state = Get-Content -LiteralPath $file -Encoding UTF8 -Raw | ConvertFrom-Json
    [pscustomobject]@{
        CapturedUtc = [DateTime]::UtcNow.ToString('o')
        BootUtc = $boot.ToString('o')
        Schedule = $id.Substring(0,8)
        Present = [bool]$task
        LogonType = [string]$task.Principal.LogonType
        RunLevel = [string]$task.Principal.RunLevel
        LastExit = $info.LastTaskResult
        LastRunUtc = if ($info) { $info.LastRunTime.ToUniversalTime().ToString('o') }
        ProtectedGrant = Test-Path -LiteralPath (Join-Path $dir.FullName 'worker.dpapi')
        LocallyDisabled = Test-Path -LiteralPath (Join-Path $dir.FullName 'worker.off')
        HasJob = [bool]$state.Job
        Paused = $state.Paused
        Blocked = $state.Blocked
        Alert = [bool]$state.Alert
        Files = $state.Files
        BytesThisAttempt = $state.Bytes
        Attempts = $state.Attempts
        LastSlot = $state.Last
    } | ConvertTo-Json -Compress
}
