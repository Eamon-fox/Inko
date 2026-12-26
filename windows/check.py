"""Additional synthetic evaluation. Reuse the live app's local inference process."""

from engine import *
import wave, psutil

folder = ROOT / "holdout"
processes = [
    p
    for p in psutil.process_iter(["name", "cmdline"])
    if p.info["name"] == "pythonw.exe"
    and (p.info["cmdline"] or [""])[-1] == "app.py"
    and Path(p.cwd()) == ROOT
]
assert len(processes) == 1
runtime = next(
    p for p in processes[0].children() if p.name().lower() == "ollama.exe" and p.cmdline()[-1] == "serve"
)
port = next(
    c.laddr.port for c in runtime.connections() if c.status == "LISTEN" and c.laddr.ip == "127.0.0.1"
)


class Shared(LocalWriter):
    def start(self):
        self.url = "http://127.0.0.1:" + str(port)


w = Shared()
model = Whisper()
model.load()
w.chat("请先分析一下。", [])
data = []
for i, ref in enumerate(json.loads((folder / "reference.json").read_text("utf-8-sig")), 1):
    with wave.open(str(folder / f"{i}.wav")) as f:
        pcm = f.readframes(f.getnframes())
    start = time.perf_counter()
    raw = model.recognize(pcm, list(reversed(DEFAULT_WORDS)))
    mid = time.perf_counter()
    src = tidy(raw, DEFAULT_WORDS)
    out, note = checked(src, w.chat(src, DEFAULT_WORDS))
    end = time.perf_counter()
    data.append(
        dict(
            id=i,
            ref=ref,
            raw=raw,
            out=out,
            note=note,
            seconds=round(len(pcm) / 32000, 3),
            asr=round(mid - start, 3),
            total=round(end - start, 3),
        )
    )
    print(i, out, note, data[-1]["total"])
(folder / "result.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
print("p50", np.median([r["total"] for r in data]))
