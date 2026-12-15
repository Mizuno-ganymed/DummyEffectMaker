# -*- coding: utf-8 -*-
"""構図ガイド (独立したツール) の Maya 版の検証 (mayapy で Maya を画面なしで動かす)。

    PYTHONIOENCODING=utf-8 mayapy tests/composition_guide_maya_verify.py

線の位置・設定の反映・ウインドウ・削除・アンドゥを確かめる。Dummy Effect Maker を読み込まずに動くことも確かめる。
カメラの背景 (絵・連番の絵・動画) も確かめる。絵と動画は一時フォルダに作る (動画は tests/data/clip.mp4 のコピー)。
"""
import os
import shutil
import sys
import tempfile
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

# ウインドウも検証するため、Maya より先に QApplication を作る
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from composition_guide.ui.qt import QtWidgets as _QtWidgets  # noqa: E402
_APP = _QtWidgets.QApplication([])

import maya.standalone  # noqa: E402
maya.standalone.initialize(name="python")
from maya import cmds  # noqa: E402

cmds.undoInfo(state=True, infinity=True)

import composition_guide  # noqa: E402
from composition_guide import background as bgs, lines as cg, maya_background as mb  # noqa: E402
from composition_guide import maya_guide as mg, movie, settings as st  # noqa: E402
from composition_guide.ui import window as win_mod  # noqa: E402

RESULTS = []
TMP = tempfile.mkdtemp(prefix="cg_maya_")
tempfile.tempdir = TMP      # テストが作る一時フォルダは全部この中 (最後に消す)


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print("[%s] %s %s" % ("PASS" if cond else "FAIL", name, detail))


def section(fn):
    def wrapper():
        print("\n=== %s ===" % fn.__name__)
        try:
            fn()
        except Exception:
            check(fn.__name__ + " (例外)", False, traceback.format_exc())
    wrapper.__name__ = fn.__name__
    return wrapper


def near(a, b, tol=1e-3):
    return all(abs(x - y) < tol for x, y in zip(a, b))


def new_scene():
    cmds.file(new=True, force=True)
    cmds.flushUndo()
    cam = cmds.camera(name="shotCam")[0]
    cmds.xform(cam, ws=True, t=(3, 2, 10), ro=(-5, 20, 0))
    return cmds.ls(cam, long=True)[0]


def set_resolution(w, h):
    cmds.setAttr("defaultResolution.width", w)
    cmds.setAttr("defaultResolution.height", h)
    cmds.setAttr("defaultResolution.deviceAspectRatio", w / float(h))


def ndc(cam, point):
    """ワールド座標 → カメラの画面座標 (横幅の半分 = 1、上下は ±1/アスペクト)。"""
    from maya.api import OpenMaya as om
    inv = om.MMatrix(cmds.getAttr(cam + ".worldInverseMatrix[0]"))
    p = om.MPoint(*point) * inv
    shape = cmds.listRelatives(cam, shapes=True, fullPath=True)[0]
    k = cmds.getAttr(shape + ".focalLength") / (cmds.getAttr(shape + ".horizontalFilmAperture") * 12.7)
    return (p.x / -p.z * k, p.y / -p.z * k, -p.z)


def visible_lines(root, cam):
    """見えている線の、画面の (u, v) の点の並び。"""
    aspect = cmds.getAttr("defaultResolution.deviceAspectRatio")
    out = []
    for c in cmds.listRelatives(root, allDescendents=True, type="nurbsCurve", fullPath=True) or []:
        node = cmds.listRelatives(c, parent=True, fullPath=True)[0]
        path = node.split("|")
        if not all(cmds.getAttr("|".join(path[:i]) + ".visibility") for i in range(2, len(path) + 1)):
            continue
        n = cmds.getAttr(c + ".spans") + cmds.getAttr(c + ".degree")
        pts = []
        for i in range(n):
            x, y, _ = ndc(cam, cmds.pointPosition(node + ".cv[%d]" % i, world=True))
            pts.append((round((x + 1) / 2, 3), round((y * aspect + 1) / 2, 3)))
        out.append(pts)
    return sorted(out)


def expected(v):
    aspect = cmds.getAttr("defaultResolution.deviceAspectRatio")
    return sorted([[(round(u, 3), round(w, 3)) for u, w in l] for _, l in cg.guide_lines(st.clean(v), aspect)])


def same(a, b):
    return len(a) == len(b) and all(
        len(x) == len(y) and all(abs(p[0] - q[0]) + abs(p[1] - q[1]) < 2e-3 for p, q in zip(x, y))
        for x, y in zip(a, b))


def leftovers():
    """ガイドが作ったノードの残り (ルート・線・計算のノード・エクスプレッション)。"""
    return cmds.ls("compGuide*") or []


@section
def c01_attach():
    """カメラに付ける: ルート・設定のアトリビュート・カメラとのつながり。同じカメラに 2 つは作らない。"""
    cam = new_scene()
    cmds.select(cam)
    root, created = mg.attach()
    check(u"付ける: 選んだカメラに compGuide1 ができる (作った後はそれが選ばれる)",
          created and mg.short(root) == "compGuide1" and mg.camera_of(root) == cam
          and cmds.ls(selection=True, long=True) == [root], root)
    attrs = [a for a in cmds.listAttr(root, userDefined=True) if a.startswith("cg_")]
    check(u"付ける: 設定は cg_<名前> のアトリビュート (キーを打てる。表示名は日本語)",
          all(cmds.attributeQuery("cg_" + n, node=root, exists=True) for n in st.NAMES)
          and all(cmds.getAttr(root + ".cg_" + n, keyable=True) for n in st.NAMES if n != "color")
          and cmds.attributeQuery("cg_guide", node=root, niceName=True) == u"ガイド"
          and cmds.attributeQuery("cg_guide", node=root, listEnum=True)[0].split(":") == cg.GUIDES, str(attrs))
    check(u"付ける: 既定の設定で作られる", mg.read(root) == st.defaults()
          or (near(mg.read(root)["color"], st.defaults()["color"])
              and dict(mg.read(root), color=0) == dict(st.defaults(), color=0)), str(mg.read(root)))
    check(u"付ける: ルートは動かせない (移動・回転・拡大縮小はロック)",
          all(cmds.getAttr("%s.%s%s" % (root, a, x), lock=True) for a in "trs" for x in "xyz"))
    cmds.select(cam)
    again, created2 = mg.attach()
    check(u"付ける: 同じカメラにもう 1 回押しても増えない (同じガイドを選ぶ)",
          again == root and not created2 and mg.all_guides() == [root])
    cmds.setAttr(root + ".visibility", False)
    cmds.select(cam)
    mg.attach()
    check(u"付ける: 隠してあったら表示する", mg.is_visible(root))
    shape = cmds.listRelatives(cam, shapes=True, fullPath=True)[0]
    cam2 = cmds.ls(cmds.camera(name="otherCam")[0], long=True)[0]
    root2, created3 = mg.attach(cmds.listRelatives(cam2, shapes=True, fullPath=True)[0],
                                dict(guide=cg.GUIDE_SPIRAL, line_width=3.0))
    check(u"付ける: カメラのシェイプを渡してもよい。設定を渡して作れる (別のカメラには別のガイド)",
          created3 and mg.short(root2) == "compGuide2" and mg.camera_of(root2) == cam2
          and mg.read(root2)["guide"] == cg.GUIDE_SPIRAL and mg.read(root2)["line_width"] == 3.0
          and mg.guides_of(shape) == [root], root2)
    cube = cmds.polyCube()[0]
    try:
        mg.attach(cube)
        failed = False
    except mg.GuideError:
        failed = True
    check(u"付ける: カメラでない物にはエラー", failed and len(mg.all_guides()) == 2)
    cmds.select(cube)
    check(u"付ける: カメラを選んでいなければ persp (画面なしの時。画面があればアクティブなビューのカメラ)",
          mg.choose_camera() == "|persp" and mg.view_camera() is None, mg.choose_camera())


