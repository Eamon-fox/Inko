"""Check clipboard paste and restoration with an isolated local Chromium editor."""

from contextlib import ExitStack
from pathlib import Path
import tempfile
from unittest.mock import patch
import app, native, win32gui, time, win32api
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtWebEngineWidgets import QWebEngineView


def spin(t):
    end = time.perf_counter() + t
    while time.perf_counter() < end:
        a.processEvents()
        time.sleep(0.01)


a = QApplication(["WebEditor", "--force-renderer-accessibility"])
v = QWebEngineView()
v.setWindowFlags(Qt.WindowStaysOnTopHint)
v.setGeometry(30, 60, 700, 280)
v.setWindowTitle("Inko · 独立输入测试")
v.setHtml(
    '<meta charset="utf-8"><body style="padding:12px">Inko · Chromium 输入验证<div id="edit" style="height:112px;border:1px solid #999" contenteditable="true"></div><textarea id="ta"></textarea><input id="pw" type="password"/></body>'
)
v.show()
v.raise_()
v.activateWindow()
spin(1.5)
h = int(v.winId())
if native.user.GetForegroundWindow() != h:
    p = (320, 480)
    assert win32gui.GetAncestor(win32gui.WindowFromPoint(p), 2) == h
    old = win32api.GetCursorPos()
    win32api.SetCursorPos(p)
    win32api.mouse_event(2, 0, 0, 0, 0)
    win32api.mouse_event(4, 0, 0, 0, 0)
    spin(0.1)
    win32api.SetCursorPos(old)
assert native.user.GetForegroundWindow() == h


def js(s):
    result = []
    v.page().runJavaScript(s, lambda x: result.append(x))
    spin(0.2)
    return result[0]


def tap():
    assert native.user.GetForegroundWindow() == h
    win32api.keybd_event(native.RIGHT_ALT, 0x38, 1, 0)
    spin(.04)
    win32api.keybd_event(native.RIGHT_ALT, 0x38, 3, 0)
    spin(.23)


with ExitStack() as ctx:
    for target, name in [(app, "spawn"), (app, "CloudStream"), (app.sd, "RawInputStream")]:
        ctx.enter_context(patch.object(target, name))
    ctx.enter_context(patch.object(app.sd, "query_devices", return_value=[]))
    tmp = ctx.enter_context(tempfile.TemporaryDirectory())
    win = app.Main(Path(tmp), test=True)
    ctx.callback(win.store.db.close)
    ctx.callback(win.quit)
    assert win.armed
    win.configured = True
    win.store.set("learn_edits", "0")
    win.store.set("window_hints", "0")
    win.switch(0)
    v.setFocus()
    for node in ("edit", "ta", "pw"):
        js('document.getElementById("' + node + '").focus()')
        t = native.focus()
        if node == "pw":
            assert t is None
            print("password excluded")
            continue
        assert t and t[0] == h
        text = "Inko · 中文 52 English"
        original = app.snapshot_clipboard()
        assert original is not None, "could not preserve existing clipboard"
        before = app.field_text(t)
        assert before == ""
        tap()
        assert win.session and not win.session.stop and native.focus() == t
        tap()
        s = win.session
        assert s and s.stop and s.target == t and not s.changed and native.focus() == t
        s.size = 6
        s.raw = text
        try:
            with patch.object(native, "paste", wraps=native.paste) as paste:
                win.complete(s, text, "")
                spin(1.35)
                assert not win.session and paste.call_count == 1
                revision = paste.call_args.args[1]
                verified = app.verified_paste(t, before, text) is not None
                out = js("document.activeElement." + ("innerText" if node == "edit" else "value"))
                print(node, "two Alt taps, paste once", out == text, "readback", verified, flush=True)
                assert out == text and verified
                assert app.clipboard_revision() != revision, "clipboard was not restored"
        finally:
            if a.clipboard().ownsClipboard() and a.clipboard().text() == text:
                app.restore_clipboard(original, app.clipboard_revision())
                spin(.15)
    v.close()
print("web test passed")
