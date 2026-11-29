# -*- coding: utf-8 -*-
"""カメラタブ: 構図ガイド (3 分割・ファイグリッド・ダイナミックシンメトリー・黄金螺旋)。

カメラの画面に重ねて見る線。カーブなのでレンダリングには写らない (ビューポートとプレイブラストだけ)。
どのガイドを出すかはルートのアトリビュート「ガイド」で切り替える (キーも打てる)。

    dfx_compGuideN                 ルート (パラメータ。カメラとつながる)
      dfx_compGuideN_follow        カメラに張り付く (ペアレントコンストレイント)
        dfx_compGuideN_frame       カメラ前方「カメラからの距離」の位置。画面の横幅の半分 = 1 (集中線と共通)
          dfx_compGuideN_gate      縦を 1 / 縦横比にした「画面」(中は -1〜1 の正方形の座標)
            dfx_compGuideN_thirds   3 分割
            dfx_compGuideN_phi      ファイグリッド
            dfx_compGuideN_dynamic  ダイナミックシンメトリー
              _rising / _falling    対角線と直交線の組 (直交線の端は縦横比でエクスプレッションが動かす)
            dfx_compGuideN_spiral   黄金螺旋 (渦の中心の向きは拡大縮小 -1 で裏返す)
              _squares              正方形の区切りの線
線の位置は composition.py と同じ (Blender 版・使い方のウインドウも同じ関数を使う)。
"""
from __future__ import absolute_import

from .. import composition as cg
from ..core import BaseTool, Param, ToolError
from . import _weather as wx
from . import focus_lines as fl

EFFECT_TYPE = "composition_guide"
TAB = fl.TAB
CATEGORY = u"構図ガイド"
GROUPS = ("thirds", "phi", "dynamic", "spiral")   # cg.GUIDES と同じ順


def _params():
    return [
        Param("guide", u"ガイド", cg.GUIDE_THIRDS, kind="choice", choices=cg.GUIDES,
              tooltip=u"画面に重ねる構図の線 (作成後はアトリビュートで切り替えられる。キーも打てる)"),
        Param("diagonals", u"対角線 (ダイナミックシンメトリー)", cg.DIAGONAL_BOTH, kind="choice",
              choices=cg.DIAGONALS,
              tooltip=u"どちらの対角線 (と、それに直角な直交線) を出すか"),
        Param("spiral_corner", u"渦の中心 (黄金螺旋)", cg.CORNERS[0], kind="choice", choices=cg.CORNERS,
              tooltip=u"螺旋の渦の中心を、画面のどのすみに寄せるか"),
        Param("spiral_squares", u"正方形の区切り (黄金螺旋)", True,
              tooltip=u"螺旋を作る正方形の区切りの線も出す"),
        Param("color", u"色", (1.0, 0.85, 0.2), kind="color"),
        Param("line_width", u"線の太さ (ピクセル)", 2.0, minimum=1.0, maximum=10.0, step=0.5, decimals=1),
        Param("distance", u"カメラからの距離", 1.0, minimum=0.001, step=0.5,
              tooltip=u"線を置く位置。カメラのニアクリップより大きく\n"
                      u"(線は物の手前に描かれるので、物より遠くてもよい)"),
    ]


class CompositionGuideTool(BaseTool):
    label = u"構図ガイド"
    tab = TAB
    category = CATEGORY
    order = 590
    tooltip = (u"カメラの画面に、構図の目安の線 (3 分割・ファイグリッド・ダイナミックシンメトリー・黄金螺旋) を重ねます。\n"
               u"カメラを選んで押してください (未選択ならアクティブなビューのカメラ)。\n"
               u"線はカーブなのでレンダリングには写りません。どのガイドを出すかは、ルート (dfx_compGuideN) の\n"
               u"アトリビュート「ガイド」で切り替えます。隠す時はルートを非表示 (H) に。")
    params = _params()

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu
        return wx.create_effect(cmds, mu, ctx, v, KIND)


class CompositionGuideHelpTool(BaseTool):
    label = u"構図ガイドの使い方"
    tab = TAB
    category = CATEGORY
    order = 591
    hosts = ("maya", "standalone")
    undoable = False
    tooltip = u"それぞれの構図ガイドの使い方を、図と一緒に別のウインドウで表示します。"

    def run(self, ctx, **v):
        aspect, guide = 16.0 / 9.0, None
        if ctx.host.name == "maya":
            aspect, guide = _scene_state()
        from ..ui import composition_help
        return composition_help.show(ctx.parent_widget, aspect, guide)


def _scene_state():
    """(今の画面の縦横比, 選んでいる構図ガイドのパラメータ (無ければ None))。"""
    from maya import cmds
    from . import _maya_utils as mu
    aspect = cmds.getAttr("defaultResolution.deviceAspectRatio") or 16.0 / 9.0
    for root in mu.selected_effect_roots(EFFECT_TYPE):
        return aspect, mu.read_param_values(root, KIND.stored_params())
    return aspect, None


# ---------------------------------------------------------------- 構築 (Maya)
def _square(pt):
    """(u, v) → gate の中の座標 (-1〜1)。"""
    return (2.0 * pt[0] - 1.0, 2.0 * pt[1] - 1.0, 0.0)


