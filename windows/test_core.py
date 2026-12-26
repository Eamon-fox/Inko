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
