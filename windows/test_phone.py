"""Synthetic phone input. No system clipboard, windows or network."""
import base64
import json
import os
import secrets
import time
import unittest
from unittest.mock import Mock, patch

import app
import phone
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class PhoneTests(unittest.TestCase):
    def setUp(self):
        def submit(target, action, value, done, **kwargs):
            if action == "shortcut":
                return done(app.native.phone_clipboard_key(value, window=target))
            if action == "key":
                return done(app.native.phone_key(target, value))
            raise AssertionError("unexpected live key injection")
        worker = patch.object(app.key_guard, "submit", submit)
        worker.start()
        self.addCleanup(worker.stop)

    def test_authentication(self):
        key = os.urandom(32)
        challenge = secrets.token_hex(16)

        def seal(**body):
            iv = os.urandom(12)
            return base64.b64encode(iv + AESGCM(key).encrypt(
                iv, json.dumps(body).encode(), ("in:"+challenge).encode()))

        deadline = time.monotonic() + 6
        packet = seal(text="  中\n  文🦊", ts=(time.time()+65)*1000)
        self.assertEqual(phone.receive(key, challenge, packet, True, deadline), "  中\n  文🦊")
        with self.assertRaises(InvalidTag):
            phone.receive(key, secrets.token_hex(16), packet, True, deadline)
        with self.assertRaises(InvalidTag):
            phone.receive(os.urandom(32), challenge, packet, True, deadline)
        self.assertIsNone(phone.receive(key, challenge, packet, True, time.monotonic()-1))
        with self.assertRaises(KeyError):
            phone.receive(key, challenge, packet, False, deadline)
        new = os.urandom(32)
        pair = seal(pair=new.hex())
        self.assertEqual(phone.receive(key, challenge, pair, False, deadline), new)
        with self.assertRaises(KeyError):
            phone.receive(key, challenge, pair, True, deadline)
        self.assertEqual(phone.receive(key, challenge, seal(key="enter"), True, deadline),
                         {"key": "enter"})
        for body in ({"key": 13}, {"text": "draft", "key": "enter"}):
            with self.assertRaises(ValueError):
                phone.receive(key, challenge, seal(**body), True, deadline)
        move = {"pointer": "move", "x": 4, "y": -20}
        self.assertEqual(phone.receive(key, challenge, seal(**move), True, deadline), move)
        drag = dict(move, pointer="drag")
        self.assertEqual(phone.receive(key, challenge, seal(**drag), True, deadline), drag)
        for change in ({"pointer": "invalid"}, {"x": 99999}, {"y": True}, {"key": "enter"}):
            with self.assertRaises(ValueError):
                phone.receive(key, challenge, seal(**dict(move, **change)), True, deadline)

    def test_copy_paste_in_foreground_without_reading_clipboard(self):
        with (patch.object(app.native.win32api, "GetAsyncKeyState", return_value=0) as held,
              patch.object(app.native, "user") as user,
              patch.object(app.native, "focus") as editor,
              patch.object(app.clipboard_guard, "prepare") as clipboard):
            user.GetForegroundWindow.return_value = 100
            user.SendInput.return_value = 4
            for name, vk in (("copy", 67), ("paste", 86)):
                self.assertEqual(app.phone_input({"key": name}, str), "pressed")
                events = user.SendInput.call_args.args[1]
                self.assertEqual([(e.data.ki.key,e.data.ki.flags) for e in events],
                                 [(17,0),(vk,0),(vk,2),(17,2)])
            editor.assert_not_called()
            clipboard.assert_not_called()
            user.SendInput.reset_mock()
            held.return_value = 0x8000
            self.assertEqual(app.phone_input({"key": "paste"}, str), "busy")
            held.return_value = 0
            user.GetForegroundWindow.side_effect = [100, 101]
            self.assertEqual(app.phone_input({"key": "paste"}, str), "focus")
            user.SendInput.assert_not_called()

    def test_window_gestures(self):
        with (patch.object(app.native.win32api, "GetAsyncKeyState", return_value=0),
              patch.object(app.native, "user") as user):
            for action, keys in (("tasks", [91, 9]), ("desktop", [91, 68]),
                                 ("recentWindow", [18, 9])):
                user.SendInput.return_value = 2 * len(keys)
                self.assertEqual(app.native.phone_pointer(action, 0, 0), "pointer")
                events = user.SendInput.call_args.args[1]
                self.assertEqual([e.data.ki.key for e in events], keys + keys[::-1])
                self.assertEqual([e.data.ki.flags & 2 for e in events], [0]*len(keys) + [2]*len(keys))

    def test_window_cycle(self):
        ring = []
        step = app.native._window_step
        self.assertEqual(step(ring, [1, 2, 3], 1, 1), 2)
        self.assertEqual(step(ring, [2, 1, 3], 2, 1), 3)
        self.assertEqual(step(ring, [3, 2, 1], 3, -1), 2)
        self.assertEqual(step(ring, [2, 1, 3], 2, -1), 1)
        self.assertEqual(step(ring, [1, 2, 3], 1, -1), 3)
        self.assertEqual(step(ring, [3, 1, 2], 3, 1), 1)
        self.assertEqual(step(ring, [4, 1, 3], 1, 1), 3)
        self.assertEqual(step(ring, [3, 4, 1], 3, 1), 4)
        self.assertIsNone(step(ring, [], 4, 1))

    def test_drag_timeout(self):
        from pointer_guard import PointerSession
        session = PointerSession(app.native.phone_pointer)
        def send(action):
            return session.handle(dict(pointer=action, x=0, y=0), time.monotonic()+.6)
        with (patch("pointer_guard.time.monotonic", return_value=1) as clock,
              patch.object(app.native.win32api, "GetAsyncKeyState", return_value=0) as key,
              patch.object(app.native, "user") as user):
            user.SendInput.return_value = 1
            self.assertEqual(send("drag"), "expired")
            self.assertEqual(send("down"), "pointer")
            key.side_effect = lambda k: 0x8000 if k == 1 else 0
            self.assertEqual(send("drag"), "pointer")
            clock.return_value = 3
            session.release(expired_only=True)
            self.assertEqual(send("drag"), "expired")
            self.assertEqual([v.args[1][0].data.mi.flags for v in user.SendInput.call_args_list], [2, 1, 4])

    def test_remote_alt_uses_desktop_hotkey_without_editor(self):
        import mic_dev
        with (patch.object(app.native, "focus") as focus,
              patch.object(mic_dev, "desktop_thread", return_value=123) as thread,
              patch.object(app.native.user, "PostThreadMessageW", return_value=1) as post):
            self.assertEqual(app.phone_input({"key": "rightAlt"}, str), "pressed")
            post.assert_called_once_with(123, app.native.ALT_MESSAGE, 0, 0)
            thread.return_value = None
            self.assertEqual(app.phone_input({"key": "rightAlt"}, str), "offline")
            focus.assert_not_called()
        win = Mock(shutting=False)
        win.session = object()
        self.assertEqual(app.Main.receive_phone(win, {"key": "rightAlt"}, str), "pressed")
        win.handle_hotkey.assert_called_once_with()

    def test_pointer(self):
        native = app.native
        with (patch.object(native, "focus") as focus,
              patch.object(native.win32api, "GetAsyncKeyState", return_value=0) as state,
              patch.object(native, "user") as user):
            for action, x, y, expected in (("move", -5, 9, [1]), ("left", 0, 0, [2, 4]),
                                          ("right", 0, 0, [8, 16]), ("scroll", 0, -1, [2048])):
                user.SendInput.reset_mock()
                user.SendInput.return_value = len(expected)
                self.assertEqual(native.phone_pointer(action, x, y), "pointer")
                user.SendInput.assert_called_once()
                count, events, _ = user.SendInput.call_args.args
                self.assertEqual(count, len(expected))
                self.assertEqual([e.data.mi.flags for e in events], expected)
                self.assertTrue(all(e.type == 0 for e in events))
                self.assertTrue(all(e.data.mi.extra == native.PHONE_MOUSE_TAG for e in events))
                if action == "scroll":
                    self.assertEqual(events[0].data.mi.data, (-120) & 0xffffffff)
            user.SendInput.reset_mock()
            native.phone_pointer("left", 5, 0)
            state.return_value = 0x8000
            native.phone_pointer("left", 0, 0)
            user.SendInput.assert_not_called()
            focus.assert_not_called()

    def test_keys_are_single_and_scoped(self):
        target = (100, 101, 102, (103,))
        native = app.native
        with (patch.object(native, "focus", return_value=target),
              patch.object(native.win32api, "GetAsyncKeyState", return_value=0) as state,
              patch.object(native, "user") as user,
              patch.object(app.clipboard_guard, "prepare") as copy):
            user.GetForegroundWindow.return_value = 100
            user.SendInput.return_value = 2
            for name, code in (("tab", 9), ("enter", 13), ("backspace", 8), ("left", 37), ("right", 39)):
                user.SendInput.reset_mock()
                self.assertEqual(app.phone_input({"key": name}, str), "pressed")
                user.SendInput.assert_called_once()
                count, events, _ = user.SendInput.call_args.args
                self.assertEqual(count, 2)
                flag = int(code in (37, 39))
                self.assertEqual([(e.data.ki.key, e.data.ki.flags) for e in events],
                                 [(code, flag), (code, flag | 2)])
            user.SendInput.reset_mock()
            app.phone_input({"key": "ctrl+v"}, str)
            user.GetForegroundWindow.return_value = 999
            app.phone_input({"key": "enter"}, str)
            user.GetForegroundWindow.return_value = 100
            state.return_value = 0x8000
            app.phone_input({"key": "enter"}, str)
            user.SendInput.assert_not_called()
            copy.assert_not_called()

    def test_backspace_repeats_stop_at_focus_change_or_timeout(self):
        with (patch.object(app, "_backspace_hold", None),
              patch.object(app.native, "focus", return_value=1) as focus,
              patch.object(app.native, "ready", return_value=True),
              patch.object(app.native, "phone_key", return_value="pressed") as press,
              patch.object(app.time, "monotonic", return_value=5) as clock):
            def send(key):
                return app.phone_input({"key": key}, str)
            token = send("backspaceStart")
            self.assertTrue(token.startswith("repeat:"))
            self.assertEqual(send(token), token)
            press.assert_called_with(1, "backspace")
            focus.return_value = 2
            self.assertEqual(send(token), "focus")
            focus.return_value = 1
            self.assertEqual(send(token), "focus")
            second = send("backspaceStart")
            clock.return_value = 7
            self.assertEqual(send(second), "focus")
            self.assertEqual(press.call_count, 3)

    def test_no_focus(self):
        with patch.object(app.native, "focus", return_value=None), patch.object(app.clipboard_guard, "prepare") as copy:
            self.assertEqual(app.phone_input("draft", str), "focus")
            copy.assert_not_called()

    def test_paste_once(self):
        result = []
        text = "  你好\n  hello "
        with (patch.object(app.native, "focus", return_value=1),
              patch.object(app.native, "ready", return_value=True),
              patch.object(app.native, "classic", return_value=False),
              patch.object(app, "field_text", return_value=""),
              patch.object(app, "clipboard_revision", return_value=3),
              patch.object(app.clipboard_guard, "prepare", side_effect=lambda text, done, **k:
                           done(app.clipboard_guard.Ticket(3))) as copy,
              patch.object(app.key_guard, "submit", side_effect=lambda t,a,v,done,**k:done("pressed")) as paste,
              patch.object(app, "verified_paste", side_effect=[None, 1]),
              patch.object(app.clipboard_guard, "restore", side_effect=lambda ticket, done: done(True)) as restore,
              patch.object(app.QTimer, "singleShot", lambda _, callback: callback())):
            app.phone_input(text, result.append)
            copy.assert_called_once()
            self.assertEqual(copy.call_args.args[0],text)
            paste.assert_called_once()
            self.assertEqual(paste.call_args.args[:3],(1,"paste",3))
            restore.assert_called_once()
            self.assertEqual(restore.call_args.args[0].revision,3)
            self.assertEqual(result, ["ok"])
