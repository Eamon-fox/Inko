"""Interactive regression. Writes only to an isolated EDIT box and temp database."""

from app import *
import tempfile
from ctypes import windll, create_unicode_buffer
from PySide6.QtTest import QTest
import win32clipboard


def wait_for(fn, secs=5):
    start = time.perf_counter()
    while not fn():
        QApplication.processEvents()
        time.sleep(0.01)
        if time.perf_counter() - start > secs:
            raise AssertionError("timeout " + str(fn))


def rig():
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    app.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as path:
        win = Main(Path(path), test=True)
        win.prepare()
        dest = win32gui.CreateWindowEx(8, "EDIT", "", 0x10CF0080, 200, 150, 1040, 200, 0, 0, 0, None)
        try:
            assert win.armed and win.hot == "F8"
            win32gui.ShowWindow(dest, 5)
            wait_for(lambda: not win.loading, 190)
            try:
                win32gui.SetForegroundWindow(dest)
            except win32gui.error:
                pass
            if (
                native.user.GetForegroundWindow() != dest
                and win32gui.WindowFromPoint((620, 290)) == dest
            ):
                oldpos = win32api.GetCursorPos()
                win32api.SetCursorPos((620, 290))
                win32api.mouse_event(2, 0, 0, 0, 0)
                win32api.mouse_event(4, 0, 0, 0, 0)
                QTest.qWait(100)
                win32api.SetCursorPos(oldpos)
            assert native.user.GetForegroundWindow() == dest
            win32gui.SetFocus(dest)
            print("Native test target", dest, native.focus())
            assert native.focus()[0] == dest
            wait_for(lambda: not win.loading, 190)
            print(win.backend_msg)
            assert win.backend_msg == "本机 AI 就绪"
            original = sd.RawInputStream

            class Sample:
                active = True

                def __init__(self, **kw):
                    self.cb = kw["callback"]

                def start(self):
                    with wave.open("samples/1.wav") as f:
                        data = f.readframes(f.getnframes())
                    self.cb(data, len(data) // 2, None, sd.CallbackFlags())

                def close(self):
                    pass

                def abort(self):
                    pass

            sd.RawInputStream = Sample

            def press(key=0x77):
                assert native.user.GetForegroundWindow() == dest and win.armed
                win32api.keybd_event(key, 0, 0, 0)
                win32api.keybd_event(key, 0, 2, 0)
                QTest.qWait(60)

            clip = windll.user32.GetClipboardSequenceNumber()
            press()
            print("Key check", win.lastpress, win.session, win.feedback.text())
            wait_for(lambda: win.session is not None, 1)
            assert not win.session.stop
            QTest.qWait(250)
            win.bar.grab().save("ui-bar.png")
            t = time.perf_counter()
            press()
            wait_for(lambda: win.session is None, 20)
            wait_for(lambda: len(win32gui.GetWindowText(dest)) >= 8)
            QTest.qWait(45)
            out = win32gui.GetWindowText(dest)
            print("End to input", time.perf_counter() - t, out)
            assert all(k in out for k in ("config.yaml", "timeout", "60", "别改")) and "30" not in out
            assert windll.user32.GetClipboardSequenceNumber() == clip
            assert len(win.store.history()) == 1
            win.switch(1)
            win.grab().scaledToWidth(960, Qt.SmoothTransformation).save("ui1.png")
            win.switch(0)
            press()
            QTest.qWait(250)
            press(27)
            assert win.session is None and len(win.store.history()) == 1
            print("cancel passed")
            win32gui.SetWindowText(dest, "")
            QTest.qWait(230)
            press()
            QTest.qWait(250)
            press()
            QTest.qWait(169)
            press()
            wait_for(lambda: win.session is None)
            assert len(win.store.history()) == 2 and "已跳过润色" in win.store.history()[0][-1]
            assert win32gui.GetWindowText(dest) == win.store.history()[0][2]
            print("skip passed")
            QTest.qWait(250)
            press()
            QTest.qWait(250)
            press()
            alt = win32gui.CreateWindowEx(8, "EDIT", "", 0x10CF0080, 210, 160, 850, 180, 0, 0, 0, None)
            try:
                win32gui.SetForegroundWindow(alt)
                win32gui.SetFocus(alt)
                wait_for(lambda: win.session is None)
                assert not win32gui.GetWindowText(alt) and "未写入" in win.store.history()[0][-1]
                print("target change passed")
            finally:
                win32gui.DestroyWindow(alt)
            assert len(win.store.history("timeout")) == 3
            win.store.correct(1, "测试词")
            assert win.store.history("测试词")[0][3] == "测试词"
            win.store.delete(1)
            assert len(win.store.history()) == 2
            win.store.word("别名", "别明")
            assert tidy("别明", win.store.words()) == "别明"
            win.store.remove("别名")
            assert tidy("别明", win.store.words()) == "别明"
            print("history and dictionary passed")
            sd.RawInputStream = original
        finally:
            win32gui.DestroyWindow(dest)
            win.quit()
            win.store.db.close()


if __name__ == "__main__":
    rig()
