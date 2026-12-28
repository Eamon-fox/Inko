import asyncio
import hashlib
import unittest
from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase
from phone_relay import install


class Relay(AioHTTPTestCase):
    async def get_application(self):
        app = web.Application()
        async def transcribe(req):
            return web.json_response({"text": "test"})
        install(app, "x"*64, transcribe)
        return app

    async def test_one_dictation_per_desktop_grant(self):
        auth = {"X-Desktop": "x"*64}
        target = dict(room="a"*64, challenge="b"*32)
        ticket = {"X-Inko-Dictation": "valid"}
        self.assertEqual((await self.client.post("/input/dictate", headers=ticket)).status, 401)
        listener = asyncio.create_task(self.client.post("/input/listen", json=target, headers=auth))
        for _ in range(50):
            if await (await self.client.post("/input/status", json=target)).json():
                break
            await asyncio.sleep(.01)
        sender = asyncio.create_task(self.client.post("/input/send", json=dict(target, packet="authorize")))
        await asyncio.wait_for(listener, 2)
        ack = dict(target, packet="sealed", voice=hashlib.sha256(b"valid").hexdigest())
        self.assertEqual((await self.client.post("/input/ack", json=ack)).status, 403)
        await self.client.post("/input/ack", json=ack, headers=auth)
        await sender
        self.assertEqual((await self.client.post("/input/dictate")).status, 401)
        self.assertEqual((await self.client.post("/input/dictate", headers=ticket)).status, 200)
        self.assertEqual((await self.client.post("/input/dictate", headers=ticket)).status, 401)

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

    async def test_invite_requires_live_room_and_is_single_use(self):
        target = dict(room="a"*64, challenge="b"*32)
        envelope = dict(room=target["room"], ticket="c"*64, packet="D"*80)
        async def post(op, data):
            return await self.client.post("/input/"+op, json=data, headers={"X-Desktop": "x"*64})
        self.assertEqual((await post("invite", envelope)).status, 409)
        listener = asyncio.create_task(post("listen", target))
        for _ in range(50):
            if await (await post("status", target)).json():
                break
            await asyncio.sleep(.01)
        self.assertEqual((await post("invite", dict(envelope, room="0"*64))).status, 409)
        self.assertEqual((await post("invite", envelope)).status, 200)
        self.assertEqual((await post("claim", dict(ticket="0"*64))).status, 410)
        ticket = dict(ticket=envelope["ticket"])
        self.assertEqual(await (await post("claim", ticket)).json(), envelope["packet"])
        self.assertEqual((await post("claim", ticket)).status, 410)
        listener.cancel()

    async def test_next_challenge(self):
        auth = {"X-Desktop": "x"*64}
        target = dict(room="a"*64, challenge="b"*32)
        async def listen(data):
            return await self.client.post("/input/listen", json=data, headers=auth)
        listener = asyncio.create_task(listen(target))
        for _ in range(50):
            if await (await self.client.post("/input/status", json=target)).json():
                break
            await asyncio.sleep(.01)
        sender = asyncio.create_task(self.client.post("/input/send", json=dict(target, packet="move", next=True)))
        self.assertEqual(await (await asyncio.wait_for(listener, 2)).json(), "move")
        await self.client.post("/input/ack", json=dict(target, packet="ok"), headers=auth)
        second = asyncio.create_task(listen(dict(target, challenge="c"*32)))
        self.assertEqual(await (await sender).json(), {"ack": "ok", "challenge": "c"*32})
        second.cancel()


if __name__ == "__main__":
    unittest.main()
