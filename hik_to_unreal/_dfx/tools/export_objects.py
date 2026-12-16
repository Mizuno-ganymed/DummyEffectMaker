# -*- coding: utf-8 -*-
"""書き出し (Unreal 用) の「選択したモデルも書き出す」: ダミーエフェクト以外のモデル (キャラクター・背景・小物)。

位置とタイミングを Unreal Engine でも見られるようにするための物で、形と動きはそのまま、質感は「色とテクスチャだけ」にする。
形と動きの書き出しは export_models と同じ (Alembic)。ここにあるのは、

    - selected_objects   選択から、書き出すモデルを決める (エフェクト・カメラは除く)
    - is_static          動かない物か (動かない物は 1 フレーム分だけ書く。背景を全フレーム書くと、とても大きくなる)
    - describe_surface   普通のマテリアル (lambert・standardSurface・aiStandardSurface など) → 色とテクスチャ
"""
from __future__ import absolute_import

import os

from . import export_models as em

TEXTURE_BAKE_SIZE = 512      # そのまま使えない絵 (別々の色と不透明度の絵など) を焼く大きさ
SHADE = 0.35                 # ふちの暗さ (正面の色に掛ける)。ライトが無くても形が分かるように、見る向きで陰を付ける
# マテリアルの色・不透明度のアトリビュート (あった物を使う。Maya・Arnold・USD・V-Ray・Redshift・RenderMan)
COLOR_ATTRS = ("baseColor", "base_color", "diffuseColor", "diffuse_color", "color")
OPACITY_ATTRS = ("opacity", "geometryOpacity", "opacityMap", "opacity_color", "presence")
TRANSPARENCY_ATTR = "transparency"
FILE_TYPES = {"file": "fileTextureName", "psdFileTex": "fileTextureName", "aiImage": "filename"}
# Unreal Engine がそのまま読める絵
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tga", ".bmp", ".exr", ".hdr", ".psd", ".tif", ".tiff")
_TIME_TYPES = ("time", "expression")
_TIME_CURVES = ("animCurveTL", "animCurveTA", "animCurveTT", "animCurveTU")


# ---------------------------------------------------------------- 選択 → モデル
def blocked_nodes(cmds, mu):
    """モデルとして書き出さない物 (ダミーエフェクトのルートと、カメラ) のロングネーム。"""
    nodes = list(cmds.ls(mu.all_effect_roots(), long=True, allPaths=True) or []) if mu.all_effect_roots() else []
    for shape in cmds.ls(type="camera", long=True, allPaths=True) or []:
        nodes.append(shape.rsplit("|", 1)[0])
    return set(nodes)


def _inside(path, nodes):
    parts = path.split("|")
    return any("|".join(parts[:i]) in nodes for i in range(2, len(parts) + 1))


def selected_objects(cmds, blocked):
    """選択中の物から、書き出すモデルのルート (トランスフォームのロングネーム)。親と子の両方が選ばれていれば親だけ。"""
    picked = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        if not cmds.objectType(node, isAType="dagNode"):
            continue
        if cmds.objectType(node, isAType="shape"):      # 面や頂点を選んでいる時
            node = node.rsplit("|", 1)[0]
        if node and node not in picked and not _inside(node, blocked):
            picked.append(node)
    chosen = set(picked)
    return [n for n in picked if not _inside(n.rsplit("|", 1)[0], chosen) and object_meshes(cmds, n, blocked)]


def object_meshes(cmds, root, blocked):
    """root の下の、書き出すメッシュ (エフェクト・カメラの下の物と、ずっと隠れている物は除く)。"""
    hidden = {}

    def is_hidden(node):
        if node not in hidden:
            plug = node + ".visibility"
            hidden[node] = not cmds.getAttr(plug) and not cmds.listConnections(plug, source=True, destination=False)
        return hidden[node]

    out = []
    for path in em.mesh_paths(cmds, root):
        parts = path.split("|")
        if _inside(path, blocked) or any(is_hidden("|".join(parts[:i])) for i in range(2, len(parts) + 1)):
            continue
        out.append(path)
    return out


def nested_blocked(root, blocked):
    """root の下にある、一緒に書き出してはいけない物 (一番上の物だけ)。"""
    inside = [n for n in blocked if n.startswith(root + "|")]
    return sorted(n for n in inside if not _inside(n.rsplit("|", 1)[0], set(inside)))


