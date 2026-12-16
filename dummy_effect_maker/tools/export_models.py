# -*- coding: utf-8 -*-
"""書き出し (Unreal 用) の「モデルも書き出す」: ダミーの形と動きを Alembic に、色・テクスチャを JSON に書く。

Unreal Engine 側は、一緒に置く読み込みスクリプト (unreal/import_shot.py → 書き出し先の import_DFX_to_unreal.py) が、
ジオメトリキャッシュ・マテリアル・レベルシーケンスを組み立てる。

    <名前>.json                 ショットのファイル (effects[].model と models が増える)
    <名前>_models/<ルート>.abc   エフェクトごとの形と動き (ワールド空間・表示/非表示込み)
    <名前>_models/*.png          マテリアルのテクスチャ (元の絵のコピー、または焼いた絵)
    import_DFX_to_unreal.py     Unreal Engine の「Python スクリプトを実行」で選ぶ

マテリアルの見分け方: Alembic のフェースセットの名前 (= シェーディンググループの名前) が、Unreal のマテリアルの枠の名前になる。
Maya の AbcExport は「オブジェクト全体」への割り当てをフェースセットに書かないので、書き出す間だけフェースごとの
割り当てに変えて、終わったら戻す (アンドゥの履歴には残さない)。エフェクトごとに一番多いシェーディンググループは
変えずに「既定のマテリアル」(model の default_material) として伝える (_export_with_temporary_changes の説明)。
"""
from __future__ import absolute_import

import math
import os
import re
import shutil
import struct
import zlib

from ..core import ToolError
from ..core import exchange as xc

MODELS_SUFFIX = "_models"
IMPORTER_NAME = "import_DFX_to_unreal.py"
BAKE_SIZE = 128          # 焼くテクスチャの 1 辺 (画素)
ABC_PLUGIN = "AbcExport"
TWIN_SUFFIX = "__dfx"    # フェースセットを 2 組に分けるための、もう 1 つのシェーディンググループの名前の後ろ
# マテリアルの上流をたどる時、ここで止める (この先は見た目の絵ではない)
_STOP_TYPES = ("expression", "time", "unitConversion", "unitToTimeConversion", "timeToUnitConversion")


