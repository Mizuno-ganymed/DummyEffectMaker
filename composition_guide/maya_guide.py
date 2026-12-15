# -*- coding: utf-8 -*-
"""構図ガイド (Maya 版): カメラの画面に重ねる線を作る・設定を読み書きする・消す。

線はカーブなのでレンダリングには写らない (ビューポートとプレイブラストだけ)。
設定はルートのアトリビュート (cg_<名前>。チャンネルボックスに出る。キーも打てる) で、変えるとすぐ反映される。

    compGuideN                 ルート (設定のアトリビュート。カメラとつながる)
      compGuideN_follow        カメラに張り付く (ペアレントコンストレイント)
        compGuideN_frame       カメラ前方「カメラからの距離」の位置。画面の横幅の半分 = 1
          compGuideN_gate      縦を 1 / 縦横比にした「画面」(中は -1〜1 の正方形の座標)
            compGuideN_thirds   3 分割
            compGuideN_phi      ファイグリッド
            compGuideN_dynamic  ダイナミックシンメトリー
              _rising / _falling    対角線と直交線の組 (直交線の端は縦横比でエクスプレッションが動かす)
            compGuideN_spiral   黄金螺旋 (渦の中心の向きは拡大縮小 -1 で裏返す)
              _squares              正方形の区切りの線
線の位置は lines.py と同じ (Blender 版・ウインドウの図も同じ関数を使う)。
"""
from __future__ import absolute_import

import contextlib

from maya import cmds

from . import lines as cg
from . import settings as st

ROOT_NAME = "compGuide#"
MARK_ATTR = "cgGuide"          # 構図ガイドのルートの印
CAMERA_ATTR = "cgCamera"       # ルート → カメラ (メッセージ)
NODES_ATTR = "cgNodes"         # ルート → 一緒に消すノード (計算のノード・エクスプレッション)
PREFIX = "cg_"                 # 設定のアトリビュート: cg_<名前>
GROUPS = ("thirds", "phi", "dynamic", "spiral")   # cg.GUIDES と同じ順
HALF_INCH_MM = 12.7            # フィルムの横幅 [inch] の半分 → mm


class GuideError(Exception):
    """使う人に見せるエラー (カメラが無い、など)。"""


def short(node):
    return node.split("|")[-1]


@contextlib.contextmanager
def undo_chunk(name):
    """まとめて 1 回のアンドゥにする。"""
    cmds.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        cmds.undoInfo(closeChunk=True)


# ---------------------------------------------------------------- 探す
def is_guide(node):
    return cmds.attributeQuery(MARK_ATTR, node=node, exists=True)


def all_guides():
    return cmds.ls("*." + MARK_ATTR, objectsOnly=True, recursive=True, long=True) or []


def camera_of(root):
    if not cmds.attributeQuery(CAMERA_ATTR, node=root, exists=True):
        return None
    conns = cmds.listConnections(root + "." + CAMERA_ATTR, source=True, destination=False) or []
    return cmds.ls(conns[0], long=True)[0] if conns else None


def guides_of(camera):
    """camera (トランスフォームかシェイプ) に付いている構図ガイド。"""
    camera = camera_transform(camera)
    return [r for r in all_guides() if camera_of(r) == camera] if camera else []


def camera_transform(node):
    """node (カメラのトランスフォームかシェイプ) → カメラのトランスフォーム。カメラでなければ None。"""
    found = cmds.ls(node, long=True)
    if not found:
        return None
    node = found[0]
    if cmds.objectType(node, isAType="camera"):
        return cmds.listRelatives(node, parent=True, fullPath=True)[0]
    if cmds.listRelatives(node, shapes=True, type="camera"):
        return node
    return None


def selected_cameras():
    """選択中のカメラ。カメラのイメージプレーン (背景) を選んでいる時は、そのカメラ。"""
    out = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        # イメージプレーンのパスは |cam|camShape->|plane (-> の前がカメラ)
        cam = camera_transform(node.split("->")[0])
        if cam and cam not in out:
            out.append(cam)
    return out


