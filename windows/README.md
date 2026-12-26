# Inko · Windows

使用 Windows x64、Windows PowerShell 5.1 和 Python 3.10。本机版安装器依赖用户目录下的 Miniconda。独立版自带隔离的 Python 运行环境，不要求用户安装 Python。运行程序所需的 Windows 组件包括 pywin32、PySide6 和音频设备支持。

## 验证与打包

在仓库根目录运行 `./windows/verify.ps1`。脚本使用离屏 Qt、临时数据库及模拟服务，不打开真实麦克风。样本缺失时用 Microsoft Huihui Desktop 合成测试语音。没有该语音包时需先安装 Windows 中文语音支持。加 `-Package` 还需要 Inno Setup 6 的 `ISCC.exe` 在 PATH 上，以及 .NET Framework 4 的 x64 C# 编译器。

```powershell
.\windows\verify.ps1 -Package
```

运行环境准备及使用已有本机依赖的方法见[构建说明](../docs/installation.md)。安装器生成在 `windows/release/`。请勿在验证时运行安装器。仅在单独安排的交互测试中运行 `test_web.py`、`test_stop_windows.py` 或 `test_ui.py`，这些测试会操作前台窗口。后者还需要本地语音识别模型及 Ollama。不要在操作其他应用时运行。

## 使用

保留用户设置的口述键，0.5.2 全新配置默认为 F8。可以在设置里改为右 Alt 或右 Ctrl。按一次开始，按第二次结束。换窗口时机和 Ctrl+V 兜底见[行为约定](../docs/behavior.md)。

数据保存在 `%LOCALAPPDATA%\VoiceInkLab`，本机安装目录为 `%LOCALAPPDATA%\Programs\Inko`。云端模式使用个人百炼密钥，本机模式需要预先备好 Whisper 模型，选用本机 AI 润色还需要 Ollama 和相应模型。登录启动由现有安装设置控制。

## 独立版录音验证

独立版用 PyInstaller 收集依赖，保留 Python 字节码，使用随包的 CPython 和 `python310._pth` 隔离导入路径。桌面和开始菜单快捷方式直接启动应用，登录启动增加 `--tray`。旧的 Inko.exe 入口通过 Windows 资源管理器打开安装器创建的快捷方式。升级时保留原来的数据目录、应用 ID 和互斥锁。

在出现问题的 Windows 11 设备上，原冻结程序和部分启动器路径可列出设备，但打开录音流时返回 `-9999 / MME 11`。系统共享模式初始化也可返回 `0x80070057`。不能只根据这些代码断定权限关闭或设备被独占。只改采样率、改用 WASAPI 或切换同名设备未解决该问题。

`--self-check` 是不访问麦克风的常规检查。经用户同意后，才在独立测试安装目录下的 PowerShell 执行以下硬件验收。使用与桌面快捷方式相同的运行环境、工作目录和启动参数。不要用旧本机版的启动器代替。

```powershell
$runtime = (Resolve-Path '.\runtime').Path
$test = Start-Process -FilePath "$runtime\pythonw.exe" -WorkingDirectory $runtime -ArgumentList '-I -B -X utf8 -m frozen --check-microphone' -WindowStyle Hidden -Wait -PassThru
if ($test.ExitCode -ne 0) { throw "麦克风检查失败，退出码 $($test.ExitCode)" }
Get-Content "$env:TEMP\Inko-mic-check.txt" -Encoding UTF8
```

该检查使用临时配置，实际点击应用内按钮并模拟 F8 和右 Alt 的处理路径。只统计真实音频帧，不保存音频、不发送到云端、不注册系统热键。默认设备能匹配到列表项时还会测试指定设备。发布前还应从安装后的桌面和开始菜单入口检查录音，在另一应用共享麦克风时重复，并验证本机样本识别。不要把设备枚举、快捷键检测或模拟麦克风的通过当成真实收音成功。
