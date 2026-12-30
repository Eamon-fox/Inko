"""Bounded Windows clipboard transactions. No delayed renderer runs in the Qt process."""
import ctypes as c
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":
    # The standalone interpreter starts this module directly, bypassing frozen.py.
    root = Path(__file__).resolve().parent
    _dlls = [os.add_dll_directory(str(p)) for p in (root, root / "pywin32_system32") if p.is_dir()]

import win32clipboard as board
import win32gui
import win32job

TIMEOUT_MS = 850
MAX_BYTES = 32 * 1024 * 1024
MAX_FORMATS = 64
HOLD_SECONDS = 5
_PENDING = object()
_current = None

# Do not serialize GDI, private or owner-display handles. Registered clipboard
# formats and these standard formats carry movable global memory.
_MEMORY = {board.CF_TEXT, board.CF_OEMTEXT, board.CF_UNICODETEXT, board.CF_LOCALE,
           board.CF_SYLK, board.CF_DIF, board.CF_TIFF, board.CF_DIB, board.CF_DIBV5,
           board.CF_RIFF, board.CF_WAVE, board.CF_HDROP, board.CF_DSPTEXT}


def _read(fmt, remaining):
    handle = board.GetClipboardDataHandle(fmt)
    size = c.windll.kernel32.GlobalSize
    size.argtypes, size.restype = [c.c_void_p], c.c_size_t
    if not 0 < size(handle) <= remaining:
        raise ValueError("Unsupported clipboard size")
    data = board.GetGlobalMemory(handle)
    if not 0 < len(data) <= remaining:
        raise ValueError("Invalid clipboard data")
    return data


def _revision():
    return board.GetClipboardSequenceNumber() & 0xffffffff


def _snapshot():
    count = board.CountClipboardFormats()
    if count > MAX_FORMATS or (not count and c.windll.user32.GetClipboardOwner()):
        raise ValueError("Unavailable clipboard owner")
    result = []
    fmt = 0
    remaining = MAX_BYTES
    for _ in range(count):
        fmt = board.EnumClipboardFormats(fmt)
        if fmt not in _MEMORY and not 0xc000 <= fmt <= 0xffff:
            raise ValueError("Non-memory clipboard format")
        data = _read(fmt, remaining)
        result.append((fmt, data))
        remaining -= len(data)
    return result


def _allocate(data):
    # pywin32 306 may append a byte to arbitrary binary formats or interpret
    # numeric bytes as handles. Supply an explicit movable handle instead.
    kernel = c.windll.kernel32
    kernel.GlobalAlloc.restype = kernel.GlobalLock.restype = c.c_void_p
    handle = kernel.GlobalAlloc(0x42, c.c_size_t(len(data)))  # GMEM_MOVEABLE | GMEM_ZEROINIT
    if not handle:
        raise MemoryError()
    address = kernel.GlobalLock(c.c_void_p(handle))
    if not address:
        kernel.GlobalFree(c.c_void_p(handle))
        raise MemoryError()
    c.memmove(address, data, len(data))
    kernel.GlobalUnlock(c.c_void_p(handle))
    return handle


def _replace(formats, expected, deadline, rollback=None):
    handles = {}
    try:
        for fmt, data in formats:
            handles[fmt] = _allocate(data)
        if time.monotonic() >= deadline or _revision() != expected:
            return False
        board.EmptyClipboard()
        try:
            for fmt, _ in formats:
                board.SetClipboardData(fmt, handles[fmt])
                del handles[fmt]  # Owned by Windows.
        except Exception:
            if rollback is not None:
                _replace(rollback, _revision(), deadline)
            raise
        return True
    finally:
        for handle in handles.values():
            c.windll.kernel32.GlobalFree(c.c_void_p(handle))


def _transaction(request, hwnd, saved=None):
    op, deadline, expected, text = request
    if time.monotonic() >= deadline:
        return None, None
    board.OpenClipboard(hwnd)
    try:
        if op == "read":
            data = _read(board.CF_UNICODETEXT, 64 * 1024)
            return data.decode("utf-16-le", "ignore").partition("\0")[0], None
        if _revision() != expected:
            return None, None
        if op == "prepare":
            saved = _snapshot()
        # Delayed rendering may have advanced the sequence counter or used
        # all the time budget. Compare under the same lock as EmptyClipboard.
        if op == "restore":
            return _replace(saved, expected, deadline), None
        if op not in ("prepare", "copy") or not text or "\0" in text:
            return None, None
        formats = [(board.CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))]
        if not _replace(formats, expected, deadline, saved):
            return None, None
    finally:
        board.CloseClipboard()
    # Windows may add synthesized formats during CloseClipboard. Read the
    # resulting revision first and then confirm it still belongs to us.
    revision = _revision()
    if board.GetClipboardOwner() != hwnd:
        return None, None
    return revision, saved


