"""Single-device, in-memory relay. No recording, transcript, or credential logs."""

import asyncio, collections, hmac, io, json, os, re, time, uuid
from pathlib import Path
from aiohttp import web, ClientSession, ClientTimeout, WSMsgType
import av
from mobile_hints import MobileHints

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "private"
MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 300
URL = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
DEFAULT_MODEL = "qwen-audio-3.1-asr-flash-message"


def message_model(value):
    model = value.strip()
    if model.lower().startswith("sk-") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", model):
        return DEFAULT_MODEL
    return model


MODEL = message_model(os.environ.get("VOICEINK_MODEL_ID", ""))
KEY = (PRIVATE / "dashscope").read_text().strip()
TOKEN = (PRIVATE / "phone").read_text().strip()
HINTS = MobileHints(PRIVATE)
assert KEY.startswith("sk-") and len(TOKEN) > 32
HEAD = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
pending = asyncio.Semaphore(2)
hits = collections.deque()
av.logging.set_level(av.logging.PANIC)


class BadAudio(Exception):
    pass


def decode(data):
    if data[4:8] == b"ftyp":
        fmt = "mov"
    elif data[:4] == b"\x1aE\xdf\xa3":
        fmt = "webm"
    elif data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        fmt = "wav"
    elif data[:4] == b"caff":
        fmt = "caf"
    elif data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3"):
        fmt = "mp3"
    else:
        raise BadAudio("请发送快捷指令录制的音频文件")
    out = bytearray()

    def add(frame):
        out.extend(bytes(frame.planes[0])[: frame.samples * 2])
        if len(out) > MAX_SECONDS * 32000:
            raise BadAudio("口述请控制在 5 分钟内")

    try:
        with av.open(
            io.BytesIO(data),
            mode="r",
            format=fmt,
            options={"protocol_whitelist": "pipe", "enable_drefs": "0", "use_absolute_path": "0"},
        ) as f:
            if not f.streams.audio or f.streams.video:
                raise BadAudio("请选择纯音频")
            track = f.streams.audio[0]
            if track.codec_context.name not in (
                "aac",
                "alac",
                "mp3",
                "mp3float",
                "pcm_s16le",
                "pcm_s24le",
                "pcm_s32le",
                "pcm_f32le",
                "pcm_s16be",
                "pcm_f32be",
                "ima4",
                "adpcm_ima_qt",
                "opus",
            ):
                raise BadAudio("暂不支持这个录音格式")
            conv = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in f.decode(track):
                for r in conv.resample(frame):
                    add(r)
            for r in conv.resample(None):
                add(r)
    except BadAudio:
        raise
    except Exception:
        raise BadAudio("录音解码失败，请重新录制") from None
    if len(out) < 3200:
        raise BadAudio("录音太短")
    return bytes(out)


async def recognize(session, audio, terms):
    async with session.ws_connect(
        URL, headers={"Authorization": "Bearer " + KEY}, max_msg_size=1 << 20, compress=0
    ) as ws:
        task = uuid.uuid4().hex

        async def send(action, payload):
            await ws.send_json(
                {"header": {"action": action, "task_id": task, "streaming": "duplex"}, "payload": payload}
            )

        async def event():
            msg = await ws.receive()
            if msg.type not in (WSMsgType.TEXT, WSMsgType.BINARY):
                raise RuntimeError()
            v = json.loads(msg.data)
            e = v["header"]["event"]
            if e == "task-failed":
                raise RuntimeError()
            return e, v.get("payload", {})

        params = dict(
            format="pcm",
            sample_rate=16000,
            disfluency_removal_enabled=True,
            intermediate_result_enabled=False,
        )
        if terms:
            params["vocabulary"] = terms
        await send(
            "run-task",
            dict(
                task_group="audio",
                task="asr",
                function="recognition",
                model=MODEL,
                parameters=params,
                input={},
            ),
        )
        if (await event())[0] != "task-started":
            raise RuntimeError()
        done = False

        async def upload():
            nonlocal done
            for i in range(0, len(audio), 3200):
                await ws.send_bytes(audio[i : i + 3200])
                await asyncio.sleep(0.004)
            await send("finish-task", {"input": {}})
            done = True

        async def collect():
            parts = {}
            tokens = None
            while True:
                e, p = await event()
                tokens = (p.get("usage") or {}).get("input_tokens", tokens)
                if e == "task-finished":
                    if not done:
                        raise RuntimeError()
                    return "".join(parts[i] for i in sorted(parts)), tokens
                if e != "result-generated":
                    continue
                s = p.get("output", {}).get("sentence") or {}
                if not s.get("heartbeat") and s.get("sentence_end", s.get("end_time") is not None):
                    parts[int(s["sentence_id"])] = s.get("text", "")

        async with asyncio.TaskGroup() as g:
            g.create_task(upload())
            result = g.create_task(collect())
        return result.result()


def error(reason, status):
    return web.json_response({"error": reason}, status=status, headers=HEAD)


