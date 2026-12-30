import sys, os, time, threading, traceback, math, wave, queue, difflib, datetime
from pathlib import Path
from engine import voiced, ROOT, np
from message_asr import MODEL, CloudStream, normalized_model, suspicious, valid_key
from window_hints import WindowHints, recent_model, Snapshot, boost_word
from edit_tracking import EditWatcher, read_field, field_value
from hotwords import MAX_TERMS
import re
from storage import Store
from style import *
import native
import clipboard_guard, key_guard
from pointer_guard import PointerGuard
import win32api, win32event, win32con, win32gui
import sounddevice as sd

HOME = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkLab"
WINDOW_TITLE = "Inko · 语音输入"
SHOW_MAIN = win32con.WM_APP + 114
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
    if isinstance(target, native.TerminalTarget):
        return native.terminal_prefix(target)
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
    if isinstance(target, native.TerminalTarget):
        after = field_text(target)
        if (after is not None and before is not None and after != before
                and after.endswith(text) and (before + text).endswith(after)):
            return target
        return None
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
    return native.user.GetClipboardSequenceNumber() & 0xffffffff


def deliver_text(target, text, prior, done, *, deadline, valid, expected):
    """One attempt. A lost worker reply is not permission to send another paste."""
    checks = (80, 180, 320, 520, 800, 1200)
    finished = False

    def prepared(ticket):
        if finished:
            return
        def finish(status, recipient=None, restore=False):
            nonlocal finished
            if finished:
                return
            finished = True
            copied = ticket is not None and ticket.revision == clipboard_revision()
            if ticket is not None:
                if restore and copied:
                    def restored(ok):
                        done(status, recipient, not ok and ticket.revision == clipboard_revision())
                    return clipboard_guard.restore(ticket, restored)
                clipboard_guard.discard(ticket)
            done(status, recipient, copied)

        def verify(index=0):
            if finished:
                return
            if not valid():
                return finish("unknown")
            recipient = verified_paste(target, prior, text) if prior is not None else None
            if recipient is not None:
                return finish("ok", recipient, restore=True)
            if index + 1 == len(checks) or prior is None:
                return finish("unknown")
            if native.focus(dictation=isinstance(target, native.TerminalTarget)) != target:
                return QTimer.singleShot(checks[-1] - checks[index], lambda: finish("unknown"))
            QTimer.singleShot(checks[index+1] - checks[index], lambda: verify(index+1))

        def submitted(status):
            if status in ("focus", "expired", "busy"):
                return finish(status, restore=True)
            if not finished:
                QTimer.singleShot(checks[0] if prior is not None else checks[-1], verify)

        if not valid() or time.monotonic() >= deadline:
            return finish("expired", restore=True)
        if not native.ready(target):
            return finish("focus", restore=True)
        if clipboard_revision() != (ticket.revision if ticket else expected):
            return finish("busy")
        if ticket is None and (len(text) > 4096 or not text.isprintable()):
            return finish("busy")
        key_guard.submit(target, "paste" if ticket else "unicode",
                         ticket.revision if ticket else text, submitted, deadline=deadline)

    clipboard_guard.prepare(text, prepared, preserve=True, expected=expected, deadline=deadline)


_backspace_hold = None


def phone_backspace(target, command, done, deadline):
    """Accept repeats only for the same short-lived press and focused editor."""
    global _backspace_hold
    now = time.monotonic()
    previous, _backspace_hold = _backspace_hold, None
    if command == "backspaceStart":
        token = "repeat:" + os.urandom(16).hex()
    elif previous and previous[0] == command and previous[1] == target and now < previous[2]:
        token = command
    else:
        return done("focus")

    def pressed(status):
        global _backspace_hold
        if status == "pressed" and time.monotonic() < deadline:
            _backspace_hold = (token, target, time.monotonic() + 1.25)
            return done(token)
        return done(status)

    return key_guard.submit(target, "key", "backspace", pressed, deadline=deadline)