def _worker():
    # Message-only HWND gives OpenClipboard a real owner. Keep eager backup
    # data local to this short-lived helper, never in command lines or files.
    saved = None
    for _ in range(2):
        line = sys.stdin.buffer.readline()
        if not line:
            break
        hwnd = win32gui.CreateWindowEx(0, "STATIC", "", 0, 0, 0, 0, 0, -3, 0, 0, None)
        try:
            value, saved = _transaction(json.loads(line), hwnd, saved)
        finally:
            # Never leave a clipboard owner waiting on stdin without a message loop.
            win32gui.DestroyWindow(hwnd)
        sys.stdout.buffer.write(json.dumps(value).encode() + b"\n")
        sys.stdout.buffer.flush()
        if saved is None:
            break


def _command():
    if __file__.endswith(".pyc"):
        return [sys.executable, "-I", "-B", "-X", "utf8", "-m", "clipboard_guard"]
    return [sys.executable, "-E", "-B", "-X", "utf8", str(Path(__file__).resolve())]


def _job():
    # Child cannot outlive an unexpected desktop exit. Never give it work
    # until the kernel has put it in the job.
    job = win32job.CreateJobObject(None, "")
    kind = win32job.JobObjectExtendedLimitInformation
    info = win32job.QueryInformationJobObject(job, kind)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, kind, info)
    return job


class Ticket:
    def __init__(self, revision):
        self.revision = revision


class _Session:
    """One worker, one I/O thread, one outstanding operation. Called from Qt."""
    def __init__(self, request, done):
        from PySide6.QtCore import QTimer, QCoreApplication
        self.op, self.deadline, _, _ = request
        self.done = done
        self.ticket = None
        self.result = _PENDING
        self.command = queue.SimpleQueue()
        self.proc = None
        self.stopped = False
        self.timer = QTimer(QCoreApplication.instance())
        self.timer.timeout.connect(self.tick)
        self.thread = threading.Thread(target=self.run, args=(request,), daemon=True,
                                       name="Inko clipboard transport")

    def start(self):
        self.thread.start()
        self.timer.start(10)

    def run(self, request):
        response = None
        try:
            job = _job()
            try:
                self.proc = subprocess.Popen(_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                proc = self.proc
                win32job.AssignProcessToJobObject(job, proc._handle)
                while request is not None and not self.stopped:
                    proc.stdin.write(json.dumps(request).encode() + b"\n")
                    proc.stdin.flush()
                    response = json.loads(proc.stdout.readline())
                    if response is None or request[0] != "prepare":
                        break
                    self.result = response
                    request = self.command.get(timeout=HOLD_SECONDS + 1)
                proc.stdin.close()
                proc.wait(timeout=.15)
            finally:
                job.Close()
        except Exception:
            response = None
        finally:
            if self.proc is not None:
                if self.proc.poll() is None:
                    try:
                        self.proc.kill()
                    except OSError:
                        pass
                # Never wait in Qt. A process stuck in kernel teardown retains
                # this one slot instead of spawning more helpers on each press.
                self.proc.wait()
                self.proc.stdin.close()
                self.proc.stdout.close()
            self.result = response

    def stop(self):
        if not self.stopped:
            self.stopped = True
            self.command.put(None)
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.kill()
                except OSError:
                    pass

    def tick(self):
        global _current
        if not self.stopped and time.monotonic() >= self.deadline:
            self.stop()
        if self.stopped or self.result is not _PENDING or not self.thread.is_alive():
            done, self.done = self.done, None
            result, self.result = self.result, _PENDING
            if self.stopped:
                result = None
            if self.op in ("prepare", "copy") and result is not None:
                self.ticket = result = Ticket(result)
                self.deadline = time.monotonic() + HOLD_SECONDS
            if self.op == "restore":
                result = bool(result)
            if not self.thread.is_alive():
                self.timer.stop()
                self.timer.deleteLater()
                _current = None
            if done:
                done(result)


def _start(op, text, done, expected=None, deadline=None):
    global _current
    if _current is not None:
        done(None)
        return
    if expected is None and op != "read":
        expected = _revision()
    timeout = time.monotonic() + TIMEOUT_MS / 1000
    deadline = min(deadline, timeout) if deadline is not None else timeout
    _current = _Session((op, deadline, expected, text), done)
    _current.start()


def prepare(text, done, *, preserve=True, expected=None, deadline=None):
    """Return a ticket or None to done on the Qt thread. Does not send keys."""
    _start("prepare" if preserve else "copy", text, done, expected, deadline)


def read_text(done):
    _start("read", None, done)


def restore(ticket, done=None):
    session = _current
    if ticket is None or not session or session.stopped or session.ticket is not ticket:
        if done:
            done(False)
        return
    session.ticket = None
    session.op = "restore"
    session.done = done
    session.deadline = time.monotonic() + TIMEOUT_MS / 1000
    session.command.put(("restore", session.deadline, ticket.revision, None))


def discard(ticket):
    if ticket is not None and _current is not None and _current.ticket is ticket:
        _current.stop()


def shutdown():
    if _current is not None:
        _current.done = None
        _current.stop()


if __name__ == "__main__":
    _worker()
