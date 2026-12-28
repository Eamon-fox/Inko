"""No microphone, hotkeys, real desktop or network needed."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, QRect, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from floating_mic import FloatingMic


class FloatingTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = QSettings(str(Path(folder.name) / "mic.ini"), QSettings.IniFormat)
        self.menu = QMenu()
        self.toggle = Mock()
        self.state = Mock(return_value="idle")
        self.mic = FloatingMic(self.menu, self.toggle, self.state, self.settings)
        self.addCleanup(self.mic.close)
        self.app.processEvents()
        self.mic.pending.setInterval(50)

    def test_control(self):
        mic = self.mic
        self.assertTrue(mic.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(mic.testAttribute(Qt.WA_ShowWithoutActivating))
        QTest.mouseClick(mic, Qt.LeftButton)
        self.toggle.assert_called_once()
        self.assertFalse(mic.pending.isActive())
        self.toggle.reset_mock()
        mic.phone_press = True
        QTest.mouseClick(mic, Qt.LeftButton)
        QTest.mouseClick(mic, Qt.LeftButton)
        self.toggle.assert_not_called()
        QTest.qWait(90)
        self.toggle.assert_called_once()
        self.state.return_value = "listening"
        mic.refresh()
        self.assertEqual(mic.accessibleName(), "结束口述")
        QTest.mouseClick(mic, Qt.LeftButton)
        QTest.qWait(90)
        self.assertEqual(self.toggle.call_count, 2)
        self.state.return_value = "busy"
        QTest.mouseClick(mic, Qt.LeftButton)
        QTest.qWait(90)
        self.assertEqual(self.toggle.call_count, 2)

    def test_tap_hold_drag_never_toggles(self):
        mic = self.mic
        mic.phone_press = True
        for press in (QTest.mousePress, QTest.mouseDClick):
            QTest.mouseClick(mic, Qt.LeftButton)
            press(mic, Qt.LeftButton, pos=QPoint(20, 20))
            QTest.qWait(90)
            self.toggle.assert_not_called()
            QTest.mouseMove(mic, QPoint(8, 5))
            QTest.mouseRelease(mic, Qt.LeftButton, pos=QPoint(20, 20))
            QTest.qWait(90)
            self.toggle.assert_not_called()

    def test_external_toggle_or_hide_cancels_pending_click(self):
        self.mic.phone_press = True
        QTest.mouseClick(self.mic, Qt.LeftButton)
        self.state.return_value = "listening"
        QTest.qWait(90)
        QTest.mouseClick(self.mic, Qt.LeftButton)
        self.mic.action.setChecked(False)
        QTest.qWait(90)
        self.toggle.assert_not_called()

    def test_local_press_cancels_remote_timer(self):
        self.mic.phone_press = True
        QTest.mouseClick(self.mic, Qt.LeftButton)
        self.mic.phone_press = False
        QTest.mouseClick(self.mic, Qt.LeftButton)
        self.toggle.assert_called_once()
        QTest.qWait(90)
        self.toggle.assert_called_once()

    def test_drag_and_hide(self):
        mic = self.mic
        self.assertEqual(mic.clamp(QPoint(-2000, 999), QRect(-1000, 0, 1000, 500)), QPoint(-1000, 460))
        QTest.mousePress(mic, Qt.LeftButton, pos=QPoint(20, 20))
        QTest.mouseMove(mic, QPoint(6, 13))
        QTest.mouseRelease(mic, Qt.LeftButton, pos=QPoint(20, 20))
        self.assertEqual(self.settings.value("position"), mic.pos())
        self.toggle.assert_not_called()
        QTest.mouseClick(mic, Qt.RightButton)
        self.assertFalse(mic.isVisible())
        self.assertFalse(self.settings.value("visible", type=bool))
        mic.action.trigger()
        self.assertTrue(mic.isVisible())
