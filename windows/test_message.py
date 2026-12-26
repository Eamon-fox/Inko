"""Offline tests. No microphone, desktop input, network, or model initialization."""

import json
import os
from pathlib import Path
import queue
import threading
import tempfile
import time
import unittest
from unittest.mock import patch
from storage import Store
from message_asr import CloudStream, MODEL, suspicious, vocabulary


class Socket:
    def __init__(self, mode="ok"):
        self.queue = queue.Queue()
        self.mode = mode
        self.audio = []
        self.actions = []

    def getstatus(self):
        return 101

    def settimeout(self, seconds):
        self.timeout = seconds

    def send_binary(self, data):
        self.audio.append(data)

    def send(self, data):
        msg = json.loads(data)
        self.actions.append(msg["header"]["action"])
        if msg["header"]["action"] == "run-task":
            self.request = msg["payload"]
            if self.mode == "unexpected":
                self.queue.put(dict(header=dict(event="task-finished")))
            elif self.mode == "denied":
                self.queue.put(dict(header=dict(event="task-failed", error_code="AccessDenied")))
            else:
                self.queue.put(dict(header=dict(event="task-started")))
        elif self.mode == "ok":
            for item in [
                dict(heartbeat=True),
                dict(sentence_id=0, text="partial", sentence_end=False),
                dict(sentence_id=1, text="old", sentence_end=True),
                dict(sentence_id=0, text="  你好\n", sentence_end=True),
                dict(sentence_id=1, text="\n迪普西克  ", sentence_end=True),
            ]:
                self.queue.put(
                    dict(
                        header=dict(event="result-generated"),
                        payload=dict(output=dict(sentence=item)),
                    )
                )
            self.queue.put(
                dict(
                    header=dict(event="task-finished"),
                    payload=dict(usage=dict(duration=2)),
                )
            )

    def recv(self):
        return json.dumps(self.queue.get(timeout=2))

    def shutdown(self):
        self.queue.put(None)

    def close(self, timeout):
        pass