# ---------------------------------------------------------------- 入口
def export_models(cmds, roots, frames, json_path, log=None, objects=(), blocked=()):
    """roots の形と動きを書き出す。戻り値 (models, {ルートのロングネーム: model})。

    models はショットの一番上に書く情報、model はエフェクトごと (メッシュの無いエフェクトは入らない)。
    objects はダミーエフェクト以外のモデルのルート (export_objects.selected_objects)。戻り値の {ルート: model} に一緒に入る。
    blocked は、objects の下にあっても書き出さない物 (export_objects.blocked_nodes)。
    """
    from . import export_objects as eo
    log = log or (lambda message: None)
    if not cmds.pluginInfo(ABC_PLUGIN, query=True, loaded=True):
        try:
            cmds.loadPlugin(ABC_PLUGIN, quiet=True)
        except RuntimeError:
            raise ToolError(u"Alembic の書き出しプラグイン (AbcExport) を読み込めません。"
                            u"「モデルも書き出す」を OFF にすると、JSON だけ書き出せます")
    base = os.path.splitext(os.path.basename(json_path))[0]
    folder_name = base + MODELS_SUFFIX
    folder = os.path.join(os.path.dirname(json_path), folder_name)
    if not os.path.isdir(folder):
        os.makedirs(folder)

    targets = []          # (ルート, メッシュのパスの一覧, ファイル名)
    used = set()
    for root in roots:
        meshes = mesh_paths(cmds, root)
        if not meshes:
            continue
        name = _unique(_safe_name(root.split("|")[-1]), used)
        targets.append((root, meshes, name + ".abc"))
    for root in objects:
        meshes = eo.object_meshes(cmds, root, blocked)
        if meshes:
            targets.append((root, meshes, _unique(_safe_name(root.split("|")[-1]), used) + ".abc"))
    objects = set(objects)
    # 動かないモデル (背景など) は 1 フレーム分だけ書く (全フレーム書くと、Unreal Engine のデータがとても大きくなる)
    static = set(root for root, meshes, _ in targets if root in objects and eo.is_static(cmds, root, meshes))
    # 最後のフレームの次まで書く (Unreal Engine は、キャッシュの長さちょうどの時刻で頭に戻るため)
    abc_range = (frames[0], frames[-1] + 1)
    models = {"format": "alembic", "folder": folder_name, "importer": IMPORTER_NAME,
              "frames": list(abc_range), "twin_suffix": TWIN_SUFFIX,
              "up_axis": cmds.upAxis(query=True, axis=True).lower(),
              "linear_unit": cmds.currentUnit(query=True, linear=True)}
    out = {}
    if targets:
        now = cmds.currentTime(query=True)
        selection = cmds.ls(selection=True, long=True) or []
        try:
            defaults = _export_with_temporary_changes(
                cmds, [meshes for _, meshes, _ in targets],
                lambda: _abc_export(cmds, [(root, os.path.join(folder, name), abc_range[0],
                                            abc_range[0] + 1 if root in static else abc_range[1], root in objects)
                                           for root, _, name in targets]),
                [node for root in objects for node in eo.nested_blocked(root, blocked)])
            undo_on = cmds.undoInfo(query=True, state=True)
            cmds.undoInfo(stateWithoutFlush=False)   # 時間の移動は、アンドゥの履歴に残さない
            try:
                cmds.currentTime(frames[0], edit=True)
                textures = {}
                for (root, meshes, name), default in zip(targets, defaults):
                    groups = shading_groups(cmds, meshes)
                    describe = eo.describe_surface if root in objects else describe_material
                    out[root] = {"file": folder_name + "/" + name,
                                 "default_material": default,
                                 "materials": [describe(cmds, sg, frames, folder, folder_name, textures)
                                               for sg in groups]}
                    if root in static:
                        out[root]["frames"] = [abc_range[0], abc_range[0] + 1]
                    log(u"  %s%s: メッシュ %d 個、マテリアル %d 個 → %s"
                        % (root.split("|")[-1], u" (動かないモデル)" if root in static else
                           u" (モデル)" if root in objects else u"", len(meshes), len(groups), name))
                materials = [m for model in out.values() for m in model["materials"]]
                fill_live(cmds, materials, frames)
                for material in materials:
                    finish_material(material)
            finally:
                cmds.currentTime(now, edit=True)
                cmds.undoInfo(stateWithoutFlush=undo_on)     # アンドゥが OFF だった時は、OFF のまま
        finally:
            # 選択を戻す。アンドゥの履歴に残る操作なので、上で戻した変更が「やり直し」(リドゥ) に残らない
            selection = [n for n in selection if cmds.objExists(n)]
            if selection:
                cmds.select(selection, replace=True)
            else:
                cmds.select(clear=True)
    copy_importer(os.path.dirname(json_path))
    return models, out


def copy_importer(folder):
    """Unreal Engine 用の読み込みスクリプトを、ショットのファイルの隣に置く。"""
    source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "unreal", "import_shot.py")
    if not os.path.isfile(source):
        raise ToolError(u"Unreal Engine 用の読み込みスクリプトが見つかりません: %s" % source)
    shutil.copyfile(source, os.path.join(folder, IMPORTER_NAME))


def _safe_name(name):
    return re.sub(r"[^0-9A-Za-z_]", "_", name) or "effect"


def _unique(name, used):
    result, n = name, 1
    while result.lower() in used:
        n += 1
        result = "%s_%d" % (name, n)
    used.add(result.lower())
    return result


# ---------------------------------------------------------------- メッシュとマテリアル
def mesh_paths(cmds, root):
    """root の下の、書き出されるメッシュ (インスタンスは全部のパス。中間オブジェクトは入れない)。"""
    shapes = cmds.listRelatives(root, allDescendents=True, type="mesh", fullPath=True) or []
    out = []
    for shape in shapes:
        if cmds.getAttr(shape + ".intermediateObject"):
            continue
        for path in cmds.ls(shape, long=True, allPaths=True) or []:
            if (path == root or path.startswith(root + "|")) and path not in out:
                out.append(path)
    return out


