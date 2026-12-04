# Removes the trading-hub launcher: deletes its Startup shortcut and stops the running launcher. The hub itself is left alone.
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'trading-hub launcher.lnk'
if (Test-Path $lnk) { Remove-Item $lnk; "Removed $lnk" }
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $b = Join-Path $dir 'Trading Hub.lnk'
    if (Test-Path $b) { Remove-Item $b; "Removed $b" }
}
Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" |
    Where-Object { $_.CommandLine -like '*hub-launcher.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId; "Stopped launcher (PID $($_.ProcessId))" }
