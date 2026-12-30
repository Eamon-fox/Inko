"""Offline integration tests for a stalled input helper. Never use the desktop."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from contextlib import ExitStack
from pathlib import Path
from queue import Queue
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import app
import phone
from pointer_guard import BoundedWorker, PointerGuard
from PySide6.QtTest import QTest


class StallRecovery(unittest.TestCase):
    def setUp(self):
        self.qt = app.QApplication.instance() or app.QApplication([])
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.path = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.target = (101, 102, 103, (7,))
        self.revision = 40
        self.field = ""
        self.board = "original"
        self.actions = []
        self.pending = []
        self.key_result = "pressed"
        for obj, name, value in (
            (app.native, "register", True), (app.native, "unregister", None),
            (app.native, "escape", None), (app.sd, "query_devices", []),
            (app.FloatBar, "show_state", None), (app, "spawn", None),
            (app.native, "classic", False), (app.native.win32api, "GetAsyncKeyState", 0),
        ):
            self.stack.enter_context(patch.object(obj, name, lambda *a, v=value, **kw: v))
        self.mock(app.sd, "RawInputStream")
        self.mock(app, "CloudStream")
        user = self.mock(app.native, "user")
        user.GetForegroundWindow.return_value = self.target[0]
        user.GetClipboardSequenceNumber.side_effect = lambda: self.revision
        self.focus = self.mock(app.native, "focus", return_value=self.target)
        self.mock(app, "field_text", side_effect=lambda target: self.field)
        self.mock(app, "clipboard_revision", side_effect=lambda: self.revision)
        self.real_submit = app.key_guard.submit
        self.keys = self.mock(app.key_guard, "submit", side_effect=self.key)
        self.mock(app.clipboard_guard, "restore", side_effect=self.restore)
        self.mock(app.clipboard_guard, "discard")
        self.win = app.Main(self.path, test=True)
        self.stack.callback(self.win.store.db.close)
        self.stack.callback(self.win.quit)
        self.win.monitor.stop()
        self.win.configured = True
        self.win.store.set("key", "sk-" + "x"*20)
        for setting in ("learn_edits", "window_hints", "use_words"):
            self.win.store.set(setting, "0")
        self.win.switch(0)
        self.receiver = SimpleNamespace(deliver=self.win.receive_phone)
        self.stop = Event()

    def mock(self, obj, name, **kw):
        return self.stack.enter_context(patch.object(obj, name, **kw))

    def phone(self, value, seconds=2):
        reply = Queue()
        phone.Phone.handle(self.receiver, (self.stop, time.monotonic()+seconds, value, reply))
        return reply

    def dictate(self, text):
        for state in ("listening", "busy"):
            self.win.lastpress = 0
            self.win.handle_hotkey()
            self.assertEqual(self.win.mic_state(), state)
        session = self.win.session
        session.size = 8
        session.raw = text
        self.win.receive(session, "done", (text, ""))

    def history(self):
        return [row[3] for row in reversed(self.win.store.history())]

    def key(self, target, action, value, done, **kw):
        self.actions.append((target, action, value))
        if self.key_result == "pressed":
            self.field += value if action == "unicode" else self.board
        app.QTimer.singleShot(0, lambda: done(self.key_result))

    def restore(self, ticket, done=None):
        ok = self.revision == ticket.revision
        if ok:
            self.revision += 1
            self.board = "original"
        if done:
            app.QTimer.singleShot(0, lambda: done(ok))

    def hold_clipboard(self, text, done, **kw):
        self.pending.append((text, done))

    def finish_clipboard(self):
        self.board, done = self.pending.pop(0)
        self.revision += 1
        done(SimpleNamespace(revision=self.revision))

    def wait(self, condition, seconds=3):
        until = time.monotonic()+seconds
        while not condition() and time.monotonic() < until:
            QTest.qWait(10)
        self.assertTrue(condition(), "Qt callback did not complete in time")

    def test_duplicate_completion_is_ignored(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("只写一次")
        self.win.receive(self.win.session, "done", ("只写一次", ""))
        self.assertEqual(len(self.pending), 1)
        self.finish_clipboard()
        self.wait(lambda: not self.win.session)
        self.assertEqual(self.history(), ["只写一次"])
        self.assertEqual(len(self.actions), 1)

    def test_late_clipboard_when_focus_changes(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("保留这条口述")
        self.focus.return_value = (101, 102, 103, (8,))
        self.finish_clipboard()
        self.wait(lambda: not self.win.session)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.history(), ["保留这条口述"])

    def test_quit_during_prepare_preserves_history_and_rejects_late_input(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("退出前的识别结果")
        self.assertEqual(len(self.pending), 1)
        self.win.quit()
        # Simulate a queued signal arriving after shutdown has started.
        self.finish_clipboard()
        QTest.qWait(30)
        self.assertEqual(self.actions, [])
        reopened = app.Store(self.path)
        self.stack.callback(reopened.db.close)
        self.assertEqual([row[3] for row in reopened.history()], ["退出前的识别结果"])

    def test_replaced_clipboard_is_not_used_for_fallback(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("不覆盖新复制")
        self.revision += 1
        self.pending.pop()[1](None)
        self.wait(lambda: not self.win.session)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.history(), ["不覆盖新复制"])

    def test_unknown_paste_no_retry(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.key_result = "unknown"
        self.dictate("只投递一次")
        self.finish_clipboard()
        self.wait(lambda: not self.win.session)
        self.assertEqual(self.actions, [(self.target, "paste", 41)])
        self.assertEqual(self.history(), ["只投递一次"])

    def test_new_copy_while_waiting_for_readback(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("等待回读")
        self.finish_clipboard()
        self.wait(lambda: bool(self.actions))
        self.board = "new copy"
        self.revision += 1
        self.wait(lambda: not self.win.session)
        self.assertEqual(self.board, "new copy")
        self.assertEqual(self.actions, [(self.target, "paste", 41)])
        self.assertEqual(self.history(), ["等待回读"])

    def test_fallback_never_types_control_characters(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        for text in ("第一行\n第二行", "甲\t乙"):
            self.dictate(text)
            self.pending.pop()[1](None)
            self.wait(lambda: not self.win.session)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.history(), ["第一行\n第二行", "甲\t乙"])

    def test_expired_phone_draft_is_never_submitted(self):
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        reply = self.phone("已过期草稿", seconds=.08)
        self.assertTrue(reply.empty())
        QTest.qWait(120)
        self.finish_clipboard()
        self.wait(lambda: not reply.empty())
        self.assertNotEqual(reply.get_nowait(), "ok")
        self.assertTrue(reply.empty())
        self.assertEqual(self.actions, [])

    def stuck_worker(self, kind):
        marker = self.path / "started"
        command = [sys.executable, "-B", "-u", "-c", """
