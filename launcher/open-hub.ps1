# The "Trading Hub" desktop button: starts the hub and the staging process if they aren't running, opens it in the browser,
# and makes sure the background launcher (hub-launcher.ps1) is watching again. Safe to click any time:
# the hub, staging and the launcher each refuse to run twice.
param([int]$Port = 8800)

$root    = Split-Path $PSScriptRoot -Parent
$backend = Join-Path $root 'backend'
$url     = "http://127.0.0.1:$Port/"
$openUrl = "${url}markets"

. (Join-Path $PSScriptRoot 'common.ps1')

# the watcher, in case it was closed (it exits at once if one is already running)
Start-Process powershell.exe -WindowStyle Hidden -ArgumentList '-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
    '-File', "`"$(Join-Path $PSScriptRoot 'hub-launcher.ps1')`""

$mac = Get-MacHub
if (Test-Linked) {
    # the hub runs on this PC or on the Mac: open it where it is. This PC's own program runs either way (it keeps the copy).
    if (-not (Test-Hub)) {
        if ($mac -and (Get-HubState $mac) -eq 'hub') { $py = Get-HubPython; if ($py) { Start-Module $py 'trading_hub serve' } }
        elseif (-not (Start-Hub)) {
            Add-Type -AssemblyName PresentationFramework
            [System.Windows.MessageBox]::Show("Trading Hub didn't answer on port $Port after 90 s. See $root\data\hub.log.", 'Trading Hub') | Out-Null
            exit 1
        }
    }
    Start-Staging      # ends by itself while the Mac has the hub
    Start-Process (Get-OpenPage $url $mac)
    exit 0
}
if ($mac) {
    # the hub lives on the Mac: open it, and only when it doesn't answer offer the one on this PC
    $here = $url
    $url = $mac
    if (Test-Hub) { Start-Process "${mac}today"; exit 0 }
    Add-Type -AssemblyName PresentationFramework
    $ask = [System.Windows.MessageBox]::Show("The hub on the Mac doesn't answer. Is the Mac on, and is Tailscale connected on both?`n`nStart the spare hub on this PC? Its plans, notes and history are from the day you moved to the Mac.", 'Trading Hub', 'YesNo')
    if ($ask -ne 'Yes') { exit 1 }
    $url = $here
}

if (-not (Test-Hub)) {
    $py = Get-HubPython
    if (-not $py) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show("Trading Hub: no Python found in $backend\.venv.", 'Trading Hub') | Out-Null
        exit 1
    }
    $up = Start-Hub
    if (-not $up) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show("Trading Hub didn't answer on port $Port after 90 s. See $root\data\hub.log.", 'Trading Hub') | Out-Null
        exit 1
    }
}
Start-Staging   # the button used to start the hub alone, and Confirm stayed grey (BUG-69)
Start-Process $openUrl
