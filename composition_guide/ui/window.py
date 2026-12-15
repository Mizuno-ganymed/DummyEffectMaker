# -*- coding: utf-8 -*-
"""構図ガイドのウインドウ。

    左:「ガイド」タブ = 設定 (ガイド・対角線・渦の中心・色・太さ・距離) と、「カメラに付ける」「隠す / 表示する」「削除」
       「背景」タブ = カメラの背景に絵・動画を貼る (不透明度・合わせ方・手前に重ねる・開始フレーム)
    右: 今選んでいるガイドの図 (カメラに重ねる線と同じ形。赤い丸は主役を置く目安の点。背景があればその絵も) と、使い方

設定を変えると、相手のガイド (選択中のガイド → 選択中のカメラのガイド → …。backend.target) にすぐ反映する。
相手が無い時は、次に「カメラに付ける」で作るガイドの設定になる。
backend はシーンを触るモジュール (Maya なら maya_guide)。None の時 (Maya の外) は図と使い方だけ見られる。
背景は backend.background (Maya なら maya_background) を通して触る。
"""
from __future__ import absolute_import

import os

from .. import __version__
from .. import background as bgs
from .. import lines as cg
from .. import settings as st
from .qt import QtCore, QtGui, QtWidgets

WINDOW_OBJECT_NAME = "CompositionGuideWindow"
NO_BACKEND_TIP = u"Maya の中で開いた時に使えます"
TAB_GUIDE, TAB_BACKGROUND = 0, 1
PREVIEW_WIDTH = 640     # 図に出す背景の絵は、この横幅まで縮めて読む


class GuideDiagram(QtWidgets.QWidget):
    """画面の枠と、ガイドの線・目安の点。"""

    def __init__(self, aspect=16.0 / 9.0, parent=None):
        super(GuideDiagram, self).__init__(parent)
        self.aspect = aspect
        self.values = None
        self.background = None      # 背景: dict(image=QImage か None, aspect, fit, opacity)
        self.setMinimumSize(320, 200)

    def set_values(self, values, aspect=None):
        self.values = dict(values)
        if aspect:
            self.aspect = aspect
        self.update()

    def set_background(self, background):
        """図に出す背景 (None で無し)。dict(image, aspect, fit, opacity)。"""
        self.background = dict(background) if background else None
        self.update()

    def _paint_background(self, p, frame):
        """背景の絵を、今の「合わせ方」で画面の枠の中に描く (絵が読めない時は灰色の四角)。"""
        bg = self.background
        w, h = bgs.fit_size(frame.width(), frame.height(), bg.get("aspect") or self.aspect, bg.get("fit"))
        rect = QtCore.QRectF(frame.center().x() - w / 2.0, frame.center().y() - h / 2.0, w, h)
        p.save()
        p.setClipRect(frame)
        p.setOpacity(min(max(bg.get("opacity", 100.0) / 100.0, 0.0), 1.0))
        image = bg.get("image")
        if image is not None and not image.isNull():
            p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
            p.drawImage(rect, image)
        else:
            p.fillRect(rect, QtGui.QBrush(QtGui.QColor(150, 150, 150), QtCore.Qt.BDiagPattern))
        p.restore()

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
        if self.background:
            self._paint_background(p, QtCore.QRectF(x0, y0, w, h))

        def pt(uv):
            return QtCore.QPointF(x0 + uv[0] * w, y0 + (1.0 - uv[1]) * h)

        r, g, b = self.values.get("color", (1.0, 0.84, 0.2))
        pen = QtGui.QPen(QtGui.QColor.fromRgbF(r, g, b))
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


def help_text(guide):
    """ガイド 1 つ分の使い方 (ウインドウの右下に出す HTML)。"""
    doc = cg.HELP[guide]
    items = u"".join(u"<li>%s</li>" % s for s in doc["how"])
    return (u"<h2>%s</h2><p>%s</p><h3>使い方</h3><ul>%s</ul><p><b>ヒント:</b> %s</p>"
            u"<p style='color:gray'>図の赤い丸: 主役を置く目安の点</p>"
            % (guide, doc["summary"], items, doc["tips"]))


