# -*- coding: utf-8 -*-
"""カメラの背景 (Maya 版): カメラのイメージプレーンに絵・連番の絵・動画を貼る。

    <カメラ>
      compBackgroundN          イメージプレーン (設定のアトリビュート cgb_<名前>。キーも打てる)
        compBackgroundNShape

- そのカメラから見た時だけ出る (displayOnlyIfCurrent)。1 つのカメラに 1 つ
- 大きさは、構図ガイドの線と同じ「画面」(水平アパーチャ × レンダー解像度の縦横比。フィルムゲートは「水平」合わせ前提) に合わせる。
  合わせ方・不透明度・手前/奥・連番の番号は、エクスプレッション compBackgroundN_fit が毎回決める (background.py と同じ式)
- 動画は、連番の絵 (jpg) に変換してから貼る (movie.py)
- イメージプレーンはレンダリングにも写る (写したくない時は隠す)
"""
from __future__ import absolute_import

import os

from maya import cmds

from . import background as bgs
from . import maya_guide as mg
from . import movie

NODE_NAME = "compBackground#"
MARK_ATTR = "cgBackground"       # 背景のイメージプレーン (トランスフォーム) の印
CAMERA_ATTR = "cgbCamera"        # → カメラ (メッセージ)
NODES_ATTR = "cgbNodes"          # → 一緒に消すノード (エクスプレッション)
SOURCE_ATTR = "cgbSource"        # 選んだファイル (動画なら動画のパス。絵は imageName と同じ)
SEQUENCE_ATTR = "cgbSequence"    # 連番の絵か
FIRST_ATTR = "cgbFirst"          # 連番の最初の番号
COUNT_ATTR = "cgbCount"          # 連番の枚数
ASPECT_ATTR = "cgbImageAspect"   # 絵の 横 / 縦
PREFIX = "cgb_"                  # 設定のアトリビュート: cgb_<名前>
FIT_TO_SIZE = 4                  # imagePlane.fit: 大きさ (sizeX / sizeY) に合わせる
FRONT_DEPTH = 1.05               # 手前: ニアクリップ × これ (+ 0.001)
BACK_DEPTH = 0.99                # 奥: ファークリップ × これ

GuideError = mg.GuideError
short = mg.short


# ---------------------------------------------------------------- 探す
def is_background(node):
    return cmds.attributeQuery(MARK_ATTR, node=node, exists=True)


def all_backgrounds():
    return cmds.ls("*." + MARK_ATTR, objectsOnly=True, recursive=True, long=True) or []


def shape_of(bg):
    shapes = cmds.listRelatives(bg, shapes=True, type="imagePlane", fullPath=True) or []
    return shapes[0] if shapes else None


def camera_of(bg):
    if not cmds.attributeQuery(CAMERA_ATTR, node=bg, exists=True):
        return None
    conns = cmds.listConnections(bg + "." + CAMERA_ATTR, source=True, destination=False) or []
    return cmds.ls(conns[0], long=True)[0] if conns else None


def background_of(camera):
    """camera (トランスフォームかシェイプ) に貼ってある背景 (無ければ None)。"""
    camera = mg.camera_transform(camera)
    if not camera:
        return None
    found = [b for b in all_backgrounds() if camera_of(b) == camera]
    return found[0] if found else None


def selected_backgrounds():
    out = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        if cmds.objectType(node, isAType="imagePlane"):
            node = cmds.listRelatives(node, parent=True, fullPath=True)[0]
        if is_background(node) and node not in out:
            out.append(node)
    return out


def _picked_cameras():
    """選択から決まるカメラ: 選択中のカメラ → 選択中の背景のカメラ → 選択中の構図ガイドのカメラ。"""
    cams = list(mg.selected_cameras())
    for owner in [camera_of(b) for b in selected_backgrounds()] + [mg.camera_of(r) for r in mg.selected_guides()]:
        if owner and owner not in cams:
            cams.append(owner)
    return cams


def target_camera():
    """「貼る」ボタンが使うカメラ: 選択から決まるカメラ → アクティブなビューのカメラ → persp。"""
    cams = _picked_cameras()
    if cams:
        return cams[0]
    cam = mg.view_camera() or mg.camera_transform("persp")
    if cam:
        return cam
    raise GuideError(u"カメラを選択してください")


def target():
    """ウインドウが設定を見せる相手の背景。

    選択中の背景 → 選択から決まるカメラの背景 → アクティブなビューのカメラの背景 →
    シーンに 1 つだけならその背景 → None。
    """
    picked = selected_backgrounds()
    if picked:
        return picked[0]
    for cam in _picked_cameras() + [c for c in [mg.view_camera()] if c]:
        found = background_of(cam)
        if found:
            return found
    every = all_backgrounds()
    return every[0] if len(every) == 1 else None