def _mesh_groups(path):
    """メッシュのパス (インスタンス 1 つ) に付いたシェーディンググループの名前 (順番どおり、重複なし)。"""
    from maya.api import OpenMaya as om
    sel = om.MSelectionList()
    sel.add(path)
    dag = sel.getDagPath(0)
    groups, _faces = om.MFnMesh(dag).getConnectedShaders(dag.instanceNumber())
    names = []
    for obj in groups:
        name = om.MFnDependencyNode(obj).name()
        if name not in names:
            names.append(name)
    return names


def shading_groups(cmds, meshes):
    names = []
    for path in meshes:
        for name in _mesh_groups(path):
            if name not in names:
                names.append(name)
    return names


def _node_key(path):
    """メッシュのパス → ノードごとに同じ値 (インスタンスのパスは同じ値になる)。"""
    from maya.api import OpenMaya as om
    sel = om.MSelectionList()
    sel.add(path)
    return om.MObjectHandle(sel.getDagPath(0).node()).hashCode()


def plan_split(groups_by_path):
    """エフェクト 1 つ分の {メッシュのパス: シェーディンググループの名前の一覧} → (既定のグループ, 面を分けるパスの一覧)。

    シェーディンググループが 1 つだけのメッシュは、そのままだとフェースセットが書かれない (名前が Unreal に伝わらない)。
    そこで、一番多く使われているグループを「既定」(名前なし = 読み込み側で既定のマテリアルを入れる) にして、
    残りのメッシュだけ面を 2 組に分ける (雨のようにインスタンスが数百個あっても、分ける数が少なくて済む)。
    """
    counts, order = {}, []
    for path in groups_by_path:
        groups = groups_by_path[path]
        if len(groups) == 1:      # 0 = 割り当て無し、2 以上 = 既にフェースごと (フェースセットが書かれる)
            if groups[0] not in counts:
                counts[groups[0]] = 0
                order.append(groups[0])
            counts[groups[0]] += 1
    if not order:
        return None, []
    default = max(order, key=lambda g: (counts[g], -order.index(g)))
    split = [path for path in groups_by_path
             if len(groups_by_path[path]) == 1 and groups_by_path[path][0] != default]
    return default, split


def _shapes_to_triangulate(meshes, split):
    """三角形に分けるメッシュ (インスタンスは 1 つだけ)。

    - 5 角形以上の面がある (Unreal Engine の Alembic の読み込みは 3・4 角形だけ)
    - 面が 1 つだけで、面を 2 組に分ける必要がある (split に入っている)
    """
    from maya.api import OpenMaya as om
    split = set(split)
    faces, first, wanted = {}, {}, set()
    for path in meshes:
        sel = om.MSelectionList()
        sel.add(path)
        dag = sel.getDagPath(0)
        key = om.MObjectHandle(dag.node()).hashCode()
        if key not in faces:
            counts, _ids = om.MFnMesh(dag).getVertices()
            faces[key] = counts
            first[key] = path
            if any(n > 4 for n in counts):
                wanted.add(key)
        if len(faces[key]) == 1 and path in split:
            wanted.add(key)
    return [first[key] for key in first if key in wanted]


