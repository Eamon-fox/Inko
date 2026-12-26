$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$dir=Join-Path $PSScriptRoot 'holdout'
New-Item -Path $dir -ItemType Directory -Force | Out-Null
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoice('Microsoft Huihui Desktop')
$voice.Rate=-1
$fmt=[System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$corpus=@(
'请只读检查这个仓库，先不要运行任何命令，也别提交代码。把你发现的三个问题按严重程度排序。',
'请把重试次数从三次改成五次，等等，改成四次。超时时间依然保持十五秒。',
'帮我检查 GitHub 上的这个项目，看看 README 点 MD 里面的安装方式是否适用于 Windows。',
'用 Python 写一个脚本，把这些 CSV 文件合并成一个表，保留原来的列名，不要覆盖源文件。',
'帮我写一个给 ChatGPT 的提示词，要求它用简体中文回答，最后附上英文摘要。',
'先暂停。我刚刚说错了。不要删除测试目录，只要把里面超过一百兆的文件列出来。',
'检查一下 API 的请求有没有返回错误码四零三，重点看一下 token 是不是已经过期。',
'请在 VS Code 里打开 main 点 py，看看第八十二行和第九十五行为什么报错，先不用改。',
'先列出两套方案，比较成本和延迟，等我确认再开始。注意每月预算是三十元，不是三百元。',
'我现在用的是 Windows 十一，内存三十二 GB。这个模型能不能只在本机运行？'
)
$i=0
foreach($item in $corpus){
 $i++
 $voice.SetOutputToWaveFile((Join-Path $dir "$i.wav"),$fmt)
 $voice.Speak($item)
 $voice.SetOutputToNull()
}
$voice.Dispose()
$corpus|ConvertTo-Json|Set-Content -Encoding utf8 (Join-Path $dir 'reference.json')