@section
def c02_line_positions():
    """選んだガイドの線が、カメラの画面の lines.py の位置に来る (切り替え・縦横比込み)。"""
    cam = new_scene()
    root, _ = mg.attach(cam)
    bad, n = [], 0
    for res in ((1920, 1080), (1000, 1000), (1080, 1350)):
        set_resolution(*res)
        for guide in cg.GUIDES:
            for diag in cg.DIAGONALS:
                for corner in cg.CORNERS:
                    for squares in (False, True):
                        v = dict(guide=guide, diagonals=diag, spiral_corner=corner, spiral_squares=squares)
                        for k, val in v.items():
                            mg.write(root, k, val)
                        n += 1
                        if not same(visible_lines(root, cam), expected(v)):
                            bad.append((res, v))
    check(u"線: 4 つのガイド・対角線・渦の中心・区切り・縦横比で線の位置が合う", not bad and n == 288, str(bad[:2]))
    set_resolution(1920, 1080)
    cmds.setAttr(cmds.listRelatives(cam, shapes=True, fullPath=True)[0] + ".focalLength", 85.0)
    cmds.xform(cam, ws=True, t=(-4, 6, 3), ro=(-30, -70, 10))
    mg.write(root, "guide", cg.GUIDE_THIRDS)
    check(u"線: カメラを動かしても、レンズを変えても画面に重なったまま",
          same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_THIRDS))))


@section
def c03_live_settings():
    """距離・太さ・色はすぐ反映。ガイドにキーを打って切り替えられる。"""
    cam = new_scene()
    root, _ = mg.attach(cam)
    set_resolution(1920, 1080)
    mg.write(root, "distance", 5.0)
    mg.write(root, "line_width", 4.0)
    mg.write(root, "color", (1.0, 0.0, 0.0))
    shape = cmds.listRelatives(cmds.ls("compGuide1_thirds1", long=True)[0], shapes=True, fullPath=True)[0]
    frame_z = cmds.getAttr("compGuide1_frame.translateZ")
    check(u"設定: 距離・線の太さ・色はすぐ反映、手前に描く",
          same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_THIRDS)))
          and abs(frame_z + 5.0) < 1e-6
          and cmds.getAttr(shape + ".lineWidth") == 4.0 and cmds.getAttr(shape + ".alwaysDrawOnTop")
          and near(cmds.getAttr(shape + ".overrideColorRGB")[0], (1.0, 0.0, 0.0)), str(frame_z))
    mg.write(root, "line_width", 99.0)
    mg.write(root, "distance", -3.0)
    check(u"設定: 範囲の外の値は範囲に収める", mg.read(root)["line_width"] == 10.0
          and abs(mg.read(root)["distance"] - 0.001) < 1e-9)
    mg.write(root, "distance", 1.0)
    cmds.setKeyframe(root + ".cg_guide", time=1, value=0)
    cmds.setKeyframe(root + ".cg_guide", time=10, value=3)
    cmds.currentTime(10)
    check(u"設定: ガイドにキーを打って切り替えられる",
          same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_SPIRAL)))
          and mg.read(root)["guide"] == cg.GUIDE_SPIRAL, str(cmds.getAttr(root + ".cg_guide")))
    cmds.currentTime(1)
    check(u"設定: 1 フレームでは 3 分割", same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_THIRDS))))
    cmds.cutKey(root + ".cg_guide", clear=True)
    cmds.setAttr(root + ".cg_line_width", lock=True)
    try:
        mg.write(root, "line_width", 2.0)
        failed = False
    except mg.GuideError:
        failed = True
    check(u"設定: ロックしてある物は、わけを付けたエラーにする", failed)
    curves = cmds.listRelatives(root, allDescendents=True, type="nurbsCurve") or []
    meshes = cmds.listRelatives(root, allDescendents=True, type="mesh") or []
    check(u"線: カーブだけでできている (レンダリングに写らない)", len(curves) >= 20 and not meshes, str(len(curves)))


@section
def c04_target():
    """ウインドウが設定を見せる相手: 選択中のガイド → 選択中のカメラのガイド → 1 つだけならそれ。"""
    cam = new_scene()
    cmds.select(clear=True)
    check(u"相手: ガイドが無ければ None", mg.target() is None)
    root, _ = mg.attach(cam)
    cmds.select(clear=True)
    check(u"相手: 1 つだけなら、何も選んでいなくてもそれ", mg.target() == root)
    cam2 = cmds.ls(cmds.camera(name="otherCam")[0], long=True)[0]
    root2, _ = mg.attach(cam2)
    cmds.select(clear=True)
    check(u"相手: 2 つあって何も選んでいなければ None", mg.target() is None)
    cmds.select(cam)
    check(u"相手: カメラを選ぶと、そのカメラのガイド", mg.target() == root)
    cmds.select("compGuide2_thirds1")
    check(u"相手: ガイドの中の線を選んでも、そのガイド", mg.target() == root2 and mg.selected_guides() == [root2])
    cmds.select([cam, root2])
    check(u"相手: ガイドとカメラの両方を選んだら、ガイドが先", mg.target() == root2)


