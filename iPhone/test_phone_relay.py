import asyncio
import unittest
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase
from phone_relay import install


class Relay(AioHTTPTestCase):
    async def get_application(self):
        app = web.Application()
        install(app, "x"*64)
        return app

    async def test_live_only(self):
        target = dict(room="0"*64, challenge="1"*32)
        auth = {"X-Desktop": "x"*64}
        packet = dict(target, packet="opaque")
        async def post(op, data, headers=None):
            return await self.client.post("/input/"+op, json=data, headers=headers)
        self.assertEqual((await post("listen", target)).status, 403)
        self.assertEqual((await post("send", packet)).status, 409)
        listener = asyncio.create_task(post("listen", target, auth))
        for _ in range(50):
            if await (await post("status", target)).json():
                break
            await asyncio.sleep(.01)
        self.assertIsNone(await (await post("status", dict(room="f"*64))).json())
        sender = asyncio.create_task(post("send", packet))
        self.assertEqual(await (await asyncio.wait_for(listener, 2)).json(), "opaque")
        self.assertEqual((await post("send", packet)).status, 409)
        self.assertEqual((await post("ack", packet)).status, 403)
        await post("ack", dict(target, packet="result"), auth)
        self.assertEqual(await (await sender).json(), "result")


if __name__ == "__main__":
    unittest.main()
