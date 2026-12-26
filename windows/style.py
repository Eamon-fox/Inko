from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtSvg import QSvgRenderer
import math

INK = "#242426"
RED = "#d94e32"
GRAY = "#777775"
PAPER = "#fcfcfb"
LINE = "#e8e6e2"
CSS = """
QWidget {color:#242426;font-family:"Microsoft YaHei UI";font-size:14px;}
QWidget#root,QDialog,QMessageBox,QMenu {background:#fcfcfb;}
QFrame#sidebar {background:#f3f2ef;border-right:1px solid #eae8e5;}
QFrame#card {background:#ffffff;border:1px solid #e8e6e2;border-radius:14px;}
QLabel {background:transparent;border:none;}
QPushButton,QToolButton {border:1px solid #e3e2de;background:white;border-radius:9px;padding:7px 14px;font-size:13px;font-weight:500;}
QPushButton:hover {background:#f6f5f2;}
QPushButton:disabled {color:#9f9e9a;background:#f0efec;}
QPushButton#primary {background:#252528;color:white;border:none;padding:10px 18px;font-weight:600;}
QPushButton#primary:hover {background:#434345;}
QPushButton#primary:disabled {color:#bdbbb8;background:#f1f0ed;}
QPushButton#red {background:#d94e32;color:white;border:none;padding:10px 16px;font-weight:600;}
QPushButton#red:hover {background:#bd4228;}
QPushButton#link {background:transparent;border:none;color:#747472;padding:5px 6px;}
QPushButton#link:hover {color:#c7452a;background:#f6eeea;}
QPushButton#nav {padding:10px 13px;text-align:left;border:none;background:transparent;color:#605f5d;font-size:14px;}
QPushButton#nav:checked {background:white;color:#242426;font-weight:600;}
QPushButton#nav:hover:!checked {background:#eae9e5;}
QLineEdit,QPlainTextEdit,QComboBox {background:white;border:1px solid #dedcd8;border-radius:9px;padding:9px 12px;selection-background-color:#ffd5c8;selection-color:#242426;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus {border-color:#d8765e;}

QComboBox QAbstractItemView {background:white;selection-background-color:#f8e5dc;selection-color:#242426;}
QScrollArea,QScrollArea>QWidget>QWidget {background:transparent;border:none;}
QScrollBar:vertical {width:6px;background:transparent;}
QScrollBar::handle:vertical {background:#d9d8d4;min-height:32px;border-radius:3px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QMenu {padding:5px;border:1px solid #dedcd8;}
QMenu::item {padding:8px 20px;}
QMenu::item:selected {background:#fae8e0;}
QToolTip {background:#252528;color:white;padding:5px;border:none;}
"""
PATHS = {
    "check": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M7 12l3 3 7-7",
    "home": "M3 11L12 3L21 11V20H15V14H9V20H3Z",
    "history": "M3 11A9 9 0 1 1 5 18M3 5V11H9M12 7V12L16 14",
    "book": "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
    "settings": "M3 7H7M12 7H21M3 17H13M18 17H21M12 7A2.5 2.5 0 1 1 7 7A2.5 2.5 0 1 1 12 7M18 17A2.5 2.5 0 1 1 13 17A2.5 2.5 0 1 1 18 17",
    "mic": "M9 5A3 3 0 0 1 15 5V12A3 3 0 0 1 9 12ZM5 11A7 7 0 0 0 19 11M12 18V22M9 22H15",
    "copy": "M9 9H21V21H9ZM15 6V3H3V15H6",
    "play": "M6 4L19 12L6 20Z",
    "edit": "M4 16L16 4L20 8L8 20L3 21ZM14 6L18 10",
    "add": "M12 4V20M4 12H20",
    "arrow": "M5 12H19M13 6L19 12L13 18",
    "sound": "M3 10V14M7.5 6V18M12 3V21M16.5 6V18M21 10V14",
    "quit": "M10 4H4V20H10M10 12H21M16 7L21 12L16 17",
    "stop": "M5 5H19V19H5Z",
}


def icon(name, color=INK, size=20):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p)
    p.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def logo(n=128):
    out = QPixmap(n, n)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(n / 64, n / 64)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ed5c3b"))
    p.drawRoundedRect(QRectF(0, 0, 64, 64), 18, 18)
    p.setBrush(Qt.white)
    for i, (y, h) in enumerate([(26, 15), (17, 30), (10, 44), (21, 22), (25, 12)]):
        p.drawRoundedRect(QRectF(11 + i * 9.2, y, 5.7, h), 2.85, 2.85)
    p.end()
    return out


def label(s, size=14, color=INK, weight=400, wrap=False):
    w = QLabel(s)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f"font-size:{size}px;color:{color};font-weight:{weight};")
    w.setWordWrap(wrap)
    return w


