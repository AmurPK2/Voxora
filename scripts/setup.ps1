#Requires -Version 5.1
[CmdletBinding()]
param(
    [string] $Python,
    [string] $VoicePacks,
    [switch] $UsePrebuilt
)

$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'Voxora requires Windows x64.'
}
$root = Split-Path -Parent $PSScriptRoot
$envPython = Join-Path $root '.venv\Scripts\python.exe'
$check = "import sys, sysconfig; sys.exit(0 if sys.version_info[:2] == (3, 14) and sysconfig.get_platform() == 'win-amd64' and not sysconfig.get_config_var('Py_GIL_DISABLED') else 1)"

if (-not (Test-Path -LiteralPath $envPython -PathType Leaf)) {
    $options = @()
    if (-not $Python) {
        if (Get-Command py.exe -ErrorAction SilentlyContinue) {
            $Python = 'py.exe'
            $options = @('-3.14')
        } else {
            $Python = 'python.exe'
        }
    }
    & $Python @options -I -c $check
    if ($LASTEXITCODE) {
        throw 'Install standard 64-bit CPython 3.14 or pass -Python with the path to its python.exe.'
    }
    & $Python @options -I -m venv (Join-Path $root '.venv')
    if ($LASTEXITCODE) { throw 'Unable to create the project virtual environment.' }
}

& $envPython -I -c $check
if ($LASTEXITCODE) { throw 'The current .venv must use standard CPython 3.14 x64.' }
& $envPython -I -m pip install --only-binary=:all: -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE) { throw 'Failed to install the Python dependencies.' }

if ($UsePrebuilt) {
    $app = Join-Path $root 'Voxora.exe'
    if (-not (Test-Path -LiteralPath $app -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $root 'dsp\voice_v2.dll') -PathType Leaf)) {
        throw 'Prebuilt files missing. Use the Windows release ZIP, or run setup.ps1 without -UsePrebuilt.'
    }
    $test = Start-Process -FilePath $app -WorkingDirectory $root -ArgumentList '--self-test' -Wait -WindowStyle Hidden -PassThru
    if ($test.ExitCode) { throw 'The local startup check failed. See tests\host-result.json.' }
} else {
    $buildDir = Join-Path $root 'dsp\build'
    if (-not (Test-Path -LiteralPath (Join-Path $buildDir 'ziglang\zig.exe') -PathType Leaf)) {
        & $envPython -I -m pip install --only-binary=:all: --target $buildDir ziglang==0.13.0
        if ($LASTEXITCODE) { throw 'Failed to install the local Zig compiler.' }
    }
    & (Join-Path $PSScriptRoot 'build.ps1')
}

if ($VoicePacks) {
    & $envPython -I -B (Join-Path $PSScriptRoot 'voices.py') --import-from $VoicePacks
    if ($LASTEXITCODE) { throw 'The base app was built, but voice pack import failed.' }
} else {
    Write-Host 'AI voices are optional. Run .\.venv\Scripts\python.exe scripts\voices.py --sources for instructions.'
}
Write-Host "Open $(Join-Path $root 'Voxora.exe') to start."
