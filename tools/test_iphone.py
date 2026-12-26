"""Run the shortcut and simulated relay tests without real credentials or deployment."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
src = root / "iPhone"
env = dict(os.environ, VOICEINK_ENDPOINT="https://example.invalid/voiceink/transcribe")
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    for name in ("server.py", "mobile_hints.py", "test_mobile.py", "shortcut.py"):
        shutil.copyfile(src / name, work / name)
    shutil.copyfile(root / "windows" / "hotwords.py", work / "hotwords.py")
    shutil.copyfile(root / "shared" / "lab.txt", work / "lab.txt")
    private = work / "private"
    private.mkdir()
    for name, value in {"words.json": "[]", "dashscope": "sk-" + "example",
                        "phone": "x" * 36, "word_token": "sample"}.items():
        (private / name).write_text(value, encoding="utf-8")
    for test in ("shortcut.py", "test_mobile.py"):
        subprocess.run([sys.executable, "-E", "-B", str(work / test)],
                       cwd=work, env=env, check=True)
