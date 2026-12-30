$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$stage = Join-Path $PSScriptRoot 'release\current-pc'
New-Item -ItemType Directory -Path $stage -Force | Out-Null
# Older checkouts staged a launcher under its previous name.
if (Test-Path "$stage\VoiceInk.exe") { Remove-Item -LiteralPath "$stage\VoiceInk.exe" }
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /win32icon:brand.ico /reference:System.Windows.Forms.dll "/out:$stage\Inko.exe" Launcher.cs
if ($LASTEXITCODE) { throw 'Launcher compilation failed' }
Copy-Item -LiteralPath ..\shared\lab.txt -Destination $stage -Force
Copy-Item -LiteralPath app.py,engine.py,native.py,clipboard_guard.py,pointer_guard.py,key_guard.py,message_asr.py,storage.py,style.py,floating_mic.py,phone.py,touch_learning.py,touch_compare.py,mic_dev.py,check_microphone.py,hotwords.py,window_hints.py,edit_tracking.py -Destination $stage -Force
New-Item -ItemType Directory -Path "$stage\samples" -Force | Out-Null
Copy-Item -LiteralPath .\samples\1.wav -Destination "$stage\samples" -Force
New-Item -ItemType Directory -Path "$stage\vendor" -Force | Out-Null
Get-ChildItem .\vendor -Name | Where-Object { $_ -match '^(comtypes|_?sounddevice|qrcode)' } | ForEach-Object {
    Copy-Item -LiteralPath (Join-Path .\vendor $_) -Destination "$stage\vendor" -Recurse -Force
}
& ISCC.exe /Q .\Inko-local.iss
if ($LASTEXITCODE) { throw 'Installer compilation failed' }
