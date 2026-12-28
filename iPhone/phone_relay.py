"""Single Windows listener. Only opaque, live requests are forwarded."""
import asyncio
import hmac
import re
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).parent
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def install(app, token, mailbox=None):
    if len(token) < 40:
        raise ValueError("Missing desktop credential")
    active = None
    pending = {}
    listening = asyncio.Event()
    invite = None

    def expire(ticket):
        nonlocal invite
        if invite and invite[0] == ticket:
            invite = None

    async def handoff(req):
        """One sealed, single-use envelope for a second browser storage context."""
        nonlocal invite
        if req.content_type != "application/json" or not 0 < (req.content_length or 0) <= 512:
            raise web.HTTPBadRequest()
        try:
            data = await req.json()
            ticket = data["ticket"]
            if not isinstance(ticket, str) or not re.fullmatch("[0-9a-f]{64}", ticket):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest()
        loop = asyncio.get_running_loop()
        if req.path.endswith("/invite"):
            if not active or active[0] != data.get("room"):
                raise web.HTTPConflict()
            packet = data.get("packet")
            if not isinstance(packet, str) or not re.fullmatch("[a-zA-Z0-9+/]{80}", packet):
                raise web.HTTPBadRequest()
            invite = (ticket, packet, loop.time() + 120)
            loop.call_later(120, expire, ticket)
            return web.json_response(True, headers=HEADERS)
        if not invite or invite[0] != ticket or loop.time() >= invite[2]:
            raise web.HTTPGone()
        packet = invite[1]
        invite = None
        return web.json_response(packet, headers=HEADERS)

    async def page(req):
        if req.path.endswith("/touch.gz"):
            return web.Response(body=(ROOT / "touch.gz").read_bytes(), headers={
                "Content-Type": "text/plain; charset=utf-8", "Content-Encoding": "gzip",
                "Cache-Control": "public, max-age=604800", "X-Content-Type-Options": "nosniff"})
        if req.path.endswith("/drop.js"):
            return web.Response(body=(ROOT / "drop.js").read_bytes(), content_type="application/javascript", headers=HEADERS)
        script = req.path.endswith(".js")
        name = "touch.js" if req.path.endswith("/touch.js") else ("input.js" if script else "input.html")
        return web.Response(body=(ROOT / name).read_bytes(),
                            content_type="application/javascript" if script else "text/html",
                            charset="utf-8", headers=HEADERS)

    async def exchange(req):
        nonlocal active
        op = req.match_info["op"]
        if op in ("listen", "ack"):
            if not hmac.compare_digest(req.headers.get("X-Desktop", "").encode(), token.encode()):
                raise web.HTTPForbidden()
        if req.content_type != "application/json" or not 0 < (req.content_length or 0) <= 65536:
            raise web.HTTPBadRequest()
        try:
            data = await req.json()
            room = data["room"]
            if not isinstance(room, str) or not re.fullmatch("[0-9a-f]{64}", room):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise web.HTTPBadRequest()

        def reply(value):
            return web.json_response(value, headers=HEADERS)

        challenge = data.get("challenge")
        if op == "status":
            return reply(active[1] if active and active[0] == room else None)
        if not isinstance(challenge, str) or not re.fullmatch("[0-9a-f]{32}", challenge):
            raise web.HTTPBadRequest()
        if op == "listen":
            if mailbox:
                mailbox.bind(room)
            if active:
                active[2].set_result(None)
            waiter = asyncio.get_running_loop().create_future()
            active = (room, challenge, waiter)
            listening.set()
            try:
                return reply(await asyncio.wait_for(asyncio.shield(waiter), 5))
            except asyncio.TimeoutError:
                return reply(None)
            finally:
                if active and active[2] is waiter:
                    active = None
                    listening.clear()
        packet = data.get("packet")
        if not isinstance(packet, str) or len(packet) > 60000:
            raise web.HTTPBadRequest()
        key = (room, challenge)
        if op == "ack":
            future = pending.get(key)
            if future and not future.done():
                future.set_result(packet)
            return reply(None)
        if not active or active[:2] != key or len(pending) >= 4:
            raise web.HTTPConflict()
        future = pending[key] = asyncio.get_running_loop().create_future()
        active[2].set_result(packet)
        active = None
        listening.clear()
        try:
            ack = await asyncio.wait_for(future, 8)
            if data.get("next") is True:
                # A pointer stream can reuse the next poll's nonce without
                # another phone round trip. Never hold an undelivered action.
                try:
                    await asyncio.wait_for(listening.wait(), .12)
                except asyncio.TimeoutError:
                    pass
                nonce = active[1] if active and active[0] == room else None
                return reply({"ack": ack, "challenge": nonce})
            return reply(ack)
        except asyncio.TimeoutError:
            raise web.HTTPGatewayTimeout()
        finally:
            pending.pop(key, None)

    if mailbox:
        app.cleanup_ctx.append(mailbox.housekeeping)
        app.router.add_post("/input/drop/{op:list|put|get|delete}", mailbox.handle)
    app.router.add_get("/input/drop.js", page)
    app.router.add_get("/input/", page)
    app.router.add_get("/input/input.js", page)
    app.router.add_get("/input/touch.js", page)
    app.router.add_get("/input/touch.gz", page)
    app.router.add_post("/input/invite", handoff)
    app.router.add_post("/input/claim", handoff)
    app.router.add_post("/input/{op:listen|ack|status|send}", exchange)