def btn(s, slot=None, kind="", sym=None):
    b = QPushButton(s)
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if sym:
        b.setIcon(icon(sym, "#ffffff" if kind in ("primary", "red") else "#626260"))
        b.setIconSize(QSize(17, 17))
        if s:
            b.setText("  " + s)
    if slot:
        b.clicked.connect(lambda checked=False: slot())
    b.setAutoDefault(False)
    return b


def box(parent=None, vertical=True, margin=0, gap=10):
    b = QVBoxLayout(parent) if vertical else QHBoxLayout(parent)
    b.setContentsMargins(*((margin,) * 4 if isinstance(margin, int) else margin))
    b.setSpacing(gap)
    return b


def card():
    f = QFrame()
    f.setObjectName("card")
    return f


def row(*args, gap=10):
    l = box(None, False, gap=gap)
    for w in args:
        if w is None:
            l.addStretch()
        elif isinstance(w, int):
            l.addSpacing(w)
        elif isinstance(w, QLayout):
            l.addLayout(w)
        else:
            l.addWidget(w)
    return l


def clear(lay):
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        if item.layout():
            clear(item.layout())


class WordSuggestion(QWidget):
    """A non-activating, short-lived action, also available on the dictionary page."""

    def __init__(self, accept, dismiss):
        super().__init__(
            None,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.term = ""
        panel = card()
        outer = box(self, True, 0)
        outer.addWidget(panel)
        content = box(panel, False, (14, 8, 8, 8), 8)
        self.word = label("", 14, INK, 600)
        self.add = btn("加入词典", lambda: accept(self.term), "primary")
        self.skip = btn("忽略", lambda: dismiss(self.term), "link")
        for b in (self.add, self.skip):
            b.setFocusPolicy(Qt.NoFocus)
        content.addWidget(self.word)
        content.addWidget(self.add)
        content.addWidget(self.skip)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def offer(self, term):
        self.term = term
        self.word.setText(term)
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        rect = screen.availableGeometry()
        self.adjustSize()
        self.move(rect.center().x() - self.width() // 2, rect.bottom() - self.height() - 38)
        self.show()
        self.timer.start(9000)


def scroller():
    scr = QScrollArea()
    scr.setWidgetResizable(True)
    scr.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    wrap = QWidget()
    scr.setWidget(wrap)
    lay = box(wrap, True, (0, 1, 7, 8), 10)
    lay.setAlignment(Qt.AlignTop)
    return scr, lay


def line(ph="", value=""):
    t = QLineEdit(value)
    t.setPlaceholderText(ph)
    t.setClearButtonEnabled(True)
    return t


class WaveCard(QFrame):
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 18, 18)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor("#f9ede5"))
        wd = self.width()
        h = self.height()
        for j in range(31):
            curve = QPainterPath()
            for k in range(161):
                x = k / 160
                y = (
                    0.52
                    + 0.10 * math.sin(x * 9 + j * 0.07)
                    + (j - 15) * 0.011
                    + (x**0.6) * 0.32 * math.sin(x * 8.7 + j * 0.067 - 1.6)
                )
                point = QPointF(wd - 370 + 435 * x, y * h)
                if k == 0:
                    curve.moveTo(point)
                else:
                    curve.lineTo(point)
            grad = QLinearGradient(wd - 370, 0, wd - 30, 0)
            grad.setColorAt(0, QColor(221, 79, 42, 0))
            grad.setColorAt(0.56, QColor(228, 88, 51, 145))
            grad.setColorAt(1, QColor(229, 86, 50, 210))
            p.setPen(QPen(QBrush(grad), 1.05))
            p.drawPath(curve)
        p.end()


