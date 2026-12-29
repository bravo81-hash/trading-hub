# Shared by hub-launcher.ps1 (the watcher) and open-hub.ps1 (the desktop button). Needs $backend and $url set by the caller.

# One hub for two computers (24 Dec 2026): when launcher\mac-hub.txt holds the address of the hub on the Mac, this PC starts no
# hub of its own. It opens that one and hands it each new ONE report. Delete the file to go back to the hub on this PC.
$script:sentFile = Join-Path $PSScriptRoot 'sent-one.txt'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

function Get-MacHub {
    $f = Join-Path $PSScriptRoot 'mac-hub.txt'
    if (-not (Test-Path $f)) { return $null }
    $u = ([string](Get-Content $f -TotalCount 1)).Trim().TrimEnd('/')
    if ($u -match '^https://[a-z0-9.-]+\.ts\.net$') { "$u/" } else { $null }
}

function Get-OneReport {
    # the newest Summary or Detail report ONE saved, once it has stopped changing
    $dirs = @((Join-Path $HOME 'Downloads'), (Join-Path $HOME 'Documents')) | Where-Object { Test-Path $_ }
    if (-not $dirs) { return $null }
    $f = Get-ChildItem -Path $dirs -File -Filter '*.csv' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like '*ONESummaryReport*.csv' -or $_.Name -like '*ONEDetailReport*.csv' } |
        Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
    if ($f -and ((Get-Date).ToUniversalTime() - $f.LastWriteTimeUtc).TotalSeconds -ge 5) { $f }
}

function Send-OneReport([string]$hub) {
    # True when there was a new one and the hub took it. A refusal or no answer: tried again at the next look.
    $f = Get-OneReport
    if (-not $f) { return $false }
    $mark = "$($f.Name)|$($f.LastWriteTimeUtc.Ticks)"
    if ((Test-Path $script:sentFile) -and ([string](Get-Content $script:sentFile -TotalCount 1)) -eq $mark) { return $false }
    try {
        $token = (Invoke-RestMethod "${hub}api/shell" -TimeoutSec 15).token
        $at = [int64](($f.LastWriteTimeUtc - [datetime]'1970-01-01').TotalSeconds)
        $null = Invoke-RestMethod "${hub}api/positions/one-report?name=$([uri]::EscapeDataString($f.Name))&modified=$at" -Method Post -InFile $f.FullName `
            -ContentType 'application/octet-stream' -Headers @{ 'X-Hub-Token' = $token } -TimeoutSec 120
        Set-Content -Path $script:sentFile -Value $mark
        return $true
    } catch { return $false }
}

function Test-Hub {
    try { (Invoke-WebRequest -UseBasicParsing "${url}api/health" -TimeoutSec 5).StatusCode -eq 200 } catch { $false }
}

function Test-Linked {
    # One hub, two computers (30 Dec 2026): this PC and the Mac each keep a copy, and one of them has the hub.
    Test-Path (Join-Path $backend '..\data\twin.json')
}

function Get-HubState([string]$at) {
    # hub: it runs there. waiting: that computer keeps a copy and the other one has the hub. none: no answer.
    try {
        $h = Invoke-RestMethod "${at}api/health" -TimeoutSec 5
        if ($h.app -ne 'trading-hub') { 'none' } elseif ($h.waiting) { 'waiting' } else { 'hub' }
    } catch { 'none' }
}

function Get-OpenPage([string]$here, [string]$mac) {
    # The page to open when the two are linked: the hub, wherever it runs. Nowhere yet: this PC's page, which says so and opens it by itself.
    if ((Get-HubState $here) -eq 'hub') { return "${here}today" }
    if ($mac -and (Get-HubState $mac) -eq 'hub') { return "${mac}today" }
    return $here
}

function Get-HubPython {
    $venv = Join-Path $backend '.venv\Scripts\pythonw.exe'
    if (Test-Path $venv) { $venv } else { (Get-Command pythonw -ErrorAction SilentlyContinue).Source }
}

function Start-Module([string]$py, [string]$module) {
    # Started by Windows itself, not as a child of whoever runs this script: on 24 Dec 2026 a program started from a Claude
    # session was closed along with it when the Claude app updated. Start-Process is the fallback.
    try {
        $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -ErrorAction Stop -Arguments @{
            CommandLine = "`"$py`" -m $module"; CurrentDirectory = $backend }
        if ($r.ReturnValue -eq 0) { return }
    } catch { }
    Start-Process -FilePath $py -ArgumentList "-m $module" -WorkingDirectory $backend -WindowStyle Hidden
}

function Start-Hub {
    if (Test-Hub) { return $true }
    $py = Get-HubPython
    if (-not $py) { return $false }
    Start-Module $py 'trading_hub serve'   # the hub holds its own single-instance lock (N4), so a second start exits by itself
    for ($i = 0; $i -lt 45; $i++) { Start-Sleep -Seconds 2; if (Test-Hub) { return $true } }
    return $false
}

function Start-Staging {
    # C10: the staging process (client 77) stages confirmed Stage tickets untransmitted. It refuses to start
    # while staging.enabled is false and holds its own single-instance lock, so starting it every time is safe.
    # Keep it running while orders are staged: TWS drops untransmitted orders when their client disconnects.
    $py = Get-HubPython
    if ($py) { Start-Module $py 'trading_hub.staging' }
}

function Test-StagingDown {
    # True only when the hub answers, staging is switched on and its heartbeat has stopped. No answer is not "down".
    try {
        $s = Invoke-RestMethod "${url}api/stage/status" -TimeoutSec 10
        return ($s.enabled -eq $true -and $s.process.alive -eq $false)
    } catch { return $false }
}

$script:hubMisses = 0
$script:tries = @{ hub = 0; staging = 0 }
$script:next  = @{ hub = [datetime]::MinValue; staging = [datetime]::MinValue }

function Test-MayStart([string]$what) { (Get-Date) -ge $script:next[$what] }

function Add-Try([string]$what) {
    # A program that stops as soon as it starts is not started every 30 seconds for ever: 1, 2, 4, 8, then every 15 minutes.
    $wait = [math]::Min([math]::Pow(2, $script:tries[$what]), 15)
    $script:tries[$what]++
    $script:next[$what] = (Get-Date).AddMinutes($wait)
    if ($script:tries[$what] -ge 3) {
        try {
            $log = Join-Path $backend '..\data\launcher.log'
            if (Test-Path (Split-Path $log -Parent)) { Add-Content -Path $log -Value "$(Get-Date -Format s) $what keeps stopping: start number $($script:tries[$what]), next look in $wait min" }
        } catch { }
    }
}

function Watch-Hub {
    # One look: bring back whichever of the two has stopped. The hub counts as gone only after two looks in a row,
    # because a busy hub can miss one. A start that held for a whole look sets its waiting time back.
    if (Test-Hub) {
        $script:hubMisses = 0
        if (Test-MayStart 'hub') { $script:tries['hub'] = 0 }
        if (Test-StagingDown) {
            if (Test-MayStart 'staging') { Add-Try 'staging'; Start-Staging }
        } elseif (Test-MayStart 'staging') { $script:tries['staging'] = 0 }
        return
    }
    $script:hubMisses++
    if ($script:hubMisses -ge 2 -and (Test-MayStart 'hub')) {
        $script:hubMisses = 0
        Add-Try 'hub'
        if (Start-Hub) { Start-Staging }
    }
}
