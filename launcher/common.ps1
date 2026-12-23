# Shared by hub-launcher.ps1 (the watcher) and open-hub.ps1 (the desktop button). Needs $backend and $url set by the caller.

function Test-Hub {
    try { (Invoke-WebRequest -UseBasicParsing "${url}api/health" -TimeoutSec 5).StatusCode -eq 200 } catch { $false }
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
function Watch-Hub {
    # One look: bring back whichever of the two has stopped. The hub counts as gone only after two looks in a row,
    # because a busy hub can miss one.
    if (Test-Hub) {
        $script:hubMisses = 0
        if (Test-StagingDown) { Start-Staging }
        return
    }
    $script:hubMisses++
    if ($script:hubMisses -ge 2) {
        $script:hubMisses = 0
        if (Start-Hub) { Start-Staging }
    }
}
