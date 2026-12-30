"""Single-flight, disposable Win32 input workers. Never retry an input request."""

import _winapi
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time


ROOT = Path(__file__).resolve().parent
_dll_dirs = []


def prepare_runtime():
    """The standalone CPython runtime needs the same DLL search paths as frozen.py."""
    if _dll_dirs:
        return
    for name in (".", "pywin32_system32", "PySide6", "shiboken6"):
        folder = ROOT / name
        if folder.is_dir():
            _dll_dirs.append(os.add_dll_directory(str(folder)))
    if (ROOT / "vendor").is_dir():
        sys.path.insert(0, str(ROOT / "vendor"))


def serve(handler):
    """Child side. One line in, exactly one short acknowledgement out."""
    prepare_runtime()
    for raw in sys.stdin.buffer:
        if not raw.endswith(b"\n"):
            break  # Abort a cancelled, partial request, even if it parses as JSON.
        try:
            value, deadline = json.loads(raw)
            result = "expired" if time.monotonic() >= deadline else handler(value, deadline)
        except Exception:
            result = "unknown"
        sys.stdout.buffer.write(json.dumps(result).encode() + b"\n")
        sys.stdout.buffer.flush()


class PointerSession:
    """The helper owns drag state. Its watchdog never waits on a held Win32 call."""
    def __init__(self, send):
        self.send = send
        self.lock = threading.Lock()
        self.lease = 0
        self.releasing = False
        self.stopped = threading.Event()

    def arm(self, deadline):
        # Called after native checks, immediately before injecting LEFTDOWN.
        # Never release a button if preflight rejected a physical mouse press.
        with self.lock:
            if self.releasing or time.monotonic() >= deadline - .15:
                return False
            self.lease = deadline - .1
            return True

    def release(self, *, expired_only=False):
        with self.lock:
            if self.releasing:
                return "busy"
            if not self.lease or (expired_only and time.monotonic() < self.lease):
                return "pointer"
            self.lease = 0
            self.releasing = True
        try:
            return self.send("up", 0, 0)
        finally:
            with self.lock:
                self.releasing = False

    def watch(self):
        while not self.stopped.wait(.05):
            self.release(expired_only=True)

    def close(self):
        self.stopped.set()
        self.release()

    def handle(self, value, deadline):
        action = value["pointer"]
        if action == "up":
            return self.release()
        if action != "drag" and self.release() != "pointer":
            return "busy"
        if action == "drag":
            with self.lock:
                if self.lease <= time.monotonic():
                    return "expired"
                if time.monotonic() >= deadline - .15:
                    return "expired"
                # Reserve time for a compensating release if SendInput never returns.
                self.lease = deadline - .1
        if time.monotonic() >= deadline:
            return "expired"
        result = self.send(action, value["x"], value["y"], deadline=deadline, arm=self.arm)
        if action in ("down", "drag"):
            with self.lock:
                if action == "down" and result != "pointer":
                    self.lease = 0
                    return result
                if not self.lease:
                    return "unknown"
                if result == "pointer":
                    self.lease = time.monotonic() + 1.6
            if result != "pointer" or time.monotonic() >= deadline:
                self.release()
        return result


if __name__ == "__main__":
    prepare_runtime()
    import native
    pointer = PointerSession(native.phone_pointer)
    threading.Thread(target=pointer.watch, daemon=True).start()
    try:
        serve(pointer.handle)
    finally:
        pointer.close()
    sys.exit()


prepare_runtime()
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot


def _launch(command):
    from clipboard_guard import _job
    import win32job
    containment = _job()
    proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                            bufsize=0, close_fds=True)
    try:
        win32job.AssignProcessToJobObject(containment, proc._handle)
        # A large Unicode request can fill a pipe while the child is still
        # importing. Do not strand the broker in a blocking WriteFile.
        proc.writer = msvcrt.get_osfhandle(proc.stdin.fileno())
        mode = ctypes.c_ulong(1)  # PIPE_NOWAIT on the writing end only
        if not ctypes.windll.kernel32.SetNamedPipeHandleState(
                ctypes.c_void_p(proc.writer), ctypes.byref(mode), None, None):
            raise ctypes.WinError()
    except Exception:
        _retire(proc)
        raise
    proc.containment = containment
    return proc


def _send(proc, packet, deadline, closed):
    offset = 0
    while offset < len(packet):
        if closed.is_set() or time.monotonic() >= deadline:
            raise TimeoutError()
        count, error = _winapi.WriteFile(proc.writer, packet[offset:offset+2048], False)
        if error:
            raise ctypes.WinError(error)
        offset += count
        if not count:
            closed.wait(.003)


