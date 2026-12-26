import tempfile
from app import *

a = QApplication([])
a.setStyle("Fusion")
a.setStyleSheet(CSS)
with tempfile.TemporaryDirectory() as tmp:
    win = Main(Path(tmp), test=True)
    win.prepare = lambda: None
    win.resize(955, 620)
    for i in [0, 3, 2, 1]:
        win.switch(i)
        win.ensurePolished()
        win.layout().activate()
        win.grab().scaledToWidth(960, Qt.SmoothTransformation).save("ui%d.png" % i)
    win.store.db.close()
    win.quit()
