# -*- coding: utf-8 -*-
"""HumanIK のキャラクターを全部 FBX に書き出す (Maya 用)。

使い方 (どちらか):
    1. このファイルを Maya のスクリプト エディタ (Python タブ) で開いて実行する → ウインドウが開く
    2. Python から:
           import sys; sys.path.insert(0, r"<このフォルダ>")
           import maya_export; maya_export.show()
       ウインドウなしなら maya_export.export_characters(r"D:/shots/cut010")

書き出し先にできる物:
    <キャラクター>.fbx     キャラクターごと (毎フレームにベイクした動き + スケルトン。「メッシュも」ならメッシュも)
    <キャラクター>_ref.fbx 「骨の動きだけ」の時: 基準のポーズ (HumanIK の T ポーズ) の骨格。Unreal の完成モデルへ動きを移す時に使う
    <キャラクター>_bindpose.fbx  選んだ時: バインドポーズのモデル (骨格 + メッシュ。動きなし)。Unreal の読み込みスクリプトは使わない
    bg/<BG>.fbx            BG (選んだ時。グループごと。動く物は、部品ごとの骨に動きを移した物)
    cache/                 Dummy Effect Maker のエフェクトと、FBX にできない動く BG (形と動きの Alembic・テクスチャ・読み込みの部品)
    hik_characters.json    フレーム範囲・fps・キャラクター・BG・エフェクトの一覧・カメラ (位置・向き・焦点距離を毎フレーム) (Unreal 側のスクリプトが読む)
    import_hik_to_unreal.py  Unreal Engine の中で動かす読み込みスクリプト

シーンは変えない (ベイクは FBX プラグインが書き出しのファイルにだけ行う。コントロールリグやキーはそのまま残る)。
"""
from __future__ import print_function

import io
import json
import os
import pathlib
import re
import shutil
import webbrowser

from maya import cmds, mel
import maya.api.OpenMaya as om

FORMAT_VERSION = 5
MANIFEST = "hik_characters.json"
IMPORTER = "import_hik_to_unreal.py"
MANUAL = "manual.html"
WINDOW = "hikToUnrealWindow"
TAIL = 2      # 終わりに足すフレーム数。Unreal はアニメーションの長さちょうどの時刻で先頭のポーズに戻るので、余分に書く
PROXY_SUFFIX = "_hikProxy"
REF_SUFFIX = "_ref"
BIND_SUFFIX = "_bindpose"
REF_NAMESPACE = "hikRefTemp"
BG_FOLDER = "bg"             # BG の FBX
CACHE_FOLDER = "cache"       # エフェクトと、動く BG の Alembic
EFFECT_TYPE_ATTR = "dfxEffectType"      # Dummy Effect Maker のエフェクトの印 (ルートに付いている)
EFFECT_OWNED_ATTR = "dfxOwned"          # エフェクトが作ったノード (ルートの外の物も)
NOT_EFFECTS = ("composition_guide",)    # 画面で見るだけの物 (前の版の構図ガイド)
CONTENTS = (("mesh", u"メッシュも書き出す"),
            ("anim", u"骨の動きだけ (Unreal の完成モデルに割り当てる)"))
EDIT_MODES = (("fk", u"全部のボーンにキー (FK Control Rig にベイク)"),
              ("layered", u"元の動き + 調整用レイヤー (FK Control Rig)"),
              ("none", u"編集用のリグは作らない"))


MOVING_FORMATS = (("fbx", u"FBX (Unreal で動きを編集できる)"),
                  ("alembic", u"Alembic (再生だけ。変形もそのまま)"))


class ExportError(Exception):
    """使う人に見せるエラー。"""


# ================================================================ キャラクターを調べる
def _long(node):
    return cmds.ls(node, long=True)[0]


def _parents(path):
    """上の階層を、近い方から順に (ロング ネーム)。"""
    parts = path.split("|")
    return ["|".join(parts[:i]) for i in range(len(parts) - 1, 1, -1)]


def hik_bones(character):
    """HumanIK の定義 {HIK の名前: ジョイントのロング ネーム}。"""
    pairs = cmds.listConnections(character, source=True, destination=False, connections=True, shapes=False) or []
    bones = {}
    for plug, node in zip(pairs[::2], pairs[1::2]):
        if cmds.objectType(node, isAType="transform"):
            bones[plug.split(".", 1)[1]] = _long(node)
    return bones


def skeleton_root(bones):
    """いちばん上のジョイント。Hips の上をたどる (間にグループがはさまっていてもよい)。"""
    hips = bones.get("Hips")
    if not hips:
        return None
    root = hips
    for path in _parents(hips):
        if cmds.nodeType(path) == "joint":
            root = path
    return root


def _visible(path):
    """visibility アトリビュートだけを見る (表示レイヤーで隠した物は「見える」扱い)。"""
    return all(cmds.getAttr(p + ".visibility") for p in [path] + _parents(path))


def skeleton_joints(root):
    return [root] + (cmds.listRelatives(root, allDescendents=True, fullPath=True, type="joint") or [])


def character_meshes(joints):
    """(スキニングされたメッシュ, ジョイントの下に直接置かれたメッシュ, 骨格の外のインフルエンス)。どれもトランスフォーム。"""
    inside = set(joints)
    skinned, outside = [], set()
    clusters = []
    for i in range(0, len(joints), 200):
        clusters += cmds.listConnections(joints[i:i + 200], source=False, destination=True, type="skinCluster") or []
    for cluster in sorted(set(clusters)):
        others = [_long(j) for j in cmds.skinCluster(cluster, query=True, influence=True) or []]
        outside.update(j for j in others if j not in inside)
        for shape in cmds.skinCluster(cluster, query=True, geometry=True) or []:
            if cmds.nodeType(shape) != "mesh" or cmds.getAttr(shape + ".intermediateObject"):
                continue
            skinned.append(cmds.listRelatives(shape, parent=True, fullPath=True)[0])
    rigid, effects = [], effect_nodes()      # 骨に付けたエフェクトは、キャラクターのメッシュではない
    for shape in cmds.listRelatives(joints[0], allDescendents=True, fullPath=True, type="mesh") or []:
        parent = shape.rsplit("|", 1)[0]
        if not cmds.getAttr(shape + ".intermediateObject") and parent not in skinned and not _inside(parent, effects):
            rigid.append(parent)
    return sorted(set(skinned)), sorted(set(rigid)), sorted(outside)


def material_colors(meshes):
    """メッシュのマテリアルの基本の色 {マテリアル名: {"color": [r, g, b], "texture": ファイルのパスか None}}。

    FBX では Standard Surface や Arnold のマテリアルの色が Unreal に伝わらない (黒くなる) ので、別に渡す。
    """
    result = {}
    shapes = cmds.listRelatives(meshes, shapes=True, noIntermediate=True, fullPath=True, type="mesh") or []
    groups = set(cmds.listConnections(shapes, type="shadingEngine") or [])
    for group in sorted(groups):
        for shader in cmds.listConnections(group + ".surfaceShader", source=True, destination=False) or []:
            attribute = next((a for a in ("baseColor", "base_color", "color")
                              if cmds.attributeQuery(a, node=shader, exists=True)), None)
            if attribute is None:
                continue
            plug = "%s.%s" % (shader, attribute)
            files = []
            if cmds.listConnections(plug, source=True, destination=False):
                files = [n for n in cmds.listHistory(plug) or [] if cmds.nodeType(n) == "file"]
            # マスクなどを混ぜている時は、名前が色らしい物を優先する
            paths = [cmds.getAttr(n + ".fileTextureName") or "" for n in files]
            likely = [p for p in paths if re.search(r"dif|alb|base|col", os.path.basename(p), re.I)]
            path = next(iter(likely + paths), "") or None
            if path and not os.path.isfile(path):
                path = cmds.workspace(expandName=path)
            value = cmds.getAttr(plug)
            result[shader.split(":")[-1]] = {
                # 何かがつながっていて絵が見つからない時の値は黒なので、灰色にする
                "color": [0.5] * 3 if cmds.listConnections(plug, source=True, destination=False) else list(value[0]),
                "texture": path.replace("\\", "/") if path and os.path.isfile(path) else None}
    return result


def _file_name(text):
    """ファイルとアセットの名前に使える文字だけにする (Unreal のアセット名に合わせて英数字と _ だけ)。"""
    return re.sub(r"[^0-9A-Za-z_]+", "_", text).strip("_") or "character"


def find_characters():
    """シーンの HumanIK キャラクターの一覧。同じ骨格を 2 つの定義が使っている時は、はじめの 1 つだけ ready。"""
    result, names, roots = [], set(), {}
    for node in sorted(cmds.ls(type="HIKCharacterNode") or []):
        bones = hik_bones(node)
        root = skeleton_root(bones)
        base = name = _file_name(node.replace(":", "_"))
        count = 2
        while name.lower() in names:
            name = "%s_%d" % (base, count)
            count += 1
        names.add(name.lower())
        item = {"node": node, "name": name, "bones": bones, "root": root, "problem": None}
        if root is None:
            item["problem"] = u"定義に Hips が割り当てられていません"
        elif root in roots:
            item["problem"] = u"%s と同じ骨格です" % roots[root]
        else:
            roots[root] = node
        result.append(item)
    return result


