# -*- coding: utf-8 -*-
"""Dummy Effect Maker のショット (JSON + モデル) を、Unreal Engine に読み込む。レベルシーケンスまで作る。

使い方 (Unreal Engine 5 のエディタ):
    1. 読み込み先のレベルを開いておく
    2. メニューの「ツール → Python スクリプトを実行...」で、このファイル (書き出し先の import_DFX_to_unreal.py) を選ぶ
       (同じフォルダのショットを読み込む。2 つ以上あれば、選ぶ画面が出る)
    出力ログの「Cmd」を「Python」に変えて、次のように打ってもよい:
        "D:/shots/import_DFX_to_unreal.py" "D:/shots/cut010.json"

できる物 (コンテンツ ブラウザの /Game/DummyEffectMaker/<ショットの名前>/):
    GC_<エフェクト>     形と動き (ジオメトリ キャッシュ)。一緒に書き出したモデル (キャラクター・背景など) も同じ
    MI_<マテリアル>     色・不透明度・テクスチャ (親は /Game/DummyEffectMaker/M_DummyEffect = ライティングなし・半透明、
                       ずっと不透明な物は M_DummyEffectOpaque。全体の明るさは、親の Brightness で変えられる)
    T_<テクスチャ>
    LS_<ショット>       レベルシーケンス (エフェクトごとのジオメトリ キャッシュのトラック、色・不透明度のキー、カメラ)
  レベルには、エフェクトごとのアクタとカメラを置く (アウトライナのフォルダ DummyEffectMaker/<ショットの名前>)。

同じショットをもう一度読み込むと、上の物を作り直す (レベルシーケンスの中も作り直すので、手を加える時は
別のシーケンスにサブシーケンスとして入れて使う)。

必要なプラグイン (どれも Unreal Engine に入っている): Python Editor Script Plugin、Sequencer Scripting、
Alembic Importer、Geometry Cache。

このファイルは単独で動く (dummy_effect_maker を読み込まない)。形式は docs/exchange_format.md。
"""
from __future__ import absolute_import

import io
import json
import math
import os
import re
import shutil
import sys

try:
    import unreal
except ImportError:      # Unreal Engine の外 (単体テスト) では、計算だけ使える
    unreal = None

FORMAT_NAME = "DummyEffectMakerShot"
FORMAT_VERSION = 1
CONTENT_ROOT = "/Game/DummyEffectMaker"
PARENT_MATERIAL = "M_DummyEffect"                # 半透明
OPAQUE_MATERIAL = "M_DummyEffectOpaque"          # 不透明 (奥行きを書くので、前後の重なりが正しく出る)
DEFAULT_CAMERAS = ("persp", "top", "front", "side", "back", "bottom", "left")     # Maya に最初からあるカメラ
ACTOR_TAG = "DummyEffectMaker"
OUTLINER_FOLDER = "DummyEffectMaker"
UNIT_TO_CM = {"mm": 0.1, "cm": 1.0, "m": 100.0, "km": 100000.0, "in": 2.54, "ft": 30.48, "yd": 91.44,
              "mi": 160934.4}
# マテリアルのパラメータの名前 (親マテリアルと、シーケンサーのキーで共通)
P_COLOR, P_OPACITY, P_TEXTURE, P_UV_SCALE, P_UV_OFFSET = "Color", "Opacity", "Texture", "UVScale", "UVOffset"
P_SHADE, P_SHADE_MIX, P_TOON_START, P_TOON_END = "ShadeColor", "ShadeMix", "ToonStart", "ToonEnd"   # アニメ調の 2 色
P_BRIGHTNESS = "Brightness"       # 全体の明るさ (読み込みでは触らない。レベルの露出に合わせて、親マテリアルで変える)


# 使うクラスと、それが入っているプラグイン (無ければ、プラグインが有効になっていない)
REQUIRED = (("EditorAssetLibrary", u"Editor Scripting Utilities"),
            ("AbcImportSettings", u"Alembic Importer"), ("GeometryCacheActor", u"Geometry Cache"),
            ("MovieSceneGeometryCacheTrack", u"Geometry Cache"),
            ("LevelSequenceEditorBlueprintLibrary", u"Sequencer Scripting"),
            ("MovieSceneSequenceExtensions", u"Sequencer Scripting"))


class ImportError_(Exception):
    """読み込めない時 (メッセージをそのまま見せる)。"""


# ================================================================ 計算 (Unreal Engine に依存しない)
def read_shot(path):
    try:
        with io.open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (IOError, OSError, ValueError) as e:
        raise ImportError_(u"読み込めません: %s" % e)
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise ImportError_(u"Dummy Effect Maker のショットのファイルではありません: %s" % path)
    if data.get("version", 0) > FORMAT_VERSION:
        raise ImportError_(u"新しい形式のファイルです (形式 %s。このスクリプトは %d まで)。"
                           u"新しい import_DFX_to_unreal.py を使ってください" % (data.get("version"), FORMAT_VERSION))
    return data


def find_shots(folder):
    """folder の中のショットのファイル (名前の順)。"""
    found = []
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            read_shot(path)
        except ImportError_:
            continue
        found.append(path)
    return found


