"""Keyboard isolation checks using strictly synthetic Win32 calls."""
from contextlib import ExitStack
import time
import unittest
from unittest.mock import patch
import app
import key_guard
import native


class KeyGuard(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.target = (111, 222, 333, (444,))
        self.user = stack.enter_context(patch.object(native, "user"))
        self.user.GetForegroundWindow.return_value = 111
        self.user.GetClipboardSequenceNumber.return_value = 90
        self.user.SendInput.side_effect = lambda n, *args: n
        self.focus = stack.enter_context(patch.object(native, "focus", return_value=self.target))
        stack.enter_context(patch.object(native.win32api, "GetAsyncKeyState", return_value=0))

    def execute(self, action, data):
        return key_guard.execute([list(self.target), False, action, data], time.monotonic()+2)

    def test_unicode_no_chords_or_controls(self):
        for text in ("a\rb", "x\ny", "a\tb", "x\x1b", "x\0", "a"*4097):
            self.assertEqual(self.execute("unicode", text), "busy")
        self.user.SendInput.assert_not_called()
        self.assertEqual(self.execute("unicode", "声😀"), "pressed")
        count, events, _ = self.user.SendInput.call_args.args
        self.assertEqual(count, 6)
        self.assertEqual([e.data.ki.flags for e in events], [4,6]*3)
        self.assertEqual([e.data.ki.scan for e in events[::2]], [0x58f0,0xd83d,0xde00])

    def test_paste_stale_partial_expired(self):
        self.assertEqual(self.execute("paste", 91), "focus")
        self.assertEqual(key_guard.execute([self.target,False,"paste",90],0), "expired")
        self.user.SendInput.assert_not_called()
        self.user.SendInput.side_effect = lambda *args: 1
        self.assertEqual(self.execute("paste", 90), "unknown")
        self.assertEqual(self.user.SendInput.call_count, 2)
        count, released, _ = self.user.SendInput.call_args.args
        self.assertEqual((count, released[0].data.ki.key, released[0].data.ki.flags), (1, 17, 2))

    def test_focus_switch_rejected(self):
        self.focus.return_value = (111,222,333,(445,))
        for action, data in (("unicode","测试"), ("key","enter"), ("paste",90)):
            self.assertEqual(self.execute(action,data),"focus")
        self.user.SendInput.assert_not_called()

    def test_last_moment_expiry(self):
        with patch.object(native.time, "monotonic", side_effect=[10,11,15]):
            self.assertEqual(self.execute("key","enter"),"expired")
        self.user.SendInput.assert_not_called()
