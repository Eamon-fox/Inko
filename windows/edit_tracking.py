"""Short-lived local correction tracking for one successful external insertion."""

import ctypes
import difflib
import re
import threading
import time
import win32api
import win32con
import win32gui
import native
from hotwords import VALID, UNIT_KEYS

WINDOW = 15.0
INTERVAL = 1.0
DEBOUNCE = 0.100
LIMIT = 4096
TOKEN = re.compile(r"[a-zA-Z0-9_+#.-]+")
PRIVATE = re.compile(r"(?i)(?:sk[-_]|gh[pousr]_|github_pat_|akia|bearer\b|eyJ|[0-9a-f]{16,}|\d{7,})")
PUNCT = ' \t\n，,。！!？?；;：:、"“”‘’()（）'


def clean(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\u200b", "").strip()


def replacement(original, edited, lex):
    """Return just a likely replacement spelling, never a sentence or a pure append."""
    a, b = original.strip(PUNCT), edited.strip(PUNCT)
    if not a or not b or a == b or len(b) < 0.2 * len(a) or abs(len(a) - len(b)) > 32:
        return None
    # A single compact change. Expand a partial English correction to the entire token.
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    i, j = len(a), len(b)
    while i > start and j > start and a[i - 1] == b[j - 1]:
        i -= 1
        j -= 1
    if i - start > 36 or j - start > 36:
        return None
    trim_suffix = j == start and (start == len(b) or not TOKEN.fullmatch(b[start]))
    if j == start:
        if not start or not TOKEN.fullmatch(b[start - 1]):
            return None
        if trim_suffix and (i - start > 3 or not TOKEN.fullmatch(a[start:i])):
            return None
        start -= 1
    if start == len(a) or a in b:
        # Only accept a suffix fix like RTC -> RTCB before unchanged text.
        if not (start and TOKEN.fullmatch(a[start - 1]) and TOKEN.fullmatch(b[start])):
            return None
        if start == len(a) and (j - start > 3 or original == a and not lex.match(b[-32:])):
            return None
    if not a[start:i].strip() and not (
        start and TOKEN.fullmatch(a[start - 1]) and TOKEN.fullmatch(b[start])
    ):
        return None
    while start and TOKEN.fullmatch(b[start - 1]) and TOKEN.fullmatch(b[start]):
        start -= 1
    while j < len(b) and TOKEN.fullmatch(b[j - 1]) and TOKEN.fullmatch(b[j]):
        j += 1
        i += 1
    old = a[start:i].strip(PUNCT + ".")
    word = b[start:j].strip(PUNCT + ".")
    if not old or old == word or not VALID.fullmatch(word):
        return None
    if old in word and word.startswith(old) and word[len(old) :].startswith(" "):
        return None
    if word.isdecimal() or PRIVATE.search(word) or any(ch in old for ch in "\n，。！？；"):
        return None
    if (start and b[start - 1] in "@/\\:=#") or (j < len(b) and b[j] in "@/\\="):
        return None
    key = word.casefold()
    existing = lex.terms.get(key)
    if old.casefold() == key or trim_suffix:
        return word if existing == word and key not in UNIT_KEYS else None
    # Keep infrequent whole-sentence replacements and deletions out of the dictionary.
    diff = difflib.SequenceMatcher(None, old, word, autojunk=False)
    common = sum(m.size for m in diff.get_matching_blocks())
    if len(old) - common > len(a) * 0.5 or len(old) + len(word) - 2 * common > 2 * len(a):
        return None
    if len(old) > max(12, len(word) * 2) or len(old.split()) > 3:
        return None
    if existing:
        return existing if existing == word else None
    # Only propose new technical spellings. Ordinary prose and digits are ignored.
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.+#-]*(?: [a-zA-Z0-9_.+#-]+){0,2}", word):
        return None
    if not (re.search("[A-Z0-9_.+#-]", word) or (len(word) >= 4 and re.search("[\u4e00-\u9fff]", old))):
        return None
    if (
        word in a
        or len(word) > 24
        or len(old) > 18
        or (word.startswith(old) and edited.startswith(original))
    ):
        return None
    return word


class Trace:
    """In-memory anchors isolate the inserted span from the rest of the field."""

    def __init__(self, text, lex, now):
        self.text = clean(text)
        self.lex = lex
        self.deadline = now + WINDOW
        self.initial = now
        self.anchor = None
        self.previous = self.text
        self.term = None
        self.changed = now

    def removed(self):
        if not self.term:
            return set()
        return set(self.lex.match(self.text)).difference(self.lex.match(self.previous))

    def sample(self, value, now, enter=False):
        if value is None:
            return False
        value = clean(value)
        if self.anchor is None:
            if not self.text or len(value) > LIMIT:
                return False
            if self.text not in value:
                return now - self.initial < 1.3
            if value.count(self.text) != 1:
                return False
            left, _, right = value.partition(self.text)
            self.anchor = left, right
            return True
        if not value:
            if not enter:
                self.term = None
            return False
        left, right = self.anchor
        if (
            not value.startswith(left)
            or not value.endswith(right)
            or len(value) < len(left) + len(right)
        ):
            self.term = None
            return False
        current = value[len(left) : len(value) - len(right)]
        if current != self.previous:
            if self.term and current.startswith(self.previous) and current[len(self.previous)] in PUNCT:
                return True
            self.changed = now
            self.previous = current
            self.term = replacement(self.text, current, self.lex)
            if self.term:
                self.deadline = now + WINDOW
        return True


def same_focus(target):
    info = native.GUI()
    info.cbSize = ctypes.sizeof(info)
    return (
        native.user.GetForegroundWindow() == target[0]
        and native.user.GetGUIThreadInfo(0, ctypes.byref(info))
        and info.focus == target[1]
    )


def field_value(el, target):
    """Bounded read of an already-verified focused input. No screen or clipboard."""
    if (
        el.CurrentIsPassword
        or not el.CurrentIsEnabled
        or el.CurrentIsOffscreen
        or el.CurrentControlType not in (50004, 50025, 50030)
        or not target[3]
        or el.CurrentProcessId != target[2]
        or tuple(el.GetRuntimeId() or ()) != target[3]
        or el.GetCurrentPropertyValue(30046) is True
    ):
        return None
    h = el.CurrentNativeWindowHandle
    if h and h == target[1] and win32gui.GetClassName(h).lower() == "edit":
        if win32gui.GetWindowLong(h, win32con.GWL_STYLE) & win32con.ES_PASSWORD:
            return None

        def query(message, n=0, p=0):
            ok, x = win32gui.SendMessageTimeout(h, message, n, p, win32con.SMTO_ABORTIFHUNG, 60)
            if not ok:
                raise TimeoutError()
            return x

        if query(win32con.WM_GETTEXTLENGTH) > LIMIT:
            return None
        buf = ctypes.create_unicode_buffer(LIMIT + 2)
        query(win32con.WM_GETTEXT, len(buf), ctypes.addressof(buf))
        text = buf.value
    else:
        uia = native.uia
        pat = el.GetCurrentPattern(uia.UIA_TextPatternId)
        if pat:
            text = pat.QueryInterface(uia.IUIAutomationTextPattern).DocumentRange.GetText(LIMIT + 1)
        elif el.CurrentControlType == 50004:
            pat = el.GetCurrentPattern(uia.UIA_ValuePatternId)
            if not pat:
                return None
            text = pat.QueryInterface(uia.IUIAutomationValuePattern).CurrentValue
        else:
            return None
    return text if text is not None and len(text) <= LIMIT else None


def read_field(api, target):
    if not same_focus(target):
        return None
    value = field_value(api.GetFocusedElement(), target)
    if not same_focus(target):
        return None
    return value


def monitor(trace, target, stop, read, clock=time.monotonic):
    """Only input activity timestamps and Enter state. No typed characters or hook."""
    last_input = win32api.GetLastInputInfo()
    periodic = clock() + 0.065
    due = float("inf")
    last_enter = -100
    pressed = False
    while not stop.wait(0.025):
        now = clock()
        if not same_focus(target):
            break
        stamp = win32api.GetLastInputInfo()
        if stamp != last_input:
            last_input = stamp
            due = now + DEBOUNCE
        down = bool(win32api.GetAsyncKeyState(win32con.VK_RETURN) & 0x8000)
        if down and not pressed:
            last_enter = now
            due = now
        pressed = down
        if now >= min(periodic, due, trace.deadline):
            value = read()
            now = clock()
            if stop.is_set() or not trace.sample(value, now, now - last_enter < 0.8):
                break
            if now >= trace.deadline:
                break
            periodic = now + (0.14 if trace.anchor is None else INTERVAL)
            due = float("inf")
    # Ignore unfinished fragments if the user leaves immediately after a keystroke.
    if clock() - trace.changed >= 0.25 or clock() - last_enter < 0.8:
        return trace.term


class EditWatcher:
    def __init__(self, notify):
        self.notify = notify
        self.gate = threading.Lock()
        self.stop = None
        self.generation = 0
        self.trace = None

    def finish(self):
        # A new dictation may begin before the 15-second timer expires.
        trace = self.trace
        self.cancel()
        if trace and trace.term and time.monotonic() - trace.changed >= 0.5:
            return trace.term, trace.removed()
        return None, set()

    def cancel(self):
        self.generation += 1
        if self.stop:
            self.stop.set()
        self.stop = None
        self.trace = None

    def start(self, target, text, lex):
        self.cancel()
        if not target or not target[3] or not text.strip() or len(text) > LIMIT:
            return
        stop = self.stop = threading.Event()
        generation = self.generation
        trace = self.trace = Trace(text, lex, time.monotonic())

        def run():
            import comtypes

            if not self.gate.acquire(timeout=0.25):
                if not stop.is_set():
                    self.notify(generation, "")
                return
            try:
                comtypes.CoInitialize()
                try:
                    if stop.is_set():
                        return
                    api = comtypes.client.CreateObject(
                        native.uia.CUIAutomation, interface=native.uia.IUIAutomation
                    )
                    term = monitor(trace, target, stop, lambda: read_field(api, target))
                    del api
                    if not stop.is_set():
                        self.notify(generation, term or "")
                finally:
                    comtypes.CoUninitialize()
            except Exception:
                # Inaccessible or closed providers are never grounds for learning.
                if not stop.is_set():
                    self.notify(generation, "")
                return
            finally:
                self.gate.release()

        threading.Thread(target=run, name="Inko corrections", daemon=True).start()
