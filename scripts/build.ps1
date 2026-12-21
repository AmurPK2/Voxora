#Requires -Version 5.1
# Rebuild without downloading anything. Run setup.ps1 once to install dependencies.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
foreach ($file in @($python, (Join-Path $root 'dsp\build\ziglang\zig.exe'))) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Missing $file. Run scripts\setup.ps1 first."
    }
}
if (-not (Test-Path -LiteralPath $csc -PathType Leaf)) {
    throw 'Install the 64-bit .NET Framework 4.x compiler to build the Windows launcher.'
}

$oldGlobalCache = $env:ZIG_GLOBAL_CACHE_DIR
$oldLocalCache = $env:ZIG_LOCAL_CACHE_DIR
$oldQt = $env:QT_QPA_PLATFORM
Push-Location -LiteralPath $root
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    if (-not (Test-Path -LiteralPath 'assets\Voxora.ico' -PathType Leaf)) {
        & $python -B -E -s build_icon.py
        if ($LASTEXITCODE) { throw 'Could not build the Voxora icon.' }
    }

    & .\dsp\build.ps1
    Set-Location -LiteralPath $root
    & $python -B -E -s -c "import app, dsp, numpy as np; y = dsp.Shifter().process(np.zeros(480), 0, 0); assert np.isfinite(y).all()"
    if ($LASTEXITCODE) { throw 'Native DSP or UI import failed.' }

    & $csc /nologo /target:winexe /platform:x64 /win32icon:assets\Voxora.ico /out:Voxora.exe /r:System.Windows.Forms.dll Launcher.cs
    if ($LASTEXITCODE) { throw 'Could not build Voxora.exe. Close any running copy before rebuilding.' }
    Write-Host "Built Voxora $((Get-Item -LiteralPath '.\Voxora.exe').VersionInfo.ProductVersion)"
} finally {
    Pop-Location
    $env:ZIG_GLOBAL_CACHE_DIR = $oldGlobalCache
    $env:ZIG_LOCAL_CACHE_DIR = $oldLocalCache
    $env:QT_QPA_PLATFORM = $oldQt
}
