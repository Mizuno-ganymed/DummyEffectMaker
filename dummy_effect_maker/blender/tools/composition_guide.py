# -*- coding: utf-8 -*-
"""構図ガイド (Blender 版): カメラの画面に重ねる構図の線。

Maya 版 (tools/composition_guide.py) と同じパラメータ・同じ線 (composition.py)。
    dfx_compGuideN           ルート (パラメータ。dfx_camera = カメラ)
      dfx_compGuideN_frame   カメラ前方「カメラからの距離」の位置。画面の横幅の半分 = 1 (集中線と共通)
        dfx_compGuideN_lines 線 (細い帯のメッシュ。毎フレーム、選んだガイドの形に作り直す)
線はレンダリングに写らない (レンダリングで隠す) で、物の手前に描く (最前面)。
太さはレンダリングの解像度のピクセル (Maya 版の線の太さと同じ数)。
"""
from __future__ import absolute_import

import io
import os
import tempfile
import webbrowser

import bpy

from ... import composition as cg
from ...core import BaseTool, ToolError
from ...tools import composition_guide as mcg
from .. import runtime as rt
from . import _build as bd, _wx as wx
from . import focus_lines as bfl

LINES_PART = "lines"


class CompositionGuideTool(BaseTool):
    label = mcg.CompositionGuideTool.label
    tab = mcg.TAB
    category = mcg.CATEGORY
    order = mcg.CompositionGuideTool.order
    hosts = ("blender",)
    tooltip = (u"カメラの画面に、構図の目安の線 (3 分割・ファイグリッド・ダイナミックシンメトリー・黄金螺旋) を重ねます。\n"
               u"カメラを選んで押してください (未選択ならシーンのカメラ)。\n"
               u"線はレンダリングには写りません。どのガイドを出すかは、サイドバーの「選択したエフェクト」の\n"
               u"「ガイド」で切り替えます。")
    params = mcg.CompositionGuideTool.params

    def run(self, ctx, **v):
        kind = mcg.KIND
        root, cam, _ = wx.create_root(bpy.context, ctx, kind.effect_type, "dfx_compGuide", kind.stored_params(),
                                      kind.live, v, need_camera=True, need_wind=False)
        if cam is None:
            bpy.data.objects.remove(root, do_unlink=True)
            raise ToolError(u"カメラがありません。カメラを選ぶか、シーンのカメラを決めてください")
        build(root, v)
        rt.update_root(root)
        wx.select_only(root)
        return root.name


class CompositionGuideHelpTool(BaseTool):
    label = mcg.CompositionGuideHelpTool.label
    tab = mcg.TAB
    category = mcg.CATEGORY
    order = mcg.CompositionGuideHelpTool.order
    hosts = ("blender",)
    undoable = False
    tooltip = u"それぞれの構図ガイドの使い方を、図と一緒にブラウザのウインドウで表示します。"

    def run(self, ctx, **v):
        path = write_help(bfl.render_aspect())
        webbrowser.open("file:///" + path.replace("\\", "/"))
        ctx.log(u"  使い方: %s" % path)
        return path


def write_help(aspect, folder=None):
    """使い方のページを一時フォルダに書く (パスを返す)。"""
    path = os.path.join(folder or tempfile.gettempdir(), "dfx_composition_guide_help.html")
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(cg.help_html(aspect))
    return path


# ---------------------------------------------------------------- 構築
def build(root, v):
    cam = bfl.camera_of(root)
    if cam is None:
        raise ToolError(u"%s のカメラが見つかりません" % root.name)
    frame = bfl.build_frame(root, cam)
    mat = rt.flat_material(root.name + "_mat", v["color"], 1.0, owner=root)
    mesh = bpy.data.meshes.new(root.name + "_lines")
    mesh.materials.append(mat)
    rt.own(root, mesh)
    obj = bd.new_object(root, root.name + "_lines", mesh, parent=frame)
    obj[bfl.PART_KEY] = LINES_PART
    obj.hide_render = True        # レンダリングには写らない
    obj.show_in_front = True      # 物の手前に描く
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False


def guide_polylines(v, aspect):
    """線 (_frame の座標: 横は -1〜1、縦は ±1 / 縦横比)。"""
    return [[(2.0 * u - 1.0, (2.0 * w - 1.0) / aspect) for u, w in line]
            for _, line in cg.guide_lines(v, aspect)]


def ribbons(polylines, half):
    """折れ線を、太さ 2 × half の帯 (区間ごとに四角) にする。(頂点, 面)。"""
    verts, faces = [], []
    for line in polylines:
        for (x0, y0), (x1, y1) in zip(line, line[1:]):
            dx, dy = x1 - x0, y1 - y0
            n = (dx * dx + dy * dy) ** 0.5
            if n < 1e-12:
                continue
            nx, ny = -dy / n * half, dx / n * half
            b = len(verts)
            verts += [(x0 + nx, y0 + ny, 0.0), (x0 - nx, y0 - ny, 0.0),
                      (x1 - nx, y1 - ny, 0.0), (x1 + nx, y1 + ny, 0.0)]
            faces.append((b, b + 1, b + 2, b + 3))
    return verts, faces


def update(root, frame):
    obj = bfl.part(root, LINES_PART)
    if obj is None:
        return
    v = rt.read_params(root, mcg.KIND.stored_params())
    mats = obj.data.materials
    if len(mats) and mats[0] is not None:
        rt.set_material(mats[0], v["color"], 1.0)
    bfl.check_frame(root, bfl.camera_of(root), v["distance"])
    scene = bpy.context.scene
    aspect = bfl.render_aspect(scene)
    # 1 ピクセル = 2 / 横の解像度 (_frame の座標)。帯の半分の太さ = 太さ / 横の解像度
    half = v["line_width"] / max(scene.render.resolution_x, 1)
    verts, faces = ribbons(guide_polylines(v, aspect), half)
    mesh = obj.data
    mesh.clear_geometry()
    mesh.from_pydata(verts, [], faces)
    mesh.update()


bd.register_builder(mcg.EFFECT_TYPE, mcg.KIND.stored_params, mcg.KIND.live, build, update)
