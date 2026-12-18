# N2: starts trading-hub when TWS, IB Gateway or TradingView starts, then opens it in the browser.
# Installed at login by install-launcher.ps1 (a shortcut in your Startup folder). Remove with uninstall-launcher.ps1.
# Ported from options-desk desk-launcher.ps1, TM tws_watcher.pyw and FLY fly-launcher.ps1: one launcher for one app.
param([int]$Port = 8800)

$root     = Split-Path $PSScriptRoot -Parent
$backend  = Join-Path $root 'backend'
$url      = "http://127.0.0.1:$Port/"
$openUrl  = "${url}markets"
$watch    = @('tws', 'ibgateway', 'TradingView')   # process names (TradingView desktop app)
$settle   = @{ tws = 90; ibgateway = 90; TradingView = 5 }   # seconds to wait after the app starts
$interval = 5                       # seconds between checks
$quiet    = 15                      # minutes: don't reopen the page twice for one start

$created = $false
$mutex = New-Object System.Threading.Mutex($true, 'Local\TradingHubLauncher', [ref]$created)
if (-not $created) { exit }   # one launcher only

function Test-Hub {
    try { (Invoke-WebRequest -UseBasicParsing "${url}api/health" -TimeoutSec 5).StatusCode -eq 200 } catch { $false }
}

function Start-Hub {
    if (Test-Hub) { return $true }
    $venv = Join-Path $backend '.venv\Scripts\pythonw.exe'
    $py = if (Test-Path $venv) { $venv } else { (Get-Command pythonw -ErrorAction SilentlyContinue).Source }
    if (-not $py) { return $false }
    # the hub holds its own single-instance lock (N4), so a second start exits by itself
    Start-Process -FilePath $py -ArgumentList '-m', 'trading_hub', 'serve' -WorkingDirectory $backend -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) { Start-Sleep -Seconds 2; if (Test-Hub) { return $true } }
    return $false
}

function Start-Staging {
    # C10: the staging process (client 77) stages confirmed Stage tickets untransmitted. It refuses to start
    # while staging.enabled is false and holds its own single-instance lock, so starting it every time is safe.
    # Keep it running while orders are staged: TWS drops untransmitted orders when their client disconnects.
    $venv = Join-Path $backend '.venv\Scripts\pythonw.exe'
    $py = if (Test-Path $venv) { $venv } else { (Get-Command pythonw -ErrorAction SilentlyContinue).Source }
    if (-not $py) { return }
    Start-Process -FilePath $py -ArgumentList '-m', 'trading_hub.staging' -WorkingDirectory $backend -WindowStyle Hidden
}

$was = @{}
foreach ($p in $watch) { $was[$p] = $false }
$lastOpen = [datetime]::MinValue
while ($true) {
    foreach ($p in $watch) {
        $running = [bool](Get-Process -Name $p -ErrorAction SilentlyContinue)
        if ($running -and -not $was[$p] -and ((Get-Date) - $lastOpen).TotalMinutes -ge $quiet) {
            # TWS needs ~90 s to finish logging in; a client connecting earlier can get fills without a
            # timezone (TWS Matcher lesson), so wait before the hub talks to it. TradingView needs no wait:
            # the hub starts at once and connects to TWS whenever TWS is up.
            Start-Sleep -Seconds $settle[$p]
            if (Start-Hub) { Start-Staging; Start-Process $openUrl; $lastOpen = Get-Date }
        }
        $was[$p] = $running
    }
    Start-Sleep -Seconds $interval
}