def _export_with_temporary_changes(cmds, mesh_lists, export, templates=()):
    """書き出す間だけメッシュを変えて、export() を呼び、アンドゥで元に戻す。戻り値は、エフェクトごとの既定のグループ。

    mesh_lists はエフェクトごとのメッシュのパスの一覧。

    Alembic のフェースセットの名前 (= シェーディンググループの名前) が、Unreal Engine のマテリアルの枠の名前になる。
    ところが AbcExport は、メッシュの全部の面が 1 つのシェーディンググループだと、フェースセットを書かない
    (フェースごとに割り当て直しても、全部の面なら Maya が「オブジェクト全体」に戻す)。
    そこで、最後の面だけを「同じシェーダーの、もう 1 つのシェーディンググループ」(名前の後ろに TWIN_SUFFIX) に
    割り当てて、2 組に分ける。読み込み側は TWIN_SUFFIX を外した名前のマテリアルを入れる。
    インスタンスは、パスごとに分ける (1 つだけ分けても、ほかのインスタンスにはフェースセットが書かれない)。
    分けないメッシュ (エフェクトごとに一番多いグループ = 既定) は、読み込み側で既定のマテリアルになる。

    templates は、モデルの下に入っているエフェクト・カメラ。書き出す間だけテンプレートにして、モデルと一緒に出ないようにする
    (_abc_export の -renderableOnly)。
    """
    defaults, split, single = [], [], {}
    for meshes in mesh_lists:
        groups = dict((path, _mesh_groups(path)) for path in meshes)
        default, paths = plan_split(dict((path, groups[path]) for path in meshes))
        defaults.append(default)
        chosen = set(paths)
        for path in meshes:           # meshes の順番どおりに
            if path in chosen:
                split.append(path)
                single[path] = groups[path][0]
    every = [path for meshes in mesh_lists for path in meshes]
    triangulate = _shapes_to_triangulate(every, split)
    if not triangulate and not split and not templates:
        export()
        return defaults
    was_on = cmds.undoInfo(query=True, state=True)
    if not was_on:
        cmds.undoInfo(state=True)
    cmds.undoInfo(openChunk=True, chunkName="dfxExportModels")
    try:
        for node in templates:
            cmds.setAttr(node + ".template", True)
        for path in triangulate:
            cmds.polyTriangulate(path, constructionHistory=True)
        twins, faces = {}, {}
        for path in split:
            group = single[path]
            key = _node_key(path)
            if key not in faces:
                faces[key] = cmds.polyEvaluate(path, face=True)
            n = faces[key]
            if n < 2:
                continue
            if group not in twins:
                twin = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=group + TWIN_SUFFIX)
                source = cmds.listConnections(group + ".surfaceShader", source=True, destination=False,
                                              plugs=True) or []
                if source:
                    cmds.connectAttr(source[0], twin + ".surfaceShader")
                twins[group] = twin
            cmds.sets("%s.f[0:%d]" % (path, n - 2), edit=True, forceElement=group)
            cmds.sets("%s.f[%d]" % (path, n - 1), edit=True, forceElement=twins[group])
        export()
    finally:
        cmds.undoInfo(closeChunk=True)
        cmds.undo()
        if not was_on:
            cmds.undoInfo(state=False)
    return defaults


def _abc_export(cmds, jobs):
    """jobs = [(ルート, ファイル, 最初のフレーム, 最後のフレーム, 見える物だけか)] を 1 回の再生で書き出す。

    「見える物だけ」(-renderableOnly) は、ずっと隠れている物とテンプレートを出さない (途中で表示が変わる物は出る)。

    Alembic は、日本語などの入ったパスに書けない。その時は英数字だけの一時フォルダに書いてから移す。
    """
    work = None
    if not all(_is_ascii(job[1]) for job in jobs):
        work = _ascii_temp_dir()
    commands, moves = [], []
    for root, path, start, end, renderable in jobs:
        target = os.path.join(work, os.path.basename(path)) if work else path
        moves.append((target, path))
        commands.append(u'-frameRange %d %d -uvWrite -writeFaceSets -writeVisibility -worldSpace '
                        u'-dataFormat ogawa %s-root %s -file "%s"'
                        % (start, end, u"-renderableOnly " if renderable else u"", root, target.replace("\\", "/")))
    try:
        try:
            cmds.AbcExport(jobArg=commands)
        except RuntimeError as e:
            raise ToolError(u"Alembic を書き出せません: %s" % e)
        for target, path in moves:
            if not os.path.isfile(target):
                raise ToolError(u"Alembic を書き出せません (ファイルができませんでした): %s" % path)
            if target != path:
                if os.path.isfile(path):
                    os.remove(path)
                shutil.move(target, path)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)


def _is_ascii(text):
    try:
        text.encode("ascii")
    except UnicodeError:
        return False
    return True


def _ascii_temp_dir():
    """英数字だけのパスの一時フォルダ。作れなければ ToolError。"""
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
        if _is_ascii(folder) and os.path.isdir(folder):
            return tempfile.mkdtemp(prefix="dfx_abc_", dir=folder)
    raise ToolError(u"Alembic は、日本語などの入ったフォルダに書けません。"
                    u"書き出し先を、英数字だけのフォルダにしてください")


