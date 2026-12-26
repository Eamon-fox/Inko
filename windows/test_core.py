import unittest
from engine import voiced
from storage import Store
from tempfile import TemporaryDirectory
from pathlib import Path


class Logic(unittest.TestCase):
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
            s = SimpleNamespace(chunks=[pcm], cloud=Mock(),
                                aborted=threading.Event(), stop=time.perf_counter())
            s.cloud.finish.return_value = "好的。"
            w = SimpleNamespace(worker_result=Mock())
            app.Main.process(w, s)
            self.assertEqual(s.cloud.finish.call_count, int(expected))
            self.assertEqual(w.worker_result.emit.call_args.args[1], "done" if expected else "error")
        self.assertFalse(voiced(np.random.default_rng(10).normal(0, 60, 19200).astype("<i2").tobytes()))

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
