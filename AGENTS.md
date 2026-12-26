# Inko 协作约定

本仓库是 Inko 的开发主目录。开始前读 README.md、docs/behavior.md 和 docs/testing.md，并检查 git status、当前分支及远端。用户电脑上名为 VoiceInkLab 的旧开发目录仅供回溯。不要用旧目录内的跨平台副本覆盖本仓库。

## 修改与验证

- 影响听写、输入、热词、纠正或隐私的变更，先对照行为表，检查 macOS 和 Windows 的对应实现。通用业务变更应在同一分支提交两端代码和回归测试，记录平台差异。
- Swift 入口为 macOS/App.swift、Desktop.swift 和 Paste.swift。Windows 入口为 windows/app.py、native.py 和 edit_tracking.py。iPhone 是独立实验，改动 windows/hotwords.py 时也要运行 iPhone 的离线测试。
- 使用 macOS/build.sh --stage 与 windows/verify.ps1 -Package。默认只构建和测试。更新用户在用的客户端、变更权限、启动真实录音或部署服务前，要明确任务范围。
- 先在本地检查暂存区，再推送。两台电脑都应从同一个远端获取同一个提交，验证本地 HEAD、上游提交和工作区。任一端未同步或未验证时标记 sync_pending，说明缺少哪项验证。不强制覆盖他人的分支或未提交工作。
- 发布时同步更新 VERSION、macOS/Info.plist、windows/app.py、windows/Launcher.cs、windows/Inko-local.iss 和 CHANGELOG.md。两端通过后标记 vX.Y.Z，不移动旧标签。

## 更名兼容

产品名统一为 Inko。保留 local.voiceink.mac、local.voiceink.preview、VoiceInkLab、VoiceInkDev、VoiceInk.Desktop 和现有互斥锁，避免影响钥匙串、用户设置、历史和升级。移动端服务路径、环境变量和请求头也保持兼容。

## 数据边界

仅提交经审查的源码、测试、文档、公共词汇和品牌资源。禁止提交真实密钥、令牌、安装二维码、含凭据的快捷指令、个人配置、词典、语音、历史、截图、数据库、依赖目录和安装产物。禁止在日志中输出真实识别正文或密钥。测试优先使用合成数据。Git 仅同步源码，禁止把用户数据目录纳入同步。
