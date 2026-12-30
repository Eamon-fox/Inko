"""Offline relay tests with a synthetic pairing; no production credentials."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
import base64
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from drop import Mailbox
from phone_relay import install


class TextTest(unittest.TestCase):
    def test_encrypted_text_preserves_whitespace_and_hides_preview(self):
        from iphone import Client, TEXT_TAG
        client = Client(dict(url="https://example.invalid/", auth="test", secret="ab"*32))
        text = "  中文😀\r\n\n第二段\t末尾  \n"
        with patch.object(client, "call") as call:
            item = client.send_text(text)
            op, _, meta, cipher = call.call_args.args
            self.assertEqual(op, "put")
            self.assertEqual(client.open("data:"+item, cipher), text.encode())
            self.assertTrue(client.open("name:"+item, base64.b64decode(meta)).decode().startswith(TEXT_TAG))
            call.return_value = [{"id":item, "meta":meta}]
            self.assertEqual(list(client.files()), [
                dict(id=item, kind="text", name="纯文本", to="iphone")])
            for invalid in ("", "  \n", "a\0b", "x"*262145):
                with self.assertRaises(ValueError):
                    client.send_text(invalid)


class DropTest(AioHTTPTestCase):
    async def get_application(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.box = Mailbox(self.root)
        self.room = "a"*64
        self.box.bind(self.room)
        self.auth = hashlib.sha256(("drop-v1:"+self.room).encode()).hexdigest()
        app = web.Application()
        install(app, "x"*64, self.box)
        return app

    async def call(self, op, data=None, **headers):
        h = {"X-Drop":self.auth, "X-Item":"c"+"1"*32, "X-Meta":"a"*40}
        return await self.client.post("/input/drop/"+op, headers={**h, **headers}, data=data)

    async def test_offline(self):
        self.assertEqual((await self.call("put", b"x"*31)).status, 200)
        self.assertEqual((await self.call("put", b"x"*31)).status, 409)
        self.assertEqual((await self.call("list")).status, 200)
        self.assertEqual((await (await self.call("list")).json())[0]["size"], 3)
        self.assertEqual(await (await self.call("get")).read(), b"x"*31)
        self.assertEqual(Mailbox(self.root).current, self.box.current)
        self.assertEqual((await self.call("delete")).status, 200)
        self.assertEqual((await self.call("get")).status, 404)

    async def test_bounds(self):
        with patch("drop.LIMIT", 3):
            self.assertEqual((await self.call("put", b"x"*32)).status, 413)
            self.assertEqual((await self.call("put", b"x"*27)).status, 400)
            self.assertFalse(list(self.root.glob("*.part")))
            self.assertEqual((await self.call("put", b"x"*31)).status, 200)
        path = next(self.root.glob("*-c*"))
        os.utime(path, (0,0))
        self.assertEqual(await (await self.call("list")).json(), [])
        self.assertFalse(path.exists())

    async def test_only_paired(self):
        self.assertEqual((await self.call("list", **{"X-Drop":"wrong"})).status, 403)
        self.assertEqual((await self.call("put", b"x"*32, **{"X-Item":"../test"})).status, 400)
        self.box.bind("b"*64)
        self.assertEqual((await self.call("list")).status, 403)


if __name__ == "__main__":
    unittest.main()