from pointer_guard import serve
from pathlib import Path
import sys, time
def stuck(value, deadline):
    Path(sys.argv[1]).write_text(value["pointer"] if isinstance(value, dict) else value[2])
    time.sleep(10)
    return "unknown"
serve(stuck)
""", str(marker)]
        worker = kind(self.win, command=command, timeout=1.2)
        self.stack.callback(worker.close)
        return worker, marker

    def test_stalled_paste_has_one_submission_and_one_history_entry(self):
        worker, marker = self.stuck_worker(BoundedWorker)
        self.stack.enter_context(patch.object(app.key_guard, "_worker", worker))
        self.keys.side_effect = self.real_submit
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        self.dictate("粘贴阻塞")
        self.finish_clipboard()
        self.wait(lambda: not self.win.session, 4)
        self.assertEqual(marker.read_text(), "paste")
        self.keys.assert_called_once()
        self.assertEqual(self.history(), ["粘贴阻塞"])

    def test_blocked_pointer_still_accepts_phone_and_dictation(self):
        worker, marker = self.stuck_worker(PointerGuard)
        self.stack.enter_context(patch.object(self.win, "pointers", worker))
        self.mock(app.clipboard_guard, "prepare", side_effect=self.hold_clipboard)
        reply = self.phone(dict(pointer="move", x=1, y=0))
        self.wait(marker.exists)
        self.assertTrue(reply.empty())
        for n in range(2):
            sent = self.phone(f"手机{n}")
            self.finish_clipboard()
            self.wait(lambda: not sent.empty())
            self.assertEqual(sent.get_nowait(), "ok")
            self.dictate(f"口述{n}")
            self.finish_clipboard()
            self.wait(lambda: not self.win.session)
            self.assertTrue(reply.empty())
        self.wait(lambda: not reply.empty())
        self.assertEqual(reply.get_nowait(), "unknown")
        self.assertTrue(reply.empty())
        self.assertEqual(self.field, "手机0口述0手机1口述1")
        self.assertEqual(self.history(), ["口述0", "口述1"])
        self.assertEqual(len(self.actions), 4)

    def test_clipboard_watchdog_recovers_repeatedly(self):
        guard = app.clipboard_guard
        self.stack.enter_context(patch.object(guard, "TIMEOUT_MS", 250))
        worker = self.mock(guard, "_command", return_value=[
            sys.executable, "-B", "-u", "-c", "import time; time.sleep(10)"])
        beat = app.QTimer()
        ticks = []
        beat.timeout.connect(lambda: ticks.append(time.monotonic()))
        beat.start(15)
        self.stack.callback(beat.stop)
        for text in ("一轮", "二轮", "三轮"):
            ticks.clear()
            self.dictate(text)
            self.assertIsNotNone(self.win.session)
            self.wait(lambda: not self.win.session)
            self.assertGreater(len(ticks), 2)
        self.assertEqual(worker.call_count, 3)
        self.assertEqual(self.actions, [(self.target, "unicode", text) for text in ("一轮", "二轮", "三轮")])
        self.assertEqual(self.history(), ["一轮", "二轮", "三轮"])
