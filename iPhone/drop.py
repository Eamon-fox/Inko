"""One paired mailbox. The relay never sees filenames or plaintext."""
import asyncio
import hashlib
import hmac
import os
import re
import tempfile
import time
from pathlib import Path

from aiohttp import web

LIMIT = 20 * 1024**2
TTL = 86400
HEAD = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
ITEM = re.compile(r"([a-f0-9]{64})-([pc])([a-f0-9]{32})")


class Mailbox:
    def __init__(self, root):
        self.root = root
        root.mkdir(mode=0o700, exist_ok=True)
        self.owner = root / "owner"
        self.current = self.owner.read_text() if self.owner.exists() else ""
        self.upload = asyncio.Lock()

    def bind(self, room):
        # Only the authenticated desktop listen endpoint may rotate this mailbox.
        auth = hashlib.sha256(("drop-v1:" + room).encode()).hexdigest()
        digest = hashlib.sha256(auth.encode()).hexdigest()
        if self.current != digest:
            tmp = self.owner.with_suffix(".new")
            tmp.write_text(digest)
            os.replace(tmp, self.owner)
            self.current = digest

    def collect(self):
        result = []
        for path in self.root.iterdir():
            if not ITEM.fullmatch(path.name):
                continue
            stat = path.stat()
            until = int(stat.st_mtime + TTL)
            if until <= time.time():
                path.unlink()
            else:
                result.append((until, path, stat.st_size))
        return sorted(result, reverse=True)

    async def housekeeping(self, app):
        for partial in self.root.glob("tmp-*.part"):
            partial.unlink()
        self.collect()

        async def sweep():
            while True:
                await asyncio.sleep(60)
                self.collect()

        task = asyncio.create_task(sweep())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def receive(self, request, stream):
        size = 0
        async for chunk in request.content.iter_chunked(65536):
            size += len(chunk)
            if size > LIMIT + 28:
                raise web.HTTPRequestEntityTooLarge(max_size=LIMIT, actual_size=size-28)
            stream.write(chunk)
        return size

    async def handle(self, request):
        auth = request.headers.get("X-Drop", "")
        owner = hashlib.sha256(auth.encode()).hexdigest()
        if not hmac.compare_digest(owner, self.current):
            raise web.HTTPForbidden()
        op = request.match_info["op"]
        items = self.collect()
        if op == "list":
            rows = []
            for until, path, size in items:
                if path.name.startswith(owner + "-"):
                    with path.open("rb") as stream:
                        meta = stream.readline(2049).strip().decode("ascii")
                    rows.append(dict(id=path.name[65:], meta=meta, expires=until,
                                     size=size-len(meta)-1-28))
            return web.json_response(rows, headers=HEAD)
        name = owner + "-" + request.headers.get("X-Item", "")
        if not ITEM.fullmatch(name):
            raise web.HTTPBadRequest()
        path = self.root / name
        if op == "put":
            if self.upload.locked():
                raise web.HTTPConflict()
            async with self.upload:
                if path.exists():
                    raise web.HTTPConflict()
                meta = request.headers.get("X-Meta", "")
                if not re.fullmatch(r"[A-Za-z0-9+/]{38,2046}={0,2}", meta):
                    raise web.HTTPBadRequest()
                if len(items) >= 50 or sum(i[2] for i in items) + (request.content_length or LIMIT+28) > 100 * 1024**2:
                    raise web.HTTPInsufficientStorage()
                stream = tempfile.NamedTemporaryFile(dir=self.root, prefix="tmp-", suffix=".part",
                                                     delete=False)
                tmp = Path(stream.name)
                try:
                    with stream:
                        stream.write(meta.encode() + b"\n")
                        try:
                            size = await asyncio.wait_for(self.receive(request, stream), 180)
                        except asyncio.TimeoutError:
                            raise web.HTTPRequestTimeout()
                        if size < 28 or owner != self.current:
                            raise web.HTTPBadRequest()
                    os.replace(tmp, path)
                finally:
                    tmp.unlink(missing_ok=True)
            return web.json_response(True, headers=HEAD)
        if not path.is_file():
            raise web.HTTPNotFound()
        if op == "delete":
            path.unlink()
            return web.json_response(True, headers=HEAD)
        with path.open("rb") as stream:
            stream.readline(2049)
            response = web.StreamResponse(headers=HEAD)
            response.content_length = path.stat().st_size - stream.tell()
            await response.prepare(request)
            while chunk := stream.read(65536):
                await response.write(chunk)
            await response.write_eof()
            return response
