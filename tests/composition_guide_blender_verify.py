# -*- coding: utf-8 -*-
"""構図ガイド (独立したツール) の Blender 版の検証 (Blender を画面なしで動かす)。

    blender -b --factory-startup --python tests/composition_guide_blender_verify.py

線の位置・設定の反映・サイドバーの相手・削除を確かめる。Dummy Effect Maker を読み込まずに動くことも確かめる。
カメラの背景 (絵・連番の絵・動画) も確かめる。絵は一時フォルダに作る (動画は tests/data/clip.mp4)。
"""
import math
import os
import shutil
import sys
import tempfile
import traceback

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import bpy  # noqa: E402
from bpy_extras.object_utils import world_to_camera_view  # noqa: E402
from mathutils import Vector  # noqa: E402

import composition_guide.blender as cgb  # noqa: E402
from composition_guide import background as bgs, lines as cg, settings as st  # noqa: E402

RESULTS = []
TMP = tempfile.mkdtemp(prefix="cg_blender_")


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


def near(a, b, tol=1e-4):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def new_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    cgb.register()
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 60
    return scene


def add_camera(name="shotCam", loc=(3, -12, 2), rot=(math.radians(80), 0, math.radians(15)), scene_camera=True):
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    bpy.context.scene.collection.objects.link(cam)
    cam.location, cam.rotation_euler = loc, rot
    if scene_camera:
        bpy.context.scene.camera = cam
    return cam


def select(*objs):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0] if objs else None


def op_fails(fn, **kw):
    """オペレーターが取り消しで終わる (画面なしでは、エラーの報告が例外になる)。"""
    try:
        return fn(**kw) == {"CANCELLED"}
    except RuntimeError:
        return True


def segments_on_screen(obj, cam):
    """線 (帯の四角ごと) の両端の、画面の (u, v)。"""
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    mw = obj.matrix_world
    vs = [mw @ v.co for v in obj.data.vertices]
    out = []
    for k in range(0, len(vs), 4):
        a = world_to_camera_view(scene, cam, (vs[k] + vs[k + 1]) / 2)
        b = world_to_camera_view(scene, cam, (vs[k + 2] + vs[k + 3]) / 2)
        out.append(((round(a.x, 3), round(a.y, 3)), (round(b.x, 3), round(b.y, 3))))
    return sorted(out)


def expected(v, aspect):
    out = []
    for _, line in cg.guide_lines(st.clean(v), aspect):
        for p, q in zip(line, line[1:]):
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) > 1e-12:
                out.append(((round(p[0], 3), round(p[1], 3)), (round(q[0], 3), round(q[1], 3))))
    return sorted(out)


def matches(obj, cam, v):
    got = segments_on_screen(obj, cam)
    exp = expected(v, cgb.render_aspect(bpy.context.scene))
    return len(got) == len(exp) and all(near(a[0] + a[1], b[0] + b[1], 2e-3) for a, b in zip(got, exp))


@section
def b01_register():
    new_scene()
    check(u"登録: サイドバーの「構図ガイド」タブ・オペレーター・オブジェクトの設定",
          hasattr(bpy.types, "COMPGUIDE_PT_main") and bpy.types.COMPGUIDE_PT_main.bl_category == u"構図ガイド"
          and all(hasattr(bpy.ops.compguide, n) for n in ("attach", "delete", "help"))
          and hasattr(bpy.types.Object, "composition_guide"))
    props = cgb.CompositionGuideSettings.bl_rna.properties
    check(u"登録: 設定の名前・選択肢・既定値は settings.py と同じ",
          all(props[s.name].name == s.label for s in st.SETTINGS)
          and [i.name for i in props["guide"].enum_items] == cg.GUIDES
          and [i.name for i in props["diagonals"].enum_items] == cg.DIAGONALS
          and [i.name for i in props["spiral_corner"].enum_items] == cg.CORNERS
          and props["line_width"].hard_min == 1.0 and props["line_width"].hard_max == 10.0
          and abs(props["distance"].default - 1.0) < 1e-9)
    loaded = sorted(m for m in sys.modules if m.split(".")[0] == "dummy_effect_maker")
    check(u"独立: Dummy Effect Maker を読み込んでいない", not loaded, str(loaded[:3]))