def match(s, actual):
    return bool(actual) and hmac.compare_digest(s.encode(), actual.encode())


async def transcribe(req):
    if not match(req.headers.get("X-VoiceInk-Token", ""), TOKEN):
        return error("设备凭据无效", 401)
    return await transcribe_authorized(req)


async def transcribe_authorized(req):
    now = time.monotonic()
    while hits and now - hits[0] > 60:
        hits.popleft()
    if pending.locked() or len(hits) >= 20:
        return error("操作过于频繁，请稍后重试", 429)
    if req.content_length and req.content_length > MAX_BYTES:
        return error("录音过大", 413)
    hits.append(now)
    async with pending:
        try:
            async with asyncio.timeout(50):
                data = await req.read()
                audio = await asyncio.to_thread(decode, data)
                terms = HINTS.select()
                text, tokens = await recognize(req.app[CLIENT], audio, terms)
                if not text.strip():
                    return error("没有听清，请重新口述", 422)
                HINTS.remember(text)
                return web.json_response({"text": text, "hotwords": len(terms), "input_tokens": tokens}, headers=HEAD)
        except web.HTTPRequestEntityTooLarge:
            return error("录音过大", 413)
        except BadAudio as exc:
            return error(str(exc), 422)
        except TimeoutError:
            return error("请求超时，请稍后重试", 504)
        except Exception:
            return error("千问暂时不可用，请稍后重试", 502)


async def add_word(req):
    path = PRIVATE / "word_token"
    if not path.exists() or not match(req.headers.get("X-VoiceInk-Token", ""), path.read_text().strip()):
        return error("设备凭据无效", 401)
    if req.content_length is not None and not 0 < req.content_length <= 256:
        return error("请输入单个词条", 400)
    try:
        body = bytearray()
        async with asyncio.timeout(5):
            async for chunk in req.content.iter_chunked(257):
                body.extend(chunk)
                if len(body) > 256:
                    return error("请输入单个词条", 400)
        word = body.decode("utf8")
        ok = HINTS.confirm(word)
    except (UnicodeError, TimeoutError):
        ok = False
    result = "已保存到手机词典，7 天内优先提示" if ok else "未保存，请输入 2 到 32 个有效字符"
    return web.json_response({"message": result}, headers=HEAD)


async def landing(req):
    return web.Response(
        text=(ROOT / "install.html").read_text(),
        content_type="text/html",
        headers={
            **HEAD,
            "Content-Security-Policy": "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        },
    )


async def js(req):
    return web.Response(
        text=(ROOT / "install.js").read_text(), content_type="text/javascript", headers=HEAD
    )


async def download(req):
    if (
        not req.content_length
        or req.content_length > 512
        or req.content_type != "application/x-www-form-urlencoded"
    ):
        return error("安装链接无效", 403)
    form = await req.post()
    ticket = PRIVATE / "ticket"
    if (
        not ticket.exists()
        or time.time() - ticket.stat().st_mtime > 86400
        or not match(form.get("ticket", ""), ticket.read_text().strip())
    ):
        return error("安装链接已过期，请重新生成", 403)
    extra = req.path == "/install/word"
    path = PRIVATE / ("word.shortcut" if extra else "voice.shortcut")
    if req.path == "/install/setup":
        return web.json_response({"signed": path.is_file(), "word": (PRIVATE / "word.shortcut").is_file(), "token": TOKEN}, headers=HEAD)
    if not path.exists():
        return error("安装文件尚未准备好", 503)
    return web.Response(
        body=path.read_bytes(),
        content_type="application/octet-stream",
        headers={
            **HEAD,
            "Content-Disposition": ("attachment; filename=\"Inko-Word.shortcut\"; filename*=UTF-8''Inko%20%E5%8A%A0%E8%AF%8D.shortcut" if extra else "attachment; filename=\"Inko.shortcut\"; filename*=UTF-8''Inko.shortcut"),
        },
    )


CLIENT = web.AppKey("client", ClientSession)


async def client_context(app):
    async with ClientSession(timeout=ClientTimeout(total=50, sock_connect=7), trust_env=False) as session:
        app[CLIENT] = session
        yield


def make_app():
    app = web.Application(client_max_size=MAX_BYTES + 1)
    app.cleanup_ctx.append(client_context)
    app.router.add_post("/transcribe", transcribe)
    app.router.add_post("/word", add_word)
    app.router.add_post("/install/word", download)
    app.router.add_get("/install/", landing)
    app.router.add_get("/install/app.js", js)
    app.router.add_post("/install/download", download)
    app.router.add_post("/install/setup", download)
    credential = PRIVATE / "input_token"
    if credential.exists():
        from phone_relay import install
        install(app, credential.read_text().strip(), transcribe_authorized)
    return app


if __name__ == "__main__":
    web.run_app(
        make_app(), host="127.0.0.1", port=18126, access_log=None, print=None, handler_cancellation=True
    )