def phone_input(value, done, *, guard=None, deadline=None, valid=lambda: True):
    deadline = deadline if deadline is not None else time.monotonic() + 2
    if time.monotonic() >= deadline or not valid():
        return done("expired")
    if isinstance(value, dict) and "pointer" in value:
        if guard is None:
            return done("busy")
        return guard.submit(value, done, deadline=deadline)
    if guard is not None:
        guard.release()
    if value == {"key": "rightAlt"}:
        from mic_dev import toggle
        return done("pressed" if toggle() else "offline")
    if isinstance(value, dict) and value.get("key") in ("copy", "paste"):
        window = native.user.GetForegroundWindow()
        return key_guard.submit(window, "shortcut", value["key"], done, deadline=deadline)
    target = native.focus()
    if not target or not native.ready(target):
        return done("focus")
    if isinstance(value, dict):
        name = value["key"]
        if name == "backspaceStart" or name.startswith("repeat:"):
            return phone_backspace(target, name, done, deadline)
        return key_guard.submit(target, "key", name, done, deadline=deadline)
    text = value
    expected = clipboard_revision()
    prior = field_text(target)
    if prior is None:
        return done("focus")
    if len(prior) + len(text) > 4096:
        return done("long")
    if time.monotonic() >= deadline:
        return done("expired")
    if native.classic(target):
        inserted = native.insert(text.replace("\r\n", "\n").replace("\n", "\r\n"), target)
        return done("ok" if inserted and confirmed(target, prior, text) else "unknown")
    return deliver_text(target, text, prior, lambda status, *_: done(status),
                        valid=valid, deadline=deadline, expected=expected)


def attach_phone(owner, menu, deliver, path):
    from phone import Phone
    owner.pointers = PointerGuard(owner)
    owner.phone = Phone(owner, deliver, path)
    menu.addAction("手机输入", owner.phone.show)
    QApplication.instance().aboutToQuit.connect(lambda: owner.phone.stop.set())
    QApplication.instance().aboutToQuit.connect(owner.pointers.close)


class Events(QAbstractNativeEventFilter):
    def __init__(self, win):
        super().__init__()
        self.win = win

    def nativeEventFilter(self, kind, msg):
        m = native.wt.MSG.from_address(int(msg))
        if m.message == SHOW_MAIN and m.hWnd == int(self.win.winId()):
            QTimer.singleShot(0, self.win.reveal)
            return True, 0
        if m.message == native.ALT_MESSAGE and not m.hWnd:
            if self.win.armed and self.win.hot == "右 Alt" and not self.win.shutting:
                QTimer.singleShot(0, self.win.handle_hotkey)
            return True, 0
        if m.message == 0x312 and m.wParam in (91, 92):
            QTimer.singleShot(0, self.win.handle_hotkey if m.wParam == 91 else self.win.cancel)
            return True, 0
        return False, 0


class Session:
    def __init__(self, window, kind, target=None):
        self.kind = kind
        self.target = target
        self.clipboard_revision = clipboard_revision() if target else None
        self.changed = False
        self.delivering = False
        self.model_id = window.model_id
        self.limit_seconds = recording_limit(window.store)
        self.key = window.store.get("key")
        self.polish = window.store.get("polish", "1") == "1"
        self.use_words = window.store.get("use_words", "1") == "1"
        self.context = window.store.get("window_hints", "1") == "1"
        self.hints = Snapshot({})
        if self.use_words:
            local = window.pad.toPlainText()[-1200:] if kind == "pad" and self.context else ""
            self.hints = window.hints.prepare(None, self.context, local)
        self.chunks = []
        self.audio_lock = threading.Lock()
        self.level = 0.0
        self.stream = None
        self.cloud = None
        self.started = time.perf_counter()
        self.stop = 0
        self.raw = ""
        self.asr = 0
        self.aborted = threading.Event()
        self.source = "千问 3.1" if self.model_id == MODEL else "千问 Message"
        self.overflow = False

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
        if self.cloud:
            self.cloud.cancel()
        self.close()