# ================================================================ メッシュの無いキャラクター用の仮の形
def _bone_mesh(children):
    """ジョイントのローカル空間で、子の方へ伸びる 8 面体 (子が無ければ小さい 8 面体) の (点, 面の頂点数, 面の頂点)。"""
    points, connects = [], []
    for tip, width in children:
        tip = om.MVector(tip)
        axis = tip.normal()
        side = axis ^ (om.MVector(0, 1, 0) if abs(axis.y) < 0.9 else om.MVector(1, 0, 0))
        side.normalize()
        up = axis ^ side
        middle = tip * 0.2
        base = len(points)
        points += [om.MPoint(0, 0, 0)]
        points += [om.MPoint(middle + v * width) for v in (side, up, side * -1.0, up * -1.0)]
        points += [om.MPoint(tip)]
        for i in range(4):
            a, b = base + 1 + i, base + 1 + (i + 1) % 4
            connects += [base, b, a, base + 5, a, b]
    return points, [3] * (len(connects) // 3), connects


def make_proxies(joints, height):
    """ジョイントごとに仮のメッシュを子として作る。戻り値は作ったトランスフォーム (書き出した後に消す)。"""
    created = []
    for joint in joints:
        scale = om.MTransformationMatrix(om.MMatrix(cmds.getAttr(joint + ".worldMatrix[0]"))).scale(om.MSpace.kWorld)
        unit = max(1e-6, abs(scale[0]))
        tips = []
        for child in cmds.listRelatives(joint, children=True, fullPath=True, type="joint") or []:
            tip = om.MVector(cmds.getAttr(child + ".translate")[0])
            if tip.length() * unit > height * 0.002:
                tips.append((tip, min(tip.length() * 0.2, height * 0.04 / unit)))
        if not tips:
            size = height * 0.015 / unit
            tips = [(om.MVector(size, 0, 0), size * 0.3)]
        points, counts, connects = _bone_mesh(tips)
        name = joint.split("|")[-1].split(":")[-1] + PROXY_SUFFIX
        transform = cmds.createNode("transform", name=name, parent=joint, skipSelect=True)
        transform = _long(transform)
        created.append(transform)
        selection = om.MSelectionList().add(transform)
        mesh = om.MFnMesh()
        mesh.create(points, counts, connects, parent=selection.getDependNode(0))
        shape = cmds.listRelatives(transform, shapes=True, fullPath=True)[0]
        cmds.sets(shape, edit=True, forceElement="initialShadingGroup")
    return created


# ================================================================ 基準のポーズの骨格 (Unreal で別のモデルへ動きを移す時の元)
def _stance(character, bones):
    """HumanIK の定義にある T ポーズ {ジョイント: ワールド行列}。定義がロックされていなければ空。"""
    if not cmds.getAttr(character + ".InputCharacterizationLock"):
        return {}
    result = {}
    for hik, joint in bones.items():
        if not cmds.attributeQuery(hik + "Tx", node=character, exists=True):
            continue
        t, r, k = [[cmds.getAttr("%s.%s%s%s" % (character, hik, kind, axis)) for axis in "xyz"] for kind in "TRS"]
        matrix = om.MTransformationMatrix()
        matrix.setScale(k, om.MSpace.kTransform)
        matrix.setRotation(om.MEulerRotation([om.MAngle(v, om.MAngle.kDegrees).asRadians() for v in r]))
        matrix.setTranslation(om.MVector(t), om.MSpace.kTransform)
        result[joint] = matrix.asMatrix()
    return result


def _bind_pose(joints):
    """スキニングした時のポーズ {ジョイント: ワールド行列}。"""
    result = {}
    for joint in joints:
        for plug in cmds.listConnections(joint + ".worldMatrix[0]", source=False, destination=True, plugs=True,
                                         type="skinCluster") or []:
            match = re.search(r"^(.*)\.matrix\[(\d+)\]$", plug)
            if match:
                value = cmds.getAttr("%s.bindPreMatrix[%s]" % match.groups())
                result[joint] = om.MMatrix(value).inverse()
                break
    return result


def _saved_pose(node):
    """Maya がジョイントに覚えているバインドポーズ (ワールド行列)。無ければ None。"""
    plug = node + ".bindPose"
    if cmds.nodeType(node) != "joint" or not cmds.listConnections(plug, source=True, destination=False):
        return None
    return om.MMatrix(cmds.getAttr(plug))


def rest_matrices(item, joints, bind_pose=False):
    """基準のポーズ [(ノード, ワールド行列)] を、上の階層から順に。骨格の上のグループも入る (Unreal では骨になるため)。

    bind_pose  HumanIK の T ポーズではなく、スキニングした時のポーズにする (スキニングが無ければ T ポーズ)
    """
    bind = _bind_pose(joints)
    stance = bind if bind and bind_pose else _stance(item["node"], item["bones"])
    above = list(reversed(_parents(item["root"])))
    nodes = set(joints)
    for joint in joints:
        nodes.update(p for p in _parents(joint) if p.startswith(item["root"] + "|"))
    world, result = {}, []
    for node in above + sorted(nodes, key=lambda n: n.count("|")):
        parent = world.get(node.rsplit("|", 1)[0], om.MMatrix())
        if node in above:
            # 置き場所 (移動・回転) は動きの方に入るので、大きさだけ残す
            local = om.MTransformationMatrix()
            local.setScale(cmds.getAttr(node + ".scale")[0], om.MSpace.kTransform)
            matrix = local.asMatrix() * parent
        elif node in stance:
            matrix = stance[node]
        else:
            up = node.rsplit("|", 1)[0]
            if node in bind and up in bind:
                local = bind[node] * bind[up].inverse()
            elif bind_pose and _saved_pose(node) and _saved_pose(up):      # スキニングされていない骨 (指先など)
                local = _saved_pose(node) * _saved_pose(up).inverse()
            elif cmds.nodeType(node) == "joint":      # 回転 0 (ジョイントの向きだけ) が作った時のポーズ
                local = om.MTransformationMatrix()
                local.setRotation(om.MEulerRotation([om.MAngle(v, om.MAngle.kDegrees).asRadians()
                                                     for v in cmds.getAttr(node + ".jointOrient")[0]]))
                local.setScale(cmds.getAttr(node + ".scale")[0], om.MSpace.kTransform)
                local.setTranslation(om.MVector(cmds.getAttr(node + ".translate")[0]), om.MSpace.kTransform)
                local = local.asMatrix()
            else:
                local = om.MMatrix(cmds.getAttr(node + ".matrix"))
            matrix = local * parent
        world[node] = matrix
        result.append((node, matrix))
    return result


def _copy_skeleton(rest):
    """rest_matrices の骨格を、仮のノードで作る (元の骨格は触らない)。戻り値は {元のノード: 仮のノード} (上の階層から順)。"""
    if not cmds.namespace(exists=":" + REF_NAMESPACE):
        cmds.namespace(add=":" + REF_NAMESPACE)
    made, worlds = {}, dict(rest)
    for node, matrix in rest:
        up = node.rsplit("|", 1)[0]
        kind = "joint" if cmds.nodeType(node) == "joint" else "transform"
        options = {"parent": made[up]} if up in made else {}
        new = _long(cmds.createNode(kind, name=":%s:%s" % (REF_NAMESPACE, node.split("|")[-1].split(":")[-1]),
                                    skipSelect=True, **options))
        if kind == "joint":
            cmds.setAttr(new + ".segmentScaleCompensate", False)
        local = matrix * worlds[up].inverse() if up in worlds else matrix
        cmds.xform(new, objectSpace=True, matrix=list(local))
        made[node] = new
    return made


def make_reference(item, joints, bind_pose=False):
    """基準のポーズの骨格に、仮のメッシュを付けた物を作る。戻り値は (一番上のノード, 書き出すノード)。"""
    nodes = list(_copy_skeleton(rest_matrices(item, joints, bind_pose)).values())
    top, new_joints = nodes[0], [n for n in nodes if cmds.nodeType(n) == "joint"]
    points = [cmds.xform(j, query=True, worldSpace=True, translation=True) for j in new_joints]
    height = max(max(p[a] for p in points) - min(p[a] for p in points) for a in range(3)) or 100.0
    return top, new_joints + make_proxies(new_joints, height)


def _remove_reference(top):
    if top and cmds.objExists(top):
        cmds.delete(top)
    if cmds.namespace(exists=":" + REF_NAMESPACE):
        cmds.namespace(removeNamespace=":" + REF_NAMESPACE, deleteNamespaceContent=True)


# ================================================================ バインドポーズの FBX
def _shape_targets(cluster, shape):
    """スキンより手前のブレンドシェイプの [(ノード, 名前, 今の値, {強さ: {頂点: ずれ}})]。ずれはメッシュの空間。"""
    skin = cmds.listConnections(cluster + ".input[%d].inputGeometry" % _geometry_index(cluster, shape),
                                source=True, destination=False, plugs=True) or []
    result = []
    for node in cmds.ls(cmds.listHistory(skin[0].split(".")[0], pruneDagObjects=True) if skin else [], type="blendShape") or []:
        envelope = cmds.getAttr(node + ".envelope")
        names = cmds.aliasAttr(node, query=True) or []
        names = dict(zip(names[1::2], names[::2]))
        for index in cmds.getAttr(node + ".weight", multiIndices=True) or []:
            group = "%s.inputTarget[0].inputTargetGroup[%d]" % (node, index)
            mask = dict((i, cmds.getAttr("%s.targetWeights[%d]" % (group, i)))
                        for i in cmds.getAttr(group + ".targetWeights", multiIndices=True) or [])
            steps = {}
            for item in cmds.getAttr(group + ".inputTargetItem", multiIndices=True) or []:
                plug = "%s.inputTargetItem[%d]" % (group, item)
                offsets = cmds.getAttr(plug + ".inputPointsTarget") or []
                ids = []
                for text in cmds.getAttr(plug + ".inputComponentsTarget") or []:
                    first, _, last = text[text.index("[") + 1:-1].partition(":")
                    ids += range(int(first), int(last or first) + 1)
                steps[(item - 5000) / 1000.0] = dict((i, om.MVector(*o[:3]) * mask.get(i, 1.0)) for i, o in zip(ids, offsets))
            if any(steps.values()):
                result.append((node, names.get("weight[%d]" % index, "target%d" % index),
                               cmds.getAttr("%s.weight[%d]" % (node, index)) * envelope, steps))
    return result


def _geometry_index(cluster, shape):
    import maya.api.OpenMayaAnim as oma
    return oma.MFnSkinCluster(om.MSelectionList().add(cluster).getDependNode(0)).indexForOutputShape(_dag(shape).node())


def _shape_offsets(value, steps):
    """ブレンドシェイプの値が value の時の {頂点: ずれ} (中間の形は、間を直線でつなぐ)。"""
    keys = sorted(set(steps) | set([0.0]))
    if len(keys) < 2 or not value:
        return {}
    high = next((i for i in range(1, len(keys)) if value <= keys[i]), len(keys) - 1)
    a, b = keys[high - 1], keys[high]
    ratio, low, up = (value - a) / (b - a), steps.get(a, {}), steps.get(b, {})
    zero = om.MVector()
    return dict((i, low.get(i, zero) * (1.0 - ratio) + up.get(i, zero) * ratio) for i in set(low) | set(up))


def _bind_mesh(path, made, worlds, notes):
    """スキニングされたメッシュの写しを、バインドポーズの骨格 (made) にスキニングする。戻り値はトランスフォーム。"""
    name, shape = path.split("|")[-1].split(":")[-1], _mesh_shape(path)
    skins = cmds.ls(cmds.listHistory(shape, pruneDagObjects=True) or [], type="skinCluster") or []
    if len(skins) > 1:
        notes.append(u"%s: スキンが重なっているので、1 つだけ使いました" % name)
    cluster = skins[0]
    data, count, influences, weights = _skin_data(cluster, shape)
    if om.MFnMesh(_dag(shape)).numVertices != count:
        notes.append(u"%s: スキンの後でポリゴンの数が変わっています。変わる前の形を書き出しました" % name)
    shapes = _shape_targets(cluster, shape)
    copied = _copy_mesh(name, shape, data, om.MMatrix())
    mesh = om.MFnMesh(_dag(_mesh_shape(copied)))
    points = [om.MVector(p) for p in mesh.getPoints()]      # ブレンドシェイプの今の値を引いて、元の形に戻す
    for _, _, value, steps in shapes:
        for i, offset in _shape_offsets(value, steps).items():
            points[i] = points[i] - offset
    geometry = om.MMatrix(cmds.getAttr(cluster + ".geomMatrix"))
    import maya.api.OpenMayaAnim as oma
    skin = oma.MFnSkinCluster(om.MSelectionList().add(cluster).getDependNode(0))
    bones, moves, outside = [], [], []
    for index, node in enumerate(influences):
        logical = skin.indexForInfluenceObject(_dag(node))
        before = om.MMatrix(cmds.getAttr("%s.bindPreMatrix[%d]" % (cluster, logical)))
        bone = next((p for p in [node] + _parents(node) if p in made and cmds.nodeType(made[p]) == "joint"), None)
        if bone is None:
            outside.append(node)
            bone = next(p for p in made if cmds.nodeType(made[p]) == "joint")
        bones.append(bone)
        # メッシュごとにバインドした時のポーズが違う時は、骨格のポーズに合わせて形も動かす
        moves.append(before * worlds[node] if node in worlds else om.MMatrix())
    if outside:
        notes.append(u"%s: 骨格の外のジョイントのウェイトは、一番上の骨に付けました: %s"
                     % (name, u", ".join(n.split("|")[-1] for n in outside[:5])))
    width = len(influences)
    same = all(m.isEquivalent(om.MMatrix(), 1e-3) for m in moves)

    def blend(i):
        """頂点 i を、バインドした時の形からワールドの形にする行列。"""
        if same:
            return geometry
        total, rows = sum(weights[i * width:(i + 1) * width]), [0.0] * 16
        for j in range(width):
            w = weights[i * width + j]
            if w:
                for k, v in enumerate(moves[j]):
                    rows[k] += v * w / total
        return geometry * om.MMatrix(rows) if total else geometry

    matrices = [geometry] * count if same else [blend(i) for i in range(count)]
    normals = None
    if any(mesh.isNormalLocked(i) for i in range(mesh.numNormals)):
        table, (counts, ids), corners = mesh.getNormals(), mesh.getNormalIds(), mesh.getVertices()[1]
        one = geometry.inverse().transpose()
        turns = dict((v, one if same else matrices[v].inverse().transpose()) for v in set(corners))
        normals = ([(om.MVector(table[n]) * turns[v]).normal() for n, v in zip(ids, corners)],
                   [f for f, c in enumerate(counts) for _ in range(c)], corners)
    world = [om.MPoint(p) * m for p, m in zip(points, matrices)]
    mesh.setPoints(om.MPointArray(world))
    if normals:
        mesh.setFaceVertexNormals(*normals)
    mesh.updateSurface()
    _copy_shapes(copied, shapes, world, matrices, notes)
    used = [b for b in made if b in bones]
    table = [0.0] * (count * len(used))
    columns = [used.index(b) for b in bones]
    for i in range(count):
        for j in range(width):
            w = weights[i * width + j]
            if w:
                table[i * len(used) + columns[j]] += w
    mine = _bind_skin(copied, [made[b] for b in used], table)
    cmds.setAttr(mine + ".skinningMethod", cmds.getAttr(cluster + ".skinningMethod"))
    return copied


def _copy_shapes(copied, shapes, world, matrices, notes):
    """ブレンドシェイプを、写しのメッシュに付ける (値は 0)。"""
    made = {}
    for node, name, _, steps in shapes:
        offsets = steps[1.0] if 1.0 in steps else steps[max(steps)]
        if len(steps) > 1:
            notes.append(u"%s: ブレンドシェイプの途中の形 (インビトウィーン) は入りません" % name)
        target = _long(cmds.duplicate(copied, name=name)[0])
        points = list(world)
        for i, offset in offsets.items():
            points[i] = world[i] + offset * matrices[i]
        om.MFnMesh(_dag(_mesh_shape(target))).setPoints(om.MPointArray(points))
        made.setdefault(node, []).append((target, name))
    for node, targets in made.items():
        label = node.split(":")[-1]
        new = cmds.blendShape([t for t, _ in targets] + [copied], name=":%s:%s" % (REF_NAMESPACE, label))[0]
        for index, (_, name) in enumerate(targets):
            if cmds.aliasAttr("%s.weight[%d]" % (new, index), query=True) != name:
                cmds.aliasAttr(name, "%s.weight[%d]" % (new, index))
        cmds.delete([t for t, _ in targets])
        if not cmds.objExists(":" + label):
            cmds.rename(new, ":" + label)


def _export_bind_pose(path, item, joints, meshes):
    """バインドポーズのモデル (骨格 + メッシュ。動きなし) を書き出す。元の骨格・メッシュは触らない。戻り値は注意の一覧。"""
    notes, moved, tops = [], [], []
    identifier = lambda node: cmds.ls(node, uuid=True)[0]
    here = lambda uuid: cmds.ls(uuid, long=True)[0]
    cmds.undoInfo(stateWithoutFlush=False)
    try:
        if not cmds.namespace(exists=":" + REF_NAMESPACE):
            cmds.namespace(add=":" + REF_NAMESPACE)
        cmds.namespace(set=":" + REF_NAMESPACE)
        if not _bind_pose(joints):
            notes.append(u"スキニングされていないので、HumanIK の T ポーズで書き出しました")
        if not meshes:
            top, _ = make_reference(item, joints, True)
            tops.append(identifier(top))
        else:
            rest = rest_matrices(item, joints, True)
            made, worlds = _copy_skeleton(rest), dict(rest)
            tops.append(identifier(next(iter(made.values()))))
            skinned = set(character_meshes(joints)[0])
            group = None
            for mesh in meshes:
                if mesh in skinned:
                    if group is None:
                        group = _long(cmds.createNode("transform", name=":%s:%s_mesh" % (REF_NAMESPACE, item["name"]), skipSelect=True))
                        tops.append(identifier(group))
                    cmds.parent(_bind_mesh(mesh, made, worlds, notes), group)
                else:      # 骨の下に直接置いた物は、同じ骨の下に置く
                    bone = next(p for p in _parents(mesh) if p in made)
                    data = om.MSelectionList().add(_mesh_shape(mesh) + ".outMesh").getPlug(0).asMObject()
                    copied = _copy_mesh(mesh.split("|")[-1].split(":")[-1], _mesh_shape(mesh), data, om.MMatrix())
                    copied = _long(cmds.parent(copied, made[bone], relative=True)[0])
                    cmds.xform(copied, objectSpace=True, matrix=list(
                        _dag(mesh).inclusiveMatrix() * _dag(bone).inclusiveMatrix().inverse()))
        # 仮の名前空間を外して、元と同じ骨の名前にする。一番上で名前がぶつかる物は、書き出す間だけ別の名前にする
        cmds.namespace(set=":")
        for uuid in tops:
            clean = here(uuid).split("|")[-1].split(":")[-1]
            if cmds.objExists("|" + clean):
                if cmds.referenceQuery("|" + clean, isNodeReferenced=True) or cmds.lockNode("|" + clean, query=True)[0]:
                    notes.append(u"%s: 同じ名前の物があるので、名前の前に %s: が付きました" % (clean, REF_NAMESPACE))
                    continue
                moved.append((identifier("|" + clean), clean))
                cmds.rename("|" + clean, ":%s_hikMoved" % clean)
            cmds.rename(here(uuid), ":" + clean)
        for uuid in tops:
            for child in sorted(cmds.listRelatives(here(uuid), allDescendents=True, fullPath=True, type="transform") or [],
                                key=lambda n: -n.count("|")):
                cmds.rename(child, ":" + child.split("|")[-1].split(":")[-1])
        nodes = []
        for uuid in tops:
            nodes += cmds.listRelatives(here(uuid), allDescendents=True, fullPath=True, type="transform") or []
            if cmds.nodeType(here(uuid)) == "joint":
                nodes.append(here(uuid))
        _fbx("FBXExportBakeComplexAnimation -v false")
        _export_fbx(path, nodes)
    finally:
        _fbx("FBXExportBakeComplexAnimation -v true")
        cmds.namespace(set=":")
        for uuid in tops:
            if cmds.ls(uuid):
                cmds.delete(here(uuid))
        _remove_reference(None)
        for uuid, name in moved:
            cmds.rename(here(uuid), ":" + name)
    return notes


# ================================================================ BG とエフェクト
def _shared():
    """Dummy Effect Maker のモデルの書き出し (写し) の (export_models, export_objects)。"""
    try:
        if globals().get("__package__"):
            from ._dfx.tools import export_models, export_objects
        else:
            from _dfx.tools import export_models, export_objects
    except ImportError:
        raise ExportError(u"_dfx フォルダが見つかりません。hik_to_unreal フォルダごと入れ直してください")
    return export_models, export_objects


def _inside(path, nodes):
    """path か、その上の階層が nodes (ロング ネームの集まり) に入っているか。"""
    return path in nodes or any(p in nodes for p in _parents(path))


def _effect_roots():
    return [r for r in cmds.ls("*." + EFFECT_TYPE_ATTR, objectsOnly=True, recursive=True, long=True) or []
            if cmds.objectType(r, isAType="transform")]


def effect_nodes():
    """エフェクトのルートと、エフェクトが作ったルートの外の物 (ロング ネームの集まり)。BG やキャラクターには入れない。"""
    nodes = set(_effect_roots())
    for root in list(nodes):
        if cmds.attributeQuery(EFFECT_OWNED_ATTR, node=root, exists=True):
            owned = cmds.listConnections("%s.%s" % (root, EFFECT_OWNED_ATTR), source=True, destination=False) or []
            nodes.update(cmds.ls(owned, long=True, type="transform") or [])
    return nodes


def find_effects():
    """Dummy Effect Maker のエフェクトのうち、形のある物 (風・画ぶれなどは入らない)。"""
    result = []
    for root in _effect_roots():
        if cmds.getAttr("%s.%s" % (root, EFFECT_TYPE_ATTR)) not in NOT_EFFECTS \
                and cmds.listRelatives(root, allDescendents=True, type="mesh", noIntermediate=True, fullPath=True):
            result.append(cmds.ls(root)[0])
    return sorted(result)


def _scene_meshes():
    """見えているメッシュのトランスフォーム (インスタンスは全部のパス)。途中で表示が変わる物は「見える」。"""
    hidden = {}

    def is_hidden(node):
        if node not in hidden:
            plug = node + ".visibility"
            hidden[node] = not cmds.getAttr(plug) and not cmds.listConnections(plug, source=True, destination=False)
        return hidden[node]

    result = {}
    for shape in cmds.ls(type="mesh", noIntermediate=True, long=True, allPaths=True) or []:
        node = shape.rsplit("|", 1)[0]
        if node not in result and not any(is_hidden(p) for p in [shape, node] + _parents(node)):
            result[node] = True
    return list(result)


def _background_table():
    """({BG のノード: [メッシュのトランスフォーム]}, BG に入れない物の集まり)。ロング ネーム。

    いちばん上のグループごとに 1 つ。キャラクターも入っているグループは、キャラクターの入っていない所まで下りて分ける。
    """
    blocked = effect_nodes()
    for shape in cmds.ls(type="camera", long=True, allPaths=True) or []:
        blocked.add(shape.rsplit("|", 1)[0])
    mixed = set()
    for item in find_characters():
        if item["root"]:
            body = character_meshes(skeleton_joints(item["root"]))[0] + [item["root"]]
            blocked.update(body)
            for node in body:
                mixed.update(_parents(node))
    meshes = [m for m in _scene_meshes() if not _inside(m, blocked)]
    own = set(meshes)
    table = {}
    for mesh in meshes:
        path = list(reversed(_parents(mesh))) + [mesh]
        # エフェクトやカメラが入っているだけなら分けない (分けるのは、キャラクターの入っているグループ)
        node = next(p for p in path if p not in mixed or p in own)
        table.setdefault(node, []).append(mesh)
    return table, blocked


def find_backgrounds():
    """書き出せる BG・小物: キャラクター・エフェクト以外の、見えているメッシュ。"""
    return sorted(cmds.ls(node)[0] for node in _background_table()[0])


def _unique_name(node, used):
    base = _file_name(node.split("|")[-1].replace(":", "_"))
    name, count = base, 2
    while name.lower() in used:
        name, count = "%s_%d" % (base, count), count + 1
    used.add(name.lower())
    return name


def _export_caches(folder, moving, effects, blocked, start, end):
    """動く BG とエフェクトを Alembic に書き出す (Dummy Effect Maker と同じ形)。戻り値は (models, {ノード: model})。"""
    models, _ = _shared()
    try:
        cmds.loadPlugin("AbcExport", quiet=True)
    except RuntimeError:
        raise ExportError(u"Alembic の書き出しプラグイン (AbcExport) を読み込めません。動く BG とエフェクトを選ばずに書き出してください")
    modified = cmds.file(query=True, modified=True)
    target = os.path.join(folder, CACHE_FOLDER)
    if not os.path.isdir(target):
        os.makedirs(target)
    try:
        return models.export_models(cmds, effects, list(range(start, end + 1)), os.path.join(target, "scene.json"),
                                    objects=moving, blocked=blocked)
    except Exception as e:
        if type(e).__name__ != "ToolError":
            raise
        raise ExportError(u"%s" % e)
    finally:
        cmds.file(modified=modified)


# ================================================================ 動く BG を FBX にする (部品ごとの骨に動きを移す)
class _NotRigid(Exception):
    """骨の動きでは表せない (Alembic にする)。"""


def _split(matrix, pivot, last=None, mirrored=False):
    """ワールド行列 → (回転と位置だけの行列, 3 軸の大きさ)。大きさ 0 の軸は、残りの軸か last (前の行列) から決める。

    位置はピボットの場所 (フリーズした物でも、Unreal のコントロールが物のそばに出る)。
    """
    axes = [om.MVector(*[matrix.getElement(r, c) for c in range(3)]) for r in range(3)]
    size = [a.length() for a in axes]
    sign = -1.0 if (axes[0] ^ axes[1]) * axes[2] < 0 else 1.0      # 鏡に写した物
    flat = [i for i, s in enumerate(size) if s <= 1e-9]
    if len(flat) == 1 and last is not None:      # 1 軸だけつぶれている: 残りの 2 軸に直角
        sign = -1.0 if mirrored else 1.0
        i, j = (flat[0] + 1) % 3, (flat[0] + 2) % 3
        axes[i], axes[j] = axes[i] * (sign / size[i]), axes[j] * (sign / size[j])
        axes[flat[0]] = (axes[i] ^ axes[j]).normal()
        x, y, z = axes
    elif not flat:
        x = axes[0] * (sign / size[0])
        y = axes[1] * (sign / size[1])
        y = (y - x * (x * y)).normal()
        z = x ^ y
    elif last is None:
        raise _NotRigid(u"大きさが 0")
    else:
        x, y, z = [om.MVector(*[last.getElement(r, c) for c in range(3)]) for r in range(3)]
    place = pivot * matrix
    rigid = om.MMatrix([x.x, x.y, x.z, 0, y.x, y.y, y.z, 0, z.x, z.y, z.z, 0, place.x, place.y, place.z, 1])
    return rigid, [s * sign for s in size]


def _dag(path):
    return om.MSelectionList().add(path).getDagPath(0)


def _mesh_shape(path):
    return cmds.listRelatives(path, shapes=True, noIntermediate=True, fullPath=True, type="mesh")[0]


def _raw_points(shape):
    """頂点の位置 (ローカル) をそのままのバイト列で (前のフレームと同じかを早く比べるため)。"""
    import ctypes
    import maya.OpenMaya as old      # getRawPoints は古い方の API にだけある
    selection, path = old.MSelectionList(), old.MDagPath()
    selection.add(shape)
    selection.getDagPath(0, path)
    mesh = old.MFnMesh(path)
    return ctypes.string_at(int(mesh.getRawPoints()), mesh.numVertices() * 12)


def _copy_mesh(name, shape, data, matrix):
    """メッシュ (data) の写しを、matrix で動かした位置で作る。マテリアルは shape と同じ。戻り値はトランスフォーム。"""
    transform = _long(cmds.createNode("transform", name=":%s:%s" % (REF_NAMESPACE, name), skipSelect=True))
    om.MFnMesh().copy(data, om.MSelectionList().add(transform).getDependNode(0))
    copied = _mesh_shape(transform)
    flipped = matrix.det3x3() < 0
    if flipped:
        cmds.polyNormal(copied, normalMode=0, userNormalMode=1, constructionHistory=False)
    mesh = om.MFnMesh(_dag(copied))
    normals = None
    if any(mesh.isNormalLocked(i) for i in range(mesh.numNormals)):
        turn = matrix.inverse().transpose()
        table = [(om.MVector(n) * turn).normal() * (-1.0 if flipped else 1.0) for n in mesh.getNormals()]
        counts, ids = mesh.getNormalIds()
        normals = ([table[i] for i in ids], [f for f, c in enumerate(counts) for _ in range(c)], mesh.getVertices()[1])
    mesh.setPoints(om.MPointArray([p * matrix for p in mesh.getPoints()]))
    if normals:
        mesh.setFaceVertexNormals(*normals)
    mesh.updateSurface()
    source = _dag(shape)
    shaders, faces = om.MFnMesh(source).getConnectedShaders(source.instanceNumber())
    groups = [om.MFnDependencyNode(s).name() for s in shaders] or ["initialShadingGroup"]
    if len(groups) == 1 or len(faces) != mesh.numPolygons:
        cmds.sets(copied, edit=True, forceElement=groups[0])
    else:
        for index, group in enumerate(groups):
            mine = ["%s.f[%d]" % (transform, i) for i, g in enumerate(faces) if g == index]
            if mine:
                cmds.sets(mine, edit=True, forceElement=group)
    return transform


def _skin_data(cluster, shape):
    """スキンの (元の形, 頂点数, インフルエンスのパス, ウェイト)。ウェイトは 頂点数 × インフルエンス数。"""
    import maya.api.OpenMayaAnim as oma
    skin = oma.MFnSkinCluster(om.MSelectionList().add(cluster).getDependNode(0))
    source = _dag(shape)
    plug = "%s.input[%d].inputGeometry" % (cluster, skin.indexForOutputShape(source.node()))
    data = om.MSelectionList().add(plug).getPlug(0).asMObject()
    count = om.MFnMesh(data).numVertices
    return data, count, [p.fullPathName() for p in skin.influenceObjects()], skin.getWeights(source, _vertices(count))[0]


def _vertices(count):
    component = om.MFnSingleIndexedComponent()
    vertices = component.create(om.MFn.kMeshVertComponent)
    component.setCompleteData(count)
    return vertices


def _bind_skin(copied, joints, weights=None):
    """写しのメッシュを joints にスキニングする。weights は 頂点数 × joints の数。戻り値は skinCluster。"""
    import maya.api.OpenMayaAnim as oma
    cluster = cmds.skinCluster(joints, copied, toSelectedBones=True, maximumInfluences=max(1, len(joints)),
                               obeyMaxInfluences=False)[0]
    if weights is not None:
        mine = oma.MFnSkinCluster(om.MSelectionList().add(cluster).getDependNode(0))
        order = [p.fullPathName() for p in mine.influenceObjects()]
        shape = _dag(_mesh_shape(copied))
        mine.setWeights(shape, _vertices(om.MFnMesh(shape).numVertices), om.MIntArray([order.index(j) for j in joints]),
                        om.MDoubleArray(weights), False)
    return cluster


class _MovingBackground(object):
    """動く BG 1 つ分。frames で sample を呼んだ後、build で仮の骨とメッシュを作る (元の物は触らない)。"""

    def __init__(self, node, name, meshes):
        self.node, self.name = node, name
        self.parts = []      # 表示されているメッシュ
        for path in sorted(meshes):
            shape = _mesh_shape(path)
            skins = cmds.ls(cmds.listHistory(shape, pruneDagObjects=True) or [], type="skinCluster") or []
            influences = [_long(j) for j in cmds.skinCluster(skins[0], query=True, influence=True) or []] if len(skins) == 1 else []
            switches = [p + ".visibility" for p in [shape, path] + _parents(path)
                        if cmds.listConnections(p + ".visibility", source=True, destination=False)]
            self.parts.append({"path": path, "shape": shape, "skin": skins[0] if influences else None,
                               "influences": influences, "switches": switches, "shown": set(), "raw": None, "deforms": False})
        self.matrices, self.pivots = {}, {}
        for path in [node] + [p for part in self.parts for p in [part["path"]] + part["influences"]]:
            for p in [path] + [a for a in _parents(path) if a.startswith(node + "|")]:
                if p not in self.matrices:
                    self.matrices[p] = []
                    self.pivots[p] = om.MFnTransform(_dag(p)).rotatePivot(om.MSpace.kTransform)
        self.paths = dict((p, _dag(p)) for p in self.matrices)
        self.joints, self.meshes = [], []

    def sample(self, inside):
        """今のフレームを調べる。inside は、フレーム範囲の中か (後ろに足した余分なフレームではないか)。"""
        for path, dag in self.paths.items():
            self.matrices[path].append(om.MMatrix(dag.inclusiveMatrix()))
        for part in self.parts:
            if inside:
                part["shown"].add(all(cmds.getAttr(s) for s in part["switches"]))
            if not part["deforms"]:
                raw = _raw_points(part["shape"])
                part["deforms"] = part["raw"] is not None and raw != part["raw"]
                part["raw"] = raw

    def _joint(self, path, name, parent, options):
        """path の動きを写した骨を作る。戻り値は {"joint", "rest", "ref", "rigid", "scale"}。"""
        matrices, pivot = self.matrices[path], self.pivots[path]
        volumes = [abs(m.det3x3()) for m in matrices]
        ref = 0 if volumes[0] >= max(volumes) * 0.25 else volumes.index(max(volumes))      # 形を決めるフレーム (大きさ 0 を避ける)
        rest, base = _split(options.get("bind") or matrices[ref], pivot)
        last, rigid, scale = _split(matrices[ref], pivot)[0], [], []
        mirrored = matrices[ref].det3x3() < 0
        for matrix in matrices:
            last, size = _split(matrix, pivot, last, mirrored)
            rigid.append(last)
            scale.append([a / b for a, b in zip(size, base)])
        joint = _long(cmds.createNode("joint", name=":%s:%s" % (REF_NAMESPACE, name), skipSelect=True,
                                      **({"parent": parent["joint"]} if parent else {})))
        cmds.setAttr(joint + ".segmentScaleCompensate", False)
        cmds.xform(joint, worldSpace=True, matrix=list(rest))
        self.joints.append(joint)
        return {"joint": joint, "rest": rest, "ref": ref, "rigid": rigid, "scale": scale, "parent": parent,
                "resized": max(abs(v - 1.0) for row in scale for v in row) > 1e-5}

    def build(self):
        """仮の骨とメッシュを作る。骨で表せなければ _NotRigid。"""
        import maya.api.OpenMayaAnim as oma
        for part in self.parts:
            if len(part["shown"]) > 1:
                raise _NotRigid(u"途中で表示が切り替わる")
            if part["deforms"] and not part["skin"]:
                raise _NotRigid(u"形が変わる")
        parts = [p for p in self.parts if True in p["shown"]]
        if not parts:
            raise _NotRigid(u"表示されていない")
        needed, binds = set([self.node]), {}
        for part in parts:
            ends = [part["path"]]
            if part["deforms"]:
                ends = part["influences"]
                skin = oma.MFnSkinCluster(om.MSelectionList().add(part["skin"]).getDependNode(0))
                for path in skin.influenceObjects():
                    index = skin.indexForInfluenceObject(path)
                    binds.setdefault(path.fullPathName(), om.MMatrix(
                        cmds.getAttr("%s.bindPreMatrix[%d]" % (part["skin"], index))).inverse())
            for path in ends:
                needed.update([path] + [a for a in _parents(path) if a in self.matrices])
        used, self.names, made = set(), {}, {}
        for path in sorted(needed | set(p["path"] for p in parts), key=lambda p: (p != self.node, p.count("|"), p)):
            self.names[path] = self.name if path == self.node else _unique_name(path, used | set([self.name.lower()]))
            used.add(self.names[path].lower())
        for path in sorted(needed, key=lambda p: (p != self.node, p.count("|"), p)):
            parent = next((made[a] for a in _parents(path) if a in made), made.get(self.node))
            made[path] = self._joint(path, self.names[path], parent, {"bind": binds.get(path)})
        leaves = {}

        def leaf(path):
            """path の形を付ける骨。大きさが変わる物は先の骨に分ける (Unreal では、親の大きさが子の位置をゆがめるため)。"""
            bone = made[path]
            if path not in leaves:
                if bone["resized"] and any(b["parent"] is bone for b in made.values()):
                    leaves[path] = self._joint(path, self.names[path] + "_size", bone, {"bind": binds.get(path)})
                else:
                    leaves[path] = bone
                leaves[path]["sized"] = True
            return leaves[path]

        for part in parts:
            weights, label = None, self.names[part["path"]] + "_geo"
            if part["deforms"]:
                data, count, influences, weights = _skin_data(part["skin"], part["shape"])
                if om.MFnMesh(_dag(part["shape"])).numVertices != count:
                    raise _NotRigid(u"形が変わる")
                bones = [leaf(p) for p in influences]
                copied = _copy_mesh(label, part["shape"], data, om.MMatrix(cmds.getAttr(part["skin"] + ".geomMatrix")))
            else:
                bones = [leaf(part["path"])]
                data = om.MSelectionList().add(part["shape"] + ".outMesh").getPlug(0).asMObject()
                copied = _copy_mesh(label, part["shape"], data, self.matrices[part["path"]][bones[0]["ref"]])
            self.meshes.append(copied)
            _bind_skin(copied, [b["joint"] for b in bones], weights)
            part["copy"] = _mesh_shape(copied)
        self.shown = parts
        self.bones = list(made.values()) + [b for b in leaves.values() if b not in made.values()]

    def animate(self, first):
        """骨に毎フレームのキーを打つ。"""
        import maya.api.OpenMayaAnim as oma
        for bone in self.bones:
            node = om.MSelectionList().add(bone["joint"]).getDependNode(0)
            columns, last = dict((a, []) for a in ("tx", "ty", "tz", "rx", "ry", "rz", "sx", "sy", "sz")), None
            for i, matrix in enumerate(bone["rigid"]):
                local = om.MTransformationMatrix(matrix * bone["parent"]["rigid"][i].inverse() if bone["parent"] else matrix)
                place, turn = local.translation(om.MSpace.kTransform), local.rotation()
                turn = turn if last is None else turn.closestSolution(last)
                last = turn
                size = bone["scale"][i] if bone.get("sized") else (1.0, 1.0, 1.0)
                for kind, values in (("t", place), ("r", (turn.x, turn.y, turn.z)), ("s", size)):
                    for axis, value in zip("xyz", values):
                        columns[kind + axis].append(value)
            times = om.MTimeArray([om.MTime(first + i, om.MTime.uiUnit()) for i in range(len(bone["rigid"]))])
            for name, values in columns.items():
                plug = om.MFnDependencyNode(node).findPlug(name, False)
                if max(values) - min(values) < 1e-9:
                    plug.setDouble(values[0])
                else:
                    curve = oma.MFnAnimCurve()
                    curve.create(plug)
                    curve.addKeys(times, values)

    def error(self):
        """今のフレームの、元の形とのずれ (許せる量に対する比)。"""
        worst = 0.0
        for part in self.shown:
            mine, real = [om.MFnMesh(_dag(s)).getPoints(om.MSpace.kWorld) for s in (part["copy"], part["shape"])]
            box = om.MBoundingBox()
            picked = range(0, len(real), max(1, len(real) // 2000))
            for i in picked:
                box.expand(real[i])
            allowed = max(0.01, max(box.width, box.height, box.depth) * 1e-4)
            worst = max([worst] + [(mine[i] - real[i]).length() / allowed for i in picked])
        return worst


def _export_moving(folder, rows, table, start, end):
    """動く BG を FBX に書き出す。rows は [(ノード, JSON の行)]。戻り値は、FBX にできなかった物 {ノード: 理由}。"""
    last, failed, ready = end + TAIL, {}, []
    items = [_MovingBackground(node, row["name"], table[node]) for node, row in rows]
    for frame in range(start, last + 1):
        cmds.currentTime(frame)
        for item in items:
            item.sample(frame <= end)
    if not cmds.namespace(exists=":" + REF_NAMESPACE):
        cmds.namespace(add=":" + REF_NAMESPACE)
    cmds.namespace(set=":" + REF_NAMESPACE)      # 一時的なノードを全部ここに入れて、後でまとめて消す
    for item in items:
        try:
            item.build()
            item.animate(start)
            ready.append(item)
        except _NotRigid as e:
            failed[item.node] = u"%s" % e
    for frame in sorted(set(start + (end - start) * i // 8 for i in range(9))):
        cmds.currentTime(frame)
        for item in ready:
            if item.node not in failed and item.error() > 1.0:
                failed[item.node] = u"形が変わる・ゆがむ"
    cmds.namespace(set=":")
    for name in ("BakeComplexAnimation", "Skins"):
        _fbx("FBXExport%s -v true" % name)
    for item in ready:
        if item.node not in failed:
            row = dict(rows)[item.node]
            row["file"], row["rig"] = "%s/%s.fbx" % (BG_FOLDER, item.name), True
            row["materials"] = material_colors([p["path"] for p in item.shown])
            _export_fbx(os.path.join(folder, BG_FOLDER, item.name + ".fbx"), item.joints + item.meshes)
    return failed


# ================================================================ カメラ
def find_cameras():
    """書き出せるカメラ [トランスフォーム]。作ったカメラが先、Maya に最初からある persp が最後。平行投影は入れない。"""
    made, startup = [], []
    for shape in cmds.ls(type="camera", long=True) or []:
        if cmds.getAttr(shape + ".orthographic"):
            continue
        node = cmds.listRelatives(shape, parent=True, fullPath=True)[0]
        (startup if cmds.camera(shape, query=True, startupCamera=True) else made).append(cmds.ls(node)[0])
    return made + startup


def view_camera():
    """今見ているビューのカメラ (トランスフォーム)。分からなければ None。"""
    if cmds.about(batch=True):
        return None
    panels = [cmds.getPanel(withFocus=True)] + (cmds.getPanel(visiblePanels=True) or [])
    for panel in panels:
        if panel and cmds.getPanel(typeOf=panel) == "modelPanel":
            camera = cmds.modelPanel(panel, query=True, camera=True)
            if camera and cmds.objExists(camera):
                if cmds.nodeType(camera) == "camera":
                    camera = cmds.listRelatives(camera, parent=True, fullPath=True)[0]
                return cmds.ls(camera)[0]
    return None


def default_cameras():
    """初めから選んでおくカメラ: 作ったカメラ全部。無ければ、今見ているビューのカメラ。"""
    cameras = find_cameras()
    made = [c for c in cameras if not cmds.camera(c, query=True, startupCamera=True)]
    return made or [c for c in cameras if c == view_camera()] or cameras[:1]


def _sensor(shape):
    """レンダリングの画面 (解像度ゲート) に写る範囲の、フィルムの大きさ (幅, 高さ) mm。"""
    width, height = [cmds.getAttr("%s.%sFilmAperture" % (shape, side)) * 25.4 for side in ("horizontal", "vertical")]
    width *= cmds.getAttr(shape + ".lensSqueezeRatio")
    aspect = cmds.getAttr("defaultResolution.deviceAspectRatio")
    fit = cmds.getAttr(shape + ".filmFit")      # 0 = 塗りつぶし、1 = 水平、2 = 垂直、3 = オーバースキャン
    wide = aspect >= width / height             # 画面の方が、フィルムより横長
    if fit == 1 or (fit == 0 and wide) or (fit == 3 and not wide):
        return [width, width / aspect]
    return [height * aspect, height]


def sample_cameras(cameras, start, end):
    """カメラの動きを毎フレーム調べる。戻り値は (JSON に書く一覧, 警告)。位置は cm、Y が上の空間。"""
    rows, warnings, names = [], [], set()
    z_up = cmds.upAxis(query=True, axis=True) == "z"

    def vector(x, y, z):
        return [x, z, -y] if z_up else [x, y, z]

    for node in cameras:
        shape = cmds.listRelatives(node, shapes=True, type="camera", fullPath=True)[0]
        base = _file_name(node.split("|")[-1])
        name, count = base, 2
        while name in names:
            name, count = "%s_%d" % (base, count), count + 1
        names.add(name)
        ignored = [label for attribute, label in (("horizontalFilmOffset", u"フィルムのオフセット"),
                                                  ("verticalFilmOffset", u"フィルムのオフセット"),
                                                  ("shakeEnabled", u"カメラ シェイク"),
                                                  ("filmRollValue", u"フィルムのロール"))
                   if abs(cmds.getAttr("%s.%s" % (shape, attribute))) > 1e-6]
        if ignored:
            warnings.append(u"%s: Unreal には移らない設定があります (%s)" % (node, u"・".join(sorted(set(ignored)))))
        rows.append((shape, om.MSelectionList().add(node).getDagPath(0),
                     {"name": name, "node": node, "position": [], "forward": [], "up": [], "focal": []}))
    for frame in range(start, end + 1):
        cmds.currentTime(frame)
        for shape, path, row in rows:
            matrix = path.inclusiveMatrix()
            row["position"].append(vector(*[matrix.getElement(3, i) for i in range(3)]))
            for key, axis in (("forward", om.MVector(0, 0, -1)), ("up", om.MVector(0, 1, 0))):
                direction = (axis * matrix).normal()
                row[key].append(vector(direction.x, direction.y, direction.z))
            row["focal"].append(cmds.getAttr(shape + ".focalLength") / cmds.getAttr(shape + ".cameraScale"))
            if frame == start:
                row["sensor"] = _sensor(shape)
                near = om.MDistance(cmds.getAttr(shape + ".nearClipPlane"), om.MDistance.uiUnit())
                row["near"] = near.asCentimeters()
    return [row for _, _, row in rows], warnings


# ================================================================ FBX
def _fbx(command):
    mel.eval(command)


def _fbx_setup(start, end, textures):
    flag = lambda value: "true" if value else "false"
    _fbx("FBXResetExport")
    for name, value in (("SmoothingGroups", True), ("HardEdges", False), ("Tangents", False), ("SmoothMesh", True),
                        ("Instances", False), ("ReferencedAssetsContent", True), ("Triangulate", False),
                        ("Shapes", True), ("Skins", True), ("SkeletonDefinitions", False), ("Constraints", False),
                        ("Cameras", False), ("Lights", False), ("EmbeddedTextures", textures),
                        ("InputConnections", False), ("IncludeChildren", False), ("InAscii", False),
                        ("UseSceneName", False)):
        _fbx("FBXExport%s -v %s" % (name, flag(value)))
    _fbx("FBXExportQuaternion -v resample")
    _fbx("FBXExportConvertUnitString cm")
    _fbx("FBXExportUpAxis %s" % cmds.upAxis(query=True, axis=True))
    _fbx("FBXExportBakeComplexAnimation -v true")
    _fbx("FBXExportBakeComplexStart -v %d" % start)
    _fbx("FBXExportBakeComplexEnd -v %d" % end)
    _fbx("FBXExportBakeComplexStep -v 1")
    _fbx("FBXExportBakeResampleAnimation -v true")
    _fbx("FBXExportApplyConstantKeyReducer -v false")


def _export_fbx(path, nodes):
    if os.path.isfile(path):
        os.remove(path)
    cmds.select(nodes, replace=True, noExpand=True)
    _fbx('FBXExport -f "%s" -s' % path.replace("\\", "/"))
    if not os.path.isfile(path):
        raise ExportError(u"FBX を書き出せませんでした: %s" % path)


def scene_fps():
    return om.MTime(1.0, om.MTime.kSeconds).asUnits(om.MTime.uiUnit())


def frame_range():
    """タイムスライダの再生範囲。"""
    return (int(round(cmds.playbackOptions(query=True, minTime=True))),
            int(round(cmds.playbackOptions(query=True, maxTime=True))))


def export_characters(folder, characters=None, start=None, end=None, edit_mode="fk", include_hidden=False,
                      textures=True, progress=None, content="mesh", cameras=None,
                      backgrounds=None, effects=None, moving_format="fbx", bind_pose=False):
    """HumanIK のキャラクターを書き出す。

    characters      HIKCharacterNode の名前の一覧。None なら全部
    start, end      フレーム範囲。None ならタイムスライダの再生範囲
    edit_mode       Unreal での編集のしかた ("fk" / "layered" / "none")
    include_hidden  非表示のメッシュも書き出す
    textures        テクスチャを FBX に埋め込む
    content         "mesh" = メッシュも / "anim" = 骨の動きだけ (Unreal の完成モデルに割り当てる)
    cameras         一緒に書き出すカメラ (トランスフォーム) の一覧。None ならカメラは書き出さない。初めの 1 台がカメラ カットになる
    backgrounds     一緒に書き出す BG・小物 (find_backgrounds の中から)。None なら書き出さない
    moving_format   動く BG の形式 ("fbx" / "alembic")。"fbx" でも、骨で表せない物 (変形・表示の切り替え) は Alembic にして知らせる
    bind_pose       バインドポーズのモデル (骨格 + メッシュ。動きなし) も <キャラクター>_bindpose.fbx に書き出す
    effects         一緒に書き出す Dummy Effect Maker のエフェクト (find_effects の中から)。None なら書き出さない
    戻り値: {"manifest": JSON のパス, "characters": [...], "warnings": [...]}
    """
    if edit_mode not in [key for key, _ in EDIT_MODES]:
        raise ExportError(u"edit_mode が正しくありません: %s" % edit_mode)
    if content not in [key for key, _ in CONTENTS]:
        raise ExportError(u"content が正しくありません: %s" % content)
    if moving_format not in [key for key, _ in MOVING_FORMATS]:
        raise ExportError(u"moving_format が正しくありません: %s" % moving_format)
    cameras = list(cameras or [])
    unknown = sorted(set(cameras) - set(find_cameras()))
    if unknown:
        raise ExportError(u"カメラがありません (平行投影のカメラは書き出せません): %s" % u", ".join(unknown))
    table, blocked = _background_table() if backgrounds else ({}, set())
    for label, chosen, known in ((u"BG", backgrounds, set(table)), (u"エフェクト", effects, set(_effect_roots()))):
        unknown = sorted(n for n in chosen or [] if not cmds.objExists(n) or _long(n) not in known)
        if unknown:
            raise ExportError(u"%sがありません: %s" % (label, u", ".join(unknown)))
    backgrounds = [_long(n) for n in backgrounds or []]
    effects = [_long(n) for n in effects or []]
    if backgrounds or effects:
        objects = _shared()[1]
    cmds.loadPlugin("fbxmaya", quiet=True)
    low, high = frame_range()
    start = low if start is None else int(start)
    end = high if end is None else int(end)
    if end < start:
        raise ExportError(u"フレーム範囲が正しくありません: %s - %s" % (start, end))
    found = find_characters()
    if not found:
        raise ExportError(u"シーンに HumanIK のキャラクターがありません")
    warnings = []
    if characters is not None:
        unknown = set(characters) - set(item["node"] for item in found)
        if unknown:
            raise ExportError(u"キャラクターがありません: %s" % u", ".join(sorted(unknown)))
        found = [item for item in found if item["node"] in characters]
    if backgrounds:
        kinds = [k for k in ("gpuCache", "aiStandIn") if k in cmds.allNodeTypes()]
        left = [n for n in cmds.ls(type=kinds) or [] if _visible(_long(n).rsplit("|", 1)[0])] if kinds else []
        if left:
            warnings.append(u"GPU キャッシュ・スタンドインは書き出せません (メッシュにしてください): %s" % u", ".join(left[:5]))
    targets = []
    for item in found:
        if item["problem"]:
            warnings.append(u"%s: 書き出しません (%s)" % (item["node"], item["problem"]))
        else:
            targets.append(item)
    if not targets:
        raise ExportError(u"書き出せるキャラクターがありません\n" + u"\n".join(warnings))
    if not os.path.isdir(folder):
        os.makedirs(folder)

    selection = cmds.ls(selection=True, long=True) or []
    time = cmds.currentTime(query=True)
    modified = cmds.file(query=True, modified=True)
    undo = cmds.undoInfo(query=True, state=True)
    exported, proxies, reference, camera_rows, bg_rows, moving = [], [], None, [], [], {}
    _fbx("FBXPushSettings")
    cmds.undoInfo(stateWithoutFlush=False)      # 一時的な物 (仮の形・選択) をアンドゥに残さない
    try:
        _fbx_setup(start, end + TAIL, textures)
        for index, item in enumerate(targets):
            if progress:
                progress(index, len(targets), item["node"])
            joints = skeleton_joints(item["root"])
            colors = {}
            if content == "anim":
                _export_fbx(os.path.join(folder, item["name"] + ".fbx"), joints)
                _fbx("FBXExportBakeComplexAnimation -v false")
                reference, nodes = make_reference(item, joints)
                _export_fbx(os.path.join(folder, item["name"] + REF_SUFFIX + ".fbx"), nodes)
                _remove_reference(reference)
                reference = None
                _fbx("FBXExportBakeComplexAnimation -v true")
            else:
                skinned, rigid, outside = character_meshes(joints)
                if outside:
                    warnings.append(u"%s: 骨格の外のジョイントにもスキニングされています (Unreal で正しく動かないことがあります): %s"
                                    % (item["node"], u", ".join(j.split("|")[-1] for j in outside[:5])))
                meshes = skinned + rigid
                if not include_hidden:
                    shown = [m for m in meshes if _visible(m)]
                    if shown:
                        meshes = shown
                    elif meshes:
                        warnings.append(u"%s: メッシュが全部非表示なので、非表示のまま全部書き出しました" % item["node"])
                if not meshes:
                    ys = [cmds.xform(j, query=True, worldSpace=True, translation=True) for j in joints]
                    height = max(max(p[a] for p in ys) - min(p[a] for p in ys) for a in range(3)) or 100.0
                    proxies = make_proxies(joints, height)
                    meshes = proxies
                    warnings.append(u"%s: メッシュが無いので、骨の形の仮のメッシュを付けました" % item["node"])
                colors = {} if meshes is proxies else material_colors(meshes)
                path = os.path.join(folder, item["name"] + ".fbx")
                _export_fbx(path, joints + [m for m in meshes])
                if proxies:
                    cmds.delete(proxies)
                    proxies = []
            if bind_pose:
                if content == "anim":
                    meshes = [m for kind in character_meshes(joints)[:2] for m in kind]
                    meshes = (meshes if include_hidden else [m for m in meshes if _visible(m)]) or meshes
                real = [m for m in meshes if not m.endswith(PROXY_SUFFIX)]
                for note in _export_bind_pose(os.path.join(folder, item["name"] + BIND_SUFFIX + ".fbx"), item, joints, real):
                    warnings.append(u"%s (バインドポーズ): %s" % (item["node"], note))
            exported.append({"name": item["name"], "node": item["node"], "file": item["name"] + ".fbx",
                             "reference": item["name"] + REF_SUFFIX + ".fbx" if content == "anim" else None,
                             "bind_pose": item["name"] + BIND_SUFFIX + ".fbx" if bind_pose else None,
                             "materials": colors,
                             "root": item["root"].split("|")[-1].split(":")[-1],
                             "hik": dict((key, value.split("|")[-1].split(":")[-1])
                                         for key, value in item["bones"].items())})
        if cameras:
            camera_rows, notes = sample_cameras(cameras, start, end)
            warnings.extend(notes)
        used = set()
        if backgrounds:
            cmds.currentTime(start)
            for name in ("BakeComplexAnimation", "Skins", "Shapes"):      # 今の形のまま書く
                _fbx("FBXExport%s -v false" % name)
        for node in backgrounds:
            name = _unique_name(node, used)
            row = {"name": name, "node": node}
            bg_rows.append(row)
            if progress:
                progress(len(bg_rows) - 1, len(backgrounds), node)
            # シェイプも渡す (トランスフォームだけだと、メッシュの変形が見えない)
            if not objects.is_static(cmds, node, table[node] + [_mesh_shape(m) for m in table[node]]):
                moving[node] = row
                continue
            if not os.path.isdir(os.path.join(folder, BG_FOLDER)):
                os.makedirs(os.path.join(folder, BG_FOLDER))
            row["file"] = "%s/%s.fbx" % (BG_FOLDER, name)
            row["materials"] = material_colors(table[node])
            _export_fbx(os.path.join(folder, BG_FOLDER, name + ".fbx"), table[node])
        if moving and moving_format == "fbx":
            if progress:
                progress(0, 1, u"動く BG")
            if not os.path.isdir(os.path.join(folder, BG_FOLDER)):
                os.makedirs(os.path.join(folder, BG_FOLDER))
            failed = _export_moving(folder, list(moving.items()), table, start, end)
            for node, reason in sorted(failed.items()):
                warnings.append(u"%s: FBX では表せないので、Alembic で書き出しました (%s)" % (cmds.ls(node)[0], reason))
            moving = dict((node, row) for node, row in moving.items() if node in failed)
    finally:
        cmds.namespace(set=":")
        if proxies:
            cmds.delete([p for p in proxies if cmds.objExists(p)])
        _remove_reference(reference)
        _fbx("FBXPopSettings")
        cmds.currentTime(time)
        selection = [s for s in selection if cmds.objExists(s)]
        if selection:
            cmds.select(selection, replace=True, noExpand=True)
        else:
            cmds.select(clear=True)
        if undo:
            cmds.undoInfo(stateWithoutFlush=True)
        cmds.file(modified=modified)

    caches, effect_rows = None, []
    if moving or effects:
        if progress:
            progress(0, 1, u"動く BG・エフェクト")
        caches, by_node = _export_caches(folder, sorted(moving), effects, blocked or effect_nodes(), start, end)
        for node, row in moving.items():
            if node in by_node:
                row["model"] = by_node[node]
        used = set()
        effect_rows = [{"name": _unique_name(node, used), "node": node, "model": by_node[node],
                        "type": cmds.getAttr("%s.%s" % (node, EFFECT_TYPE_ATTR))} for node in effects if node in by_node]
        bg_rows = [row for row in bg_rows if "file" in row or "model" in row]

    scene = cmds.file(query=True, sceneName=True) or ""
    data = {"format": "hik_to_unreal", "version": FORMAT_VERSION, "scene": os.path.basename(scene),
            "time": {"start": start, "end": end, "tail": TAIL, "fps": scene_fps()},
            "edit_mode": edit_mode, "content": content, "characters": exported, "cameras": camera_rows,
            "backgrounds": bg_rows, "effects": effect_rows, "caches": caches and dict(caches, base=CACHE_FOLDER)}
    manifest = os.path.join(folder, MANIFEST)
    with io.open(manifest, "w", encoding="utf-8") as f:
        f.write(u"%s" % json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
    source = os.path.join(_here(), IMPORTER)
    if os.path.isfile(source):
        target = os.path.join(folder, IMPORTER)
        if os.path.abspath(source) != os.path.abspath(target):
            shutil.copyfile(source, target)
    else:
        warnings.append(u"%s が見つからないので、書き出し先にコピーできませんでした" % IMPORTER)
    for text in warnings:
        cmds.warning(text)
    return {"manifest": manifest, "characters": exported, "cameras": camera_rows, "backgrounds": bg_rows,
            "effects": effect_rows, "warnings": warnings}


def _here():
    """このファイルのフォルダ。スクリプト エディタに貼り付けて実行した時は分からないので、今のフォルダ。"""
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()


# ================================================================ ウインドウ
def _data_folder():
    """今のプロジェクトの data フォルダ。"""
    return cmds.workspace(query=True, rootDirectory=True).rstrip("/") + "/data"


def _default_folder():
    """data の中の、シーンごとのフォルダ (フォルダの名前が Unreal のアセットの名前になるので、シーンごとに分ける)。"""
    scene = cmds.file(query=True, sceneName=True)
    name = _file_name(os.path.splitext(os.path.basename(scene))[0]) if scene else "hik"
    return "%s/%s_unreal" % (_data_folder(), name)


def _fit_height(form):
    """全部の項目がスクロールなしで見える高さにする (画面に入らない時は、画面の高さまで)。"""
    try:
        from PySide6 import QtWidgets
        from shiboken6 import wrapInstance
    except ImportError:      # Maya 2024 まで
        from PySide2 import QtWidgets
        from shiboken2 import wrapInstance
    from maya import OpenMayaUI
    window = wrapInstance(int(OpenMayaUI.MQtUtil.findWindow(WINDOW)), QtWidgets.QWidget)
    content = wrapInstance(int(OpenMayaUI.MQtUtil.findLayout(form)), QtWidgets.QWidget)
    QtWidgets.QApplication.processEvents()
    area = content.parentWidget()
    while area is not None and not isinstance(area, QtWidgets.QAbstractScrollArea):
        area = area.parentWidget()
    if area is None:
        return
    need = max(content.sizeHint().height(), content.minimumSizeHint().height())
    frame = window.frameGeometry().height() - window.height()
    screen = window.screen().availableGeometry()
    height = min(window.height() - area.viewport().height() + need + 12, screen.height() - frame)
    window.resize(window.width(), height)
    if window.frameGeometry().bottom() > screen.bottom():      # 下にはみ出す時は、上にずらす
        window.move(window.x(), max(screen.top(), screen.bottom() - height - frame))


def open_manual():
    """図付きの説明書 (manual.html) をブラウザで開く。戻り値は開いた URL (無ければ None)。"""
    path = os.path.join(_here(), MANUAL)
    if not os.path.isfile(path):
        cmds.confirmDialog(title=u"HumanIK → Unreal Engine", message=u"説明書が見つかりません: %s\n配布の zip の中の %s を開いてください"
                           % (path.replace("\\", "/"), MANUAL))
        return None
    url = pathlib.Path(path).as_uri()      # 日本語のフォルダ名も通るように、% で書いた形にする
    _launch(url)
    return url


def _launch(url):
    webbrowser.open(url)


def show():
    """書き出しのウインドウを開く。"""
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW)
    if cmds.windowPref(WINDOW, exists=True):      # 前に開いた時の (小さい) 大きさを使わない
        cmds.windowPref(WINDOW, remove=True)
    cmds.window(WINDOW, title=u"HumanIK → Unreal Engine", widthHeight=(480, 780))
    cmds.scrollLayout(childResizable=True)
    form = cmds.columnLayout(adjustableColumn=True, rowSpacing=6, columnOffset=("both", 8))
    cmds.rowLayout(numberOfColumns=2, adjustableColumn=1, columnAttach2=("both", "right"))
    cmds.text(label=u"書き出すキャラクター (選んだ物だけ書き出します)", align="left", height=24)
    cmds.button(label=u"説明書", width=70, height=22, command=lambda *_: open_manual(),
                annotation=u"図付きの使い方と注意点を、ブラウザで開きます")
    cmds.setParent(form)
    listing = cmds.textScrollList(allowMultiSelection=True, height=110)
    nodes = []

    def refresh(*_):
        cmds.textScrollList(listing, edit=True, removeAll=True)
        del nodes[:]
        for index, item in enumerate(find_characters()):
            label = item["node"] + (u"   (書き出せません: %s)" % item["problem"] if item["problem"] else "")
            cmds.textScrollList(listing, edit=True, append=label)
            nodes.append(item["node"])
            if not item["problem"]:
                cmds.textScrollList(listing, edit=True, selectIndexedItem=index + 1)

    cmds.button(label=u"一覧を更新 (全部選ぶ)", command=lambda *_: (refresh(), refresh_cameras(), fill_extras()))
    start, end = frame_range()
    frames = cmds.intFieldGrp(label=u"フレーム範囲", numberOfFields=2, value1=start, value2=end,
                              columnWidth3=(90, 70, 70))
    folder = cmds.textFieldButtonGrp(label=u"書き出し先", text=_default_folder(), buttonLabel=u"選ぶ...",
                                     columnWidth3=(90, 270, 60), adjustableColumn=2)

    def browse(*_):
        options = {"startingDirectory": _data_folder()} if os.path.isdir(_data_folder()) else {}
        picked = cmds.fileDialog2(fileMode=3, caption=u"書き出し先のフォルダ", **options)
        if picked:
            cmds.textFieldButtonGrp(folder, edit=True, text=picked[0])

    cmds.textFieldButtonGrp(folder, edit=True, buttonCommand=browse)
    kind = cmds.optionMenuGrp(label=u"書き出す物", columnWidth2=(90, 300))
    for _, label in CONTENTS:
        cmds.menuItem(label=label)
    mode = cmds.optionMenuGrp(label=u"Unreal で編集", columnWidth2=(90, 300))
    for _, label in EDIT_MODES:
        cmds.menuItem(label=label)
    hidden = cmds.checkBox(label=u"非表示のメッシュも書き出す (メッシュも書き出す時)", value=False)
    textures = cmds.checkBox(label=u"テクスチャを FBX に埋め込む", value=True)
    bind_pose = cmds.checkBox(label=u"バインドポーズの FBX も書き出す (動きなしのモデル)", value=False,
                              annotation=u"スキニングした時のポーズの、骨格とメッシュを <キャラクター>_bindpose.fbx に書き出します")

    use_camera = cmds.checkBox(label=u"カメラも書き出す (選んだ物だけ)", value=False)
    camera_list = cmds.textScrollList(allowMultiSelection=True, height=70, enable=False)

    def refresh_cameras(*_):
        on = cmds.checkBox(use_camera, query=True, value=True)
        cmds.textScrollList(camera_list, edit=True, removeAll=True, enable=on)
        if on:
            cmds.textScrollList(camera_list, edit=True, append=find_cameras())
            cmds.textScrollList(camera_list, edit=True, selectItem=default_cameras())

    cmds.checkBox(use_camera, edit=True, changeCommand=refresh_cameras)

    extras = []      # (チェック, 一覧, 候補を調べる関数)
    for label, find in ((u"BG・小物も書き出す (選んだ物だけ)", find_backgrounds),
                        (u"Dummy Effect Maker のエフェクトも書き出す (選んだ物だけ)", find_effects)):
        check = cmds.checkBox(label=label, value=True)
        extras.append((check, cmds.textScrollList(allowMultiSelection=True, height=90), find))
        if find is find_backgrounds:
            moving = cmds.optionMenuGrp(label=u"動く BG", columnWidth2=(90, 300),
                                        annotation=u"FBX で表せない物 (変形・表示の切り替え) は、自動で Alembic になります")
            for _, text in MOVING_FORMATS:
                cmds.menuItem(label=text)

    def fill_extras(*_):
        for check, box, find in extras:
            on = cmds.checkBox(check, query=True, value=True)
            cmds.textScrollList(box, edit=True, removeAll=True, enable=on)
            names = find() if on else []
            if names:
                cmds.textScrollList(box, edit=True, append=names)
                cmds.textScrollList(box, edit=True, selectItem=names)

    for check, _, _ in extras:
        cmds.checkBox(check, edit=True, changeCommand=fill_extras)

    def run(*_):
        picked = [nodes[i - 1] for i in cmds.textScrollList(listing, query=True, selectIndexedItem=True) or []]
        if not picked:
            cmds.confirmDialog(title=u"HumanIK → Unreal Engine", message=u"キャラクターを選んでください")
            return
        cameras = []
        if cmds.checkBox(use_camera, query=True, value=True):
            cameras = cmds.textScrollList(camera_list, query=True, selectItem=True) or []
            if not cameras:
                cmds.confirmDialog(title=u"HumanIK → Unreal Engine", message=u"カメラを選んでください")
                return
            cameras.sort(key=lambda c: c != view_camera())      # 今見ているカメラを、カメラ カットにする
        chosen = [cmds.textScrollList(box, query=True, selectItem=True) or []
                  if cmds.checkBox(check, query=True, value=True) else [] for check, box, _ in extras]
        cmds.waitCursor(state=True)
        try:
            result = export_characters(
                cmds.textFieldButtonGrp(folder, query=True, text=True), picked,
                cmds.intFieldGrp(frames, query=True, value1=True), cmds.intFieldGrp(frames, query=True, value2=True),
                EDIT_MODES[cmds.optionMenuGrp(mode, query=True, select=True) - 1][0],
                cmds.checkBox(hidden, query=True, value=True), cmds.checkBox(textures, query=True, value=True),
                progress=lambda i, n, name: print(u"[HIK → Unreal] %d/%d %s" % (i + 1, n, name)),
                content=CONTENTS[cmds.optionMenuGrp(kind, query=True, select=True) - 1][0], cameras=cameras,
                backgrounds=chosen[0], effects=chosen[1],
                moving_format=MOVING_FORMATS[cmds.optionMenuGrp(moving, query=True, select=True) - 1][0],
                bind_pose=cmds.checkBox(bind_pose, query=True, value=True))
            message = u"キャラクター %d 体%sを書き出しました。\n\nUnreal Engine の「ツール → Python スクリプトを実行...」で、次のファイルを選んでください:\n%s" % (
                len(result["characters"]), u"".join(
                    text % count for text, count in ((u"・カメラ %d 台", len(result["cameras"])),
                                                     (u"・BG %d 個", len(result["backgrounds"])),
                                                     (u"・エフェクト %d 個", len(result["effects"]))) if count),
                os.path.join(os.path.dirname(result["manifest"]), IMPORTER).replace("\\", "/"))
            if result["warnings"]:
                message += u"\n\n注意:\n" + u"\n".join(result["warnings"])
        except ExportError as e:
            message = u"%s" % e
        finally:
            cmds.waitCursor(state=False)
        cmds.confirmDialog(title=u"HumanIK → Unreal Engine", message=message)

    cmds.button(label=u"書き出す", height=34, command=run)
    cmds.setParent(form)
    refresh()
    fill_extras()
    cmds.showWindow(WINDOW)
    _fit_height(form)


if __name__ == "__main__":
    show()