# ---------------------------------------------------------------- マテリアルの説明
def describe_material(cmds, group, frames, folder, folder_name, textures):
    """シェーディンググループ → {"name", "shader", "texture", "texture_source", "track"} ("opaque" は finish_material)。

    track は毎フレームの color (r, g, b)・opacity・uv_repeat (u, v)・uv_offset (u, v)。
    アニメ調の 2 色のマテリアルは "toon" ({"range": [ふちの色に切り替わる向き (0〜1) の始まり, 終わり]}) と、
    track の shade_color (ふちの色) が付く。
    Unreal 側のマテリアルは、色 = color × テクスチャの色、不透明度 = opacity × テクスチャの透明度。
    """
    out = {"name": group, "shader": "", "texture": None, "texture_source": None, "toon": None,
           "_alpha_texture": False}
    shaders = cmds.listConnections(group + ".surfaceShader", source=True, destination=False) or []
    constant = {"color": (1.0, 1.0, 1.0), "opacity": 1.0, "uv_repeat": (1.0, 1.0), "uv_offset": (0.0, 0.0)}
    if not shaders or not cmds.attributeQuery("outColor", node=shaders[0], exists=True):
        out["track"] = xc.make_track(frames, [constant])
        return out
    shader = shaders[0]
    out["shader"] = shader
    has_alpha = cmds.attributeQuery("outTransparency", node=shader, exists=True)
    tex = _direct_file(cmds, shader) if has_alpha else None
    if tex:
        place = cmds.listConnections(tex + ".uvCoord", source=True, destination=False,
                                     type="place2dTexture") or []
        source = cmds.getAttr(tex + ".fileTextureName") or ""
        if os.path.isfile(source):
            out["texture"] = folder_name + "/" + _copy_texture(source, folder, textures)
            out["texture_source"] = "file"
        out["_alpha_texture"] = True          # 絵の透明度を使う (中身までは見ない)

        def sample(f):
            s = {"color": cmds.getAttr(tex + ".colorGain", time=f)[0],
                 "opacity": cmds.getAttr(tex + ".alphaGain", time=f),
                 "uv_repeat": (1.0, 1.0), "uv_offset": (0.0, 0.0)}
            if place:
                s["uv_repeat"] = cmds.getAttr(place[0] + ".repeatUV", time=f)[0]
                s["uv_offset"] = cmds.getAttr(place[0] + ".offset", time=f)[0]
            return s
        out["track"] = xc.make_track(frames, [sample(f) for f in frames])
        return out

    toon = toon_ramp(cmds, shader)
    if toon:
        # アニメ調の 2 色 (見る向きで塗り分ける)。Unreal 側のマテリアルも、同じ塗り分けをする
        ramp, main, shade = toon
        low = cmds.getAttr("%s.colorEntryList[%d].position" % (ramp, shade))
        high = cmds.getAttr("%s.colorEntryList[%d].position" % (ramp, main))
        low, high = round(low, 4), round(high, 4)
        out["toon"] = {"range": [high, high] if cmds.getAttr(ramp + ".interpolation") == 0 else [low, high]}

        def sample_toon(f):
            s = dict(constant)
            s["color"] = cmds.getAttr("%s.colorEntryList[%d].color" % (ramp, main), time=f)[0]
            s["shade_color"] = cmds.getAttr("%s.colorEntryList[%d].color" % (ramp, shade), time=f)[0]
            if has_alpha:
                s["opacity"] = _opacity(cmds.getAttr(shader + ".outTransparency", time=f)[0])
            return s
        out["track"] = xc.make_track(frames, [sample_toon(f) for f in frames])
        return out

    color_tex = _has_texture(cmds, shader, "outColor")
    alpha_tex = has_alpha and _has_texture(cmds, shader, "outTransparency")
    rgb = _sample(shader + ".outColor", BAKE_SIZE) if color_tex else None
    trans = _sample(shader + ".outTransparency", BAKE_SIZE) if alpha_tex else None
    # 絵に変化が無い (見る向きで決まるトゥーンの陰など) なら、絵にせず、毎フレームの単色として扱う (色の変化が残る)
    color_live = rgb is not None and _uniform(rgb)
    alpha_live = trans is not None and _uniform(trans)
    if (rgb is not None and not color_live) or (trans is not None and not alpha_live):
        name = _unique(_safe_name(group) + "_baked", set(n.lower() for n in textures.values())) + ".png"
        textures["baked:" + group] = name
        bake_png(None if color_live else rgb, None if alpha_live else trans, os.path.join(folder, name), BAKE_SIZE)
        out["texture"] = folder_name + "/" + name
        out["texture_source"] = "baked"
        out["_alpha_texture"] = trans is not None and not alpha_live

    def sample_flat(f):
        s = dict(constant)
        if not color_tex:
            s["color"] = cmds.getAttr(shader + ".outColor", time=f)[0]
        if has_alpha and not alpha_tex:
            s["opacity"] = _opacity(cmds.getAttr(shader + ".outTransparency", time=f)[0])
        return s
    samples = [sample_flat(f) for f in frames]
    if color_live or alpha_live:
        out["_live"] = (shader, color_live, alpha_live, samples)     # fill_live が毎フレーム評価して track にする
    else:
        out["track"] = xc.make_track(frames, samples)
    return out