@section
def c05_window():
    """ウインドウ: 設定を変えるとすぐ相手に書く。相手を選び直すと、その設定を出す。隠す・削除。"""
    cam = new_scene()
    cmds.select(cam)
    win = composition_guide.show()
    check(u"ウインドウ: Maya の中では maya_guide を使って開く。相手はまだ無い",
          win.backend is mg and win.target is None and win.attach_button.isEnabled()
          and not win.delete_button.isEnabled() and not win.visible_button.isEnabled()
          and not win.delete_all_button.isEnabled() and u"なし" in win.target_label.text(),
          win.target_label.text())
    win.set_value("guide", cg.GUIDE_DYNAMIC)
    win.set_value("diagonals", cg.DIAGONAL_RISING)
    check(u"ウインドウ: 相手が無い時は、次に作るガイドの設定 (図と使い方は切り替わる)",
          not mg.all_guides() and win.diagram.values["guide"] == cg.GUIDE_DYNAMIC
          and cg.HELP[cg.GUIDE_DYNAMIC]["summary"][:10] in win.text.toPlainText())
    check(u"ウインドウ: そのガイドに関係ない設定は薄くする",
          win.controls["diagonals"].isEnabled() and not win.controls["spiral_corner"].isEnabled()
          and not win.controls["spiral_squares"].isEnabled() and win.controls["color"].isEnabled())
    root = win.attach()
    check(u"ウインドウ:「カメラに付ける」で、今の設定のガイドができて、それが相手になる",
          root and mg.read(root)["guide"] == cg.GUIDE_DYNAMIC and mg.read(root)["diagonals"] == cg.DIAGONAL_RISING
          and win.target == root and u"compGuide1" in win.target_label.text() and mg.short(cam) in win.target_label.text()
          and win.delete_button.isEnabled() and u"付けました" in win.log_label.text(), win.log_label.text())
    # 画面の部品を動かす (使う人の操作と同じ)
    win.controls["guide"].setCurrentIndex(cg.GUIDES.index(cg.GUIDE_SPIRAL))
    win.controls["spiral_corner"].setCurrentIndex(3)
    win.controls["spiral_squares"].setChecked(False)
    win.controls["line_width"].setValue(5.0)
    win.controls["distance"].setValue(2.5)
    win.controls["color"].set_color((0.0, 1.0, 0.5), emit=True)
    got = mg.read(root)
    check(u"ウインドウ: 設定を変えると、すぐ相手のガイドに書かれる",
          got["guide"] == cg.GUIDE_SPIRAL and got["spiral_corner"] == cg.CORNERS[3] and got["spiral_squares"] is False
          and got["line_width"] == 5.0 and got["distance"] == 2.5 and near(got["color"], (0.0, 1.0, 0.5)),
          str(got))
    check(u"ウインドウ: 線も変わる (黄金螺旋・左上・区切りなし)",
          same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_SPIRAL, spiral_corner=cg.CORNERS[3],
                                                       spiral_squares=False))))
    # ほかのカメラのガイドを選ぶと、その設定に変わる
    cam2 = cmds.ls(cmds.camera(name="otherCam")[0], long=True)[0]
    root2, _ = mg.attach(cam2, dict(guide=cg.GUIDE_PHI, line_width=1.5))
    win.refresh()
    check(u"ウインドウ: 選んだガイドの設定を出す (ほかのガイドは変えない)",
          win.target == root2 and win.controls["guide"].currentText() == cg.GUIDE_PHI
          and win.controls["line_width"].value() == 1.5 and mg.read(root)["guide"] == cg.GUIDE_SPIRAL
          and mg.read(root)["line_width"] == 5.0, str(win.values))
    # チャンネルボックスで変えた値も、読み直すと出る
    cmds.setAttr(root2 + ".cg_guide", 2)
    win.refresh()
    check(u"ウインドウ: アトリビュートで変えた値も、読み直すと出る",
          win.controls["guide"].currentText() == cg.GUIDE_DYNAMIC and win.diagram.values["guide"] == cg.GUIDE_DYNAMIC)
    cmds.select(cam)
    again = win.attach()
    check(u"ウインドウ: もう付いているカメラで押しても増えない",
          again == root and len(mg.all_guides()) == 2 and u"もう付いています" in win.log_label.text()
          and win.target == root, win.log_label.text())
    win.toggle_visible()
    hidden = not mg.is_visible(root) and win.visible_button.text() == u"表示する"
    win.toggle_visible()
    check(u"ウインドウ:「隠す」で隠れ、「表示する」で戻る",
          hidden and mg.is_visible(root) and win.visible_button.text() == u"隠す")
    win.delete_target()
    check(u"ウインドウ:「削除」で相手だけ消える (計算のノード・エクスプレッションも)",
          mg.all_guides() == [root2] and not cmds.ls("compGuide1*") and cmds.objExists(cam)
          and win.target == root2, str(cmds.ls("compGuide1*")))
    cmds.undo()
    win.refresh()
    check(u"ウインドウ: 削除はアンドゥで戻る (線の位置も元のまま)",
          len(mg.all_guides()) == 2 and cmds.objExists("compGuide1_switch")
          and same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_SPIRAL, spiral_corner=cg.CORNERS[3],
                                                           spiral_squares=False))))
    win.delete_all()
    check(u"ウインドウ:「すべて削除」で全部消える (カメラは残る)",
          not mg.all_guides() and not leftovers() and cmds.objExists(cam) and cmds.objExists(cam2)
          and win.target is None and not win.delete_all_button.isEnabled(), str(leftovers()))
    win.close()
    # 知らせ (選択・シーンが変わった時): 開く時に頼み、閉じる時に止める
    # (画面なしの Maya では scriptJob が作れないので、頼む所だけ差し替えて確かめる)
    calls = []
    orig = mg.watch, mg.unwatch
    mg.watch = lambda cb: calls.append(("watch", cb)) or [101, 102]
    mg.unwatch = lambda jobs: calls.append(("unwatch", list(jobs)))
    try:
        win2 = composition_guide.show()
        cmds.select(cam)
        root, _ = mg.attach()
        before = win2.target
        calls[0][1]()   # 知らせが来た
        after = win2.target
        win2.close()
    finally:
        mg.watch, mg.unwatch = orig
    check(u"ウインドウ: 選択・シーンが変わった知らせで読み直す。閉じると知らせを止める",
          [c[0] for c in calls] == ["watch", "unwatch"] and calls[1][1] == [101, 102]
          and before is None and after == root, str((before, after)))
    check(u"ウインドウ: 画面なしの Maya では知らせを頼めないが、そのまま動く", mg.watch(lambda: None) == [])
    win2 = composition_guide.show()
    win3 = composition_guide.show()
    names = [w for w in _QtWidgets.QApplication.topLevelWidgets()
             if w.objectName() == win_mod.WINDOW_OBJECT_NAME and w.isVisible()]
    check(u"ウインドウ: 開き直しても 1 つだけ", win3 is not win2 and names == [win3], str(len(names)))
    win3.close()


