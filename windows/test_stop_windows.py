"""Interactive regression with two disposable Windows EDITs and no speech service."""
from pathlib import Path
import sys,os
import tempfile
from unittest.mock import patch
from contextlib import ExitStack
import win32gui as w, win32con as c
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app
from PySide6.QtTest import QTest

qt=app.QApplication([])
qt.setQuitOnLastWindowClosed(False)
with ExitStack() as ctx:
    for obj, attr, val in [(app.native,'register',True),
         (app.native,'unregister',None),(app.native,'escape',None),(app.sd,'query_devices',[]),
         (app,'spawn',None)]:
        ctx.enter_context(patch.object(obj,attr,lambda *a, value=val, **kw: value))
    ctx.enter_context(patch.object(app.sd,'RawInputStream'))
    path=ctx.enter_context(tempfile.TemporaryDirectory())
    win=app.Main(Path(path),test=True)
    ctx.callback(win.store.db.close)
    ctx.callback(win.quit)
    ctx.enter_context(patch.object(app, 'CloudStream'))
    win.configured=True
    win.switch(0)
    win.store.set("learn_edits","0")
    def box(x):
        h=w.CreateWindowEx(8,'EDIT','',0x10CF0080,x,220,520,185,0,0,0,None)
        ctx.callback(w.DestroyWindow,h)
        w.ShowWindow(h,5)
        return h
    first,second=box(330),box(890)
    def select(h):
        try:
            w.SetForegroundWindow(h)
        except Exception:
            pass
        if w.GetForegroundWindow()!=h:
            import win32api
            pt=w.ClientToScreen(h,(65,65))
            assert w.WindowFromPoint(pt)==h
            old=win32api.GetCursorPos()
            win32api.SetCursorPos(pt)
            win32api.mouse_event(2,0,0,0,0)
            win32api.mouse_event(4,0,0,0,0)
            QTest.qWait(100)
            win32api.SetCursorPos(old)
        w.SetFocus(h)
        QTest.qWait(100)
        assert w.GetForegroundWindow()==h
        assert app.native.focus() and app.native.focus()[0]==h
    def toggle():
        win.lastpress=0
        win.toggle()
    def finish(text):
        s=win.session
        s.size=7
        s.raw=text
        win.complete(s,text,'')
        QTest.qWait(300)
        assert not win.session
    original=app.snapshot_clipboard()
    assert original is not None
    start=app.clipboard_revision()
    marker="本机测试 · 52"
    fallback="切换后复制 · 52"
    try:
        select(first)
        with patch.object(app.native,'focus',side_effect=AssertionError("early focus")):
            toggle()
        select(second)
        toggle()
        assert win.session.target[0]==second and not win.session.changed
        finish(marker)
        assert w.GetWindowText(first)=="" and w.GetWindowText(second)==marker
        assert app.clipboard_revision()==start
        print("before stop: second field only, clipboard unchanged")
        toggle()
        toggle()
        select(first)
        finish(fallback)
        assert w.GetWindowText(first)=="" and w.GetWindowText(second)==marker
        assert qt.clipboard().text()==fallback
        print("after stop: neither field altered; Ctrl+V available")
        assert len(win.store.history())==2
    finally:
        if qt.clipboard().ownsClipboard() and qt.clipboard().text() in (marker,fallback):
            app.restore_clipboard(original,app.clipboard_revision())
            QTest.qWait(120)
