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
        import phone
        import touch_learning
        import touch_compare
        import qrcode
        import requests
        from floating_mic import FloatingMic

        qt = app.QApplication([])
        app.native.register = lambda hot: True
        app.native.unregister = lambda: None
        app.native.escape = lambda active: None
        app.sd.query_devices = lambda: []
        app.Main.setup_tray = lambda self: None
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "phone.dat"
            config = dict(url="https://example.invalid/", token="x"*64, key="ab"*32, paired=False)
            phone.store(path, config)
            assert phone.read(path) == config
            assert Path(requests.certs.where()).is_file()
            qr = qrcode.QRCode()
            qr.add_data(config["url"])
            assert qr.get_matrix()
            win = app.Main(Path(folder), test=True)
            win.monitor.stop()
            win.test_key()
            win.handle_hotkey()
            ok = (win.stack.currentIndex() == 4 and win.session is None and hotwords.STARTER
                  and not win.configured and win.hot == "右 Alt" and (app.ROOT / "samples/1.wav").is_file())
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
                for name in (".", "pywin32_system32", "PySide6", "shiboken6", "numpy.libs")
                if (runtime / name).is_dir()]
    os.environ["QT_PLUGIN_PATH"] = str(runtime / "PySide6" / "plugins")
    if "--check-microphone" in sys.argv:
        from check_microphone import main
        sys.exit(main())
    if "--self-check" in sys.argv:
        sys.exit(smoke())
    import app
    app.main()