@section
def c06_undo_and_scene():
    """作成は 1 回のアンドゥで全部戻る。保存して開き直しても動く。"""
    import tempfile
    cam = new_scene()
    cmds.select(cam)
    cmds.undoInfo(openChunk=True)
    cmds.undoInfo(closeChunk=True)
    root, _ = mg.attach()
    cmds.undo()
    check(u"アンドゥ: 作成が 1 回で全部戻る", not leftovers() and cmds.objExists(cam), str(leftovers()))
    cmds.redo()
    check(u"アンドゥ: リドゥで戻る", mg.all_guides() == [root] and cmds.objExists("compGuide1_switch"))
    mg.write(root, "guide", cg.GUIDE_PHI)
    path = os.path.join(tempfile.mkdtemp(prefix="cg_maya_"), "guide.ma").replace("\\", "/")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii")
    cmds.file(new=True, force=True)
    cmds.file(path, open=True, force=True)
    root = mg.all_guides()[0]
    cam = mg.camera_of(root)
    set_resolution(1000, 1000)
    mg.write(root, "guide", cg.GUIDE_DYNAMIC)
    check(u"保存: 開き直しても、カメラとつながっていて線が合う",
          cam and mg.short(cam).startswith("shotCam") and same(visible_lines(root, cam), expected(dict(guide=cg.GUIDE_DYNAMIC))))
    cmds.delete(cam)
    check(u"カメラを消した後も、ガイドは消せる", mg.camera_of(root) is None and mg.delete([root]) == 1 and not leftovers(),
          str(leftovers()))


@section
def c07_independent():
    """ほかのツールを読み込まずに動く。"""
    loaded = sorted(m for m in sys.modules if m.split(".")[0] == "dummy_effect_maker")
    check(u"独立: Dummy Effect Maker を読み込んでいない", not loaded, str(loaded[:3]))
    win = win_mod.GuideWindow(None)
    win.set_value("guide", cg.GUIDE_SPIRAL)
    check(u"独立: Maya の外 (シーンなし) でも、図と使い方は見られる。シーンを触るボタンは押せない",
          not win.attach_button.isEnabled() and not win.delete_button.isEnabled()
          and win.diagram.values["guide"] == cg.GUIDE_SPIRAL and cg.GUIDE_SPIRAL in win.text.toPlainText()
          and win.attach() is None)
    win.close()


def make_image(path, width, height, color=(200, 60, 40)):
    """テスト用の絵を作る (一時フォルダに)。"""
    from composition_guide.ui.qt import QtGui
    image = QtGui.QImage(width, height, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(*color))
    assert image.save(path), path
    return path.replace("\\", "/")


def media(prefix="cg_maya_bg_"):
    """テスト用の絵 (16:9 と縦長)・連番の絵 (plate.0003〜0007)・動画 (tests/data/clip.mp4 のコピー) を一時フォルダに作る。"""
    import shutil
    import tempfile
    folder = tempfile.mkdtemp(prefix=prefix)
    out = dict(folder=folder,
               still=make_image(os.path.join(folder, "still.png"), 64, 36),
               tall=make_image(os.path.join(folder, "tall.png"), 30, 60, (40, 160, 90)),
               text=os.path.join(folder, "notes.txt").replace("\\", "/"),
               movie=os.path.join(folder, "ref.mp4").replace("\\", "/"))
    for n in range(3, 8):
        make_image(os.path.join(folder, "plate.%04d.png" % n), 64, 36, (n * 30, 80, 80))
    out["plate"] = os.path.join(folder, "plate.0005.png").replace("\\", "/")
    with open(out["text"], "w") as f:
        f.write("x")
    shutil.copyfile(os.path.join(REPO, "tests", "data", "clip.mp4"), out["movie"])
    return out


def bg_leftovers():
    """背景が作ったノードの残り (イメージプレーン・エクスプレッション)。"""
    return cmds.ls("compBackground*") or []


def plane_size(bg, cam):
    """イメージプレーンの大きさ (画面の横幅 = 1)。"""
    shape = mb.shape_of(bg)
    hfa = cmds.getAttr(cam + ".horizontalFilmAperture")
    return cmds.getAttr(shape + ".sizeX") / hfa, cmds.getAttr(shape + ".sizeY") / hfa


def fails_with_guide_error(fn):
    try:
        fn()
    except mg.GuideError:
        return True
    return False


