"""One DashScope Message session per utterance. No text-model request."""

import json, queue, re, select, threading, uuid
from collections import Counter
import websocket
from hotwords import bounded

MODEL = "qwen-audio-3.1-asr-flash-message"
ENDPOINT = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"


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
    def __init__(self, key, words=(), polish=True, *, model=MODEL, connector=None):
        self.key = key
        self.model = model
        self.audio = queue.Queue()
        self.done = threading.Event()
        self.abort = threading.Event()
        self.parts = {}
        self.ok = False
        self.usage = {}
        self.error = "连接失败"
        self.params = dict(
            format="pcm",
            sample_rate=16000,
            disfluency_removal_enabled=polish,
            intermediate_result_enabled=False,
        )
        self.words = words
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
                code = str(data["header"].get("error_code", "")).lower()
                self.error = (
                    "检查阿里云百炼密钥或模型权限"
                    if any(s in code for s in ["auth", "access", "denied", "invalidapi"])
                    else "阿里云百炼服务拒绝请求，请检查模型 ID 和额度"
                )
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
            if self.abort.is_set() or ws.getstatus() != 101:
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
            self.error = "检查阿里云百炼密钥或模型权限" if exc.status_code in (401, 403) else "阿里云百炼连接未成功"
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
