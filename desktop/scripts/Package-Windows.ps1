#Requires -Version 7.2
[CmdletBinding()]
param([switch]$Installer)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $hostLine = rustc -vV | Where-Object { $_ -like 'host:*' }
    $triple = $hostLine.Split(' ')[1]
    if ($triple -notin 'x86_64-pc-windows-gnu','x86_64-pc-windows-msvc') {
        throw 'Use an x86_64 Windows Rust host'
    }
    npm --prefix ui run build
    if ($LASTEXITCODE) { throw 'Failed to build the UI' }
    cargo build --workspace --release --locked
    if ($LASTEXITCODE) { throw 'Release build failed' }
    $info = cargo metadata --locked --format-version 1 --filter-platform $triple | ConvertFrom-Json -Depth 100
    if ($LASTEXITCODE) { throw 'Could not collect dependency notices' }
    $version = (Get-Content -LiteralPath 'src-tauri/tauri.conf.json' -Raw | ConvertFrom-Json).version
    if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+([.-][a-zA-Z0-9]+)*$') { throw 'Unexpected version string' }
    $dir = Join-Path $PWD "artifacts\Voxora-$version"
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Copy-Item -LiteralPath 'target\release\voxora-desktop.exe' -Destination "$dir\Voxora.exe"
    Copy-Item -LiteralPath 'target\release\voxora-cli.exe' -Destination $dir
    $resources = @{ "../artifacts/Voxora-$version/NOTICES.txt" = 'NOTICES.txt' }
    if ($triple.EndsWith('-gnu')) {
        Copy-Item -LiteralPath 'target\release\WebView2Loader.dll' -Destination $dir
    }
    # Resolve license files only inside crates from the locked Cargo registry.
    $notices = [System.Text.StringBuilder]::new()
    foreach ($path in '../dsp/include/stretch/LICENSE.txt','../dsp/include/linear/LICENSE.txt','ui/dist/UI-NOTICES.md') {
        [void]$notices.AppendLine((Get-Content -LiteralPath $path -Raw))
    }
    foreach ($dep in ($info.packages | Sort-Object name,version)) {
        if ($dep.source -notlike 'registry+*') { continue }
        $src = Split-Path -Parent $dep.manifest_path
        [void]$notices.AppendLine("---- $($dep.name) $($dep.version) | $($dep.license) ----")
        [void]$notices.AppendLine("https://crates.io/crates/$($dep.name)/$($dep.version)")
        foreach ($file in (Get-ChildItem -LiteralPath $src -File | Where-Object { $_.Name -match '^(COPYING|LICENSE|NOTICE)([-.].*)?$' })) {
            [void]$notices.AppendLine((Get-Content -LiteralPath $file.FullName -Raw))
        }
    }
    $notices.ToString() | Set-Content -LiteralPath "$dir\NOTICES.txt" -Encoding utf8
    $files = @("$dir\Voxora.exe","$dir\voxora-cli.exe","$dir\NOTICES.txt")
    if ($triple.EndsWith('-gnu')) { $files += "$dir\WebView2Loader.dll" }
    Compress-Archive -LiteralPath $files -DestinationPath "$dir-windows-x64.zip" -Force
    Get-FileHash -LiteralPath "$dir\Voxora.exe","$dir-windows-x64.zip"
    if ($Installer) {
        # The Tauri bundler adds the matching GNU WebView2 loader automatically.
        $config = @{ bundle = @{ resources = $resources } } | ConvertTo-Json -Depth 6
        $config | Set-Content -LiteralPath artifacts/bundle.json -Encoding utf8
        & .\ui\node_modules\.bin\tauri.cmd bundle --ci --no-sign --no-binary-patching -b nsis --config artifacts/bundle.json
        if ($LASTEXITCODE) { throw 'Unsigned installer build failed' }
    }
} finally {
    Pop-Location
}
