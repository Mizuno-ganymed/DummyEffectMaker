# -*- coding: utf-8 -*-
"""構図ガイド (Blender 版)。カメラの画面に、構図の目安の線を重ねる。

    import composition_guide.blender as cgb
    cgb.register()      # 3D ビューのサイドバー (N キー) に「構図ガイド」タブが出る
    cgb.unregister()

Maya 版と同じ線 (lines.py)・同じ設定 (settings.py)。ほかのツールには依存しない。

    compGuide            線 (細い帯のメッシュ)。カメラの位置・向きに付く (Child Of。カメラの大きさは使わない)
設定はこのオブジェクトの composition_guide (サイドバーに出る。キーも打てる) で、変えるとすぐ反映される。
メッシュはカメラの座標で作る: カメラの前「カメラからの距離」の所の、画面の枠 (Camera.view_frame。
レンズ・センサーの合わせ方・シフト・縦横比込み) の中に線を置く。
線はレンダリングに写らず (レンダリングで隠す)、物の手前に描く (最前面)。
太さはレンダリングの解像度のピクセル (Maya 版の線の太さと同じ数)。

背景 (絵・動画・連番の絵) は、Blender のカメラの「背景画像」に 1 つ足す (カメラごとに 1 つ)。
設定はカメラのデータの composition_guide_background (不透明度・合わせ方・手前に重ねる・開始フレーム。
Maya 版と同じ名前・同じ意味 = background.py) で、変えるとその背景画像に書く。
背景画像はカメラビューにだけ出て、レンダリングには写らない (Blender の仕様)。
"""
from __future__ import absolute_import

import io
import os
import pathlib
import tempfile
import webbrowser

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix

from .. import __version__  # noqa: F401
from .. import background as bgs
from .. import lines as cg
from .. import settings as st

CATEGORY = u"構図ガイド"
OBJECT_NAME = "compGuide"
SIGNATURE_KEY = "compguide_signature"   # メッシュに持たせる「今の形を作った時の条件」(同じなら作り直さない)
HELP_FILE = "composition_guide_help.html"

# 選択肢の内部の名前 (英字)。並びは lines.py の GUIDES / DIAGONALS / CORNERS と同じ
GUIDE_IDS = ("THIRDS", "PHI", "DYNAMIC", "SPIRAL")
DIAGONAL_IDS = ("BOTH", "RISING", "FALLING")
CORNER_IDS = ("BOTTOM_RIGHT", "BOTTOM_LEFT", "TOP_RIGHT", "TOP_LEFT")
CHOICE_IDS = {"guide": GUIDE_IDS, "diagonals": DIAGONAL_IDS, "spiral_corner": CORNER_IDS}
FIT_IDS = ("FIT", "CROP", "STRETCH")    # 背景の合わせ方 (Blender の frame_method の名前)。並びは background.FITS と同じ

_launch = webbrowser.open   # テストでは差し替えて、ブラウザを開かない
_BUSY = [False]


def _items(name):
    s = st.BY_NAME[name]
    return [(i, label, "") for i, label in zip(CHOICE_IDS[name], s.choices)]


def _default_id(name):
    s = st.BY_NAME[name]
    return CHOICE_IDS[name][s.choices.index(s.default)]


# ---------------------------------------------------------------- 設定
def _on_setting(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object) and self.is_guide:
        update_guide(obj, context.scene if context else None)


def _float(name):
    s = st.BY_NAME[name]
    kw = dict(name=s.label, description=s.tooltip, default=s.default, precision=s.decimals,
              step=max(1, int(round(s.step * 100))), update=_on_setting)
    if s.minimum is not None:
        kw["min"] = s.minimum
    if s.maximum is not None:
        kw["max"] = s.maximum
    return bpy.props.FloatProperty(**kw)


def _enum(name):
    s = st.BY_NAME[name]
    return bpy.props.EnumProperty(name=s.label, description=s.tooltip, items=_items(name),
                                  default=_default_id(name), update=_on_setting)


