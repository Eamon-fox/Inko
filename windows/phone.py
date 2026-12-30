"""Opt-in single phone receiver. The relay never gets the pairing key."""
import base64
import hashlib
import json
import os
import queue
import secrets
import threading
import time
from pathlib import Path

import requests
import win32crypt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PySide6.QtCore import QObject, Signal, QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

PROFILE = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkLab" / "phone.dat"
DEV_PROFILE = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkDev" / "phone.dat"


def store(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".new")
    temp.write_bytes(win32crypt.CryptProtectData(json.dumps(config).encode(), "Inko", None, None, None, 1))
    os.replace(temp, path)


def read(path):
    return json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])


def receive(key, challenge, packet, paired, deadline):
    data = base64.b64decode(packet, validate=True)
    plain = AESGCM(key).decrypt(data[:12], data[12:], ("in:"+challenge).encode())
    body = json.loads(plain)
    # The phone clock can differ by minutes. One nonce per bounded poll,
    # with the entire request lifetime measured on this desktop.
    if time.monotonic() > deadline:
        return None
    if not paired:
        new = bytes.fromhex(body["pair"])
        if len(new) != 32:
            raise ValueError()
        return new
    if set(body) in ({"preview"}, {"preview", "learning"}):
        if not isinstance(body["preview"], str) or len(body["preview"]) > 350:
            raise ValueError()
        return body
    if "taps" in body:
        taps, run = body["taps"], body.get("run")
        if (set(body) - {"run", "taps", "practice"} or not isinstance(run, str)
                or len(run) != 32 or any(c not in "0123456789abcdef" for c in run)
                or not isinstance(taps, list) or not 1 <= len(taps) <= 27):
            raise ValueError()
        for tap in taps:
            if (not isinstance(tap, dict) or set(tap) != {"x", "y", "key", "goal"}
                    or any(type(tap[k]) not in (int, float) or not 0 <= tap[k] < 1 for k in ("x","y"))
                    or any(type(tap[k]) is not int or not 1 <= tap[k] <= 9 for k in ("key","goal"))):
                raise ValueError()
        if "practice" not in body:
            return body
    if "practice" in body:
        values = body["practice"]
        if (("taps" not in body and set(body) != {"practice"}) or not isinstance(values, list) or len(values) != 4
                or any(type(n) is not int or not 0 <= n <= limit
                       for n, limit in zip(values, (27, 9, 9, 27)))):
            raise ValueError()
        return body
    if "voice" in body:
        raise ValueError("Unsupported phone command")
    if "pointer" in body:
        if set(body) != {"pointer", "x", "y"} or body["pointer"] not in (
                "move", "scroll", "left", "right", "down", "drag", "up",
                "tasks", "desktop", "nextWindow", "prevWindow", "recentWindow"):
            raise ValueError()
        if body["pointer"] not in ("move", "drag", "scroll") and (body["x"] or body["y"]):
            raise ValueError()
        if any(type(body[k]) is not int or abs(body[k]) > 4096 for k in ("x", "y")):
            raise ValueError()
        return body
    if "key" in body:
        if set(body) != {"key"} or not isinstance(body["key"], str):
            raise ValueError()
        return body
    text = body["text"]
    if not isinstance(text, str) or not text.strip() or "\0" in text or len(text.encode()) > 32000:
        raise ValueError()
    return text


