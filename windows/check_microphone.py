"""Opt-in local test. Real mic and button, simulated keys, temporary profile, no cloud."""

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
        patch.object(app, "spawn"),
        patch.object(app.native, "register", return_value=True),
        patch.object(app.native, "unregister"),
        patch.object(app.native, "escape"),
        patch.object(app.native, "focus", return_value=None),
        patch.object(app.native, "insert", side_effect=AssertionError),
        patch.object(app, "CloudStream") as cloud,
    ):
        w = app.Main(Path(tmp), test=True)
        w.monitor.stop()
        assert w.hot == "右 Alt" and not w.configured
        w.secret.setText("sk-" + "x" * 24)
        w.finish_setup()
        cloud.return_value.done = threading.Event()

        def tap():
            # Exercise the same queued notification as the real right-Alt listener.
            assert app.native.user.PostThreadMessageW(
                app.win32api.GetCurrentThreadId(), app.native.ALT_MESSAGE, 0, 0
            )
            qt.processEvents()
            qt.processEvents()

        try:
            frames = []
            actions = [("按钮", w.record.click, 0), ("右 Alt", tap, 0)]
            default_id = app.sd.default.device[0]
            index = w.device.findData(default_id)
            if index > 0:
                actions.append(("指定设备", w.record.click, index))
            for name, action, device in actions:
                w.store.set("device", w.device.itemText(device))
                w.lastpress = 0
                action()
                if not w.session:
                    raise RuntimeError(w.feedback.text())
                session = w.session
                assert w.bar.state == "listening" and session.stream.active
                for _ in range(22):
                    qt.processEvents()
                    time.sleep(0.025)
                action()
                assert session.stream is None and session.stop
                assert len(session.chunks) >= 2
                assert all(len(chunk) == 2560 for chunk in session.chunks)
                frames.append(f"{name}={len(session.chunks) * 1280}")
                assert cloud.return_value.audio.put.call_count == len(session.chunks)
                w.cancel()
                cloud.reset_mock()
            return "OK 16000 Hz mono int16 frames: " + ", ".join(frames)
        finally:
            w.quit()
            w.store.db.close()


def main():
    log = Path(os.environ["TEMP"]) / "Inko-mic-check.txt"
    try:
        result = check()
    except Exception as error:
        log.write_text(
            "FAILED " + type(error).__name__ + (" " + str(error) if type(error) is RuntimeError else ""),
            "utf8",
        )
        return 1
    log.write_text(result, "utf8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
