# N2: starts trading-hub when TWS, IB Gateway or TradingView starts, then opens it in the browser.
# While one of them is open it also brings back the hub or the staging process within about 2 minutes if either stops.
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
$check    = 30                      # seconds between looks at the hub and staging while one of those apps is open

$created = $false
$mutex = New-Object System.Threading.Mutex($true, 'Local\TradingHubLauncher', [ref]$created)
if (-not $created) { exit }   # one launcher only

. (Join-Path $PSScriptRoot 'common.ps1')

$was = @{}
$mac = Get-MacHub
$here = $url
$linked = Test-Linked
if ($linked) { $settle = @{ tws = 5; ibgateway = 5; TradingView = 5 } }
elseif ($mac) { $url = $mac; $openUrl = "${mac}today"; $settle = @{ tws = 5; ibgateway = 5; TradingView = 5 } }   # nothing to start here
foreach ($p in $watch) { $was[$p] = $false }
$lastOpen = [datetime]::MinValue
$lastLook = [datetime]::MinValue
while ($true) {
    foreach ($p in $watch) {
        $running = [bool](Get-Process -Name $p -ErrorAction SilentlyContinue)
        if ($running -and -not $was[$p] -and ((Get-Date) - $lastOpen).TotalMinutes -ge $quiet) {
            # TWS needs ~90 s to finish logging in; a client connecting earlier can get fills without a
            # timezone (TWS Matcher lesson), so wait before the hub talks to it. TradingView needs no wait:
            # the hub starts at once and connects to TWS whenever TWS is up.
            Start-Sleep -Seconds $settle[$p]
            if ($linked) { if (Start-Hub) { Start-Staging }; Start-Process (Get-OpenPage $here $mac); $lastOpen = Get-Date }
            elseif ($mac) { Start-Process $openUrl; $lastOpen = Get-Date }
            elseif (Start-Hub) { Start-Staging; Start-Process $openUrl; $lastOpen = Get-Date }
        }
        $was[$p] = $running
    }
    # both can stop while TWS stays open (24 Dec 2026: closed overnight, and nothing brought staging back)
    if ($linked -and ((Get-Date) - $lastLook).TotalSeconds -ge $check) {
        Watch-Hub      # all day, TWS open or not: while the Mac has the hub, this one keeps the copy and takes over when the Mac goes off
        if ($mac -and (Get-HubState $here) -ne 'hub') { $null = Send-OneReport $mac }      # with the hub here, it reads ONE's folder itself
        $lastLook = Get-Date
    }
    if ($mac -and -not $linked -and ((Get-Date) - $lastLook).TotalSeconds -ge $check) {
        $null = Send-OneReport $mac
        $lastLook = Get-Date
    }
    if (-not $linked) { $linked = Test-Linked; if ($linked) { $url = $here } }      # linked while this was running
    if (-not $mac -and -not $linked -and ($was.Values -contains $true) -and ((Get-Date) - $lastLook).TotalSeconds -ge $check) {
        Watch-Hub
        $lastLook = Get-Date
    }
    Start-Sleep -Seconds $interval
}
