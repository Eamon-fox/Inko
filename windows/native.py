"""Windows hotkeys and text insertion. Only the selected target may receive input."""

import ctypes as c
import threading
import time
from ctypes import wintypes as wt
import win32gui, win32api, win32con
import comtypes.client

uia = comtypes.client.GetModule("UIAutomationCore.dll")
automation = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
user = c.windll.user32
user.GetForegroundWindow.restype = wt.HWND
user.GetClipboardSequenceNumber.restype = wt.DWORD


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


PHONE_MOUSE_TAG = 0x494E4B50  # Inko phone pointer, not a physical mouse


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


class TerminalTarget(tuple):
    """The active Windows Terminal pane, for dictation only."""


def terminal_element(el, top):
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(top), c.byref(pid))
    return (el.CurrentControlType == 50020 and el.CurrentClassName == "TermControl"
            and el.CurrentHasKeyboardFocus and el.CurrentProcessId == pid.value
            and win32gui.GetClassName(top) == "CASCADIA_HOSTING_WINDOW_CLASS")


def terminal_prefix(target):
    """Read only the bounded range immediately before a collapsed console cursor."""
    try:
        el = automation.GetFocusedElement()
        if (not terminal_element(el, target[0]) or el.CurrentIsPassword
                or tuple(el.GetRuntimeId() or ()) != target[3] or el.CurrentProcessId != target[2]):
            return None
        pat = el.GetCurrentPattern(uia.UIA_TextPatternId)
        selection = pat.QueryInterface(uia.IUIAutomationTextPattern).GetSelection()
        if selection.Length != 1:
            return None
        cursor = selection.GetElement(0)
        if cursor.CompareEndpoints(0, cursor, 1) != 0:
            return None
        cursor.MoveEndpointByUnit(0, 0, -256)
        return cursor.GetText(1024)
    except Exception:
        return None


def focus(*, dictation=False):
    top = user.GetForegroundWindow()
    info = GUI()
    info.cbSize = c.sizeof(info)
    if not top or not user.GetGUIThreadInfo(0, c.byref(info)) or not info.focus:
        return None
    try:
        el = automation.GetFocusedElement()
        if el.CurrentIsPassword or not el.CurrentIsEnabled or el.CurrentIsOffscreen:
            return None
        # Terminal exposes its screen as read-only Text, not a writable Value.
        if dictation and terminal_element(el, top):
            ident = tuple(el.GetRuntimeId() or ())
            if ident and user.GetForegroundWindow() == top:
                return TerminalTarget((top, info.focus, el.CurrentProcessId, ident))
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
    return bool(target and focus(dictation=isinstance(target, TerminalTarget)) == target and not any(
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


PHONE_KEYS = {"tab": 0x09, "enter": 0x0D, "backspace": 0x08, "left": 0x25, "right": 0x27}


PHONE_GESTURES = {
    "tasks": (91, 9), "desktop": (91, 68),
    "recentWindow": (18, 9),
}

# Owned by the pointer process. Z-order seeds the ring only once.
_window_ring = []


def _phone_windows():
    found = []
    def collect(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowTextLength(hwnd):
                return
            style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            if style & (win32con.WS_EX_TOOLWINDOW | 0x08000000):  # WS_EX_NOACTIVATE
                return
            if not (style & win32con.WS_EX_APPWINDOW) and win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return
            if win32gui.GetClassName(hwnd) in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                return
            cloaked = wt.DWORD()
            c.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), 14, c.byref(cloaked), c.sizeof(cloaked))
            if not cloaked.value:
                found.append(hwnd)
        except win32gui.error:
            pass  # Closed during enumeration.
    win32gui.EnumWindows(collect, None)
    return found


def _window_step(ring, visible, current, step):
    ring[:] = [hwnd for hwnd in ring if hwnd in visible]
    ring.extend(hwnd for hwnd in visible if hwnd not in ring)
    if not ring:
        return None
    if current not in ring:
        return ring[0 if step > 0 else -1]
    return ring[(ring.index(current) + step) % len(ring)]


def cycle_phone_window(step, deadline=None):
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 16, 17, 18, 91, 92)):
        return "busy"
    current = user.GetForegroundWindow()
    visible = _phone_windows()
    if current and current not in visible:
        current = win32gui.GetAncestor(current, 3)  # GA_ROOTOWNER for a modal dialog
    target = _window_step(_window_ring, visible, current, step)
    if not target or current == target:
        return "pointer"
    if deadline is not None and time.monotonic() >= deadline:
        return "expired"
    if win32gui.IsIconic(target):
        user.ShowWindowAsync(wt.HWND(target), win32con.SW_RESTORE)
    if deadline is not None and time.monotonic() >= deadline:
        return "unknown"
    if not user.SetForegroundWindow(wt.HWND(target)):
        # Windows may deny foreground activation until it receives an Alt press.
        if (phone_gesture((18,), deadline=deadline) != "pointer"
                or (deadline is not None and time.monotonic() >= deadline)
                or not user.SetForegroundWindow(wt.HWND(target))):
            return "unknown"
    return "pointer"


