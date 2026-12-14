# -*- coding: utf-8 -*-
"""Param 定義からオプションダイアログを自動生成する。"""
from __future__ import absolute_import

from .. import manual
from .qt import QtCore, QtGui, QtWidgets


class ColorButton(QtWidgets.QPushButton):
    def __init__(self, rgb, parent=None):
        super(ColorButton, self).__init__(parent)
        self.setFixedWidth(60)
        self.clicked.connect(self._pick)
        self.on_change = None   # 色を選んだ時に呼ぶ (アトリビュートエディタ用)
        self.set_rgb(rgb)

    def set_rgb(self, rgb):
        self._rgb = tuple(rgb)
        color = QtGui.QColor.fromRgbF(*self._rgb)
        self.setStyleSheet("background-color: %s;" % color.name())

    def rgb(self):
        return self._rgb

    def _pick(self):
        color = QtWidgets.QColorDialog.getColor(
            QtGui.QColor.fromRgbF(*self._rgb), self)
        if color.isValid():
            self.set_rgb((color.redF(), color.greenF(), color.blueF()))
            if self.on_change:
                self.on_change()


def _event_x(event):
    """マウスの画面上の横位置 (PySide6 / PySide2)。"""
    if hasattr(event, "globalPosition"):
        return event.globalPosition().x()
    return event.globalPos().x()


class _DragValue(object):
    """数値の欄を左右にドラッグして値を変える (Ctrl で細かく、Shift で大きく)。

    欄をクリックして離すと (ドラッグしなければ) 今までどおり文字で入力できる。
    文字の入力中 (前のクリックで入力に入った後) のドラッグは、文字の選択になる。
    1 ピクセルで「1 ステップの 1/10」動く。

    Qt は、マウスを押した瞬間 (イベントフィルターより前) に欄へフォーカスを渡す。
    そのため「フォーカスがある = 入力中」とは決められない。このクリックで入ったフォーカス
    (_focus_by_press) は入力中に数えない。
    """

    DRAG_START = 3       # これだけ動いたらドラッグとみなす (ピクセル)
    PER_PIXEL = 0.1      # 1 ピクセルで動くステップの割合
    FINE, COARSE = 0.1, 10.0

    def _init_drag(self):
        self._press_x = None
        self._dragging = False
        self._drag_from = 0.0
        self._focus_by_press = False
        edit = self.lineEdit()
        edit.installEventFilter(self)
        edit.setCursor(QtCore.Qt.SizeHorCursor)

    def focusInEvent(self, event):
        if event.reason() == QtCore.Qt.MouseFocusReason:   # マウスを押してフォーカスが入った
            self._focus_by_press = True
        super(_DragValue, self).focusInEvent(event)

    def focusOutEvent(self, event):
        self._focus_by_press = False
        super(_DragValue, self).focusOutEvent(event)

    def _drag_step(self, modifiers):
        k = self.PER_PIXEL
        if modifiers & QtCore.Qt.ControlModifier:
            k *= self.FINE
        if modifiers & QtCore.Qt.ShiftModifier:
            k *= self.COARSE
        return self.singleStep() * k

    def eventFilter(self, obj, event):
        if obj is not self.lineEdit() or not self.isEnabled():
            return super(_DragValue, self).eventFilter(obj, event)
        t = event.type()
        if t == QtCore.QEvent.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
            fresh = self._focus_by_press   # このクリックでフォーカスが入った
            self._focus_by_press = False
            if obj.hasFocus() and not fresh:
                return super(_DragValue, self).eventFilter(obj, event)   # 入力中: 文字の選択
            self._press_x = _event_x(event)
            self._dragging = False
            self._drag_from = self.value()
            return True
        if self._press_x is None:
            return super(_DragValue, self).eventFilter(obj, event)
        if t == QtCore.QEvent.MouseMove:
            dx = _event_x(event) - self._press_x
            if not self._dragging and abs(dx) >= self.DRAG_START:
                self._dragging = True
            if self._dragging:
                self.setValue(self._drag_from + dx * self._drag_step(event.modifiers()))
            return True
        if t == QtCore.QEvent.MouseButtonRelease:
            dragged = self._dragging
            self._press_x = None
            self._dragging = False
            if dragged:   # 入力には入らない (フォーカスを外すと editingFinished が出る)
                if self.hasFocus():
                    self.clearFocus()
                else:
                    self.editingFinished.emit()
            else:   # クリックだけ: 文字で入力する
                self.setFocus(QtCore.Qt.OtherFocusReason)
                obj.selectAll()
            return True
        return super(_DragValue, self).eventFilter(obj, event)


class DragSpinBox(_DragValue, QtWidgets.QSpinBox):
    def __init__(self, parent=None):
        super(DragSpinBox, self).__init__(parent)
        self._init_drag()

    def setValue(self, value):
        super(DragSpinBox, self).setValue(int(round(value)))


class DragDoubleSpinBox(_DragValue, QtWidgets.QDoubleSpinBox):
    def __init__(self, parent=None):
        super(DragDoubleSpinBox, self).__init__(parent)
        self._init_drag()


