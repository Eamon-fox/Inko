# 测试清单

先按[构建说明](installation.md)准备依赖。自动回归在仓库根目录运行。不要为验证构建而覆盖已安装的应用。

## 每次提交

1. 用 `git status -sb` 检查分支，按文件暂存准备提交的改动。运行 `git diff --cached --check` 并阅读暂存差异。
2. 用 Python 3 运行 `tools/check.py`。脚本读取 Git 暂存区，核对桌面版本、图标、公共词表、Python 语法和部分敏感信息模式。未暂存的修改不在检查范围内。提交前仍需人工检查凭据和个人数据。
3. 在相应平台运行下表命令。业务逻辑变更应验证两个桌面客户端。推送后在另一端拉取同一分支，核对 `git rev-parse HEAD` 与 `git rev-parse "@{u}"`，记录测试通过的提交号及未覆盖范围。

| 平台 | 命令 | 验证范围 |
| --- | --- | --- |
| macOS | `bash macOS/build.sh --stage` | 编译、签名校验、口述时长与网络超时、热词与纠正、独立剪贴板 |
| Windows | `.\windows\verify.ps1 -Package` | 离屏运行 test_core、test_message、test_hotwords、test_edit_tracking、test_delivery，生成并核对安装器版本 |
| iPhone | `.venv-mobile/bin/python tools/test_iphone.py` | 快捷指令动作结构、模拟中继与临时词表 |

口述时长回归使用临时设置，检查默认 600 秒、四个档位及无效值回退。Windows 的 `test_delivery` 还用模拟时钟检查到时自动停止和输入目标捕获。

## 需要前台操作的验收

这些项目另行安排。用无敏感内容的文本框和测试短句，避免向聊天对象发送消息。真实云端听写会传输音频并可能计费。

- [ ] 在桌面按第一次口述键。录音期间进入另一个应用的文本框，第二次按键。成稿应只出现一次，且不发送、不回车。
- [ ] 分别在 Mac 的微信草稿框、Safari 网页输入框和 Windows 的微信草稿框、浏览器、记事本检查输入。无法核实时先查看输入框，再决定是否手动粘贴。
- [ ] 第二次按键时不选输入框。等成稿后再定位光标，应能直接用 ⌘V 或 Ctrl+V 粘贴。
- [ ] 第二次按键后切换到其他应用，确认不会把内容写入新目标。密码框也不应收到自动输入。
- [ ] 用临时文本验证剪贴板恢复及复制冲突，录音中按 Esc 验证取消。预期见[行为约定](behavior.md)。

Windows 的 `test_stop_windows.py`、`test_web.py` 和 `test_ui.py` 会操作窗口，不包含在离屏测试内。自动回归也不验证首次授权、真实麦克风、云端识别质量、iPhone 真机或全新电脑安装。
