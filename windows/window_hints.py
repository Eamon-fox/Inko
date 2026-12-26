"""Ephemeral on-device window matching. Never return or persist window text."""

import json
import ctypes
import psutil
import win32con
import time
import threading
from collections import deque
from datetime import datetime
import win32gui, win32process
import native
from hotwords import Ranking, DAY, bounded, STARTER


def boosts(store, lex):
    raw = store.get("correction_boosts_v1", "{}")
    records = json.loads(raw)
    now = time.time()
    valid = {w: t for w, t in records.items() if w.casefold() in lex.terms and now - 7 * DAY < t <= now}
    if len(valid) != len(records):
        store.set("correction_boosts_v1", json.dumps(valid))
    return valid


def boost_word(store, rank, word):
    word = rank.lex.terms.get(word.casefold())
    if not word:
        return
    records = boosts(store, rank.lex)
    now = time.time()
    records[word] = now
    store.set("correction_boosts_v1", json.dumps(records))
    rank.observe_terms([word], now, corrected=True)
    rank.refresh(now)


def recent_model(store):
    rank = Ranking(store.words(), STARTER)
    from storage import unlock

    # Optional one-time migration. Only daily counts of existing spellings, no transcripts.
    seed = store.get("prior_counts_v1")
    events = []
    if seed:
        cutoff = time.time() - 30 * DAY
        days = json.loads(seed)
        valid = {d: counts for d, counts in days.items() if int(d) >= cutoff}
        if len(valid) != len(days):
            store.set("prior_counts_v1", json.dumps(valid) if valid else "")
        for d, counts in valid.items():
            hits = {rank.lex.terms[w]: n for w, n in counts.items() if w in rank.lex.terms}
            events.append((int(d), hits))
    history = store.db.execute(
        """SELECT stamp,final,raw,note FROM history
        WHERE stamp>=datetime('now','localtime','-30 days') AND engine NOT LIKE '%样本%'
        ORDER BY id DESC LIMIT 2500"""
    ).fetchall()
    for stamp, final, raw, note in reversed(history):
        if "异常重复" in note or "未写入" in note:
            continue
        try:
            t = datetime.fromisoformat(stamp).timestamp()
            result = rank.lex.match(unlock(final))
            if not result:
                continue
            corrected = set(result) - set(rank.lex.match(unlock(raw)))
            events.append((t, result))
            for w in corrected:
                rank.edits[w] = t
        except Exception:
            continue
    for w, t in boosts(store, rank.lex).items():
        spelling = rank.lex.terms[w.casefold()]
        events.append((t, [spelling]))
        rank.edits[spelling] = max(t, rank.edits.get(spelling, 0))
    for stamp, terms in sorted(events, key=lambda event: event[0]):
        rank.observe_terms(terms, stamp)
    rank.refresh()
    return rank


def title_of(hwnd):
    title = win32gui.GetWindowText(hwnd)[:250]
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        name = psutil.Process(pid).name()
    except Exception:
        name = ""
    return name + " " + title


def caret_text(el, target):
    from native import uia

    if el.CurrentIsPassword or not el.CurrentIsEnabled:
        return ""
    pattern = el.GetCurrentPattern(uia.UIA_TextPatternId)
    if pattern:
        ranges = pattern.QueryInterface(uia.IUIAutomationTextPattern).GetSelection()
        if ranges.Length:
            rg = ranges.GetElement(0).Clone()
            rg.MoveEndpointByRange(0, rg, 1)
            rg.MoveEndpointByUnit(0, uia.TextUnit_Character, -1200)
            return rg.GetText(1200) or ""
    # Some standard Edit controls have no TextPattern. Restrict fallback to short plain fields.
    h = el.CurrentNativeWindowHandle
    if not h or h != target[1] or win32gui.GetClassName(h).lower() != "edit":
        return ""
    if win32gui.GetWindowLong(h, win32con.GWL_STYLE) & win32con.ES_PASSWORD:
        return ""

    def query(message, n=0, p=0):
        return win32gui.SendMessageTimeout(h, message, n, p, win32con.SMTO_ABORTIFHUNG, 40)[1]

    if not 0 < query(win32con.WM_GETTEXTLENGTH) <= 1200:
        return ""
    end = (query(win32con.EM_GETSEL) >> 16) & 65535
    buf = ctypes.create_unicode_buffer(min(end, 1200) + 1)
    query(win32con.WM_GETTEXT, len(buf), ctypes.addressof(buf))
    return buf.value


