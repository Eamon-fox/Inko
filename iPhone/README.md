# iPhone 快捷指令实验项目

此目录保留快捷指令生成逻辑、安装页模板、单设备中继及其测试。它与桌面客户端独立，当前仓库没有部署任何服务器。

- `shortcut.py` 组装语音和加词两条指令。默认地址是不可用的 `example.invalid`。运行检查只验证动作结构，不安装指令。
- `server.py` 与 `mobile_hints.py` 使用 `windows/hotwords.py` 中的排序实现。测试工具将它们复制到同一个临时目录，使用虚构凭据、临时词典和模拟识别。
- `install.html`、`install.js` 和 `voiceink.service` 是部署模板。个人站点配置、签名与发放脚本、私人二维码、令牌和已签名指令均未收录。
- 真实使用要另行配置中继和 HTTPS，指定 `VOICEINK_ENDPOINT`，另行管理语音、加词和安装授权。不要把真实令牌写进源码，也不要转发已含设备凭据的快捷指令。

测试命令见[验证说明](../docs/testing.md)。这套测试不覆盖真机安装、签名和云端转写。

中继可通过环境变量 `VOICEINK_MODEL_ID` 指定兼容百炼 Message 接口的模型。更换后重启中继即可。默认模型与桌面端一致，两端不共享密钥、设置或个人词典。

## 手机文件收发

在已配对的 Inko 页面打开「文件」。电脑投递后，手机可直接点「分享」打开系统分享菜单。下载较慢时可能需要再点一次。系统不支持分享时可点「保存」。从手机点「发给电脑」可多选文件，传输时保持页面打开。文件留在收发箱中，直到手动删除或上传满 24 小时。每件最多 20 MiB，最多 50 件，总容量约 100 MiB。

部署单设备中继时，一并放置 `drop.py`、`drop.js`、`input.html`、`input.js` 和 `phone_relay.py`。HTTPS 代理须允许 `/input/drop/` 的 POST 请求及大于 20 MiB 的请求体。服务进程需要对 `private/drop` 有读写权限。桌面端首次连接后会绑定收发箱，之后桌面可离线。重配对会令旧收发箱失效，请先取走需要的文件。

文件名和正文分别用 AES-GCM 加密，密钥由配对材料派生。中继仍能看到时间、方向和密文大小。过期时立即停止提供下载，进程每分钟和启动时清理过期密文。不要将 private 目录纳入源码或长期备份。

电脑端需要 Python、requests 和 cryptography。Windows 另需 pywin32，自动读取当前用户已配对的正式版。Mac 可通过受信任的私有通道单独配置 `~/.config/inko/drop.json`（仅本人可读，内容取自 Windows 端 `iphone.credentials()`，仅包含文件收发所需信息，重新配对后需更新）。不要在日志中输出配置。

```text
python iPhone/iphone.py text
python iPhone/iphone.py text --json
python iPhone/iphone.py send 文件路径
python iPhone/iphone.py list
python iPhone/iphone.py get 文件ID 新文件路径
python iPhone/iphone.py delete 文件ID
```

`text` 从标准输入读取 UTF-8 原文，最多 256 KiB。`text --json` 接受一个 JSON 字符串，适合 PowerShell 管道。正文及预览均加密。手机打开「文件 → 收到」，点「复制全文」即可复制原文，保留换行和空格。系统拒绝时可长按选中的全文复制。已有的 UTF-8 文本附件（TXT、Markdown、CSV、日志、JSON）也能直接复制。

运行 `python iPhone/test_drop.py` 和 `python iPhone/test_phone_relay.py` 验证收发箱及原有键盘中继。