def is_static(cmds, root, meshes):
    """root の形・位置・表示が、時間で変わらないか。上流に時間で動く物が 1 つでもあれば False (迷ったら「動く」)。"""
    nodes = set()
    for path in [root] + list(meshes):
        parts = path.split("|")
        nodes.update("|".join(parts[:i]) for i in range(2, len(parts) + 1))
    seen, frontier = set(nodes), sorted(nodes)
    while frontier:
        found = cmds.listConnections(frontier, source=True, destination=False, skipConversionNodes=False) or []
        new = set(cmds.ls(list(set(found)), long=True) or []) - seen
        if not new:
            return True
        for node in list(new):
            if "|" in node:            # 別の物につながっている時 (コンストレインなど) は、その親の動きも見る
                parts = node.split("|")
                new.update("|".join(parts[:i]) for i in range(2, len(parts)))
        new -= seen
        batch = sorted(new)
        if cmds.ls(batch, type=_TIME_TYPES):
            return False
        if any(_curve_moves(cmds, c) for c in cmds.ls(batch, type=_TIME_CURVES) or []):
            return False
        seen |= new
        frontier = batch
    return True


def _curve_moves(cmds, curve):
    values = cmds.keyframe(curve, query=True, valueChange=True) or []
    return bool(values) and max(values) - min(values) > 1e-6


# ---------------------------------------------------------------- マテリアル → 色とテクスチャ
def describe_surface(cmds, group, frames, folder, folder_name, textures):
    """シェーディンググループ → export_models.describe_material と同じ形の説明。

    陰影の無い色のままだと、形が分からない。そこで「正面は元の色、ふちは暗い色」の塗り分け (toon の 0〜1 のなめらかな物) にする。
    surfaceShader などの陰影の無いマテリアルと、色のアトリビュートが分からない物は、describe_material に任せる。
    """
    shader = _shader(cmds, group)
    color = _first_attr(cmds, shader, COLOR_ATTRS) if shader else None
    if not color:
        return em.describe_material(cmds, group, frames, folder, folder_name, textures)
    inverse = cmds.attributeQuery(TRANSPARENCY_ATTR, node=shader, exists=True)
    opacity = TRANSPARENCY_ATTR if inverse else _first_attr(cmds, shader, OPACITY_ATTRS)
    out = {"name": group, "shader": shader, "texture": None, "texture_source": None,
           "toon": {"range": [0.0, 1.0]}, "_alpha_texture": False}
    color_tex = _color_textured(cmds, shader, color)
    alpha_tex = bool(opacity) and em._has_texture(cmds, shader, opacity)
    tex = _first_file(cmds, "%s.%s" % (shader, color)) if color_tex else None
    same_file = bool(tex) and alpha_tex and _uses_alpha_of(cmds, shader, opacity, tex)
    flat = None               # 絵の代わりの、動かない色
    if tex and (not alpha_tex or same_file):
        source = _image_path(cmds, tex)
        if source and source.lower().endswith(IMAGE_EXTENSIONS):
            out["texture"] = folder_name + "/" + em._copy_texture(source, folder, textures)
            out["texture_source"] = "file"
            out["_alpha_texture"] = same_file
    if (color_tex or alpha_tex) and not out["texture"]:
        tex = None
        missing = color_tex and _missing_image(cmds, "%s.%s" % (shader, color))
        size = TEXTURE_BAKE_SIZE if _first_file(cmds, "%s.%s" % (shader, color if color_tex else opacity)) \
            else em.BAKE_SIZE
        rgb = _sample_input(cmds, shader, color, size) if color_tex and not missing else None
        trans = _sample_input(cmds, shader, opacity, size) if alpha_tex else None
        if trans and not inverse:
            trans = [tuple(1.0 - c for c in t) for t in trans]
        if missing:
            flat = (0.5, 0.5, 0.5)           # 絵のファイルが見つからない
        elif rgb and em._uniform(rgb):
            flat, rgb = rgb[0], None
        if rgb or trans:
            name = em._unique(em._safe_name(group) + "_baked", set(n.lower() for n in textures.values())) + ".png"
            textures["baked:" + group] = name
            em.bake_png(rgb, trans, os.path.join(folder, name), size)
            out["texture"] = folder_name + "/" + name
            out["texture_source"] = "baked"
            out["_alpha_texture"] = trans is not None
    place = None
    if tex and cmds.nodeType(tex) != "aiImage":
        place = (cmds.listConnections(tex + ".uvCoord", source=True, destination=False,
                                      type="place2dTexture") or [None])[0]
    gain = tex + ".colorGain" if tex and cmds.nodeType(tex) != "aiImage" else None

    def sample(f):
        s = {"opacity": 1.0, "uv_repeat": (1.0, 1.0), "uv_offset": (0.0, 0.0)}
        if gain:
            s["color"] = cmds.getAttr(gain, time=f)[0]
        elif color_tex:
            s["color"] = flat or (1.0, 1.0, 1.0)
        else:
            s["color"] = _triple(cmds.getAttr("%s.%s" % (shader, color), time=f))
        s["shade_color"] = tuple(c * SHADE for c in s["color"])
        if opacity and not alpha_tex:
            value = sum(_triple(cmds.getAttr("%s.%s" % (shader, opacity), time=f))) / 3.0
            s["opacity"] = min(1.0, max(0.0, 1.0 - value if inverse else value))
        if place:
            s["uv_repeat"] = cmds.getAttr(place + ".repeatUV", time=f)[0]
            s["uv_offset"] = cmds.getAttr(place + ".offset", time=f)[0]
        return s
    out["track"] = em.xc.make_track(frames, [sample(f) for f in frames])
    return out