class ColorButton(QtWidgets.QPushButton):
    """色を見せるボタン (押すと色を選ぶ画面)。"""
    changed = QtCore.Signal(tuple)

    def __init__(self, color, parent=None):
        super(ColorButton, self).__init__(parent)
        self.color = tuple(color)
        self.setFixedHeight(22)
        self.clicked.connect(self.pick)
        self._paint()

    def _paint(self):
        r, g, b = [int(round(c * 255)) for c in self.color]
        self.setStyleSheet("background-color: rgb(%d, %d, %d); border: 1px solid #222;" % (r, g, b))

    def set_color(self, color, emit=False):
        self.color = tuple(float(c) for c in color)
        self._paint()
        if emit:
            self.changed.emit(self.color)

    def pick(self):
        start = QtGui.QColor.fromRgbF(*self.color)
        chosen = QtWidgets.QColorDialog.getColor(start, self, u"線の色")
        if chosen.isValid():
            self.set_color((chosen.redF(), chosen.greenF(), chosen.blueF()), emit=True)


class GuideWindow(QtWidgets.QWidget):
    def __init__(self, backend=None, parent=None):
        super(GuideWindow, self).__init__(parent)
        self.backend = backend
        self.values = st.defaults()
        self.target = None
        self.controls = {}
        self.labels = {}
        self.bg_backend = getattr(backend, "background", None)   # 背景を触るモジュール (無ければ背景タブは使えない)
        self.bg_values = bgs.defaults()
        self.bg_target = None
        self.bg_info = None
        self.bg_controls = {}
        self.bg_labels = {}
        self.show_progress = True     # 動画の変換中に、進み具合のダイアログを出す
        self._preview = (None, None)  # (絵のパス, 図に出す QImage)
        self._jobs = []
        self._loading = False
        self.setObjectName(WINDOW_OBJECT_NAME)
        self.setWindowTitle(u"構図ガイド %s" % __version__)
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Window)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.resize(940, 600)
        self._build()
        self.refresh()
        if backend is not None:
            try:
                self._jobs = backend.watch(self._on_scene_changed)
            except Exception:   # 知らせが受け取れなくても、ボタンを押した時には読み直す
                self._jobs = []

    # ------------------------------------------------------------ 画面を作る
    def _build(self):
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_guide_page(), u"ガイド")
        self.tabs.addTab(self._build_background_page(), u"背景")
        self.tabs.setTabToolTip(TAB_GUIDE, u"カメラの画面に、構図の目安の線を重ねる")
        self.tabs.setTabToolTip(TAB_BACKGROUND, u"カメラの背景に、絵や動画を貼る")
        self.log_label = QtWidgets.QLabel()
        self.log_label.setWordWrap(True)
        self.log_label.setStyleSheet("color: gray;")
        left = QtWidgets.QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.tabs, 1)
        left.addWidget(self.log_label)
        holder = QtWidgets.QWidget()
        holder.setLayout(left)
        holder.setFixedWidth(330)

        self.diagram = GuideDiagram()
        self.text = QtWidgets.QTextBrowser()
        self.text.setOpenExternalLinks(False)
        right = QtWidgets.QVBoxLayout()
        right.addWidget(self.diagram, 3)
        right.addWidget(self.text, 2)
        layout = QtWidgets.QHBoxLayout(self)
        layout.addWidget(holder)
        layout.addLayout(right, 1)
        self.tabs.currentChanged.connect(lambda index: self._show_guide())

    def _build_guide_page(self):
        left = QtWidgets.QVBoxLayout()
        self.target_label = QtWidgets.QLabel()
        self.target_label.setWordWrap(True)
        left.addWidget(self.target_label)

        box = QtWidgets.QGroupBox(u"設定")
        form = QtWidgets.QFormLayout(box)
        for s in st.SETTINGS:
            widget = self._control(s, self._edited)
            label = QtWidgets.QLabel(s.label)
            for w in (widget, label):
                w.setToolTip(s.tooltip)
            form.addRow(label, widget)
            self.controls[s.name] = widget
            self.labels[s.name] = label
        left.addWidget(box)

        self.attach_button = QtWidgets.QPushButton(u"カメラに付ける")
        self.attach_button.setToolTip(u"カメラを選んで押すと、そのカメラの画面に線を重ねます\n"
                                      u"(未選択ならアクティブなビューのカメラ)。\n"
                                      u"線はレンダリングには写りません。")
        self.visible_button = QtWidgets.QPushButton(u"隠す")
        self.visible_button.setToolTip(u"線を隠す / もう一度表示する (消さずに残す)")
        self.delete_button = QtWidgets.QPushButton(u"削除")
        self.delete_button.setToolTip(u"このガイドを消す")
        self.delete_all_button = QtWidgets.QPushButton(u"すべて削除")
        self.delete_all_button.setToolTip(u"シーンの構図ガイドを全部消す")
        left.addWidget(self.attach_button)
        row = QtWidgets.QHBoxLayout()
        for b in (self.visible_button, self.delete_button, self.delete_all_button):
            row.addWidget(b)
        left.addLayout(row)
        self.attach_button.clicked.connect(self.attach)
        self.visible_button.clicked.connect(self.toggle_visible)
        self.delete_button.clicked.connect(self.delete_target)
        self.delete_all_button.clicked.connect(self.delete_all)

        left.addStretch(1)
        note = QtWidgets.QLabel(u"線はカーブなので、レンダリングには写りません (ビューポートとプレイブラストだけ)。\n"
                                u"設定はガイドのアトリビュートにもあり、キーを打てます。")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        left.addWidget(note)
        page = QtWidgets.QWidget()
        page.setLayout(left)
        return page

    def _build_background_page(self):
        left = QtWidgets.QVBoxLayout()
        self.bg_target_label = QtWidgets.QLabel()
        self.bg_target_label.setWordWrap(True)
        left.addWidget(self.bg_target_label)

        self.bg_choose_button = QtWidgets.QPushButton(u"絵・動画を選んで貼る...")
        self.bg_choose_button.setToolTip(u"カメラを選んで押すと、そのカメラの背景に絵や動画を貼ります\n"
                                         u"(未選択ならアクティブなビューのカメラ)。\n"
                                         u"もう貼ってあるカメラでは、絵が入れ替わります。\n"
                                         u"動画 (mp4 など) は、連番の絵に変換してから貼ります。")
        left.addWidget(self.bg_choose_button)

        box = QtWidgets.QGroupBox(u"設定")
        form = QtWidgets.QFormLayout(box)
        for s in bgs.SETTINGS:
            widget = self._control(s, self._bg_edited)
            label = QtWidgets.QLabel(s.label)
            for w in (widget, label):
                w.setToolTip(s.tooltip)
            form.addRow(label, widget)
            self.bg_controls[s.name] = widget
            self.bg_labels[s.name] = label
        left.addWidget(box)

        self.bg_visible_button = QtWidgets.QPushButton(u"隠す")
        self.bg_visible_button.setToolTip(u"背景を隠す / もう一度表示する (外さずに残す)")
        self.bg_remove_button = QtWidgets.QPushButton(u"外す")
        self.bg_remove_button.setToolTip(u"この背景を外す (絵のファイルは消さない)")
        self.bg_remove_all_button = QtWidgets.QPushButton(u"すべて外す")
        self.bg_remove_all_button.setToolTip(u"シーンの背景を全部外す (絵のファイルは消さない)")
        row = QtWidgets.QHBoxLayout()
        for b in (self.bg_visible_button, self.bg_remove_button, self.bg_remove_all_button):
            row.addWidget(b)
        left.addLayout(row)
        self.bg_choose_button.clicked.connect(self.choose_background)
        self.bg_visible_button.clicked.connect(self.toggle_bg_visible)
        self.bg_remove_button.clicked.connect(self.remove_background)
        self.bg_remove_all_button.clicked.connect(self.remove_all_backgrounds)

        left.addStretch(1)
        note = QtWidgets.QLabel(u"背景は、そのカメラから見た時だけ出ます。レンダリングにも写るので、"
                                u"写したくない時は隠してください。\n"
                                u"動画は、動画と同じ場所の「名前_frames」フォルダに連番の絵を作ってから貼ります。")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        left.addWidget(note)
        page = QtWidgets.QWidget()
        page.setLayout(left)
        return page

    def _control(self, s, edited):
        """設定 1 つ分の入力の部品。変えたら edited(名前, 値) を呼ぶ。"""
        if s.kind == "choice":
            w = QtWidgets.QComboBox()
            w.addItems(s.choices)
            w.currentIndexChanged.connect(lambda i, n=s.name, c=s.choices: edited(n, c[i]))
        elif s.kind == "bool":
            w = QtWidgets.QCheckBox()
            w.toggled.connect(lambda on, n=s.name: edited(n, bool(on)))
        elif s.kind == "color":
            w = ColorButton(s.default)
            w.changed.connect(lambda c, n=s.name: edited(n, tuple(c)))
        else:
            w = QtWidgets.QDoubleSpinBox()
            w.setDecimals(s.decimals)
            w.setSingleStep(s.step)
            w.setRange(s.minimum if s.minimum is not None else -1e9,
                       s.maximum if s.maximum is not None else 1e9)
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda x, n=s.name: edited(n, float(x)))
        return w

    # ------------------------------------------------------------ 値 ⇔ 画面
    @staticmethod
    def _put(settings, controls, values):
        for s in settings:
            w, value = controls[s.name], values[s.name]
            if s.kind == "choice":
                w.setCurrentIndex(s.choices.index(value))
            elif s.kind == "bool":
                w.setChecked(bool(value))
            elif s.kind == "color":
                w.set_color(value)
            else:
                w.setValue(value)

    def _show_values(self):
        """self.values・self.bg_values を画面に出す (シーンには書かない)。"""
        self._loading = True
        try:
            self._put(st.SETTINGS, self.controls, self.values)
            self._put(bgs.SETTINGS, self.bg_controls, self.bg_values)
        finally:
            self._loading = False
        self._show_guide()

    def _preview_image(self, path):
        """図に出す背景の絵 (縮めて読む。読めない種類なら None)。同じ絵は読み直さない。"""
        if self._preview[0] == path:
            return self._preview[1]
        image = None
        try:
            reader = QtGui.QImageReader(path)
            size = reader.size()
            if size.isValid() and size.width() > PREVIEW_WIDTH:
                reader.setScaledSize(QtCore.QSize(PREVIEW_WIDTH,
                                                  max(1, int(round(size.height() * PREVIEW_WIDTH / float(size.width()))))))
            image = reader.read()
            if image.isNull():
                image = None
        except Exception:
            image = None
        self._preview = (path, image)
        return image

    def _diagram_background(self):
        """図に出す背景 (相手の背景があり、表示中の時)。"""
        if self.bg_target is None or not self.bg_info:
            return None
        return dict(image=self._preview_image(self.bg_info.get("file")), aspect=self.bg_info.get("aspect"),
                    fit=self.bg_values["fit"], opacity=self.bg_values["opacity"])

    def _show_guide(self):
        """図・使い方・そのガイドに関係ない設定の薄い表示。"""
        guide = self.values["guide"]
        aspect = None
        if self.backend is not None:
            try:
                aspect = self.backend.aspect()
            except Exception:
                aspect = None
        self.diagram.set_values(self.values, aspect)
        self.diagram.set_background(self._diagram_background())
        if self.tabs.currentIndex() == TAB_BACKGROUND:
            self.text.setHtml(bgs.help_html(maya=True))
        else:
            self.text.setHtml(help_text(guide))
        for s in st.SETTINGS:
            on = s.only is None or s.only == guide
            self.controls[s.name].setEnabled(on)
            self.labels[s.name].setEnabled(on)
        # 動く背景 (動画・連番) の時だけ効く設定。相手が無い時は、次に貼る背景の設定なので触れる
        animated = self.bg_target is None or bool(self.bg_info and self.bg_info.get("sequence"))
        for name in bgs.ANIMATED_ONLY:
            self.bg_controls[name].setEnabled(animated)
            self.bg_labels[name].setEnabled(animated)

    def _edited(self, name, value):
        """画面で設定を変えた: 相手のガイドがあれば、すぐ書く。"""
        if self._loading:
            return
        self.values[name] = st.BY_NAME[name].clean(value)
        self._show_guide()
        if self.backend is None or self.target is None:
            return
        try:
            self.backend.write(self.target, name, self.values[name])
        except Exception as e:
            self.log(u"✖ %s" % e)

    def set_value(self, name, value):
        """設定を 1 つ変える (画面で変えたのと同じ。相手のガイドにも書く)。"""
        self.values[name] = st.BY_NAME[name].clean(value)
        self._show_values()
        if self.backend is not None and self.target is not None:
            try:
                self.backend.write(self.target, name, self.values[name])
            except Exception as e:
                self.log(u"✖ %s" % e)

    def _bg_edited(self, name, value):
        """画面で背景の設定を変えた: 相手の背景があれば、すぐ書く。"""
        if self._loading:
            return
        self.bg_values[name] = bgs.BY_NAME[name].clean(value)
        self._show_guide()
        if self.bg_backend is None or self.bg_target is None:
            return
        try:
            self.bg_backend.write(self.bg_target, name, self.bg_values[name])
        except Exception as e:
            self.log(u"✖ %s" % e)

    def set_bg_value(self, name, value):
        """背景の設定を 1 つ変える (画面で変えたのと同じ。相手の背景にも書く)。"""
        self.bg_values[name] = bgs.BY_NAME[name].clean(value)
        self._show_values()
        if self.bg_backend is not None and self.bg_target is not None:
            try:
                self.bg_backend.write(self.bg_target, name, self.bg_values[name])
            except Exception as e:
                self.log(u"✖ %s" % e)

    def log(self, message):
        self.log_label.setText(message)

    # ------------------------------------------------------------ シーンを読む
    def refresh(self):
        """相手のガイドを探し直して、その設定を画面に出す (相手が無ければ、画面の設定はそのまま)。"""
        b = self.backend
        self.target = None
        count = 0
        if b is not None:
            try:
                self.target = b.target()
                count = len(b.all_guides())
                if self.target is not None:
                    self.values = b.read(self.target)
            except Exception as e:
                self.log(u"✖ %s" % e)
        bg_count, bg_camera = self._read_background()
        self._show_values()
        self._show_background_state(bg_count, bg_camera)
        if b is None:
            self.target_label.setText(u"<b>Maya の外です</b><br>図と使い方だけ見られます。")
        elif self.target is not None:
            cam = b.camera_of(self.target)
            self.target_label.setText(u"<b>相手: %s</b><br>カメラ: %s"
                                      % (b.short(self.target), b.short(cam) if cam else u"(見つかりません)"))
        elif count:
            self.target_label.setText(u"<b>相手: なし</b><br>ガイドか、ガイドの付いたカメラを選んでください (%d 個あります)。"
                                      % count)
        else:
            self.target_label.setText(u"<b>相手: なし</b><br>カメラを選んで「カメラに付ける」を押してください。")
        has = self.target is not None
        self.attach_button.setEnabled(b is not None)
        self.visible_button.setEnabled(has)
        self.delete_button.setEnabled(has)
        self.delete_all_button.setEnabled(count > 0)
        shown = True
        if has:
            try:
                shown = b.is_visible(self.target)
            except Exception:
                shown = True
        self.visible_button.setText(u"隠す" if shown else u"表示する")
        if b is None:
            for w in (self.attach_button, self.visible_button, self.delete_button, self.delete_all_button):
                w.setToolTip(NO_BACKEND_TIP)

    def _read_background(self):
        """相手の背景を探し直して、その設定を読む。(シーンの背景の数, 貼る先のカメラ) を返す。"""
        m = self.bg_backend
        self.bg_target = None
        self.bg_info = None
        count, camera = 0, None
        if m is None:
            return count, camera
        try:
            self.bg_target = m.target()
            count = len(m.all_backgrounds())
            if self.bg_target is not None:
                self.bg_values = m.read(self.bg_target)
                self.bg_info = m.info(self.bg_target)
                camera = m.camera_of(self.bg_target)
            else:
                camera = m.target_camera()
        except Exception as e:
            if self.bg_target is not None:
                self.log(u"✖ %s" % e)
        return count, camera

    def _file_text(self, info):
        """背景のファイルの説明 (ファイル名と、連番なら枚数)。"""
        name = os.path.basename(info.get("source") or info.get("file") or u"")
        if info.get("kind") == bgs.KIND_MOVIE:
            return u"%s (動画 → 連番 %d 枚)" % (name, info.get("count") or 0)
        if info.get("sequence"):
            return u"%s (連番 %d 枚)" % (name, info.get("count") or 0)
        return name

    def _show_background_state(self, count, camera):
        m = self.bg_backend
        short = self.backend.short if self.backend is not None else (lambda n: n)
        cam = short(camera) if camera else u"(見つかりません)"
        if m is None:
            self.bg_target_label.setText(u"<b>Maya の外です</b><br>背景は Maya の中で貼れます。")
        elif self.bg_target is not None:
            self.bg_target_label.setText(u"<b>背景: %s</b><br>カメラ: %s<br>ファイル: %s"
                                         % (short(self.bg_target), cam, self._file_text(self.bg_info or {})))
        elif count:
            self.bg_target_label.setText(u"<b>背景: なし</b><br>貼るカメラ: %s<br>"
                                         u"(背景は %d 個あります。背景か、そのカメラを選ぶと設定が出ます)" % (cam, count))
        else:
            self.bg_target_label.setText(u"<b>背景: なし</b><br>貼るカメラ: %s" % cam)
        has = self.bg_target is not None
        self.bg_choose_button.setEnabled(m is not None)
        self.bg_visible_button.setEnabled(has)
        self.bg_remove_button.setEnabled(has)
        self.bg_remove_all_button.setEnabled(count > 0)
        shown = True
        if has:
            try:
                shown = m.is_visible(self.bg_target)
            except Exception:
                shown = True
        self.bg_visible_button.setText(u"隠す" if shown else u"表示する")
        if m is None:
            for w in (self.bg_choose_button, self.bg_visible_button, self.bg_remove_button,
                      self.bg_remove_all_button):
                w.setToolTip(NO_BACKEND_TIP)

    def _on_scene_changed(self, *args):
        try:
            self.refresh()
        except RuntimeError:   # 閉じて消えたウインドウ
            self._stop_watching()

    # ------------------------------------------------------------ ボタン
    def _run(self, action):
        """シーンを変える処理を動かす (エラーは下の行に出す)。うまくいけば結果、だめなら None。"""
        try:
            return action()
        except Exception as e:
            self.log(u"✖ %s" % e)
            return None

    def attach(self):
        if self.backend is None:
            return None
        values = dict(self.values)
        result = self._run(lambda: self.backend.attach(values=values))
        if result is None:
            self.refresh()
            return None
        root, created = result
        self.refresh()
        b = self.backend
        cam = b.camera_of(root)
        name = b.short(cam) if cam else u"?"
        if created:
            self.log(u"%s をカメラ %s に付けました。" % (b.short(root), name))
        else:
            self.log(u"カメラ %s にはもう付いています (%s)。" % (name, b.short(root)))
        return root

    def toggle_visible(self):
        if self.backend is None or self.target is None:
            return
        root = self.target
        shown = self.backend.is_visible(root)
        if self._run(lambda: self.backend.set_visible([root], not shown) or True):
            self.log(u"%s を%s。" % (self.backend.short(root), u"隠しました" if shown else u"表示しました"))
        self.refresh()

    def delete_target(self):
        if self.backend is None or self.target is None:
            return
        name = self.backend.short(self.target)
        root = self.target
        if self._run(lambda: self.backend.delete([root])) is not None:
            self.log(u"%s を消しました。" % name)
        self.refresh()

    def delete_all(self):
        if self.backend is None:
            return
        n = self._run(lambda: self.backend.delete(self.backend.all_guides()))
        if n is not None:
            self.log(u"構図ガイドを %d 個消しました。" % n)
        self.refresh()

    # ------------------------------------------------------------ 背景のボタン
    def choose_background(self):
        """ファイルを選ぶ画面を出して、選んだ絵・動画を貼る。"""
        if self.bg_backend is None:
            return None
        start = u""
        if self.bg_info:
            start = os.path.dirname(self.bg_info.get("source") or self.bg_info.get("file") or u"")
        path = QtWidgets.QFileDialog.getOpenFileName(self, u"背景にする絵・動画", start, bgs.file_filter())[0]
        if not path:
            return None
        return self.set_background_file(path)

    def _ask_sequence(self, path, sequence):
        """番号の付いた絵を選んだ時: 連番 (動く背景) として読むかを聞く。"""
        answer = QtWidgets.QMessageBox.question(
            self, u"連番の絵", u"%s は番号の付いた絵です (%d 枚あります)。\n連番の絵として、フレームに合わせて進めますか？\n\n"
                               u"「いいえ」を選ぶと、この 1 枚だけを貼ります。"
            % (os.path.basename(path), sequence["count"]),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.Yes)
        return answer == QtWidgets.QMessageBox.Yes

    def _movie_progress(self, path):
        """動画の変換中の進み具合のダイアログ。(ダイアログ, 知らせを受ける関数)。出さない時は (None, None)。"""
        if not self.show_progress:
            return None, None
        dialog = QtWidgets.QProgressDialog(u"動画を連番の絵に変換しています...\n%s" % os.path.basename(path),
                                           u"やめる", 0, 0, self)
        dialog.setWindowTitle(u"構図ガイド")
        dialog.setWindowModality(QtCore.Qt.WindowModal)
        dialog.setMinimumDuration(500)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)

        def progress(done, total):
            if total > 0:
                dialog.setMaximum(total)
                dialog.setValue(min(done, total))
            return not dialog.wasCanceled()
        return dialog, progress

    def set_background_file(self, path, sequence=None):
        """絵・動画 path を、カメラの背景に貼る。うまくいけば背景、だめなら None。

        sequence: 番号の付いた絵を連番として読むか (None なら、連番らしい時に聞く)。
        """
        m = self.bg_backend
        if m is None:
            return None
        kind = bgs.kind_of(path)
        if kind is None:
            self.log(u"✖ この種類のファイルは貼れません: %s" % os.path.basename(path))
            return None
        if kind == bgs.KIND_IMAGE and sequence is None:
            found = bgs.sequence_of(path)
            sequence = bool(found) and self._ask_sequence(path, found)
        dialog, progress = (None, None)
        if kind == bgs.KIND_MOVIE:
            dialog, progress = self._movie_progress(path)
        values = dict(self.bg_values)
        try:
            result = self._run(lambda: m.attach_file(path, values=values, sequence=sequence, progress=progress))
        finally:
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
        if result is None:
            message = self.log_label.text()
            self.refresh()
            self.log(message)
            return None
        bg, created = result
        self.refresh()
        cam = m.camera_of(bg)
        name = self.backend.short(cam) if cam else u"?"
        text = self._file_text(m.info(bg))
        if created:
            self.log(u"カメラ %s の背景に %s を貼りました。" % (name, text))
        else:
            self.log(u"カメラ %s の背景を %s に入れ替えました。" % (name, text))
        return bg

    def toggle_bg_visible(self):
        m = self.bg_backend
        if m is None or self.bg_target is None:
            return
        bg = self.bg_target
        shown = m.is_visible(bg)
        if self._run(lambda: m.set_visible([bg], not shown) or True):
            self.log(u"背景 %s を%s。" % (self.backend.short(bg), u"隠しました" if shown else u"表示しました"))
        self.refresh()

    def remove_background(self):
        m = self.bg_backend
        if m is None or self.bg_target is None:
            return
        bg = self.bg_target
        name = self.backend.short(bg)
        if self._run(lambda: m.delete([bg])) is not None:
            self.log(u"背景 %s を外しました。" % name)
        self.refresh()

    def remove_all_backgrounds(self):
        m = self.bg_backend
        if m is None:
            return
        n = self._run(lambda: m.delete(m.all_backgrounds()))
        if n is not None:
            self.log(u"背景を %d 個外しました。" % n)
        self.refresh()

    # ------------------------------------------------------------ 閉じる
    def _stop_watching(self):
        jobs, self._jobs = self._jobs, []
        if jobs and self.backend is not None:
            try:
                self.backend.unwatch(jobs)
            except Exception:
                pass

    def closeEvent(self, event):
        self._stop_watching()
        super(GuideWindow, self).closeEvent(event)