@section
def b02_attach():
    """カメラに付ける: 写らない・手前に描く・カメラに付く。同じカメラに 2 つは作らない。"""
    scene = new_scene()
    check(u"付ける: カメラが無ければエラー", op_fails(bpy.ops.compguide.attach) and not cgb.all_guides())
    cam = add_camera()
    select(cam)
    res = bpy.ops.compguide.attach()
    obj = bpy.data.objects.get("compGuide")
    check(u"付ける: 選んだカメラに compGuide ができる", res == {"FINISHED"} and obj is not None
          and cgb.is_guide(obj) and cgb.camera_of(obj) == cam and cgb.guides_of(cam) == [obj])
    con = obj.constraints[0]
    check(u"付ける: レンダリングに写らず、手前に描く。ビューでは選ばれない。カメラの位置・向きに付く (大きさは使わない)",
          obj.hide_render and obj.show_in_front and obj.hide_select and con.type == "CHILD_OF" and con.target == cam
          and not (con.use_scale_x or con.use_scale_y or con.use_scale_z))
    got = cgb.values_of(obj)
    check(u"付ける: 既定の設定で作られる", dict(got, color=0) == dict(st.defaults(), color=0)
          and near(got["color"], st.defaults()["color"]), str(got))
    check(u"付ける: 3 分割の線が画面に重なる", matches(obj, cam, dict(guide=cg.GUIDE_THIRDS))
          and len(obj.data.polygons) == 4)
    select(cam)
    bpy.ops.compguide.attach()
    check(u"付ける: 同じカメラにもう 1 回押しても増えない", cgb.all_guides() == [obj])
    obj.hide_viewport = True
    bpy.ops.compguide.attach()
    check(u"付ける: 隠してあったら表示する", not obj.hide_viewport)
    cam2 = add_camera("otherCam", loc=(0, -5, 1), scene_camera=False)
    select()
    bpy.ops.compguide.attach()
    check(u"付ける: 何も選んでいなければシーンのカメラ (もう付いているので増えない)", cgb.all_guides() == [obj])
    select(cam2)
    bpy.ops.compguide.attach()
    obj2 = cgb.guides_of(cam2)[0]
    check(u"付ける: 別のカメラには別のガイド", len(cgb.all_guides()) == 2 and obj2 != obj
          and obj2.data != obj.data and obj2.data.materials[0] != obj.data.materials[0], obj2.name)
    assert scene


