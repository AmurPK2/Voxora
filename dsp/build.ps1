$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:ZIG_GLOBAL_CACHE_DIR = Join-Path $PSScriptRoot 'build\cache'
$env:ZIG_LOCAL_CACHE_DIR = Join-Path $PSScriptRoot 'build\objects'
& '.\build\ziglang\zig.exe' c++ -O3 -DNDEBUG -std=c++17 -ffast-math -shared -s -Iinclude/linear/include voice.cpp -o build/final.dll
if ($LASTEXITCODE -ne 0) { throw 'Compilation failed' }
Copy-Item .\build\final.dll -Destination .\voice_v2.dll -Force
Get-Item voice_v2.dll | Format-List Name,Length
