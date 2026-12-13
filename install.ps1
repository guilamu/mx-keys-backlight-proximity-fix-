#Requires -Version 5.1
<#
.SYNOPSIS
    Installe MX Keys Smart Backlight en demarrage automatique silencieux (sans fenetre console).
#>
param(
    [switch]$Unattended,
    [double]$Timeout = 10,
    [bool]$UseSolar = $true,
    [double]$Lat = 48.8566,
    [double]$Lon = 2.3522,
    [double]$SunThreshold = 0.0
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourcePy = Join-Path $ScriptDir "mxkeys_smart_backlight.py"
$SourceUninstall = Join-Path $ScriptDir "uninstall.ps1"

if (-not (Test-Path $SourcePy)) {
    Write-Error "Fichier introuvable : $SourcePy"
    exit 1
}

# Trouver pythonw.exe
$PythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PythonCmd) {
    Write-Error "Python introuvable dans le PATH."
    exit 1
}
$PythonDir = Split-Path -Parent $PythonCmd.Source
$PythonW = Join-Path $PythonDir "pythonw.exe"
if (-not (Test-Path $PythonW)) {
    Write-Error "pythonw.exe introuvable dans $PythonDir"
    exit 1
}

# Verifier que le module hid est installe
& $PythonCmd.Source -c "import hid" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Le module Python 'hid' (hidapi) n'est pas installe."
    exit 1
}

Write-Host "=== Installation de MX Keys Smart Backlight ===" -ForegroundColor Cyan

if (-not $Unattended) {
    $ansTimeout = Read-Host "Delai d'extinction apres la derniere frappe en secondes [10]"
    if ($ansTimeout -match '^\d+([.,]\d+)?$') {
        $Timeout = [double]($ansTimeout -replace ',', '.')
    }

    $ansSolar = Read-Host "Couper le retroeclairage automatiquement le jour (lever/coucher du soleil) ? [O/n]"
    if ($ansSolar -match '^[nN]') {
        $UseSolar = $false
    } else {
        $UseSolar = $true
        $ansLat = Read-Host "  Latitude (Entree = 48.8566 Paris)"
        if ($ansLat -match '^-?\d+([.,]\d+)?$') { $Lat = [double]($ansLat -replace ',', '.') }
        $ansLon = Read-Host "  Longitude (Entree = 2.3522 Paris)"
        if ($ansLon -match '^-?\d+([.,]\d+)?$') { $Lon = [double]($ansLon -replace ',', '.') }
        $ansThr = Read-Host "  Seuil elevation solaire en degres (0 = coucher exact, 2 = ~15 min avant) [0]"
        if ($ansThr -match '^-?\d+([.,]\d+)?$') { $SunThreshold = [double]($ansThr -replace ',', '.') }
    }
}

$InstallDir = Join-Path $env:LOCALAPPDATA "MXKeysSmartBacklight"
$InstalledPy = Join-Path $InstallDir "mxkeys_smart_backlight.py"
$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "MXKeysSmartBacklight.lnk"

# Arreter toute instance en cours
$Running = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
    Where-Object { $_.CommandLine -like "*mxkeys_smart_backlight.py*" }
foreach ($p in $Running) {
    Write-Host "Arret de l'instance en cours (PID $($p.ProcessId))..." -ForegroundColor Yellow
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

# Copier les fichiers dans %LOCALAPPDATA%\MXKeysSmartBacklight
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
Copy-Item -Path $SourcePy -Destination $InstalledPy -Force
if (Test-Path $SourceUninstall) {
    Copy-Item -Path $SourceUninstall -Destination (Join-Path $InstallDir "uninstall.ps1") -Force
}

# Construire les arguments (format invariant avec point decimal)
$Inv = [System.Globalization.CultureInfo]::InvariantCulture
$ArgList = @("""$InstalledPy""", "--timeout", $Timeout.ToString($Inv))
if ($UseSolar) {
    $ArgList += @("--lat", $Lat.ToString($Inv), "--lon", $Lon.ToString($Inv), "--sun-threshold", $SunThreshold.ToString($Inv))
} else {
    $ArgList += "--always"
}
$Arguments = $ArgList -join " "

# Creer le raccourci dans le dossier Demarrage de Windows
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = $Arguments
$Shortcut.WorkingDirectory = $InstallDir
$Shortcut.Description = "MX Keys Smart Backlight (desactive le capteur de proximite au repos)"
$Shortcut.Save()

Write-Host ""
Write-Host "Installation terminee !" -ForegroundColor Green
Write-Host "  Script    : $InstalledPy"
Write-Host "  Demarrage : $ShortcutPath"
Write-Host "  Mode      : timeout=$($Timeout)s | $(if ($UseSolar) { "soleil ON ($Lat, $Lon, seuil=${SunThreshold} deg)" } else { "soleil OFF (24h/24 a la frappe)" })"

# Lancer immediatement en arriere-plan (silencieux)
Start-Process -FilePath $PythonW -ArgumentList $Arguments -WorkingDirectory $InstallDir
Write-Host "Daemon lance en arriere-plan (silencieux)." -ForegroundColor Cyan
Write-Host "Pour desinstaller plus tard : powershell -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
