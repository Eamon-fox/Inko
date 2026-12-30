# Run in Windows PowerShell 5.1. Never start an installer or the live client.
param(
    [string]$Python = "$HOME\miniconda3\python.exe",
    [string]$VendorSource,
    [switch]$Package
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$oldQt = $env:QT_QPA_PLATFORM
try {
    if (!(Test-Path -LiteralPath $Python)) { throw 'Pass a Python 3.10 executable with -Python.' }
    $env:QT_QPA_PLATFORM = 'offscreen'
    if (!(Test-Path .\vendor)) {
        if ($VendorSource) {
            # Only the three dependency packages. Never copy the app data directory.
            New-Item -ItemType Directory .\vendor | Out-Null
            foreach ($pattern in 'comtypes','comtypes-*.dist-info','_sounddevice_data','_sounddevice.py','sounddevice.py','sounddevice-*.dist-info') {
                Copy-Item (Join-Path $VendorSource $pattern) -Destination .\vendor -Recurse
            }
        } elseif ($Package) {
            & $Python -E -B -m pip install --no-deps --target vendor -r requirements-vendor.txt
            if ($LASTEXITCODE) { throw 'Cannot prepare vendor libraries.' }
        }
    }
    if (!(Test-Path .\samples\1.wav)) {
        & .\fixtures.ps1
        if (!(Test-Path .\samples\1.wav)) { throw 'No synthetic speech fixture.' }
    }
    & $Python -E -B -X utf8 -m unittest test_core test_message test_hotwords test_edit_tracking test_delivery test_ui test_right_alt test_phone test_floating_mic test_clipboard_guard test_pointer_guard test_key_guard test_stall_recovery
    if ($LASTEXITCODE) { throw 'Windows regression failed.' }
    if ($Package) {
        & .\package-local.ps1
        if ($LASTEXITCODE) { throw 'Inno Setup failed.' }
        $version = (Get-Content ..\VERSION -Raw).Trim()
        $file = Get-Item "release\Inko-Setup-$version.exe"
        if ($file.VersionInfo.ProductVersion.Trim() -ne $version) { throw 'Unexpected installer version.' }
        $file | Select-Object FullName, Length
    }
} finally {
    $env:QT_QPA_PLATFORM = $oldQt
    Pop-Location
}
