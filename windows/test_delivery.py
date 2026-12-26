"""Offline Windows dictation lifecycle tests. No network, microphone or system clipboard."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import app
from PySide6.QtTest import QTest


class Delivery(unittest.TestCase):
    def setUp(self):
        self.qt = app.QApplication.instance() or app.QApplication([])
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        path = ctx.enter_context(tempfile.TemporaryDirectory())
        for obj, attr, result in [
            (app.Main, "prepare", None), (app.native, "register", True),
            (app.native, "unregister", None), (app.native, "escape", None),
            (app.sd, "query_devices", []), (app.FloatBar, "show_state", None),
            (app, "spawn", None), (app.native, "classic", False),
        ]:
            ctx.enter_context(patch.object(obj, attr, lambda *args, value=result, **kw: value))
        ctx.enter_context(patch.object(app.sd, "RawInputStream"))
        self.win = app.Main(Path(path), test=True)
        self.win.mode = 1
        self.win.monitor.stop()
        self.win.store.set("learn_edits", "0")
        ctx.callback(self.win.store.db.close)
        ctx.callback(self.win.quit)
        self.target = (101, 102, 103, (7,))
        self.focus = ctx.enter_context(patch.object(app.native, "focus", return_value=self.target))
        self.copy = ctx.enter_context(patch.object(app, "copy_result", return_value=23))
        self.paste = ctx.enter_context(patch.object(app.native, "paste", return_value=True))
        self.revision = ctx.enter_context(patch.object(app, "clipboard_revision", return_value=23))
        ctx.enter_context(patch.object(app.native.win32api, "GetAsyncKeyState", return_value=0))
        ctx.enter_context(patch.object(app, "snapshot_clipboard", return_value=app.QMimeData()))
        self.field = ctx.enter_context(patch.object(app, "field_text", return_value=""))
        self.text = "第一段。\n换窗口后继续说。"

    def stop(self):
        self.win.toggle()
        self.focus.assert_not_called()
        s = self.win.session
        self.assertEqual(s.kind, "external")
        self.assertIsNone(s.target)
        self.win.lastpress = 0
        self.win.toggle()
        self.focus.assert_called_once()
        s.size = 8
        s.raw = self.text
        return s

    def test_recording_limit_settings(self):
        combo = self.win.limit_combo
        self.assertEqual(combo.currentData(), 600)
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], [300, 600, 900, 1800])
        combo.setCurrentIndex(combo.findData(1800))
        self.assertEqual(app.recording_limit(self.win.store), 600)
        self.win.save()
        self.assertEqual(app.recording_limit(self.win.store), 1800)
        for invalid in ("invalid", "0", "99999"):
            self.win.store.set("recording_limit_seconds", invalid)
            self.assertEqual(app.recording_limit(self.win.store), 600)

    def test_auto_stop_uses_limit_at_start(self):
        for seconds in (600, 300, 900, 1800):
            with self.subTest(seconds=seconds):
                if seconds != 600:
                    self.win.store.set("recording_limit_seconds", str(seconds))
                self.win.begin("external")
                s = self.win.session
                s.started = 100
                self.win.store.set("recording_limit_seconds", "300")
                with patch.object(app.time, "perf_counter", return_value=100 + seconds - 0.1):
                    self.win.tick()
                self.assertFalse(s.stop)
                self.focus.assert_not_called()
                with patch.object(app.time, "perf_counter", return_value=100 + seconds):
                    self.win.tick()
                self.assertEqual(s.stop, 100 + seconds)
                self.focus.assert_called_once()
                self.assertEqual(s.target, self.target)
                self.win.cancel()
                self.focus.reset_mock()

    def test_target_at_stop(self):
        s = self.stop()
        self.assertEqual(s.target, self.target)
        self.field.side_effect = ["", self.text]
        with patch.object(app, "restore_clipboard") as restore:
            self.win.complete(s, self.text, "")
            QTest.qWait(300)
            restore.assert_called_once()
        self.paste.assert_called_once_with(self.target, 23)
        self.assertIsNone(self.win.session)
        self.assertEqual(self.win.store.history()[0][3], self.text)

    def test_rich_editor_replaces_empty_node_after_paste(self):
        new = (101, 102, 103, (9,))
        self.focus.return_value = new
        self.field.side_effect = [None, self.text]
        self.assertEqual(app.verified_paste(self.target, "", self.text), new)
        self.paste.assert_not_called()

    def test_no_caret(self):
        self.focus.return_value = None
        self.win.complete(self.stop(), self.text, "")
        self.paste.assert_not_called()
        self.copy.assert_called_once_with(self.text)
        self.assertIn("已复制", self.win.store.history()[0][-1])

    def test_change_after_stop(self):
        s = self.stop()
        self.focus.return_value = (101, 102, 103, (9,))
        self.win.complete(s, self.text, "")
        self.paste.assert_not_called()
        self.copy.assert_called_once_with(self.text)

    def test_half_second_paste_is_confirmed_once(self):
        s = self.stop()
        with patch.object(app, "restore_clipboard") as restore, patch.object(self.win, "notice") as notice:
            self.win.complete(s, self.text, "")
            QTest.qWait(500)
            self.assertIs(self.win.session, s)
            notice.assert_not_called()
            self.field.return_value = self.text
            QTest.qWait(500)
            restore.assert_called_once()
            notice.assert_not_called()
        self.assertIsNone(self.win.session)
        self.paste.assert_called_once()

    def test_no_readback_waits_and_respects_newer_copy(self):
        s = self.stop()
        self.field.return_value = None
        with patch.object(app, "restore_clipboard") as restore, patch.object(self.win, "notice") as notice:
            self.win.complete(s, self.text, "")
            self.revision.return_value = 24
            QTest.qWait(500)
            notice.assert_not_called()
            QTest.qWait(900)
            restore.assert_not_called()
            notice.assert_called_once()
            self.assertIn("历史", notice.call_args.args[0])
            self.assertNotIn("已复制", notice.call_args.args[0])
        self.paste.assert_called_once()
        self.field.assert_called_once()

    def test_unverified_paste_is_never_repeated(self):
        s = self.stop()
        with patch.object(app, "restore_clipboard") as restore:
            self.win.complete(s, self.text, "")
            QTest.qWait(1400)
            restore.assert_not_called()
        self.assertIn("先检查输入框", self.win.store.history()[0][-1])
        self.assertNotIn("Ctrl+V", self.win.store.history()[0][-1])
        self.paste.assert_called_once()
        self.copy.assert_called_once()
        self.assertIn("已复制", self.win.store.history()[0][-1])

    def test_newer_copy_wins(self):
        s = self.stop()
        self.field.side_effect = ["", self.text]
        self.revision.return_value = 24
        with patch.object(app, "QApplication") as qt:
            self.win.complete(s, self.text, "")
            QTest.qWait(300)
            qt.clipboard.assert_not_called()

    def test_failed_clipboard_keeps_history(self):
        self.copy.return_value = None
        self.win.complete(self.stop(), self.text, "")
        self.paste.assert_not_called()
        self.assertEqual(self.win.store.history()[0][3], self.text)
        self.assertIn("仅保存", self.win.store.history()[0][-1])