@section
def b03_line_positions():
    """選んだガイドの線が、カメラの画面の lines.py の位置に来る (切り替え・縦横比・カメラの種類込み)。"""
    scene = new_scene()
    cam = add_camera()
    cam.data.lens = 35.0
    obj, _ = cgb.attach(bpy.context, cam)
    bad, n = [], 0
    for res in ((1920, 1080), (1000, 1000), (1080, 1350)):
        scene.render.resolution_x, scene.render.resolution_y = res
        for guide in cg.GUIDES:
            for diag in cg.DIAGONALS:
                for corner in cg.CORNERS:
                    for squares in (True, False):
                        v = dict(guide=guide, diagonals=diag, spiral_corner=corner, spiral_squares=squares)
                        cgb.set_values(obj, v)
                        cgb.update_guide(obj, scene)   # 解像度を変えた分 (画面があれば自動)
                        n += 1
                        if not matches(obj, cam, v):
                            bad.append((res, v))
    check(u"線: 4 つのガイド・対角線・渦の中心・区切り・縦横比で線の位置が合う", not bad and n == 288, str(bad[:2]))
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    v = dict(guide=cg.GUIDE_DYNAMIC, diagonals=cg.DIAGONAL_BOTH)
    cgb.set_values(obj, v)
    results = {}
    # 普通のカメラ: 距離 d の所の横幅の半分は d × センサーの横幅 / (2 × レンズ) (Camera.view_frame を使わない確かめ)
    cgb.set_values(obj, dict(distance=4.0))
    xs = [p.co.x for p in obj.data.vertices]
    zs = [p.co.z for p in obj.data.vertices]
    hw = 4.0 * cam.data.sensor_width / (2.0 * cam.data.lens)
    lw = cgb.values_of(obj)["line_width"] * 2 * hw / 1920
    check(u"線: カメラの前「カメラからの距離」の所に、画面の横幅いっぱい (レンズ・センサーの式と同じ)",
          abs(max(xs) - hw) < lw and abs(min(xs) + hw) < lw and near(zs, [-4.0] * len(zs), 1e-6),
          str((max(xs), hw)))
    cgb.set_values(obj, dict(distance=1.0))
    for label, setup in (
            (u"センサーを縦に合わせる", lambda: setattr(cam.data, "sensor_fit", "VERTICAL")),
            (u"シフト", lambda: (setattr(cam.data, "shift_x", 0.2), setattr(cam.data, "shift_y", -0.1))),
            (u"縦長の画面", lambda: (setattr(scene.render, "resolution_x", 1080),
                                  setattr(scene.render, "resolution_y", 1920))),
            (u"ピクセルの縦横比", lambda: setattr(scene.render, "pixel_aspect_x", 2.0)),
            (u"正投影", lambda: (setattr(cam.data, "type", "ORTHO"), setattr(cam.data, "ortho_scale", 7.0))),
            (u"カメラの大きさ 0.01", lambda: (setattr(cam.data, "type", "PERSP"), setattr(cam, "scale", (0.01,) * 3))),
    ):
        setup()
        bpy.context.view_layer.update()
        cgb.update_guide(obj, scene)
        results[label] = matches(obj, cam, v)
    check(u"線: センサーの合わせ方・シフト・縦長・ピクセルの縦横比・正投影・カメラの大きさが違っても画面に重なる",
          all(results.values()), str(results))
    bpy.context.view_layer.update()
    d = (obj.matrix_world @ obj.data.vertices[0].co - cam.matrix_world.translation).dot(
        cam.matrix_world.to_quaternion() @ Vector((0, 0, -1)))
    check(u"線: カメラの大きさが 0.01 でも、距離はシーンの長さ (1.0。ニアクリップの手前に入らない)",
          abs(d - 1.0) < 1e-4, str(d))


