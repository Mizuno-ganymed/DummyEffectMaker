# -*- coding: utf-8 -*-
"""ビーム (Blender 版。旧名: 追尾弾): ロケータ A → B → … → 最後 (着弾点) を通る軌道に、弾を一定間隔で撃ち続ける。
弾は軌道に沿って曲がりながら飛ぶ。

Maya 版 (tools/homing.py) と同じパラメータ・同じ計算 (path_points / PolyPath / beam_ring_u / beam_profile)。
    dfx_homingN             ルート (パラメータ)
      dfx_homingN_locA      発射位置 (B, C, … : 経由点 / 最後: 着弾点。動かしてよい。キーを打ってよい)
      dfx_homingN_path      軌道 (表示だけ。ロケータに付いて形が変わる)
      dfx_homingN_bullet_001 ...  弾 (弾ごとのメッシュ。先頭の位置に置き、曲がった形の頂点を毎フレーム置き直す)

軌道は Maya 版と同じ: なめらか = 全部のロケータを通る 3 次 / 折れ線 = ロケータを直線で結ぶ。
輪の向きは Maya 版のモーションパス (前 = 進む向き、上 = ワールドの上) と同じ (Blender は Z が上)。
ロケータの数を変えて「エフェクトを更新」すると、今の軌道の形のまま足す・減らす (Maya 版と同じ)。
"""
from __future__ import absolute_import

import math

import bpy
from mathutils import Vector

from ... import aura
from ...core import BaseTool
from ...tools import homing as mh
from .. import runtime as rt
from . import _build as bd, _bullets as _bl

PATH_SAMPLES = 64


def role(index):
    return "loc" + mh.locator_letter(index)


class HomingTool(BaseTool):
    label = mh.HomingTool.label
    tab = mh.HomingTool.tab
    category = mh.HomingTool.category
    order = 10
    hosts = ("blender",)
    tooltip = (u"発射位置 A → 経由点 B, C, … → 着弾点 (最後) の Empty と、そこを軌道に沿って曲がりながら飛ぶ弾\n"
               u"(ビーム) を作ります。Empty の数はオプションの「ロケータの数」。Empty を動かすと弾道が付いてきます。\n"
               u"作成後はサイドバーでパラメータを調整できます (ロケータの数も「エフェクトを更新」で変えられる)。")
    params = mh.HomingTool.params

    def run(self, ctx, **v):
        frames = mh.check_fire_frames(v)
        root = rt.new_root(mh.EFFECT_TYPE, "dfx_homing")
        rt.add_params(root, mh.stored_params(), v, mh.LIVE_PARAMS)
        for i, pos in enumerate(mh.initial_locator_positions(int(v["locator_count"]), v["length"],
                                                             v["height"], up=2)):
            rt.add_control(root, role(i), pos)
        build(root, v)
        rt.update_root(root)
        from . import _wx
        _wx.select_only(root)
        ctx.log(u"  %s: %d 発 (フレーム %s 〜 %s)" % (root.name, len(frames), frames[0], frames[-1]))
        return root.name


def locators(root):
    """ロケータ (並び順 = A, B, C, ...)。"""
    found = [c for c in rt.controls(root) if str(c.get(rt.ROLE_KEY, "")).startswith("loc")]
    return sorted(found, key=lambda c: c[rt.ROLE_KEY])


def resize_locators(root, count, smooth):
    """ロケータの数を count にする (Maya 版の _resize_locators と同じ。最初と最後は残す)。"""
    locs = locators(root)
    if len(locs) == count or len(locs) < 2:
        return locs
    world = [tuple(l.matrix_world.translation) for l in locs]
    plan = mh.resize_locator_positions(world, smooth, count)
    keep = set(i for i, _ in plan if i is not None)
    for i, loc in enumerate(locs):
        if i not in keep:
            bpy.data.objects.remove(loc, do_unlink=True)
    result = []
    for k, (i, pos) in enumerate(plan):
        if i is None:
            obj = rt.add_control(root, "locNew%02d" % k, pos)
            obj.matrix_world.translation = Vector(pos)
        else:
            obj = locs[i]
        result.append(obj)
    for k, obj in enumerate(result):   # 並び順に A, B, C, ... (名前も)
        obj[rt.ROLE_KEY] = "tmp%02d" % k
        obj.name = "%s_tmp%02d" % (root.name, k)
    for k, obj in enumerate(result):
        obj[rt.ROLE_KEY] = role(k)
        obj.name = "%s_%s" % (root.name, role(k))
    return result


