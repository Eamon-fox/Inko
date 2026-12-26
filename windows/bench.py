import wave, time, json
from engine import *


def run():
    writer = LocalWriter()
    recog = Whisper()
    results = []
    try:
        start = time.perf_counter()
        recog.load()
        writer.chat("检查一下这个项目。", [])
        print("Warmup", time.perf_counter() - start)
        for path in sorted((ROOT / "samples").glob("*.wav")):
            with wave.open(str(path)) as f:
                pcm = f.readframes(f.getnframes())
            start = time.perf_counter()
            assert voiced(pcm)
            raw = recog.recognize(pcm, DEFAULT_WORDS)
            mid = time.perf_counter()
            text = tidy(raw, DEFAULT_WORDS)
            answer = writer.chat(text, DEFAULT_WORDS)
            out, note = checked(text, answer)
            end = time.perf_counter()
            row = dict(
                id=path.stem,
                audio=round(len(pcm) / 32000, 3),
                raw=raw,
                out=out,
                note=note,
                asr=round(mid - start, 3),
                rewrite=round(end - mid, 3),
                total=round(end - start, 3),
            )
            results.append(row)
            print(row)
        (ROOT / "benchmark.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf8")
    finally:
        writer.close()


if __name__ == "__main__":
    run()