class CompositionGuideSettings(bpy.types.PropertyGroup):
    """構図ガイドの設定 (線のオブジェクトに持たせる)。"""
    is_guide: bpy.props.BoolProperty(name=u"構図ガイド", default=False, options={"HIDDEN"})
    camera: bpy.props.PointerProperty(name=u"カメラ", type=bpy.types.Object,
                                      description=u"このガイドが付いているカメラ")
    guide: _enum("guide")
    diagonals: _enum("diagonals")
    spiral_corner: _enum("spiral_corner")
    spiral_squares: bpy.props.BoolProperty(name=st.BY_NAME["spiral_squares"].label,
                                           description=st.BY_NAME["spiral_squares"].tooltip,
                                           default=True, update=_on_setting)
    color: bpy.props.FloatVectorProperty(name=st.BY_NAME["color"].label, description=st.BY_NAME["color"].tooltip,
                                         subtype="COLOR", size=3, min=0.0, max=1.0,
                                         default=st.BY_NAME["color"].default, update=_on_setting)
    line_width: _float("line_width")
    distance: _float("distance")


def values_of(obj):
    """obj の設定 {名前: 値} (lines.py・Maya 版と同じ形。選択肢は日本語の名前)。"""
    pg = obj.composition_guide
    out = {}
    for s in st.SETTINGS:
        value = getattr(pg, s.name)
        if s.kind == "choice":
            value = s.choices[CHOICE_IDS[s.name].index(value)]
        elif s.kind == "color":
            value = tuple(value)
        out[s.name] = value
    return st.clean(out)


def set_values(obj, values):
    """設定を書く (values にある物だけ)。"""
    pg = obj.composition_guide
    for name, value in values.items():
        s = st.BY_NAME[name]
        value = s.clean(value)
        if s.kind == "choice":
            value = CHOICE_IDS[name][s.choices.index(value)]
        setattr(pg, name, value)


# ---------------------------------------------------------------- 探す
def is_guide(obj):
    return obj is not None and obj.type == "MESH" and obj.composition_guide.is_guide


def all_guides(scene=None):
    """構図ガイドのオブジェクト (scene を渡すと、そのシーンにある物だけ)。"""
    objs = scene.objects if scene is not None else bpy.data.objects
    return [o for o in objs if is_guide(o)]


def camera_of(obj):
    cam = obj.composition_guide.camera
    return cam if cam is not None and cam.type == "CAMERA" else None


def guides_of(cam):
    return [o for o in bpy.data.objects if is_guide(o) and o.composition_guide.camera == cam]


def choose_camera(context):
    """選択中のカメラ (アクティブが先) → シーンのカメラ → None。"""
    active = context.view_layer.objects.active
    if active is not None and active.type == "CAMERA" and active.select_get():
        return active
    for obj in context.selected_objects:
        if obj.type == "CAMERA":
            return obj
    return context.scene.camera


def target(context):
    """サイドバーに設定を出す相手。

    アクティブなガイド → 選択中のガイド・選択中のカメラのガイド → シーンのカメラのガイド →
    シーンに 1 つだけならそのガイド → None。
    """
    scene = context.scene
    active = context.view_layer.objects.active
    picked = [active] if active is not None and active.select_get() else []
    picked += [o for o in context.selected_objects if o not in picked]
    for obj in picked:
        if is_guide(obj):
            return obj
    for obj in picked:
        if obj.type == "CAMERA":
            found = [g for g in guides_of(obj) if g.name in scene.objects]
            if found:
                return found[0]
    if scene.camera is not None:
        found = [g for g in guides_of(scene.camera) if g.name in scene.objects]
        if found:
            return found[0]
    every = all_guides(scene)
    return every[0] if len(every) == 1 else None


# ---------------------------------------------------------------- 線の形
def screen_rect(cam, scene, distance):
    """カメラの座標での、カメラの前 distance の所の画面の枠 (左, 下, 右, 上)。

    Camera.view_frame (レンズ・センサーの合わせ方・シフト・解像度・ピクセルの縦横比込み) を、その距離に伸ばす。
    正投影のカメラは、距離で大きさが変わらない。
    """
    top_right, _, bottom_left, _ = cam.data.view_frame(scene=scene)
    k = 1.0
    if cam.data.type != "ORTHO":
        k = distance / max(-top_right.z, 1e-9)
    return (bottom_left.x * k, bottom_left.y * k, top_right.x * k, top_right.y * k)