# ---------------------------------------------------------------- 設定の読み書き
def plug(bg, name):
    return "%s.%s%s" % (bg, PREFIX, name)


def _add_setting(bg, s, value):
    name = PREFIX + s.name
    kw = {}
    if s.kind == "choice":
        kw.update(attributeType="enum", enumName=":".join(s.choices))
        value = s.choices.index(value)
    elif s.kind == "bool":
        kw.update(attributeType="bool")
    elif s.decimals == 0 and s.minimum is None:      # 開始フレーム
        kw.update(attributeType="long")
        value = int(round(value))
    else:
        kw.update(attributeType="double")
        if s.minimum is not None:
            kw["minValue"] = s.minimum
        if s.maximum is not None:
            kw["maxValue"] = s.maximum
    cmds.addAttr(bg, longName=name, niceName=s.label, **kw)
    cmds.setAttr(plug(bg, s.name), value)
    cmds.setAttr(plug(bg, s.name), keyable=True)


def read(bg):
    """bg の設定 {名前: 値} (選択肢は文字)。"""
    out = {}
    for s in bgs.SETTINGS:
        if not cmds.attributeQuery(PREFIX + s.name, node=bg, exists=True):
            continue
        if s.kind == "choice":
            out[s.name] = cmds.getAttr(plug(bg, s.name), asString=True)
        else:
            out[s.name] = cmds.getAttr(plug(bg, s.name))
    return bgs.clean(out)


def write(bg, name, value):
    """設定を 1 つ書く (すぐ背景に反映される)。"""
    s = bgs.BY_NAME[name]
    value = s.clean(value)
    try:
        if s.kind == "choice":
            cmds.setAttr(plug(bg, name), s.choices.index(value))
        elif cmds.getAttr(plug(bg, name), type=True) == "long":
            cmds.setAttr(plug(bg, name), int(round(value)))
        else:
            cmds.setAttr(plug(bg, name), value)
    except RuntimeError as e:
        raise GuideError(u"%s の「%s」を変えられません (ロックされているか、つながっています): %s"
                         % (short(bg), s.label, e))


def info(bg):
    """背景の今の中身: file (貼っている絵。連番なら 1 枚目) / source (選んだファイル) / kind /
    sequence / first / count / aspect。"""
    shape = shape_of(bg)
    source = cmds.getAttr(bg + "." + SOURCE_ATTR) or u""
    return dict(file=cmds.getAttr(shape + ".imageName") or u"", source=source,
                kind=bgs.kind_of(source) or bgs.KIND_IMAGE,
                sequence=bool(cmds.getAttr(bg + "." + SEQUENCE_ATTR)),
                first=cmds.getAttr(bg + "." + FIRST_ATTR), count=cmds.getAttr(bg + "." + COUNT_ATTR),
                aspect=cmds.getAttr(bg + "." + ASPECT_ATTR))


def is_visible(bg):
    return bool(cmds.getAttr(bg + ".visibility"))


def set_visible(bgs_, state):
    with mg.undo_chunk("compBackgroundVisible"):
        for bg in bgs_:
            try:
                cmds.setAttr(bg + ".visibility", bool(state))
            except RuntimeError as e:
                raise GuideError(u"%s の表示を変えられません: %s" % (short(bg), e))


# ---------------------------------------------------------------- 貼る
def _image_aspect(shape, path, size=None):
    """絵の 横 / 縦。size (幅, 高さ) → イメージプレーンが読んだ大きさ → Qt で読む → 16:9。"""
    if size and size[0] > 0 and size[1] > 0:
        return float(size[0]) / float(size[1])
    try:
        w, h = cmds.getAttr(shape + ".coverageX"), cmds.getAttr(shape + ".coverageY")
        if w > 0 and h > 0:
            return float(w) / float(h)
    except Exception:
        pass
    try:
        from .ui.qt import QtGui
        s = QtGui.QImageReader(path).size()
        if s.width() > 0 and s.height() > 0:
            return float(s.width()) / float(s.height())
    except Exception:
        pass
    return 16.0 / 9.0


