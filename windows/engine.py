"""Audio level checks and initial dictionary entries."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "vendor"))
import numpy as np

DEFAULT_WORDS = [
    ("Codex", ""),
    ("ChatGPT", ""),
    ("Python", ""),
    ("API", ""),
    ("GitHub", ""),
    ("config.yaml", ""),
    ("timeout", ""),
]


def voiced(pcm):
    # The common path only needs six active frames. Stop scanning once found.
    if len(pcm) < 5120:
        return False
    data = np.frombuffer(pcm, dtype=np.int16)
    frames = data[:len(data) // 320 * 320].reshape(-1, 320)
    active = 0
    for offset in range(0, len(frames), 128):
        block = frames[offset:offset + 128].astype(np.float32)
        power = np.einsum("ij,ij->i", block, block) / 320
        active += np.count_nonzero(power > 110 ** 2)
        if len(pcm) >= 8000 and active >= 6:
            return True
    # Short or quiet speech must stand out from the local floor for at least
    # four adjacent frames. Reject steady noise, DC, clicks and high-frequency hiss.
    for offset in range(0, len(frames), 96):
        block = frames[max(0, offset - 8):offset + 96].astype(np.float32)
        block -= block.mean(axis=1, keepdims=True)
        rms = np.sqrt(np.einsum("ij,ij->i", block, block) / 320)
        if rms.max() < 45:
            continue
        floor = np.partition(rms, len(rms) // 5)[len(rms) // 5]
        sign = block >= 0
        crossings = np.count_nonzero(sign[:, 1:] != sign[:, :-1], axis=1)
        speech = (rms >= max(45, floor * 1.8)) & (crossings >= 3) & (crossings <= 96)
        if np.any(speech[:-3] & speech[1:-2] & speech[2:-1] & speech[3:]):
            return True
    return False