def view_camera():
    """アクティブなビューのカメラ (画面なしの時・ビュー以外にフォーカスがある時は None)。"""
    if cmds.about(batch=True):
        return None
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        return None
    cam = cmds.modelPanel(panel, query=True, camera=True)
    return camera_transform(cam) if cam else None


def choose_camera():
    """選択中のカメラ → アクティブなビューのカメラ → persp。"""
    cams = selected_cameras()
    if cams:
        return cams[0]
    cam = view_camera() or camera_transform("persp")
    if cam:
        return cam
    raise GuideError(u"カメラを選択してください")


def selected_guides():
    """選択中のノード (またはその親) の構図ガイド。"""
    roots = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        parts = node.split("|")
        for i in range(len(parts), 1, -1):
            candidate = "|".join(parts[:i])
            # カメラのイメージプレーンのパス (|cam|camShape->|plane) は、途中がノードの名前にならない
            if cmds.objExists(candidate) and is_guide(candidate):
                if candidate not in roots:
                    roots.append(candidate)
                break
    return roots


def target():
    """ウインドウが設定を見せる相手。

    選択中のガイド → 選択中のカメラのガイド → アクティブなビューのカメラのガイド →
    シーンに 1 つだけならそのガイド → None。
    """
    roots = selected_guides()
    if roots:
        return roots[0]
    for cam in selected_cameras() + [c for c in [view_camera()] if c]:
        found = guides_of(cam)
        if found:
            return found[0]
    every = all_guides()
    return every[0] if len(every) == 1 else None


def aspect():
    """今の画面の縦横比 (横 / 縦)。"""
    return cmds.getAttr("defaultResolution.deviceAspectRatio") or 16.0 / 9.0


# ---------------------------------------------------------------- 設定の読み書き
def plug(root, name):
    return "%s.%s%s" % (root, PREFIX, name)


def _add_setting(root, s, value):
    name = PREFIX + s.name
    if s.kind == "color":
        cmds.addAttr(root, longName=name, niceName=s.label, attributeType="float3", usedAsColor=True)
        for c in "RGB":
            cmds.addAttr(root, longName=name + c, niceName=s.label + " " + c, attributeType="float", parent=name)
        cmds.setAttr(plug(root, s.name), *value, type="float3")
        for c in "RGB":
            cmds.setAttr(plug(root, s.name) + c, keyable=True)
        return
    kw = {}
    if s.kind == "choice":
        kw.update(attributeType="enum", enumName=":".join(s.choices))
    elif s.kind == "bool":
        kw.update(attributeType="bool")
    else:
        kw.update(attributeType="double")
        if s.minimum is not None:
            kw["minValue"] = s.minimum
        if s.maximum is not None:
            kw["maxValue"] = s.maximum
    cmds.addAttr(root, longName=name, niceName=s.label, **kw)
    cmds.setAttr(plug(root, s.name), s.choices.index(value) if s.kind == "choice" else value)
    cmds.setAttr(plug(root, s.name), keyable=True)


def read(root):
    """root の設定 {名前: 値} (選択肢は文字、色は (r, g, b))。"""
    out = {}
    for s in st.SETTINGS:
        if not cmds.attributeQuery(PREFIX + s.name, node=root, exists=True):
            continue
        if s.kind == "color":
            out[s.name] = cmds.getAttr(plug(root, s.name))[0]
        elif s.kind == "choice":
            out[s.name] = cmds.getAttr(plug(root, s.name), asString=True)
        else:
            out[s.name] = cmds.getAttr(plug(root, s.name))
    return st.clean(out)


