"""One DashScope Message session per utterance. No text-model request."""

import json, queue, re, select, threading, uuid
from collections import Counter
import websocket
from hotwords import bounded

MODEL = "qwen-audio-3.1-asr-flash-message"
ENDPOINT = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"


def valid_key(value):
    return bool(re.fullmatch(r"sk-[A-Za-z0-9_.-]{10,300}", value))


def rejection(code="", status=None):
    # Do not expose raw service responses or headers in the UI or logs.
    code = str(code).lower()
    if status == 429 or "throttl" in code or "ratelimit" in code:
        return "请求过于频繁，请稍后重试"
    if status == 402 or any(s in code for s in ("quota", "arrear", "balance")):
        return "请检查阿里云百炼账户余额和模型额度"
    if status == 401 or "apikey" in code or "authentication" in code:
        return "密钥验证失败，请确认使用北京地域的完整 API Key"
    if status == 403 or any(s in code for s in ("auth", "access", "denied", "permission")):
        return "没有访问权限，请检查密钥所属地域和模型授权"
    if "model" in code or "parameter" in code or status == 400:
        return "请检查模型 ID 是否存在并兼容 Message 语音识别"
    return "阿里云百炼拒绝请求，请检查密钥、模型 ID 和额度"


def normalized_model(value):
    model = value.strip()
    if model.lower().startswith("sk-") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", model):
        return None
    return model


def vocabulary(words):
    if isinstance(words, dict):
        return bounded(words.items())
    return bounded((term.strip(), 4) for term, _ in words)


def suspicious(text, seconds):
    tokens = re.findall(r"[a-z]{2,}", text.lower())
    repeated = max(Counter(tokens).values(), default=0)
    return len(re.sub(r"[\W_]", "", text)) > max(32, 12 * seconds) or repeated >= max(8, seconds * 0.8)


class CloudStream:
    def __init__(self, key, words=(), polish=True, *, model=MODEL, connector=None, probe_only=False):
        self.key = key
        self.model = model
        self.audio = queue.Queue()
        self.done = threading.Event()
        self.abort = threading.Event()
        self.parts = {}
        self.ok = False
        self.usage = {}
        self.error = "无法连接阿里云百炼，请检查网络后重试"
        self.params = dict(
            format="pcm",
            sample_rate=16000,
            disfluency_removal_enabled=polish,
            intermediate_result_enabled=False,
        )
        self.probe_only = probe_only
        self.words = () if probe_only else words
        self.ws = None
        self.connector = connector or websocket.create_connection
        threading.Thread(target=self._stream, daemon=True).start()

    def _stream(self):
        task = uuid.uuid4().hex

        def send(action, payload):
            ws.send(
                json.dumps(
                    dict(
                        header=dict(action=action, task_id=task, streaming="duplex"),
                        payload=payload,
                    ),
                    ensure_ascii=False,
                )
            )

        def accept():
            data = json.loads(ws.recv())
            if data["header"]["event"] == "task-failed":
                self.error = rejection(data["header"].get("error_code", ""))
                raise RuntimeError()
            return data["header"]["event"], data.get("payload", {})

        ws = None
        try:
            if not self.key:
                self.error = "缺少密钥"
                return
            ws = self.connector(
                ENDPOINT,
                header={"Authorization": "Bearer " + self.key},
                timeout=8,
                redirect_limit=0,
            )
            self.ws = ws
            if self.abort.is_set():
                return
            if ws.getstatus() != 101:
                self.error = rejection(status=ws.getstatus())
                return
            # Freeze the best local result available when the socket is ready.
            # Never wait for an accessibility provider on this thread.
            vocab = vocabulary(self.words() if callable(self.words) else self.words)
            if vocab:
                self.params["vocabulary"] = vocab
            self.words = ()
            send(
                "run-task",
                dict(
                    task_group="audio",
                    task="asr",
                    function="recognition",
                    model=self.model,
                    parameters=self.params,
                    input={},
                ),
            )
            if accept()[0] != "task-started" or self.abort.is_set():
                return
            if self.probe_only:
                self.ok = True
                return
            # Keep TLS reads and writes on one thread, including audio queued
            # during the handshake. A quiet server must not stall the mic.
            ws.settimeout(8)
            sent = False
            sock = getattr(ws, "sock", None)
            while not self.abort.is_set():
                if not sent:
                    try:
                        chunk = self.audio.get(timeout=0.08)
                    except queue.Empty:
                        chunk = b""
                    if self.abort.is_set():
                        return
                    if chunk is None:
                        send("finish-task", {"input": {}})
                        sent = True
                    else:
                        if chunk:
                            ws.send_binary(chunk)
                        if sock is None or not (sock.pending() or select.select([sock], [], [], 0)[0]):
                            continue
                event, payload = accept()
                if payload.get("usage"):
                    self.usage.update(payload["usage"])
                if event == "result-generated":
                    s = payload.get("output", {}).get("sentence") or {}
                    if s.get("heartbeat"):
                        continue
                    if s.get("sentence_end", s.get("end_time") is not None):
                        self.parts[int(s["sentence_id"])] = s.get("text", "")
                elif event == "task-finished":
                    self.ok = sent and not self.abort.is_set()
                    if not self.ok:
                        self.error = "音频上传不完整"
                    return
        except websocket.WebSocketBadStatusException as exc:
            self.error = rejection(status=exc.status_code)
        except (websocket.WebSocketTimeoutException, TimeoutError):
            self.error = "连接超时，请检查网络后重试"
        except Exception:
            pass
        finally:
            self.key = ""
            self.done.set()
            self.abort.set()
            self.audio.put(None)
            if ws:
                try:
                    ws.close(timeout=0)
                except Exception:
                    pass

    def finish(self, timeout=8):
        self.audio.put(None)
        if not self.done.wait(timeout):
            self.error = "阿里云百炼请求超时"
            self.cancel()
        if self.ok:
            text = "".join(self.parts[k] for k in sorted(self.parts))
            if text.strip():
                return text
            self.error = "阿里云百炼没有返回文字"
        raise RuntimeError(self.error)

    def cancel(self):
        self.abort.set()
        self.done.set()
        self.audio.put(None)
        if self.ws:
            try:
                self.ws.shutdown()
            except Exception:
                pass