def ribbons(polylines, half, z):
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
            verts += [(x0 + nx, y0 + ny, z), (x0 - nx, y0 - ny, z),
                      (x1 - nx, y1 - ny, z), (x1 + nx, y1 + ny, z)]
            faces.append((b, b + 1, b + 2, b + 3))
    return verts, faces


def guide_geometry(v, rect, resolution_x):
    """設定 v・画面の枠 rect (左, 下, 右, 上) → カメラの座標の (頂点, 面)。"""
    left, bottom, right, top = rect
    width, height = right - left, top - bottom
    aspect = width / max(height, 1e-12)
    polylines = [[(left + u * width, bottom + w * height) for u, w in line]
                 for _, line in cg.guide_lines(v, aspect)]
    half = v["line_width"] * width / max(resolution_x, 1) / 2.0   # 1 ピクセル = 横幅 / 横の解像度
    return ribbons(polylines, half, -v["distance"])


def _signature(v, rect, resolution_x):
    return repr((sorted((k, x) for k, x in v.items() if k != "color"),
                 tuple(round(x, 9) for x in rect), resolution_x))


def set_material(mat, color):
    nt = mat.node_tree
    nt.nodes["compguide_emission"].inputs["Color"].default_value = (color[0], color[1], color[2], 1.0)
    mat.diffuse_color = (color[0], color[1], color[2], 1.0)


def new_material(name, color):
    """光の影響を受けない色 (Emission) のマテリアル。"""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.name = "compguide_emission"
    nt.links.new(emit.outputs[0], out.inputs["Surface"])
    set_material(mat, color)
    return mat


def update_guide(obj, scene=None, force=False):
    """線を今の設定・カメラ・解像度の形にする (前と同じ条件なら何もしない)。作り直したら True。"""
    cam = camera_of(obj)
    if cam is None:
        return False
    scene = scene or bpy.context.scene
    v = values_of(obj)
    mats = obj.data.materials
    if len(mats) and mats[0] is not None:
        if tuple(round(c, 6) for c in mats[0].diffuse_color[:3]) != tuple(round(c, 6) for c in v["color"]):
            set_material(mats[0], v["color"])
    rect = screen_rect(cam, scene, v["distance"])
    res_x = scene.render.resolution_x
    signature = _signature(v, rect, res_x)
    mesh = obj.data
    if not force and mesh.get(SIGNATURE_KEY) == signature:
        return False
    busy = _BUSY[0]
    _BUSY[0] = True
    try:
        verts, faces = guide_geometry(v, rect, res_x)
        mesh.clear_geometry()
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        mesh[SIGNATURE_KEY] = signature
    finally:
        _BUSY[0] = busy
    return True


def update_all(scene=None):
    scene = scene or bpy.context.scene
    for obj in all_guides(scene):
        update_guide(obj, scene)


# ---------------------------------------------------------------- 作る・消す
def attach(context, cam, values=None):
    """cam に構図ガイドを付ける。(オブジェクト, 新しく作ったか) を返す。

    そのカメラにもう付いていれば、新しくは作らず、それを表示する (設定はそのまま)。
    """
    scene = context.scene
    existing = [g for g in guides_of(cam) if g.name in scene.objects]
    if existing:
        obj = existing[0]
        obj.hide_viewport = False
        obj.hide_set(False)
        return obj, False
    mesh = bpy.data.meshes.new(OBJECT_NAME)
    obj = bpy.data.objects.new(OBJECT_NAME, mesh)
    here = [c for c in cam.users_collection if c == scene.collection or c in scene.collection.children_recursive]
    (here[0] if here else scene.collection).objects.link(obj)
    v = st.clean(values)
    mesh.materials.append(new_material(obj.name + "_mat", v["color"]))
    con = obj.constraints.new("CHILD_OF")
    con.name = "compguide_followCamera"
    con.target = cam
    con.use_scale_x = con.use_scale_y = con.use_scale_z = False
    con.inverse_matrix = Matrix.Identity(4)
    obj.hide_render = True        # レンダリングには写らない
    obj.show_in_front = True      # 物の手前に描く
    obj.hide_select = True        # ビューで物を選ぶ時に邪魔にならないように (アウトライナーでは選べる)
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False
    pg = obj.composition_guide
    pg.camera = cam
    set_values(obj, v)
    pg.is_guide = True
    update_guide(obj, scene, force=True)
    return obj, True


