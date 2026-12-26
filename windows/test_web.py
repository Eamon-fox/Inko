"""Check clipboard paste and restoration with an isolated local Chromium editor."""

import app, engine, native, win32gui, time, win32api, sys, os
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


v.setFocus()
for node in ("edit", "ta", "pw"):
    js('document.getElementById("' + node + '").focus()')
    info = native.automation.GetFocusedElement()
    t = native.focus()
    print(node, info.CurrentControlType, info.CurrentIsPassword, t, flush=True)
    if node == "pw":
        assert t is None
        continue
    assert t and t[0] == h
    text = "Inko · 中文 52 English"
    original = app.snapshot_clipboard()
    assert original is not None, "could not preserve existing clipboard"
    before = app.field_text(t)
    assert before == ""
    revision = app.copy_result(text)
    assert revision is not None
    try:
        assert native.paste(t, revision)
        spin(0.3)
        verified = app.verified_paste(t, before, text) is not None
        out = js("document.activeElement." + ("innerText" if node == "edit" else "value"))
        print("match", out == text, "readback", verified, flush=True)
        assert out == text and verified
        assert app.clipboard_revision() == revision, "clipboard changed during test"
    finally:
        app.restore_clipboard(original, revision)
        spin(0.15)
v.close()
print("web test passed")
