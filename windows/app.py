import sys, os, time, threading, traceback, math, wave, queue, difflib, datetime
from pathlib import Path
from engine import Whisper, LocalWriter, tidy, checked, voiced, ROOT, np
from message_asr import MODEL, CloudStream, normalized_model, suspicious, valid_key
from window_hints import WindowHints, recent_model, Snapshot, boost_word
from edit_tracking import EditWatcher, read_field, field_value
from hotwords import MAX_TERMS
import re
from storage import Store
from style import *
import native
import win32api, win32event, win32con, win32gui
import sounddevice as sd

HOME = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkLab"
WINDOW_TITLE = "Inko · 语音输入"
SHOW_MAIN = win32con.WM_APP + 114
MODES = ["本机识别 + Qwen 润色", "本机识别 + 基础整理", "千问 Message · 推荐"]
RECORDING_LIMITS = (300, 600, 900, 1800)
KEY_URL = "https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key"


def microphone_error(exc):
    """Keep the actual host code. PortAudio -9999 alone does not explain the failure."""
    code = exc.args[1] if len(exc.args) > 1 else "音频错误"
    detail = str(code)
    host = exc.args[2] if len(exc.args) > 2 else None
    if isinstance(host, tuple) and len(host) >= 2:
        index, number = host[:2]
        try:
            api = sd.query_hostapis(index)["name"] if index >= 0 else "Windows"
        except Exception:
            api = "Windows"
        detail += f" · {api} {number}"
        if api == "MME" and number == 11:
            return f"麦克风启动失败（{detail}），Windows 拒绝了录音参数。请重新启动 Inko 并检查输入设备。"
    return f"麦克风启动失败（{detail}），请检查输入设备和应用访问权限。"


def recording_limit(store):
    saved = store.get("recording_limit_seconds")
    return next((seconds for seconds in RECORDING_LIMITS if str(seconds) == saved), 600)