def delete(objs):
    """構図ガイドを消す (メッシュ・マテリアルも)。消した数を返す。"""
    n = 0
    for obj in list(objs):
        if not is_guide(obj):
            continue
        mesh = obj.data
        mats = [m for m in mesh.materials if m is not None]
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        for mat in mats:
            if mat.users == 0:
                bpy.data.materials.remove(mat)
        n += 1
    return n


def write_help(aspect, values=None, folder=None):
    """使い方のページ (図は今の画面の縦横比) を一時フォルダに書く。パスを返す。"""
    path = os.path.join(folder or tempfile.gettempdir(), HELP_FILE)
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(cg.help_html(aspect, values))
    return path


def render_aspect(scene):
    """画面の縦横比 (横 / 縦。ピクセルの縦横比込み)。"""
    r = scene.render
    return max((r.resolution_x * r.pixel_aspect_x) / max(r.resolution_y * r.pixel_aspect_y, 1e-6), 0.001)


# ---------------------------------------------------------------- 背景 (絵・動画)
def _on_background(self, context):
    data = self.id_data
    if isinstance(data, bpy.types.Camera):
        _apply_background(data)


class CompositionGuideBackground(bpy.types.PropertyGroup):
    """カメラの背景の設定 (カメラのデータに持たせる)。image / clip は、このツールが足した背景画像の印。"""
    image: bpy.props.PointerProperty(name=u"絵", type=bpy.types.Image)
    clip: bpy.props.PointerProperty(name=u"動画", type=bpy.types.MovieClip)
    seq_first: bpy.props.IntProperty(name=u"連番の最初の番号", default=1, options={"HIDDEN"})
    seq_count: bpy.props.IntProperty(name=u"連番の枚数", default=1, options={"HIDDEN"})
    opacity: bpy.props.FloatProperty(name=bgs.BY_NAME["opacity"].label, description=bgs.BY_NAME["opacity"].tooltip,
                                     default=100.0, min=0.0, max=100.0, precision=0, subtype="PERCENTAGE",
                                     options=set(), update=_on_background)
    fit: bpy.props.EnumProperty(name=bgs.BY_NAME["fit"].label, description=bgs.BY_NAME["fit"].tooltip,
                                items=[(i, label, "") for i, label in zip(FIT_IDS, bgs.FITS)],
                                default=FIT_IDS[0], options=set(), update=_on_background)
    front: bpy.props.BoolProperty(name=bgs.BY_NAME["front"].label, description=bgs.BY_NAME["front"].tooltip,
                                  default=False, options=set(), update=_on_background)
    start_frame: bpy.props.IntProperty(name=bgs.BY_NAME["start_frame"].label,
                                       description=bgs.BY_NAME["start_frame"].tooltip,
                                       default=1, options=set(), update=_on_background)


def _background_entry(data):
    """カメラのデータ data の背景画像のうち、このツールが足した物 (無ければ None)。"""
    pg = data.composition_guide_background
    for entry in data.background_images:
        if pg.clip is not None and entry.source == "MOVIE_CLIP" and entry.clip == pg.clip:
            return entry
        if pg.image is not None and entry.source == "IMAGE" and entry.image == pg.image:
            return entry
    return None


def background_entry(cam):
    """カメラ cam に貼ってある背景 (Blender の背景画像。無ければ None)。"""
    return _background_entry(cam.data) if cam is not None and cam.type == "CAMERA" else None


def background_cameras(scene=None):
    """背景を貼ってあるカメラ (scene を渡すと、そのシーンにある物だけ)。"""
    objs = scene.objects if scene is not None else bpy.data.objects
    return [o for o in objs if o.type == "CAMERA" and background_entry(o) is not None]


