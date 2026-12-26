# Run in a clean venv after verify.ps1 -Package. Do not bundle the build PC's site-packages.
param([string]$Python = "$PSScriptRoot\build\clean\Scripts\python.exe")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python -I -m PyInstaller --clean --noconfirm --windowed --onedir --name Inko --icon "$pwd\brand.ico" `
        --specpath build\standalone --distpath release\standalone --workpath build\standalone `
        --add-data "$pwd\samples\1.wav;samples" --add-data "$pwd\..\shared\lab.txt;." `
        --collect-data opencc --collect-all comtypes --collect-all _sounddevice_data `
        --collect-data faster_whisper --collect-binaries ctranslate2 --hidden-import win32timezone `
        --exclude-module tkinter --exclude-module PySide6.QtWebEngineWidgets frozen.py
    if ($LASTEXITCODE) { throw 'Freezing failed.' }
    $app = (Resolve-Path 'release\standalone\Inko\Inko.exe').Path
    $test = Start-Process -FilePath $app -ArgumentList '--self-check' -PassThru
    if (!$test.WaitForExit(60000)) { $test.Kill(); throw 'Self-check timed out.' }
    if ($test.ExitCode -ne 0) { throw 'Check Inko-smoke.log in TEMP.' }
    & ISCC.exe /Q /DStandalone .\Inko-local.iss
    if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    $version = (Get-Content ..\VERSION -Raw).Trim()
    $file = Get-Item "release\Inko-Windows-x64-$version.exe"
    if ($file.VersionInfo.ProductVersion.Trim() -ne $version) { throw 'Unexpected installer version.' }
    $file | Select-Object FullName, Length
} finally {
    Pop-Location
}
