"""Separate, single-flight keyboard transport. No pointer backlog or automatic retry."""
import time

_worker = None


def submit(target, action, value, done, *, deadline=None):
    global _worker
    if _worker is None:
        from pointer_guard import BoundedWorker
        _worker = BoundedWorker(module="key_guard", timeout=1.5)
    import native
    request = [target, isinstance(target, native.TerminalTarget), action, value]
    return _worker.submit(request, done, deadline=deadline)


def shutdown():
    global _worker
    worker, _worker = _worker, None
    if worker:
        worker.close()


def execute(request, deadline):
    import native
    target, terminal, action, value = request
    if time.monotonic() >= deadline:
        return "expired"
    if action == "shortcut":
        if not target or native.user.GetForegroundWindow() != target:
            return "focus"
        return native.phone_clipboard_key(value, window=target, deadline=deadline)
    hwnd, focused, pid, ident = target
    target = (hwnd, focused, pid, tuple(ident))
    if terminal:
        target = native.TerminalTarget(target)
    if action == "key":
        return native.phone_key(target, value, deadline=deadline)
    if action == "paste":
        return native.paste_status(target, value, deadline)
    if action == "unicode":
        return native.unicode_input(target, value, deadline)
    return "unknown"


if __name__ == "__main__":
    from pointer_guard import serve
    serve(execute)
