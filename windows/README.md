# Inko · Windows

使用 Windows x64、Windows PowerShell 5.1 和 Python 3.10。本机版安装器依赖用户目录下的 Miniconda。独立版自带隔离的 Python 运行环境，不要求用户安装 Python。运行程序所需的 Windows 组件包括 pywin32、PySide6 和音频设备支持。

## 验证与打包

在仓库根目录运行 `./windows/verify.ps1`。脚本使用离屏 Qt、临时数据库及模拟服务，不打开真实麦克风。样本缺失时用 Microsoft Huihui Desktop 合成测试语音。没有该语音包时需先安装 Windows 中文语音支持。加 `-Package` 还需要 Inno Setup 6 的 `ISCC.exe` 在 PATH 上，以及 .NET Framework 4 的 x64 C# 编译器。

```powershell
.\windows\verify.ps1 -Package
```

运行环境准备及使用已有本机依赖的方法见[构建说明](../docs/installation.md)。安装器生成在 `windows/release/`。请勿在验证时运行安装器。首次启动、连接与试写由 `test_ui.py` 离屏验证。仅在单独安排的交互测试中运行 `test_web.py`、`test_right_alt_interactive.py` 或 `test_stop_windows.py`，这些测试会操作前台窗口。先从托盘退出正式版和开发版，避免重复响应口述键。不要在操作其他应用时运行。

## 使用

在托盘菜单勾选「悬浮麦克风」。左键开始口述，再点一次结束。实体鼠标松开即触发，只有手机触控板点击悬浮按钮会等待至少 600 毫秒，方便轻点两下按住拖动。实体右 Alt 和手机 Alt 不需要等待。录音时按钮显示红色停止图标，识别中显示省略号。拖动可以调整位置，右键隐藏，托盘菜单可以重新显示。点击不会激活浮窗，写入时仍以结束口述时的输入框为准。

正式版尚未包含此功能时，可以单独运行开发入口 `pythonw.exe -E -B -X utf8 mic_dev.py`。它通过已安装的独立版 Inko 的右 Alt 处理入口切换口述，需要保持右 Alt 设置。托盘有单独的麦克风图标。使用集成悬浮球的版本前先退出这个开发入口。

保留用户设置的口述键，全新配置默认为右 Alt。可以在设置里改为右 Ctrl 或功能键。按一次开始，按第二次结束。换窗口时机和 Ctrl+V 兜底见[行为约定](../docs/behavior.md)。

数据保存在 `%LOCALAPPDATA%\VoiceInkLab`，本机安装目录为 `%LOCALAPPDATA%\Programs\Inko`。首次使用时填写百炼北京地域密钥，测试连接后点「保存并试写」。语音实时发给百炼，按量计费。识别失败后不再调用其他服务。登录启动由现有安装设置控制。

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

该检查使用临时配置，实际点击应用内按钮并模拟右 Alt 的处理路径。只统计真实音频帧，不保存音频、不发送到云端、不注册系统热键。默认设备能匹配到列表项时还会测试指定设备。发布前还应从安装后的桌面和开始菜单入口检查录音，在另一应用共享麦克风时重复，并验证应用内样本试写。不要把设备枚举、快捷键检测或模拟麦克风的通过当成真实收音成功。
