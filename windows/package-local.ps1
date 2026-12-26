$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$stage = Join-Path $PSScriptRoot 'release\current-pc'
New-Item -ItemType Directory -Path $stage -Force | Out-Null
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /win32icon:brand.ico /reference:System.Windows.Forms.dll "/out:$stage\VoiceInk.exe" Launcher.cs
if ($LASTEXITCODE) { throw 'Launcher compilation failed' }
Copy-Item -LiteralPath app.py,engine.py,native.py,message_asr.py,storage.py,style.py,check_microphone.py,hotwords.py,window_hints.py,edit_tracking.py -Destination $stage -Force
New-Item -ItemType Directory -Path "$stage\samples" -Force | Out-Null
Copy-Item -LiteralPath .\samples\1.wav -Destination "$stage\samples" -Force
Copy-Item -LiteralPath .\vendor -Destination $stage -Recurse -Force
& ISCC.exe /Q .\VoiceInk-local.iss
if ($LASTEXITCODE) { throw 'Installer compilation failed' }