def asset_name(text):
    """コンテンツ ブラウザで使える名前 (英数字と _ だけ)。"""
    name = re.sub(r"[^0-9A-Za-z_]", "_", text).strip("_")
    return name or "unnamed"


def frame_range(shot):
    """(最初のフレーム, 最後のフレーム)。整数。"""
    time = shot.get("time", {})
    return int(round(time.get("start", 1))), int(round(time.get("end", 1)))


def frame_rate(fps):
    """fps → (分子, 分母)。23.976 などは 1001 で割る形にする。"""
    for base in (24, 30, 48, 60, 120):
        if abs(fps - base * 1000.0 / 1001.0) < 0.01:
            return base * 1000, 1001
    if abs(fps - round(fps)) < 1e-6:
        return int(round(fps)), 1
    return int(round(fps * 1000)), 1000


def track_frames(track, start, end):
    """キーを打つフレームの一覧。動かないトラックは最初のフレームだけ。"""
    if track.get("static", True):
        return [start]
    return [int(round(f)) for f in track["frames"]]


def track_value(track, key, index):
    """トラックの index 番目の値 (動かないトラックはいつも同じ値)。"""
    return track[key] if track.get("static", True) else track[key][index]


def track_varies(track, key, eps=1e-6):
    """トラックの key の値が、途中で変わるか。"""
    if track.get("static", True) or key not in track:
        return False
    values = track[key]
    first = values[0]
    for v in values:
        if isinstance(first, (list, tuple)):
            if any(abs(a - b) > eps for a, b in zip(v, first)):
                return True
        elif abs(v - first) > eps:
            return True
    return False


def to_unreal_point(p):
    """共通の空間 (右手系・Z が上・メートル) → Unreal (左手系・Z が上・センチ)。"""
    return (p[0] * 100.0, -p[1] * 100.0, p[2] * 100.0)


def to_unreal_vector(v):
    return (v[0], -v[1], v[2])


def rotate(q, v):
    """四元数 (x, y, z, w) でベクトルを回す。"""
    x, y, z, w = q
    vx, vy, vz = v
    tx, ty, tz = 2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty), vy + w * ty + (z * tx - x * tz), vz + w * tz + (x * ty - y * tx))


def camera_axes(q):
    """カメラの向き (共通の空間の四元数。ローカル -Z が前、+Y が上) → Unreal での (前, 上) のベクトル。"""
    return to_unreal_vector(rotate(q, (0.0, 0.0, -1.0))), to_unreal_vector(rotate(q, (0.0, 1.0, 0.0)))


def uv_transform(repeat, offset):
    """Maya の place2dTexture の (繰り返し, オフセット) → Unreal の UV に掛ける値と足す値。

    Unreal に読み込んだ UV は V が逆 (v' = 1 - v) なので、V のオフセットは 1 - 繰り返し - オフセット になる。
    """
    ru, rv = repeat
    ou, ov = offset
    return (ru, rv), (ou, 1.0 - rv - ov)


def unwrap_angles(values):
    """角度 (度) の並びを、前のフレームから 180 度より大きく飛ばないように直す。"""
    out = []
    for v in values:
        if out:
            prev = out[-1]
            v = v - 360.0 * round((v - prev) / 360.0)
        out.append(v)
    return out


def near_clip_cm(camera, default=10.0, minimum=0.1):
    """カメラの手前のクリップ (メートル) → Unreal に設定する値 (センチ)。既定 (10cm) 以上なら None (変えない)。"""
    clip = camera.get("clip") or []
    if not clip:
        return None
    near = float(clip[0]) * 100.0
    if near >= default:
        return None
    return max(near, minimum)


def toon_range(toon, sharp=0.01):
    """アニメ調の塗り分けの (始まり, 終わり)。くっきり (始まり = 終わり) の時は、境目をはさんで sharp の幅にする。"""
    low, high = [float(v) for v in (toon or {}).get("range", (0.45, 0.45))[:2]]
    if high - low < sharp:
        middle = (low + high) / 2.0
        low, high = middle - sharp / 2.0, middle + sharp / 2.0
    return low, high


def missing_plugins(module):
    """module (unreal) に無いクラスから、有効になっていないプラグインの名前を出す (重複なし)。"""
    names = []
    for attribute, plugin in REQUIRED:
        if not hasattr(module, attribute) and plugin not in names:
            names.append(plugin)
    return names


def cut_camera_index(cameras):
    """カメラ カットに使うカメラの番号。Maya に最初からあるカメラ (persp など) より、作ったカメラを優先する。"""
    if not cameras:
        return None
    for i, camera in enumerate(cameras):
        if camera.get("name", "").split("|")[-1].split(":")[-1] not in DEFAULT_CAMERAS:
            return i
    return 0


def unit_scale(models):
    """Alembic の長さの単位 → センチへの倍率。"""
    return UNIT_TO_CM.get((models or {}).get("linear_unit", "cm"), 1.0)


def is_ascii(text):
    try:
        text.encode("ascii")
    except UnicodeError:
        return False
    return True