def _shader(cmds, group):
    for attr in ("surfaceShader", "aiSurfaceShader"):
        if cmds.attributeQuery(attr, node=group, exists=True):
            found = cmds.listConnections("%s.%s" % (group, attr), source=True, destination=False) or []
            if found:
                return found[0]
    return None


def _first_attr(cmds, node, names):
    for name in names:
        if cmds.attributeQuery(name, node=node, exists=True):
            return name
    return None


def _triple(value):
    """getAttr の結果 (色なら [(r, g, b)]、数なら数) → (r, g, b)。"""
    if isinstance(value, (list, tuple)):
        value = value[0]
    return tuple(value[:3]) if isinstance(value, (list, tuple)) else (value,) * 3


def _color_textured(cmds, shader, attr):
    return em._has_texture(cmds, shader, attr) or _first_file(cmds, "%s.%s" % (shader, attr)) is not None


def _sources(cmds, plug):
    node, attr = plug.split(".", 1)
    plugs = [plug] + ["%s.%s" % (node, c) for c in cmds.attributeQuery(attr, node=node, listChildren=True) or []]
    out = []
    for p in plugs:
        out.extend(cmds.listConnections(p, source=True, destination=False) or [])
    return out


def _sample_input(cmds, shader, attr, size):
    """shader.attr (入力) を UV の格子で評価した色の一覧。入力は直接評価できないので、つながっている元の出力を評価する。"""
    def source(plug):
        return (cmds.listConnections(plug, source=True, destination=False, plugs=True) or [None])[0]
    plug = "%s.%s" % (shader, attr)
    whole = source(plug)
    if whole:
        return em._sample(whole, size)
    fixed = _triple(cmds.getAttr(plug))
    channels = []           # R・G・B が別々につながっている時
    for i, child in enumerate(cmds.attributeQuery(attr, node=shader, listChildren=True) or []):
        part = source("%s.%s" % (shader, child))
        channels.append([c[0] for c in em._sample(part, size)] if part else [fixed[i]] * (size * size))
    return list(zip(*channels[:3]))


def _first_file(cmds, plug):
    """plug の上流で、一番近い画像のノード (色の調整のノードなどは飛ばして、元の絵を使う)。"""
    level, seen = _sources(cmds, plug), set()
    while level:
        following = []
        for node in level:
            if node in seen:
                continue
            seen.add(node)
            if cmds.nodeType(node) in FILE_TYPES:
                return node
            if not cmds.objectType(node, isAType="dagNode"):
                following.extend(cmds.listConnections(node, source=True, destination=False) or [])
        level = following
    return None


def _image_path(cmds, node):
    """画像のノードの、実際にあるファイル。無ければ None。UDIM は、ノードに書いてある 1 枚だけ。"""
    path = cmds.getAttr("%s.%s" % (node, FILE_TYPES[cmds.nodeType(node)])) or ""
    path = path.replace("<UDIM>", "1001").replace("<udim>", "1001")
    for candidate in (path, cmds.workspace(expandName=path) if path else ""):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def _missing_image(cmds, plug):
    node = _first_file(cmds, plug)
    return node is not None and _image_path(cmds, node) is None


def _uses_alpha_of(cmds, shader, opacity, tex):
    """不透明度が、色と同じ絵の透明度から直接来ているか。"""
    plugs = ["%s.%s" % (shader, opacity)]
    plugs += ["%s.%s" % (shader, c) for c in cmds.attributeQuery(opacity, node=shader, listChildren=True) or []]
    found = []
    for plug in plugs:
        found.extend(cmds.listConnections(plug, source=True, destination=False, plugs=True) or [])
    if not found or cmds.nodeType(tex) == "aiImage" or cmds.getAttr(tex + ".alphaIsLuminance"):
        return False
    return all(p.split(".", 1)[0] == tex and p.split(".", 1)[1].startswith(("outTransparency", "outAlpha"))
               for p in found)
