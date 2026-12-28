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

PROFILE = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkDev" / "phone.dat"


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
    if body == {"voice": "authorize"}:
        return body
    if "voice" in body:
        if set(body) != {"voice", "text"} or not isinstance(body["voice"], str):
            raise ValueError()
        if not isinstance(body["text"], str) or not 0 < len(body["text"]) <= 4096 or "\0" in body["text"]:
            raise ValueError()
        return body
    if "pointer" in body:
        if set(body) != {"pointer", "x", "y"} or body["pointer"] not in ("move", "scroll", "left", "right"):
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
        self.deliver = deliver
        self.incoming.connect(self.handle)
        self.changed.connect(self.render)
        self.dialog = None
        self.start()

    def start(self):
        self.dictation = None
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
                    if result.startswith("voice:"):
                        ack["voice"] = hashlib.sha256(result[6:].encode()).hexdigest()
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
            elif isinstance(value, dict) and "voice" in value:
                self.voice(value, reply.put)
            else:
                self.deliver(value, reply.put)
        except Exception:
            if reply.empty():
                reply.put("unknown")

    def voice(self, value, done):
        import native

        if value == {"voice": "authorize"}:
            ticket = secrets.token_hex(32)
            self.dictation = (ticket, native.focus(), time.monotonic() + 60)
            return done("voice:" + ticket)
        current = self.dictation
        if not current or current[0] != value["voice"]:
            return done("expired")
        self.dictation = None
        if not current[1] or time.monotonic() > current[2]:
            return done("focus")
        return self.deliver({"expected": current[1], "text": value["text"]}, done)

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