@section
def c08_background():
    """背景: カメラのイメージプレーンに絵を貼る。合わせ方・不透明度・手前/奥はすぐ反映。入れ替え・削除。"""
    m = media()
    cam = new_scene()
    set_resolution(960, 540)
    check(u"背景: ウインドウが使う入口 (maya_guide.background) は maya_background", mg.background is mb)
    cmds.select(clear=True)
    bg, created = mb.attach(m["still"], cam, dict(opacity=40, fit=bgs.FIT_COVER))
    shape = mb.shape_of(bg)
    check(u"背景: カメラの下にイメージプレーン compBackground1 ができ、カメラとつながる",
          created and mg.short(bg) == "compBackground1" and cmds.objectType(shape) == "imagePlane"
          and mb.camera_of(bg) == cam and mb.background_of(cam) == bg and mb.all_backgrounds() == [bg]
          and bg.startswith(cam), bg)
    check(u"背景: そのカメラから見た時だけ出る・選んだ絵が入る・作った後は背景を選んでいる",
          cmds.getAttr(shape + ".displayOnlyIfCurrent") == 1
          and cmds.getAttr(shape + ".imageName") == m["still"] and mb.selected_backgrounds() == [bg])
    got, info = mb.read(bg), mb.info(bg)
    check(u"背景: 設定はアトリビュート cgb_<名前> (キーを打てる)。作る時の設定が入る",
          got == bgs.clean(dict(opacity=40, fit=bgs.FIT_COVER))
          and all(cmds.getAttr(mb.plug(bg, n), keyable=True) for n in bgs.NAMES), str(got))
    check(u"背景: 中身 (1 枚の絵・縦横比 16:9)",
          info["file"] == m["still"] and info["source"] == m["still"] and info["kind"] == bgs.KIND_IMAGE
          and not info["sequence"] and info["count"] == 1 and abs(info["aspect"] - 64 / 36.0) < 1e-6, str(info))
    check(u"背景: 不透明度 40 → イメージプレーンのアルファ 0.4", abs(cmds.getAttr(shape + ".alphaGain") - 0.4) < 1e-6)
    # 合わせ方: 画面 (解像度の縦横比) と絵の縦横比の組み合わせ。background.fit_size と同じ
    bad = []
    for image, ia in ((m["still"], 64 / 36.0), (m["tall"], 0.5)):
        mb.attach(image, cam)
        for w, h in ((960, 540), (1000, 1000), (540, 960), (2390, 1000)):
            set_resolution(w, h)
            for fit in bgs.FITS:
                mb.write(bg, "fit", fit)
                exp = bgs.fit_size(1.0, float(h) / w, ia, fit)
                if not near(plane_size(bg, cam), exp, 1e-4):
                    bad.append((os.path.basename(image), w, h, fit, plane_size(bg, cam), exp))
    check(u"背景: 合わせ方 (全体を入れる・画面を埋める・引き伸ばす) で大きさが決まる。解像度を変えてもすぐ合う",
          not bad, str(bad[:2]))
    set_resolution(960, 540)
    mb.write(bg, "fit", bgs.FIT_CONTAIN)
    check(u"背景: 縦長の絵を「全体を入れる」→ 高さが画面いっぱい、左右に余白",
          near(plane_size(bg, cam), (0.5 * 540 / 960.0, 540 / 960.0), 1e-4), str(plane_size(bg, cam)))
    cmds.setAttr(cam + ".horizontalFilmAperture", 0.98)
    check(u"背景: カメラのフィルムの幅を変えても、画面に合ったまま",
          near(plane_size(bg, cam), (0.5 * 540 / 960.0, 540 / 960.0), 1e-4)
          and abs(cmds.getAttr(shape + ".sizeY") - 0.98 * 540 / 960.0) < 1e-5)
    near_clip, far_clip = cmds.getAttr(cam + ".nearClipPlane"), cmds.getAttr(cam + ".farClipPlane")
    back = cmds.getAttr(shape + ".depth")
    mb.write(bg, "front", True)
    front = cmds.getAttr(shape + ".depth")
    cmds.setAttr(cam + ".nearClipPlane", 2.0)
    front2 = cmds.getAttr(shape + ".depth")
    check(u"背景: 奥はファークリップの手前、「手前に重ねる」はニアクリップのすぐ先 (クリップを変えても追う)",
          abs(back - far_clip * 0.99) < 1e-6 and near_clip < front < near_clip * 1.2 and 2.0 < front2 < 2.4,
          str((back, front, front2)))
    mb.write(bg, "front", False)
    # キーを打てる
    cmds.setKeyframe(mb.plug(bg, "opacity"), time=1, value=0)
    cmds.setKeyframe(mb.plug(bg, "opacity"), time=11, value=100)
    cmds.currentTime(6)
    half = cmds.getAttr(shape + ".alphaGain")
    cmds.currentTime(11)
    check(u"背景: 不透明度にキーを打つと、フレームに合わせて変わる",
          0.3 < half < 0.7 and abs(cmds.getAttr(shape + ".alphaGain") - 1.0) < 1e-6, str(half))
    cmds.cutKey(mb.plug(bg, "opacity"))
    mb.write(bg, "opacity", 40)
    # 入れ替え: 同じカメラにもう一度貼ると、絵だけ変わる
    again, created = mb.attach(m["still"], cam, dict(opacity=99))
    check(u"背景: もう貼ってあるカメラに貼ると、絵だけ入れ替わる (設定はそのまま。ノードは増えない)",
          again == bg and not created and mb.read(bg)["opacity"] == 40.0 and mb.all_backgrounds() == [bg]
          and len(cmds.ls("compBackground*", type="expression")) == 1 and abs(mb.info(bg)["aspect"] - 64 / 36.0) < 1e-6,
          str(cmds.ls("compBackground*")))
    # 使えないファイル・カメラ
    check(u"背景: 無いファイル・絵でないファイル・カメラでない物は、エラー (何も作らない)",
          fails_with_guide_error(lambda: mb.attach(m["folder"] + "/none.png", cam))
          and fails_with_guide_error(lambda: mb.attach(m["text"], cam))
          and fails_with_guide_error(lambda: mb.attach_file(m["text"], cam))
          and fails_with_guide_error(lambda: mb.attach(m["still"], cmds.polyCube()[0]))
          and fails_with_guide_error(lambda: mb.attach(m["still"], cam, sequence=True))
          and mb.all_backgrounds() == [bg])
    # 隠す・表示する
    mb.set_visible([bg], False)
    hidden = not mb.is_visible(bg)
    mb.attach(m["tall"], cam)
    check(u"背景: 隠せる。隠した背景に貼り直すと、また表示する", hidden and mb.is_visible(bg))
    # 構図ガイドと一緒に使える (たがいに消さない)
    root, _ = mg.attach(cam)
    mg.delete([root])
    with_guide = mb.all_backgrounds() == [bg] and not leftovers()
    root, _ = mg.attach(cam)
    n = mb.delete([bg])
    check(u"背景: 構図ガイドと同じカメラで使える。片方を消しても、もう片方は残る",
          with_guide and n == 1 and not bg_leftovers() and mg.all_guides() == [root] and cmds.objExists(cam),
          str(bg_leftovers()))
    cmds.undo()
    check(u"背景: 外すのは 1 回のアンドゥで戻る (エクスプレッションも)",
          mb.all_backgrounds() == [bg] and cmds.objExists("compBackground1_fit")
          and near(plane_size(bg, cam), bgs.fit_size(1.0, 540 / 960.0, 0.5, bgs.FIT_CONTAIN), 1e-4))
    mg.delete(mg.all_guides())
    mb.delete(mb.all_backgrounds())
    cmds.flushUndo()
    cmds.select(cam)
    bg, _ = mb.attach_file(m["still"])
    cmds.undo()
    check(u"背景: 貼るのも 1 回のアンドゥで全部戻る。カメラを指定しなければ、選択中のカメラに貼る",
          not bg_leftovers() and cmds.objExists(cam), str(bg_leftovers()))
    cmds.redo()
    check(u"背景: リドゥで戻る", mb.background_of(cam) is not None and cmds.objExists("compBackground1_fit"))