def background_values(cam):
    """cam の背景の設定 {名前: 値} (background.py・Maya 版と同じ形)。"""
    pg = cam.data.composition_guide_background
    return bgs.clean(dict(opacity=pg.opacity, fit=bgs.FITS[FIT_IDS.index(pg.fit)], front=pg.front,
                          start_frame=pg.start_frame))


def set_background_values(cam, values):
    """背景の設定を書く (values にある物だけ)。すぐ背景に反映される。"""
    pg = cam.data.composition_guide_background
    for name, value in values.items():
        s = bgs.BY_NAME[name]
        value = s.clean(value)
        if name == "fit":
            value = FIT_IDS[bgs.FITS.index(value)]
        elif name == "start_frame":
            value = int(round(value))
        setattr(pg, name, value)


def background_info(cam):
    """cam の背景の中身: file / kind / sequence / count。背景が無ければ None。"""
    entry = background_entry(cam)
    if entry is None:
        return None
    pg = cam.data.composition_guide_background
    if entry.source == "MOVIE_CLIP":
        return dict(file=bpy.path.abspath(entry.clip.filepath), kind=bgs.KIND_MOVIE, sequence=False,
                    animated=True, count=entry.clip.frame_duration)
    image = entry.image
    sequence = image.source == "SEQUENCE"
    movie = image.source == "MOVIE"
    return dict(file=bpy.path.abspath(image.filepath), kind=bgs.KIND_MOVIE if movie else bgs.KIND_IMAGE,
                sequence=sequence, animated=sequence or movie,
                count=pg.seq_count if sequence else (image.frame_duration if movie else 1))


def _apply_background(data):
    """設定 (composition_guide_background) を、背景画像に書く。"""
    entry = _background_entry(data)
    if entry is None:
        return
    pg = data.composition_guide_background
    entry.alpha = min(max(pg.opacity / 100.0, 0.0), 1.0)
    entry.frame_method = pg.fit
    entry.display_depth = "FRONT" if pg.front else "BACK"
    if entry.source == "MOVIE_CLIP":
        if entry.clip.frame_start != pg.start_frame:
            entry.clip.frame_start = pg.start_frame
        return
    image = entry.image
    if image.source in ("SEQUENCE", "MOVIE"):
        user = entry.image_user
        user.frame_start = pg.start_frame
        user.frame_duration = max(pg.seq_count if image.source == "SEQUENCE" else image.frame_duration, 1)
        user.frame_offset = (pg.seq_first - 1) if image.source == "SEQUENCE" else 0
        user.use_auto_refresh = True


def _drop_background(data):
    """このツールが足した背景画像を外す (絵・動画のデータは、ほかで使っていなければ消す)。外したら True。"""
    entry = _background_entry(data)
    pg = data.composition_guide_background
    image, clip = pg.image, pg.clip
    pg.image = None
    pg.clip = None
    if entry is None:
        return False
    entry.image = None      # 先に外す (背景画像を消すだけでは、絵・動画の「使っている数」が減らない)
    entry.clip = None
    data.background_images.remove(entry)
    if image is not None and image.users == 0:
        bpy.data.images.remove(image)
    if clip is not None and clip.users == 0:
        bpy.data.movieclips.remove(clip)
    return True


def set_background(cam, path, values=None, sequence=False):
    """カメラ cam の背景に、絵・連番の絵・動画 path を貼る。(背景画像, 新しく作ったか) を返す。

    もう背景があれば、絵だけ入れ替える (設定はそのまま)。values は新しく作る時の設定。
    sequence: True なら path を連番の絵の 1 枚として読む。使えないファイルは ValueError。
    """
    kind = bgs.kind_of(path)
    if kind is None:
        raise ValueError(u"この種類のファイルは貼れません: %s" % os.path.basename(path or u""))
    if not os.path.isfile(path):
        raise ValueError(u"ファイルがありません: %s" % path)
    found = None
    if sequence:
        found = bgs.sequence_of(path) if kind == bgs.KIND_IMAGE else None
        if not found:
            raise ValueError(u"連番の絵ではありません (同じ名前で番号の違う絵が 2 枚以上必要です): %s"
                             % os.path.basename(path))
        path = found["first"]
    data = cam.data
    pg = data.composition_guide_background
    created = _background_entry(data) is None
    if created:
        set_background_values(cam, bgs.clean(values))
    else:
        _drop_background(data)
    entry = data.background_images.new()
    if kind == bgs.KIND_MOVIE:
        clip = bpy.data.movieclips.load(path)      # 毎回新しく読む (このツールの背景だけが使うデータにする)
        entry.source = "MOVIE_CLIP"
        entry.clip = clip
        pg.clip = clip
    else:
        image = bpy.data.images.load(path)         # 毎回新しく読む (使う人が貼った同じ絵と取り違えない)
        if found:
            image.source = "SEQUENCE"
        entry.source = "IMAGE"
        entry.image = image
        pg.image = image
    pg.seq_first = found["start"] if found else 1
    pg.seq_count = found["count"] if found else 1
    data.show_background_images = True
    _apply_background(data)
    return entry, created


