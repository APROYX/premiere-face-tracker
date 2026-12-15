# Builds standalone face_tracker.exe (PyInstaller --onedir) and wraps the entire
# Premiere Pro CEP plugin into a single native Windows GUI installer: dist\FaceTracker-Setup.exe
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$buildDir = Join-Path $root "build_tmp"
$distDir = Join-Path $root "dist"
$stageDir = Join-Path $buildDir "stage"

if (Test-Path $buildDir) { Remove-Item -Recurse -Force $buildDir }
New-Item -ItemType Directory -Force -Path $stageDir, $distDir | Out-Null

$modelFile = Join-Path $root "tracker\models\face_landmarker.task"
$trackerScript = Join-Path $root "tracker\face_tracker.py"

Write-Host "[1/3] Building standalone face_tracker.exe with PyInstaller..." -ForegroundColor Cyan
Push-Location $root
try {
    & pyinstaller --noconfirm --clean --onedir --console `
        --name face_tracker `
        --distpath (Join-Path $buildDir "py_dist") `
        --workpath (Join-Path $buildDir "py_work") `
        --specpath $buildDir `
        --collect-all mediapipe `
        --exclude-module tensorflow `
        --exclude-module tensorboard `
        --exclude-module keras `
        --exclude-module onnxruntime `
        --exclude-module scipy `
        --exclude-module pandas `
        --exclude-module torch `
        --exclude-module tkinter `
        --exclude-module IPython `
        --exclude-module jupyter `
        --add-data "${modelFile};models" `
        $trackerScript
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

Write-Host "[2/3] Staging CEP plugin + standalone engine into payload.zip..." -ForegroundColor Cyan
Copy-Item -Recurse -Force (Join-Path $root "CSXS") $stageDir
Copy-Item -Recurse -Force (Join-Path $root "jsx") $stageDir
Copy-Item -Recurse -Force (Join-Path $root "js") $stageDir
Copy-Item -Recurse -Force (Join-Path $root "css") $stageDir
Copy-Item -Force (Join-Path $root "index.html") $stageDir
New-Item -ItemType Directory -Force -Path (Join-Path $stageDir "tracker") | Out-Null
Copy-Item -Recurse -Force (Join-Path $buildDir "py_dist\face_tracker") (Join-Path $stageDir "tracker\face_tracker")

$zipPath = Join-Path $buildDir "payload.zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stageDir, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)

Write-Host "[3/3] Compiling native Windows GUI installer FaceTracker-Setup.exe..." -ForegroundColor Cyan
$csc = Get-ChildItem "C:\Windows\Microsoft.NET\Framework64\v4.0*\csc.exe" | Select-Object -First 1 -ExpandProperty FullName
if (-not $csc) { throw ".NET Framework csc.exe not found." }

$outExe = Join-Path $distDir "FaceTracker-Setup.exe"
$csFile = Join-Path $root "installer\Installer.cs"
$iconFile = Join-Path $root "assets\icon.ico"
$cscArgs = @(
    "/nologo", "/target:winexe", "/optimize+",
    "/out:$outExe",
    "/reference:System.Windows.Forms.dll",
    "/reference:System.Drawing.dll",
    "/reference:System.IO.Compression.dll",
    "/reference:System.IO.Compression.FileSystem.dll",
    "/resource:$zipPath,FaceTracker.payload.zip"
)
if (Test-Path $iconFile) { $cscArgs += "/win32icon:$iconFile" }
$cscArgs += $csFile
& $csc @cscArgs
if ($LASTEXITCODE -ne 0) { throw "csc.exe failed with exit code $LASTEXITCODE" }

$sizeMB = [math]::Round((Get-Item $outExe).Length / 1MB, 1)
Write-Host "Built $outExe ($sizeMB MB)" -ForegroundColor Green
