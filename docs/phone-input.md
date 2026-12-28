# Inko 手机输入（个人开发版）

从 Windows 的「手机输入」托盘项打开二维码。用 iPhone 相机扫码，在 Safari 中打开并等待「已连接」。要独立使用主屏幕 Web App，可先把不含配对信息的 /voiceink/input/ 页面添加到主屏幕，再用相机复制二维码链接，回到主屏幕应用粘贴配对。Safari 和主屏幕应用可能分开保存数据。切换时在电脑解除旧配对并使用新码。

在电脑点选可编辑框。在手机撰写后点「输入」，用鼠标自行提交。只发一次，不模拟回车。确认后清空，6 秒内可撤销清空。看到「请核对电脑」先检查原窗口，避免重复输入。草稿留在当前浏览器本地存储，清除网站数据会丢失草稿和配对。Inko 不写历史。Windows 剪贴板历史或其他剪贴板工具可能保留粘贴过的文字。

## 运行

- 个人配置由部署时在本机生成。用 windows/phone.py 的 store(PROFILE, config) 写入当前用户 DPAPI 加密文件。config 包含带尾斜线的 HTTPS url、和服务端 private/input_token 一致的随机 token、独立的 32 字节随机十六进制 key、初始为 false 的 paired。密钥和地址不随源码分发。
- Windows 安装 windows/requirements.txt 中依赖后，从 windows 运行 pythonw.exe -E -B -X utf8 app.py --phone-dev。附加 --tray 可收至托盘。与正式版共存时不注册快捷键。全功能源码版用 --phone，先退出独立的手机输入进程和正式版。开发版登录启动快捷方式可从 shell:startup 删除。
- ECS 在原有 aiohttp 服务旁放置 phone_relay.py、input.html 和 input.js。private/input_token 使用独立随机 32 字节十六进制凭据，仅服务用户可读。重启后启用 /input/，沿用现有 HTTPS 代理路径，代理超时应大于 8 秒。不配置凭据则保持原功能。
- 中继使用 HTTPS 长轮询，一个桌面监听器，只交付给在线监听器。二维码片段含一次性密钥，首次配对后改用手机生成的随机密钥。AES-GCM 分离请求和应答，绑定每次轮询的随机挑战，每次长轮询等待最多 5 秒，电脑用本地单调时钟检查 6 秒有效期，手机和电脑无需对时。接收端不信任网页提交的目标窗口或快捷键。网页代码和浏览器本地存储的安全依赖 HTTPS 站点及同源脚本可信。解除配对会轮换密钥。
- 原样写入受目标控件支持能力限制。当前框原文加新文超过 4096 字符时拒绝写入。无焦点、密码框、无法安全回读时保留手机原文。标准 EDIT 直接替换选区，其他控件走一次 Ctrl+V，恢复剪贴板时保留期间用户的新复制。

## 测试

Windows 运行 windows/verify.ps1，另用安装了 aiohttp 的 Python 运行 iPhone/test_phone_relay.py。原快捷指令离线测试 tools/test_iphone.py 需 Python 3.11 或以上。真实二维码仅在本机显示，不提交或转发。真机检查中文候选、锁屏恢复、连续输入、断线和撤销清空。
