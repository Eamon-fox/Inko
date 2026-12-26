# Inko 协作约定

本仓库是 Inko 的开发主目录。开始前读 README.md、docs/behavior.md 和 docs/testing.md，并检查 git status、当前分支及远端。用户电脑上名为 VoiceInkLab 的旧开发目录仅供回溯。不要用旧目录内的跨平台副本覆盖本仓库。

## 日常开发与测试

**默认用开发版测试。只有用户明确要求正式更新时，才按指定平台和范围打包、安装或替换正式版。** 修改代码、运行回归、打开开发版、提交和同步源码都不代表要求正式更新。

- macOS 离线回归用 `bash macOS/dev.sh --check`，交互测试用 `bash macOS/dev.sh`。修改源码后先退出旧的开发版再启动，确保测试的是最新代码。
- 开发版可直接录音并调用百炼 API。使用独立设置、历史和词典，密钥可单独配置或由用户勾选只读使用正式版密钥。变更权限、启动真实录音、调用付费 API 或部署服务前，先明确任务范围。
- 应用内试写可保留正式版。测试全局口述键和跨应用粘贴时，需允许开发版使用麦克风和辅助功能，并从菜单栏退出正式版。仅关闭窗口不会释放全局键。详见 [macOS 开发流程](macOS/README.md)。
- Windows 日常离屏回归用 `.\windows\verify.ps1`，不加 `-Package`。纯文档变更只做暂存区检查和源码同步验证，无需构建客户端。

## 修改与验证

- 影响听写、输入、热词、纠正或隐私的变更，先对照行为表，检查 macOS 和 Windows 的对应实现。通用业务变更应在同一分支提交两端代码和回归测试，记录平台差异。
- Swift 入口为 macOS/App.swift、Desktop.swift 和 Paste.swift。Windows 入口为 windows/app.py、native.py 和 edit_tracking.py。iPhone 是独立实验，改动 windows/hotwords.py 时也要运行 iPhone 的离线测试。
- 先在本地检查暂存区，再推送。两台电脑都应从同一个远端获取同一个提交，验证本地 HEAD、上游提交和工作区。任一端未同步或未验证时标记 sync_pending，说明缺少哪项验证。不强制覆盖他人的分支或未提交工作。
- 正式更新时，macOS 先用 `bash macOS/build.sh --stage` 验证，Windows 用 `.\windows\verify.ps1 -Package` 验证并打包。仅在用户要求安装的平台上省略 `--stage` 或运行安装器。
- 发布时同步更新 VERSION、macOS/Info.plist、windows/app.py、windows/Launcher.cs、windows/Inko-local.iss 和 CHANGELOG.md。两端通过后标记 vX.Y.Z，不移动旧标签。

## 更名兼容

产品名统一为 Inko。保留 local.voiceink.mac、local.voiceink.preview、VoiceInkLab、VoiceInkDev、VoiceInk.Desktop 和现有互斥锁，避免影响钥匙串、用户设置、历史和升级。移动端服务路径、环境变量和请求头也保持兼容。

## 数据边界

仅提交经审查的源码、测试、文档、公共词汇和品牌资源。禁止提交真实密钥、令牌、安装二维码、含凭据的快捷指令、个人配置、词典、语音、历史、截图、数据库、依赖目录和安装产物。禁止在日志中输出真实识别正文或密钥。测试优先使用合成数据。Git 仅同步源码，禁止把用户数据目录纳入同步。