class FloatBar(QWidget):
    """A fixed, click-through surface. Only the pill inside it changes size."""

    def __init__(self):
        super().__init__(
            None,
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
            | Qt.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(104, 48)
        self.state = ""
        self.text = ""
        self.levels = [0.0] * 15
        self.target = self.levels.copy()
        self.span = 36.0
        self.start_span = self.span
        self.end_span = self.span
        self.age = QElapsedTimer()
        self.frames = QTimer(self)
        self.frames.setInterval(20)
        self.frames.timeout.connect(self.advance)
        self.font_small = QFont("Microsoft YaHei UI")
        self.font_small.setPixelSize(12)

    def show_state(self, state, text=""):
        if state == self.state and text == self.text and self.isVisible():
            return
        self.state, self.text = state, text
        self.age.start()
        self.start_span = self.span if self.isVisible() else 36.0
        if state == "notice":
            self.end_span = QFontMetrics(self.font_small).horizontalAdvance(text) + 32
            self.start_span = self.end_span
        else:
            self.end_span = {"listening": 84, "busy": 46, "done": 32, "off": 32}[state]
        if state == "listening":
            self.levels = [0.0] * 15
            self.target = self.levels.copy()
        self.setAccessibleName(
            {"listening": "录音中", "busy": "处理中", "done": "已输入", "off": "已取消"}.get(state, text)
        )
        width = max(104, int(self.end_span) + 20)
        if not self.isVisible() or self.width() != width:
            screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            bounds = screen.availableGeometry()
            self.setFixedWidth(width)
            self.move(bounds.center().x() - width // 2, bounds.bottom() - 62)
        self.span = min(self.start_span, width - 20)
        self.start_span = self.span
        self.show()
        self.frames.start()
        self.update()

    def listen(self, level):
        self.show_state("listening")
        # 80 ms microphone blocks. A fast attack and slower release ease the steps.
        energy = min(1.0, math.sqrt(max(0.0, level - 0.006) * 2.8))
        self.target = self.target[1:8] + [energy] + self.target[7:14]

    def busy(self):
        self.show_state("busy")

    def message(self, text):
        self.show_state("notice", text)

    def advance(self):
        ms = self.age.elapsed()
        t = min(1.0, ms / 135)
        self.span = self.end_span + (self.start_span - self.end_span) * (1 - t) ** 3
        if self.state == "listening":
            self.levels = [
                a + (b - a) * (0.48 if b > a else 0.24) for a, b in zip(self.levels, self.target)
            ]
        elif self.state == "notice" and ms >= 150:
            self.frames.stop()
        elif self.state in ("done", "off") and ms >= 390:
            self.hide()
            return
        self.update()

    def hideEvent(self, event):
        self.frames.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.state:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, 22)
        ms = self.age.elapsed()
        if self.state in ("done", "off"):
            p.setOpacity(min(1.0, max(0.0, (390 - ms) / 120)))
        body = QRectF(-self.span / 2, -14, self.span, 28)
        p.setPen(Qt.NoPen)
        for step in range(18):
            d = 6 - step / 3
            p.setBrush(QColor(10, 12, 18, 1 + step // 4))
            p.drawRoundedRect(body.adjusted(-d, -d, d, d).translated(0, 2), 14 + d, 14 + d)
        fill = QLinearGradient(0, -14, 0, 14)
        fill.setColorAt(0, QColor(43, 44, 49, 252))
        fill.setColorAt(1, QColor(23, 24, 28, 252))
        p.setBrush(fill)
        p.setPen(QPen(QColor(255, 255, 255, 46), 0.8))
        p.drawRoundedRect(body.adjusted(0.4, 0.4, -0.4, -0.4), 13.6, 13.6)
        p.setPen(Qt.NoPen)
        if self.state == "listening":
            p.scale(self.span / 84, 1)
            p.setBrush(QColor(255, 96, 76, 34))
            p.drawEllipse(QPointF(-29, 0), 5.2, 5.2)
            p.setBrush(QColor("#ff705d"))
            p.drawEllipse(QPointF(-29, 0), 2.9, 2.9)
            for i, v in enumerate(self.levels):
                taper = 1 - 0.76 * (abs(i - 7) / 7) ** 1.7
                height = 2.15 + 14 * v * taper * (1.0 if i % 2 else 0.72)
                p.setBrush(QColor(250, 250, 253, int(130 + 120 * taper)))
                p.drawRoundedRect(
                    QRectF(6 + (i - 7) * 3.65 - 1.05, -height / 2, 2.1, height), 1.05, 1.05
                )
        elif self.state == "busy":
            for i in range(3):
                phase = max(0.0, math.sin((ms - i * 90) * math.tau / 820)) ** 2
                p.setBrush(QColor(255, 255, 255, 140 + int(115 * phase)))
                p.drawEllipse(QPointF((i - 1) * 7, 1 - 3.5 * phase), 1.9, 1.9)
        elif self.state in ("done", "off"):
            p.setPen(
                QPen(
                    QColor("#8af0c2" if self.state == "done" else "#dadbe1"),
                    1.9,
                    Qt.SolidLine,
                    Qt.RoundCap,
                    Qt.RoundJoin,
                )
            )
            if self.state == "done":
                path = QPainterPath(QPointF(-5, 0))
                path.lineTo(-1.5, 3.4)
                path.lineTo(5.2, -3.8)
                p.drawPath(path)
            else:
                p.drawLine(QPointF(-3, -3), QPointF(3, 3))
                p.drawLine(QPointF(-3, 3), QPointF(3, -3))
        else:
            p.setPen(QColor("#f8f8fa"))
            p.setFont(self.font_small)
            p.drawText(body, Qt.AlignCenter, self.text)
        p.end()
