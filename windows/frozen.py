"""Windows distribution entry point. Smoke test uses a disposable, offline profile."""
import os
import sys


def smoke():
    import tempfile
    from pathlib import Path

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    try:
        import app
        import hotwords
        import websocket
        from faster_whisper import WhisperModel
        from engine import OpenCC

        qt = app.QApplication([])
        app.native.register = lambda hot: True
        app.native.unregister = lambda: None
        app.native.escape = lambda active: None
        app.sd.query_devices = lambda: []
        app.Main.prepare = lambda self: None
        app.Main.setup_tray = lambda self: None
        with tempfile.TemporaryDirectory() as folder:
            win = app.Main(Path(folder), test=True)
            win.monitor.stop()
            win.test_key()
            win.handle_hotkey()
            ok = (win.stack.currentIndex() == 4 and win.session is None and hotwords.STARTER
                  and OpenCC("t2s").convert("語") == "语" and (app.ROOT / "samples/1.wav").is_file())
            qt.removeNativeEventFilter(win.events)
            win.store.db.close()
            if not ok:
                raise RuntimeError("Incomplete Windows distribution")
    except Exception:
        import traceback
        Path(tempfile.gettempdir(), "Inko-smoke.log").write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    return 0


if __name__ == "__main__":
    from pathlib import Path

    runtime = Path(sys.executable).parent
    # The ._pth file isolates imports from any Python installation on the PC.
    dll_dirs = [os.add_dll_directory(str(runtime / name))
                for name in (".", "pywin32_system32", "PySide6", "shiboken6", "numpy.libs", "av.libs", "ctranslate2")
                if (runtime / name).is_dir()]
    os.environ["QT_PLUGIN_PATH"] = str(runtime / "PySide6" / "plugins")
    if "--check-microphone" in sys.argv:
        from check_microphone import main
        sys.exit(main())
    if "--self-check" in sys.argv:
        sys.exit(smoke())
    import app
    app.main()
