$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$root=Join-Path $PSScriptRoot 'samples'
New-Item -Path $root -ItemType Directory -Force | Out-Null
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoice("Microsoft Huihui Desktop")
$voice.Rate=-2
$fmt=[System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$i=0
foreach($sample in @(
'嗯，你先把那个 config 点 yaml 里的 timeout 改成三十，哦不，六十。先别改代码，先跟我说下影响。',
'请先检查一下这个项目的配置文件，告诉我哪里出了问题。不要删除任何文件，也不要修改代码，等我确认以后再执行。',
'帮我给 Codex 写一个提示词，检查 Python 脚本和 API 的返回值。只列出问题，先不要执行。',
'把超时时间改成三十秒，不对，六十秒。不要改端口号，保持八零八零。'
)) {
 $i++
 $voice.SetOutputToWaveFile((Join-Path $root "$i.wav"),$fmt)
 $voice.Speak($sample)
 $voice.SetOutputToNull()
}
$voice.Dispose()