def _make_editor(param, value):
    """(widget, getter, setter) を返す。"""
    kind = param.kind
    if kind == "bool":
        w = QtWidgets.QCheckBox()
        return w, w.isChecked, w.setChecked
    if kind in ("int", "float"):
        # 画面の値 (0〜1 の割合は 0〜100) で見せ、読み書きは元の値
        if kind == "int":
            w = DragSpinBox()
            lo, hi = -10 ** 9, 10 ** 9
        else:
            w = DragDoubleSpinBox()
            w.setDecimals(param.display_decimals)
            lo, hi = -1e9, 1e9
        w.setRange(param.display_minimum if param.minimum is not None else lo,
                   param.display_maximum if param.maximum is not None else hi)
        if param.step is not None:
            w.setSingleStep(param.display_step)
        return (w, lambda: param.from_display(w.value()),
                lambda v: w.setValue(param.to_display(v)))
    if kind == "str":
        w = QtWidgets.QLineEdit()
        return w, w.text, w.setText
    if kind == "file":
        return _file_editor(param)
    if kind == "choice":
        w = QtWidgets.QComboBox()
        w.addItems(param.choices)
        return (w, w.currentText,
                lambda v: w.setCurrentIndex(max(0, w.findText(v))))
    if kind == "color":
        w = ColorButton(value)
        return w, w.rgb, w.set_rgb
    raise ValueError(kind)


IMAGE_FILTER = u"画像 (*.png *.tga *.tif *.tiff *.exr *.jpg *.jpeg);;すべてのファイル (*.*)"


def _file_editor(param):
    """パスの入力欄 + 「参照...」ボタン。"""
    w = QtWidgets.QWidget()
    edit = QtWidgets.QLineEdit()
    edit.setPlaceholderText(u"空欄: ツールが作る既定の絵")
    browse = QtWidgets.QPushButton(u"参照...")

    def pick():
        import os
        start = os.path.dirname(edit.text()) if edit.text() else ""
        path, _ = QtWidgets.QFileDialog.getOpenFileName(w, param.label, start, IMAGE_FILTER)
        if path:
            edit.setText(path)

    browse.clicked.connect(pick)
    row = QtWidgets.QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(edit, 1)
    row.addWidget(browse)
    w.line_edit = edit
    return w, edit.text, edit.setText


class ParamDialog(QtWidgets.QDialog):
    """ツールのオプション設定ダイアログ。

    「適用」でツールに値を保存して実行、「保存」で保存のみ。
    「説明書」で、このツールの説明 (図付き) をブラウザで開く。
    """

    APPLY = 2

    def __init__(self, tool, parent=None):
        super(ParamDialog, self).__init__(parent)
        self.tool = tool
        self.setWindowTitle(u"%s オプション" % tool.label)
        self._editors = {}

        form = QtWidgets.QFormLayout()
        for param in tool.params:
            widget, getter, setter = _make_editor(param, tool.values[param.name])
            setter(tool.values[param.name])
            if param.tooltip:
                widget.setToolTip(param.tooltip)
            self._editors[param.name] = (getter, setter)
            form.addRow(param.label, widget)

        if tool.tooltip:
            desc = QtWidgets.QLabel(tool.tooltip)
            desc.setWordWrap(True)
        else:
            desc = None

        apply_btn = QtWidgets.QPushButton(u"適用")
        save_btn = QtWidgets.QPushButton(u"保存")
        reset_btn = QtWidgets.QPushButton(u"リセット")
        close_btn = QtWidgets.QPushButton(u"閉じる")
        apply_btn.clicked.connect(self._on_apply)
        save_btn.clicked.connect(self._on_save)
        reset_btn.clicked.connect(self._on_reset)
        close_btn.clicked.connect(self.reject)
        self.manual_button = QtWidgets.QPushButton(u"？ " + manual.LABEL)
        self.manual_button.setToolTip(manual.TOOLTIP + u"\nこのツールの説明の所が開きます。")
        self.manual_button.setAutoDefault(False)
        self.manual_button.setEnabled(manual.available())
        self.manual_button.clicked.connect(self._on_manual)

        buttons = QtWidgets.QHBoxLayout()
        for b in (apply_btn, save_btn, reset_btn, close_btn, self.manual_button):
            buttons.addWidget(b)

        layout = QtWidgets.QVBoxLayout(self)
        if desc:
            layout.addWidget(desc)
        layout.addLayout(form)
        layout.addStretch(1)
        layout.addLayout(buttons)
        self.setMinimumWidth(360)

    def values(self):
        return dict((name, getter()) for name, (getter, _) in self._editors.items())

    def _store(self):
        self.tool.set_values(self.values())

    def _on_apply(self):
        self._store()
        self.done(self.APPLY)

    def _on_save(self):
        self._store()
        self.accept()

    def _on_manual(self):
        return manual.open_manual(manual.anchor_for_tool(self.tool))

    def _on_reset(self):
        defaults = self.tool.default_values()
        for name, (_, setter) in self._editors.items():
            setter(defaults[name])
