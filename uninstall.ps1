#Requires -Version 5.1
<#
.SYNOPSIS
    Desinstalle MX Keys Smart Backlight (arrete le daemon, supprime le demarrage auto et les fichiers).
#>
$ErrorActionPreference = "SilentlyContinue"

$InstallDir = Join-Path $env:LOCALAPPDATA "MXKeysSmartBacklight"
$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "MXKeysSmartBacklight.lnk"

$Running = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
    Where-Object { $_.CommandLine -like "*mxkeys_smart_backlight.py*" }
foreach ($p in $Running) {
    Write-Host "Arret du daemon (PID $($p.ProcessId))..." -ForegroundColor Yellow
    Stop-Process -Id $p.ProcessId -Force
}

if (Test-Path $ShortcutPath) {
    Remove-Item -Path $ShortcutPath -Force
    Write-Host "Raccourci de demarrage supprime : $ShortcutPath" -ForegroundColor Green
}

if (Test-Path $InstallDir) {
    Remove-Item -Path $InstallDir -Recurse -Force
    Write-Host "Dossier supprime : $InstallDir" -ForegroundColor Green
}

Write-Host "MX Keys Smart Backlight desinstalle." -ForegroundColor Cyan