def _receive(proc, deadline, closed):
    # Only this broker touches the pipes. Never start a second pipe reader or
    # block the GUI on WaitForSingleObject, WriteFile, CreateProcess or kill.
    fd = msvcrt.get_osfhandle(proc.stdout.fileno())
    while time.monotonic() < deadline and not closed.is_set():
        count = _winapi.PeekNamedPipe(fd, 0)[0]
        if count:
            # The child writes one small acknowledgement in a single WriteFile.
            reply = proc.stdout.read(count)
            if not reply.endswith(b"\n"):
                raise ValueError("Incomplete input acknowledgement")
            return json.loads(reply)
        closed.wait(.003)
    raise TimeoutError()


def _retire(proc):
    proc.stdin.close()
    proc.stdout.close()
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


def _broker(command, jobs, closed, notify):
    proc = None
    retry_after = 0
    try:
        try:
            proc = _launch(command)
        except Exception:
            pass
        while not closed.is_set():
            job = jobs.get()
            if job is None or closed.is_set():
                break
            ticket, value, deadline = job
            result = "unknown"
            try:
                if proc is not None and proc.poll() is not None:
                    _retire(proc)
                    proc = None
                if time.monotonic() < retry_after or (proc and proc.stdin.closed):
                    # A terminated Win32 process can still have an unsignalled
                    # handle. Quarantine that lane instead of piling up workers.
                    result = "busy"
                else:
                    if proc is None:
                        proc = _launch(command)
                    packet = json.dumps([value, deadline]).encode() + b"\n"
                    if time.monotonic() >= deadline or closed.is_set():
                        result = "expired"
                    else:
                        _send(proc, packet, deadline, closed)
                        result = _receive(proc, deadline, closed)
            except Exception:
                if closed.is_set():
                    break  # Give an in-flight down/drag the same EOF cleanup as an idle one.
                retry_after = time.monotonic() + .5
                if proc:
                    _retire(proc)
            if not closed.is_set():
                notify(ticket, result)
    finally:
        if proc is not None:
            proc.stdin.close()  # EOF lets an idle child release its drag first.
            try:
                proc.wait(timeout=.3)
            except subprocess.TimeoutExpired:
                pass
            _retire(proc)


class BoundedWorker(QObject):
    """Qt-facing input lane. At most one subprocess and one outstanding operation."""
    _reply = Signal(int, object)

    def __init__(self, parent=None, *, module="pointer_guard", timeout=.6, command=None):
        super().__init__(parent)
        command = command or [sys.executable, "-E", "-B", "-u", "-X", "utf8", "-m", module]
        self.timeout = timeout
        self._jobs = queue.Queue(maxsize=1)
        self._closed = threading.Event()
        self._ticket = 0
        self._pending = None
        self._reply.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timeout)
        self._thread = threading.Thread(target=_broker, daemon=True, name="Inko "+module,
                                        args=(command, self._jobs, self._closed, self._reply.emit))
        self._thread.start()

    def submit(self, value, done, *, deadline=None):
        if self._closed.is_set() or self._pending or self._jobs.full():
            return done("busy")
        now = time.monotonic()
        end = min(now + self.timeout, deadline if deadline is not None else float("inf"))
        if now >= end:
            return done("expired")
        self._ticket += 1
        self._pending = (self._ticket, done, end)
        self._timer.start(int((end-now)*1000)+1)
        self._jobs.put_nowait((self._ticket, value, end))

    @Slot(int, object)
    def _finish(self, ticket, result):
        if not self._pending or ticket != self._pending[0]:
            return
        _, done, end = self._pending
        self._pending = None
        self._timer.stop()
        if done:
            done(result if time.monotonic() < end else "unknown")

    def _timeout(self):
        if self._pending:
            ticket, done, end = self._pending
            self._pending = (ticket, None, end)
            if done:
                done("unknown")

    def close(self):
        self._closed.set()
        self._timer.stop()
        try:
            self._jobs.put_nowait(None)
        except queue.Full:
            pass
        self._timeout()


class PointerGuard(BoundedWorker):
    def __init__(self, parent=None, **kwargs):
        super().__init__(parent, **kwargs)
        self._drag = False

    def submit(self, value, done, *, deadline=None):
        def finish(result):
            self._drag = result == "pointer" and value["pointer"] in ("down", "drag")
            return done(result)
        return super().submit(value, finish, deadline=deadline)

    def release(self):
        if self._drag:
            self.submit({"pointer":"up", "x":0, "y":0}, lambda result: None)