@section
def c09_background_sequence_and_target():
    """背景: 連番の絵はフレームに合わせて進む。相手の決め方。保存して開き直しても動く。"""
    import tempfile
    m = media()
    cam = new_scene()
    set_resolution(960, 540)
    bg, _ = mb.attach(m["plate"], cam, sequence=True)
    shape = mb.shape_of(bg)
    info = mb.info(bg)
    check(u"連番: 番号の付いた絵を連番として貼る (最初の番号 3・5 枚。1 枚目を指す)",
          info["sequence"] and info["first"] == 3 and info["count"] == 5
          and info["file"].endswith("plate.0003.png") and cmds.getAttr(shape + ".useFrameExtension") == 1, str(info))

    def numbers(frames):
        out = []
        for f in frames:
            cmds.currentTime(f)
            out.append(cmds.getAttr(shape + ".frameExtension"))
        return out
    frames = (-4, 1, 2, 3, 5, 6, 40)
    got = numbers(frames)
    check(u"連番: フレーム 1 に最初の絵、1 フレームに 1 枚進む。前は最初の絵、後は最後の絵のまま",
          got == [3, 3, 4, 5, 7, 7, 7] and got == [bgs.sequence_frame(f, 1, 3, 5) for f in frames], str(got))
    mb.write(bg, "start_frame", 10)
    got = numbers((1, 10, 12, 30))
    check(u"連番:「開始フレーム」で出し始めをずらせる",
          got == [3, 3, 5, 7] and got == [bgs.sequence_frame(f, 10, 3, 5) for f in (1, 10, 12, 30)]
          and mb.read(bg)["start_frame"] == 10.0, str(got))
    drivers = cmds.listConnections(shape + ".frameExtension", source=True, destination=False) or []
    check(u"連番: 絵の番号を決めるのは、このツールのエクスプレッションだけ",
          [cmds.nodeType(d) for d in drivers] == ["expression"] and len(cmds.ls(type="expression")) == 1,
          str(drivers))
    # 1 枚の絵に入れ替えると、番号は進まない
    mb.attach(m["plate"], cam)
    check(u"連番: 同じ絵を 1 枚の絵として貼り直すと、その 1 枚だけ (フレームで変わらない)",
          not mb.info(bg)["sequence"] and mb.info(bg)["file"].endswith("plate.0005.png")
          and cmds.getAttr(shape + ".useFrameExtension") == 0
          and not cmds.listConnections(shape + ".frameExtension", source=True, destination=False))
    mb.attach(m["plate"], cam, sequence=True)
    # 相手の決め方
    cam2 = cmds.ls(cmds.camera(name="otherCam")[0], long=True)[0]
    bg2, _ = mb.attach(m["still"], cam2)
    root, _ = mg.attach(cam)
    cmds.select(clear=True)
    none = mb.target()
    cmds.select(cam2)
    by_cam = mb.target(), mb.target_camera()
    cmds.select(root)
    by_guide = mb.target(), mb.target_camera()
    cmds.select(bg2)
    by_bg = mb.target(), mb.target_camera()
    cmds.select(mb.shape_of(bg))
    by_shape = mb.target()
    cmds.select(clear=True)
    check(u"相手: 選択中の背景 → 選択中のカメラ・構図ガイドのカメラの背景。2 つあって何も選んでいなければ無し",
          none is None and by_cam == (bg2, cam2) and by_guide == (bg, cam) and by_bg == (bg2, cam2) and by_shape == bg,
          str((none, by_cam, by_guide, by_bg, by_shape)))
    check(u"相手: 何も選んでいない時に貼る先は persp (画面なしの Maya)", mb.target_camera() == "|persp")
    mb.delete([bg2])
    check(u"相手: シーンに 1 つだけなら、それが相手", mb.target() == bg)
    mg.delete([root])
    # 保存して開き直す
    path = os.path.join(tempfile.mkdtemp(prefix="cg_maya_"), "background.ma").replace("\\", "/")
    cmds.file(rename=path)
    cmds.file(save=True, type="mayaAscii")
    cmds.file(new=True, force=True)
    cmds.file(path, open=True, force=True)
    bg = mb.all_backgrounds()[0]
    cam, shape = mb.camera_of(bg), mb.shape_of(bg)
    set_resolution(1000, 1000)
    mb.write(bg, "fit", bgs.FIT_COVER)
    mb.write(bg, "start_frame", 1)
    cmds.currentTime(4)
    check(u"保存: 開き直しても、カメラとつながっていて、大きさと番号が合う",
          cam and mg.short(cam).startswith("shotCam") and mb.info(bg)["sequence"]
          and near(plane_size(bg, cam), bgs.fit_size(1.0, 1.0, 64 / 36.0, bgs.FIT_COVER), 1e-4)
          and cmds.getAttr(shape + ".frameExtension") == 6, str((plane_size(bg, cam), cmds.getAttr(shape + ".frameExtension"))))
    cmds.delete(cam)
    check(u"カメラを消すと、背景も一緒に消える", not mb.all_backgrounds() and not cmds.ls(type="imagePlane"),
          str(bg_leftovers()))


