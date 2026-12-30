"""Synthetic clipboard and isolated process tests. Never access the user's clipboard."""
import ctypes as c
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import clipboard_guard as guard


class Formats(unittest.TestCase):
    def setUp(self):
        self.data = {13: "原始文字\0".encode("utf-16-le"), 0xc000: b"custom\0\0", 8: b"image"}
        self.sequence = 5
        board = Mock(CF_UNICODETEXT=13)
        board.GetClipboardSequenceNumber.side_effect = lambda: self.sequence
        board.GetClipboardOwner.return_value = 77
        board.CountClipboardFormats.side_effect = lambda: len(self.data)
        board.EnumClipboardFormats.side_effect = lambda fmt: list(self.data)[
            list(self.data).index(fmt)+1 if fmt else 0]
        board.EmptyClipboard.side_effect = self.data.clear
        board.SetClipboardData.side_effect = self.take_handle
        self.board = board
        self.read = Mock(side_effect=lambda fmt, remaining: self.data[fmt])
        for name, value in (("board", board), ("_read", self.read)):
            p = patch.object(guard, name, value)
            p.start()
            self.addCleanup(p.stop)

    def set_data(self, fmt, data):
        self.data[fmt] = data
        self.sequence += 1

    def take_handle(self, fmt, handle):
        # Real HGLOBAL with synthetic bytes, no system clipboard.
        data = _get_memory(handle)
        c.windll.kernel32.GlobalFree(c.c_void_p(handle))
        self.set_data(fmt, data)

    def call(self, op="prepare", revision=5, saved=None):
        return guard._transaction((op, time.monotonic() + 5, revision, "内容"), 77, saved)

    def test_multi_format_restore(self):
        original = self.data.copy()
        revision, saved = self.call()
        self.assertEqual(self.data, {13: "内容\0".encode("utf-16-le")})
        self.assertEqual(saved, list(original.items()))
        self.assertEqual(self.call("restore", revision, saved), (True, None))
        self.assertEqual(self.data, original)

    def test_changed_before_restore(self):
        revision, saved = self.call()
        self.set_data(13, b"new copy")
        self.assertEqual(self.call("restore", revision, saved), (None, None))
        self.assertEqual(self.data[13], b"new copy")
        self.assertEqual(self.board.EmptyClipboard.call_count, 1)

    def test_changed_or_expired_during_snapshot(self):
        self.board.GetClipboardSequenceNumber.side_effect = [5, 6]
        self.assertEqual(self.call(), (None, None))
        self.board.GetClipboardSequenceNumber.side_effect = None
        self.board.GetClipboardSequenceNumber.return_value = 5
        with patch.object(guard.time, "monotonic", side_effect=[1, 1, 10]):
            self.assertEqual(self.call(), (None, None))
        self.board.EmptyClipboard.assert_not_called()

    def test_owner_and_sequence_after_close(self):
        self.board.CloseClipboard.side_effect = lambda: setattr(self, "sequence", 10)
        self.assertEqual(self.call()[0], 10)
        self.board.GetClipboardOwner.return_value = 999
        self.assertEqual(self.call(revision=10), (None, None))

    def test_unsupported_handle_and_large_payload(self):
        self.data[2] = b"bitmap handle"
        with self.assertRaises(ValueError):
            self.call()
        self.assertNotIn(2, [a.args[0] for a in self.read.call_args_list])
        self.board.EmptyClipboard.assert_not_called()
        self.board.CloseClipboard.assert_called_once()
        self.board.GetClipboardDataHandle.return_value = 10
        with patch.object(guard.c, "windll") as api:
            api.kernel32.GlobalSize.return_value = guard.MAX_BYTES + 1
            with self.assertRaises(ValueError):
                _real_read(13, guard.MAX_BYTES)
        self.board.GetGlobalMemory.assert_not_called()

    def test_empty_dead_owner_and_format_count(self):
        self.data.clear()
        with patch.object(guard.c, "windll") as api:
            api.user32.GetClipboardOwner.return_value = 99
            with self.assertRaises(ValueError):
                self.call()
        self.board.CountClipboardFormats.side_effect = lambda: guard.MAX_FORMATS + 1
        with self.assertRaises(ValueError):
            self.call()
        self.board.EmptyClipboard.assert_not_called()
        self.read.assert_not_called()

    def test_unavailable_format_never_clears(self):
        self.read.side_effect = OSError()
        with self.assertRaises(OSError):
            self.call()
        self.board.EmptyClipboard.assert_not_called()
        self.board.CloseClipboard.assert_called_once()

    def test_explicit_copy_and_read(self):
        self.assertEqual(self.call("copy"), (6, None))
        self.read.assert_not_called()
        self.assertEqual(self.call("read"), ("内容", None))


_real_read = guard._read
_get_memory = guard.board.GetGlobalMemory


class Transport(unittest.TestCase):
    def setUp(self):
        self.qt = QApplication.instance() or QApplication([])
        self.addCleanup(self.close)
        p = patch.object(guard, "_revision", return_value=5)
        p.start()
        self.addCleanup(p.stop)

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition())

    def close(self):
        guard.shutdown()
        self.wait(lambda: guard._current is None)

    def fake(self, program):
        cmd = [sys.executable, "-B", "-u", "-c", "import json,sys,time\n" + program]
        p = patch.object(guard, "_command", return_value=cmd)
        self.addCleanup(p.stop)
        return p.start()

    def test_pipe_lease_and_restore(self):
        worker = self.fake(
            "assert json.loads(input())[0]=='prepare'\nprint(42)\n"
            "assert json.loads(input())[2]==42\nprint('true')\n")
        results = []
        guard.prepare("private", results.append)
        self.wait(lambda: results)
        self.assertEqual(results[0].revision, 42)
        self.assertNotIn("private", guard._current.proc.args)
        guard.prepare("another", results.append)
        self.assertIsNone(results[1])
        guard.restore(results[0], results.append)
        self.wait(lambda: guard._current is None)
        self.assertIs(results[2], True)
        worker.assert_called_once()

    def test_shutdown_and_busy_helper(self):
        self.fake("input()\ntime.sleep(15)")
        results = []
        guard.read_text(results.append)
        self.wait(lambda: guard._current.proc is not None)
        child = guard._current.proc
        guard.shutdown()
        self.wait(lambda: guard._current is None)
        self.assertIsNotNone(child.poll())
        self.assertEqual(results, [])

    def test_expired_hello_in_anonymous_pipe(self):
        # A zero deadline rejects before OpenClipboard, including under pythonw.
        exe = Path(sys.executable).with_name("pythonw.exe")
        p = subprocess.run([exe, "-E", "-B", "-m", "clipboard_guard"],
                           cwd=Path(__file__).parent, input=b'["read",0,null,null]\n',
                           capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b"null"))


if __name__ == "__main__":
    unittest.main()