class MessageTests(unittest.TestCase):
    def test_protocol(self):
        fake = Socket()
        stream = CloudStream("fake", [("DeepSeek", "迪普西克")], False, connector=lambda *a, **k: fake)
        stream.audio.put(b"a")
        stream.audio.put(b"b")
        self.assertEqual(stream.finish(2), "  你好\n\n迪普西克  ")
        self.assertEqual(fake.request["model"], MODEL)
        self.assertEqual(fake.request["parameters"]["vocabulary"], {"DeepSeek": 4})
        self.assertFalse(fake.request["parameters"]["disfluency_removal_enabled"])
        self.assertEqual(fake.audio, [b"a", b"b"])
        self.assertEqual(stream.usage["duration"], 2)
        self.assertEqual(stream.key, "")

    def test_switch_model_only_changes_model(self):
        baseline, custom = Socket(), Socket()
        model = "Example-ASR_v2.1-message"
        for fake, options in [(baseline, {}), (custom, {"model": model})]:
            stream = CloudStream("fake", {"Example": 4}, False, connector=lambda *a, **k: fake, **options)
            stream.finish(2)
        self.assertEqual(baseline.request["model"], "qwen-audio-3.1-asr-flash-message")
        self.assertEqual(custom.request, dict(baseline.request, model=model))

    def test_connection_checks_task_start_without_audio(self):
        for mode in ("ok", "denied", "unexpected"):
            fake = Socket(mode)
            stream = CloudStream("fake", {"Private": 4}, model="Example", probe_only=True,
                                 connector=lambda *a, **k: fake)
            self.assertTrue(stream.done.wait(2))
            self.assertEqual(stream.ok, mode == "ok")
            self.assertEqual(fake.actions, ["run-task"])
            self.assertEqual(fake.request["model"], "Example")
            self.assertNotIn("vocabulary", fake.request["parameters"])
            self.assertEqual(fake.audio, [])
            self.assertEqual(stream.key, "")
            if mode == "denied":
                self.assertIn("权限", stream.error)

    def test_connection_redacts_errors(self):
        import websocket
        for status, hint in [(401, "密钥"), (403, "权限"), (429, "频繁")]:
            def deny(*args, **kwargs):
                raise websocket.WebSocketBadStatusException("private", status)
            stream = CloudStream("fake", probe_only=True, connector=deny)
            self.assertTrue(stream.done.wait(2))
            self.assertFalse(stream.ok)
            self.assertIn(hint, stream.error)
            self.assertNotIn("private", stream.error)

    def test_stop(self):
        for mode, reason in [("denied", "权限"), ("hang", "超时"), ("cancel", "")]:
            fake = Socket(mode)
            stream = CloudStream("fake", connector=lambda *a, **k: fake)
            if mode == "cancel":
                stream.cancel()
            with self.assertRaisesRegex(RuntimeError, reason):
                stream.finish(0.04 if mode == "hang" else 2)
            self.assertTrue(stream.abort.is_set())

    def test_words(self):
        self.assertEqual(
            vocabulary([("config.yaml", "config 点 yaml"), ("34", ""), ("no\nline", "")]),
            {"config.yaml": 4},
        )
        with tempfile.TemporaryDirectory() as tmp:
            db = Store(Path(tmp))
            self.assertIn(("DeepSeek", ""), db.words())
            db.word("DeepSeek", "自定义")
            with db.db:
                db.db.execute("DELETE FROM settings WHERE k='message_terms_v1'")
            db.db.close()
            db = Store(Path(tmp))
            self.assertIn(("DeepSeek", "自定义"), db.words())
            db.remove("DeepSeek")
            db.db.close()
            db = Store(Path(tmp))
            self.assertNotIn("DeepSeek", dict(db.words()))
            db.db.close()

    def test_guard(self):
        text = "先别改代码。" * 18 + "最后，解释原因。"
        self.assertTrue(suspicious("iPhone " * 55, 13.5))
        self.assertFalse(suspicious(text, 25))

    def test_multiline_native(self):
        import engine
        import native
        import win32gui as w, win32con as c

        h = w.CreateWindow("Edit", "", c.WS_POPUP | c.ES_MULTILINE, 0, 0, 300, 80, 0, 0, 0, None)
        target = (h, h, 0, ())
        try:
            with (
                patch.object(native, "focus", return_value=target),
                patch.object(native.win32api, "GetAsyncKeyState", return_value=0),
                patch.object(native.user, "SendInput") as send,
            ):
                value = "  第一行\n\n第二行\r\n\t代码  "
                self.assertTrue(native.insert(value, target))
                self.assertEqual(w.GetWindowText(h), value)
                send.assert_not_called()
        finally:
            w.DestroyWindow(h)

    def test_app(self):
        with patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"):
            import app

            qt = app.QApplication.instance() or app.QApplication([])
            self.assertEqual(qt.platformName(), "offscreen")
            for font in ("msyh.ttc", "msyhbd.ttc"):
                app.QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / font))
            qt.setStyle("Fusion")
            qt.setStyleSheet(app.CSS)
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.object(app.Main, "prepare", lambda self: None),
                patch.object(app.native, "register", return_value=True),
                patch.object(app.native, "escape"),
                patch.object(app.native, "unregister"),
                patch.object(app.sd, "query_devices", return_value=[]),
                patch.object(app.FloatBar, "message", lambda *args: None),
                patch.object(app, "CloudStream") as cloud,
                patch.object(app.Whisper, "recognize", return_value="本机原文") as cpu,
                patch.object(app.LocalWriter, "chat") as llm,
            ):
                win = app.Main(Path(tmp), test=True)
                try:
                    win.show()
                    bar = win.bar
                    bar.listen(0.25)
                    self.assertTrue(bar.windowFlags() & app.Qt.WindowDoesNotAcceptFocus)
                    self.assertTrue(bar.windowFlags() & app.Qt.WindowTransparentForInput)
                    self.assertEqual((bar.state, bar.end_span, bar.text), ("listening", 84, ""))
                    bar.advance()
                    self.assertGreater(max(bar.levels), 0)
                    bar.busy()
                    self.assertEqual((bar.state, bar.text), ("busy", ""))
                    bar.show_state("done")
                    bar.listen(0)
                    self.assertEqual(bar.state, "listening")
                    self.assertFalse(any(bar.levels))
                    bar.hide()
                    self.assertFalse(bar.frames.isActive())
                    win.to_cloud()
                    qt.processEvents()
                    if os.getenv("VOICEINK_PREVIEW"):
                        win.grab().save("cloud-settings.png")
                    win.save()
                    self.assertNotEqual(win.mode, 2)
                    win.secret.setText("sk-" + "x" * 20)
                    win.save()
                    self.assertEqual(win.mode, 2)
                    self.assertFalse(win.secret.text())
                    win.switch(0)

                    def run(action=None):
                        win.sample()
                        if action:
                            action()
                        end = time.monotonic() + 3
                        while win.session and time.monotonic() < end:
                            qt.processEvents()
                            time.sleep(0.01)
                        self.assertIsNone(win.session)
                        return win.store.history()[0]

                    win.store.word("DeepSeek", "迪普西克")
                    win.store.word("PPT", "")
                    win.store.word("timeout", "time out")
                    win.hints.reset(app.recent_model(win.store))
                    win.hints.rank.observe("DeepSeek", time.time(), True)
                    win.hints.rank.refresh()
                    win.switch(2)
                    self.assertIn("每次发送", win.word_count.text())
                    win.switch(0)
                    stream = cloud.return_value
                    stream.finish.return_value = (
                        "迪普西克，ppt.py，time out 还有 deepseek。" + "请先检查当前项目的代码。" * 9
                    )
                    row = run()
                    self.assertEqual(row[2], stream.finish.return_value)
                    self.assertEqual(row[3], stream.finish.return_value)
                    self.assertEqual(win.pad.toPlainText(), row[3])
                    cpu.assert_not_called()
                    self.assertEqual(cloud.call_args.args[1](), {"DeepSeek": 4})
                    stream.finish.return_value = "iPhone " * 55
                    self.assertIn("未写入", run()[-1])
                    self.assertEqual(win.pad.toPlainText(), row[3])
                    win.pad.clear()
                    stream.finish.return_value = "  原文。\n\n最后，保留  空格。  "
                    self.assertEqual(run()[3], stream.finish.return_value)
                    self.assertEqual(win.pad.toPlainText(), stream.finish.return_value)
                    stream.finish.side_effect = RuntimeError()
                    stream.error = "连接失败"
                    self.assertEqual(run()[3], "本机原文")
                    cpu.assert_called_once()
                    release = threading.Event()
                    stream.cancel.side_effect = release.set
                    stream.finish.side_effect = lambda: "迟到的成稿" if release.wait(2) else ""
                    skipped = run(win.toggle)
                    self.assertEqual(skipped[3], "本机原文")
                    self.assertIn("已切换本机", skipped[-1])
                    release.clear()
                    count = len(win.store.history())
                    run(win.cancel)
                    qt.processEvents()
                    self.assertEqual(len(win.store.history()), count)
                    llm.assert_not_called()
                    win.models.setCurrentIndex(1)
                    win.save()
                    win.forget()
                    self.assertEqual(win.store.get("key"), "")
                finally:
                    win.quit()
                    win.store.db.close()


if __name__ == "__main__":
    unittest.main()
