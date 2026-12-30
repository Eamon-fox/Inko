"""Fault injection in disposable helpers. Never send input or inspect the desktop."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import app
import pointer_guard as guard


def pointer(action):
    return {"pointer": action, "x": 0, "y": 0}


class PointerOwnership(unittest.TestCase):
    def test_hung_down_watchdog_and_late_result(self):
        events = []
        released = threading.Event()

        def send(action, x, y, **options):
            events.append(action)
            if action == "down":
                self.assertTrue(options["arm"](options["deadline"]))
                self.assertTrue(released.wait(2))
            if action == "up":
                released.set()
            return "pointer"

        session = guard.PointerSession(send)
        watchdog = threading.Thread(target=session.watch, daemon=True)
        watchdog.start()
        try:
            self.assertEqual(session.handle(pointer("down"), time.monotonic()+.4), "unknown")
            self.assertEqual(session.handle(pointer("drag"), time.monotonic()+.4), "expired")
        finally:
            session.close()
            watchdog.join(1)
        self.assertEqual(events, ["down", "up"])

    def test_owned_drag_is_released_on_close_or_new_action(self):
        for action in ("close", "move", "up"):
            with self.subTest(action=action):
                calls = []

                def send(kind, x, y, **options):
                    calls.append(kind)
                    if kind == "down":
                        self.assertTrue(options["arm"](options["deadline"]))
                    return "pointer"

                session = guard.PointerSession(send)
                session.handle(pointer("down"), time.monotonic()+1)
                if action != "close":
                    session.handle(pointer(action), time.monotonic()+1)
                session.close()
                self.assertEqual(calls, ["down", "up"] + (["move"] if action == "move" else []))

    def test_no_release_for_held_physical_button_or_expired_down(self):
        native = app.native
        session = guard.PointerSession(native.phone_pointer)
        with (patch.object(native, "user") as user,
              patch.object(native.win32api, "GetAsyncKeyState", return_value=0x8000) as keys):
            self.assertEqual(session.handle(pointer("down"), time.monotonic()+1), "busy")
            keys.return_value = 0
            self.assertEqual(native.phone_pointer("down", 0, 0, deadline=0), "expired")
            self.assertEqual(native.phone_pointer("tasks", 0, 0, deadline=0), "expired")
            session.close()
            user.SendInput.assert_not_called()

    def test_partial_click_only_releases_missing_up(self):
        native = app.native
        with (patch.object(native, "user") as user,
              patch.object(native.win32api, "GetAsyncKeyState", return_value=0)):
            user.SendInput.return_value = 1
            self.assertEqual(native.phone_pointer("left", 0, 0), "unknown")
            self.assertEqual([call.args[0] for call in user.SendInput.call_args_list], [2, 1])
            self.assertEqual(user.SendInput.call_args.args[1][0].data.mi.flags, 4)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.qt = app.QApplication.instance() or app.QApplication([])
        self.worker = None
        self.processes = []
        self.addCleanup(self.stop)

    def stop(self):
        if self.worker:
            self.worker.close()
            self.worker._thread.join(2)
            self.assertFalse(self.worker._thread.is_alive())
        for proc in self.processes:
            proc.wait(timeout=2)

    def wait(self, pred, seconds=3):
        until = time.monotonic()+seconds
        while not pred() and time.monotonic() < until:
            self.qt.processEvents()
            time.sleep(.005)
        self.assertTrue(pred())

    def test_stalls_do_not_queue_replay_or_grow_unbounded(self):
        cmd = [sys.executable, "-B", "-u", "-c", """
import sys, json, time
for raw in sys.stdin.buffer:
    req, deadline = json.loads(raw)
    if req["pointer"] == "down":
        time.sleep(20)
    print('"pointer"')
"""]
        launch = guard._launch

        def capture(command):
            proc = launch(command)
            self.processes.append(proc)
            return proc

        with patch.object(guard, "_launch", capture):
            self.worker = guard.PointerGuard(command=cmd, timeout=.6)
            replies = []
            self.worker.submit(pointer("move"), replies.append, deadline=0)
            self.assertEqual(replies, ["expired"])
            for round_id in range(2):
                replies.clear()
                self.worker.submit(pointer("move"), replies.append)
                self.wait(lambda: replies)
                self.assertEqual(replies, ["pointer"])
                self.worker.submit(pointer("down"), replies.append)
                for _ in range(15):
                    self.assertEqual(self.worker.submit(pointer("left"), str), "busy")
                self.wait(lambda: self.worker._pending is None)
                self.assertEqual(replies, ["pointer", "unknown"])
                self.assertEqual(len(self.processes), round_id + 1)
                self.wait(lambda: all(p.poll() is not None for p in self.processes))
                time.sleep(.55)

    def test_unsignalled_process_quarantines_lane(self):
        fake = Mock()
        fake.stdin.closed = False
        fake.stdin.close.side_effect = lambda: setattr(fake.stdin, "closed", True)
        fake.poll.return_value = None
        with (patch.object(guard, "_launch", return_value=fake) as launch,
              patch.object(guard, "_send", side_effect=OSError)):
            self.worker = guard.PointerGuard()
            results = []
            self.worker.submit(pointer("move"), results.append)
            self.wait(lambda: results)
            time.sleep(.55)
            self.worker.submit(pointer("left"), results.append)
            self.wait(lambda: len(results) == 2)
            self.assertEqual(results, ["unknown", "busy"])
            launch.assert_called_once()

    def test_blocked_reader_cannot_strand_large_unicode_request(self):
        self.worker = guard.BoundedWorker(
            command=[sys.executable, "-B", "-c", "import time;time.sleep(20)"], timeout=.4)
        replies = []
        self.worker.submit("测"*4096, replies.append)
        self.wait(lambda: self.worker._pending is None)
        self.assertEqual(replies, ["unknown"])

    def test_pythonw_pipes_and_shutdown_without_dispatch(self):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.is_file():
            self.skipTest("No windowless Python installed")
        command = [str(pythonw), "-E", "-B", "-u", "-X", "utf8", "-m", "pointer_guard"]
        self.worker = guard.PointerGuard(command=command, timeout=3)
        replies = []
        # A fresh child has no drag to release and must never call SendInput.
        self.worker.submit(pointer("up"), replies.append)
        self.wait(lambda: replies, 4)
        self.assertEqual(replies, ["pointer"])
        self.worker.close()
        self.assertEqual(self.worker.submit(pointer("down"), str), "busy")
