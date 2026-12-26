import unittest
from engine import tidy, checked, voiced, DEFAULT_WORDS
from storage import Store
from tempfile import TemporaryDirectory
from pathlib import Path


class Logic(unittest.TestCase):
    def test_prompt_safety(self):
        src = "不要修改 app.py，先分析 300 和 60 的差异。"
        for invalid in [
            "修改 app.py，先分析 300 和 60 的差异。",
            "不要修改 a.py，先分析 300 和 60 的差异。",
            "不要修改 app.py，先分析 30 和 60 的差异。",
        ]:
            self.assertEqual(checked(src, invalid)[0], src)
        self.assertEqual(checked("等 30 秒，哦不，60 秒。", "等 60 秒。"), ("等 60 秒。", ""))

    def test_scientific_facts(self):
        for raw, altered in [
            ("比较 XBP1s 和对照。", "比较 XBP1 和对照。"),
            ("标注 0.5 μM。", "标注 0.5 mM。"),
            ("变化为 -2.5。", "变化为 2.5。"),
            ("A 是 5，B 是 10。", "A 是 10，B 是 5。"),
            ("A 是 5，B 是 10。", "B 是 5，A 是 10。"),
            ("没有变化。", "有变化。"),
        ]:
            self.assertEqual(checked(raw, altered)[0], raw)
        self.assertEqual(checked("标注0.5μM", "标注 0.5 μM。"), ("标注 0.5 μM。", ""))

    def test_borderline_audio(self):
        import numpy as np
        from unittest.mock import Mock
        from types import SimpleNamespace
        import threading, time, app
        wave = np.sin(np.arange(320) * np.pi / 40)
        for levels, expected in [
            ([0, 0] + [1000] * 8 + [0, 0], True),
            ([10] * 20 + [100] * 20 + [10] * 20, True),
            ([100] * 60, False), ([0] * 12, False), ([0] * 6 + [500] + [0] * 5, False),
        ]:
            pcm = (np.array(levels)[:, None] * wave).astype("<i2").tobytes()
            self.assertEqual(voiced(pcm), expected)
            s = SimpleNamespace(chunks=[pcm], cloud=Mock(), skip=threading.Event(),
                                aborted=threading.Event(), mode=2, stop=time.perf_counter())
            s.cloud.finish.return_value = "好的。"
            w = SimpleNamespace(worker_result=Mock())
            app.Main.process(w, s)
            self.assertEqual(s.cloud.finish.call_count, int(expected))
            self.assertEqual(w.worker_result.emit.call_args.args[1], "done" if expected else "error")
        self.assertFalse(voiced(np.random.default_rng(10).normal(0, 60, 19200).astype("<i2").tobytes()))

    def test_context(self):
        self.assertEqual(tidy("第 98 型产品", []), "第 98 型产品")
        self.assertEqual(tidy("项目脚本第 98 型爆错", []), "项目脚本第 98 型爆错")
        self.assertEqual(
            tidy("检查 config 点 yaml 和 time out", DEFAULT_WORDS),
            "检查 config 点 yaml 和 time out",
        )
        self.assertEqual(tidy("OpenAPI", DEFAULT_WORDS), "OpenAPI")
        self.assertFalse(voiced(bytes(32000)))

    def test_db(self):
        with TemporaryDirectory() as d:
            s = Store(Path(d))
            s.record("secret raw", "secret clean", 5, 0.1, 0.3, 0.4, "local", "")
            s.set("key", "example fake key")
            self.assertEqual(s.history("secret")[0][2], "secret raw")
            s.db.close()
            blob = (Path(d) / "voice.db").read_bytes()
            for item in (b"secret raw", b"secret clean", b"example fake key"):
                self.assertNotIn(item, blob)
            s = Store(Path(d))
            self.assertEqual(s.get("key"), "example fake key")
            s.delete(1)
            self.assertEqual(s.history(), [])
            s.db.close()


if __name__ == "__main__":
    unittest.main()
