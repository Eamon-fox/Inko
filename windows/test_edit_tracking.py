"""Offline regression and Windows hidden-control integration. No external desktop input."""

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import time, threading, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
import win32gui, win32con
import app, native
import edit_tracking as et
from hotwords import Lexicon, DAY
from window_hints import recent_model, boost_word

LEX = Lexicon(
    [(w, "") for w in ["DeepSeek", "RTCB", "sgRNA", "trans-splicing", "API", "YRNA", "HNRNPUL1"]]
)
BASE = "请先帮我看看迪普西克的价格。"
AFTER = BASE.replace("迪普西克", "DeepSeek")


class Rules(unittest.TestCase):
    def test_lab_edits(self):
        lex = Lexicon([(n, "") for n in ["sgRNA", "dTAG", "MSR-seq", "XBP1", "XBP1s", "mM", "HNRNPU", "HNRNPUL1"]])
        for old, new, expected in [
            ("sgrna", "sgRNA", "sgRNA"), ("dtag", "dTAG", "dTAG"),
            ("msr-seq", "MSR-seq", "MSR-seq"), ("XBP1s", "XBP1", "XBP1"),
            ("HNRNPUL1", "HNRNPU", "HNRNPU"), ("XBP1s 和 XBP1", "XBP1s 和 XBP1s", "XBP1s"),
            ("mm", "mM", None), ("sgRNA", "sgrna", None), ("XBP1s", "XBP", None),
            ("sgrna 和 dtag", "sgRNA 和 dTAG", None),
        ]:
            with self.subTest(old=old):
                self.assertEqual(et.replacement(f"比较 {old} 的图。", f"比较 {new} 的图。", lex), expected)

    def test_repair(self):
        for a, b, term in [
            (BASE, AFTER, "DeepSeek"),
            ("研究一下 RTC 的问题", "研究一下 RTCB 的问题", "RTCB"),
            ("请再看看 RTC。", "请再看看 RTCB。", "RTCB"),
            ("请查查 RTCD 今天的情况", "请查查 RTCB 今天的情况", "RTCB"),
            ("打开 config.yam 文件", "打开 config.yaml 文件", "config.yaml"),
            ("这个 Open AI 的模型如何", "这个 OpenAI 的模型如何", "OpenAI"),
            ("参照 SDR 的描述", "参照 sgRNA 的描述", "sgRNA"),
            ("把这个换成深度模型。", "把这个换成QwenMax。", "QwenMax"),
        ]:
            with self.subTest(b=b):
                self.assertEqual(et.replacement(a, b, LEX), term)

    def test_ignore(self):
        for b in [
            "",
            BASE,
            BASE + " DeepSeek",
            "换一整个句子。",
            BASE.replace("价格", "价位"),
            BASE.replace("迪普西克", ""),
            BASE.replace("迪普西克", "123456"),
            BASE.replace("迪普西克", "sk-ThisIsAnExample"),
            BASE.replace("迪普西克", "ABCDEFGH0123456789"),
            BASE.replace("。", "？"),
            BASE.replace("迪普西克", "a@foo.bar"),
        ]:
            with self.subTest(b=b):
                self.assertIsNone(et.replacement(BASE, b, LEX))
        self.assertIsNone(et.replacement("帮我分析代码", "帮我分析代码 GitHub", LEX))
        self.assertIsNone(et.replacement("请分析RTC", "请分析RTC and more", LEX))

    def test_anchors_undo_and_switch(self):
        tr = et.Trace(BASE, LEX, 0)
        self.assertTrue(tr.sample("前段" + BASE + "后段", 0.1))
        self.assertTrue(tr.sample("前段" + AFTER + "后段", 2))
        self.assertEqual((tr.term, tr.deadline), ("DeepSeek", 17))
        self.assertTrue(tr.sample("前段" + BASE + "后段", 4))
        self.assertIsNone(tr.term)
        self.assertFalse(tr.sample("修改前段" + AFTER + "后段", 4.5))
        self.assertIsNone(tr.term)
        self.assertFalse(et.Trace(BASE, LEX, 0).sample(BASE * 2, 0.1))
        self.assertFalse(et.Trace(BASE, LEX, 0).sample("完全不同的内容", 1.4))

    def test_send_and_clear(self):
        for enter in [True, False]:
            tr = et.Trace(BASE, LEX, 0)
            tr.sample(BASE, 0.1)
            tr.sample(AFTER, 2)
            self.assertFalse(tr.sample("", 2.1, enter))
            self.assertEqual(tr.term, "DeepSeek" if enter else None)

    def test_debounce_and_timeout(self):
        class Sim:
            now = 0

            def wait(self, d):
                self.now += d
                return self.now > 25

            def is_set(self):
                return False

        sim = Sim()
        reads = []

        def read():
            reads.append(sim.now)
            return BASE if sim.now < 0.4 else AFTER

        tr = et.Trace(BASE, LEX, 0)
        with (
            patch.object(et, "same_focus", return_value=True),
            patch.object(
                et.win32api,
                "GetLastInputInfo",
                side_effect=lambda: sum(sim.now > x for x in [0.3, 0.35, 0.4]),
            ),
            patch.object(et.win32api, "GetAsyncKeyState", return_value=0),
        ):
            self.assertEqual(et.monitor(tr, None, sim, read, lambda: sim.now), "DeepSeek")
        self.assertAlmostEqual(reads[1], 0.5, delta=0.05)
        self.assertAlmostEqual(sim.now, 15.5, delta=0.1)
        self.assertLessEqual(len(reads), 18)

    def test_persist_only_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = app.Store(Path(tmp))
            db.word("RTCB", "")
            r = recent_model(db)
            boost_word(db, r, "RTCB")
            self.assertEqual(recent_model(db).select()["RTCB"], 4)
            with patch("time.time", return_value=time.time() + 8 * DAY):
                self.assertNotIn("RTCB", recent_model(db).select())
            db.db.close()