def remove_background(cams):
    """カメラの背景を外す。外した数を返す。"""
    return sum(1 for cam in list(cams) if cam.type == "CAMERA" and _drop_background(cam.data))


# ---------------------------------------------------------------- オペレーター
class COMPGUIDE_OT_attach(bpy.types.Operator):
    bl_idname = "compguide.attach"
    bl_label = u"カメラに付ける"
    bl_description = (u"カメラの画面に、構図の目安の線を重ねます。カメラを選んで押してください "
                      u"(未選択ならシーンのカメラ)。線はレンダリングには写りません")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        cam = choose_camera(context)
        if cam is None or cam.type != "CAMERA":
            self.report({"ERROR"}, u"カメラがありません。カメラを選ぶか、シーンのカメラを決めてください")
            return {"CANCELLED"}
        obj, created = attach(context, cam)
        if created:
            self.report({"INFO"}, u"%s をカメラ %s に付けました" % (obj.name, cam.name))
        else:
            self.report({"INFO"}, u"カメラ %s にはもう付いています (%s)" % (cam.name, obj.name))
        return {"FINISHED"}


class COMPGUIDE_OT_delete(bpy.types.Operator):
    bl_idname = "compguide.delete"
    bl_label = u"削除"
    bl_description = u"構図ガイドを消します"
    bl_options = {"REGISTER", "UNDO"}

    everything: bpy.props.BoolProperty(name=u"すべて", default=False,
                                       description=u"シーンの構図ガイドを全部消す")

    def execute(self, context):
        if self.everything:
            objs = all_guides(context.scene)
        else:
            obj = target(context)
            objs = [obj] if obj is not None else []
        if not objs:
            self.report({"ERROR"}, u"消す構図ガイドがありません")
            return {"CANCELLED"}
        n = delete(objs)
        self.report({"INFO"}, u"構図ガイドを %d 個消しました" % n)
        return {"FINISHED"}


class COMPGUIDE_OT_help(bpy.types.Operator):
    bl_idname = "compguide.help"
    bl_label = u"使い方"
    bl_description = u"それぞれの構図ガイドの使い方を、図と一緒にブラウザで表示します"

    def execute(self, context):
        obj = target(context)
        path = write_help(render_aspect(context.scene), values_of(obj) if obj is not None else None)
        _launch(pathlib.Path(path).as_uri())
        self.report({"INFO"}, u"使い方: %s" % path)
        return {"FINISHED"}


