"""Offline modifier handling. No system hook or keyboard input."""
import unittest
from unittest.mock import patch
import app
import native


class AltTests(unittest.TestCase):
    def setUp(self):
        self.listener = native.RightAlt()
        self.keys = self.enter_patch(native.win32api, "GetAsyncKeyState", 0)
        self.post = self.enter_patch(native.user, "PostThreadMessageW", 1)
        self.send = self.enter_patch(native.user, "SendInput", 2)

    def enter_patch(self, obj, name, result):
        mock = patch.object(obj, name, return_value=result)
        self.addCleanup(mock.stop)
        return mock.start()

    def key(self, key=native.RIGHT_ALT, up=False, extended=True, extra=0, injected=False):
        flags = int(extended) | (128 if up else 0) | (16 if injected else 0)
        return self.listener.consume(native._KeyEvent(key, 0, flags, 0, extra))

    def test_tap_consumed_and_repeat_debounced(self):
        self.assertTrue(self.key())
        self.assertTrue(self.key())
        self.post.assert_not_called()
        self.assertTrue(self.key(up=True))
        self.post.assert_called_once_with(self.listener.owner, native.ALT_MESSAGE, 0, 0)
        self.assertFalse(self.key(up=True))
        self.send.assert_not_called()

    def test_paired_shortcut(self):
        for vk in (9, 0x73, 0x25, ord("J")):
            self.assertTrue(self.key())
            self.assertTrue(self.key(vk, extended=vk == 0x25))
            pair = self.send.call_args.args[1]
            alt, other = [item.data.ki for item in pair]
            self.assertEqual((alt.key, other.key), (native.RIGHT_ALT, vk))
            self.assertEqual((alt.flags, other.flags), (1, int(vk == 0x25)))
            self.assertFalse(self.key(injected=True, extra=alt.extra))
            self.assertFalse(self.key(vk, up=True))
            self.assertFalse(self.key(up=True))
        self.post.assert_not_called()

    def test_passthrough_left_alt_altgr_and_held_modifiers(self):
        self.assertFalse(self.key(0xA4))
        self.assertFalse(self.key(0xA4, up=True))
        for held in (16, 17, 18, 91, 92):
            self.keys.side_effect = lambda vk: 0x8000 if vk == held else 0
            self.assertFalse(self.key())
            self.assertFalse(self.key(up=True))
        self.post.assert_not_called()
        self.send.assert_not_called()

    def test_chord_rejected_by_os_does_not_trigger_recording(self):
        self.send.return_value = 0
        self.assertTrue(self.key())
        self.assertFalse(self.key(9))
        self.assertFalse(self.key(up=True))
        self.post.assert_not_called()

    def test_install_failure_is_not_reported_as_ready(self):
        with patch.object(native.user, "SetWindowsHookExW", return_value=None):
            self.assertFalse(native.register("右 Alt"))
            self.assertIsNone(native._right_alt)

    def test_unrelated_key_goes_straight_through(self):
        self.assertFalse(self.key(0x20))
        self.assertFalse(self.key(0x20, up=True))
        self.send.assert_not_called()
        self.post.assert_not_called()
        self.keys.assert_not_called()
