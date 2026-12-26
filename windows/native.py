"""Windows hotkeys and text insertion. Only the selected target may receive input."""

import ctypes as c
from ctypes import wintypes as wt
import win32gui, win32api, win32con
import comtypes.client

uia = comtypes.client.GetModule("UIAutomationCore.dll")
automation = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
user = c.windll.user32
user.GetForegroundWindow.restype = wt.HWND


class GUI(c.Structure):
    _fields_ = (
        [("cbSize", wt.DWORD), ("flags", wt.DWORD)]
        + [(s, wt.HWND) for s in ("active", "focus", "capture", "menu", "move", "caret")]
        + [("bounds", wt.RECT)]
    )


class KI(c.Structure):
    _fields_ = [
        ("key", wt.WORD),
        ("scan", wt.WORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class MI(c.Structure):
    _fields_ = [
        ("x", wt.LONG),
        ("y", wt.LONG),
        ("data", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("extra", c.c_size_t),
    ]


class Data(c.Union):
    _fields_ = [("ki", KI), ("mi", MI)]


class Input(c.Structure):
    _fields_ = [("type", wt.DWORD), ("data", Data)]


def focus():
    top = user.GetForegroundWindow()
    info = GUI()
    info.cbSize = c.sizeof(info)
    if not top or not user.GetGUIThreadInfo(0, c.byref(info)) or not info.focus:
        return None
    try:
        el = automation.GetFocusedElement()
        if el.CurrentIsPassword or not el.CurrentIsEnabled or el.CurrentIsOffscreen:
            return None
        # Edit, Custom (including Chromium contenteditable) and Document.
        if el.CurrentControlType not in (50004, 50025, 50030):
            return None
        if el.GetCurrentPropertyValue(30046) is True:
            return None  # Value.IsReadOnly
        ident = tuple(el.GetRuntimeId() or [])
        if not ident or user.GetForegroundWindow() != top:
            return None
        name = win32gui.GetClassName(info.focus).lower()
        if name == "edit" and win32gui.GetWindowLong(info.focus, win32con.GWL_STYLE) & (
            win32con.ES_PASSWORD | win32con.ES_READONLY
        ):
            return None
        # Chromium also exposes non-editable pages as Documents. Require a
        # writable value, editable text range or a native caret on generic roles.
        if el.CurrentControlType != 50004 and not info.caret:
            writable = el.GetCurrentPropertyValue(30043) and not el.GetCurrentPropertyValue(30046)
            if not writable:
                pat = el.GetCurrentPattern(uia.UIA_TextPatternId)
                if not pat:
                    return None
                doc = pat.QueryInterface(uia.IUIAutomationTextPattern).DocumentRange
                if doc.GetAttributeValue(uia.UIA_IsReadOnlyAttributeId) != False:
                    return None
        return top, info.focus, el.CurrentProcessId, ident
    except Exception:
        return None


def ready(target):
    return bool(target and focus() == target and not any(
        win32api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)
    ))


def classic(target):
    return win32gui.GetClassName(target[1]).lower() == "edit"


def insert(text, target):
    """Direct replacement for Win32 EDIT. No synthetic Return or Tab."""
    if not text.strip() or not ready(target) or not classic(target):
        return False
    hwnd = target[1]
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
    if style & (win32con.ES_PASSWORD | win32con.ES_READONLY):
        return False
    if any(ch in text for ch in "\r\n\t") and not style & win32con.ES_MULTILINE:
        return False
    delivered, _ = win32gui.SendMessageTimeout(
        hwnd, win32con.EM_REPLACESEL, 1, text, win32con.SMTO_ABORTIFHUNG, 500
    )
    return bool(delivered)


def paste(target, revision):
    """Submit one Ctrl+V in a single SendInput call. Never retry partial delivery."""
    events = (Input * 4)()
    for event, (key, flags) in zip(events, ((17, 0), (86, 0), (86, 2), (17, 2))):
        event.type = 1  # INPUT_KEYBOARD
        event.data.ki = KI(key, 0, flags, 0, 0)
    if not ready(target) or user.GetClipboardSequenceNumber() != revision:
        return False
    if user.GetForegroundWindow() != target[0]:
        return False
    return user.SendInput(4, events, c.sizeof(Input)) == 4


KEYS = {"F8": 0x77, "F9": 0x78, "F10": 0x79, "F7": 0x76, "右 Alt": 0xA5, "右 Ctrl": 0xA3}


def register(key):
    if key.startswith("右"):
        return True
    return bool(user.RegisterHotKey(None, 91, 0x4000, KEYS[key]))


def unregister():
    user.UnregisterHotKey(None, 91)


def escape(on):
    if on:
        return user.RegisterHotKey(None, 92, 0x4000, 27)
    user.UnregisterHotKey(None, 92)