def _beam_mesh(name, segments, sides):
    """輪 segments + 1 個 × 角 sides の筒 (頂点は update が置く)。"""
    mesh = bpy.data.meshes.new(name)
    faces = []
    for k in range(segments):
        for j in range(sides):
            j1 = (j + 1) % sides
            faces.append((k * sides + j, (k + 1) * sides + j, (k + 1) * sides + j1, k * sides + j1))
    mesh.from_pydata([(0.0, 0.0, 0.0)] * ((segments + 1) * sides), [], faces)
    return mesh


def build(root, v):
    frames = mh.check_fire_frames(v)
    resize_locators(root, int(v["locator_count"]), v["path_type"] == mh.PATH_SMOOTH)
    mat = rt.flat_material(root.name + "_mat", v["color"], 1.0, owner=root)
    root["dfx_material"] = mat
    segments, sides = int(v["segments"]), int(v["subdivisions"])
    aura_mat = None
    if v["lightning"]:   # 雷をまとう (形は update が毎フレーム選んで置く)
        aura_mat = rt.flat_material(root.name + "_lightningMat", v["lightning_color"], 1.0, owner=root)
        root["dfx_aura_material"] = aura_mat
        strands = aura.tube_for(root.name, v)[0]
        faces, n = [], 0
        for strand in strands:
            faces += [(n + 2 * i, n + 2 * i + 1, n + 2 * i + 3, n + 2 * i + 2) for i in range(len(strand) - 1)]
            n += 2 * len(strand)
    for i, fire in enumerate(frames):
        name = "%s_bullet_%03d" % (root.name, i + 1)
        mesh = _beam_mesh(name + "_beam", segments, sides)
        mesh.materials.append(mat)
        rt.own(root, mesh)
        obj = bd.new_object(root, name, mesh)
        obj["dfx_fire"] = float(fire)
        obj["dfx_beam"] = [segments, sides]
        if aura_mat is not None:
            add_aura_object(root, obj, name + "_lightning", faces, n, aura_mat)
    # 軌道の表示 (ロケータに付いて形が変わる)
    curve = bpy.data.curves.new(root.name + "_pathShape", "CURVE")
    curve.dimensions = "3D"
    spline = curve.splines.new("POLY")
    spline.points.add(PATH_SAMPLES)
    rt.own(root, curve)
    path = bpy.data.objects.new(root.name + "_path", curve)
    rt.collection().objects.link(path)
    path.parent = root
    path.hide_select = True
    path.hide_render = True
    rt.own(root, path)
    root["dfx_path"] = path


def bullets(root):
    return _bl.bullet_objects(root)


# ---------------------------------------------------------------- 雷をまとう (ビーム・エネルギー弾で共通)
AURA_KEY = "dfx_aura"


def add_aura_object(root, owner, name, faces, vert_count, material):
    """owner (弾・球) の子に、雷のメッシュ (頂点は update が置く)。"""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0.0, 0.0, 0.0)] * vert_count, [], faces)
    mesh.materials.append(material)
    rt.own(root, mesh)
    obj = bd.new_object(root, name, mesh, parent=owner)
    obj[AURA_KEY] = True
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False
    return obj


def aura_child(owner):
    for c in owner.children:
        if c.get(AURA_KEY):
            return c
    return None


def write_aura(obj, co):
    obj.data.vertices.foreach_set("co", co)
    obj.data.update()


# ---------------------------------------------------------------- 軌道
class Path(object):
    """ロケータを通る軌道 (弧長で進み具合を決める。Maya 版のカーブと同じ形)。"""

    def __init__(self, points, smooth):
        self.smooth = smooth
        self.poly = mh.PolyPath(mh.path_points([tuple(p) for p in points], smooth))

    @property
    def total(self):
        return self.poly.total

    def at(self, u):
        """弧長の割合 u (0〜1) の (位置, 進む向き)。"""
        p, d = self.poly.at(u)
        return Vector(p), Vector(d)

    def tangent(self, u):
        return Vector(self.poly.tangent(u, self.smooth))


def travel_u(v, fire, frame):
    """発射からの進み具合 (Maya 版の uValue のキーと同じ。キーの間は直線)。"""
    travel = v["travel_frames"]
    keys = mh.travel_keys(v["speed_mode"], v["min_speed"] / 100.0, fire, travel)
    if frame <= keys[0][0]:
        return keys[0][1]
    for (t0, u0), (t1, u1) in zip(keys[:-1], keys[1:]):
        if frame <= t1:
            return u0 + (u1 - u0) * (frame - t0) / (t1 - t0) if t1 > t0 else u1
    return keys[-1][1]


def _path_at(root, v, t, cache):
    if t not in cache:
        locs = locators(root)
        if len(locs) < 2:
            return None
        pts = [rt.matrix_world_at(l, t).translation.copy() for l in locs]
        cache[t] = Path(pts, v["path_type"] == mh.PATH_SMOOTH)
    return cache[t]


