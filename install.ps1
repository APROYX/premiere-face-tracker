# Installs the Face Tracker CEP plugin into Adobe Premiere Pro (current user)
$ErrorActionPreference = "Stop"

$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$dest = Join-Path $env:APPDATA "Adobe\CEP\extensions\FaceTracker"

if (Test-Path $dest) {
    Remove-Item -Recurse -Force $dest
}
New-Item -ItemType Directory -Force -Path $dest | Out-Null

# Copy plugin files (excluding install.ps1 and README.md)
Copy-Item -Recurse -Force (Join-Path $src "CSXS") $dest
Copy-Item -Recurse -Force (Join-Path $src "jsx") $dest
Copy-Item -Recurse -Force (Join-Path $src "js") $dest
Copy-Item -Recurse -Force (Join-Path $src "css") $dest
Copy-Item -Recurse -Force (Join-Path $src "tracker") $dest
Copy-Item -Force (Join-Path $src "index.html") $dest

# Enable CEP PlayerDebugMode for CSXS 9..12 so unsigned local panels load
foreach ($ver in 9..12) {
    $regPath = "HKCU:\Software\Adobe\CSXS.$ver"
    if (-not (Test-Path $regPath)) {
        New-Item -Path $regPath -Force | Out-Null
    }
    Set-ItemProperty -Path $regPath -Name "PlayerDebugMode" -Value "1" -Type String
}

Write-Host "Installed Face Tracker CEP plugin to: $dest" -ForegroundColor Green
Write-Host "Restart Adobe Premiere Pro, then open: Window -> Extensions -> Face Tracker" -ForegroundColor Cyan
