"""Run the floating control beside the installed Inko without a second audio client."""
import os
import sys
from pathlib import Path
import ctypes
import win32api
import win32con
import win32event
import win32gui
import win32process
import psutil
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from floating_mic import FloatingMic

sys.path.insert(0, str(Path(__file__).parent / "vendor"))
import native

TITLE = "Inko · 语音输入"
INSTALL = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Inko"


def desktop_thread():
    hwnd = win32gui.FindWindow(None, TITLE)
    if not hwnd:
        return None
    try:
        thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        exe = Path(psutil.Process(pid).exe())
        if exe == INSTALL / "runtime" / "pythonw.exe":
            return thread
    except (psutil.Error, win32gui.error):
        pass
    return None


def toggle():
    # Use the same thread message as Inko's existing right-Alt hook.
    # Do not synthesize a global modifier or change the foreground window.
    thread = desktop_thread()
    return bool(thread and native.user.PostThreadMessageW(thread, native.ALT_MESSAGE, 0, 0))


def state():
    thread = desktop_thread()
    if not thread:
        return "offline"
    states = []

    def inspect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if not style & win32con.WS_EX_TRANSPARENT:
            return
        name = native.automation.ElementFromHandle(hwnd).CurrentName
        if name in ("录音中", "处理中"):
            states.append("listening" if name == "录音中" else "busy")

    try:
        win32gui.EnumThreadWindows(thread, inspect, None)
    except Exception:
        # The installed bar may be hidden before the accessibility query finishes.
        pass
    return states[0] if states else "idle"


def main():
    mutex = win32event.CreateMutex(None, False, "Local\\InkoFloatingMicDev")
    if win32api.GetLastError() == 183:
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Inko.FloatingMic.Dev")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    menu = QMenu()
    mic = FloatingMic(menu, toggle, state)
    mic.refresh()
    tray = QSystemTrayIcon(QIcon(mic.grab()))
    tray.setToolTip("Inko · 悬浮麦克风")
    menu.addAction("退出悬浮麦克风", app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda why: mic.action.setChecked(True) if why == QSystemTrayIcon.Trigger else None)
    tray.show()
    if mic.action.isChecked():
        win32gui.ShowWindow(int(mic.winId()), win32con.SW_SHOWNOACTIVATE)
    app.exec()


if __name__ == "__main__":
    main()
