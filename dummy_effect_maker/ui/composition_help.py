# -*- coding: utf-8 -*-
"""構図ガイドの使い方のウインドウ (左でガイドを選ぶと、右に図と説明)。

図の線は composition.py と同じ (カメラに重ねる線と同じ形)。赤い丸は主役を置く目安の点。
"""
from __future__ import absolute_import

from .. import composition as cg
from .qt import QtCore, QtGui, QtWidgets

WINDOW_OBJECT_NAME = "DummyEffectMakerCompositionHelp"
_OPEN = []   # 開いているウインドウ (ガベージコレクションで消えないように持っておく)


class GuideDiagram(QtWidgets.QWidget):
    """画面の枠と、ガイドの線・目安の点。"""

    def __init__(self, aspect, parent=None):
        super(GuideDiagram, self).__init__(parent)
        self.aspect = aspect
        self.values = None
        self.setMinimumSize(320, 200)

    def set_values(self, values):
        self.values = dict(values)
        self.update()

    def paintEvent(self, event):
        if not self.values:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        margin = 12.0
        w = self.width() - 2 * margin
        h = w / self.aspect
        if h > self.height() - 2 * margin:
            h = self.height() - 2 * margin
            w = h * self.aspect
        x0 = (self.width() - w) / 2.0
        y0 = (self.height() - h) / 2.0
        grad = QtGui.QLinearGradient(0, y0, 0, y0 + h)
        grad.setColorAt(0.0, QtGui.QColor(70, 92, 118))
        grad.setColorAt(1.0, QtGui.QColor(48, 54, 62))
        p.fillRect(QtCore.QRectF(x0, y0, w, h), grad)

        def pt(uv):
            return QtCore.QPointF(x0 + uv[0] * w, y0 + (1.0 - uv[1]) * h)

        pen = QtGui.QPen(QtGui.QColor(255, 214, 51))
        pen.setWidthF(1.5)
        p.setPen(pen)
        for _, line in cg.guide_lines(self.values, self.aspect):
            p.drawPolyline(QtGui.QPolygonF([pt(q) for q in line]))
        pen = QtGui.QPen(QtGui.QColor(255, 80, 80))
        pen.setWidthF(2.0)
        p.setPen(pen)
        for q in cg.focus_points(self.values, self.aspect):
            p.drawEllipse(pt(q), 7.0, 7.0)
        p.setPen(QtGui.QPen(QtGui.QColor(200, 200, 200)))
        p.drawRect(QtCore.QRectF(x0, y0, w, h))
        p.end()


def _html(guide):
    doc = cg.HELP[guide]
    items = u"".join(u"<li>%s</li>" % s for s in doc["how"])
    return (u"<h2>%s</h2><p>%s</p><h3>使い方</h3><ul>%s</ul><p><b>ヒント:</b> %s</p>"
            u"<p style='color:gray'>図の赤い丸: 主役を置く目安の点</p>"
            % (guide, doc["summary"], items, doc["tips"]))


class CompositionHelpWindow(QtWidgets.QWidget):
    def __init__(self, aspect, values=None, parent=None):
        super(CompositionHelpWindow, self).__init__(parent)
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle(u"構図ガイドの使い方")
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Window)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.resize(820, 520)
        base = {"guide": cg.GUIDE_THIRDS, "diagonals": cg.DIAGONAL_BOTH,
                "spiral_corner": cg.CORNERS[0], "spiral_squares": True}
        base.update(values or {})
        self.values = base

        self.list = QtWidgets.QListWidget()
        self.list.addItems(cg.GUIDES)
        self.list.setFixedWidth(190)
        self.diagram = GuideDiagram(aspect)
        self.text = QtWidgets.QTextBrowser()
        self.text.setOpenExternalLinks(False)
        right = QtWidgets.QVBoxLayout()
        right.addWidget(self.diagram, 3)
        right.addWidget(self.text, 2)
        layout = QtWidgets.QHBoxLayout(self)
        layout.addWidget(self.list)
        layout.addLayout(right, 1)

        self.list.currentRowChanged.connect(self.show_guide)
        self.list.setCurrentRow(cg.GUIDES.index(self.values["guide"]))
        self.show_guide(self.list.currentRow())

    def show_guide(self, row):
        if row < 0:
            return
        guide = cg.GUIDES[row]
        self.values["guide"] = guide
        self.diagram.set_values(self.values)
        self.text.setHtml(_html(guide))

    def closeEvent(self, event):
        if self in _OPEN:
            _OPEN.remove(self)
        super(CompositionHelpWindow, self).closeEvent(event)


def show(parent=None, aspect=16.0 / 9.0, values=None):
    """使い方のウインドウを開く (開いていれば前に出して、選んだガイドの所を出す)。"""
    for win in list(_OPEN):
        try:
            if values:
                win.values.update(values)
                win.list.setCurrentRow(cg.GUIDES.index(values["guide"]))
                win.show_guide(win.list.currentRow())
            win.show()
            win.raise_()
            win.activateWindow()
            return win
        except RuntimeError:   # 閉じて消えたウインドウ
            _OPEN.remove(win)
    win = CompositionHelpWindow(aspect, values, parent)
    _OPEN.append(win)
    win.show()
    return win
