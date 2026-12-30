"""Interactive right Alt regression. Run separately with production Inko closed."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
import app
import native
import win32api
import win32con as c
import win32gui as gui


def main():
    qt = app.QApplication.instance() or app.QApplication([])
    qt.setQuitOnLastWindowClosed(False)

    def pump(ms):
        until = time.monotonic() + ms / 1000
        while time.monotonic() < until:
            qt.processEvents()
            time.sleep(.004)

    old = gui.GetForegroundWindow()
    with ExitStack() as ctx:
        ctx.callback(lambda: gui.SetForegroundWindow(old) if gui.IsWindow(old) else None)
        wc = gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "InkoHotkeyTest"
        menus = []

        def proc(hwnd, msg, wp, lp):
            if msg == c.WM_SYSCOMMAND and wp & 0xFFF0 == c.SC_KEYMENU:
                menus.append(True)
                return 0
            return gui.DefWindowProc(hwnd, msg, wp, lp)

        wc.lpfnWndProc = proc
        cls = gui.RegisterClass(wc)
        ctx.callback(gui.UnregisterClass, cls, wc.hInstance)
        menu = gui.CreateMenu()
        gui.AppendMenu(menu, c.MF_STRING, 1, "&File")
        top = gui.CreateWindowEx(c.WS_EX_TOPMOST, cls, "Inko · 右 Alt 输入测试",
                                 c.WS_OVERLAPPEDWINDOW, 120, 110, 550, 240, 0, menu, wc.hInstance, None)
        ctx.callback(gui.DestroyWindow, top)
        fields = [gui.CreateWindow("EDIT", "", c.WS_VISIBLE | c.WS_CHILD | c.ES_MULTILINE | c.WS_BORDER,
                                   12, y, 490, 60, top, n, wc.hInstance, None)
                  for n, y in enumerate([10, 90], 2)]
        first, second = fields
        gui.ShowWindow(top, c.SW_SHOW)
        gui.SetForegroundWindow(top)
        gui.SetFocus(first)
        pump(220)

        def send(vk, up=False):
            assert gui.GetForegroundWindow() == top and gui.GetFocus() in fields, "test lost focus"
            flags = (1 if vk == native.RIGHT_ALT else 0) | (2 if up else 0)
            win32api.keybd_event(vk, win32api.MapVirtualKey(vk, 0), flags, 0)
            pump(55)

        def tap():
            send(native.RIGHT_ALT)
            send(native.RIGHT_ALT, True)
            pump(210)

        assert native.focus()[1] == first
        tap()
        print("Unfiltered right Alt menu activations", len(menus), flush=True)
        assert menus
        menus.clear()
        ctx.enter_context(patch.object(app, "spawn"))
        ctx.enter_context(patch.object(app.sd, "RawInputStream"))
        ctx.enter_context(patch.object(app.sd, "query_devices", return_value=[]))
        ctx.enter_context(patch.object(app, "CloudStream"))
        ctx.enter_context(patch.object(app.clipboard_guard, "prepare", side_effect=AssertionError))
        path = ctx.enter_context(tempfile.TemporaryDirectory())
        win = app.Main(Path(path), test=True)
        ctx.callback(win.store.db.close)
        ctx.callback(win.quit)
        assert win.armed
        win.configured = True
        win.store.set("learn_edits", "0")
        win.store.set("window_hints", "0")
        win.switch(0)
        for field in fields:
            tap()
            assert win.session and not win.session.stop, "no start"
            assert gui.GetFocus() == first and not menus
            if field != first:
                gui.SetFocus(field)
            pump(120)
            target = native.focus()
            assert target and target[1] == field
            tap()
            s = win.session
            assert s and s.stop and not s.changed and s.target == target, "stop target changed"
            assert gui.GetFocus() == field and not menus
            s.size = 6
            s.raw = "Inko test 右 Alt"
            win.complete(s, s.raw, "")
            pump(90)
            assert gui.GetWindowText(field) == s.raw and not win.session
        print("Both taps kept focus. Same field and switched field inserted once.", flush=True)
        send(native.RIGHT_ALT)
        send(ord("J"))
        send(ord("J"), True)
        send(native.RIGHT_ALT, True)
        pump(200)
        assert not win.session and not (win32api.GetAsyncKeyState(18) & 0x8000)
        assert gui.GetWindowText(second) == s.raw
        print("Right Alt chord did not toggle dictation or type a letter.", flush=True)
        native.unregister()
        menus.clear()
        tap()
        assert menus and not win.session
        print("Unregister restored menu behavior.", flush=True)


if __name__ == "__main__":
    main()