def _expression(bg, shape, cam_shape, sequence):
    """大きさ・不透明度・手前/奥・連番の番号を決めるエクスプレッション (background.py の fit_size / sequence_frame と同じ式)。"""
    d = dict(t=bg, s=shape, c=cam_shape, p=PREFIX, aspect=ASPECT_ATTR, first=FIRST_ATTR, count=COUNT_ATTR,
             front=FRONT_DEPTH, back=BACK_DEPTH)
    code = [
        u"float $a = max(defaultResolution.deviceAspectRatio, 0.000001);",
        u"float $ia = max({t}.{aspect}, 0.000001);",
        u"float $w = {c}.horizontalFilmAperture;",
        u"float $h = $w / $a;",
        u"int $fit = {t}.{p}fit;",
        u"float $sx = $w; float $sy = $h;",
        u"if ($fit == 0) {{ if ($ia >= $a) $sy = $w / $ia; else $sx = $h * $ia; }}",
        u"if ($fit == 1) {{ if ($ia >= $a) $sx = $h * $ia; else $sy = $w / $ia; }}",
        u"{s}.sizeX = $sx; {s}.sizeY = $sy;",
        u"{s}.alphaGain = {t}.{p}opacity * 0.01;",
        u"float $depth = {c}.farClipPlane * {back};",
        u"if ({t}.{p}front) $depth = {c}.nearClipPlane * {front} + 0.001;",
        u"{s}.depth = $depth;",
    ]
    if sequence:
        code += [
            u"int $k = floor(frame - {t}.{p}start_frame + 0.5);",
            u"int $n = {t}.{count};",
            u"if ($k > $n - 1) $k = $n - 1;",
            u"if ($k < 0) $k = 0;",
            u"{s}.frameExtension = {t}.{first} + $k;",
        ]
    return u"\n".join(line.format(**d) for line in code) + u"\n"


def _free_frame_extension(shape):
    """frameExtension に Maya が自動でつなぐ時間を外す (番号はこのツールのエクスプレッションが決める)。"""
    for src in cmds.listConnections(shape + ".frameExtension", source=True, destination=False, plugs=True) or []:
        cmds.disconnectAttr(src, shape + ".frameExtension")
        node = src.split(".")[0]
        if cmds.objExists(node) and cmds.nodeType(node) != "time" and not (
                cmds.listConnections(node, source=False, destination=True) or []):
            cmds.delete(node)


def _owned_nodes(bg):
    return cmds.listConnections(bg + "." + NODES_ATTR, source=True, destination=False) or []


def _set_file(bg, path, sequence, source, size):
    """背景の絵を入れ替えて、エクスプレッションを作り直す。"""
    shape = shape_of(bg)
    camera = camera_of(bg)
    cam_shape = cmds.listRelatives(camera, shapes=True, type="camera", fullPath=True)[0]
    old = [n for n in _owned_nodes(bg) if cmds.nodeType(n) == "expression"]
    if old:
        cmds.delete(old)
    path = path.replace("\\", "/")
    cmds.setAttr(shape + ".useFrameExtension", 0)
    _free_frame_extension(shape)
    cmds.setAttr(shape + ".type", 0)                  # 0 = 絵 (連番も)
    cmds.setAttr(shape + ".imageName", path, type="string")
    cmds.setAttr(bg + "." + ASPECT_ATTR, _image_aspect(shape, path, size))
    cmds.setAttr(bg + "." + SOURCE_ATTR, (source or path).replace("\\", "/"), type="string")
    cmds.setAttr(bg + "." + SEQUENCE_ATTR, bool(sequence))
    cmds.setAttr(bg + "." + FIRST_ATTR, int(sequence["start"]) if sequence else 1)
    cmds.setAttr(bg + "." + COUNT_ATTR, int(sequence["count"]) if sequence else 1)
    if sequence:
        cmds.setAttr(shape + ".useFrameExtension", 1)
        _free_frame_extension(shape)
        cmds.setAttr(shape + ".frameOffset", 0)
    expr = cmds.expression(name=short(bg) + "_fit", alwaysEvaluate=False, unitConversion="all",
                           string=_expression(bg, shape, cam_shape, bool(sequence)))
    cmds.connectAttr(expr + ".message", bg + "." + NODES_ATTR, nextAvailable=True)