@section
def b04_live_settings():
    """太さ・色・距離はすぐ反映。キーを打った設定・レンズは、フレームを変えた時に反映。"""
    scene = new_scene()
    cam = add_camera()
    obj, _ = cgb.attach(bpy.context, cam)
    pg = obj.composition_guide
    pg.line_width = 4.0
    v0, v1 = obj.data.vertices[0].co, obj.data.vertices[1].co
    rect = cgb.screen_rect(cam, scene, 1.0)
    px = (rect[2] - rect[0]) / scene.render.resolution_x
    check(u"設定: 線の太さ (ピクセル)", abs((v0 - v1).length - 4.0 * px) < 1e-7, str(((v0 - v1).length, 4 * px)))
    pg.color = (1.0, 0.0, 0.0)
    mat = obj.data.materials[0]
    check(u"設定: 色", near(mat.diffuse_color[:3], (1.0, 0.0, 0.0))
          and near(mat.node_tree.nodes["compguide_emission"].inputs["Color"].default_value[:3], (1.0, 0.0, 0.0)))
    pg.guide = "SPIRAL"
    pg.spiral_corner = "TOP_LEFT"
    pg.spiral_squares = False
    check(u"設定: サイドバーで変えると、すぐ線が変わる (黄金螺旋・左上・区切りなし)",
          matches(obj, cam, dict(guide=cg.GUIDE_SPIRAL, spiral_corner=cg.CORNERS[3], spiral_squares=False)))
    pg.line_width = 99.0
    pg.distance = -1.0
    check(u"設定: 範囲の外の値は範囲に収める", pg.line_width == 10.0 and abs(pg.distance - 0.001) < 1e-7)
    pg.distance = 1.0
    sig = obj.data[cgb.SIGNATURE_KEY]
    check(u"設定: 条件が同じなら作り直さない (変えた時だけ作り直す)",
          cgb.update_guide(obj, scene) is False and obj.data[cgb.SIGNATURE_KEY] == sig)
    # キー
    pg.guide = "THIRDS"
    obj.keyframe_insert("composition_guide.guide", frame=1)
    pg.guide = "PHI"
    obj.keyframe_insert("composition_guide.guide", frame=10)
    scene.frame_set(1)
    at1 = matches(obj, cam, dict(guide=cg.GUIDE_THIRDS))
    scene.frame_set(10)
    at10 = matches(obj, cam, dict(guide=cg.GUIDE_PHI))
    check(u"設定: ガイドにキーを打って切り替えられる (フレームを変えると線が変わる)", at1 and at10, str((at1, at10)))
    obj.animation_data_clear()
    cam.data.lens = 24.0
    cam.data.keyframe_insert("lens", frame=1)
    cam.data.lens = 120.0
    cam.data.keyframe_insert("lens", frame=20)
    scene.frame_set(1)
    wide = max(p.co.x for p in obj.data.vertices)
    ok1 = matches(obj, cam, dict(guide=cg.GUIDE_PHI))
    scene.frame_set(20)
    tele = max(p.co.x for p in obj.data.vertices)
    ok2 = matches(obj, cam, dict(guide=cg.GUIDE_PHI))
    check(u"設定: レンズにキーがあっても、フレームごとに画面に重なる", ok1 and ok2 and wide > tele * 4, str((wide, tele)))
    cam.data.animation_data_clear()
    # 解像度・カメラを変えた時 (フレームはそのまま): 変更の知らせで作り直す
    scene.render.resolution_y = 1000
    cam.data.lens = 50.0
    bpy.context.view_layer.update()
    auto = matches(obj, cam, dict(guide=cg.GUIDE_PHI))
    cgb.update_all(scene)
    check(u"設定: 解像度・レンズを変えても画面に重なる (画面なしでは知らせが来ないことがあるので、読み直してから見る)",
          matches(obj, cam, dict(guide=cg.GUIDE_PHI)), u"知らせだけで直った: %s" % auto)