def phone_clipboard_key(name, window=None, deadline=None):
    key = {"copy": ord("C"), "paste": ord("V")}.get(name)
    window = window or user.GetForegroundWindow()
    if not key or not window:
        return "focus"
    result = phone_gesture((win32con.VK_CONTROL, key), window, deadline=deadline)
    return "pressed" if result == "pointer" else result


def phone_gesture(keys, window=None, deadline=None):
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 16, 17, 18, 91, 92, keys[-1])):
        return "busy"
    count = len(keys)
    events = (Input * (2 * count))()
    for i, key in enumerate(keys + keys[::-1]):
        flags = win32con.KEYEVENTF_EXTENDEDKEY if key == 91 else 0
        if i >= count:
            flags |= win32con.KEYEVENTF_KEYUP
        events[i].type = 1
        events[i].data.ki = KI(key, 0, flags, 0, 0)
    if window is not None and user.GetForegroundWindow() != window:
        return "focus"
    if deadline is not None and time.monotonic() >= deadline:
        return "expired"
    sent = user.SendInput(len(events), events, c.sizeof(Input))
    if 0 < sent < len(events):
        held = min(sent, len(events) - sent)
        release = (Input * held)(*events[-held:])
        user.SendInput(held, release, c.sizeof(Input))
    return "pointer" if sent == len(events) else "unknown"


def phone_pointer(action, x, y, *, deadline=None, arm=None):
    """Only the isolated pointer helper may inject phone gestures."""
    if action in ("nextWindow", "prevWindow") and x == y == 0:
        return cycle_phone_window(1 if action == "nextWindow" else -1, deadline)
    if action in PHONE_GESTURES and x == y == 0:
        return phone_gesture(PHONE_GESTURES[action], deadline=deadline)
    if action in ("move", "drag"):
        flags = (win32con.MOUSEEVENTF_MOVE,)
    elif action in ("down", "up") and x == y == 0:
        flags = (win32con.MOUSEEVENTF_LEFTDOWN if action == "down" else win32con.MOUSEEVENTF_LEFTUP,)
    elif action == "scroll" and x == 0 and abs(y) <= 8:
        flags = (win32con.MOUSEEVENTF_WHEEL,)
    elif action in ("left", "right") and x == y == 0:
        flags = ((win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP) if action == "left"
                 else (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP))
    else:
        return "unknown"
    blocked = () if action == "up" else (2, 16, 17, 18, 91, 92)
    if action not in ("drag", "up"):
        blocked = (1,) + blocked
    if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in blocked):
        return "busy"
    events = (Input * len(flags))()
    for event, flag in zip(events, flags):
        event.data.mi = MI(x, y, 0, flag, 0, 0) if action in ("move", "drag") else MI(
            0, 0, y * 120, flag, 0, 0)
        event.data.mi.extra = PHONE_MOUSE_TAG
    if deadline is not None and time.monotonic() >= deadline:
        return "expired"
    if action == "down" and arm is not None and not arm(deadline):
        return "expired"
    sent = user.SendInput(len(flags), events, c.sizeof(Input))
    if sent == 1 and len(flags) == 2:
        # A partial click accepted only the down event. Never replay the click.
        user.SendInput(1, (Input * 1)(events[1]), c.sizeof(Input))
    return "pointer" if sent == len(flags) else "unknown"


def phone_key(target, name, deadline=None):
    """One key down/up pair, never a chord, repeat or arbitrary key code."""
    vk = PHONE_KEYS.get(name)
    if not vk or not ready(target) or win32api.GetAsyncKeyState(vk) & 0x8000:
        return "focus"
    events = (Input * 2)()
    extended = win32con.KEYEVENTF_EXTENDEDKEY if name in ("left", "right") else 0
    for event, flags in zip(events, (extended, extended | win32con.KEYEVENTF_KEYUP)):
        event.type = 1
        event.data.ki = KI(vk, 0, flags, 0, 0)
    if user.GetForegroundWindow() != target[0]:
        return "focus"
    if deadline is not None and time.monotonic() >= deadline:
        return "expired"
    return "pressed" if user.SendInput(2, events, c.sizeof(Input)) == 2 else "unknown"


def paste_status(target, revision, deadline):
    """Submit one Ctrl+V in a single SendInput call. Never retry partial delivery."""
    events = (Input * 4)()
    for event, (key, flags) in zip(events, ((17, 0), (86, 0), (86, 2), (17, 2))):
        event.type = 1  # INPUT_KEYBOARD
        event.data.ki = KI(key, 0, flags, 0, 0)
    if not ready(target) or user.GetClipboardSequenceNumber() != revision:
        return "focus"
    if user.GetForegroundWindow() != target[0]:
        return "focus"
    if time.monotonic() >= deadline:
        return "expired"
    sent = user.SendInput(4, events, c.sizeof(Input))
    if 0 < sent < 4:
        # Release only keys whose down event was accepted. Never repeat V.
        held = min(sent, 4-sent)
        user.SendInput(held, (Input * held)(*events[-held:]), c.sizeof(Input))
    return "pressed" if sent == 4 else "unknown"