def _create(camera, v):
    cam_shape = cmds.listRelatives(camera, shapes=True, type="camera", fullPath=True)[0]
    made = cmds.imagePlane(camera=cam_shape)
    bg = cmds.ls(cmds.rename(made[0], NODE_NAME), long=True)[0]
    shape = shape_of(bg)
    cmds.addAttr(bg, longName=MARK_ATTR, attributeType="bool", defaultValue=True)
    cmds.addAttr(bg, longName=CAMERA_ATTR, attributeType="message")
    cmds.addAttr(bg, longName=NODES_ATTR, attributeType="message", multi=True, indexMatters=False)
    cmds.addAttr(bg, longName=SOURCE_ATTR, dataType="string")
    cmds.addAttr(bg, longName=SEQUENCE_ATTR, attributeType="bool")
    cmds.addAttr(bg, longName=FIRST_ATTR, attributeType="long", defaultValue=1)
    cmds.addAttr(bg, longName=COUNT_ATTR, attributeType="long", defaultValue=1)
    cmds.addAttr(bg, longName=ASPECT_ATTR, attributeType="double", defaultValue=16.0 / 9.0)
    cmds.connectAttr(camera + ".message", bg + "." + CAMERA_ATTR)
    for s in bgs.SETTINGS:
        _add_setting(bg, s, v[s.name])
    cmds.setAttr(shape + ".displayOnlyIfCurrent", 1)   # そのカメラから見た時だけ
    cmds.setAttr(shape + ".fit", FIT_TO_SIZE)
    return bg


def attach(path, camera=None, values=None, sequence=False, source=None, size=None):
    """カメラの背景に絵 path を貼る。(背景, 新しく作ったか) を返す。

    camera が None なら target_camera()。そのカメラにもう背景があれば、絵だけ入れ替える (設定はそのまま)。
    sequence: True なら path を連番の絵の 1 枚として読む (background.sequence_of)。
              連番の情報の辞書 (first / start / count) を渡してもよい。
    source: 元のファイル (動画から変換した時の、動画のパス)。size: 絵の (幅, 高さ) が分かっていれば。
    動画はここでは貼れない (attach_file を使う)。
    """
    if not path or not os.path.isfile(path):
        raise GuideError(u"ファイルがありません: %s" % path)
    if bgs.kind_of(path) != bgs.KIND_IMAGE:
        raise GuideError(u"この種類のファイルは貼れません: %s" % os.path.basename(path))
    if sequence is True:
        sequence = bgs.sequence_of(path)
        if not sequence:
            raise GuideError(u"連番の絵ではありません (同じ名前で番号の違う絵が 2 枚以上必要です): %s"
                             % os.path.basename(path))
    if sequence:
        path = sequence["first"]
    if camera is None:
        camera = target_camera()
    else:
        found = mg.camera_transform(camera)
        if not found:
            raise GuideError(u"%s はカメラではありません" % camera)
        camera = found
    with mg.undo_chunk("compBackgroundAttach"):
        bg = background_of(camera)
        created = bg is None
        if created:
            bg = _create(camera, bgs.clean(values))
        elif not is_visible(bg):
            cmds.setAttr(bg + ".visibility", True)
        _set_file(bg, path, sequence or None, source, size)
        cmds.select(bg)
    return bg, created


def attach_file(path, camera=None, values=None, sequence=None, progress=None):
    """絵・連番の絵・動画を、カメラの背景に貼る。(背景, 新しく作ったか) を返す。

    動画は、先に連番の絵に変換する (movie.convert。progress はその進み具合の知らせ)。
    sequence: 絵を連番として読むか (None・False なら 1 枚の絵)。
    """
    kind = bgs.kind_of(path)
    if kind is None:
        raise GuideError(u"この種類のファイルは貼れません: %s" % os.path.basename(path or u""))
    if not os.path.isfile(path):
        raise GuideError(u"ファイルがありません: %s" % path)
    if kind == bgs.KIND_MOVIE:
        if camera is None:
            camera = target_camera()        # 変換の前に、カメラが決まるか確かめる
        try:
            made = movie.convert(path, progress=progress)
        except movie.MovieError as e:
            raise GuideError(u"%s" % e)
        seq = dict(first=made["first"], start=1, count=made["count"])
        return attach(made["first"], camera, values, sequence=seq, source=path,
                      size=(made.get("width", 0), made.get("height", 0)))
    return attach(path, camera, values, sequence=bool(sequence))


# ---------------------------------------------------------------- 外す
def delete(backgrounds):
    """背景を外す (イメージプレーンとエクスプレッション)。外した数を返す。

    動画から作った連番の絵のフォルダは消さない。
    """
    backgrounds = [b for b in backgrounds if cmds.objExists(b) and is_background(b)]
    with mg.undo_chunk("compBackgroundDelete"):
        for bg in backgrounds:
            nodes = _owned_nodes(bg)
            exprs = cmds.ls(nodes, type="expression") or []
            if exprs:
                cmds.delete(exprs)
            cmds.delete(bg)
            rest = [n for n in nodes if cmds.objExists(n)]
            if rest:
                cmds.delete(rest)
    return len(backgrounds)