def _state(root, v, fire, t, cache):
    path = _path_at(root, v, t, cache)
    if path is None:
        return None, None, False
    u = travel_u(v, fire, t)
    p, _ = path.at(u)
    from ...tools import vulcan as mv
    return p, path.tangent(u), mv.bullet_visible(t, fire, v["travel_frames"])


def sampler(root):
    v = rt.read_params(root, mh.stored_params())
    fires = [b["dfx_fire"] for b in bullets(root)]
    cache = {}

    def at(t):
        out = []
        for fire in fires:
            p, _, vis = _state(root, v, fire, t, cache)
            out.append((p if p is not None else Vector(), vis))
        return out
    return at


def ring_frames(path, u_head, v, segments):
    """輪ごとの (中心, 上, 横, 半径)。輪 k は beam_ring_u の所、向きは Maya 版のモーションパスと同じ
    (前 = 進む向き、上 = ワールドの上 (Z)、横 = 前 × 上)、太さは beam_profile × 半径 (頭を丸めるかで変わる)。"""
    round_head = bool(v.get("round_head", False))
    us = mh.beam_ring_u(u_head, mh.beam_length(v), path.total, segments, v["radius"], round_head)
    profile = mh.beam_profile(segments, round_head)
    up = Vector((0.0, 0.0, 1.0))
    out = []
    for k, u in enumerate(us):
        center, _ = path.at(u)
        x = path.tangent(u)
        x = x.normalized() if x.length > 1e-12 else Vector((1.0, 0.0, 0.0))
        y = up - x * up.dot(x)
        if y.length < 1e-9:
            y = x.orthogonal()
        y.normalize()
        out.append((center, y, x.cross(y), v["radius"] * profile[k]))
    return out


def beam_vertices(path, u_head, v, segments, sides, origin):
    """弾 1 つの頂点 (origin からの位置)。輪は ring_frames。"""
    co = []
    for center, y, z, r in ring_frames(path, u_head, v, segments):
        for j in range(sides):
            a = 2.0 * math.pi * j / sides
            q = center + (y * math.cos(a) + z * math.sin(a)) * r - origin
            co.extend((q.x, q.y, q.z))
    return co


def beam_aura_vertices(frames, strands, v, origin):
    """ビームの雷の頂点 (origin からの位置)。Maya 版のスキン (輪 k と k + 1 に割合で乗る) と同じ式。"""
    segments = len(frames) - 1
    co = []
    for strand in strands:
        for (pos, k, w) in mh.beam_aura_points(strand, segments, v["lightning_offset"], v["lightning_width"]):
            q = Vector()
            for ring, weight in ((frames[k], 1.0 - w), (frames[k + 1], w)):
                c, y, z, r = ring
                q += (c + y * (pos[1] * r) + z * (pos[2] * r)) * weight
            q -= origin
            co.extend((q.x, q.y, q.z))
    return co


def update(root, frame):
    v = rt.read_params(root, mh.stored_params())
    cache = {}
    path = _path_at(root, v, frame, cache)
    if path is None:
        return
    mat = root.get("dfx_material")
    if mat is not None:
        rt.set_material(mat, v["color"])
    shape = root.get("dfx_path")
    if shape is not None:
        pts = [path.at(k / float(PATH_SAMPLES))[0] for k in range(PATH_SAMPLES + 1)]
        for sp, p in zip(shape.data.splines[0].points, pts):
            sp.co = (p.x, p.y, p.z, 1.0)
    aura_mat = root.get("dfx_aura_material")
    if aura_mat is not None:
        rt.set_material(aura_mat, v["lightning_color"])
    variants = aura.tube_for(root.name, v)
    hidden = _bl.hide_frames(root)
    for i, b in enumerate(bullets(root)):
        p, _, vis = _state(root, v, b["dfx_fire"], frame, cache)
        if not vis or _bl.is_hit(hidden, i, frame):
            b.scale = (0.0, 0.0, 0.0)
            continue
        b.location = p
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.scale = (1.0, 1.0, 1.0)
        segments, sides = list(b.get("dfx_beam", [8, 12]))
        u_head = travel_u(v, b["dfx_fire"], frame)
        co = beam_vertices(path, u_head, v, int(segments), int(sides), p)
        b.data.vertices.foreach_set("co", co)
        b.data.update()
        child = aura_child(b)
        if child is not None:
            frames = ring_frames(path, u_head, v, int(segments))
            write_aura(child, beam_aura_vertices(frames, variants[aura.variant_at(frame, v["lightning_interval"], i)],
                                                 v, p))


bd.register_builder(mh.EFFECT_TYPE, mh.stored_params, mh.LIVE_PARAMS, build, update)
_bl.register_sampler(mh.EFFECT_TYPE, sampler)
