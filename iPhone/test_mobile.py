"""Run using the relay venv. The exercise uses an isolated test dictionary and no billable audio."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

import server
from hotwords import units
from mobile_hints import MobileHints


class MobileTests(unittest.IsolatedAsyncioTestCase):
    def test_mobile_browser_audio(self):
        for fmt, codec in (("mp4", "aac"), ("webm", "libopus")):
            with self.subTest(fmt=fmt):
                out = io.BytesIO()
                with server.av.open(out, "w", format=fmt) as container:
                    stream = container.add_stream(codec, rate=48000)
                    stream.layout = "mono"
                    frame = server.av.AudioFrame(format="s16", layout="mono", samples=24000)
                    frame.sample_rate = 48000
                    frame.pts = 0
                    frame.planes[0].update(bytes(frame.planes[0].buffer_size))
                    for packet in stream.encode(frame) + stream.encode(None):
                        container.mux(packet)
                self.assertGreaterEqual(len(server.decode(out.getvalue())), 15000)

    def test_message_model(self):
        self.assertEqual(server.message_model(" test-Msg_v1.2 "), "test-Msg_v1.2")
        for invalid in ("", "sk-example", "bad id", "https://example.org"):
            self.assertEqual(server.message_model(invalid), server.DEFAULT_MODEL)

    async def test_word_and_transcribe(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            words = ["Word" + str(i) for i in range(1500)]
            (root / "words.json").write_text(json.dumps(words))
            (root / "preferred.json").write_text(json.dumps(words[:22]))
            (root / "word_token").write_text("word-example")
            model = MobileHints(root)
            text = "  Word888\n\nWord831  "
            async def mock_asr(client, data, terms):
                self.assertEqual(terms.get("InkoTest"), 4)
                self.assertLessEqual(len(terms), 30)
                self.assertLessEqual(sum(map(units, terms)), 200)
                return text, 321

            async def chunks():
                yield b"Inko"
                yield b"Test"

            with (patch.object(server, "PRIVATE", root), patch.object(server, "TOKEN", "audio-example"),
                  patch.object(server, "HINTS", model), patch.object(server, "recognize", mock_asr),
                  patch.object(server, "decode", lambda x: x)):
                async with TestClient(TestServer(server.make_app())) as c:
                    headers = {"X-VoiceInk-Token": "word-example"}
                    audio = {"X-VoiceInk-Token": "audio-example"}
                    self.assertEqual((await c.post("/word", data="bad", headers=audio)).status, 401)
                    self.assertEqual((await c.post("/transcribe", data=b"a", headers=headers)).status, 401)
                    self.assertEqual((await c.post("/word", data=b"x"*257, headers=headers)).status, 400)
                    await c.post("/word", data="12345678", headers=headers)
                    self.assertFalse(model.file.exists())
                    result = await c.post("/word", data=chunks(), headers=headers)
                    self.assertEqual(result.status, 200)
                    self.assertEqual(MobileHints(root).select().get("InkoTest"), 4)
                    response = await c.post("/transcribe", data=b"mock", headers=audio)
                    obj = await response.json()
                    self.assertEqual(obj["text"], text)
                    self.assertEqual(obj["input_tokens"], 321)
                    self.assertEqual(model.select().get("Word888"), 3)
                    self.assertNotIn("Word888", model.file.read_text())


if __name__ == "__main__":
    unittest.main()