class Main(QWidget):
    worker_result = Signal(object, object, object)
    correction = Signal(int, str)

    def __init__(self, folder=HOME, test=False):
        super().__init__()
        self.test = test
        self.pointers = None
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
        # An older profile may retain a key after explicitly opting out of cloud recognition.
        self.configured = self.store.get("mode", "2") == "2" and valid_key(self.store.get("key"))
        self.hot = self.store.get("hot", "右 Alt")
        self.session = None
        self.lastpress = 0
        self.previous = False
        self.armed = False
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
        self.key_status = ""
        self.key_passed = False
        self.mic_error = ""
        self.mic_passed = False
        self.mic_test = None
        self.setup()
        self.setup_tray()
        self.armed = native.register(self.hot)
        self.combo.setCurrentText(self.hot)
        self.monitor.start()
        self.refresh()
        self.switch(0 if self.configured and self.armed else 4)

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
        self.badge = label("", 12, "#277461", 600)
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
        lay, head = self.page("使用诊断")
        self.guide_title = head.itemAt(0).widget()
        self.summary = label("", 14, INK, 600)
        scroll, inner = scroller()
        self.guide_layout = inner
        lay.addWidget(scroll, 1)
        checks = card()
        group = box(checks, True, 18, 12)
        inner.addWidget(checks)
        self.run_checks = btn("开始检查", self.recheck)
        group.addLayout(row(label("设备与连接", 16, INK, 600), None, self.summary, self.run_checks))
        group.addWidget(label("点击检查后请说一句话，再按一次口述键。试录 1 秒，不保存、不上传。", 13, GRAY, 400, True))
        self.check_states = {}
        self.check_labels = {}
        for title, button, action in [
            ("麦克风", "设备设置", lambda: self.switch(3)),
            ("百炼连接", "填写密钥", self.secret.setFocus),
            ("全局口述键", "测试按键", self.test_key),
        ]:
            name = label(title, 14, INK, 600)
            name.setFixedWidth(80)
            line_layout = row(name)
            state = label("待检查", 13, GRAY, 600)
            state.setFixedWidth(60)
            state.setAlignment(Qt.AlignCenter)
            self.check_states[title] = state
            line_layout.addWidget(state)
            info = label("", 13, GRAY, 400, True)
            self.check_labels[title] = info
            line_layout.addWidget(info, 1)
            line_layout.addWidget(btn(button, action, "link"))
            group.addLayout(line_layout)
        self.test_timer = QTimer(self)
        self.test_timer.setSingleShot(True)
        self.test_timer.timeout.connect(self.test_timeout)
        self.mic_timer = QTimer(self)
        self.mic_timer.setSingleShot(True)
        self.mic_timer.timeout.connect(self.finish_mic_test)
        self.guide_finish = btn("保存并试写", self.finish_setup, "primary")
        lay.addLayout(row(btn("更换快捷键或设备", lambda: self.switch(3), "link"), None, self.guide_finish))

    def recheck(self):
        if self.session or self.mic_test:
            return
        if not self.armed:
            self.armed = native.register(self.hot)
        self.test_key()
        self.reset_probe()
        self.test_connection()
        self.mic_passed = False
        self.mic_error = ""
        self.got_audio = threading.Event()

        def capture(data, frames, *_):
            if frames and any(bytes(data)):
                self.got_audio.set()

        try:
            self.mic_test = self.input_stream(capture)
            self.mic_test.start()
            self.mic_timer.start(1000)
        except Exception as exc:
            self.mic_error = microphone_error(exc) if isinstance(exc, sd.PortAudioError) else "无法打开麦克风，请检查设备"
            self.stop_mic_test()
        self.update_diagnostics()

    def stop_mic_test(self):
        self.mic_timer.stop()
        stream, self.mic_test = self.mic_test, None
        if stream is not None:
            stream.close(ignore_errors=True)

    def finish_mic_test(self):
        if self.mic_test is None:
            return
        self.mic_passed = self.got_audio.is_set() and self.mic_test.active
        if not self.mic_passed:
            self.mic_error = "没有收到有效音频，请检查静音开关或更换设备"
        self.stop_mic_test()
        self.update_diagnostics()

    def update_diagnostics(self):
        self.guide_finish.setEnabled(self.mic_test is None and self.probe is None)
        self.guide_title.setText("使用诊断" if self.configured else "开始使用 Inko")
        busy = self.mic_test is not None or self.probe is not None or self.test_timer.isActive()
        self.run_checks.setEnabled(not busy)
        self.run_checks.setText("检查中…" if busy else "开始检查")
        mic = ("待检查", self.store.get("device") or "系统默认麦克风")
        if self.mic_test:
            mic = ("检查中", "正在试录…")
        elif self.mic_error:
            mic = ("失败", self.mic_error)
        elif self.mic_passed:
            mic = ("通过", "已收到麦克风音频帧")
        key = ("待检查", self.hot + " · 按一下开始，再按一下结束")
        if not self.armed:
            key = ("失败", "注册失败，请更换快捷键")
        elif self.test_timer.isActive():
            key = ("检查中", "请在 10 秒内按一下 " + self.hot + "，仅检测按键")
        elif self.key_status:
            key = ("通过" if self.key_passed else "失败", self.key_status)
        checks = {"麦克风": mic, "百炼连接": self.cloud_state, "全局口述键": key}
        for name, (state, detail) in checks.items():
            badge = self.check_states[name]
            badge.setText(state)
            color = {"通过": "#267056", "失败": RED}.get(state, GRAY)
            bg = {"通过": "#e8f3ec", "失败": "#ffefeb"}.get(state, "#f4f4f3")
            badge.setStyleSheet(f"color: {color};background: {bg};border-radius: 9px;padding: 3px;")
            self.check_labels[name].setText(detail)
        passed = sum(state == "通过" for state, _ in checks.values())
        self.summary.setText(f"已通过 {passed} / {len(checks)} 项")

    def finish_setup(self):
        if self.probe:
            self.connection_info.setText("正在测试，请稍候…")
            return
        if self.cloud_state[0] == "失败":
            self.secret.setFocus()
            self.notice("请检查密钥或重新测试连接")
            return
        if self.save():
            self.switch(0)
            self.pad.setFocus()

    def test_key(self):
        if self.session or not self.armed:
            return
        self.key_status = ""
        self.key_passed = False
        self.test_timer.start(10000)
        self.update_diagnostics()

    def test_timeout(self):
        self.key_status = "未收到 " + self.hot + "，请重试或更换快捷键"
        self.update_diagnostics()

    def handle_hotkey(self):
        if not self.session and (self.test_timer.isActive() or
                                 self.stack.currentIndex() == 4 and self.isActiveWindow()):
            self.test_timer.stop()
            self.key_passed = True
            self.key_status = "已收到 " + self.hot
            self.update_diagnostics()
            return
        self.toggle()

    def page_config(self):
        lay, head = self.page("设置")
        head.addWidget(btn("保存设置", self.save, "primary"))
        scroll, inner = scroller()
        lay.addWidget(scroll)
        self.config_layout = inner
        panel = card()
        cfg = box(panel, True, 20, 13)
        inner.addWidget(panel)
        self.combo = QComboBox()
        self.combo.addItems(list(native.KEYS))
        self.combo.setMinimumWidth(170)
        cfg.addLayout(row(label("全局口述键", 15, INK, 600), None, self.combo))
        cfg.addWidget(
            label(
                "按一下开始，再按一下结束。按 Esc 取消。",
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
        self.key_card = card()
        keys = box(self.key_card, True, 18, 10)
        keys.addWidget(label("连接阿里云百炼", 16, INK, 600))
        keys.addWidget(label("口述时将语音发送至百炼北京地域，由千问识别并按量计费。", 13, GRAY, 400, True))
        self.secret = line("填写阿里云百炼 API Key，留空沿用已保存的密钥")
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setClearButtonEnabled(False)
        self.key_link = btn("去阿里云获取 API Key ↗", lambda: QDesktopServices.openUrl(QUrl(KEY_URL)), "link")
        self.key_link.setToolTip("打开阿里云百炼北京地域的 API Key 管理页")
        self.key_paste = btn("粘贴", self.paste_key, "link")
        keys.addLayout(row(self.secret, self.key_paste, self.key_link))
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
        self.advanced = btn("高级设置 · 模型 ID", self.toggle_model, "link")
        self.model_row.hide()
        keys.addWidget(self.model_row)
        self.probe = None
        self.probe_timer = QTimer(self)
        self.probe_timer.timeout.connect(self.poll_probe)
        self.connection_row = QWidget()
        connection_layout = box(self.connection_row, False)
        self.connection_btn = btn("测试连接", self.test_connection)
        self.connection_info = label("", 13, GRAY, 400, True)
        connection_layout.addWidget(self.connection_btn)
        connection_layout.addWidget(self.connection_info, 1)
        connection_layout.addWidget(self.advanced)
        keys.addWidget(self.connection_row)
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

    def toggle_model(self):
        self.model_row.setVisible(self.model_row.isHidden())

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
        self.connection_info.setText("只测试连接，不上传语音。")
        self.cloud_state = ("待检查", "尚未测试连接")
        if hasattr(self, "check_states"):
            self.update_diagnostics()
        self.connection_info.setStyleSheet(f"color: {GRAY};")

    def show_connection(self, message, ok=False):
        self.reset_probe()
        self.connection_info.setStyleSheet("color: #277461;" if ok else f"color: {RED};")
        self.connection_info.setText(message)
        self.cloud_state = ("通过" if ok else "失败", message)
        self.update_diagnostics()

    def paste_key(self):
        original = self.secret.text()
        clipboard_guard.read_text(lambda value: self.apply_key(value, original))

    def apply_key(self, value, original):
        if self.shutting or original != self.secret.text():
            return
        value = (value or "").strip()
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
            self.show_connection("请填写有效的百炼密钥（API Key）")
            return
        self.reset_probe()
        self.probe = CloudStream(key, polish=self.polish_toggle.isChecked(), model=model, probe_only=True)
        self.probe_deadline = time.monotonic() + 8
        self.connection_btn.setText("取消测试")
        self.connection_info.setText("正在连接阿里云百炼…")
        self.probe_timer.start(100)
        self.cloud_state = ("检查中", "正在连接…")
        self.update_diagnostics()

    def poll_probe(self):
        client = self.probe
        if not client:
            return
        if client.done.is_set():
            self.probe = None
            if client.ok:
                changed = self.secret.text() or self.model_combo.currentText().strip() != self.model_id or not self.configured
                self.show_connection("连接成功。请保存设置。" if changed else "连接成功，当前模型已接受请求。", True)
            else:
                self.show_connection(client.error)
        elif time.monotonic() >= self.probe_deadline:
            self.show_connection("连接超时，请检查网络后重试")

    def describe(self):
        self.reset_probe()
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
        model_id = normalized_model(self.model_combo.currentText())
        if not model_id:
            self.statuscfg.setText("请填写模型 ID，不能填密钥、网址或空格。")
            self.model_combo.setFocus()
            self.show_connection(self.statuscfg.text())
            return
        key = self.secret.text().strip()
        hot = self.combo.currentText()
        if not (key or valid_key(self.store.get("key"))):
            self.statuscfg.setText("请先填写阿里云百炼密钥。")
            self.secret.setFocus()
            self.show_connection(self.statuscfg.text())
            return
        if self.secret.text() and not valid_key(key):
            self.statuscfg.setText("请检查密钥格式，以 sk- 开头。")
            self.secret.setFocus()
            self.show_connection(self.statuscfg.text())
            return
        if hot != self.hot or not self.armed:
            native.unregister()
            if not native.register(hot):
                self.armed = native.register(self.hot)
                self.statuscfg.setText("这个键已被占用，请换一个。")
                self.notice(self.statuscfg.text())
                return
            self.armed = True
            self.key_passed = False
            self.key_status = ""
            self.previous = False
            self.hot = hot
        if key:
            self.store.set("key", key)
        connected = self.cloud_state[0] == "通过"
        self.configured = True
        with self.store.db:
            self.store.db.execute("DELETE FROM settings WHERE k='mode'")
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
        if self.store.get("device", "系统默认麦克风") != self.device.currentText():
            self.mic_error = ""
            self.mic_passed = False
        self.store.set("device", self.device.currentText())
        self.store.set("hot", self.hot)
        self.store.set("recording_limit_seconds", str(self.limit_combo.currentData()))
        self.statuscfg.setText("已保存。当前口述键为 " + self.hot)
        self.describe()
        if connected:
            self.show_connection("连接成功，当前模型已接受请求。", True)
        self.notice("设置已保存 · " + self.hot + " 口述")
        self.refresh()
        return True

    def forget(self):
        if self.session:
            self.statuscfg.setText("请先结束口述。")
            return
        self.store.set("key", "")
        self.configured = False
        self.secret.clear()
        self.describe()
        self.refresh()
        self.switch(4)

    def setup_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Inko · 双击打开")
        self.menu = QMenu()
        self.menu.addAction("打开 Inko", self.reveal)
        self.menu.addAction("使用诊断", lambda: self.reveal(4))
        self.menu.addAction("历史记录", lambda: self.reveal(1))
        if not self.test:
            from floating_mic import FloatingMic
            self.floating_mic = FloatingMic(self.menu, self.toggle, self.mic_state)
            profile = HOME / "phone.dat"
            if profile.is_file():
                try:
                    attach_phone(self, self.menu, self.receive_phone, profile)
                except Exception:
                    # A damaged or foreign DPAPI profile must never prevent dictation.
                    self.menu.addAction("手机输入配置不可用").setEnabled(False)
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

    def mic_state(self):
        if not self.session:
            return "idle"
        return "busy" if self.session.stop or self.session.delivering else "listening"

    def receive_phone(self, text, done, deadline=None):
        if text == {"key": "rightAlt"} and not self.shutting:
            self.handle_hotkey()
            return done("pressed")
        if not self.shutting and isinstance(text, dict) and "pointer" in text:
            return phone_input(text, done, guard=self.pointers, deadline=deadline)
        if self.session or self.shutting:
            return done("busy")
        self.watcher.cancel()
        phone_input(text, done, guard=self.pointers, deadline=deadline,
                    valid=lambda: not self.shutting and not self.session)

    def switch(self, i):
        if i == 4 and self.session:
            self.feedback.setText("请先结束口述再进行诊断。")
            return
        if i != 4:
            self.test_timer.stop()
            self.stop_mic_test()
        if i not in (3, 4):
            if self.probe:
                self.reset_probe()
        else:
            self.advanced.setVisible(i == 3)
            if i == 4:
                self.model_row.hide()
            target = self.guide_layout if i == 4 else self.config_layout
            if target.indexOf(self.key_card) < 0:
                target.insertWidget(0, self.key_card)
                self.key_card.show()
            self.update_diagnostics()
        self.stack.setCurrentIndex(i)
        for j, b in enumerate(self.nav):
            b.setChecked(j == i)
        if i == 1:
            self.records()
        if i == 2:
            self.words()

    def reveal(self, i=0):
        if not self.configured and i == 0:
            i = 4
        self.showNormal()
        self.activateWindow()
        self.raise_()
        self.switch(i)

    def copy(self, text):
        if not text:
            return
        clipboard_guard.prepare(text, lambda ticket: self.notice(
            "已复制到剪贴板" if ticket else "剪贴板暂不可用，请稍后重试"),
            preserve=False, expected=clipboard_revision())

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
                    f"音频 {secs:.1f}s     识别 {a:.2f}s     总计 {total:.2f}s",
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
        enable = self.store.get("use_words", "1") == "1"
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
        self.record.setEnabled(True)
        self.badge.setVisible(self.configured)
        self.badge.setText("千问 3.1 Message" if self.model_id == MODEL else "千问 Message")
        self.badge.setToolTip(self.model_id)
        self.backend.setText("已配置百炼" if self.configured else "等待配置")
        if not self.configured:
            self.big.setText("连接百炼，开始口述")
            self.sub.setText("先填写阿里云百炼 API Key。")
            self.record.setText("  去设置")
            self.demo.setEnabled(False)
        else:
            self.demo.setEnabled(True)
        if not self.armed:
            self.feedback.setText("全局键被占用，请在设置里更换，或直接点击开始口述。")
        self.latest_record()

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
            if not s.stop and not s.delivering:
                self.finish(s, now)
            return
        self.begin("external")

    def input_stream(self, callback):
        idx = self.device.findText(self.store.get("device"))
        device = self.device.itemData(idx) if idx >= 0 else None
        return sd.RawInputStream(device=device, samplerate=16000, blocksize=1280,
                                 channels=1, dtype="int16", callback=callback)

    def begin(self, kind, fixture=None):
        if not self.configured:
            self.reveal(4)
            self.secret.setFocus()
            return
        if self.mic_test:
            return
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
            s.cloud = CloudStream(s.key, s.hints, s.polish, model=s.model_id)
            for i in range(0, len(pcm), 3200):
                s.cloud.audio.put(pcm[i : i + 3200])
            self.finish(s, time.perf_counter())
            return
        stage = "麦克风"
        try:
            s.stream = self.input_stream(s.audio)
            s.started = time.perf_counter()
            s.stream.start()
            self.mic_error = ""
            stage = "识别服务"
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
        if self.armed and self.hot == "右 Ctrl":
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
        if s.cloud and s.cloud.done.is_set() and not s.cloud.ok:
            self.fail(s, s.cloud.error)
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
            s.clipboard_revision = clipboard_revision()
            s.target = native.focus(dictation=True)
            s.changed = False
        s.close()
        self.record.setText("  正在识别…")
        self.record.setEnabled(False)
        self.record.setIcon(QIcon())
        self.big.setText("正在识别…")
        self.sub.setText("按 Esc 取消。")
        self.bar.busy()
        spawn(self.process, s)

    def process(self, s):
        pcm = b"".join(s.chunks)
        s.size = len(pcm) / 32000
        if s.cloud.done.is_set() and not s.cloud.ok:
            self.worker_result.emit(s, "error", s.cloud.error)
            return
        if not voiced(pcm):
            self.worker_result.emit(s, "error", "没有听清声音，请重新口述")
            return
        try:
            raw = s.cloud.finish()
        except Exception:
            self.worker_result.emit(s, "error", s.cloud.error)
            return
        if s.aborted.is_set():
            return
        if not raw or not raw.strip():
            self.worker_result.emit(s, "error", "未能识别，请重新口述")
            return
        s.asr = time.perf_counter() - s.stop
        s.raw = raw
        note = "异常重复或长度，请核对" if suspicious(raw, s.size) else ""
        self.worker_result.emit(s, "done", (raw, note))

    def receive(self, s, stage, value):
        if self.shutting or self.session is not s or s.delivering:
            return
        if stage == "done":
            if s.kind != "sample":
                self.mic_passed = True
            self.complete(s, *value)
        elif stage == "error":
            self.fail(s, value)

    def complete(self, s, text, note):
        if self.session is not s or s.delivering or self.shutting:
            return
        s.aborted.set()
        before = time.perf_counter()
        blocked = suspicious(text, s.size) or suspicious(s.raw, s.size)
        if blocked:
            return self.record_result(s, text, "异常重复或长度，请核对", before, False, False, True)
        if s.kind != "external":
            ok = s.kind == "sample" or (self.isActiveWindow() and self.stack.currentIndex() == 0)
            if ok:
                if s.kind == "sample" and self.pad.toPlainText().strip():
                    self.pad.appendPlainText(text)
                else:
                    self.pad.insertPlainText(text)
            return self.record_result(s, text, note, before, ok, False, False)

        # Commit the encrypted result before touching an external application.
        s.delivering = True
        s.history_id = self.store.record(s.raw, text, s.size, s.asr, max(0, before-s.stop-s.asr),
                                         before-s.stop, s.source, "已保存，请核对输入框")
        target = None if s.changed or s.overflow else s.target
        expected = s.clipboard_revision

        def active():
            return self.session is s and not self.shutting

        def finish(status, recipient=None, copied=False):
            if not active():
                return
            if recipient is not None:
                s.target = recipient
            self.record_result(s, text, note, before, status == "ok", copied, False,
                               attempted=status == "unknown")

        def manual(attempted=False):
            def copied(ticket):
                finish("unknown" if attempted else "manual", copied=bool(
                    ticket and ticket.revision == clipboard_revision()))
            if expected != clipboard_revision():
                return copied(None)
            clipboard_guard.prepare(text, copied, preserve=False, expected=expected)

        if not target or not native.ready(target):
            return manual()
        terminal = isinstance(target, native.TerminalTarget)
        if terminal and re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", text):
            return manual()
        prior = field_text(target)
        if terminal and prior is None:
            return manual()
        try:
            classic = native.classic(target)
        except Exception:
            return manual()
        if classic:
            try:
                if native.insert(text, target) and confirmed(target, prior, text):
                    return finish("ok", target)
            except Exception:
                pass  # A timed-out EM_REPLACESEL might have succeeded.
            return manual(attempted=True)
        if clipboard_revision() != expected:
            return finish("busy")
        deliver_text(target, text, prior, finish, valid=active,
                     deadline=time.monotonic()+2.5, expected=expected)

    def record_result(self, s, text, note, before, ok, copied, blocked, attempted=False):
        total = time.perf_counter() - s.stop
        if ok and s.kind != "sample" and not isinstance(s.target, native.TerminalTarget):
            self.hints.remember(text, s.target)
            if s.target and s.context and s.use_words:
                self.hints.capture_recent(s.target)
            if s.kind == "external" and self.store.get("learn_edits", "1") == "1":
                self.watcher.start(s.target, text, self.hints.rank.lex)
        hint_detail = ""
        if s.cloud and isinstance(s.cloud.params, dict):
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
                    note,
                    "音频有丢帧" if s.overflow else "",
                    delivery if not ok else "",
                    hint_detail,
                ],
            )
        )
        if hasattr(s, "history_id"):
            self.store.finish_record(s.history_id, total, details)
        else:
            self.store.record(s.raw, text, s.size, s.asr, max(0, before-s.stop-s.asr),
                              total, s.source, details)
        self.feedback.setText(
            f"{s.source}    识别 {s.asr:.2f} 秒    共 {total:.2f} 秒   "
            + details
        )
        self.reset()
        if self.stack.currentIndex() == 1:
            self.records()
        if ok:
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
                self.mic_passed = False
            elif s.cloud and reason == s.cloud.error:
                self.cloud_state = ("失败", reason)
                self.connection_info.setText(reason)
                self.connection_info.setStyleSheet(f"color: {RED};")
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
        if self.shutting:
            e.accept()
            return
        self.reset_probe()
        self.test_timer.stop()
        self.stop_mic_test()
        if self.tray.isSystemTrayAvailable():
            e.ignore()
            self.hide()
            self.notice("已收至托盘", 1100)
        else:
            self.quit()

    def stop_inputs(self):
        if self.shutting:
            return
        self.shutting = True
        if hasattr(self, "phone"):
            self.phone.stop.set()
        self.tray.hide()
        if hasattr(self, "floating_mic"):
            self.floating_mic.hide()
        self.bar.hide()
        if self.pointers is not None:
            self.pointers.close()
        key_guard.shutdown()
        clipboard_guard.shutdown()

    def quit(self):
        self.stop_inputs()
        self.reset_probe()
        self.stop_mic_test()
        self.test_timer.stop()
        self.watcher.cancel()
        self.suggestion.hide()
        self.monitor.stop()
        native.unregister()
        native.escape(False)
        if self.session:
            self.session.cancel()
        QApplication.instance().removeNativeEventFilter(self.events)
        QApplication.quit()