def focused_text(target):
    """At most 1,200 chars near the caret plus visible static labels in the same window."""
    import comtypes
    from native import uia

    comtypes.CoInitialize()
    try:
        api = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        el = api.GetFocusedElement()
        if (
            el.CurrentIsPassword
            or not el.CurrentIsEnabled
            or el.CurrentProcessId != target[2]
            or tuple(el.GetRuntimeId() or []) != target[3]
        ):
            return None
        parts = []
        # Do not request the document's full Value, clipboard, or text from other edit fields.
        try:
            parts.append(caret_text(el, target))
        except Exception:
            pass
        try:
            r = el.CurrentBoundingRectangle
            if r.right - r.left > 90:
                x = int(r.left + min(240, (r.right - r.left) * 0.33))
                for offset in (55, 160, 300, 480):
                    y = r.top - offset
                    window = win32gui.WindowFromPoint((x, y))
                    if not window or win32gui.GetAncestor(window, 2) != target[0]:
                        continue
                    item = api.ElementFromPoint(uia.tagPOINT(x, y))
                    if (
                        item.CurrentProcessId == target[2]
                        and not item.CurrentIsPassword
                        and not item.CurrentIsOffscreen
                        and item.CurrentControlType in (50020, 50005)
                    ):
                        label = (item.CurrentName or "")[-240:]
                        if label and label not in parts:
                            parts.insert(0, label)
        except Exception:
            pass
        return "\n".join(parts)
    finally:
        comtypes.CoUninitialize()


class Snapshot:
    """Per utterance, swapped atomically. The ASR thread never joins this worker."""

    def __init__(self, base):
        self.terms = base
        self.source = "近期"

    def __call__(self):
        return self.terms


class WindowHints:
    def __init__(self, rank):
        self.rank = rank
        self.gate = threading.Lock()
        self.recent = deque(maxlen=2)
        self.scene = None
        self.last_context = None

    def reset(self, rank):
        self.rank = rank
        self.recent.clear()
        self.scene = None
        self.last_context = None

    def capture_recent(self, target):
        # Prepare a cache after a verified paste, never on the first hotkey.
        self.last_context = (time.time(), self.prepare(target))

    def prepare(self, target, enabled=True, local_text=""):
        rank = self.rank
        now = time.time()
        if now - rank.last_refresh > 300:
            rank.refresh(now)
        if not target or not enabled:
            terms = rank.select(visible=local_text if enabled else "", now=now)
            if enabled and not local_text and self.last_context and now - self.last_context[0] < 1800:
                for word, weight in self.last_context[1]().items():
                    if rank.superseded.get(word, 0) <= now:
                        terms[word] = max(terms.get(word, 0), weight)
                terms = bounded(sorted(terms.items(), key=lambda item: -item[1]))
            return Snapshot(terms)
        try:
            if native.user.GetForegroundWindow() != target[0]:
                return Snapshot(rank.select(now=now))
            title = title_of(target[0])
        except Exception:
            title = ""
        scene = (target[0], target[2], title)
        if self.scene != scene:
            self.recent.clear()
        self.scene = scene
        prior = " ".join(w for t, words in self.recent if now - t < 1800 for w in reversed(words))
        result = Snapshot(rank.select(title, prior, now))
        if title:
            result.source = "窗口"
        if not self.gate.acquire(blocking=False):
            return result

        def read():
            try:
                if native.user.GetForegroundWindow() != target[0]:
                    return
                text = focused_text(target)
                if text is None or native.user.GetForegroundWindow() != target[0]:
                    return
                if title and title_of(target[0]) != title:
                    return
                selected = rank.select(title, prior + "\n" + text, now)
                result.terms = selected
            except Exception:
                pass
            finally:
                self.gate.release()

        threading.Thread(target=read, daemon=True, name="Inko window hints").start()
        return result

    def remember(self, text, target):
        stamp = time.time()
        terms = self.rank.lex.match(text)
        self.rank.observe_terms(terms, stamp)
        self.rank.refresh(stamp)
        if target and self.scene and self.scene[0] == target[0]:
            self.recent.append((stamp, terms))