@section
def c10_background_window():
    """ウインドウの「背景」タブ: 選んだ絵を貼る・設定はすぐ書く・隠す・外す。"""
    m = media()
    cam = new_scene()
    set_resolution(960, 540)
    cmds.select(cam)
    win = composition_guide.show()
    win.show_progress = False
    check(u"背景タブ: タブは「ガイド」「背景」。Maya の中では maya_background を使う。相手はまだ無い",
          [win.tabs.tabText(i) for i in range(win.tabs.count())] == [u"ガイド", u"背景"]
          and win.bg_backend is mb and win.bg_target is None and win.bg_choose_button.isEnabled()
          and not win.bg_visible_button.isEnabled() and not win.bg_remove_button.isEnabled()
          and not win.bg_remove_all_button.isEnabled() and u"なし" in win.bg_target_label.text()
          and mg.short(cam) in win.bg_target_label.text(), win.bg_target_label.text())
    win.tabs.setCurrentIndex(win_mod.TAB_BACKGROUND)
    in_bg = u"背景" in win.text.toPlainText() and u"連番" in win.text.toPlainText()
    win.tabs.setCurrentIndex(win_mod.TAB_GUIDE)
    check(u"背景タブ: タブを切り替えると、右下の使い方も切り替わる",
          in_bg and cg.HELP[cg.GUIDE_THIRDS]["summary"][:10] in win.text.toPlainText())
    win.set_bg_value("opacity", 50)
    win.set_bg_value("fit", bgs.FIT_COVER)
    check(u"背景タブ: 相手が無い時は、次に貼る背景の設定 (シーンは変えない)。図にも背景は出ない",
          not mb.all_backgrounds() and win.diagram.background is None and win.bg_controls["start_frame"].isEnabled())
    bg = win.set_background_file(m["still"])
    check(u"背景タブ: 絵を選ぶと、今の設定で貼られて、それが相手になる",
          bg and mb.background_of(cam) == bg and mb.read(bg)["opacity"] == 50.0 and mb.read(bg)["fit"] == bgs.FIT_COVER
          and win.bg_target == bg and u"compBackground1" in win.bg_target_label.text()
          and u"still.png" in win.bg_target_label.text() and u"貼りました" in win.log_label.text()
          and win.bg_remove_button.isEnabled() and win.bg_remove_all_button.isEnabled(), win.log_label.text())
    d = win.diagram.background
    check(u"背景タブ: 図に、背景の絵が今の合わせ方・不透明度で出る。1 枚の絵では「開始フレーム」は薄い",
          d and d["image"] is not None and not d["image"].isNull() and d["fit"] == bgs.FIT_COVER
          and d["opacity"] == 50.0 and abs(d["aspect"] - 64 / 36.0) < 1e-6
          and not win.bg_controls["start_frame"].isEnabled())
    # 画面の部品を動かす (使う人の操作と同じ)
    win.bg_controls["fit"].setCurrentIndex(bgs.FITS.index(bgs.FIT_STRETCH))
    win.bg_controls["opacity"].setValue(25.0)
    win.bg_controls["front"].setChecked(True)
    shape = mb.shape_of(bg)
    got = mb.read(bg)
    check(u"背景タブ: 設定を変えると、すぐ相手の背景に書かれる (図も変わる)",
          got["fit"] == bgs.FIT_STRETCH and got["opacity"] == 25.0 and got["front"] is True
          and abs(cmds.getAttr(shape + ".alphaGain") - 0.25) < 1e-6 and near(plane_size(bg, cam), (1.0, 540 / 960.0), 1e-4)
          and win.diagram.background["fit"] == bgs.FIT_STRETCH and win.diagram.background["opacity"] == 25.0, str(got))
    again = win.set_background_file(m["tall"])
    check(u"背景タブ: もう貼ってあるカメラで選び直すと、絵が入れ替わる (設定はそのまま)",
          again == bg and mb.all_backgrounds() == [bg] and mb.read(bg)["opacity"] == 25.0
          and u"入れ替えました" in win.log_label.text() and u"tall.png" in win.bg_target_label.text()
          and abs(win.diagram.background["aspect"] - 0.5) < 1e-6, win.log_label.text())
    # 番号の付いた絵: 連番として読むかを聞く
    asked = []
    win._ask_sequence = lambda path, seq: asked.append((os.path.basename(path), seq["count"])) or True
    win.set_background_file(m["plate"])
    as_sequence = mb.info(bg)["sequence"], win.bg_controls["start_frame"].isEnabled(), win.bg_target_label.text()
    win._ask_sequence = lambda path, seq: False
    win.set_background_file(m["plate"])
    check(u"背景タブ: 番号の付いた絵を選ぶと、連番として読むかを聞く (はい = 連番・「開始フレーム」が使える / いいえ = 1 枚)",
          asked == [("plate.0005.png", 5)] and as_sequence[0] and as_sequence[1] and u"連番 5 枚" in as_sequence[2]
          and not mb.info(bg)["sequence"] and not win.bg_controls["start_frame"].isEnabled(), str(as_sequence))
    win.set_background_file(m["plate"], sequence=True)
    win.bg_controls["start_frame"].setValue(7)
    cmds.currentTime(8)
    check(u"背景タブ:「開始フレーム」を変えると、連番の出し始めが変わる",
          mb.read(bg)["start_frame"] == 7.0 and cmds.getAttr(shape + ".frameExtension") == 4)
    bad = win.set_background_file(m["text"])
    check(u"背景タブ: 貼れないファイルは、エラーを下の行に出す (背景はそのまま)",
          bad is None and u"✖" in win.log_label.text() and mb.all_backgrounds() == [bg], win.log_label.text())
    # チャンネルボックスで変えた値も、読み直すと出る
    cmds.setAttr(bg + ".cgb_opacity", 80)
    win.refresh()
    check(u"背景タブ: アトリビュートで変えた値も、読み直すと出る", win.bg_controls["opacity"].value() == 80.0)
    win.toggle_bg_visible()
    hidden = not mb.is_visible(bg) and win.bg_visible_button.text() == u"表示する"
    win.toggle_bg_visible()
    check(u"背景タブ:「隠す」で隠れ、「表示する」で戻る",
          hidden and mb.is_visible(bg) and win.bg_visible_button.text() == u"隠す")
    # ガイドのタブの相手とは別に決まる
    cmds.select(bg)
    root = win.attach()
    check(u"背景タブ: 背景を選んだまま構図ガイドを付けると、その背景のカメラに付く。背景はそのまま相手",
          root and mg.camera_of(root) == cam and win.target == root and win.bg_target == bg,
          str(root and mg.camera_of(root)))
    win.remove_background()
    check(u"背景タブ:「外す」で背景だけ消える (構図ガイド・カメラ・絵のファイルは残る)",
          not bg_leftovers() and mg.all_guides() == [root] and cmds.objExists(cam) and os.path.isfile(m["tall"])
          and win.bg_target is None and u"外しました" in win.log_label.text(), str(bg_leftovers()))
    cam2 = cmds.ls(cmds.camera(name="otherCam")[0], long=True)[0]
    mb.attach(m["still"], cam)
    mb.attach(m["tall"], cam2)
    win.refresh()
    win.remove_all_backgrounds()
    check(u"背景タブ:「すべて外す」で全部消える",
          not bg_leftovers() and not win.bg_remove_all_button.isEnabled() and u"2 個" in win.log_label.text(),
          win.log_label.text())
    win.close()
    outside = win_mod.GuideWindow(None)
    check(u"背景タブ: Maya の外では、背景のボタンは押せない",
          outside.bg_backend is None and not outside.bg_choose_button.isEnabled()
          and not outside.bg_remove_button.isEnabled() and outside.set_background_file(m["still"]) is None)
    outside.close()


