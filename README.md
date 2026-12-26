# Inko · 语音输入

Inko 是一个桌面听写工具。按一次口述键开始说话，期间可以切换窗口。再按一次时，Inko 才确定输入位置。如果没有合适的输入框，正常成稿会留在剪贴板，稍后可以手动粘贴。

本项目原名声笺（VoiceInk）。**更名前的基线为 [v0.5.2](https://github.com/Eamon-fox/Inko/tree/v0.5.2)**，供个人开发和跨平台回归使用。仓库仅同步源码、文档和测试。拉取代码不会升级已安装的应用，也不会带入另一台电脑的密钥、词典或历史。

## 从哪里开始

| 目标 | 入口 |
| --- | --- |
| 在本机构建，保留当前应用 | [环境与构建](docs/installation.md) |
| 核对按键、输入位置和复制规则 | [桌面端行为约定](docs/behavior.md) |
| 运行回归或安排手动验收 | [测试清单](docs/testing.md) |
| 查看版本范围 | [变更记录](CHANGELOG.md) |
| 请 AI 修改项目 | [协作约定](AGENTS.md) |

[macOS](macOS/README.md) 使用 Swift，[Windows](windows/README.md) 使用 Python 和 PySide6。[iPhone](iPhone/README.md) 是独立的快捷指令实验。两套桌面客户端各自实现系统交互，行为表与测试用于核对差异。[shared](shared/) 存放品牌资源和公共词表示例，`dictionary.json` 仅供示例。桌面端新词典使用 [lab.txt](shared/lab.txt) 中的少量科研拼写。

## 换电脑继续开发

在仓库根目录检查分支和未提交的修改。工作区干净、当前位于 main 时，执行以下命令。

```sh
git status -sb
git pull --ff-only
git rev-parse HEAD
```

在一台电脑提交并推送后，另一台电脑再拉取同一分支。开发分支首次推送用 `git push -u origin HEAD`，另一端执行 `git fetch origin` 后切换到该分支。两端核对提交号并各自测试。遇到分叉或未提交工作先保留现场，避免强制覆盖。没有后台自动同步。

给 AI 的任务可以这样写。

> 先读 AGENTS.md。改动听写时同时检查 macOS 和 Windows，补回归测试。两端从 GitHub 同步到同一提交并验证，只构建，不替换我正在用的应用。告诉我测试结果和仍需手测的部分。

## 分享前

当前 macOS 采用本地临时签名，Windows 安装器依赖本机 Miniconda。实验室分发、首次授权引导和两端默认快捷键调整留给后续版本。请勿直接转发本机环境、语音记录或带凭据的快捷指令。