def _curve(cmds, root, name, parent, points, owned):
    node = cmds.curve(degree=1, point=[_square(p) for p in points], name=name)
    node = cmds.ls(cmds.parent(node, parent, relative=True)[0], long=True)[0]
    shape = cmds.listRelatives(node, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideRGBColors", 1)
    cmds.connectAttr(root + ".dfx_color", shape + ".overrideColorRGB")
    cmds.connectAttr(root + ".dfx_line_width", shape + ".lineWidth")
    cmds.setAttr(shape + ".alwaysDrawOnTop", 1)
    owned.append(node)
    return node, shape


def _group(cmds, name, parent, owned):
    grp = cmds.ls(cmds.group(empty=True, name=name, parent=parent), long=True)[0]
    owned.append(grp)
    return grp


def _switch_expression(r, groups, sub, reciprocals):
    """ガイドの切り替え・螺旋の向き・直交線の端 (composition.reciprocal_end と同じ式)。"""
    code = [u"int $g = {r}.dfx_guide;".format(r=r)]
    for k, name in enumerate(GROUPS):
        code.append(u"{n}.visibility = ($g == {k});".format(n=groups[name], k=k))
    code.append(u"int $d = {r}.dfx_diagonals;".format(r=r))
    code.append(u"{n}.visibility = ($d != 2);".format(n=sub["rising"]))
    code.append(u"{n}.visibility = ($d != 1);".format(n=sub["falling"]))
    code.append(u"int $c = {r}.dfx_spiral_corner;".format(r=r))
    code.append(u"float $fx = 1; if ($c == 1 || $c == 3) $fx = -1;")
    code.append(u"float $fy = 1; if ($c >= 2) $fy = -1;")
    code.append(u"{n}.scaleX = $fx; {n}.scaleY = $fy;".format(n=groups["spiral"]))
    code.append(u"{n}.visibility = {r}.dfx_spiral_squares;".format(n=sub["squares"], r=r))
    code.append(u"float $a = max(defaultResolution.deviceAspectRatio, 0.000001);")
    code.append(u"float $ru = 0; float $rv = $a * $a;")
    code.append(u"if ($a >= 1) { $ru = 1 - 1 / ($a * $a); $rv = 1; }")
    # 直交線の端 (u, v) → gate の座標 (2u - 1, 2v - 1)
    ends = ((u"$ru", u"$rv"), (u"1 - $ru", u"1 - $rv"), (u"1 - $ru", u"$rv"), (u"$ru", u"1 - $rv"))
    for shape, (eu, ev) in zip(reciprocals, ends):
        code.append(u"{s}.controlPoints[1].xValue = 2 * ({u}) - 1;".format(s=shape, u=eu))
        code.append(u"{s}.controlPoints[1].yValue = 2 * ({v}) - 1;".format(s=shape, v=ev))
    return u"\n".join(code) + u"\n"


def build(cmds, mu, root, v):
    prefix = wx.short(root)
    owned = []
    camera = wx.find_link(cmds, root, wx.CAMERA_ATTR)
    if not camera:
        raise ToolError(u"%s のカメラが見つかりません" % prefix)
    frame = fl.build_camera_frame(cmds, root, prefix, camera, root + ".dfx_distance", owned)
    gate = _group(cmds, prefix + "_gate", frame, owned)
    inv = cmds.createNode("multiplyDivide", name=prefix + "_invAspect")
    cmds.setAttr(inv + ".operation", 2)
    cmds.setAttr(inv + ".input1X", 1.0)
    cmds.connectAttr("defaultResolution.deviceAspectRatio", inv + ".input2X")
    cmds.connectAttr(inv + ".outputX", gate + ".scaleY")
    owned.append(inv)

    groups = dict((name, _group(cmds, "%s_%s" % (prefix, name), gate, owned)) for name in GROUPS)
    for k, line in enumerate(cg.thirds_lines()):
        _curve(cmds, root, "%s_thirds%d" % (prefix, k + 1), groups["thirds"], line, owned)
    for k, line in enumerate(cg.phi_lines()):
        _curve(cmds, root, "%s_phi%d" % (prefix, k + 1), groups["phi"], line, owned)
    # ダイナミックシンメトリー: 対角線 + 直交線 2 本 の組が 2 つ (直交線の端はエクスプレッション)
    sub = {}
    reciprocals = []
    lines = cg.dynamic_lines(16.0 / 9.0)
    for name in ("rising", "falling"):
        sub[name] = _group(cmds, "%s_%s" % (prefix, name), groups["dynamic"], owned)
        for k, line in enumerate(l for g, l in lines if g == name):
            _, shape = _curve(cmds, root, "%s_%s%d" % (prefix, name, k + 1), sub[name], line, owned)
            if k:
                reciprocals.append(wx.short(shape))
    # 黄金螺旋 (右下が渦の中心の形で作り、向きは拡大縮小で裏返す)
    spiral = cg.spiral_lines(cg.CORNERS[0], squares=True)
    _curve(cmds, root, prefix + "_spiralCurve", groups["spiral"], spiral[0][1], owned)
    sub["squares"] = _group(cmds, prefix + "_squares", groups["spiral"], owned)
    for k, (_, line) in enumerate(spiral[1:]):
        _curve(cmds, root, "%s_square%02d" % (prefix, k + 1), sub["squares"], line, owned)
    short = dict((k, wx.short(n)) for k, n in groups.items())
    short_sub = dict((k, wx.short(n)) for k, n in sub.items())
    owned.append(cmds.expression(name=prefix + "_switch", alwaysEvaluate=False, unitConversion="all",
                                 string=_switch_expression(prefix, short, short_sub, reciprocals)))
    wx.finish(cmds, mu, root, owned)


def _live():
    return tuple(p.name for p in _params())


KIND = wx.register(wx.Kind(EFFECT_TYPE, CompositionGuideTool, "dfx_compGuide#", u"構図ガイド", _live(), (),
                           build=build, need_camera=True, need_wind=False))
