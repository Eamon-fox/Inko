"""First launch, key setup, diagnostics, trial, restart and upgrades. No network or user data."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import app
from test_message import Socket


class FirstRun(unittest.TestCase):
    def setUp(self):
        self.qt = app.QApplication.instance() or app.QApplication([])
        self.qt.setStyle("Fusion")
        self.qt.setStyleSheet(app.CSS)
        self.qt.setQuitOnLastWindowClosed(False)
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        self.folder = Path(ctx.enter_context(TemporaryDirectory()))
        for name in ("register", "unregister", "escape"):
            ctx.enter_context(patch.object(app.native, name, return_value=True))
        ctx.enter_context(patch.object(app.sd, "query_devices", return_value=[]))
        self.mic = ctx.enter_context(patch.object(app.sd, "RawInputStream"))
        self.socket = ctx.enter_context(patch("message_asr.websocket.create_connection"))
        self.key = "sk-" + "x" * 24

    def launch(self):
        win = app.Main(self.folder, test=True)
        win.monitor.stop()
        win.show()
        self.qt.processEvents()
        return win

    def close(self, win):
        win.quit()
        win.close()
        win.store.db.close()

    def wait(self, condition):
        end = time.monotonic() + 4
        while not condition() and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def test_new_user(self):
        w = self.launch()
        try:
            self.assertEqual(w.stack.currentIndex(), 4)
            self.assertEqual(w.hot, "右 Alt")
            self.assertTrue(w.secret.isVisible())
            self.assertTrue(w.model_row.isHidden())
            self.assertIn("0 / 3", w.summary.text())
            w.guide_finish.click()
            w.switch(0)
            w.record.click()
            self.assertEqual(w.stack.currentIndex(), 4)
            self.mic.assert_not_called()
            self.socket.assert_not_called()
            w.secret.setText(self.key)
            self.socket.return_value = denied = Socket("denied")
            w.connection_btn.click()
            self.wait(lambda: not w.probe)
            self.assertEqual(w.check_states["百炼连接"].text(), "失败")
            self.assertFalse(denied.audio)
            w.guide_finish.click()
            self.assertFalse(w.configured)
            self.assertFalse(w.store.get("key"))
            self.socket.return_value = probe = Socket()
            w.run_checks.click()
            self.assertTrue(w.test_timer.isActive())
            w.handle_hotkey()
            self.mic.call_args.kwargs["callback"](b"\x01" * 2560, 1280, None, None)
            self.wait(lambda: not w.probe and not w.mic_test)
            self.assertIn("3 / 3", w.summary.text())
            self.assertFalse(probe.audio)
            self.assertIsNone(w.session)
            w.guide_finish.click()
            self.assertEqual(w.stack.currentIndex(), 0)
            self.assertEqual(w.store.get("key"), self.key)
            self.socket.return_value = trial = Socket()
            w.demo.click()
            self.wait(lambda: not w.session)
            self.assertTrue(trial.audio)
            self.assertEqual(w.pad.toPlainText(), "  你好\n\n迪普西克  ")
            self.assertEqual(len(w.store.history()), 1)
            w.switch(4)
            self.assertIn("3 / 3", w.summary.text())
            w.switch(1)
            w.switch(2)
            w.switch(3)
            self.assertTrue(w.secret.isVisible())
            self.assertFalse(w.secret.text())
            self.assertNotIn(self.key, w.secret.placeholderText())
            w.combo.setCurrentText("右 Ctrl")
            w.save()
        finally:
            self.close(w)
        w = self.launch()
        try:
            self.assertEqual(w.stack.currentIndex(), 0)
            self.assertEqual(w.hot, "右 Ctrl")
            self.assertEqual(len(w.store.history()), 1)
            w.forget()
            self.assertFalse(w.configured)
            self.assertEqual(w.stack.currentIndex(), 4)
            self.assertFalse(w.store.get("key"))
        finally:
            self.close(w)

    def test_muted_microphone_and_missing_key(self):
        w = self.launch()
        try:
            w.run_checks.click()
            self.mic.call_args.kwargs["callback"](bytes(2560), 1280, None, None)
            w.finish_mic_test()
            w.test_timer.stop()
            w.test_timeout()
            self.assertIn("0 / 3", w.summary.text())
            self.assertTrue(all(b.text() == "失败" for b in w.check_states.values()))
            self.assertIn("静音", w.check_labels["麦克风"].text())
            self.assertIn("密钥", w.check_labels["百炼连接"].text())
            self.assertIn("右 Alt", w.check_labels["全局口述键"].text())
            self.socket.assert_not_called()
        finally:
            self.close(w)

    def test_upgrade_requires_consent(self):
        store = app.Store(self.folder)
        store.set("mode", "0")
        store.set("key", self.key)
        store.set("hot", "F8")
        store.db.close()
        w = self.launch()
        try:
            self.assertFalse(w.configured)
            w.switch(0)
            w.begin("external")
            self.socket.assert_not_called()
            self.mic.assert_not_called()
            self.assertEqual(w.hot, "F8")
            w.guide_finish.click()
            self.assertTrue(w.configured)
            self.assertFalse(w.store.get("mode"))
        finally:
            self.close(w)