class Phone(QObject):
    incoming = Signal(object)
    changed = Signal()

    def __init__(self, parent, deliver, path=PROFILE):
        super().__init__(parent)
        self.path = path
        self.config = read(path)
        if (not self.config["url"].startswith("https://") or not self.config["url"].endswith("/")
                or len(self.config["token"]) < 40 or len(bytes.fromhex(self.config["key"])) != 32
                or not isinstance(self.config["paired"], bool)):
            raise ValueError("Invalid phone profile")
        self.deliver = deliver
        self.incoming.connect(self.handle)
        self.changed.connect(self.render)
        self.dialog = None
        self.coach = None
        self.candidates = None
        self.start()

    def start(self):
        self.stop = threading.Event()
        threading.Thread(target=self.listen, args=(self.config.copy(), self.stop), daemon=True).start()

    def listen(self, config, stop):
        with requests.Session() as session:
            session.trust_env = False
            session.headers["X-Desktop"] = config["token"]
            def post(op, data):
                r = session.post(config["url"]+op, json=data, timeout=(5, 30), allow_redirects=False)
                r.raise_for_status()
                return r.json()

            while not stop.is_set():
                try:
                    key = bytes.fromhex(config["key"])
                    challenge = secrets.token_hex(16)
                    target = dict(room=hashlib.sha256(key).hexdigest(), challenge=challenge)
                    deadline = time.monotonic() + 6
                    packet = post("listen", target)
                    if not packet or stop.is_set():
                        continue
                    value = receive(key, challenge, packet, config["paired"], deadline)
                    result = "expired"
                    if value is not None:
                        reply = queue.Queue()
                        self.incoming.emit((stop, min(deadline, time.monotonic()+2), value, reply))
                        result = reply.get(timeout=5)
                        if result == "paired":
                            config.update(key=value.hex(), paired=True)
                    iv = os.urandom(12)
                    cipher = AESGCM(key).encrypt(iv, result.encode(), ("out:"+challenge).encode())
                    ack = dict(target, packet=base64.b64encode(iv+cipher).decode())
                    post("ack", ack)
                except Exception:
                    # Do not log credentials, plaintext or remote responses. Never retry input.
                    stop.wait(2)

    def handle(self, request):
        stop, deadline, value, reply = request
        if stop.is_set() or time.monotonic() > deadline:
            reply.put("expired")
            return
        try:
            if isinstance(value, bytes):
                config = dict(self.config, key=value.hex(), paired=True)
                store(self.path, config)
                self.config = config
                reply.put("paired")
                self.changed.emit()
            elif isinstance(value, dict) and "preview" in value:
                self.preview(value["preview"])
                if "learning" in value:
                    import touch_learning
                    reply.put(touch_learning.exchange(self.path.parent, self.config["key"], value["learning"]))
                else:
                    reply.put("shown")
            elif isinstance(value, dict) and ("practice" in value or "taps" in value):
                scores = None
                if "taps" in value:
                    path = self.path.parent / "practice" / (value["run"] + ".dat")
                    record = {"taps": value["taps"], "updated": time.time()}
                    baseline = path.parent / "calibration.bin"
                    if baseline.exists():
                        from touch_compare import compare
                        record.update(compare(value["taps"], read(baseline)))
                        scores = record["hits"]
                    if not path.exists() or len(read(path)["taps"]) < len(value["taps"]):
                        store(path, record)
                if "practice" in value:
                    self.practice(*value["practice"], scores=scores)
                if scores and value.get("practice", [0])[0] == 27:
                    reply.put("practice:" + json.dumps(scores))
                else:
                    reply.put("practice")
            else:
                self.deliver(value, reply.put, deadline=deadline)
        except Exception:
            if reply.empty():
                reply.put("unknown")

    def preview(self, text):
        if self.candidates is None:
            panel = self.candidates = QLabel()
            panel.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
            panel.setAttribute(Qt.WA_ShowWithoutActivating)
            panel.setTextFormat(Qt.PlainText)
            panel.setAlignment(Qt.AlignCenter)
            panel.setStyleSheet("background:#1c1c20;color:#ffceae;padding:13px;font-size:20px")
            self.preview_timer = QTimer(panel)
            self.preview_timer.setSingleShot(True)
            self.preview_timer.timeout.connect(panel.hide)
        panel = self.candidates
        if not text:
            panel.hide()
            return
        area = panel.screen().availableGeometry()
        panel.setFixedSize(min(830, area.width()-20), 106)
        panel.move(area.center().x()-panel.width()//2, area.top()+30)
        panel.setText(text)
        panel.show()
        self.preview_timer.start(5500)

    def practice(self, count, goal, previous, hits, scores=None):
        if self.coach is None:
            panel = self.coach = QLabel()
            panel.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                                 | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
            panel.setAttribute(Qt.WA_ShowWithoutActivating)
            panel.setAlignment(Qt.AlignCenter)
            panel.setStyleSheet("background:#18191d;color:#f5f5f5;padding:18px;font-size:17px")
            panel.setFixedSize(390, 214)
            self.dismiss = QTimer(panel)
            self.dismiss.setSingleShot(True)
            self.dismiss.timeout.connect(panel.hide)
        panel = self.coach
        if not goal and not count:
            panel.hide()
            return
        title = f"盲打练习　{count+1} / 27" if goal else "盲打完成"
        main = str(goal) if goal else f"{hits} / {count}"
        hint = f"上次按到 {previous}　·　命中 {hits} 次" if previous else "只看电脑，在手机上点数字"
        panel.setText(f"{title}<br><span style='color:#ffab85;font-size:68px'>{main}</span><br>"
                      + (hint if goal else "在手机上查看触点分布"))
        if not goal and scores:
            rows = [f"{label}　<b style='color:#ffab85'>{score} / {count}</b>"
                    for label, score in zip(("等分布局", "固定校准", "动态校准", "相对位移"), scores)]
            panel.setText("混合握姿 · 命中数<br><br>" + "<br>".join(rows))
        area = panel.screen().availableGeometry()
        panel.move(area.center().x()-195, area.center().y()-107)
        panel.show()
        self.dismiss.start(45000 if goal else 20000)

    def revoke(self):
        config = dict(self.config, key=secrets.token_hex(32), paired=False)
        store(self.path, config)
        self.stop.set()
        self.config = config
        self.start()
        self.render()

    def show(self):
        if self.dialog is None:
            self.dialog = QDialog()
            self.dialog.setWindowTitle("Inko · 手机输入")
            layout = QVBoxLayout(self.dialog)
            layout.setContentsMargins(28, 24, 28, 24)
            self.title = QLabel()
            self.image = QLabel()
            self.help = QLabel()
            for widget in (self.title, self.image, self.help):
                widget.setAlignment(Qt.AlignCenter)
                layout.addWidget(widget)
            self.button = QPushButton()
            self.button.clicked.connect(self.revoke)
            layout.addWidget(self.button)
        self.render()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def render(self):
        if self.dialog is None:
            return
        paired = self.config["paired"]
        self.title.setText("已配对 · 手机输入" if paired else "用 iPhone 相机扫码配对")
        self.image.clear()
        self.image.setVisible(not paired)
        if not paired:
            import qrcode
            matrix = qrcode.QRCode(border=4)
            matrix.add_data(self.config["url"]+"#"+self.config["key"])
            pixels = matrix.get_matrix()
            n = len(pixels)
            image = QImage(n, n, QImage.Format_RGB32)
            for y, row in enumerate(pixels):
                for x, dark in enumerate(row):
                    image.setPixel(x, y, 0xff000000 if dark else 0xffffffff)
            self.image.setPixmap(QPixmap.fromImage(image.scaled(n*6, n*6)))
        self.help.setText("在电脑点选输入框，再在手机点「输入」。" if paired else
                          "二维码仅供本人使用。配对后自动失效。\n关闭窗口后，可从托盘重新打开。")
        self.button.setText("解除配对" if paired else "更换二维码")
        QTimer.singleShot(0, self.dialog.adjustSize)
