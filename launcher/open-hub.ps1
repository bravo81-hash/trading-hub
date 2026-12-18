# The "Trading Hub" desktop button: starts the hub if it isn't running, opens it in the browser,
# and makes sure the background launcher (hub-launcher.ps1) is watching again. Safe to click any time:
# the hub and the launcher each refuse to run twice.
param([int]$Port = 8800)

$root    = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$url     = "http://127.0.0.1:$Port/"
$openUrl = "${url}markets"

function Test-Hub {
    try { (Invoke-WebRequest -UseBasicParsing "${url}api/health" -TimeoutSec 5).StatusCode -eq 200 } catch { $false }
}

# the watcher, in case it was closed (it exits at once if one is already running)
Start-Process powershell.exe -WindowStyle Hidden -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
    '-File', "`"$(Join-Path $PSScriptRoot 'hub-launcher.ps1')`""

if (-not (Test-Hub)) {
    $venv = Join-Path $backend '.venv\Scripts\pythonw.exe'
    $py = if (Test-Path $venv) { $venv } else { (Get-Command pythonw -ErrorAction SilentlyContinue).Source }
    if (-not $py) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show("Trading Hub: no Python found in $backend\.venv.", 'Trading Hub') | Out-Null
        exit 1
    }
    Start-Process -FilePath $py -ArgumentList '-m', 'trading_hub', 'serve' -WorkingDirectory $backend -WindowStyle Hidden
    $up = $false
    for ($i = 0; $i -lt 45; $i++) { Start-Sleep -Seconds 2; if (Test-Hub) { $up = $true; break } }
    if (-not $up) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show("Trading Hub didn't answer on port $Port after 90 s. See $root\data\hub.log.", 'Trading Hub') | Out-Null
        exit 1
    }
}
Start-Process $openUrl
