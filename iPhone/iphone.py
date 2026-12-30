"""Send to / fetch from a paired Inko mailbox. No relay credential in arguments."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys

import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LIMIT = 20 * 1024**2
TEXT_TAG = "\0inko-text-v1\0"  # NUL cannot occur in an ordinary filename.
TEXT_LIMIT = 256 * 1024


def credentials():
    if sys.platform != "win32":
        return json.loads((Path.home()/".config/inko/drop.json").read_text())
    import win32crypt
    path = Path(os.environ["LOCALAPPDATA"])/"VoiceInkLab/phone.dat"
    cfg = json.loads(win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1])
    if not cfg["paired"]:
        raise ValueError("请先配对 Inko")
    key = bytes.fromhex(cfg["key"])
    room = hashlib.sha256(key).hexdigest()
    return dict(url=cfg["url"], auth=hashlib.sha256(("drop-v1:"+room).encode()).hexdigest(),
                secret=hashlib.sha256(b"inko-file-v1:"+key).hexdigest())


class Client:
    def __init__(self, config):
        self.url = config["url"] + "drop/"
        self.aes = AESGCM(bytes.fromhex(config["secret"]))
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers["X-Drop"] = config["auth"]

    def call(self, op, item="", meta="", data=None):
        r = self.session.post(self.url+op, data=data, headers={"X-Item":item,"X-Meta":meta},
                              timeout=(10, 180), allow_redirects=False)
        if r.status_code != 200:
            raise RuntimeError("Inko HTTP " + str(r.status_code))
        return r.content if op == "get" else r.json()

    def seal(self, aad, data):
        iv = secrets.token_bytes(12)
        return iv + self.aes.encrypt(iv, data, aad.encode())

    def open(self, aad, data):
        return self.aes.decrypt(data[:12], data[12:], aad.encode())

    def send(self, path):
        with path.open("rb") as f:
            data = f.read(LIMIT+1)
        if len(data) > LIMIT:
            raise ValueError("文件超过 20 MiB")
        return self._put(path.name, data)

    def send_text(self, text):
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError("需要非空纯文本")
        data = text.encode("utf-8")
        if len(data) > TEXT_LIMIT:
            raise ValueError("文字超过 256 KiB")
        preview = " ".join(text.split())
        return self._put(TEXT_TAG + preview[:32] + ("…" if len(preview)>32 else ""), data)

    def _put(self, name, data):
        item = "p"+secrets.token_hex(16)
        meta = base64.b64encode(self.seal("name:"+item, name.encode())).decode()
        self.call("put", item, meta, self.seal("data:"+item, data))
        return item

    def files(self):
        for row in self.call("list"):
            item = row["id"]
            if not re.fullmatch("[pc][0-9a-f]{32}", item):
                continue
            try:
                name = self.open("name:"+item, base64.b64decode(row.pop("meta"))).decode()
            except Exception:
                continue
            if item.startswith("p") and name.startswith(TEXT_TAG):
                row["kind"] = "text"
                name = "纯文本"
            yield dict(row, name=name, to="iphone" if item[0]=="p" else "computer")

    def get(self, item, dest):
        data = self.open("data:"+item, self.call("get",item))
        with dest.open("xb") as out:
            out.write(data)
        return len(data)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    sub.add_parser("send").add_argument("file", type=Path)
    text = sub.add_parser("text", help="从标准输入读取 UTF-8 纯文本")
    text.add_argument("--json", action="store_true", help="读取 JSON 字符串，忽略管道附加换行")
    get = sub.add_parser("get")
    get.add_argument("id")
    get.add_argument("destination", type=Path)
    sub.add_parser("delete").add_argument("id")
    args = parser.parse_args()
    if hasattr(args,"id") and not re.fullmatch("[pc][0-9a-f]{32}", args.id):
        parser.error("invalid id")
    client = Client(credentials())
    if args.action == "list":
        print(json.dumps(list(client.files()), ensure_ascii=False))
    elif args.action == "send":
        print(client.send(args.file))
    elif args.action == "text":
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        print(client.send_text(json.loads(raw) if args.json else raw))
    elif args.action == "get":
        print(client.get(args.id, args.destination), "bytes")
    else:
        print(client.call("delete",args.id))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, FileExistsError, FileNotFoundError, ValueError) as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit("Inko transfer failed: "+type(exc).__name__)