def write(root, name, value):
    """設定を 1 つ書く (すぐ線に反映される)。"""
    s = st.BY_NAME[name]
    value = s.clean(value)
    try:
        if s.kind == "color":
            cmds.setAttr(plug(root, name), *value, type="float3")
        elif s.kind == "choice":
            cmds.setAttr(plug(root, name), s.choices.index(value))
        else:
            cmds.setAttr(plug(root, name), value)
    except RuntimeError as e:
        raise GuideError(u"%s の「%s」を変えられません (ロックされているか、つながっています): %s"
                         % (short(root), s.label, e))


def is_visible(root):
    return bool(cmds.getAttr(root + ".visibility"))


def set_visible(roots, state):
    with undo_chunk("compGuideVisible"):
        for root in roots:
            try:
                cmds.setAttr(root + ".visibility", bool(state))
            except RuntimeError as e:
                raise GuideError(u"%s の表示を変えられません: %s" % (short(root), e))


# ---------------------------------------------------------------- 作る
def attach(camera=None, values=None):
    """カメラに構図ガイドを付ける。(ルート, 新しく作ったか) を返す。

    camera が None なら、選択中のカメラ → アクティブなビューのカメラ → persp。
    そのカメラにもう付いていれば、新しくは作らず、それを選んで表示する (設定はそのまま)。
    """
    if camera is None:
        camera = choose_camera()
    else:
        found = camera_transform(camera)
        if not found:
            raise GuideError(u"%s はカメラではありません" % camera)
        camera = found
    existing = guides_of(camera)
    with undo_chunk("compGuideAttach"):
        if existing:
            root, created = existing[0], False
            if not is_visible(root):
                cmds.setAttr(root + ".visibility", True)
        else:
            root, created = _create(camera, st.clean(values)), True
        cmds.select(root)
    return root, created


def _create(camera, v):
    root = cmds.ls(cmds.group(empty=True, name=ROOT_NAME, world=True), long=True)[0]
    cmds.addAttr(root, longName=MARK_ATTR, attributeType="bool", defaultValue=True)
    cmds.addAttr(root, longName=CAMERA_ATTR, attributeType="message")
    cmds.addAttr(root, longName=NODES_ATTR, attributeType="message", multi=True, indexMatters=False)
    cmds.connectAttr(camera + ".message", root + "." + CAMERA_ATTR)
    for s in st.SETTINGS:
        _add_setting(root, s, v[s.name])
    for attr in ("t", "r", "s"):   # ルートは動かさない (カメラに付くのは中の _follow)
        for axis in "xyz":
            cmds.setAttr("%s.%s%s" % (root, attr, axis), lock=True, keyable=False, channelBox=False)
    _build(root, camera)
    return root


def _group(name, parent):
    return cmds.ls(cmds.group(empty=True, name=name, parent=parent), long=True)[0]


def _square(pt):
    """(u, v) → gate の中の座標 (-1〜1)。"""
    return (2.0 * pt[0] - 1.0, 2.0 * pt[1] - 1.0, 0.0)