def ascii_temp_dir():
    """英数字だけのパスの一時フォルダ。作れなければ ImportError_。"""
    import tempfile
    base = tempfile.gettempdir()
    candidates = [base]
    if os.name == "nt":
        try:    # Windows の短い名前 (8.3 形式) なら、ユーザー名が日本語でも英数字になる
            import ctypes
            buf = ctypes.create_unicode_buffer(1024)
            if ctypes.windll.kernel32.GetShortPathNameW(base, buf, 1024):
                candidates.append(buf.value)
        except Exception:
            pass
    for folder in candidates:
        if is_ascii(folder) and os.path.isdir(folder):
            return tempfile.mkdtemp(prefix="dfx_abc_", dir=folder)
    raise ImportError_(u"Alembic は、日本語などの入ったフォルダから読めません。"
                       u"ショットのフォルダを、英数字だけの場所に移してください")


def describe(shot):
    """読み込む物の数 (確認の文に使う)。(モデルのあるエフェクト, エフェクト以外のモデル, カメラ)。"""
    effects = [e for e in shot.get("effects", []) if e.get("model")]
    objects = [o for o in shot.get("objects", []) if o.get("model")]
    return len(effects), len(objects), len(shot.get("cameras", []))


# ================================================================ Unreal Engine
def log(message):
    if unreal:
        unreal.log(u"[DummyEffectMaker] %s" % message)
    else:
        print(message)


def warn(message):
    if unreal:
        unreal.log_warning(u"[DummyEffectMaker] %s" % message)
    else:
        print(message)


def _tools():
    return unreal.AssetToolsHelpers.get_asset_tools()


def _import_file(filename, destination, name, options=None):
    task = unreal.AssetImportTask()
    task.filename = filename
    task.destination_path = destination
    task.destination_name = name
    task.automated = True
    task.replace_existing = True
    task.save = True
    if options is not None:
        task.options = options
    _tools().import_asset_tasks([task])
    paths = list(task.imported_object_paths)
    if not paths:
        raise ImportError_(u"読み込めません: %s" % filename)
    return unreal.load_asset(paths[0])