@section
def b05_target_and_delete():
    """サイドバーの相手と、削除。"""
    scene = new_scene()
    ctx = bpy.context
    check(u"相手: ガイドが無ければ None", cgb.target(ctx) is None)
    cam = add_camera()
    cam2 = add_camera("otherCam", loc=(0, -5, 1), scene_camera=False)
    cam3 = add_camera("thirdCam", loc=(0, -8, 1), scene_camera=False)
    obj, _ = cgb.attach(ctx, cam)
    select()
    check(u"相手: 何も選んでいなければ、シーンのカメラのガイド", cgb.target(ctx) == obj)
    obj2, _ = cgb.attach(ctx, cam2, dict(guide=cg.GUIDE_SPIRAL))
    select(cam2)
    check(u"相手: カメラを選ぶと、そのカメラのガイド", cgb.target(ctx) == obj2
          and cgb.values_of(obj2)["guide"] == cg.GUIDE_SPIRAL)
    select(cam3)
    check(u"相手: ガイドの無いカメラを選んだ時は、シーンのカメラのガイド", cgb.target(ctx) == obj)
    scene.camera = cam3
    select()
    check(u"相手: 決められない時 (2 つあって、選択もシーンのカメラも関係ない) は None", cgb.target(ctx) is None)
    obj2.hide_select = False
    select(obj2)
    check(u"相手: ガイドそのものを選んでもよい", cgb.target(ctx) == obj2)
    obj2.hide_select = True
    # 使い方 (ブラウザは開かない)
    opened = []
    orig = cgb._launch
    cgb._launch = opened.append
    orig_tmp = tempfile.tempdir
    tempfile.tempdir = TMP
    try:
        res = bpy.ops.compguide.help()
    finally:
        cgb._launch = orig
        tempfile.tempdir = orig_tmp
    path = os.path.join(TMP, cgb.HELP_FILE)
    text = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
    check(u"使い方: 4 つのガイドの図と説明のページを書いて、ブラウザで開く",
          res == {"FINISHED"} and len(opened) == 1 and opened[0].startswith("file:///")
          and opened[0].endswith(cgb.HELP_FILE) and all(g in text for g in cg.GUIDES) and text.count("<svg") == 4,
          str(opened))
    # 削除
    names = (obj2.name, obj2.data.name, obj2.data.materials[0].name)
    select(cam2)
    res = bpy.ops.compguide.delete(everything=False)
    check(u"削除: 相手だけ消える (メッシュ・マテリアルも。カメラとほかのガイドは残る)",
          res == {"FINISHED"} and names[0] not in bpy.data.objects and names[1] not in bpy.data.meshes
          and names[2] not in bpy.data.materials and cgb.all_guides() == [obj] and "otherCam" in bpy.data.objects)
    select(cam3)
    check(u"削除: 相手が決まらない時… ここでは 1 つだけなのでそれが相手", cgb.target(ctx) == obj)
    cgb.attach(ctx, cam2)
    res = bpy.ops.compguide.delete(everything=True)
    check(u"削除:「すべて削除」で全部消える (カメラは残る)",
          res == {"FINISHED"} and not cgb.all_guides() and not [m for m in bpy.data.meshes if m.name.startswith("compGuide")]
          and not [m for m in bpy.data.materials if m.name.startswith("compGuide")]
          and all(n in bpy.data.objects for n in ("shotCam", "otherCam", "thirdCam")))
    check(u"削除: 消す物が無ければエラー", op_fails(bpy.ops.compguide.delete, everything=True))


