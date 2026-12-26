"""Render the actual floating widget on a virtual screen. No mic or desktop capture."""

import os

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="3")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QColor, QPainter
from PIL import Image
from style import FloatBar
import math


class Clock:
    now = 0

    def start(self):
        self.started = self.now

    def elapsed(self):
        return self.now - self.started


if __name__ == "__main__":
    a = QApplication([])
    w = FloatBar()
    assert a.platformName() == "offscreen"
    w.age = Clock()
    frames = []
    strip = QImage(720, 176, QImage.Format_RGB32)
    strip.fill(QColor("#f4f4f1"))
    for ms in range(0, 3800, 20):
        w.age.now = ms
        if ms < 2240 and not ms % 80:
            level = 0.26 * (0.55 + 0.45 * math.sin(ms / 93)) ** 2 + 0.012
            if 800 <= ms <= 1040 or ms >= 2080:
                level = 0.0
            w.listen(level)
        if ms == 2240:
            w.busy()
        if ms == 2840:
            w.show_state("done")
        if w.isVisible():
            w.advance()
        if ms % 40:
            continue
        frame = QImage(408, 192, QImage.Format_RGB32)
        frame.fill(QColor("#f4f4f1"))
        if w.isVisible():
            pic = w.grab()
            if ms == 1360:
                pic.save("ui-bar.png")
            pic.setDevicePixelRatio(1)
            p = QPainter(frame)
            p.drawPixmap(48, 24, pic)
            p.end()
            if ms in (1360, 2480, 3000):
                p = QPainter(strip)
                p.drawPixmap({1360: 28, 2480: 280, 3000: 480}[ms], 16, pic)
                p.end()
        rgb = frame.convertToFormat(QImage.Format_RGB888)
        frames.append(Image.frombytes("RGB", (408, 192), bytes(rgb.constBits())))
    assert not w.isVisible() and not w.frames.isActive()
    strip.save("bar-states.png")
    frames[0].save(
        "bar-preview.gif", save_all=True, append_images=frames[1:], loop=0, duration=40, optimize=True
    )
