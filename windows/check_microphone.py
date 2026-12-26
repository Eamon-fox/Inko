"""Opt-in local test. Simulated Alt events, real mic, no cloud, storage or key injection."""

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from pathlib import Path
import time
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import threading


def check():
    import app

    qt = app.QApplication([])
    assert qt.platformName() == "offscreen"
    with (
        TemporaryDirectory() as tmp,
        patch.object(app.Main, "prepare", lambda self: None),
        patch.object(app.native, "register", return_value=True),
        patch.object(app.native, "unregister"),
        patch.object(app.native, "escape"),
        patch.object(app.native, "focus", return_value=None),
        patch.object(app.native, "insert", side_effect=AssertionError),
        patch.object(app, "CloudStream") as cloud,
        patch.object(app.Main, "process", lambda self, session: None),
    ):
        w = app.Main(Path(tmp), test=True)
        w.monitor.stop()
        w.mode = 2
        w.hot = "右 Alt"
        cloud.return_value.done = threading.Event()

        def tap():
            for down in (True, False):
                with patch.object(
                    app.win32api,
                    "GetAsyncKeyState",
                    side_effect=lambda k: 32768 if down and k == 165 else 0,
                ):
                    w.tick()

        try:
            frames = []
            for i in range(2):
                w.lastpress = 0
                tap()
                if not w.session:
                    raise RuntimeError(w.feedback.text())
                session = w.session
                assert w.bar.state == "listening" and session.stream.active
                for _ in range(22):
                    qt.processEvents()
                    time.sleep(0.025)
                tap()
                assert session.stream is None and session.stop
                assert len(session.chunks) >= 2
                assert all(len(chunk) == 2560 for chunk in session.chunks)
                frames.append(len(session.chunks) * 1280)
                assert cloud.return_value.audio.put.call_count == len(session.chunks)
                w.cancel()
                cloud.reset_mock()
            return "OK right_alt=2 start_stop_cycles, sample_rate=16000, frames=" + str(frames)
        finally:
            w.quit()
            w.store.db.close()


if __name__ == "__main__":
    log = Path(os.environ["LOCALAPPDATA"]) / "VoiceInkLab" / "mic-check.txt"
    try:
        result = check()
    except Exception as error:
        log.write_text(
            "FAILED " + type(error).__name__ + (" " + str(error) if type(error) is RuntimeError else ""),
            "utf8",
        )
        sys.exit(1)
    log.write_text(result, "utf8")