def _curve(root, name, parent, points):
    node = cmds.curve(degree=1, point=[_square(p) for p in points], name=name)
    node = cmds.ls(cmds.parent(node, parent, relative=True)[0], long=True)[0]
    shape = cmds.listRelatives(node, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideRGBColors", 1)
    cmds.connectAttr(plug(root, "color"), shape + ".overrideColorRGB")
    cmds.connectAttr(plug(root, "line_width"), shape + ".lineWidth")
    cmds.setAttr(shape + ".alwaysDrawOnTop", 1)
    return node, shape


def _camera_frame(root, prefix, camera, nodes):
    """root の下に、カメラに張り付く _follow と、その中の画面座標の _frame を作る (中は「画面の横幅の半分 = 1」)。"""
    cam_shape = cmds.listRelatives(camera, shapes=True, type="camera", fullPath=True)[0]
    follow = _group(prefix + "_follow", root)
    cmds.parentConstraint(camera, follow, maintainOffset=False, name=prefix + "_followCamera")
    # カメラ前方に置き、画面の大きさに合わせる:
    #   z = -距離、拡大率 = 距離 × (水平アパーチャ [inch] × 12.7) / 焦点距離 [mm]
    frame = _group(prefix + "_frame", follow)
    distance = plug(root, "distance")
    neg = cmds.createNode("multiplyDivide", name=prefix + "_negDistance")
    cmds.setAttr(neg + ".input2X", -1.0)
    cmds.connectAttr(distance, neg + ".input1X")
    cmds.connectAttr(neg + ".outputX", frame + ".translateZ")
    aperture = cmds.createNode("multiplyDivide", name=prefix + "_apertureDistance")
    cmds.connectAttr(cam_shape + ".horizontalFilmAperture", aperture + ".input1X")
    cmds.connectAttr(distance, aperture + ".input2X")
    size = cmds.createNode("multiplyDivide", name=prefix + "_frameSize")
    cmds.setAttr(size + ".operation", 2)   # 割り算
    cmds.connectAttr(aperture + ".outputX", size + ".input1X")
    cmds.connectAttr(cam_shape + ".focalLength", size + ".input2X")
    half = cmds.createNode("multiplyDivide", name=prefix + "_halfWidth")
    cmds.connectAttr(size + ".outputX", half + ".input1X")
    cmds.setAttr(half + ".input2X", HALF_INCH_MM)
    for axis in "XYZ":
        cmds.connectAttr(half + ".outputX", frame + ".scale" + axis)
    nodes.extend([neg, aperture, size, half])
    return frame


def _switch_expression(r, groups, sub, reciprocals):
    """ガイドの切り替え・螺旋の向き・直交線の端 (lines.reciprocal_end と同じ式)。"""
    code = [u"int $g = {r}.cg_guide;".format(r=r)]
    for k, name in enumerate(GROUPS):
        code.append(u"{n}.visibility = ($g == {k});".format(n=groups[name], k=k))
    code.append(u"int $d = {r}.cg_diagonals;".format(r=r))
    code.append(u"{n}.visibility = ($d != 2);".format(n=sub["rising"]))
    code.append(u"{n}.visibility = ($d != 1);".format(n=sub["falling"]))
    code.append(u"int $c = {r}.cg_spiral_corner;".format(r=r))
    code.append(u"float $fx = 1; if ($c == 1 || $c == 3) $fx = -1;")
    code.append(u"float $fy = 1; if ($c >= 2) $fy = -1;")
    code.append(u"{n}.scaleX = $fx; {n}.scaleY = $fy;".format(n=groups["spiral"]))
    code.append(u"{n}.visibility = {r}.cg_spiral_squares;".format(n=sub["squares"], r=r))
    code.append(u"float $a = max(defaultResolution.deviceAspectRatio, 0.000001);")
    code.append(u"float $ru = 0; float $rv = $a * $a;")
    code.append(u"if ($a >= 1) { $ru = 1 - 1 / ($a * $a); $rv = 1; }")
    # 直交線の端 (u, v) → gate の座標 (2u - 1, 2v - 1)
    ends = ((u"$ru", u"$rv"), (u"1 - $ru", u"1 - $rv"), (u"1 - $ru", u"$rv"), (u"$ru", u"1 - $rv"))
    for shape, (eu, ev) in zip(reciprocals, ends):
        code.append(u"{s}.controlPoints[1].xValue = 2 * ({u}) - 1;".format(s=shape, u=eu))
        code.append(u"{s}.controlPoints[1].yValue = 2 * ({v}) - 1;".format(s=shape, v=ev))
    return u"\n".join(code) + u"\n"


def _build(root, camera):
    prefix = short(root)
    nodes = []   # ルートの下に無いノード (ルートを消す時に一緒に消す)
    frame = _camera_frame(root, prefix, camera, nodes)
    gate = _group(prefix + "_gate", frame)
    inv = cmds.createNode("multiplyDivide", name=prefix + "_invAspect")
    cmds.setAttr(inv + ".operation", 2)
    cmds.setAttr(inv + ".input1X", 1.0)
    cmds.connectAttr("defaultResolution.deviceAspectRatio", inv + ".input2X")
    cmds.connectAttr(inv + ".outputX", gate + ".scaleY")
    nodes.append(inv)

    groups = dict((name, _group("%s_%s" % (prefix, name), gate)) for name in GROUPS)
    for k, line in enumerate(cg.thirds_lines()):
        _curve(root, "%s_thirds%d" % (prefix, k + 1), groups["thirds"], line)
    for k, line in enumerate(cg.phi_lines()):
        _curve(root, "%s_phi%d" % (prefix, k + 1), groups["phi"], line)
    # ダイナミックシンメトリー: 対角線 + 直交線 2 本 の組が 2 つ (直交線の端はエクスプレッション)
    sub = {}
    reciprocals = []
    lines = cg.dynamic_lines(16.0 / 9.0)
    for name in ("rising", "falling"):
        sub[name] = _group("%s_%s" % (prefix, name), groups["dynamic"])
        for k, line in enumerate(l for g, l in lines if g == name):
            _, shape = _curve(root, "%s_%s%d" % (prefix, name, k + 1), sub[name], line)
            if k:
                reciprocals.append(short(shape))
    # 黄金螺旋 (右下が渦の中心の形で作り、向きは拡大縮小で裏返す)
    spiral = cg.spiral_lines(cg.CORNERS[0], squares=True)
    _curve(root, prefix + "_spiralCurve", groups["spiral"], spiral[0][1])
    sub["squares"] = _group(prefix + "_squares", groups["spiral"])
    for k, (_, line) in enumerate(spiral[1:]):
        _curve(root, "%s_square%02d" % (prefix, k + 1), sub["squares"], line)
    names = dict((k, short(n)) for k, n in groups.items())
    sub_names = dict((k, short(n)) for k, n in sub.items())
    nodes.append(cmds.expression(name=prefix + "_switch", alwaysEvaluate=False, unitConversion="all",
                                 string=_switch_expression(prefix, names, sub_names, reciprocals)))
    for node in nodes:
        cmds.connectAttr(node + ".message", root + "." + NODES_ATTR, nextAvailable=True)


# ---------------------------------------------------------------- 消す
def delete(roots):
    """構図ガイドを消す (ルートの下の線と、計算のノード・エクスプレッション)。消した数を返す。"""
    roots = [r for r in roots if cmds.objExists(r) and is_guide(r)]
    with undo_chunk("compGuideDelete"):
        for root in roots:
            nodes = cmds.listConnections(root + "." + NODES_ATTR, source=True, destination=False) or []
            # 先にエクスプレッションを消す (消している途中のノードを読んで、エラーを出さないように)
            exprs = cmds.ls(nodes, type="expression") or []
            if exprs:
                cmds.delete(exprs)
            cmds.delete(root)
            rest = [n for n in nodes if cmds.objExists(n)]
            if rest:
                cmds.delete(rest)
    return len(roots)


# ---------------------------------------------------------------- ウインドウに、シーンが変わったことを知らせる
WATCH_EVENTS = ("SelectionChanged", "SceneOpened", "NewSceneOpened", "Undo", "Redo")


def watch(callback):
    """選択・シーンが変わった時に callback を呼ぶ。止める時に unwatch に渡す番号の一覧を返す。"""
    jobs = [cmds.scriptJob(event=[event, callback]) for event in WATCH_EVENTS]
    return [j for j in jobs if j is not None]   # 画面なし (バッチ) では作られない


def unwatch(jobs):
    for job in jobs:
        if cmds.scriptJob(exists=job):
            cmds.scriptJob(kill=job, force=True)


# カメラの背景 (絵・動画) は別のモジュール。ウインドウは backend.background で使う
from . import maya_background as background  # noqa: E402,F401