def spawn(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def duration(secs):
    return "%02d:%02d" % (int(secs) // 60, int(secs) % 60)


def field_text(target):
    try:
        if native.classic(target):
            element = native.automation.ElementFromHandle(target[1])
            return field_value(element, target)
        value = read_field(native.automation, target)
        if value is None and native.focus() == target:
            # Chromium returns a null text range for an empty editable field.
            el = native.automation.GetFocusedElement()
            if (tuple(el.GetRuntimeId() or ()) == target[3] and not el.CurrentIsPassword
                    and el.CurrentProcessId == target[2] and el.GetCurrentPropertyValue(30043)):
                value = el.GetCurrentPropertyValue(30045)
                return value if isinstance(value, str) and len(value) <= 4096 else None
        return value
    except Exception:
        return None


def confirmed(target, before, text):
    after = field_text(target)
    if after is None or before is None:
        return False

    def normalized(s):
        return s.replace("\r\n", "\n").replace("\r", "\n")

    a, b, t = map(normalized, (before, after, text))
    rest = len(b) - len(t)
    if not t or a == b or not 0 <= rest <= len(a):
        return False
    # A valid splice leaves the same prefix and suffix outside the insertion.
    # Count both independently for repeated text and selection replacements.
    left = right = 0
    while left < rest and a[left] == b[left]:
        left += 1
    while right < rest and a[-1-right] == b[-1-right]:
        right += 1
    return left + right >= rest and b.find(t, rest - right, left + len(t)) >= 0


def verified_paste(target, before, text):
    if confirmed(target, before, text):
        return target
    # A Chromium contenteditable can replace its initially empty Document
    # with a Custom editor. Only accept this after the one paste, on exact
    # value and same native focus. Never use this to redirect input.
    if before == "":
        now = native.focus()
        if now and now != target and now[:3] == target[:3] and field_text(now) == text:
            return now
    return None


def clipboard_revision():
    return native.user.GetClipboardSequenceNumber()


def snapshot_clipboard():
    # Only needed for automatic Ctrl+V. Do not retain window or clipboard data on disk.
    try:
        source = QApplication.clipboard().mimeData()
        saved = QMimeData()
        remaining = 32 * 1024 * 1024
        if source is not None:
            for fmt in source.formats():
                data = source.data(fmt)
                remaining -= data.size()
                if remaining < 0 or data.isNull():
                    return None
                saved.setData(fmt, data)
        return saved
    except Exception:
        return None


def copy_result(text):
    try:
        board = QApplication.clipboard()
        board.setText(text)
        revision = clipboard_revision()
        if board.ownsClipboard() or board.text().replace("\r\n", "\n") == text.replace("\r\n", "\n"):
            return revision
    except Exception:
        pass
    return None


def restore_clipboard(saved, revision):
    if clipboard_revision() != revision:
        return
    try:
        board = QApplication.clipboard()
        if saved.formats():
            board.setMimeData(saved)
        else:
            board.clear()
    except Exception:
        # A clipboard owner may have changed or exited during verification.
        return


class Events(QAbstractNativeEventFilter):
    def __init__(self, win):
        super().__init__()
        self.win = win

    def nativeEventFilter(self, kind, msg):
        m = native.wt.MSG.from_address(int(msg))
        if m.message == SHOW_MAIN and m.hWnd == int(self.win.winId()):
            QTimer.singleShot(0, self.win.reveal)
            return True, 0
        if m.message == 0x312 and m.wParam in (91, 92):
            QTimer.singleShot(0, self.win.handle_hotkey if m.wParam == 91 else self.win.cancel)
            return True, 0
        return False, 0


class Session:
    def __init__(self, window, kind, target=None):
        self.kind = kind
        self.target = target
        self.changed = False
        self.delivering = False
        self.mode = window.mode
        self.model_id = window.model_id
        self.limit_seconds = recording_limit(window.store)
        self.words = []
        self.key = window.store.get("key") if self.mode == 2 else ""
        self.polish = window.store.get("polish", "1") == "1"
        self.use_words = window.store.get("use_words", "1") == "1"
        self.context = window.store.get("window_hints", "1") == "1"
        self.hints = Snapshot({})
        if self.mode != 2:
            self.words = window.store.words()[:200]
        elif self.use_words:
            local = window.pad.toPlainText()[-1200:] if kind == "pad" and self.context else ""
            self.hints = window.hints.prepare(None, self.context, local)
            self.words = [(term, "") for term in self.hints()]
        self.chunks = []
        self.audio_lock = threading.Lock()
        self.level = 0.0
        self.stream = None
        self.cloud = None
        self.started = time.perf_counter()
        self.stop = 0
        self.raw = ""
        self.asr = 0
        self.skip = threading.Event()
        self.aborted = threading.Event()
        self.note = ""
        self.source = ["本机 AI", "本机基础", "千问 3.1" if self.model_id == MODEL else "千问 Message"][self.mode]
        self.overflow = False
        self.opening = False

    def audio(self, data, frames, tm, status):
        if self.aborted.is_set() or self.stop:
            return
        if status.input_overflow:
            self.overflow = True
        pcm = bytes(data)
        with self.audio_lock:
            self.chunks.append(pcm)
            if self.cloud and not self.cloud.done.is_set():
                self.cloud.audio.put(pcm)
        self.level = float(np.abs(np.frombuffer(pcm, np.int16).astype(np.float32)).mean()) / 6500

    def close(self):
        if self.stream is not None:
            try:
                self.stream.abort()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def cancel(self):
        self.aborted.set()
        self.skip.set()
        if self.cloud:
            self.cloud.cancel()
        self.close()


class Main(QWidget):
    worker_result = Signal(object, object, object)
    correction = Signal(int, str)

    def __init__(self, folder=HOME, test=False):
        super().__init__()
        self.test = test
        self.setObjectName("root")
        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(QIcon(logo()))
        self.resize(980, 650)
        self.setMinimumSize(880, 595)
        self.store = Store(folder)
        self.model_id = normalized_model(self.store.get("message_model_id")) or MODEL
        self.hints = WindowHints(recent_model(self.store))
        self.watcher = EditWatcher(self.correction.emit)
        self.correction.connect(self.on_correction)
        self.pending_words = []
        self.suggestion = WordSuggestion(self.accept_word, self.dismiss_word)
        self.writer = LocalWriter()
        self.recog = Whisper()
        self.backup = Whisper(cpu_only=True)
        self.mode = int(self.store.get("mode", "2" if self.store.get("key") else "0"))
        if self.mode == 2 and not self.store.get("key"):
            self.mode = 0
        self.hot = self.store.get("hot", "F8")
        self.session = None
        self.lastpress = 0
        self.previous = False
        self.armed = False
        self.ready = False
        self.llm_ready = False
        self.loading = False
        self.backend_msg = "准备本机模型"
        self.worker_result.connect(self.receive)
        self.bar = FloatBar()
        self.fade = QTimer(self)
        self.fade.setSingleShot(True)
        self.fade.timeout.connect(self.bar.hide)
        self.events = Events(self)
        QApplication.instance().installNativeEventFilter(self.events)
        self.monitor = QTimer(self)
        self.monitor.setInterval(25)
        self.monitor.timeout.connect(self.tick)
        self.running = False
        self.shutting = False
        self.setup_done = self.store.get("setup_done", "1" if self.store.get("hot") else "0") == "1"
        self.key_status = ""
        self.last_check = ""
        self.mic_error = ""
        self.setup()
        self.setup_tray()
        self.armed = native.register(self.hot)
        if not self.armed:
            for key in ["F9", "F7", "F10"]:
                if native.register(key):
                    self.key_status = self.hot + " 被占用，已临时改用 " + key + "。请在设置中保存。"
                    self.hot = key
                    self.armed = True
                    break
        self.combo.setCurrentText(self.hot)
        self.monitor.start()
        self.refresh()
        self.switch(0 if self.setup_done and self.armed and not self.key_status else 4)
        QTimer.singleShot(120, self.prepare)

    def setup(self):
        root = box(self, False, gap=0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(190)
        root.addWidget(side)
        left = box(side, True, (15, 29, 15, 19), 7)
        mark = QLabel()
        pic = logo(108)
        pic.setDevicePixelRatio(3)
        mark.setPixmap(pic)
        left.addLayout(row(7, mark, label("Inko", 21, INK, 700), None, gap=10))
        left.addSpacing(31)
        self.nav = []
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        for i, (title, sym) in enumerate(
            [
                ("口述", "home"),
                ("历史记录", "history"),
                ("个人词典", "book"),
                ("设置", "settings"),
                ("使用诊断", "check"),
            ]
        ):
            b = btn(" " + title, lambda i=i: self.switch(i), "nav", sym)
            b.setIconSize(QSize(19, 19))
            b.setFixedHeight(43)
            b.setCheckable(True)
            self.nav.append(b)
            left.addWidget(b)
        left.addStretch()
        self.backend = label("", 12, GRAY, 500, True)
        left.addLayout(row(6, self.backend, None))
        left.addSpacing(3)
        left.addWidget(btn(" 退出 Inko", self.quit, "nav", "quit"))
        self.page_home()
        self.page_records()
        self.page_words()
        self.page_config()
        self.page_diagnostics()

    def page(self, title, tag=""):
        pg = QWidget()
        self.stack.addWidget(pg)
        lay = box(pg, True, (35, 28, 30, 24), 16)
        head = row(label(title, 25, INK, 700), None)
        if tag:
            head.addWidget(label(tag, 12, GRAY))
        lay.addLayout(head)
        return lay, head

    def page_home(self):
        lay, head = self.page("口述")
        self.cloud_link = btn("启用千问 Message", self.to_cloud, "link")
        head.addWidget(self.cloud_link)
        self.badge = label("本机模式", 12, "#277461", 600)
        self.badge.setStyleSheet(
            "background:#e8f3ec;color:#267056;padding:5px 12px;border-radius:13px;font-size:12px;"
        )
        head.addWidget(self.badge)
        hero = WaveCard()
        hero.setFixedHeight(178)
        hero_l = box(hero, True, (24, 19, 20, 18), 7)
        self.big = label("", 23, INK, 700)
        hero_l.addWidget(self.big)
        self.sub = label("", 13, "#766359")
        hero_l.addWidget(self.sub)
        hero_l.addStretch()
        self.record = btn("开始口述", self.on_button, "primary", "mic")
        self.demo = btn("试跑 15 秒样本", self.sample, "", "play")
        hero_l.addLayout(row(self.record, self.demo, None))
        lay.addWidget(hero)
        bar = row(
            label("试写区", 16, INK, 600),
            None,
            btn("清空", lambda: self.pad.clear(), "link"),
            btn("复制", lambda: self.copy(self.pad.toPlainText()), "link", "copy"),
        )
        lay.addLayout(bar)
        self.pad = QPlainTextEdit()
        self.pad.setMinimumHeight(85)
        self.pad.setStyleSheet("QPlainTextEdit{font-size:16px;padding:12px 14px;border-radius:13px;}")
        lay.addWidget(self.pad, 1)
        self.feedback = label(
            "在任意应用里按快捷键即可口述。关闭窗口后，Inko 会留在托盘。",
            12,
            GRAY,
            400,
            True,
        )
        lay.addWidget(self.feedback)
        lay.addLayout(
            row(
                label("最近一次", 16, INK, 600),
                None,
                btn("全部历史   ›", lambda: self.switch(1), "link"),
            )
        )
        self.recent = card()
        self.recent.setMinimumHeight(74)
        self.latest = box(self.recent, True, (16, 11, 14, 11), 5)
        lay.addWidget(self.recent)

    def page_records(self):
        lay, head = self.page("历史记录", "仅保存在这台电脑上")
        self.search = line("搜索转写原文或最终稿")
        self.search.textChanged.connect(self.records)
        lay.addWidget(self.search)
        scroll, self.listing = scroller()
        lay.addWidget(scroll, 1)

    def page_words(self):
        lay, head = self.page("个人词典")
        self.word_count = label("", 13, GRAY, 500)
        head.addWidget(self.word_count)
        head.addWidget(btn("添加词条", self.add_dialog, "primary", "add"))
        lay.addWidget(
            label(
                "词条只用于提示识别模型。识别完成后，Inko 不会按词典替换文字。",
                13,
                GRAY,
                400,
                True,
            )
        )
        self.wordsearch = line("查找词条")
        self.wordsearch.textChanged.connect(self.words)
        lay.addWidget(self.wordsearch)
        scroll, self.wordlist = scroller()
        lay.addWidget(scroll, 1)

    def page_diagnostics(self):
        lay, head = self.page("使用诊断" if self.setup_done else "开始使用 Inko")
        head.addWidget(btn("重新检查", self.recheck, "link"))
        scroll, inner = scroller()
        lay.addWidget(scroll, 1)
        self.check_labels = {}
        for title, button, action in [
            ("麦克风", "麦克风权限", lambda: QDesktopServices.openUrl(QUrl("ms-settings:privacy-microphone"))),
            ("识别方式", "识别设置", lambda: self.switch(3)),
            ("全局口述键", "测试按键", self.test_key),
            ("试说一句", "去试写", lambda: self.switch(0)),
        ]:
            panel = card()
            line_layout = box(panel, False, 15)
            detail = box(None, True, gap=4)
            detail.addWidget(label(title, 15, INK, 600))
            info = label("", 13, GRAY, 400, True)
            self.check_labels[title] = info
            detail.addWidget(info)
            line_layout.addLayout(detail, 1)
            line_layout.addWidget(btn(button, action, "link"))
            inner.addWidget(panel)
        self.test_timer = QTimer(self)
        self.test_timer.setSingleShot(True)
        self.test_timer.timeout.connect(self.test_timeout)
        self.guide_finish = btn("完成并开始使用", self.finish_setup, "primary")
        lay.addLayout(row(btn("更换快捷键或设备", lambda: self.switch(3), "link"), None, self.guide_finish))

    def recheck(self):
        if self.session:
            return
        self.devices()
        if not self.armed:
            self.armed = native.register(self.hot)
        if self.mode != 2 and not self.recog.model and not self.loading:
            self.prepare()
        self.refresh()
        self.update_diagnostics()

    def update_diagnostics(self):
        mic = "检测到录音设备，试写可验证收音。"
        if self.device.count() <= 1:
            mic = "未列出麦克风。请连接设备，允许桌面应用访问麦克风后重新检查。"
        if self.mic_error:
            mic = self.mic_error
        self.check_labels["麦克风"].setText(mic)
        if self.mode == 2:
            engine = "已保存密钥，可在识别设置中测试连接。" if self.store.get("key") else "缺少阿里云百炼密钥，请打开识别设置。"
        else:
            engine = self.backend_msg + "。本机识别需要 Whisper small，也可在设置中选择千问 Message。"
        self.check_labels["识别方式"].setText(engine)
        if not self.armed:
            key = "全局键注册失败，请关闭冲突软件或更换快捷键。"
        elif self.test_timer.isActive():
            key = "请在 10 秒内按一下 " + self.hot + "。只检测按键，不录音。"
        else:
            key = self.key_status or (self.hot + " · 点测试按键，确认能收到快捷键。")
        self.check_labels["全局口述键"].setText(key)
        self.check_labels["试说一句"].setText(self.last_check or
            "在口述页点「开始口述」并说一句话。云端模式会上传语音并按量计费。")
        self.guide_finish.setText("完成并开始使用" if self.setup_ready() else "稍后设置")

    def setup_ready(self):
        engine_ready = self.store.get("key") if self.mode == 2 else self.recog.model
        return (self.armed and not self.mic_error and self.device.count() > 1
                and bool(engine_ready) and not self.test_timer.isActive()
                and not self.key_status.startswith("未收到"))

    def finish_setup(self):
        if self.setup_ready():
            self.setup_done = True
            self.store.set("setup_done", "1")
        self.switch(0)

    def test_key(self):
        if self.session or not self.armed:
            return
        self.key_status = ""
        self.test_timer.start(10000)
        self.update_diagnostics()

    def test_timeout(self):
        self.key_status = "未收到 " + self.hot + "。请检查功能键模式或更换快捷键。"
        self.update_diagnostics()

    def handle_hotkey(self):
        if not self.session and (self.test_timer.isActive() or
                                 self.stack.currentIndex() == 4 and self.isActiveWindow()):
            self.test_timer.stop()
            self.key_status = "已收到 " + self.hot + "。如果其他应用也有响应，请更换快捷键。"
            self.update_diagnostics()
            return
        self.toggle()

    def page_config(self):
        lay, head = self.page("设置")
        head.addWidget(btn("保存设置", self.save, "primary"))
        scroll, inner = scroller()
        lay.addWidget(scroll)
        panel = card()
        cfg = box(panel, True, 20, 13)
        inner.addWidget(panel)
        self.combo = QComboBox()
        self.combo.addItems(list(native.KEYS))
        self.combo.setMinimumWidth(170)
        cfg.addLayout(row(label("全局口述键", 15, INK, 600), None, self.combo))
        cfg.addWidget(
            label(
                "按一下开始，再按结束。整理中再按一次可取原文，Esc 取消。与 Typeless 并用时请避开右 Alt。",
                13,
                GRAY,
                400,
                True,
            )
        )
        self.limit_combo = QComboBox()
        self.limit_combo.setMinimumWidth(170)
        for seconds in RECORDING_LIMITS:
            self.limit_combo.addItem(f"{seconds // 60} 分钟", seconds)
        self.limit_combo.setCurrentIndex(self.limit_combo.findData(recording_limit(self.store)))
        cfg.addLayout(row(label("单次口述时长上限", 15, INK, 600), None, self.limit_combo))
        self.models = QComboBox()
        self.models.addItems(MODES)
        self.models.setCurrentIndex(self.mode)
        cfg.addLayout(row(label("识别与润色", 15, INK, 600), None, self.models))
        self.modelinfo = label("", 13, GRAY, 400, True)
        cfg.addWidget(self.modelinfo)
        self.secret = line("填写阿里云百炼 API Key，留空沿用已保存的密钥")
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setClearButtonEnabled(False)
        self.key_link = btn("去阿里云获取 API Key ↗", lambda: QDesktopServices.openUrl(QUrl(KEY_URL)), "link")
        self.key_link.setToolTip("打开阿里云百炼北京地域的 API Key 管理页")
        self.key_paste = btn("粘贴", self.paste_key, "link")
        cfg.addLayout(row(self.secret, self.key_paste, self.key_link))
        self.model_row = QWidget()
        model_layout = box(self.model_row, False)
        model_layout.addWidget(label("模型 ID", 15, INK, 600))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.lineEdit().setStyleSheet("border: none; padding: 0;")
        self.model_combo.setInsertPolicy(QComboBox.NoInsert)
        self.model_combo.setCompleter(None)
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setAccessibleName("模型 ID")
        self.show_model_id()
        model_layout.addWidget(self.model_combo, 1)
        cfg.addWidget(self.model_row)
        self.probe = None
        self.probe_timer = QTimer(self)
        self.probe_timer.timeout.connect(self.poll_probe)
        self.connection_row = QWidget()
        connection_layout = box(self.connection_row, False)
        self.connection_btn = btn("测试连接", self.test_connection)
        self.connection_info = label("", 13, GRAY, 400, True)
        connection_layout.addWidget(self.connection_btn)
        connection_layout.addWidget(self.connection_info, 1)
        cfg.addWidget(self.connection_row)
        self.polish_toggle = QCheckBox("千问原生润色（去掉语气词、重复和口误）")
        self.words_toggle = QCheckBox("动态热词 · 按近期使用和手动纠正选词，每次最多 30 条")
        self.context_toggle = QCheckBox("参考最近写入的窗口，仅发送匹配的词典词条")
        self.learn_toggle = QCheckBox("口述后检查输入框纠正 · 仅在本机处理，新词需确认")
        self.learn_toggle.setToolTip("成功写入后检查 15 秒，发现词条修改后续期。已有词提高优先级 7 天。")
        self.words_toggle.toggled.connect(self.context_toggle.setEnabled)
        for toggle, k in [
            (self.polish_toggle, "polish"),
            (self.words_toggle, "use_words"),
            (self.context_toggle, "window_hints"),
            (self.learn_toggle, "learn_edits"),
        ]:
            toggle.setChecked(self.store.get(k, "1") == "1")
            cfg.addWidget(toggle)
        self.secret.textChanged.connect(self.reset_probe)
        self.model_combo.currentTextChanged.connect(self.reset_probe)
        self.polish_toggle.toggled.connect(self.reset_probe)
        self.models.currentIndexChanged.connect(self.describe)
        self.describe()
        self.device = QComboBox()
        self.device.setMinimumWidth(260)
        self.device.setMaximumWidth(385)
        self.devices()
        cfg.addLayout(
            row(
                label("麦克风", 15, INK, 600),
                None,
                self.device,
                btn("刷新", self.devices, "link"),
            )
        )
        self.statuscfg = label("", 13, RED, 500, True)
        cfg.addWidget(self.statuscfg)
        privacy = card()
        privacy_l = box(privacy, True, 20, 9)
        inner.addWidget(privacy)
        privacy_l.addLayout(
            row(
                label("本机数据", 15, INK, 600),
                None,
                btn("清除云端密钥", self.forget, "link"),
            )
        )
        privacy_l.addWidget(
            label(
                "不保留录音。历史正文和密钥使用 Windows 当前账户加密，词典保存在本机。无光标时自动复制，不按回车。",
                13,
                GRAY,
                400,
                True,
            )
        )

    def devices(self):
        self.device.clear()
        self.device.addItem("系统默认麦克风", None)
        try:
            for i, d in enumerate(sd.query_devices()):
                if (
                    d["max_input_channels"]
                    and "MME" == sd.query_hostapis(d["hostapi"])["name"]
                    and "Mapper" not in d["name"]
                    and "映射器" not in d["name"]
                ):
                    self.device.addItem(d["name"], i)
        except Exception:
            pass
        self.device.setCurrentIndex(max(0, self.device.findText(self.store.get("device"))))

    def to_cloud(self):
        self.switch(3)
        self.models.setCurrentIndex(2)
        self.secret.setFocus()

    def show_model_id(self):
        self.model_combo.clear()
        self.model_combo.addItem(MODEL)
        if self.model_id != MODEL:
            self.model_combo.addItem(self.model_id)
        self.model_combo.setCurrentIndex(self.model_combo.count() - 1)

    def reset_probe(self):
        self.probe_timer.stop()
        if self.probe:
            self.probe.cancel()
            self.probe = None
        self.connection_btn.setText("测试连接")
        self.connection_info.setText("只测试识别连接，不录音。")
        self.connection_info.setStyleSheet(f"color: {GRAY};")

    def show_connection(self, message, ok=False):
        self.reset_probe()
        self.connection_info.setStyleSheet("color: #277461;" if ok else f"color: {RED};")
        self.connection_info.setText(message)

    def paste_key(self):
        value = QApplication.clipboard().text().strip()
        if not valid_key(value):
            self.show_connection("请先复制完整的阿里云百炼 API Key（以 sk- 开头）。")
            return
        self.reset_probe()
        self.secret.setText(value)

    def test_connection(self):
        if self.probe:
            self.reset_probe()
            return
        if self.session:
            self.show_connection("请先结束口述。")
            return
        model = normalized_model(self.model_combo.currentText())
        if not model:
            self.show_connection("请先填写有效的模型 ID")
            return
        draft = self.secret.text()
        key = draft.strip() if draft else self.store.get("key")
        if not key or not valid_key(key):
            self.show_connection("请先填写有效的阿里云百炼 API Key")
            return
        self.reset_probe()
        self.probe = CloudStream(key, polish=self.polish_toggle.isChecked(), model=model, probe_only=True)
        self.probe_deadline = time.monotonic() + 8
        self.connection_btn.setText("取消测试")
        self.connection_info.setText("正在连接阿里云百炼…")
        self.probe_timer.start(100)

    def poll_probe(self):
        client = self.probe
        if not client:
            return
        if client.done.is_set():
            self.probe = None
            if client.ok:
                changed = self.secret.text() or self.model_combo.currentText().strip() != self.model_id or self.mode != 2
                self.show_connection("连接成功。请保存设置。" if changed else "连接成功，当前模型已接受请求。", True)
            else:
                self.show_connection(client.error)
        elif time.monotonic() >= self.probe_deadline:
            self.show_connection("连接超时，请检查网络后重试")

    def describe(self):
        self.reset_probe()
        idx = self.models.currentIndex()
        self.modelinfo.setText(
            [
                "Whisper small + 本机 Qwen3 8B。首次加载较慢，预热后更快，空闲 20 分钟释放润色模型。仅使用本机回环地址。",
                "Whisper small + 词典与标点规则。适合需要节省显存时使用，不做语义改写。",
                "阿里云百炼 · 北京地域 · 按量计费。录音时实时发送语音，失败回退本机 CPU。原生润色与识别同时完成，等待时再按口述键会切至本机取原文。可直接输入兼容 Message 语音识别接口的模型 ID。",
            ][idx]
        )
        self.secret.setVisible(idx == 2)
        self.key_link.setVisible(idx == 2)
        self.key_paste.setVisible(idx == 2)
        self.connection_row.setVisible(idx == 2)
        self.model_row.setVisible(idx == 2)
        self.polish_toggle.setVisible(idx == 2)
        self.words_toggle.setVisible(idx == 2)
        self.context_toggle.setVisible(idx == 2)
        self.context_toggle.setEnabled(self.words_toggle.isChecked())
        self.secret.setPlaceholderText(
            "已保存密钥，留空沿用。输入新密钥可替换。"
            if self.store.get("key")
            else "填写阿里云百炼 API Key（sk-…）"
        )

    def save(self):
        if self.session:
            self.statuscfg.setText("请先结束口述。")
            return
        mode = self.models.currentIndex()
        model_id = normalized_model(self.model_combo.currentText())
        if mode == 2 and not model_id:
            self.statuscfg.setText("请填写模型 ID，不能填密钥、网址或空格。")
            self.model_combo.setFocus()
            self.notice(self.statuscfg.text())
            return
        key = self.secret.text().strip()
        hot = self.combo.currentText()
        if mode == 2 and not (key or self.store.get("key")):
            self.statuscfg.setText("请先填写阿里云百炼密钥。")
            self.secret.setFocus()
            self.notice(self.statuscfg.text())
            return
        if mode == 2 and self.secret.text() and not valid_key(key):
            self.statuscfg.setText("请检查密钥格式，以 sk- 开头。")
            self.secret.setFocus()
            self.notice(self.statuscfg.text())
            return
        if hot != self.hot or not self.armed:
            native.unregister()
            if not native.register(hot):
                self.armed = native.register(self.hot)
                self.statuscfg.setText("这个键已被占用，请换一个。")
                return
            self.armed = True
            self.hot = hot
        if mode == 2 and key:
            self.store.set("key", key)
        if mode == 2:
            self.store.set("message_model_id", model_id)
            self.model_id = model_id
            self.show_model_id()
        self.secret.clear()
        for toggle, k in [
            (self.polish_toggle, "polish"),
            (self.words_toggle, "use_words"),
            (self.context_toggle, "window_hints"),
            (self.learn_toggle, "learn_edits"),
        ]:
            self.store.set(k, "1" if toggle.isChecked() else "0")
        if not self.context_toggle.isChecked() or not self.words_toggle.isChecked():
            self.hints.last_context = None
            self.hints.recent.clear()
        if not self.learn_toggle.isChecked():
            self.watcher.cancel()
            self.suggestion.hide()
            self.pending_words.clear()
        self.key_status = ""
        self.last_check = ""
        self.mode = mode
        self.store.set("device", self.device.currentText())
        self.store.set("hot", self.hot)
        self.store.set("recording_limit_seconds", str(self.limit_combo.currentData()))
        self.store.set("mode", str(mode))
        if mode != 0 and not self.loading:
            self.writer.close()
            self.writer = LocalWriter()
            self.llm_ready = False
        self.statuscfg.setText("已保存。当前口述键为 " + self.hot)
        self.describe()
        self.notice("设置已保存 · " + self.hot + " 口述")
        self.prepare()
        self.refresh()

    def forget(self):
        if self.session or self.mode == 2:
            self.statuscfg.setText("请先切换到本机模式并保存。")
            return
        self.store.set("key", "")
        self.secret.clear()
        self.describe()
        self.statuscfg.setText("已清除本机保存的密钥。")

    def setup_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Inko · 双击打开")
        self.menu = QMenu()
        self.menu.addAction("打开 Inko", self.reveal)
        self.menu.addAction("使用诊断", lambda: self.reveal(4))
        self.menu.addAction("历史记录", lambda: self.reveal(1))
        self.menu.addSeparator()
        self.menu.addAction("退出 Inko", self.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda why: self.reveal()
            if why in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
            else None
        )
        if not self.test:
            self.tray.show()

    def switch(self, i):
        if i != 3:
            self.reset_probe()
        if i == 4:
            if self.session:
                self.feedback.setText("请先结束口述再进行诊断。")
                return
            self.update_diagnostics()
        else:
            self.test_timer.stop()
        self.stack.setCurrentIndex(i)
        for j, b in enumerate(self.nav):
            b.setChecked(j == i)
        if i == 1:
            self.records()
        if i == 2:
            self.words()

    def reveal(self, i=0):
        self.showNormal()
        self.activateWindow()
        self.raise_()
        self.switch(i)

    def copy(self, text):
        if not text:
            return
        QApplication.clipboard().setText(text)
        self.notice("已复制到剪贴板")

    def latest_record(self):
        clear(self.latest)
        data = self.store.history(limit=1)
        if not data:
            self.latest.addLayout(
                row(
                    label("还没有口述记录", 14, "#787774"),
                    None,
                    label("录音不会保存", 12, "#979592"),
                )
            )
            return
        i, stamp, raw, text, secs, a, b, total, engine, note = data[0]
        snippet = QFontMetrics(self.font()).elidedText(
            text.replace("\n", " "), Qt.ElideRight, max(380, self.width() - 422)
        )
        self.latest.addLayout(
            row(
                label(snippet, 14, INK, 500),
                None,
                btn("", lambda: self.copy(text), "link", "copy"),
            )
        )
        self.latest.addWidget(
            label(
                f"{stamp[5:16]}    ·    {engine}    ·    口述 {secs:.1f} 秒    ·    处理 {total:.2f} 秒",
                12,
                GRAY,
            )
        )

    def records(self):
        clear(self.listing)
        items = self.store.history(self.search.text())
        if not items:
            self.listing.addWidget(
                label(
                    "没有找到对应记录。"
                    if self.search.text()
                    else "口述结束后，在这里查找原文和润色稿。",
                    14,
                    GRAY,
                )
            )
        for i, stamp, raw, text, secs, a, b, total, engine, note in items:
            panel = card()
            lay = box(panel, True, (16, 12, 16, 14), 9)
            self.listing.addWidget(panel)
            lay.addLayout(
                row(
                    label(stamp + "  ·  " + engine, 12, GRAY),
                    None,
                    btn("纠正", lambda i=i, t=text: self.correct(i, t), "link", "edit"),
                    btn("复制", lambda t=text: self.copy(t), "link", "copy"),
                    btn("删除", lambda i=i: self.erase(i), "link"),
                    gap=4,
                )
            )
            final = label(text, 15, INK, 500, True)
            final.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(final)
            original = label(
                ("千问返回   " if engine.startswith("千问") else "原文   ") + raw,
                13,
                GRAY,
                400,
                True,
            )
            original.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(original)
            lay.addWidget(
                label(
                    f"音频 {secs:.1f}s     识别 {a:.2f}s     整理 {b:.2f}s     总计 {total:.2f}s",
                    12,
                    "#518271",
                )
            )
            if note:
                lay.addWidget(label(note, 12, GRAY if note.startswith("热词 ") else RED, 400, True))
        if len(items) == 100:
            self.listing.addWidget(label("显示最近 100 条，搜索可找到更早的记录。", 12, GRAY))

    def erase(self, i):
        if (
            QMessageBox.question(
                self,
                "删除记录",
                "永久删除这一条的原文和最终稿？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.store.delete(i)
            self.hints.reset(recent_model(self.store))
            self.records()
            self.latest_record()

    def correct(self, i, text):
        dlg = QDialog(self)
        dlg.setWindowTitle("纠正听写")
        dlg.setMinimumWidth(490)
        lay = box(dlg, True, 20, 13)
        edit = QPlainTextEdit(text)
        lay.addWidget(edit)
        lay.addLayout(
            row(
                btn("取消", dlg.reject, "link"),
                None,
                btn("保存修改", dlg.accept, "primary"),
            )
        )
        if dlg.exec() and (new := edit.toPlainText().strip()) and text != new:
            self.store.correct(i, new)
            self.hints.reset(recent_model(self.store))
            self.records()
            self.latest_record()
            changes = [
                (text[a:b], new[c:d])
                for typ, a, b, c, d in difflib.SequenceMatcher(None, text, new).get_opcodes()
                if typ == "replace"
            ]
            if changes:
                a, w = max(changes, key=lambda v: len(v[1]))
                self.add_dialog(w[:90], prompt=True)
            else:
                self.add_dialog(prompt=True)

    def on_correction(self, generation, term, removed=None):
        if (
            self.shutting
            or generation != self.watcher.generation
            or self.store.get("learn_edits", "1") != "1"
        ):
            return
        if removed is None:
            trace = self.watcher.trace
            removed = trace.removed() if trace and term and trace.term == term else set()
        self.watcher.cancel()
        if not term:
            return
        if term.casefold() in self.hints.rank.lex.terms:
            self.hints.rank.suppress(removed, time.time())
            boost_word(self.store, self.hints.rank, term)
        else:
            self.pending_words = [term] + [
                w for w in self.pending_words if w.casefold() != term.casefold()
            ][:7]
            if not self.session and not self.test:
                self.suggestion.offer(term)
        if self.stack.currentIndex() == 2:
            self.words()

    def dismiss_word(self, term):
        if term in self.pending_words:
            self.pending_words.remove(term)
        if self.suggestion.term == term:
            self.suggestion.hide()
        if self.stack.currentIndex() == 2:
            self.words()

    def accept_word(self, term):
        if term not in self.pending_words:
            return
        if term.casefold() not in self.hints.rank.lex.terms:
            self.store.word(term, "")
            self.hints.reset(recent_model(self.store))
        boost_word(self.store, self.hints.rank, term)
        self.dismiss_word(term)

    def words(self):
        clear(self.wordlist)
        q = self.wordsearch.text().lower()
        entries = self.store.words()
        enable = self.mode == 2 and self.store.get("use_words", "1") == "1"
        mode = f"每次发送 ≤ {MAX_TERMS} 条" if enable else "不发送热词"
        self.word_count.setText(f"共 {len(entries)} 条  ·  {mode}")
        for term in self.pending_words:
            if q not in term.lower() or term.casefold() in self.hints.rank.lex.terms:
                continue
            f = card()
            l = box(f, False, (15, 8, 10, 8), 8)
            l.addWidget(label("输入框纠正", 12, GRAY))
            l.addWidget(label(term, 15, INK, 600, True), 1)
            l.addWidget(btn("忽略", lambda term=term: self.dismiss_word(term), "link"))
            l.addWidget(btn("加入词典", lambda term=term: self.accept_word(term), "primary"))
            self.wordlist.addWidget(f)
        shown = 0
        for w, a in entries:
            if q not in w.lower():
                continue
            if shown >= 100:
                self.wordlist.addWidget(label("仅显示前 100 条，请用搜索缩小范围。", 13, GRAY))
                break
            shown += 1
            f = card()
            lay = box(f, False, (15, 8, 10, 8), 6)
            lab = label(w, 15, INK, 600, True)
            lay.addWidget(lab, 1)
            if time.time() - self.hints.rank.edits.get(w, 0) < 7 * 86400:
                lay.addWidget(label("近期纠正 · 优先", 12, "#27745b", 500))
            lay.addStretch()
            lay.addWidget(btn("编辑", lambda w=w, a=a: self.add_dialog(w, a), "link"))
            lay.addWidget(btn("移除", lambda w=w: self.drop(w), "link"))
            self.wordlist.addWidget(f)
        if not self.wordlist.count():
            self.wordlist.addWidget(label("暂无匹配词条。", 14, GRAY))

    def drop(self, w):
        if (
            QMessageBox.question(
                self,
                "移除词条",
                "移除“" + w + "”？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.store.remove(w)
            self.hints.reset(recent_model(self.store))
            self.words()

    def add_dialog(self, w="", a="", prompt=False):
        dlg = QDialog(self)
        dlg.setMinimumWidth(432)
        dlg.setWindowTitle("加入词典？" if prompt else "个人词典")
        lay = box(dlg, True, 22, 12)
        lay.addWidget(
            label(
                "要记住这次纠正吗？" if prompt else "编辑词条" if w else "添加词条",
                18,
                INK,
                600,
            )
        )
        if prompt:
            lay.addWidget(
                label(
                    "历史已保存。请检查词条范围，确认后才会加入词典。",
                    12,
                    GRAY,
                    400,
                    True,
                )
            )
        word = line("正确写法，例如 OpenAI", w)
        word.setMaxLength(90)
        lay.addWidget(word)
        warning = label("", 12, RED)
        lay.addWidget(warning)

        def commit():
            new = word.text().strip()
            if not new:
                warning.setText("请填写正确写法。")
                return
            if new != w and any(
                name.casefold() == new.casefold() and name != w for name, _ in self.store.words()
            ):
                warning.setText("词条已存在，请直接编辑原词条。")
                return
            if w and not prompt and new != w:
                self.store.remove(w)
            self.store.word(new, a if w == new else "")
            self.hints.reset(recent_model(self.store))
            boost_word(self.store, self.hints.rank, new)
            self.dismiss_word(new)
            dlg.accept()
            self.words()

        lay.addLayout(
            row(
                btn("暂不添加" if prompt else "取消", dlg.reject, "link"),
                None,
                btn("加入词典" if prompt else "保存", commit, "primary"),
            )
        )
        dlg.exec()

    def refresh(self):
        key = self.hot if self.armed else "按钮"
        self.big.setText(f"按一下 {key}，开始口述")
        self.sub.setText(f"说完点好输入框，再按一次输入。没有光标时自动复制。")
        self.pad.setPlaceholderText("试着说一句，或点上方样本体验听写和润色。")
        self.record.setText("  开始口述")
        self.record.setIcon(icon("mic", "white"))
        self.demo.setText("  试跑 15 秒样本")
        self.demo.setIcon(icon("play"))
        self.cloud_link.setVisible(self.mode != 2)
        cloud = "千问 3.1 Message" if self.model_id == MODEL else "千问 Message"
        self.badge.setText("●  " + ["本机 AI", "本机基础", cloud][self.mode])
        self.badge.setToolTip(self.model_id if self.mode == 2 else "")
        self.backend.setText("●  " + (self.backend_msg if self.mode != 2 else "云端模式已开启"))
        if not self.armed:
            self.feedback.setText("全局键被占用，请在设置里更换，或直接点击开始口述。")
        self.latest_record()

    def prepare(self):
        if self.loading or self.mode == 2:
            return
        mode = self.mode
        self.loading = True
        self.backend_msg = "加载识别模型…"
        self.backend.setText("●  " + self.backend_msg)

        def worker():
            try:
                self.recog.load()
                self.worker_result.emit(
                    None,
                    "ready",
                    "识别就绪 · 加载润色" if mode == 0 else "本机识别就绪",
                )
                if mode == 0:
                    self.writer.chat("检查一下这个项目。", [])
                    self.worker_result.emit(None, "ready", "本机 AI 就绪")
            except Exception:
                self.worker_result.emit(
                    None,
                    "ready",
                    "润色不可用 · 基础模式" if self.recog.model else "本机模型未就绪",
                )
            finally:
                self.worker_result.emit(None, "loaded", mode)

        spawn(worker)

    def notice(self, text, ms=2650):
        if not self.session:
            self.fade.stop()
            self.bar.message(text)
            self.fade.start(ms)

    def on_button(self):
        if self.session:
            self.toggle()
        else:
            self.pad.setFocus()
            self.begin("pad")

    def sample(self):
        if self.session:
            self.cancel()
            return
        self.pad.setFocus()
        self.begin("sample")

    def toggle(self):
        now = time.perf_counter()
        if now - self.lastpress < 0.18:
            return
        self.lastpress = now
        s = self.session
        if s:
            if s.opening or s.delivering:
                return
            if s.stop:
                s.skip.set()
                if s.cloud and not s.raw:
                    s.cloud.cancel()
                    self.bar.busy()
                    return
                if s.raw:
                    self.complete(s, s.raw, "已跳过润色")
                else:
                    self.bar.busy()
            else:
                self.finish(s, now)
            return
        self.begin("external")

    def begin(self, kind, fixture=None):
        term, removed = self.watcher.finish()
        if term:
            self.on_correction(self.watcher.generation, term, removed)
        self.suggestion.hide()
        s = Session(self, kind)
        self.session = s
        self.fade.stop()
        native.escape(True)
        self.bar.busy()
        self.record.setText("  结束口述")
        self.record.setIcon(icon("stop", "white"))
        self.demo.setText("  取消")
        self.demo.setIcon(QIcon())
        self.big.setText("正在听…")
        self.sub.setText("按 " + self.hot + " 结束，按 Esc 取消。")
        if kind == "sample" or fixture is not None:
            with wave.open(str(fixture or ROOT / "samples/1.wav")) as f:
                pcm = f.readframes(f.getnframes())
            s.chunks.append(pcm)
            if kind == "sample":
                s.source += " · 样本"
            if s.mode == 2:
                s.cloud = CloudStream(s.key, s.hints, s.polish, model=s.model_id)
                for i in range(0, len(pcm), 3200):
                    s.cloud.audio.put(pcm[i : i + 3200])
            self.finish(s, time.perf_counter())
            return
        idx = self.device.findText(self.store.get("device"))
        device = self.device.itemData(idx) if idx >= 0 else None
        stage = "麦克风"
        try:
            s.stream = sd.RawInputStream(
                device=device,
                samplerate=16000,
                blocksize=1280,
                channels=1,
                dtype="int16",
                callback=s.audio,
            )
            s.started = time.perf_counter()
            s.stream.start()
            self.mic_error = ""
            stage = "识别服务"
            if s.mode == 2:
                cloud = CloudStream(s.key, s.hints, s.polish, model=s.model_id)
                with s.audio_lock:
                    for block in s.chunks:
                        cloud.audio.put(block)
                    s.cloud = cloud
            stage = "录音浮窗"
            self.bar.listen(0)
        except Exception as exc:
            if self.test:
                traceback.print_exc()
            if isinstance(exc, sd.PortAudioError):
                self.fail(s, microphone_error(exc))
            else:
                self.fail(s, f"{stage}启动失败，{type(exc).__name__}")

    def tick(self):
        s = self.session
        if self.armed and self.hot.startswith("右"):
            down = bool(win32api.GetAsyncKeyState(native.KEYS[self.hot]) & 0x8000)
            if down and not self.previous:
                self.mod_chord = False
            if down and any(win32api.GetAsyncKeyState(k) & 0x8000 for k in range(0x30, 0x5B)):
                self.mod_chord = True
            if self.previous and not down and not self.mod_chord:
                self.handle_hotkey()
            self.previous = down
        if not s or s != self.session:
            return
        now = time.perf_counter()
        if s.stop:
            if s.target and not s.delivering and (
                native.user.GetForegroundWindow() != s.target[0]
                or any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 9))
            ):
                s.changed = True
            return
        elapsed = now - s.started
        if s.stream is not None and not s.stream.active:
            self.fail(s, "麦克风已断开，请重新选择设备")
            return
        if elapsed >= s.limit_seconds:
            self.finish(s, now)
            return
        if now - getattr(s, "lasttick", 0) > 0.075:
            s.lasttick = now
            self.bar.listen(s.level)
            self.big.setText("正在听  " + duration(elapsed))

    def finish(self, s, now):
        s.stop = now
        if s.kind == "external":
            s.target = native.focus()
            s.changed = False
        s.close()
        self.record.setText("  跳过润色")
        self.record.setIcon(QIcon())
        self.big.setText("正在识别…")
        self.sub.setText("再按 " + self.hot + " 获取原文，按 Esc 取消。")
        self.bar.busy()
        if s.cloud:
            self.record.setText("  本机取原文")
            self.sub.setText("按 " + self.hot + " 改用本机识别原文，按 Esc 取消。")
        spawn(self.process, s)

    def process(self, s):
        pcm = b"".join(s.chunks)
        s.size = len(pcm) / 32000
        if not voiced(pcm):
            self.worker_result.emit(s, "error", "没有听清声音，请重新口述")
            return
        try:
            raw = ""
            if s.cloud:
                try:
                    raw = s.cloud.finish()
                except Exception:
                    pass
                if s.skip.is_set():
                    raw = ""
                if not raw:
                    s.note = "已切换本机" if s.skip.is_set() else s.cloud.error + "，已转本机"
                    s.source = "本机回退"
            if s.aborted.is_set():
                return
            if not raw:
                hints = s.words if s.mode != 2 or (s.use_words and not s.skip.is_set()) else []
                raw = (self.backup if s.mode == 2 else self.recog).recognize(pcm, hints)
            if s.aborted.is_set():
                return
            if not raw or not raw.strip():
                self.worker_result.emit(s, "error", "未能识别，请重新口述")
                return
            s.asr = time.perf_counter() - s.stop
            s.raw = raw
            if suspicious(raw, s.size):
                self.worker_result.emit(s, "done", (raw, "异常重复或长度，请核对"))
                return
            if s.mode == 2:
                self.worker_result.emit(s, "done", (raw, ""))
                return
            self.worker_result.emit(s, "raw", None)
            if s.aborted.is_set() or s.skip.is_set():
                return
            src = tidy(raw, s.words)
            note = ""
            if s.mode == 1:
                out = src
            elif len(src) > 1800:
                out = src
                note = "长文已做基础整理"
            else:
                try:
                    answer = self.writer.chat(src, s.words)
                    out, note = checked(src, answer)
                except Exception:
                    out = src
                    note = "AI 不可用，已做基础整理"
            if not s.aborted.is_set():
                self.worker_result.emit(s, "done", (out, note))
        except Exception:
            self.worker_result.emit(s, "error", "识别失败，请检查模型与可用显存")

    def receive(self, s, stage, value):
        if self.shutting:
            return
        if s is None:
            if stage == "ready":
                self.backend_msg = value
                self.update_diagnostics()
                if self.mode != 2:
                    self.backend.setText("●  " + value)
            elif stage == "loaded":
                self.loading = False
                if self.mode != value:
                    if self.mode != 0:
                        self.writer.close()
                        self.writer = LocalWriter()
                    self.prepare()
            return
        if self.session is not s:
            return
        if stage == "raw":
            if s.skip.is_set():
                self.complete(s, s.raw, "已跳过润色")
                return
            self.bar.busy()
            self.big.setText("正在整理…")
        elif stage == "done":
            self.complete(s, *value)
        elif stage == "error":
            self.fail(s, value)

    def complete(self, s, text, note):
        if self.session is not s:
            return
        s.aborted.set()
        before = time.perf_counter()
        ok = copied = attempted = False
        revision = None
        blocked = suspicious(text, s.size) or suspicious(s.raw, s.size)
        if blocked:
            note = "异常重复或长度，请核对"
        elif s.kind == "external":
            s.delivering = True
            target = None if s.changed or s.overflow else s.target
            if target:
                try:
                    if native.ready(target):
                        prior = field_text(target)
                        if native.classic(target):
                            attempted = True  # Even a timeout can mean the edit was accepted.
                            ok = native.insert(text, target) and confirmed(target, prior, text)
                        else:
                            original = snapshot_clipboard() if prior is not None else None
                            revision = copy_result(text)
                            if revision is not None and native.paste(target, revision):
                                self.check_paste(s, text, note, before, prior, original, revision)
                                return
                except Exception:
                    # A timeout may mean the editor already accepted the paste.
                    # Keep a manual copy, never issue a second paste.
                    pass
            if not ok:
                if revision is None:
                    revision = copy_result(text)
                copied = revision is not None and revision == clipboard_revision()
        elif s.kind == "sample" or (self.isActiveWindow() and self.stack.currentIndex() == 0):
            if s.kind == "sample" and self.pad.toPlainText().strip():
                self.pad.appendPlainText(text)
            else:
                self.pad.insertPlainText(text)
            ok = True
        self.record_result(s, text, note, before, ok, copied, blocked, attempted)

    def check_paste(self, s, text, note, before, prior, original, revision):
        # Only retry reading. An editor can process Ctrl+V long after SendInput returns.
        target = s.target
        started = time.monotonic()
        checks = (80, 180, 320, 520, 800, 1200)

        def finish(recipient=None):
            if self.session is not s:
                return
            if recipient is not None:
                s.target = recipient
                if original is not None:
                    restore_clipboard(original, revision)
            self.record_result(s, text, note, before, recipient is not None,
                               revision == clipboard_revision(), False, attempted=True)

        def verify(index):
            if self.session is not s:
                return
            recipient = verified_paste(target, prior, text)
            elapsed = (time.monotonic() - started) * 1000
            if recipient is not None or index + 1 == len(checks) or elapsed >= checks[-1]:
                finish(recipient)
            elif native.focus() != target:
                # Stop reading on focus loss, but allow the pending paste to finish.
                QTimer.singleShot(math.ceil(checks[-1] - elapsed), finish)
            else:
                delay = max(0, math.ceil(checks[index + 1] - elapsed))
                QTimer.singleShot(delay, lambda: verify(index + 1))

        if prior is None:
            QTimer.singleShot(checks[-1], finish)
        else:
            QTimer.singleShot(checks[0], lambda: verify(0))

    def record_result(self, s, text, note, before, ok, copied, blocked, attempted=False):
        total = time.perf_counter() - s.stop
        if ok and s.kind != "sample":
            self.hints.remember(text, s.target)
            if s.target and s.context and s.use_words and s.mode == 2:
                self.hints.capture_recent(s.target)
            if s.kind == "external" and self.store.get("learn_edits", "1") == "1":
                self.watcher.start(s.target, text, self.hints.rank.lex)
        hint_detail = ""
        if s.mode == 2 and s.source.startswith("千问") and s.cloud and isinstance(s.cloud.params, dict):
            count = len(s.cloud.params.get("vocabulary", {}))
            tokens = s.cloud.usage.get("input_tokens")
            hint_detail = f"热词 {count} 条" + (f" · 输入 {tokens} token" if tokens is not None else "")
        if attempted:
            delivery = "已尝试输入，请先检查输入框（已复制）" if copied else "请先检查输入框，成稿可从历史复制"
        else:
            delivery = "已复制，按 Ctrl+V 粘贴" if copied else "仅保存，未写入"
        details = " · ".join(
            filter(
                None,
                [
                    s.note,
                    note,
                    "音频有丢帧" if s.overflow else "",
                    delivery if not ok else "",
                    hint_detail,
                ],
            )
        )
        self.store.record(
            s.raw,
            text,
            s.size,
            s.asr,
            max(0, before - s.stop - s.asr),
            total,
            s.source,
            details,
        )
        self.feedback.setText(
            f"{s.source}    识别 {s.asr:.2f} 秒    整理 {max(0, before - s.stop - s.asr):.2f} 秒    共 {total:.2f} 秒   "
            + details
        )
        if s.source == "本机回退":
            self.last_check = s.note
        elif ok and s.kind != "sample":
            self.last_check = "已成功识别。"
            if self.armed and not self.setup_done:
                self.store.set("setup_done", "1")
                self.setup_done = True
        self.reset()
        if self.stack.currentIndex() == 1:
            self.records()
        if ok and s.source == "本机回退" and not s.skip.is_set():
            self.notice("已转本机", 1600)
        elif ok:
            self.bar.show_state("done")
        else:
            self.notice(
                "异常，请核对历史" if blocked else (
                    delivery if attempted or copied else "请从历史复制"
                ),
                2300,
            )

    def reset(self):
        native.escape(False)
        self.session = None
        self.refresh()

    def fail(self, s, reason):
        if s != self.session:
            return
        s.cancel()
        self.reset()
        if reason != "已取消":
            if "麦克风" in reason:
                self.mic_error = reason
                self.last_check = ""
            else:
                self.last_check = reason
            reason += " · 打开「使用诊断」检查"
        self.feedback.setText(reason)
        if reason == "已取消":
            self.bar.show_state("off")
        else:
            self.notice(reason.split("，")[0], 2200)

    def cancel(self):
        if self.session and not self.session.delivering:
            self.fail(self.session, "已取消")

    def closeEvent(self, e):
        self.reset_probe()
        self.test_timer.stop()
        if self.shutting:
            e.accept()
            return
        if self.tray.isSystemTrayAvailable():
            e.ignore()
            self.hide()
            self.notice("已收至托盘", 1100)
        else:
            self.quit()

    def quit(self):
        self.reset_probe()
        self.shutting = True
        self.watcher.cancel()
        self.suggestion.hide()
        self.monitor.stop()
        native.unregister()
        native.escape(False)
        if self.session:
            self.session.cancel()
        self.writer.close()
        self.tray.hide()
        self.bar.hide()
        QApplication.instance().removeNativeEventFilter(self.events)
        QApplication.quit()


def main():
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceInk.Desktop")
    mutex = win32event.CreateMutex(None, False, "Local\\VoiceInkLabDesktopV1")
    if win32api.GetLastError() == 183:
        if "--tray" in sys.argv:
            return
        import win32process

        for _ in range(50):
            hwnd = win32gui.FindWindow(None, WINDOW_TITLE)
            if hwnd:
                ctypes.windll.user32.AllowSetForegroundWindow(
                    win32process.GetWindowThreadProcessId(hwnd)[1]
                )
                win32gui.PostMessage(hwnd, SHOW_MAIN, 0, 0)
                break
            time.sleep(0.06)
        return
    app = QApplication(sys.argv)
    app.setApplicationName("Inko")
    app.setApplicationVersion("0.6.3")
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    app.setQuitOnLastWindowClosed(False)
    win = Main()
    if "--tray" in sys.argv and win.stack.currentIndex() != 4 and win.tray.isSystemTrayAvailable():
        win.winId()
    else:
        win.show()
        if win.stack.currentIndex() == 0:
            win.pad.setFocus()
    app.exec()


if __name__ == "__main__":
    main()