class COMPGUIDE_OT_background_set(bpy.types.Operator):
    bl_idname = "compguide.background_set"
    bl_label = u"絵・動画を選んで貼る"
    bl_description = (u"カメラの背景に、絵や動画 (mp4 など) を貼ります。カメラを選んで押してください "
                      u"(未選択ならシーンのカメラ)。もう貼ってあるカメラでは、絵が入れ替わります")
    bl_options = {"REGISTER", "UNDO"}

    filepath: bpy.props.StringProperty(name=u"ファイル", subtype="FILE_PATH")
    sequence: bpy.props.BoolProperty(name=u"連番の絵として読む", default=False,
                                     description=u"番号の付いた絵 (name.0001.png など) を、フレームに合わせて進める")
    filter_image: bpy.props.BoolProperty(default=True, options={"HIDDEN"})
    filter_movie: bpy.props.BoolProperty(default=True, options={"HIDDEN"})
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})

    def invoke(self, context, event):
        cam = choose_camera(context)
        if cam is None or cam.type != "CAMERA":
            self.report({"ERROR"}, u"カメラがありません。カメラを選ぶか、シーンのカメラを決めてください")
            return {"CANCELLED"}
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        cam = choose_camera(context)
        if cam is None or cam.type != "CAMERA":
            self.report({"ERROR"}, u"カメラがありません。カメラを選ぶか、シーンのカメラを決めてください")
            return {"CANCELLED"}
        path = bpy.path.abspath(self.filepath)
        try:
            _, created = set_background(cam, path, sequence=self.sequence)
        except (ValueError, RuntimeError) as e:
            self.report({"ERROR"}, u"%s" % e)
            return {"CANCELLED"}
        name = os.path.basename(path)
        if created:
            self.report({"INFO"}, u"カメラ %s の背景に %s を貼りました" % (cam.name, name))
        else:
            self.report({"INFO"}, u"カメラ %s の背景を %s に入れ替えました" % (cam.name, name))
        return {"FINISHED"}


class COMPGUIDE_OT_background_remove(bpy.types.Operator):
    bl_idname = "compguide.background_remove"
    bl_label = u"外す"
    bl_description = u"カメラの背景を外します (絵・動画のファイルは消しません)"
    bl_options = {"REGISTER", "UNDO"}

    everything: bpy.props.BoolProperty(name=u"すべて", default=False,
                                       description=u"シーンのカメラの背景を全部外す")

    def execute(self, context):
        if self.everything:
            cams = background_cameras(context.scene)
        else:
            cam = choose_camera(context)
            cams = [cam] if cam is not None and background_entry(cam) is not None else []
        if not cams:
            self.report({"ERROR"}, u"外す背景がありません")
            return {"CANCELLED"}
        n = remove_background(cams)
        self.report({"INFO"}, u"背景を %d 個外しました" % n)
        return {"FINISHED"}


# ---------------------------------------------------------------- サイドバー
class COMPGUIDE_PT_main(bpy.types.Panel):
    bl_idname = "COMPGUIDE_PT_main"
    bl_label = u"構図ガイド"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    def draw(self, context):
        layout = self.layout
        layout.operator(COMPGUIDE_OT_attach.bl_idname, icon="CAMERA_DATA")
        obj = target(context)
        count = len(all_guides(context.scene))
        if obj is None:
            col = layout.column(align=True)
            if count:
                col.label(text=u"ガイドの付いたカメラを選んでください", icon="INFO")
                col.label(text=u"(%d 個あります)" % count)
            else:
                col.label(text=u"カメラを選んで", icon="INFO")
                col.label(text=u"「カメラに付ける」を押してください")
        else:
            pg = obj.composition_guide
            cam = camera_of(obj)
            box = layout.box()
            box.label(text=u"%s (カメラ: %s)" % (obj.name, cam.name if cam else u"見つかりません"),
                      icon="OUTLINER_OB_CAMERA")
            col = box.column()
            col.prop(pg, "guide")
            sub = col.column()
            sub.enabled = pg.guide == "DYNAMIC"
            sub.prop(pg, "diagonals")
            sub = col.column()
            sub.enabled = pg.guide == "SPIRAL"
            sub.prop(pg, "spiral_corner")
            sub.prop(pg, "spiral_squares")
            col.prop(pg, "color")
            col.prop(pg, "line_width")
            col.prop(pg, "distance")
            row = box.row(align=True)
            row.prop(obj, "hide_viewport", text=u"隠す", toggle=True, icon="HIDE_OFF")
            row.operator(COMPGUIDE_OT_delete.bl_idname, icon="TRASH").everything = False
        row = layout.row(align=True)
        row.operator(COMPGUIDE_OT_help.bl_idname, icon="HELP")
        sub = row.row(align=True)
        sub.enabled = count > 0
        sub.operator(COMPGUIDE_OT_delete.bl_idname, text=u"すべて削除").everything = True


