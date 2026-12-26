"""Offline checks with hidden controls only. No desktop input or cloud traffic."""

import time, unittest, threading, json
from unittest.mock import patch
import win32gui, win32con
import engine, native
import window_hints as wh
from hotwords import Ranking, DAY, units, MAX_TERMS, BUDGET
from message_asr import CloudStream
from test_message import Socket


def ranking():
    r = Ranking(
        [
            (w, "")
            for w in ("DeepSeek", "config.yaml", "Codex", "RNA", "API", "PPT", "PDF", "Agent", "项目名")
        ]
    )
    r.refresh()
    return r


class Context(unittest.TestCase):
    def test_lab_boundaries(self):
        names = ["mM", "nm", "RTCB", "dTAG", "RTCB-dTAG", "trans-splicing", "splicing"]
        lex = Ranking([(n, "") for n in names]).lex
        self.assertEqual(lex.match("5 mm 和 480 nM"), [])
        self.assertEqual(lex.match("5mM 和 480nm"), ["nm", "mM"])
        self.assertEqual(lex.match("RTCB-dTAG 和 trans-splicing"), ["trans-splicing", "RTCB-dTAG"])
        self.assertEqual(lex.match("RTCB-dTAG 和 RTCB"), ["RTCB", "RTCB-dTAG"])

    def test_lab_first_run_and_deletion(self):
        import tempfile
        from pathlib import Path
        from storage import Store
        with tempfile.TemporaryDirectory() as tmp:
            db = Store(Path(tmp))
            terms = wh.WindowHints(wh.recent_model(db)).prepare(None)()
            self.assertLessEqual(len(terms), 6)
            self.assertEqual(terms["sgRNA"], 2)
            db.remove("sgRNA")
            db.db.close()
            db = Store(Path(tmp))
            self.assertNotIn("sgRNA", wh.recent_model(db).select())
            db.db.close()

    def test_correction_budget(self):
        terms = ["term%03d" % i for i in range(1, 26)]
        r = Ranking([(n, "") for n in terms + ["sgRNA"]])
        r.observe_terms(["sgRNA"], time.time(), True)
        r.refresh()
        pool = r.select(visible=" ".join(terms))
        self.assertEqual(pool["sgRNA"], 4)
        self.assertEqual(pool["term025"], 4)
        self.assertNotIn("term001", pool)

    def test_hidden_edit(self):
        for flags in [0, win32con.ES_PASSWORD]:
            h = win32gui.CreateWindow(
                "Edit", "Codex DeepSeek tail", win32con.WS_POPUP | flags, 0, 0, 400, 200, 0, 0, 0, None
            )
            try:
                win32gui.SendMessage(h, win32con.EM_SETSEL, 14, 14)
                el = native.automation.ElementFromHandle(h)
                target = (h, h, el.CurrentProcessId, tuple(el.GetRuntimeId()))
                self.assertFalse(win32gui.IsWindowVisible(h))
                self.assertEqual(wh.caret_text(el, target), "" if flags else "Codex DeepSeek")
            finally:
                win32gui.DestroyWindow(h)

    def test_profiles_and_boundaries(self):
        r = ranking()
        self.assertNotIn("API", r.select(visible="OpenAPI Api2"))
        self.assertEqual(r.select(visible="调用api和项目名"), {"API": 4, "项目名": 4})
        self.assertIn("config.yaml", r.select(title="Code.exe"))
        self.assertIn("RNA", r.select(title="Zotero.exe"))
        self.assertNotIn("RNA", r.select(title="PowerPoint"))
        self.assertIn("PPT", r.select(title="PowerPoint"))
        self.assertNotIn("PPT", r.select(title="Code.exe"))

    def test_limits(self):
        words = [("词典" + str(i), "") for i in range(15600)]
        r = Ranking(words)
        result = r.select(visible=" ".join(t for t, _ in words[:250]) + " 词典15599")
        self.assertEqual(next(iter(result)), "词典15599")
        self.assertLessEqual(len(result), MAX_TERMS)
        self.assertLessEqual(sum(map(units, result)), BUDGET)

    def test_window_and_optout(self):
        h = wh.WindowHints(ranking())
        target = (1, 2, 3, (4,))
        with (
            patch.object(native.user, "GetForegroundWindow", return_value=1),
            patch.object(wh, "title_of", return_value="Codex.exe") as title,
            patch.object(wh, "focused_text", return_value="private text includes RNA") as focus,
        ):
            self.assertEqual(h.prepare(target, False)(), {})
            title.assert_not_called()
            focus.assert_not_called()
            a = h.prepare(target)
            self.assertTrue(h.gate.acquire(timeout=2))
            h.gate.release()
            self.assertEqual(a()["RNA"], 4)
            self.assertIn("config.yaml", a())
            fake = Socket()
            s = CloudStream("fake", a, connector=lambda *a, **k: fake)
            s.finish(2)
            self.assertNotIn("private", json.dumps(fake.request))
            self.assertEqual(fake.request["parameters"]["vocabulary"], a())
            title.return_value = "PowerPoint"
            focus.return_value = "PDF"
            b = h.prepare(target)
            self.assertTrue(h.gate.acquire(timeout=2))
            h.gate.release()
            self.assertEqual(b()["PDF"], 4)
            self.assertNotIn("RNA", b())
            self.assertNotIn("config.yaml", b())

    def test_slow_window(self):
        h = wh.WindowHints(ranking())
        release = threading.Event()
        target = (1, 2, 3, (4,))
        with (
            patch.object(native.user, "GetForegroundWindow", return_value=1),
            patch.object(wh, "title_of", return_value="Code.exe"),
            patch.object(wh, "focused_text", side_effect=lambda t: release.wait(4) and "RNA"),
        ):
            try:
                a = h.prepare(target)
                fake = Socket()
                s = CloudStream("fake", a, connector=lambda *a, **k: fake)
                s.finish(2)
                self.assertNotIn("RNA", s.params["vocabulary"])
                self.assertIn("config.yaml", s.params["vocabulary"])
            finally:
                release.set()
                self.assertTrue(h.gate.acquire(timeout=2))
                h.gate.release()
            self.assertEqual(a()["RNA"], 4)
            self.assertNotIn("RNA", s.params["vocabulary"])

    def test_expiry(self):
        now = time.time()
        r = ranking()
        r.observe_terms({"RNA": 8}, now - 2 * DAY)
        r.observe("PDF", now - 60, True)
        r.refresh(now)
        self.assertEqual(r.select()["PDF"], 4)
        self.assertEqual(r.select()["RNA"], 2)
        r.refresh(now + 32 * DAY)
        self.assertFalse(r.select(now=now + 32 * DAY))