@section
def b06_save_and_unregister():
    """保存して開き直しても動く。無効にすると外れる。"""
    scene = new_scene()
    cam = add_camera()
    obj, _ = cgb.attach(bpy.context, cam, dict(guide=cg.GUIDE_DYNAMIC, line_width=3.0))
    path = os.path.join(TMP, "guide.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.open_mainfile(filepath=path)
    scene = bpy.context.scene
    obj, cam = bpy.data.objects["compGuide"], bpy.data.objects["shotCam"]
    scene.render.resolution_x, scene.render.resolution_y = 1000, 1000
    scene.frame_set(2)
    check(u"保存: 開き直しても、設定とカメラが残っていて、線が合う (フレームを変えた時に作り直す)",
          cgb.is_guide(obj) and cgb.camera_of(obj) == cam and cgb.values_of(obj)["line_width"] == 3.0
          and matches(obj, cam, dict(guide=cg.GUIDE_DYNAMIC)))
    names = [h.__name__ for h in bpy.app.handlers.frame_change_post + bpy.app.handlers.depsgraph_update_post]
    cgb.register()   # 2 回登録しても増えない
    again = [h.__name__ for h in bpy.app.handlers.frame_change_post + bpy.app.handlers.depsgraph_update_post]
    check(u"登録: 2 回登録しても、更新の処理は 1 つずつ",
          sorted(n for n in again if n.startswith("_compguide")) == ["_compguide_on_depsgraph", "_compguide_on_frame"]
          and len(names) == len(again), str(again))
    cgb.unregister()
    left = [h.__name__ for h in bpy.app.handlers.frame_change_post + bpy.app.handlers.depsgraph_update_post
            if h.__name__.startswith("_compguide")]
    check(u"無効にすると外れる (タブ・オペレーター・更新の処理)",
          not hasattr(bpy.types, "COMPGUIDE_PT_main") and not hasattr(bpy.types.Object, "composition_guide")
          and not left, str(left))
    cgb.register()


def make_image(path, width, height, color=(0.8, 0.2, 0.1, 1.0)):
    """テスト用の絵を作る (一時フォルダに)。"""
    image = bpy.data.images.new("cg_test_image", width, height)
    image.pixels = list(color) * (width * height)
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return path


def media():
    """テスト用の絵 (16:9 と縦長)・連番の絵 (plate.0003〜0007)・動画 (tests/data/clip.mp4) 。"""
    folder = tempfile.mkdtemp(prefix="media_", dir=TMP)
    out = dict(folder=folder, still=make_image(os.path.join(folder, "still.png"), 64, 36),
               tall=make_image(os.path.join(folder, "tall.png"), 30, 60, (0.1, 0.6, 0.3, 1.0)),
               text=os.path.join(folder, "notes.txt"),
               movie=os.path.join(REPO, "tests", "data", "clip.mp4"))
    for n in range(3, 8):
        make_image(os.path.join(folder, "plate.%04d.png" % n), 64, 36, (n / 8.0, 0.3, 0.3, 1.0))
    out["plate"] = os.path.join(folder, "plate.0005.png")
    with open(out["text"], "w") as f:
        f.write("x")
    return out


def same_file(a, b):
    return os.path.normcase(os.path.normpath(bpy.path.abspath(a))) == os.path.normcase(os.path.normpath(b))


def raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


@section
def b07_background():
    """背景: カメラの背景画像に絵・連番・動画を貼る。設定はすぐ反映。入れ替え・外す。"""
    new_scene()
    m = media()
    cam = add_camera()
    check(u"背景: カメラのデータに設定がある。サイドバーに「背景」の欄がある",
          hasattr(bpy.types.Camera, "composition_guide_background") and hasattr(bpy.types, "COMPGUIDE_PT_background")
          and bpy.types.COMPGUIDE_PT_background.bl_parent_id == "COMPGUIDE_PT_main"
          and cgb.background_entry(cam) is None and cgb.background_info(cam) is None and not cgb.background_cameras())
    # 使う人が自分で足した背景画像は触らない
    own_image = bpy.data.images.load(m["tall"])
    own = cam.data.background_images.new()
    own.image = own_image
    own.alpha = 0.9
    images_before = len(bpy.data.images)
    entry, created = cgb.set_background(cam, m["still"], dict(opacity=40, fit=bgs.FIT_COVER))
    check(u"背景: 絵を貼ると、カメラの背景画像が 1 つ増えて表示される (作る時の設定が入る)",
          created and len(cam.data.background_images) == 2 and cam.data.show_background_images
          and entry.source == "IMAGE" and same_file(entry.image.filepath, m["still"])
          and abs(entry.alpha - 0.4) < 1e-6 and entry.frame_method == "CROP" and entry.display_depth == "BACK"
          and cgb.background_cameras(bpy.context.scene) == [cam])
    got, info = cgb.background_values(cam), cgb.background_info(cam)
    check(u"背景: 設定は Maya 版と同じ名前・同じ形で読める",
          got == bgs.clean(dict(opacity=40, fit=bgs.FIT_COVER)) and info["kind"] == bgs.KIND_IMAGE
          and not info["sequence"] and not info["animated"] and info["count"] == 1 and same_file(info["file"], m["still"]),
          str((got, info)))
    # 設定はすぐ反映
    pg = cam.data.composition_guide_background
    pg.opacity = 75.0
    pg.fit = "STRETCH"
    pg.front = True
    by_prop = abs(entry.alpha - 0.75) < 1e-6 and entry.frame_method == "STRETCH" and entry.display_depth == "FRONT"
    cgb.set_background_values(cam, dict(opacity=20, fit=bgs.FIT_CONTAIN, front=False))
    check(u"背景: 不透明度・合わせ方・手前に重ねる は、変えるとすぐ背景画像に書かれる (サイドバーでも、関数でも)",
          by_prop and abs(entry.alpha - 0.2) < 1e-6 and entry.frame_method == "FIT" and entry.display_depth == "BACK"
          and abs(own.alpha - 0.9) < 1e-6)
    check(u"背景: 合わせ方の並びは Maya 版と同じ (全体を入れる = FIT、画面を埋める = CROP、引き伸ばす = STRETCH)",
          [bgs.FITS[cgb.FIT_IDS.index(i)] for i in ("FIT", "CROP", "STRETCH")]
          == [bgs.FIT_CONTAIN, bgs.FIT_COVER, bgs.FIT_STRETCH])
    # 入れ替え
    entry, created = cgb.set_background(cam, m["tall"], dict(opacity=99))
    check(u"背景: もう貼ってあるカメラに貼ると、絵だけ入れ替わる (設定はそのまま。背景画像・絵のデータは増えない)",
          not created and len(cam.data.background_images) == 2 and same_file(entry.image.filepath, m["tall"])
          and cgb.background_values(cam)["opacity"] == 20.0 and abs(entry.alpha - 0.2) < 1e-6
          and len(bpy.data.images) == images_before + 1 and entry.image != own_image
          and cgb.background_entry(cam) == entry, str(len(bpy.data.images)))
    # 連番の絵
    entry, _ = cgb.set_background(cam, m["plate"], sequence=True)
    info = cgb.background_info(cam)
    user = entry.image_user
    check(u"連番: 番号の付いた絵を連番として貼る (5 枚。最初の番号 3 から。フレーム 1 から進む)",
          entry.image.source == "SEQUENCE" and info["sequence"] and info["animated"] and info["count"] == 5
          and same_file(info["file"], os.path.join(m["folder"], "plate.0003.png"))
          and user.frame_duration == 5 and user.frame_offset == 2 and user.frame_start == 1 and user.use_auto_refresh,
          str((info, user.frame_duration, user.frame_offset, user.frame_start)))
    cgb.set_background_values(cam, dict(start_frame=12))
    check(u"連番:「開始フレーム」で出し始めをずらせる", user.frame_start == 12 and cgb.background_values(cam)["start_frame"] == 12.0)
    # 動画
    entry, _ = cgb.set_background(cam, m["movie"])
    info = cgb.background_info(cam)
    check(u"動画: mp4 をそのまま読む (10 フレーム)。開始フレームは前の設定のまま",
          entry.source == "MOVIE_CLIP" and entry.clip is not None and entry.clip.frame_duration == 10
          and tuple(entry.clip.size) == (320, 180) and info["kind"] == bgs.KIND_MOVIE and info["animated"]
          and info["count"] == 10 and entry.clip.frame_start == 12 and len(cam.data.background_images) == 2
          and len(bpy.data.images) == images_before, str(info))
    cgb.set_background_values(cam, dict(start_frame=3, opacity=55))
    check(u"動画: 設定はすぐ反映", entry.clip.frame_start == 3 and abs(entry.alpha - 0.55) < 1e-6)
    # 使えないファイル
    check(u"背景: 無いファイル・絵でないファイル・連番でない絵を連番として、はエラー (背景はそのまま)",
          raises_value_error(lambda: cgb.set_background(cam, os.path.join(m["folder"], "none.png")))
          and raises_value_error(lambda: cgb.set_background(cam, m["text"]))
          and raises_value_error(lambda: cgb.set_background(cam, m["still"], sequence=True))
          and raises_value_error(lambda: cgb.set_background(cam, m["movie"], sequence=True))
          and cgb.background_entry(cam) is not None and cgb.background_entry(cam).source == "MOVIE_CLIP")
    # 外す
    n = cgb.remove_background([cam])
    check(u"背景: 外すと、このツールが足した背景画像だけ消える (使う人の物は残る。動画のデータも残さない)",
          n == 1 and cgb.background_entry(cam) is None and len(cam.data.background_images) == 1
          and cam.data.background_images[0].image == own_image and not bpy.data.movieclips
          and cgb.remove_background([cam]) == 0)
    # 構図ガイドと一緒に
    guide, _ = cgb.attach(bpy.context, cam)
    cgb.set_background(cam, m["still"])
    cgb.delete([guide])
    kept = cgb.background_entry(cam) is not None
    guide, _ = cgb.attach(bpy.context, cam)
    cgb.remove_background([cam])
    check(u"背景: 構図ガイドと同じカメラで使える。片方を消しても、もう片方は残る",
          kept and cgb.all_guides() == [guide] and cgb.background_entry(cam) is None)


@section
def b08_background_operators():
    """背景のオペレーター (サイドバーのボタン): 選んだカメラに貼る・外す・すべて外す。保存して開き直す。"""
    scene = new_scene()
    m = media()
    cam = add_camera()
    cam2 = add_camera("otherCam", scene_camera=False)
    select()
    r = bpy.ops.compguide.background_set(filepath=m["still"])
    check(u"オペレーター: 何も選んでいなければ、シーンのカメラに貼る",
          r == {"FINISHED"} and cgb.background_entry(cam) is not None and cgb.background_entry(cam2) is None)
    select(cam2)
    r = bpy.ops.compguide.background_set(filepath=m["plate"], sequence=True)
    check(u"オペレーター: 選んだカメラに貼る (「連番の絵として読む」付き)",
          r == {"FINISHED"} and cgb.background_info(cam2)["sequence"] and cgb.background_info(cam2)["count"] == 5
          and len(cgb.background_cameras(scene)) == 2)
    check(u"オペレーター: 貼れないファイルは取り消し (背景はそのまま)",
          op_fails(bpy.ops.compguide.background_set, filepath=m["text"])
          and op_fails(bpy.ops.compguide.background_set, filepath=m["still"], sequence=True)
          and cgb.background_info(cam2)["sequence"])
    # 保存して開き直す
    cgb.set_background_values(cam2, dict(opacity=35, fit=bgs.FIT_COVER))
    path = os.path.join(TMP, "background.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.open_mainfile(filepath=path)
    scene = bpy.context.scene
    cam, cam2 = bpy.data.objects["shotCam"], bpy.data.objects["otherCam"]
    entry = cgb.background_entry(cam2)
    cgb.set_background_values(cam2, dict(opacity=60))
    check(u"保存: 開き直しても、背景と設定が残っていて、変えると反映される",
          entry is not None and cgb.background_values(cam2)["fit"] == bgs.FIT_COVER and entry.frame_method == "CROP"
          and abs(entry.alpha - 0.6) < 1e-6 and cgb.background_info(cam2)["sequence"]
          and cgb.background_entry(cam) is not None)
    select(cam2)
    r = bpy.ops.compguide.background_remove()
    check(u"オペレーター:「外す」は選んだカメラの背景だけ",
          r == {"FINISHED"} and cgb.background_entry(cam2) is None and cgb.background_entry(cam) is not None
          and op_fails(bpy.ops.compguide.background_remove))
    cgb.set_background(cam2, m["tall"])
    r = bpy.ops.compguide.background_remove(everything=True)
    check(u"オペレーター:「すべて外す」で全部外れる。もう無ければ取り消し",
          r == {"FINISHED"} and not cgb.background_cameras(scene) and not cam.data.background_images
          and op_fails(bpy.ops.compguide.background_remove, everything=True))
    scene.camera = None
    select()
    check(u"オペレーター: カメラが無ければ取り消し", op_fails(bpy.ops.compguide.background_set, filepath=m["still"]))
    cgb.unregister()
    check(u"無効にすると、背景の設定・欄・オペレーターも外れる",
          not hasattr(bpy.types.Camera, "composition_guide_background")
          and not hasattr(bpy.types, "COMPGUIDE_PT_background"))
    cgb.register()


for fn in (b01_register, b02_attach, b03_line_positions, b04_live_settings, b05_target_and_delete,
           b06_save_and_unregister, b07_background, b08_background_operators):
    fn()
fails = [r for r in RESULTS if not r[1]]
print("\nSUMMARY: %d passed, %d failed" % (len(RESULTS) - len(fails), len(fails)))
for name, _, detail in fails:
    print("  FAIL:", name, detail)
sys.stdout.flush()
shutil.rmtree(TMP, ignore_errors=True)   # テストが作った一時フォルダ
os._exit(1 if fails else 0)
