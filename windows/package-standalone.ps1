# Run in a clean venv after verify.ps1 -Package. Do not bundle the build PC's site-packages.
param([string]$Python = "$PSScriptRoot\build\clean\Scripts\python.exe")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    & $Python -I -m PyInstaller --clean --noconfirm --windowed --onedir --debug noarchive --contents-directory runtime --name Inko --icon "$pwd\brand.ico" `
        --specpath build\standalone --distpath release\standalone --workpath build\standalone `
        --add-data "$pwd\samples\1.wav;samples" --add-data "$pwd\..\shared\lab.txt;." `
        --collect-data opencc --collect-all comtypes --collect-all _sounddevice_data `
        --collect-data faster_whisper --collect-binaries ctranslate2 --hidden-import win32timezone `
        --exclude-module tkinter --exclude-module PySide6.QtWebEngineWidgets frozen.py
    if ($LASTEXITCODE) { throw 'Freezing failed.' }
    # Keep the dependency collection, but start the GUI with the original CPython
    # executable. On affected Windows builds the frozen bootloader cannot open capture.
    $runtime = (Resolve-Path 'release\standalone\Inko\runtime').Path
    $base = & $Python -I -c "import sys; assert sys.version_info[:2] == (3,10) and sys.maxsize > 2**32; print(sys.base_prefix)"
    if ($LASTEXITCODE) { throw 'Expected Python 3.10 x64.' }
    Copy-Item -LiteralPath "$base\pythonw.exe",'.\frozen.py' -Destination $runtime -Force
    $license = @("$base\LICENSE_PYTHON.txt", "$base\LICENSE.txt") | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (!$license) { throw 'Missing Python license.' }
    Copy-Item -LiteralPath $license -Destination "$runtime\LICENSE_PYTHON.txt" -Force
    @('.', 'win32', 'win32\lib', 'pywin32_system32', 'Pythonwin') | Set-Content "$runtime\python310._pth" -Encoding ASCII
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /define:STANDALONE /win32icon:brand.ico /reference:System.Windows.Forms.dll /out:release\standalone\Inko\Inko.exe Launcher.cs
    if ($LASTEXITCODE) { throw 'Launcher compilation failed.' }
    $app = (Resolve-Path 'release\standalone\Inko\Inko.exe').Path
    $test = Start-Process -FilePath $app -ArgumentList '--self-check' -WindowStyle Hidden -PassThru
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
