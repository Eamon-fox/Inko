# 从源码构建

已克隆过的电脑直接进入现有仓库，按[首页](../README.md)同步。新电脑需要 Git、GitHub 仓库读取权限和已配置的 SSH 密钥。首次克隆运行以下命令。

```sh
git clone git@github.com:Eamon-fox/VoiceInk.git
cd VoiceInk
```

以下命令均从仓库根目录执行。构建与离线测试不要求提供听写密钥。首次下载依赖需要网络。

## macOS

使用 Apple 芯片 Mac、macOS 14 或更高版本、Xcode 命令行工具和 Python 3。先确认可以运行 `swiftc --version`。

```sh
python3 tools/check.py
bash macOS/build.sh --stage
```

输出为 `macOS/build/声笺.app`。**保留 `--stage`**，省略时脚本会覆盖用户应用目录中的声笺。签名、权限和 Fn 键设置见 [macOS 说明](../macOS/README.md)。

## Windows

使用 Windows x64、Windows PowerShell 5.1、Python 3.10 x64。没有样本时脚本会用 Microsoft Huihui Desktop 生成中文音频。打包还需要 .NET Framework 4 x64 编译器和 PATH 中的 Inno Setup 6 命令 `ISCC.exe`。

### 已有本机开发环境

默认使用用户目录下 Miniconda 的 Python。若已有旧项目的依赖，首次构建时可以从下列位置复制指定的三个依赖包。后续可省略 `-VendorSource`。

```powershell
& "$HOME\miniconda3\python.exe" -X utf8 tools/check.py
.\windows\verify.ps1 -VendorSource "$HOME\VoiceInkLab\vendor" -Package
```

### 独立测试环境

有 Python 启动器的电脑可创建专用虚拟环境，避免改动现有应用依赖。

```powershell
py -3.10 -m venv .venv-win
$python = (Resolve-Path .\.venv-win\Scripts\python.exe).Path
& $python -m pip install -r .\windows\requirements.txt
& $python -X utf8 tools/check.py
.\windows\verify.ps1 -Python $python -Package
```

省略 `-Package` 只运行测试。打包时若缺少 `windows/vendor`，脚本用 pip 将指定依赖放在该目录。安装器输出在 `windows/release/`。脚本不会启动安装器。即便从虚拟环境构建，0.5.2 的安装器仍要求目标电脑有 `%USERPROFILE%\miniconda3\pythonw.exe` 和相应依赖。详见 [Windows 说明](../windows/README.md)。

## iPhone 实验

在 Mac 建立单独测试环境，已验证的解释器为 Python 3.14。

```sh
python3.14 -m venv .venv-mobile
.venv-mobile/bin/python -m pip install -r iPhone/requirements.lock
.venv-mobile/bin/python tools/test_iphone.py
```

测试只使用本机临时文件和回环地址。无需向手机安装任何内容。详见 [iPhone 说明](../iPhone/README.md)。
