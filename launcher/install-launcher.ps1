# Adds a "trading-hub launcher" shortcut to your Startup folder, so the launcher runs at login (N2).
# Switch off the old apps' launchers (desk-launcher, fly-launcher, tws_watcher) only after the cutover week (X).
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'trading-hub launcher.lnk'
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = 'powershell.exe'
$s.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'hub-launcher.ps1')`""
$s.WorkingDirectory = $PSScriptRoot
$s.Save()
"Added $lnk"

# A "Trading Hub" button on the Desktop and in the Start menu: starts the hub if needed and opens it.
$open = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$(Join-Path $PSScriptRoot 'open-hub.ps1')`""
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $b = $ws.CreateShortcut((Join-Path $dir 'Trading Hub.lnk'))
    $b.TargetPath = 'powershell.exe'
    $b.Arguments = $open
    $b.WorkingDirectory = $PSScriptRoot
    $b.IconLocation = 'shell32.dll,13'
    $b.Description = 'Start Trading Hub if needed and open it'
    $b.Save()
    "Added $(Join-Path $dir 'Trading Hub.lnk')"
}
Start-Process powershell.exe -ArgumentList $s.Arguments -WindowStyle Hidden