def ensure_parent_material(content_root=CONTENT_ROOT, opaque=False):
    """親マテリアル (ライティングなし・両面。色 × テクスチャ。半透明の方は、不透明度 × テクスチャの透明度)。

    opaque が真なら不透明の方。すでにあれば、それを使う (手で直した物を上書きしない)。
    """
    name = OPAQUE_MATERIAL if opaque else PARENT_MATERIAL
    path = "%s/%s" % (content_root, name)
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.load_asset(path)
    mat = _tools().create_asset(name, content_root, unreal.Material, unreal.MaterialFactoryNew())
    mat.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_UNLIT)
    mat.set_editor_property("blend_mode", unreal.BlendMode.BLEND_OPAQUE if opaque
                            else unreal.BlendMode.BLEND_TRANSLUCENT)
    mat.set_editor_property("two_sided", True)
    mat.set_editor_property("used_with_geometry_cache", True)
    lib = unreal.MaterialEditingLibrary

    def node(cls, x, y):
        return lib.create_material_expression(mat, cls, x, y)

    def link(source, target, pin, output=""):
        lib.connect_material_expressions(source, output, target, pin)

    def vector(name, value, x, y):
        e = node(unreal.MaterialExpressionVectorParameter, x, y)
        e.set_editor_property("parameter_name", name)
        e.set_editor_property("default_value", unreal.LinearColor(*value))
        return e

    def scalar(name, value, x, y):
        e = node(unreal.MaterialExpressionScalarParameter, x, y)
        e.set_editor_property("parameter_name", name)
        e.set_editor_property("default_value", value)
        return e

    def op(cls, a, b, x, y, pins=("A", "B")):
        e = node(cls, x, y)
        link(a, e, pins[0])
        link(b, e, pins[1])
        return e

    # テクスチャ: UV = TexCoord × UVScale + UVOffset
    scale_rg = node(unreal.MaterialExpressionComponentMask, -1650, 300)
    offset_rg = node(unreal.MaterialExpressionComponentMask, -1650, 550)
    for mask, source in ((scale_rg, vector(P_UV_SCALE, (1.0, 1.0, 0.0, 0.0), -1900, 300)),
                         (offset_rg, vector(P_UV_OFFSET, (0.0, 0.0, 0.0, 0.0), -1900, 550))):
        for channel, on in (("r", True), ("g", True), ("b", False), ("a", False)):
            mask.set_editor_property(channel, on)
        link(source, mask, "")
    uv = op(unreal.MaterialExpressionMultiply, node(unreal.MaterialExpressionTextureCoordinate, -1650, 100),
            scale_rg, -1450, 200)
    uv = op(unreal.MaterialExpressionAdd, uv, offset_rg, -1300, 300)
    tex = node(unreal.MaterialExpressionTextureSampleParameter2D, -1150, 300)
    tex.set_editor_property("parameter_name", P_TEXTURE)
    white = unreal.load_asset("/Engine/EngineResources/WhiteSquareTexture")
    if white:
        tex.set_editor_property("texture", white)
    link(uv, tex, "UVs")

    # アニメ調の 2 色: 見る向き (法線とカメラの向きの内積) が ToonStart〜ToonEnd より小さい所を ShadeColor にする
    # (Maya の samplerInfo.facingRatio → ramp と同じ。ShadeMix が 0 なら塗り分けない)
    facing = op(unreal.MaterialExpressionDotProduct, node(unreal.MaterialExpressionVertexNormalWS, -1900, -700),
                node(unreal.MaterialExpressionCameraVectorWS, -1900, -550), -1650, -650)
    absolute = node(unreal.MaterialExpressionAbs, -1500, -650)
    link(facing, absolute, "")
    start = scalar(P_TOON_START, 0.45, -1500, -500)
    end = scalar(P_TOON_END, 0.45, -1500, -400)
    width = op(unreal.MaterialExpressionSubtract, end, start, -1300, -450)
    floor_ = node(unreal.MaterialExpressionConstant, -1300, -330)
    floor_.set_editor_property("r", 0.01)
    width = op(unreal.MaterialExpressionMax, width, floor_, -1150, -420)
    ramp = op(unreal.MaterialExpressionDivide, op(unreal.MaterialExpressionSubtract, absolute, start, -1300, -650),
              width, -1000, -600)
    lit = node(unreal.MaterialExpressionSaturate, -850, -600)
    link(ramp, lit, "")
    shaded = node(unreal.MaterialExpressionOneMinus, -700, -600)
    link(lit, shaded, "")
    amount = op(unreal.MaterialExpressionMultiply, shaded, scalar(P_SHADE_MIX, 0.0, -850, -450), -550, -550)
    base = node(unreal.MaterialExpressionLinearInterpolate, -350, -300)
    link(vector(P_COLOR, (1.0, 1.0, 1.0, 1.0), -850, -300), base, "A")
    link(vector(P_SHADE, (1.0, 1.0, 1.0, 1.0), -850, -100), base, "B")
    link(amount, base, "Alpha")

    out_color = node(unreal.MaterialExpressionMultiply, -150, -100)
    link(base, out_color, "A")
    link(tex, out_color, "B", "RGB")
    out_color = op(unreal.MaterialExpressionMultiply, out_color, scalar(P_BRIGHTNESS, 1.0, -150, 100), 50, -50)
    lib.connect_material_property(out_color, "", unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    if not opaque:
        out_opacity = node(unreal.MaterialExpressionMultiply, -150, 400)
        link(scalar(P_OPACITY, 1.0, -850, 450), out_opacity, "A")
        link(tex, out_opacity, "B", "A")
        lib.connect_material_property(out_opacity, "", unreal.MaterialProperty.MP_OPACITY)
    lib.recompile_material(mat)
    unreal.EditorAssetLibrary.save_loaded_asset(mat)
    return mat


def import_cache(abc_path, destination, name, start, end, models):
    """Alembic → ジオメトリ キャッシュ (トラックは 1 つにまとめる。マテリアルの枠はフェースセットの名前)。"""
    s = unreal.AbcImportSettings()
    s.import_type = unreal.AlembicImportType.GEOMETRY_CACHE
    conv = s.conversion_settings
    conv.preset = unreal.AbcConversionPreset.CUSTOM
    conv.flip_u = False
    conv.flip_v = True
    k = unit_scale(models)
    conv.scale = unreal.Vector(k, -k, k)
    # Maya の Y が上 → Unreal の Z が上 (X のまわりに 90 度)。Z が上のシーンは回さない
    conv.rotation = unreal.Vector(0.0 if (models or {}).get("up_axis") == "z" else 90.0, 0.0, 0.0)
    s.conversion_settings = conv
    cache = s.geometry_cache_settings
    cache.flatten_tracks = True
    s.geometry_cache_settings = cache
    mats = s.material_settings
    mats.create_materials = False
    mats.find_materials = False
    s.material_settings = mats
    sampling = s.sampling_settings
    sampling.sampling_type = unreal.AlembicSamplingType.PER_FRAME
    sampling.frame_start = start
    sampling.frame_end = end
    sampling.skip_empty = False
    s.sampling_settings = sampling
    # Alembic は、日本語などの入ったパスから読めない。その時は英数字だけの一時フォルダにコピーして読む
    work = None if is_ascii(abc_path) else ascii_temp_dir()
    try:
        source = abc_path
        if work:
            source = os.path.join(work, os.path.basename(abc_path))
            shutil.copyfile(abc_path, source)
        asset = _import_file(source, destination, name, s)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    if not isinstance(asset, unreal.GeometryCache):
        raise ImportError_(u"ジオメトリ キャッシュとして読み込めません: %s" % abc_path)
    return asset


def import_texture(path, destination, name):
    return _import_file(path, destination, name)


def make_material(material, destination, name, parents, textures, shot_folder, start):
    """マテリアル インスタンスを作る (値は最初のフレーム)。戻り値 (インスタンス, track)。

    parents は (半透明の親, 不透明の親)。JSON の "opaque" が真なら不透明の方を使う。
    """
    parent = parents[1] if material.get("opaque") else parents[0]
    full = "%s/%s" % (destination, name)
    if unreal.EditorAssetLibrary.does_asset_exist(full):
        instance = unreal.load_asset(full)
    else:
        instance = _tools().create_asset(name, destination, unreal.MaterialInstanceConstant,
                                         unreal.MaterialInstanceConstantFactoryNew())
    lib = unreal.MaterialEditingLibrary
    lib.clear_all_material_instance_parameters(instance)     # 前に読み込んだ時の値 (テクスチャなど) を残さない
    lib.set_material_instance_parent(instance, parent)
    track = material.get("track") or {"static": True, "color": [1, 1, 1], "opacity": 1.0,
                                      "uv_repeat": [1, 1], "uv_offset": [0, 0]}
    r, g, b = track_value(track, "color", 0)
    lib.set_material_instance_vector_parameter_value(instance, P_COLOR, unreal.LinearColor(r, g, b, 1.0))
    lib.set_material_instance_scalar_parameter_value(instance, P_OPACITY, float(track_value(track, "opacity", 0)))
    toon = material.get("toon")
    if toon and "shade_color" in track:
        r, g, b = track_value(track, "shade_color", 0)
        low, high = toon_range(toon)
        lib.set_material_instance_vector_parameter_value(instance, P_SHADE, unreal.LinearColor(r, g, b, 1.0))
        lib.set_material_instance_scalar_parameter_value(instance, P_SHADE_MIX, 1.0)
        lib.set_material_instance_scalar_parameter_value(instance, P_TOON_START, low)
        lib.set_material_instance_scalar_parameter_value(instance, P_TOON_END, high)
    scale, offset = uv_transform(track_value(track, "uv_repeat", 0), track_value(track, "uv_offset", 0))
    lib.set_material_instance_vector_parameter_value(instance, P_UV_SCALE,
                                                     unreal.LinearColor(scale[0], scale[1], 0.0, 0.0))
    lib.set_material_instance_vector_parameter_value(instance, P_UV_OFFSET,
                                                     unreal.LinearColor(offset[0], offset[1], 0.0, 0.0))
    rel = material.get("texture")
    if rel:
        if rel not in textures:
            source = os.path.join(shot_folder, rel.replace("/", os.sep))
            if os.path.isfile(source):
                stem = os.path.splitext(os.path.basename(rel))[0]
                textures[rel] = import_texture(source, destination, "T_" + asset_name(stem))
            else:
                warn(u"テクスチャがありません: %s" % source)
                textures[rel] = None
        if textures[rel]:
            lib.set_material_instance_texture_parameter_value(instance, P_TEXTURE, textures[rel])
    lib.update_material_instance(instance)
    unreal.EditorAssetLibrary.save_loaded_asset(instance)
    return instance, track


NO_FACE_SET = "NoFaceSetName"      # フェースセットの無いメッシュの枠の名前 (Unreal Engine の Alembic の読み込みが付ける)


def slot_material(slot, names, twin_suffix="__dfx", default=None):
    """マテリアルの枠の名前 (フェースセットの名前) → JSON のマテリアルの名前。無ければ None。

    書き出しの時に 2 組に分けた片方は、名前の後ろに twin_suffix が付いている。ネームスペース付きも見る。
    名前の無い枠 (フェースセットを書かなかったメッシュ) は、default (エフェクトごとの既定のマテリアル)。
    """
    for name in (slot, slot.split(":")[-1]):
        for candidate in (name, name[:-len(twin_suffix)] if twin_suffix and name.endswith(twin_suffix) else name):
            if candidate in names:
                return candidate
    if slot == NO_FACE_SET and default in names:
        return default
    return None


def assign_materials(cache, by_name, fallback, twin_suffix="__dfx", default=None):
    """ジオメトリ キャッシュのマテリアルの枠 (フェースセットの名前) に、マテリアルを入れる。

    戻り値: 枠の番号 → マテリアルの名前 (JSON の名前。見つからなかった枠は入らない)。
    """
    slots = [str(n) for n in cache.get_editor_property("material_slot_names")]
    materials, found = [], {}
    for index, slot in enumerate(slots):
        key = slot_material(slot, by_name, twin_suffix, default)
        if key:
            materials.append(by_name[key])
            found[index] = key
        else:
            materials.append(fallback)
    cache.modify()
    cache.set_editor_property("materials", materials)
    # 「変更あり」の印が付かないことがあるので、必ず保存する (保存しないと、エディタを開き直した時に既定のマテリアルに戻る)
    unreal.EditorAssetLibrary.save_loaded_asset(cache, False)
    return found


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def _actors():
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


def shot_tag(shot_name):
    return "%s:%s" % (ACTOR_TAG, shot_name)


def remove_shot_actors(shot_name):
    """前に読み込んだ同じショットのアクタを消す。戻り値は消した数。"""
    tag = shot_tag(shot_name)
    old = [a for a in _actors().get_all_level_actors() if a and a.actor_has_tag(tag)]
    for actor in old:
        _actors().destroy_actor(actor)
    return len(old)


def _place(actor, label, shot_name):
    actor.set_actor_label(label)
    actor.set_folder_path("%s/%s" % (OUTLINER_FOLDER, shot_name))
    tags = list(actor.tags)
    tags.extend([unreal.Name(ACTOR_TAG), unreal.Name(shot_tag(shot_name))])
    actor.tags = tags


def spawn_cache_actor(cache, label, shot_name):
    actor = _actors().spawn_actor_from_class(unreal.GeometryCacheActor, unreal.Vector(0.0, 0.0, 0.0))
    component = actor.get_component_by_class(unreal.GeometryCacheComponent)
    component.set_geometry_cache(cache)
    for index, material in enumerate(cache.get_editor_property("materials")):   # アクタにも入れておく (レベルに保存される)
        component.set_material(index, material)
    component.set_editor_property("looping", False)
    component.set_cast_shadow(False)
    _place(actor, label, shot_name)
    return actor


def camera_samples(camera, start, end):
    """カメラのトラック → [(フレーム, 位置, 回転 (ロール, ピッチ, ヨー), 焦点距離)]。"""
    track = camera["track"]
    frames = track_frames(track, start, end)
    rows = []
    for i, frame in enumerate(frames):
        forward, up = camera_axes(track_value(track, "q", i))
        rot = unreal.MathLibrary.make_rot_from_xz(unreal.Vector(*forward), unreal.Vector(*up))
        rows.append((frame, to_unreal_point(track_value(track, "t", i)), (rot.roll, rot.pitch, rot.yaw),
                     float(track_value(track, "focal_length", i))))
    for axis in range(3):     # 角度が 360 度またいで飛ばないように
        fixed = unwrap_angles([row[2][axis] for row in rows])
        rows = [(r[0], r[1], r[2][:axis] + (fixed[i],) + r[2][axis + 1:], r[3]) for i, r in enumerate(rows)]
    return rows


def spawn_camera(camera, shot_name, start, end):
    actor = _actors().spawn_actor_from_class(unreal.CineCameraActor, unreal.Vector(0.0, 0.0, 0.0))
    component = actor.get_cine_camera_component()
    width, height = camera.get("film_aperture_mm", (36.0, 24.0))
    filmback = component.get_editor_property("filmback")
    filmback.set_editor_property("sensor_width", float(width))
    filmback.set_editor_property("sensor_height", float(height))
    component.set_editor_property("filmback", filmback)
    focus = component.get_editor_property("focus_settings")
    focus.set_editor_property("focus_method", unreal.CameraFocusMethod.DISABLE)   # プレビズと同じく、ぼかさない
    component.set_editor_property("focus_settings", focus)
    lens = component.get_editor_property("lens_settings")     # 焦点距離の範囲で切られないように広げる
    lens.set_editor_property("min_focal_length", 1.0)
    lens.set_editor_property("max_focal_length", 2000.0)
    component.set_editor_property("lens_settings", lens)
    near = near_clip_cm(camera)
    if near is not None:      # Unreal Engine の既定 (10cm) より手前まで描く。カメラのすぐ前に置く集中線などが切れないように
        component.set_editor_property("override_custom_near_clipping_plane", True)
        component.set_editor_property("custom_near_clipping_plane", near)
    rows = camera_samples(camera, start, end)
    _frame, location, rotation, focal = rows[0]
    actor.set_actor_location_and_rotation(unreal.Vector(*location),
                                          unreal.Rotator(roll=rotation[0], pitch=rotation[1], yaw=rotation[2]),
                                          False, False)
    component.set_editor_property("current_focal_length", focal)
    _place(actor, camera["name"], shot_name)
    return actor, rows


def _frame(n):
    return unreal.FrameNumber(int(n))


def _key(channel, frame, value):
    channel.add_key(_frame(frame), value, 0.0, unreal.MovieSceneTimeUnit.DISPLAY_RATE,
                    unreal.MovieSceneKeyInterpolation.LINEAR)


def _ticks(sequence, frame):
    """フレーム (表示のレート) → ティック (内部の細かさ)。パラメータのキーはティックで渡す。"""
    tick = sequence.get_tick_resolution()
    rate = sequence.get_display_rate()
    return _frame(round(frame * (tick.numerator / float(tick.denominator)) / (rate.numerator / float(rate.denominator))))


def reset_sequence(destination, name):
    """レベルシーケンスを作る。前の物があれば、中を空にして使い回す (ほかのシーケンスからの参照を切らない)。"""
    full = "%s/%s" % (destination, name)
    if unreal.EditorAssetLibrary.does_asset_exist(full):
        sequence = unreal.load_asset(full)
        try:
            unreal.LevelSequenceEditorBlueprintLibrary.close_level_sequence()
        except Exception:
            pass
        for binding in list(sequence.get_bindings()):
            binding.remove()
        for track in list(sequence.get_tracks()):
            sequence.remove_track(track)
        return sequence
    return _tools().create_asset(name, destination, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())


def add_cache_track(sequence, actor, cache, start, end):
    binding = sequence.add_possessable(actor)
    track = binding.add_track(unreal.MovieSceneGeometryCacheTrack)
    section = track.add_section()
    params = section.get_editor_property("params")
    params.set_editor_property("geometry_cache_asset", cache)
    section.set_editor_property("params", params)
    section.set_range(start, end + 1)
    return binding


def add_material_tracks(sequence, actor, slots, tracks, start, end):
    """色・不透明度・UV が途中で変わるマテリアルに、パラメータのキーを打つ。戻り値は打ったトラックの数。"""
    component = actor.get_component_by_class(unreal.GeometryCacheComponent)
    binding = None
    count = 0
    for index in sorted(slots):
        track = tracks[slots[index]]
        varying = [k for k in ("color", "shade_color", "opacity", "uv_repeat", "uv_offset") if track_varies(track, k)]
        if not varying:
            continue
        if binding is None:
            binding = sequence.add_possessable(component)
        mtrack = binding.add_track(unreal.MovieSceneComponentMaterialTrack)
        info = unreal.ComponentMaterialInfo()
        info.set_editor_property("material_type", unreal.ComponentMaterialType.INDEXED_MATERIAL)
        info.set_editor_property("material_slot_index", index)
        mtrack.set_material_info(info)
        section = mtrack.add_section()
        section.set_range(start, end + 1)
        frames = track_frames(track, start, end)
        uv = "uv_repeat" in varying or "uv_offset" in varying
        for i, frame in enumerate(frames):
            time = _ticks(sequence, frame)
            if "color" in varying:
                r, g, b = track_value(track, "color", i)
                section.add_color_parameter_key(unreal.MaterialParameterInfo(name=P_COLOR), time,
                                                unreal.LinearColor(r, g, b, 1.0), "", "")
            if "shade_color" in varying:
                r, g, b = track_value(track, "shade_color", i)
                section.add_color_parameter_key(unreal.MaterialParameterInfo(name=P_SHADE), time,
                                                unreal.LinearColor(r, g, b, 1.0), "", "")
            if "opacity" in varying:
                section.add_scalar_parameter_key(unreal.MaterialParameterInfo(name=P_OPACITY), time,
                                                 float(track_value(track, "opacity", i)), "", "")
            if uv:
                scale, offset = uv_transform(track_value(track, "uv_repeat", i), track_value(track, "uv_offset", i))
                section.add_color_parameter_key(unreal.MaterialParameterInfo(name=P_UV_SCALE), time,
                                                unreal.LinearColor(scale[0], scale[1], 0.0, 0.0), "", "")
                section.add_color_parameter_key(unreal.MaterialParameterInfo(name=P_UV_OFFSET), time,
                                                unreal.LinearColor(offset[0], offset[1], 0.0, 0.0), "", "")
        count += 1
    return count


def add_camera_tracks(sequence, actor, rows, start, end):
    binding = sequence.add_possessable(actor)
    track = binding.add_track(unreal.MovieScene3DTransformTrack)
    section = track.add_section()
    section.set_range(start, end + 1)
    channels = section.get_all_channels()      # 位置 XYZ、回転 (ロール・ピッチ・ヨー)、スケール XYZ
    for frame, location, rotation, _focal in rows:
        for channel, value in zip(channels[0:6], tuple(location) + tuple(rotation)):
            _key(channel, frame, value)
    if len(set(round(r[3], 5) for r in rows)) > 1:
        component = actor.get_cine_camera_component()
        cbinding = sequence.add_possessable(component)
        ftrack = cbinding.add_track(unreal.MovieSceneFloatTrack)
        ftrack.set_property_name_and_path("CurrentFocalLength", "CurrentFocalLength")
        fsection = ftrack.add_section()
        fsection.set_range(start, end + 1)
        channel = fsection.get_all_channels()[0]
        for frame, _location, _rotation, focal in rows:
            _key(channel, frame, focal)
    return binding


def add_camera_cut(sequence, binding, start, end):
    track = sequence.add_track(unreal.MovieSceneCameraCutTrack)
    section = track.add_section()
    section.set_range(start, end + 1)
    section.set_camera_binding_id(sequence.get_binding_id(binding))
    return track


def summary(result):
    """import_shot の結果 → 「エフェクト 2 個、モデル 1 個、カメラ 1 台」。"""
    objects = len([name for name in result["actors"] if name in result["objects"]])
    parts = [u"エフェクト %d 個" % (len(result["actors"]) - objects)]
    if objects:
        parts.append(u"モデル %d 個" % objects)
    parts.append(u"カメラ %d 台" % len(result["cameras"]))
    return u"、".join(parts)


def import_shot(json_path, content_root=CONTENT_ROOT, open_sequence=True):
    """ショットを読み込む。戻り値は結果の dict (sequence・actors・cameras・caches・warnings など)。"""
    if unreal is None:
        raise ImportError_(u"Unreal Engine のエディタの中で動かしてください")
    missing = missing_plugins(unreal)
    if missing:
        raise ImportError_(u"Unreal Engine のプラグインが有効になっていません: %s\n"
                           u"「編集 → プラグイン」で有効にして、エディタを再起動してください" % u"、".join(missing))
    shot = read_shot(json_path)
    shot_folder = os.path.dirname(os.path.abspath(json_path))
    shot_name = asset_name(os.path.splitext(os.path.basename(json_path))[0])
    destination = "%s/%s" % (content_root, shot_name)
    start, end = frame_range(shot)
    models = shot.get("models")
    effects = [e for e in shot.get("effects", []) if e.get("model")]
    objects = [o for o in shot.get("objects", []) if o.get("model")]      # エフェクト以外のモデル
    cameras = shot.get("cameras", [])
    result = {"objects": [o["name"] for o in objects], "shot": shot_name, "destination": destination, "caches": {}, "actors": {}, "cameras": {},
              "materials": {}, "material_tracks": 0, "warnings": [], "sequence": None}
    if not effects and not objects and not cameras:
        raise ImportError_(u"読み込む物がありません (モデルもカメラも入っていません)。"
                           u"Maya の書き出しで「モデルも書き出す」を ON にしてください")
    items = effects + objects
    steps = len(items) * 2 + 3
    with unreal.ScopedSlowTask(steps, u"Dummy Effect Maker: %s を読み込み中" % shot_name) as task:
        task.make_dialog(False)
        task.enter_progress_frame(1, u"マテリアル")
        parent = ensure_parent_material(content_root) if items else None
        parents = (parent, ensure_parent_material(content_root, opaque=True)) if items else None
        textures = {}
        loaded = []
        for effect in items:
            name = effect.get("name", "effect")
            task.enter_progress_frame(1, u"形と動き: %s" % name)
            model = effect["model"]
            abc = os.path.join(shot_folder, model["file"].replace("/", os.sep))
            if not os.path.isfile(abc):
                result["warnings"].append(u"モデルのファイルがありません: %s" % abc)
                continue
            # モデルに frames があれば、動かないモデル (1 フレーム分だけ入っている。くり返しても同じ形)
            first, last = model.get("frames") or (models or {}).get("frames") or (start, end + 1)
            cache = import_cache(abc, destination, "GC_" + asset_name(name), int(first), int(last), models)
            by_name, tracks = {}, {}
            for material in model.get("materials", []):
                instance, track = make_material(material, destination, "MI_" + asset_name(material["name"]),
                                                parents, textures, shot_folder, start)
                by_name[material["name"]] = instance
                tracks[material["name"]] = track
            slots = assign_materials(cache, by_name, parent, (models or {}).get("twin_suffix", "__dfx"),
                                     model.get("default_material"))
            missing = sorted(set(by_name) - set(slots.values()))
            if missing:
                result["warnings"].append(u"%s: 使われていないマテリアル: %s" % (name, u", ".join(missing)))
            loaded.append((name, cache, slots, tracks))
            result["caches"][name] = cache
            result["materials"][name] = by_name
        task.enter_progress_frame(1, u"レベルに置く")
        remove_shot_actors(shot_name)
        sequence = reset_sequence(destination, "LS_" + shot_name)
        num, den = frame_rate(float(shot.get("time", {}).get("fps", 24.0)))
        sequence.set_display_rate(unreal.FrameRate(num, den))
        sequence.set_playback_start(start)
        sequence.set_playback_end(end + 1)
        sequence.set_view_range_start((start - 5) * den / float(num))
        sequence.set_view_range_end((end + 6) * den / float(num))
        for name, cache, slots, tracks in loaded:
            task.enter_progress_frame(1, u"シーケンス: %s" % name)
            actor = spawn_cache_actor(cache, name, shot_name)
            add_cache_track(sequence, actor, cache, start, end)
            result["material_tracks"] += add_material_tracks(sequence, actor, slots, tracks, start, end)
            result["actors"][name] = actor
        task.enter_progress_frame(1, u"カメラ")
        bindings = []
        for camera in cameras:
            actor, rows = spawn_camera(camera, shot_name, start, end)
            bindings.append(add_camera_tracks(sequence, actor, rows, start, end))
            result["cameras"][camera["name"]] = actor
        cut = cut_camera_index(cameras)
        if cut is not None:
            add_camera_cut(sequence, bindings[cut], start, end)
            result["cut_camera"] = cameras[cut]["name"]
        unreal.EditorAssetLibrary.save_loaded_asset(sequence)
        result["sequence"] = sequence
    for message in result["warnings"]:
        warn(message)
    log(u"%s: %sを読み込みました → %s/LS_%s" % (shot_name, summary(result), destination, shot_name))
    if open_sequence:
        unreal.LevelSequenceEditorBlueprintLibrary.open_level_sequence(sequence)
    return result


# ================================================================ 入口
def _ask_file(folder):
    """ショットのファイルを選ぶ画面。キャンセルなら None。"""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return None
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        path = filedialog.askopenfilename(parent=root, initialdir=folder, title=u"Dummy Effect Maker のショットを選ぶ",
                                          filetypes=[(u"ショット", "*.json")])
    finally:
        root.destroy()
    return path or None


def _message(text, title=u"Dummy Effect Maker"):
    unreal.EditorDialog.show_message(title, text, unreal.AppMsgType.OK)


def main(argv=None):
    args = [a for a in (argv if argv is not None else sys.argv[1:]) if a.lower().endswith(".json")]
    here = os.path.dirname(os.path.abspath(__file__))
    if args:
        path = args[0]
    else:
        shots = find_shots(here)
        if len(shots) == 1:
            path = shots[0]
        else:
            path = _ask_file(here)
            if not path:
                if not shots:
                    _message(u"このスクリプトと同じフォルダに、ショットのファイル (.json) がありません。\n%s" % here)
                return None
    try:
        result = import_shot(path)
    except ImportError_ as e:
        _message(u"%s" % e)
        return None
    except Exception as e:
        _message(u"読み込みの途中でエラーになりました (くわしくは出力ログ)。\n%s" % e)
        raise
    lines = [u"読み込みました: %s" % os.path.basename(path),
             summary(result),
             u"レベルシーケンス: %s/LS_%s" % (result["destination"], result["shot"])]
    if result["warnings"]:
        lines.append(u"")
        lines.extend(result["warnings"])
    _message(u"\n".join(lines))
    return result


if __name__ == "__main__":
    main()