class COMPGUIDE_PT_background(bpy.types.Panel):
    bl_idname = "COMPGUIDE_PT_background"
    bl_label = u"背景 (絵・動画)"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_parent_id = "COMPGUIDE_PT_main"

    def draw(self, context):
        layout = self.layout
        cam = choose_camera(context)
        count = len(background_cameras(context.scene))
        if cam is None or cam.type != "CAMERA":
            col = layout.column(align=True)
            col.label(text=u"カメラを選ぶか、", icon="INFO")
            col.label(text=u"シーンのカメラを決めてください")
        else:
            entry = background_entry(cam)
            layout.label(text=u"カメラ: %s" % cam.name, icon="OUTLINER_OB_CAMERA")
            layout.operator(COMPGUIDE_OT_background_set.bl_idname, icon="FILE_IMAGE",
                            text=u"絵・動画を入れ替える" if entry is not None else u"絵・動画を選んで貼る")
            if entry is not None:
                pg = cam.data.composition_guide_background
                info = background_info(cam)
                box = layout.box()
                name = os.path.basename(info["file"])
                if info["animated"]:
                    name = u"%s (%d フレーム)" % (name, info["count"])
                box.label(text=name, icon="FILE_MOVIE" if info["animated"] else "IMAGE_DATA")
                col = box.column()
                col.prop(pg, "opacity", slider=True)
                col.prop(pg, "fit")
                col.prop(pg, "front")
                sub = col.column()
                sub.enabled = info["animated"]
                sub.prop(pg, "start_frame")
                row = box.row(align=True)
                row.prop(entry, "show_background_image", text=u"表示", toggle=True)
                row.operator(COMPGUIDE_OT_background_remove.bl_idname, icon="X").everything = False
                col = box.column(align=True)
                col.label(text=u"カメラビュー (テンキー 0) で見えます。", icon="INFO")
                col.label(text=u"レンダリングには写りません。")
        row = layout.row()
        row.enabled = count > 0
        row.operator(COMPGUIDE_OT_background_remove.bl_idname, text=u"すべて外す").everything = True


# ---------------------------------------------------------------- 毎フレーム・変更の時の更新
def _rendering():
    try:
        return bpy.app.is_job_running("RENDER")
    except Exception:
        return False


@persistent
def _compguide_on_frame(scene, depsgraph=None):
    """フレームが変わった時 (キーを打った設定・レンズ)。レンダリング中は触らない (写らない物なので要らない)。"""
    if _BUSY[0] or _rendering():
        return
    update_all(scene)


@persistent
def _compguide_on_depsgraph(scene, depsgraph=None):
    """カメラ・解像度などを変えた時。条件が同じなら何もしないので、自分の変更で呼ばれ続けることはない。"""
    if _BUSY[0] or _rendering():
        return
    update_all(scene)


_HANDLERS = (("frame_change_post", _compguide_on_frame), ("depsgraph_update_post", _compguide_on_depsgraph))
_CLASSES = (CompositionGuideSettings, CompositionGuideBackground, COMPGUIDE_OT_attach, COMPGUIDE_OT_delete,
            COMPGUIDE_OT_help, COMPGUIDE_OT_background_set, COMPGUIDE_OT_background_remove,
            COMPGUIDE_PT_main, COMPGUIDE_PT_background)
_REGISTERED = [False]


def _remove_handlers():
    for list_name, fn in _HANDLERS:
        lst = getattr(bpy.app.handlers, list_name)
        for h in [h for h in lst if getattr(h, "__name__", "") == fn.__name__]:
            lst.remove(h)


def register():
    if _REGISTERED[0]:
        unregister()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.composition_guide = bpy.props.PointerProperty(type=CompositionGuideSettings)
    bpy.types.Camera.composition_guide_background = bpy.props.PointerProperty(type=CompositionGuideBackground)
    _remove_handlers()
    for list_name, fn in _HANDLERS:
        getattr(bpy.app.handlers, list_name).append(fn)
    _REGISTERED[0] = True


def unregister():
    _remove_handlers()
    if hasattr(bpy.types.Object, "composition_guide"):
        del bpy.types.Object.composition_guide
    if hasattr(bpy.types.Camera, "composition_guide_background"):
        del bpy.types.Camera.composition_guide_background
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
    _REGISTERED[0] = False
