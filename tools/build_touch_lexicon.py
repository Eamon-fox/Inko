"""Generate a compressed, cacheable public word list. No user data."""
import gzip
import re
import sys
from importlib.metadata import metadata
from pathlib import Path
from pypinyin import lazy_pinyin
from wordfreq import top_n_list

alphabet = str.maketrans("abcdefghijklmnopqrstuvwxyz", "22233344455566677778889999")
credits = metadata("wordfreq").get_payload().split("## License")[1].split("## Citing")[0]
header = """Inko Touch: filtered and converted to digit codes from wordfreq 3.1.1
Robyn Speer, https://github.com/rspeer/wordfreq
Adapted data CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/
Includes OpenSubtitles and the freely available SUBTLEX data by Marc Brysbaert et al.
Pinyin readings via https://github.com/mozillazg/python-pinyin
"""
rows = [header+credits+"\n---"]
seen = set()

def add(word, rank, spelling=None):
    if spelling is None:
        spelling = ''.join(lazy_pinyin(word)) if not word.isascii() else word.lower()
    code = spelling.translate(alphabet)
    if not re.fullmatch('[2-9]{1,28}',code) or (word,spelling) in seen:
        return
    seen.add((word,spelling))
    rows.append(f"{code} {rank} {word} {spelling}")

for word in """帮我 请帮我 能否 能不能 可以 可以吗 你能 你是 你们 我们 你好 测试 测试一下 测一下 看看 看一下 检查 检查一下 实现 一下 继续 继续执行 那就 直接 直接开始 试试 现在 试一下 我觉得 这个 版本 效果 怎么样 你觉得 怎么办 能够 不能 不要 需要 不需要 希望 输入 输入法 中文 英文 中英文 混输 九宫格 打字 键盘 鼠标 触控板 盲打 手机 电脑 屏幕 握姿 切换 配对 部署 更新 修改 开发 功能 同步 代码 项目 仓库 运行 配置 提交 发布 正式版 开发版 优化 修复 提速 预测 模型 算法 延迟 流量 数据 分析 分析一下 结果 识别 猜测 语音 转录 测序 剪接 事件 问题 没有 什么 这样 还是 如果 然后 能用 好的 谢谢 晚安 今天 明天 晚上 世界 你好世界 你好啊 没问题 帮我看看 帮我检查 我想 我想要 是不是 的 了 吗 好 可以了 还有 这个问题 我现在 感觉 用一下
现在是 这是 我在 在用 正在使用 我用 你用 我来 你来 帮忙 能帮我 你可以 你看 我看 感觉到 你能不能 我希望 我要 我也 我不 我有 我们的 你的 我的 怎么 目前 具体 实际 体验 很好 还好 比较 好像 挺好 其实 已经 完成 开始 之前 之后 进行 做到 试试看 再试一次 请问 例如 比如 另外 但是 因为 所以 不用 能否 可能 应该 非常 真的 也可以 等一下 告诉我 让我 请你 这个是 直接用 使用 这里 出来 这种 这些 这样子 那个 更好 麻烦 谢谢你 为什么 有什么 有点 有没有 是什么 没有问题 不错 没事 没关系 不行 看起来 今天晚上 早上好 晚上好 天气 很好 很快 太慢 快一点 有问题 发现 解决 优先 考虑 功能 性能 界面 调整 操作 交互 用户 适应 偏移 命中率 一次 一次性 多次 刚刚 刚才 接下来 下一步 变成 检测 检测一下 验证 测试结果 优化一下 对比 一起 服务 服务器 本地 客户端 应用 软件 语言 文字 消息 回复 自动 发送 按键 点击 删除 确认 回车 输入框 词典 词库 词语 频率 候选 选择 中英 拼音 全拼 九键 英语 鼠标 左键 右键 页面 直接输入 快捷键 快速 开启 关闭 保留 默认为 默认 中文输入法 新版 代码库 文件 目录 终端 网络 连接 安全 回归 安装 依赖 实时 源码 分支 备份 远程 设备 两端 三端 方案 设计 原因 内容 任务 继续做 先做 确定 处理 稍等
滑写 滑动 手势 滑行 连续 轨迹 滑动输入 拼音输入法 原生键盘 用一下 怎么用 当前位置 更精准 字母 字母键盘 鼠标左键 鼠标右键 现在感觉 感觉不好 不好用 非常好用 试试看
Codex Inko Windows Mac MacBook iPhone iPad Apple GitHub Git Python JavaScript TypeScript React Swift HTML CSS JSON API AI UI UX ECS ZeroTier Tailscale SSH ChatGPT OpenAI Claude GPT AI Agent Linux Android Web Safari Chrome iOS macOS Tab Enter Alt Backspace Ctrl Space Prompt README Markdown Docker SQL WebSocket VSCode Node npm RNA DNA RNA-seq trans-splicing trans splicing PDF WiFi bug hello world test code debug
""".split():
    add(word, 0, re.sub('[^a-z]','',word.lower()) if word.isascii() else None)
for lang,limit,pattern in [('zh',90000,'[一-鿿]{1,7}'),('en',30000,'[a-z]{2,20}')]:
    for n,w in enumerate(top_n_list(lang,limit),1):
        if re.fullmatch(pattern,w):
            add(w,n)
for w,py in [('行','hang'),('得','dei'),('得','de'),('了','liao'),('还','huan'),('长','zhang'),('重','chong'),('着','zhao'),('谁','shui'),('你','ni'),('吗','ma')]:
    add(w,100,py)
data=gzip.compress(('\n'.join(rows)).encode(),compresslevel=9,mtime=0)
Path(sys.argv[1]).write_bytes(data)
print(len(rows)-1,len(data))
