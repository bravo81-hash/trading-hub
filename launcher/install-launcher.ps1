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
Start-Process powershell.exe -ArgumentList $s.Arguments -WindowStyle Hidden
