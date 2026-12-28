"""A movable, non-activating dictation control for Windows."""
import ctypes
from ctypes import wintypes
from PySide6.QtCore import Qt, QPoint, QPointF, QRectF, QTimer, QSettings
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient
from PySide6.QtWidgets import QApplication, QWidget, QToolTip


class FloatingMic(QWidget):
    def __init__(self, menu, toggle, state, settings=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint |
                         Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowTitle("Inko · 悬浮麦克风")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(40, 40)
        self.prefs = settings or QSettings("Inko", "FloatingMic")
        self.toggle = toggle
        self.state = state
        self.status = None
        self.anchor = None
        self.phone_press = False
        self.dragging = False
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.setTimerType(Qt.PreciseTimer)
        # A remote second tap can take 340 ms plus a 180 ms hold to become a drag.
        self.pending.setInterval(max(600, QApplication.doubleClickInterval()))
        self.pending.timeout.connect(self.confirm_click)
        self.action = menu.addAction("悬浮麦克风")
        self.action.setCheckable(True)
        self.action.toggled.connect(self.enable)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self.action.setChecked(self.prefs.value("visible", True, type=bool))
        QApplication.instance().screenRemoved.connect(self.place)
        for screen in QApplication.screens():
            screen.availableGeometryChanged.connect(self.place)

    def nativeEvent(self, kind, message):
        msg = wintypes.MSG.from_address(int(message)).message
        if msg in (0x201, 0x203):  # WM_LBUTTONDOWN, WM_LBUTTONDBLCLK
            from native import PHONE_MOUSE_TAG
            self.phone_press = ctypes.windll.user32.GetMessageExtraInfo() == PHONE_MOUSE_TAG
        if msg == 0x21:  # WM_MOUSEACTIVATE
            return True, 3  # MA_NOACTIVATE, still deliver the click
        return super().nativeEvent(kind, message)

    def enable(self, enabled):
        self.prefs.setValue("visible", enabled)
        if enabled:
            self.place()
            self.refresh()
            self.show()
            self.timer.start()
        else:
            self.pending.stop()
            self.anchor = None
            self.timer.stop()
            self.hide()

    def place(self):
        bounds = QApplication.primaryScreen().availableGeometry()
        fallback = QPoint(bounds.right()-self.width()-9, bounds.top()+round(bounds.height()*.66))
        point = self.prefs.value("position", fallback, type=QPoint)
        screen = QApplication.screenAt(point + self.rect().center())
        self.move(self.clamp(point, screen.availableGeometry()) if screen else fallback)

    def clamp(self, pos, area):
        return QPoint(max(area.left(), min(area.right()+1-self.width(), pos.x())),
                      max(area.top(), min(area.bottom()+1-self.height(), pos.y())))

    def refresh(self):
        status = self.state()
        if status == self.status:
            return
        self.pending.stop()
        self.status = status
        label = {"idle": "开始口述", "listening": "结束口述", "busy": "正在识别",
                 "offline": "请先打开电脑上的 Inko"}[status]
        self.setAccessibleName(label)
        self.setToolTip(label + " · 拖动移位 · 右键隐藏")
        self.update()

    def mousePressEvent(self, event):
        self.pending.stop()
        if event.button() == Qt.RightButton:
            self.action.setChecked(False)
        elif event.button() == Qt.LeftButton:
            self.anchor = event.globalPosition().toPoint()
            self.offset = self.anchor - self.pos()
            self.dragging = False
            QToolTip.hideText()
            self.update()

    def mouseDoubleClickEvent(self, event):
        # Qt sends this instead of a second press. Keep tracking the held finger.
        self.mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.anchor is None or not event.buttons() & Qt.LeftButton:
            return
        point = event.globalPosition().toPoint()
        if (point-self.anchor).manhattanLength() >= 5:
            self.dragging = True
        if self.dragging:
            screen = QApplication.screenAt(point) or self.screen()
            self.move(self.clamp(point-self.offset, screen.availableGeometry()))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.anchor is None:
            return
        delta = (event.globalPosition().toPoint()-self.anchor).manhattanLength()
        self.anchor = None
        self.update()
        if self.dragging or delta >= 5:
            self.prefs.setValue("position", self.pos())
            self.prefs.sync()
            return
        self.refresh()
        if self.status in ("busy", "offline"):
            QToolTip.showText(event.globalPosition().toPoint(), self.toolTip(), self)
            return
        if self.phone_press:
            self.pending.start()
        else:
            self.toggle()
            QTimer.singleShot(100, self.refresh)

    def confirm_click(self):
        if not self.isVisible() or self.anchor is not None or self.state() != self.status:
            return
        self.toggle()
        QTimer.singleShot(100, self.refresh)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self.status == "listening"
        p.setOpacity(1 if active or self.underMouse() else .78)
        p.translate(20, 20)
        if self.anchor is not None and not self.dragging:
            p.scale(.92, .92)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 46))
        p.drawEllipse(QPointF(0, 1), 18.5, 18.5)
        fill = QLinearGradient(0, -17, 0, 17)
        fill.setColorAt(0, QColor("#f36a53" if active else "#424348"))
        fill.setColorAt(1, QColor("#c43829" if active else "#18191d"))
        p.setBrush(fill)
        p.setPen(QPen(QColor(255, 255, 255, 86), .9))
        p.drawEllipse(QPointF(), 17, 17)
        if active:
            p.setBrush(Qt.white)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(-6, -6, 12, 12), 2.5, 2.5)
            return
        color = QColor("#999a9d" if self.status == "offline" else "#fff8ef")
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        if self.status == "busy":
            for x in (-6, 0, 6):
                p.drawEllipse(QPointF(x, 0), 1.6, 1.6)
            return
        p.drawRoundedRect(QRectF(-3.6, -9.5, 7.2, 12), 3.6, 3.6)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(-6.7, -7.5, 13.4, 13.4), 180*16, 180*16)
        p.drawLine(QPointF(0, 6), QPointF(0, 9))
        p.drawLine(QPointF(-3, 9), QPointF(3, 9))
        p.end()