@section
def c11_background_movie():
    """動画 (mp4): Maya の中の Qt で連番の絵にして貼る。"""
    import glob
    import shutil
    from composition_guide.ui.qt import QtGui
    m = media()
    cam = new_scene()
    check(u"動画: この Maya (PySide6) では変換できる", movie.available())
    calls = []
    made = movie.convert(m["movie"], progress=lambda done, total: calls.append((done, total)) or True)
    folder = bgs.frames_folder(m["movie"])
    files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(folder, "frame.*.jpg")))
    check(u"動画: 動画と同じ所の <名前>_frames に、フレームの数だけ絵ができる (10 枚・24 fps・320 × 180)",
          made["count"] == 10 and abs(made["fps"] - 24.0) < 1e-3 and (made["width"], made["height"]) == (320, 180)
          and os.path.normpath(made["folder"]) == os.path.normpath(os.path.join(m["folder"], "ref_frames"))
          and os.path.normpath(folder) == os.path.normpath(made["folder"])
          and files == ["frame.%05d.jpg" % n for n in range(1, 11)] and not made["cached"]
          and os.path.normpath(made["first"]) == os.path.normpath(os.path.join(folder, "frame.00001.jpg")),
          str((made, files)))
    first = QtGui.QImage(os.path.join(folder, "frame.00001.jpg")).pixelColor(10, 10)
    last = QtGui.QImage(os.path.join(folder, "frame.00010.jpg")).pixelColor(10, 10)
    check(u"動画: 絵の中身が動画のフレームと合う (最初は赤、最後は青)",
          first.red() > 150 and first.blue() < 80 and last.blue() > 150 and last.red() < 80,
          str((first.getRgb(), last.getRgb())))
    check(u"動画: 進み具合の知らせが来る (全部で 10 枚)", calls and calls[-1] == (10, 10) and calls[0][0] == 1,
          str(calls[:3]))
    stamp = os.path.getmtime(os.path.join(folder, "frame.00001.jpg"))
    again = movie.convert(m["movie"], progress=lambda done, total: calls.append("again") or True)
    check(u"動画: 同じ動画をもう一度変換する時は、前の結果を使う (作り直さない)",
          again["cached"] and again["count"] == 10 and "again" not in calls
          and os.path.getmtime(os.path.join(folder, "frame.00001.jpg")) == stamp)
    # 貼る
    bg, created = mb.attach_file(m["movie"], cam, dict(opacity=70))
    shape, info = mb.shape_of(bg), mb.info(bg)
    cmds.currentTime(4)
    n4 = cmds.getAttr(shape + ".frameExtension")
    cmds.currentTime(99)
    check(u"動画: 貼ると、連番の絵として入る (元は動画。10 枚。フレームに合わせて進み、終わったら最後の絵)",
          created and info["kind"] == bgs.KIND_MOVIE and info["sequence"] and info["count"] == 10
          and info["first"] == 1 and info["source"] == m["movie"] and info["file"].endswith("ref_frames/frame.00001.jpg")
          and abs(info["aspect"] - 320 / 180.0) < 1e-6 and n4 == 4 and cmds.getAttr(shape + ".frameExtension") == 10
          and mb.read(bg)["opacity"] == 70.0, str(info))
    # ウインドウから
    mb.delete([bg])
    cmds.select(cam)
    win = composition_guide.show()
    win.show_progress = False
    bg = win.set_background_file(m["movie"])
    check(u"動画: ウインドウから選んでも貼れる (ファイルの説明は「動画 → 連番 10 枚」。「開始フレーム」が使える)",
          bg and u"動画 → 連番 10 枚" in win.log_label.text() and u"ref.mp4" in win.bg_target_label.text()
          and win.bg_controls["start_frame"].isEnabled() and win.diagram.background["image"] is not None,
          win.log_label.text())
    silent = win._movie_progress(m["movie"])
    win.show_progress = True
    dialog, progress = win._movie_progress(m["movie"])
    going = progress(3, 10)
    dialog.cancel()
    stopped = progress(4, 10)
    dialog.close()
    check(u"動画: 変換中のダイアログの「やめる」で、変換を止める",
          silent == (None, None) and going is True and stopped is False and dialog.maximum() == 10)
    win.show_progress = False
    win.close()
    mb.delete(mb.all_backgrounds())
    # 途中でやめる
    other = os.path.join(m["folder"], "cancel.mp4")
    shutil.copyfile(m["movie"], other)
    cancelled = False
    try:
        movie.convert(other, progress=lambda done, total: done < 3)
    except movie.Cancelled:
        cancelled = True
    left = glob.glob(os.path.join(bgs.frames_folder(other), "frame.*.jpg"))
    check(u"動画: 途中でやめると、作りかけの絵は残さない", cancelled and not left and movie.cached(other) is None,
          str(left))
    # 動画が変わったら、作り直す
    os.utime(m["movie"], (stamp + 100, stamp + 100))
    check(u"動画: 動画のファイルが変わっていたら、前の結果は使わない", movie.cached(m["movie"]) is None)
    # 読めない動画
    broken = os.path.join(m["folder"], "broken.mp4")
    with open(broken, "wb") as f:
        f.write(b"this is not a movie" * 50)
    failed = False
    try:
        movie.convert(broken, timeout=5.0)
    except movie.MovieError as e:
        failed = not isinstance(e, movie.Cancelled)
    check(u"動画: 読めない動画はエラー (背景は作らない)",
          failed and fails_with_guide_error(lambda: mb.attach_file(broken, cam)) and not bg_leftovers()
          and fails_with_guide_error(lambda: mb.attach(m["movie"], cam)), str(bg_leftovers()))
    # 取りこぼした番号は、前の絵で埋める
    gap = os.path.join(m["folder"], "gap")
    os.makedirs(gap)
    for n in (2, 3, 6):
        shutil.copyfile(os.path.join(folder, "frame.%05d.jpg" % n), os.path.join(gap, movie.FRAME_NAME % n))
    filled = movie._fill_gaps(gap, {2, 3, 6}, 6)
    same_bytes = lambda a, b: open(os.path.join(gap, movie.FRAME_NAME % a), "rb").read() == \
        open(os.path.join(gap, movie.FRAME_NAME % b), "rb").read()  # noqa: E731
    check(u"動画: 取りこぼしたフレームは、前の絵 (最初の方は次の絵) のコピーで埋める",
          filled == 3 and sorted(os.listdir(gap)) == [movie.FRAME_NAME % n for n in range(1, 7)]
          and same_bytes(1, 2) and same_bytes(4, 3) and same_bytes(5, 3) and not same_bytes(6, 3))


SECTIONS = (c01_attach, c02_line_positions, c03_live_settings, c04_target, c05_window, c06_undo_and_scene,
            c07_independent, c08_background, c09_background_sequence_and_target, c10_background_window,
            c11_background_movie)
ONLY = [a for a in sys.argv[1:] if not a.startswith("-")]   # 節の名前の始まり (例: c08 c11) を付けると、その節だけ
for fn in SECTIONS:
    if not ONLY or any(fn.__name__.startswith(o) for o in ONLY):
        fn()

fails = [r for r in RESULTS if not r[1]]
print("\nSUMMARY: %d passed, %d failed" % (len(RESULTS) - len(fails), len(fails)))
for name, _, detail in fails:
    print("  FAIL:", name, detail)
cmds.file(new=True, force=True)
shutil.rmtree(TMP, ignore_errors=True)
maya.standalone.uninitialize()
sys.exit(1 if fails else 0)