def main():
    import ctypes

    if "--phone-dev" in sys.argv:
        phone_mutex = win32event.CreateMutex(None, False, "Local\\VoiceInkPhoneDev")
        if win32api.GetLastError() == 183:
            if "--tray" not in sys.argv:
                hwnd = win32gui.FindWindow(None, "Inko · 手机输入")
                if hwnd:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            return
    if "--phone-dev" in sys.argv:
        # Isolated test mode alongside the installed app. No microphone or key hooks.
        app = QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)
        app.setStyleSheet(CSS)
        tray = QSystemTrayIcon(QIcon(logo()))
        tray.setToolTip("Inko · 手机输入（开发版）")
        menu = QMenu()
        from phone import DEV_PROFILE
        def deliver(value, done, deadline=None):
            phone_input(value, done, guard=tray.pointers, deadline=deadline)
        attach_phone(tray, menu, deliver, DEV_PROFILE)
        menu.addAction("退出手机输入", app.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda why: tray.phone.show() if why == QSystemTrayIcon.Trigger else None)
        app.aboutToQuit.connect(key_guard.shutdown)
        app.aboutToQuit.connect(clipboard_guard.shutdown)
        tray.show()
        tray.phone.show()
        if "--tray" in sys.argv:
            tray.phone.dialog.hide()
        app.exec()
        return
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
        else:
            ctypes.windll.user32.MessageBoxW(None, "Inko 仍在退出或等待 Windows 释放旧实例。"
                "请稍后再试。若持续无法打开，请保存工作后注销并重新登录。", "Inko", 0x40)
        return
    app = QApplication(sys.argv)
    app.setApplicationName("Inko")
    app.setApplicationVersion("0.8.2")
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    app.setQuitOnLastWindowClosed(False)
    win = Main()
    app.aboutToQuit.connect(win.stop_inputs)
    if "--tray" in sys.argv and win.stack.currentIndex() != 4 and win.tray.isSystemTrayAvailable():
        win.winId()
    else:
        win.show()
        if win.stack.currentIndex() == 0:
            win.pad.setFocus()
    app.exec()


if __name__ == "__main__":
    main()