def unicode_input(target, text, deadline):
    """Fallback for unavailable clipboard data. No chords, tabs or newlines."""
    if not text or len(text) > 4096 or not all(ch.isprintable() or ch == " " for ch in text):
        return "busy"
    units = memoryview(text.encode("utf-16-le")).cast("H")
    events = (Input * (2 * len(units)))()
    for i, unit in enumerate(units):
        for up in (0, 1):
            event = events[2*i + up]
            event.type = 1
            event.data.ki = KI(0, unit, 4 | (2 * up), 0, 0)
    if not ready(target) or user.GetForegroundWindow() != target[0]:
        return "focus"
    if time.monotonic() >= deadline:
        return "expired"
    return "pressed" if user.SendInput(len(events), events, c.sizeof(Input)) == len(events) else "unknown"


KEYS = {"右 Alt": 0xA5, "右 Ctrl": 0xA3, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F7": 0x76}


# Deliver a bare right Alt only to Inko. Letting it reach the foreground app
# can activate a menu and remove the caret before we capture the stop target.
RIGHT_ALT = KEYS["右 Alt"]
ALT_MESSAGE = win32con.WM_APP + 115
_HOOK = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, wt.WPARAM, wt.LPARAM)
user.SetWindowsHookExW.argtypes = [c.c_int, _HOOK, wt.HINSTANCE, wt.DWORD]
user.SetWindowsHookExW.restype = wt.HANDLE
user.CallNextHookEx.argtypes = [wt.HANDLE, c.c_int, wt.WPARAM, wt.LPARAM]
user.CallNextHookEx.restype = c.c_ssize_t
user.UnhookWindowsHookEx.argtypes = [wt.HANDLE]


class _KeyEvent(c.Structure):
    _fields_ = [("key", wt.DWORD), ("scan", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", c.c_size_t)]


class RightAlt:
    """Hold back the modifier until we know whether this is a tap or a shortcut."""

    def __init__(self):
        self.owner = win32api.GetCurrentThreadId()
        self.pending = False
        self.installed = False
        self.started = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="Inko Right Alt")

    def start(self):
        self.thread.start()
        self.started.wait()
        return self.installed

    def close(self):
        if self.thread.is_alive():
            user.PostThreadMessageW(self.thread.native_id, win32con.WM_QUIT, 0, 0)
            self.thread.join(1)

    def _run(self):
        # The UI thread can be busy opening audio or querying UI Automation.
        # Keep the hook's message pump independent and never do either here.
        callback = _HOOK(self._hook)
        msg = wt.MSG()
        try:
            user.PeekMessageW(c.byref(msg), None, 0, 0, 0)
            hook = user.SetWindowsHookExW(13, callback, win32api.GetModuleHandle(None), 0)
            self.installed = bool(hook)
        finally:
            self.started.set()
        if self.installed:
            try:
                while user.GetMessageW(c.byref(msg), None, 0, 0) > 0:
                    pass
            finally:
                user.UnhookWindowsHookEx(hook)
                self.installed = False

    def _hook(self, code, message, address):
        if code == 0 and self.consume(_KeyEvent.from_address(address)):
            return 1
        return user.CallNextHookEx(None, code, message, address)

    def consume(self, event):
        if event.extra == _REPLAY and event.flags & 0x10:
            return False
        up = event.flags & 0x80
        if event.key == RIGHT_ALT:
            if up:
                if not self.pending:
                    return False
                self.pending = False
                user.PostThreadMessageW(self.owner, ALT_MESSAGE, 0, 0)
                return True
            if not self.pending:
                # Includes layouts where AltGr is sent as left Ctrl + right Alt.
                if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in
                       (16, 17, 18, 91, 92, RIGHT_ALT)):
                    return False
                self.pending = True
            return True
        if not self.pending or up:
            return False

        # A second key means a shortcut. Submit both downs in order. Physical
        # key-ups then pass through normally. Never retain or log the other key.
        self.pending = False
        pair = (Input * 2)()
        for item in pair:
            item.type = 1
        pair[0].data.ki = KI(RIGHT_ALT, 0x38, 1, 0, _REPLAY)
        pair[1].data.ki = KI(event.key, event.scan, event.flags & 1, 0, event.extra)
        return user.SendInput(2, pair, c.sizeof(Input)) == 2


_REPLAY = 0x494E4B4F
_right_alt = None


def register(key):
    global _right_alt
    if key == "右 Alt":
        if _right_alt is None:
            listener = RightAlt()
            if not listener.start():
                return False
            _right_alt = listener
        return _right_alt.installed
    if key == "右 Ctrl":
        return True
    return bool(user.RegisterHotKey(None, 91, 0x4000, KEYS[key]))


def unregister():
    global _right_alt
    if _right_alt is not None:
        _right_alt.close()
        _right_alt = None
    user.UnregisterHotKey(None, 91)


def escape(on):
    if on:
        return user.RegisterHotKey(None, 92, 0x4000, 27)
    user.UnregisterHotKey(None, 92)
