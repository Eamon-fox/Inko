# 声笺 · Windows

使用 Windows x64、Windows PowerShell 5.1 和 Python 3.10。当前本机版安装器假定用户目录存在 Miniconda 运行环境，尚不能作为实验室通用安装器分发。运行程序所需的 Windows 组件包括 pywin32、PySide6 和音频设备支持。

## 验证与打包

在仓库根目录运行 `./windows/verify.ps1`。脚本使用离屏 Qt、临时数据库及模拟服务，不打开真实麦克风。样本缺失时用 Microsoft Huihui Desktop 合成测试语音。没有该语音包时需先安装 Windows 中文语音支持。加 `-Package` 还需要 Inno Setup 6 的 `ISCC.exe` 在 PATH 上，以及 .NET Framework 4 的 x64 C# 编译器。

```powershell
.\windows\verify.ps1 -Package
```

运行环境准备及使用已有本机依赖的方法见[构建说明](../docs/installation.md)。安装器生成在 `windows/release/`。请勿在验证时运行安装器。仅在单独安排的交互测试中运行 `test_web.py`、`test_stop_windows.py` 或 `test_ui.py`，这些测试会操作前台窗口。后者还需要本地语音识别模型及 Ollama。不要在操作其他应用时运行。

## 使用

保留用户设置的口述键，0.5.2 全新配置默认为 F8。可以在设置里改为右 Alt 或右 Ctrl。按一次开始，按第二次结束。换窗口时机和 Ctrl+V 兜底见[行为约定](../docs/behavior.md)。

数据保存在 `%LOCALAPPDATA%\VoiceInkLab`，本机安装目录为 `%LOCALAPPDATA%\Programs\VoiceInk`。云端模式使用个人百炼密钥，本机模式需要预先备好 Whisper 模型，选用本机 AI 润色还需要 Ollama 和相应模型。登录启动由现有安装设置控制。
