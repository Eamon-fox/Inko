"""Offline Windows dictation lifecycle tests. No network, microphone or system clipboard."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch, Mock
import app
from PySide6.QtTest import QTest


class Delivery(unittest.TestCase):
    def setUp(self):
        self.qt = app.QApplication.instance() or app.QApplication([])
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        path = ctx.enter_context(tempfile.TemporaryDirectory())
        for obj, attr, result in [
            (app.native, "register", True),
            (app.native, "unregister", None), (app.native, "escape", None),
            (app.sd, "query_devices", []), (app.FloatBar, "show_state", None),
            (app, "spawn", None), (app.native, "classic", False),
        ]:
            ctx.enter_context(patch.object(obj, attr, lambda *args, value=result, **kw: value))
        ctx.enter_context(patch.object(app.sd, "RawInputStream"))
        self.win = app.Main(Path(path), test=True)
        self.win.configured = True
        self.win.store.set("key", "sk-" + "x" * 20)
        ctx.enter_context(patch.object(app, "CloudStream"))
        self.win.monitor.stop()
        self.win.store.set("learn_edits", "0")
        ctx.callback(self.win.store.db.close)
        ctx.callback(self.win.quit)
        self.target = (101, 102, 103, (7,))
        self.focus = ctx.enter_context(patch.object(app.native, "focus", return_value=self.target))
        self.copy = Mock(return_value=app.clipboard_guard.Ticket(23))
        self.paste = Mock()
        def prepare(text, done, **kwargs):
            done(self.copy(text))
        def submit(target, action, value, done, **kwargs):
            self.assertEqual(action, "paste")
            self.paste(target, value)
            done("pressed")
        ctx.enter_context(patch.object(app.clipboard_guard, "prepare", prepare))
        ctx.enter_context(patch.object(app.key_guard, "submit", submit))
        self.revision = ctx.enter_context(patch.object(app, "clipboard_revision", return_value=23))
        ctx.enter_context(patch.object(app.native.win32api, "GetAsyncKeyState", return_value=0))
        ctx.enter_context(patch.object(app.clipboard_guard, "discard"))
        self.field = ctx.enter_context(patch.object(app, "field_text", return_value=""))
        self.text = "第一段。\n换窗口后继续说。"

    def test_microphone_host_error_is_diagnosed_and_retry_recovers(self):
        w = self.win
        w.switch(0)
        failure = app.sd.PortAudioError("opening", -9999, (0, 11, "bad parameter"))
        with patch.object(app.sd, "query_hostapis", return_value={"name": "MME"}), \
                patch.object(app.sd, "RawInputStream", side_effect=failure), \
                patch.object(app.traceback, "print_exc"), patch.object(app, "CloudStream") as cloud:
            w.record.click()
            self.assertIsNone(w.session)
            w.update_diagnostics()
            diagnosis = w.check_labels["麦克风"].text()
            self.assertIn("-9999", diagnosis)
            self.assertIn("MME 11", diagnosis)
            self.assertIn("参数", diagnosis)
            self.assertNotIn("权限", diagnosis)
            cloud.assert_not_called()
        w.record.click()
        self.assertFalse(w.mic_error)
        w.session.stream.start.assert_called_once()
        w.cancel()

    def test_non_mme_error_does_not_use_mme_explanation(self):
        with patch.object(app.sd, "query_hostapis", return_value={"name": "Windows WASAPI"}):
            exc = app.sd.PortAudioError("opening", -9999, (2, 11, "other"))
            self.assertIn("WASAPI 11", app.microphone_error(exc))
            self.assertNotIn("拒绝了录音参数", app.microphone_error(exc))
        self.assertIn("-9999", app.microphone_error(app.sd.PortAudioError("opening", -9999)))

    def test_connection_draft_saved_cancel_and_timeout(self):
        w = self.win
        w.switch(3)
        saved = "sk-" + "a" * 24
        draft = "sk-" + "b" * 24
        w.store.set("key", saved)
        with patch.object(app, "CloudStream") as cloud, patch.object(app, "QApplication") as qt:
            w.secret.setText("invalid")
            w.connection_btn.click()
            cloud.assert_not_called()
            with patch.object(app.clipboard_guard, "read_text", lambda done: done("  " + draft + "\n")):
                w.key_paste.click()
            self.assertEqual(w.secret.text(), draft)
            w.model_combo.setEditText("Example")
            w.connection_btn.click()
            cloud.assert_called_once_with(draft, polish=w.polish_toggle.isChecked(),
                                          model="Example", probe_only=True)
            client = cloud.return_value
            client.done.is_set.return_value = True
            client.ok = True
            w.poll_probe()
            self.assertIn("请保存", w.connection_info.text())
            self.assertEqual(w.store.get("key"), saved)
            self.assertNotEqual(w.model_id, "Example")
            w.secret.clear()
            self.assertNotIn("成功", w.connection_info.text())
            w.connection_btn.click()
            self.assertEqual(cloud.call_args.args[0], saved)
            w.model_combo.setEditText("Other")
            client.cancel.assert_called_once()
            w.poll_probe()
            self.assertNotIn("成功", w.connection_info.text())
            w.connection_btn.click()
            client.done.is_set.return_value = False
            w.probe_deadline = 0
            w.poll_probe()
            self.assertIn("超时", w.connection_info.text())
            self.assertFalse(w.probe_timer.isActive())
            self.assertIsNone(w.session)
            app.sd.RawInputStream.assert_not_called()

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

    def test_first_run_and_key_check_never_records(self):
        w = self.win
        self.assertEqual(w.stack.currentIndex(), 4)
        w.test_key()
        self.assertTrue(w.test_timer.isActive())
        w.handle_hotkey()
        self.assertIn("已收到", w.key_status)
        self.assertIsNone(w.session)
        app.sd.RawInputStream.assert_not_called()
        w.test_key()
        w.test_timer.stop()
        w.test_timeout()
        self.assertIn("未收到", w.key_status)
        w.armed = False
        w.update_diagnostics()
        self.assertIn("注册失败", w.check_labels["全局口述键"].text())
        w.recheck()
        self.assertTrue(w.armed)
        self.assertIn("0 / 3", w.summary.text())
        w.got_audio.set()
        w.mic_timer.stop()
        w.mic_test.active = True
        w.finish_mic_test()
        w.handle_hotkey()
        self.assertIn("2 / 3", w.summary.text())
        w.probe.ok = True
        w.poll_probe()
        self.assertIn("3 / 3", w.summary.text())
        w.finish_setup()
        self.assertEqual(w.stack.currentIndex(), 0)

    def test_cloud_model_setting(self):
        win = self.win
        combo = win.model_combo
        self.assertTrue(win.model_row.isHidden())
        win.switch(3)
        self.assertFalse(win.key_link.isHidden())
        self.assertIn("去阿里云获取 API Key", win.key_link.text())
        with patch.object(app.QDesktopServices, "openUrl") as launch:
            win.key_link.click()
            launch.assert_called_once_with(app.QUrl("https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key"))
        win.advanced.click()
        self.assertFalse(win.model_row.isHidden())
        self.assertEqual(combo.currentText(), app.MODEL)
        custom = "Example-ASR_v2.1-message"
        win.secret.setText("sk-" + "x" * 15)
        combo.setEditText("  " + custom + " ")
        win.save()
        self.assertEqual(combo.currentText(), custom)
        self.assertEqual(win.store.get("message_model_id"), custom)
        self.assertNotIn("3.1", win.badge.text())
        for invalid in ("", " ", "two IDs", "sk-example", "https://example.org"):
            combo.setEditText(invalid)
            win.save()
            self.assertIn("模型 ID", win.statuscfg.text())
            self.assertEqual(win.store.get("message_model_id"), custom)
        with patch.object(app, "CloudStream") as cloud:
            for kind in ("external", "sample"):
                win.begin(kind)
                self.assertEqual(cloud.call_args.kwargs["model"], custom)
                win.cancel()
        combo.setCurrentIndex(0)
        win.save()
        self.assertEqual(win.store.get("message_model_id"), app.MODEL)
        self.assertEqual(win.store.get("key"), "sk-" + "x" * 15)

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

    def test_correction_clears_only_stale_evidence(self):
        from edit_tracking import Trace
        from window_hints import Snapshot, recent_model
        for name in ["XBP1", "XBP1s"]:
            self.win.store.word(name, "")
        self.win.store.set("learn_edits", "1")
        h = self.win.hints
        h.reset(recent_model(self.win.store))
        h.remember("比较 XBP1。", self.target)
        h.last_context = (time.time(), Snapshot({"XBP1": 4}))
        watcher = self.win.watcher
        tr = watcher.trace = Trace("比较 XBP1。", h.rank.lex, 0)
        tr.sample("比较 XBP1。", 0.1)
        tr.sample("比较 XBP1s。", 1)
        term, removed = watcher.finish()
        self.win.on_correction(watcher.generation, term, removed)
        self.assertEqual(h.prepare(None)(), {"XBP1s": 4})
        self.assertIn("XBP1", h.rank.select(now=time.time() + 1801))
        h.remember("XBP1 和 XBP1s", self.target)
        self.assertIn("XBP1", h.prepare(None)())
        tr = Trace("XBP1 和 XBP1", h.rank.lex, 0)
        tr.sample("XBP1 和 XBP1", 0.1)
        tr.sample("XBP1 和 XBP1s", 1)
        self.assertFalse(tr.removed())

    def test_splice(self):
        for old, new, text, expected in [
            ("上次 XBP1。", "上次 XBP1。补充", "XBP1", False),
            ("XBP1", "XBP1XBP1", "XBP1", True),
            ("前旧后", "前新后", "新", True),
            ("前后", "前🧪\r\nβ后", "🧪\nβ", True),
            ("旧的", "新句子外的变化", "新句子", False),
        ]:
            self.field.return_value = new
            self.assertEqual(app.confirmed(self.target, old, text), expected)

    def test_slow_paste_only_rechecks(self):
        s = self.stop()
        self.field.side_effect = ["", "", self.text]
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore:
            self.win.complete(s, self.text, "")
            QTest.qWait(300)
            restore.assert_called_once()
        self.paste.assert_called_once()

    def test_target_at_stop(self):
        s = self.stop()
        self.assertEqual(s.target, self.target)
        self.field.side_effect = ["", self.text]
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore:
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

    def terminal_stop(self):
        self.focus.return_value = app.native.TerminalTarget(self.target)
        s = self.stop()
        self.focus.assert_called_once_with(dictation=True)
        return s

    def test_terminal_single_line_once_without_learning_screen(self):
        s = self.terminal_stop()
        text = "你好，终端"
        self.field.side_effect = ["你 > ", "你 > " + text]
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore, patch.object(self.win.hints, "remember") as learn:
            self.win.complete(s, text, "")
            QTest.qWait(240)
            restore.assert_called_once()
            learn.assert_not_called()
        self.paste.assert_called_once_with(self.target, 23)
        self.assertIsNone(self.win.session)

    def test_terminal_multiline_is_manual_only(self):
        self.win.complete(self.terminal_stop(), self.text, "")
        self.copy.assert_called_once_with(self.text)
        self.paste.assert_not_called()
        self.field.assert_not_called()

    def test_terminal_selection_or_no_cursor(self):
        self.field.return_value = None
        self.win.complete(self.terminal_stop(), "你好", "")
        self.copy.assert_called_once()
        self.paste.assert_not_called()

    def test_terminal_changed_pane(self):
        s = self.terminal_stop()
        self.focus.return_value = app.native.TerminalTarget((101, 102, 103, (8,)))
        self.win.complete(s, "你好", "")
        self.paste.assert_not_called()
        self.copy.assert_called_once()

    def test_change_after_stop(self):
        s = self.stop()
        self.focus.return_value = (101, 102, 103, (9,))
        self.win.complete(s, self.text, "")
        self.paste.assert_not_called()
        self.copy.assert_called_once_with(self.text)

    def test_half_second_paste_is_confirmed_once(self):
        s = self.stop()
        original = self.text + "原文"
        self.field.return_value = original
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore, patch.object(self.win, "notice") as notice:
            self.win.complete(s, self.text, "")
            self.field.return_value = original + "?"
            QTest.qWait(500)
            self.assertIs(self.win.session, s)
            notice.assert_not_called()
            self.field.return_value = original + self.text
            QTest.qWait(500)
            restore.assert_called_once()
            notice.assert_not_called()
        self.assertIsNone(self.win.session)
        self.paste.assert_called_once()

    def test_no_readback_waits_and_respects_newer_copy(self):
        s = self.stop()
        self.field.return_value = None
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore, patch.object(self.win, "notice") as notice:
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
        with patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore:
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
            self.copy.assert_not_called()
            self.paste.assert_not_called()

    def test_failed_clipboard_keeps_history(self):
        self.copy.return_value = None
        self.win.complete(self.stop(), self.text, "")
        self.paste.assert_not_called()
        self.assertEqual(self.win.store.history()[0][3], self.text)
        self.assertIn("仅保存", self.win.store.history()[0][-1])