def fill_live(cmds, materials, frames):
    """describe_material が「毎フレームの単色」にした物を、時間を動かしながら評価して track にする。"""
    live = [m for m in materials if "_live" in m]
    if not live:
        return
    for i, f in enumerate(frames):
        cmds.currentTime(f, edit=True)
        for m in live:
            shader, color_live, alpha_live, samples = m["_live"]
            if color_live:
                samples[i]["color"] = _sample(shader + ".outColor", 1)[0]
            if alpha_live:
                samples[i]["opacity"] = _opacity(_sample(shader + ".outTransparency", 1)[0])
    for m in live:
        m["track"] = xc.make_track(frames, m.pop("_live")[3])


def finish_material(material):
    """"opaque" (ずっと不透明か) を決める。不透明な物は Unreal 側で不透明のマテリアルにする (前後の重なりが正しく出る)。"""
    track = material["track"]
    values = [track["opacity"]] if track.get("static") else track["opacity"]
    material["opaque"] = not material.pop("_alpha_texture", False) and min(values) >= 0.999
    return material


def _opacity(transparency):
    return min(1.0, max(0.0, 1.0 - sum(transparency) / 3.0))


def _uniform(colors, eps=0.004):
    """色の一覧が、どれもほぼ同じか。"""
    first = colors[0]
    return all(abs(c[k] - first[k]) <= eps for c in colors for k in range(3))


def toon_ramp(cmds, shader):
    """shader の色が「見る向き (facingRatio) で塗り分けるランプ」なら (ランプ, 正面の色の番号, ふちの色の番号)。違えば None。

    このツールのアニメ調のマテリアル (weather._toon_shader / nuke._driven_toon) の形。
    """
    source = cmds.listConnections(shader + ".outColor", source=True, destination=False, plugs=True) or []
    if len(source) != 1:
        return None
    ramp, attr = source[0].split(".", 1)
    if cmds.nodeType(ramp) != "ramp" or attr != "outColor":
        return None
    kind = cmds.getAttr(ramp + ".type")
    coord = "vCoord" if kind == 0 else "uCoord" if kind == 1 else None
    if not coord:
        return None
    driver = cmds.listConnections("%s.%s" % (ramp, coord), source=True, destination=False, plugs=True) or []
    if len(driver) != 1:
        return None
    node, plug = driver[0].split(".", 1)
    if cmds.nodeType(node) != "samplerInfo" or plug != "facingRatio":
        return None
    entries = cmds.getAttr(ramp + ".colorEntryList", multiIndices=True) or []
    if len(entries) < 2:
        return None
    by_position = sorted(entries, key=lambda i: cmds.getAttr("%s.colorEntryList[%d].position" % (ramp, i)))
    return ramp, by_position[-1], by_position[0]


def _direct_file(cmds, shader):
    """色も透明度も同じ file ノードから直接つながっていれば、その file。"""
    color = cmds.listConnections(shader + ".outColor", source=True, destination=False, plugs=True) or []
    alpha = cmds.listConnections(shader + ".outTransparency", source=True, destination=False, plugs=True) or []
    if len(color) != 1 or len(alpha) != 1:
        return None
    node, attr = color[0].split(".", 1)
    if cmds.nodeType(node) != "file" or attr != "outColor" or alpha[0] != node + ".outTransparency":
        return None
    return node