class Controls(unittest.TestCase):
    def test_insertion_to_next_utterance(self):
        qt = app.QApplication.instance() or app.QApplication([])
        h = win32gui.CreateWindow(
            "Edit", "", win32con.WS_POPUP | win32con.ES_MULTILINE, 0, 0, 450, 200, 0, 0, 0, None
        )
        el = native.automation.ElementFromHandle(h)
        target = (h, h, el.CurrentProcessId, tuple(el.GetRuntimeId()))
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(app.Main, "prepare", lambda self: None),
            patch.object(app.native, "register", return_value=True),
            patch.object(app.native, "unregister"),
            patch.object(app.native, "escape"),
            patch.object(app.sd, "query_devices", return_value=[]),
            patch.object(app.native, "focus", return_value=target),
            patch.object(app.native.user, "SendInput", side_effect=AssertionError),
            patch.object(et, "same_focus", return_value=True) as focus,
            patch.object(
                et, "read_field", side_effect=lambda api, t: et.field_value(api.ElementFromHandle(h), t)
            ) as read,
            patch.object(et.win32api, "GetAsyncKeyState", return_value=0),
            patch.object(et.win32api, "GetLastInputInfo", return_value=0) as activity,
            patch.object(app.FloatBar, "show_state", lambda *args: None),
        ):
            w = app.Main(Path(tmp), test=True)

            def wait(condition):
                deadline = time.monotonic() + 3
                while not condition() and time.monotonic() < deadline:
                    qt.processEvents()
                    time.sleep(0.005)
                self.assertTrue(condition())

            try:
                w.monitor.stop()
                w.mode = 2
                w.store.set("window_hints", "0")
                text = "继续讨论。\n" + BASE

                def insert():
                    win32gui.SetWindowText(h, "")
                    w.session = s = app.Session(w, "external", target)
                    s.size = 9
                    s.stop = time.perf_counter()
                    s.raw = text
                    w.complete(s, text, "")
                    self.assertEqual(et.clean(win32gui.GetWindowText(h)), text)

                insert()
                wait(lambda: w.watcher.trace and w.watcher.trace.anchor is not None)
                win32gui.SetWindowText(h, text.replace("迪普西克", "DeepSeek"))
                activity.return_value = 1
                wait(lambda: w.watcher.trace and w.watcher.trace.term == "DeepSeek")
                time.sleep(0.3)
                focus.return_value = False
                wait(lambda: w.watcher.trace is None)
                self.assertEqual(app.Session(w, "external", target).hints()["DeepSeek"], 4)
                self.assertEqual(w.store.history()[0][3], text)
                self.assertEqual(recent_model(w.store).select()["DeepSeek"], 4)
                w.store.set("learn_edits", "0")
                read.reset_mock()
                insert()
                self.assertIsNone(w.watcher.trace)
                read.assert_not_called()
            finally:
                w.quit()
                w.store.db.close()
                win32gui.DestroyWindow(h)

    def test_real_windows_edit(self):
        for style in [0, win32con.ES_PASSWORD]:
            h = win32gui.CreateWindow(
                "Edit", BASE, win32con.WS_POPUP | style, 0, 0, 450, 200, 0, 0, 0, None
            )
            try:
                el = native.automation.ElementFromHandle(h)
                target = (h, h, el.CurrentProcessId, tuple(el.GetRuntimeId()))
                self.assertFalse(win32gui.IsWindowVisible(h))
                self.assertEqual(et.field_value(el, target), None if style else BASE)
                self.assertIsNone(et.field_value(el, (h, h, target[2], (77,))))
                win32gui.SetWindowText(h, "A" * (et.LIMIT + 1))
                self.assertIsNone(et.field_value(el, target))
            finally:
                win32gui.DestroyWindow(h)

    def test_worker_with_real_field(self):
        h = win32gui.CreateWindow("Edit", BASE, win32con.WS_POPUP, 0, 0, 450, 200, 0, 0, 0, None)
        out = []
        watcher = et.EditWatcher(lambda gen, word: out.append(word))
        try:
            el = native.automation.ElementFromHandle(h)
            target = (h, h, el.CurrentProcessId, tuple(el.GetRuntimeId()))

            def read(api, target):
                return et.field_value(api.ElementFromHandle(h), target)

            def until(condition):
                end = time.monotonic() + 3
                while time.monotonic() < end and not condition():
                    win32gui.PumpWaitingMessages()
                    time.sleep(0.005)
                self.assertTrue(condition())

            with (
                patch.object(et, "read_field", side_effect=read),
                patch.object(et, "same_focus", return_value=True) as focus,
                patch.object(et.win32api, "GetAsyncKeyState", return_value=0),
                patch.object(et.win32api, "GetLastInputInfo", return_value=0) as activity,
            ):
                watcher.start(target, BASE, LEX)
                until(lambda: watcher.trace.anchor is not None)
                win32gui.SetWindowText(h, AFTER)
                activity.return_value = 1
                until(lambda: watcher.trace.term == "DeepSeek")
                time.sleep(0.30)
                focus.return_value = False
                until(lambda: bool(out))
                self.assertEqual(out, ["DeepSeek"])
        finally:
            watcher.cancel()
            win32gui.DestroyWindow(h)

    def test_ui_and_setting(self):
        qt = app.QApplication.instance() or app.QApplication([])
        for name in ["msyh.ttc", "msyhbd.ttc"]:
            app.QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / name))
        qt.setStyle("Fusion")
        qt.setStyleSheet(app.CSS)
        self.assertEqual(qt.platformName(), "offscreen")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(app.Main, "prepare", lambda self: None),
            patch.object(app.native, "register", return_value=True),
            patch.object(app.native, "unregister"),
            patch.object(app.native, "escape"),
            patch.object(app.sd, "query_devices", return_value=[]),
            patch.object(app.FloatBar, "message", lambda *a: None),
        ):
            w = app.Main(Path(tmp), test=True)
            try:
                w.monitor.stop()
                w.mode = 2
                w.store.set("mode", "2")
                w.store.set("use_words", "1")
                w.switch(2)
                w.show()
                qt.processEvents()
                w.on_correction(w.watcher.generation, "DeepSeek")
                self.assertEqual(w.hints.rank.select()["DeepSeek"], 4)
                w.on_correction(w.watcher.generation, "TestProgram")
                self.assertNotIn("TestProgram", dict(w.store.words()))
                w.suggestion.offer("TestProgram")
                qt.processEvents()
                self.assertTrue(w.suggestion.windowFlags() & app.Qt.WindowDoesNotAcceptFocus)
                if os.getenv("VOICEINK_PREVIEW"):
                    w.grab().save("edit-review.png")
                    w.suggestion.grab().save("edit-prompt.png")
                w.suggestion.add.click()
                self.assertIn("TestProgram", dict(w.store.words()))
                self.assertEqual(w.hints.rank.select()["TestProgram"], 4)
                self.assertFalse(w.pending_words)
                w.on_correction(w.watcher.generation, "DiscardTerm")
                w.suggestion.offer("DiscardTerm")
                w.suggestion.skip.click()
                self.assertNotIn("DiscardTerm", dict(w.store.words()))
                gen = w.watcher.generation
                w.learn_toggle.setChecked(False)
                w.models.setCurrentIndex(1)
                w.save()
                self.assertEqual(w.store.get("learn_edits"), "0")
                w.on_correction(gen, "NeverLearn")
                self.assertFalse(w.pending_words)
                self.assertFalse(w.store.history())
            finally:
                w.quit()
                w.store.db.close()