def _has_texture(cmds, shader, attr):
    """shader.attr の上流に、テクスチャ (file・ramp・ノイズなど) があるか。"""
    plugs = [shader + "." + attr] + [shader + "." + c for c in
                                     cmds.attributeQuery(attr, node=shader, listChildren=True) or []]
    stack = []
    for plug in plugs:
        stack.extend(cmds.listConnections(plug, source=True, destination=False) or [])
    seen = set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        kind = cmds.nodeType(node)
        if kind in _STOP_TYPES or kind.startswith("animCurve") or cmds.objectType(node, isAType="dagNode"):
            continue
        # 分類は "drawdb/shader/texture/2d/ramp:texture/2d" のように : でつながっている
        if any(part.startswith("texture") for c in cmds.getClassification(kind) or [] for part in c.split(":")):
            return True
        stack.extend(cmds.listConnections(node, source=True, destination=False) or [])
    return False


def _copy_texture(source, folder, textures):
    """テクスチャを書き出し先にコピーする (同じ絵は 1 回だけ)。戻り値はファイル名。"""
    key = os.path.normcase(os.path.abspath(source))
    if key in textures:
        return textures[key]
    stem, ext = os.path.splitext(os.path.basename(source))
    name = _unique(_safe_name(stem), set(os.path.splitext(n)[0].lower() for n in textures.values())) + ext.lower()
    shutil.copyfile(source, os.path.join(folder, name))
    textures[key] = name
    return name


# ---------------------------------------------------------------- 絵に焼く
def bake_png(rgb, trans, path, size):
    """色 (rgb)・透明度 (trans) の一覧 (_sample の結果。無い方は None) を、絵にする。

    無い方は白・不透明にしておく (その分は track の color / opacity が受け持つ)。
    """
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            i = y * size + x
            c = rgb[i] if rgb else (1.0, 1.0, 1.0)
            a = _opacity(trans[i]) if trans else 1.0
            row.extend(_byte(_srgb(v)) for v in c)
            row.append(_byte(a))
        rows.append(bytes(row))
    write_png(path, size, size, rows)


def _sample(plug, size):
    """plug を UV の格子で評価した色の一覧 (上の行から。v は上が 1)。"""
    import maya.OpenMaya as om1
    import maya.OpenMayaRender as omr1
    n = size * size
    pts, refs = om1.MFloatPointArray(), om1.MFloatPointArray()
    us, vs, fs = om1.MFloatArray(), om1.MFloatArray(), om1.MFloatArray()
    nrm, tu, tv = om1.MFloatVectorArray(), om1.MFloatVectorArray(), om1.MFloatVectorArray()
    for y in range(size):
        v = 1.0 - (y + 0.5) / size
        for x in range(size):
            u = (x + 0.5) / size
            pts.append(om1.MFloatPoint(u, v, 0.0))
            refs.append(om1.MFloatPoint(u, v, 0.0))
            us.append(u)
            vs.append(v)
            fs.append(0.0)
            nrm.append(om1.MFloatVector(0, 0, 1))
            tu.append(om1.MFloatVector(1, 0, 0))
            tv.append(om1.MFloatVector(0, 1, 0))
    cols, trans = om1.MFloatVectorArray(), om1.MFloatVectorArray()
    omr1.MRenderUtil.sampleShadingNetwork(plug, n, False, False, om1.MFloatMatrix(), pts, us, vs, nrm, refs,
                                          tu, tv, fs, cols, trans)
    return [(cols[i].x, cols[i].y, cols[i].z) for i in range(n)]


def _srgb(v):
    v = min(1.0, max(0.0, v))
    return v * 12.92 if v <= 0.0031308 else 1.055 * math.pow(v, 1.0 / 2.4) - 0.055


def _byte(v):
    return int(round(min(1.0, max(0.0, v)) * 255.0))


def write_png(path, width, height, rows):
    """RGBA (8 ビット) の PNG。rows は上の行から、1 行 width × 4 バイト。"""
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + row for row in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))
