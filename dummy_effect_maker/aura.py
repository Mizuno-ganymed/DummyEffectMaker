# -*- coding: utf-8 -*-
"""弾にまとわりつく雷 (ビーム・エネルギー弾の「雷をまとう」)。Maya / Blender で共通の形の計算。

雷は、弾の表面の少し外を這うギザギザの線 (細い帯)。形は VARIANTS 通り作っておき、
「雷が変わる間隔」ごとに切り替える (variant_at)。
    ビーム (筒): 線の点は (t, θ)。t は弾の頭 0 → 後ろ 1 の割合、θ は輪の周りの角度。
                 弾の輪 (ジョイント) に乗せるので、弾と一緒に曲がり、太さ (輪の半径) に合わせて離れる。
    エネルギー弾 (球): 線の点は単位球の向き。球の子にするので、球と一緒に動き・大きくなる。
"""
from __future__ import absolute_import

import math
import random

from .core import Param

VARIANTS = 3          # 雷の形の数 (この数を順に切り替える)
STRAND_POINTS = 10    # 雷 1 本の点の数 (既定。「雷の細かさ」)
LENGTH_RANDOM = 0.2   # 雷の長さのばらつき (雷ごとに ± この割合)
SPHERE_SPAN = 225.0   # 球の雷の長さ 1 (100) の時の、球を回る角度 (度)
EFFECT_KEYS = ("lightning", "lightning_count", "lightning_color", "lightning_interval",
               "lightning_width", "lightning_jag", "lightning_offset", "lightning_length",
               "lightning_points")
LIVE = ("lightning_color", "lightning_interval")
REBUILD = ("lightning", "lightning_count", "lightning_width", "lightning_jag", "lightning_offset",
           "lightning_length", "lightning_points")


def params(**defaults):
    """「雷をまとう」のパラメータ (ビーム・エネルギー弾で共通)。defaults で既定値を変える (名前: 値)。"""
    out = _params()
    for p in out:
        if p.name in defaults:
            p.default = defaults[p.name]
    return out


def _params():
    return [
        Param("lightning", u"雷をまとう", False,
              tooltip=u"弾の表面を這う雷を出す (弾が見えている間だけ。形は「雷が変わる間隔」ごとに変わる)"),
        Param("lightning_count", u"雷の本数", 4, minimum=1, maximum=20,
              tooltip=u"弾 1 つにまとわりつく雷の本数"),
        Param("lightning_color", u"雷の色", (0.75, 0.9, 1.0), kind="color"),
        Param("lightning_interval", u"雷が変わる間隔 (フレーム)", 2.0, minimum=1.0, step=1.0, decimals=1,
              tooltip=u"何フレームごとに雷の形が変わるか (弾ごとに少しずらす)"),
        Param("lightning_width", u"雷の太さ", 0.06, minimum=0.005, maximum=1.0, step=0.01,
              tooltip=u"雷の帯の太さ (弾の半径に対する割合)"),
        Param("lightning_jag", u"雷のギザギザ", 0.5, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"雷の折れ曲がりの大きさ (0 でなめらかな線)"),
        Param("lightning_offset", u"雷の離れ具合", 1.2, minimum=1.0, maximum=3.0, step=0.05,
              tooltip=u"雷を這わせる所 (弾の半径の何倍の所)"),
        Param("lightning_length", u"雷の長さ", 0.6, minimum=0.05, maximum=1.0, step=0.05,
              tooltip=u"ビーム: 弾の長さに対する割合 (100 で弾の頭から後ろまで)。\n"
                      u"エネルギー弾: 球を回る長さ (100 で約 225 度)。雷ごとに ±20% ばらつく"),
        Param("lightning_points", u"雷の細かさ", STRAND_POINTS, minimum=3, maximum=40,
              tooltip=u"雷 1 本の点の数 (多いほど折れ目が細かくなる。ポリゴンが増える)"),
    ]


def tube_for(seed, v):
    """パラメータ v (lightning_*) から、ビームの雷の形 (tube_strands)。"""
    return tube_strands(seed, v["lightning_count"], v["lightning_jag"],
                        v.get("lightning_points", STRAND_POINTS), v.get("lightning_length", 0.6))


def sphere_for(seed, v):
    """パラメータ v (lightning_*) から、エネルギー弾の雷の形 (sphere_strands)。"""
    return sphere_strands(seed, v["lightning_count"], v["lightning_jag"],
                          v.get("lightning_points", STRAND_POINTS), v.get("lightning_length", 0.6))


def variant_at(frame, interval, phase=0):
    """frame の時に出す形の番号 (0〜VARIANTS-1)。phase で弾ごとにずらす。"""
    c = int(math.floor(frame / max(interval, 0.01))) + int(phase)
    return c % VARIANTS


# ---------------------------------------------------------------- ビーム (筒)
def _jitter_length(rng, length):
    return length * (1.0 + LENGTH_RANDOM * (2.0 * rng.random() - 1.0))


def tube_strands(seed, count, jag, points=STRAND_POINTS, length=0.6):
    """[形][雷] = [(t, θ), ...]。t は頭 0 → 後ろ 1、θ はラジアン。
    雷 1 本は points 個の点で、長さは弾の長さ × length (± LENGTH_RANDOM)。始まりは弾の上でランダム。"""
    points = max(2, int(points))
    out = []
    for v in range(VARIANTS):
        rng = random.Random("%s-tube-%d" % (seed, v))
        strands = []
        for _ in range(int(count)):
            span = min(1.0, max(0.02, _jitter_length(rng, length)))
            t0 = (1.0 - span) * rng.random()
            th = 2.0 * math.pi * rng.random()
            drift = (rng.random() - 0.5) * 2.0 * math.pi * span
            pts = []
            for i in range(points):
                s = i / float(points - 1)
                wobble = (rng.random() - 0.5) * jag * 1.6 if 0 < i < points - 1 else 0.0
                pts.append((t0 + span * s, th + drift * s + wobble))
            strands.append(pts)
        out.append(strands)
    return out


# ---------------------------------------------------------------- エネルギー弾 (球)
def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v) if n > 1e-12 else (1.0, 0.0, 0.0)


def _random_dir(rng):
    z = 2.0 * rng.random() - 1.0
    a = 2.0 * math.pi * rng.random()
    r = math.sqrt(max(0.0, 1.0 - z * z))
    return (r * math.cos(a), r * math.sin(a), z)


def sphere_strands(seed, count, jag, points=STRAND_POINTS, length=0.6):
    """[形][雷] = [単位球の向き, ...]。大円に沿って 角度 SPHERE_SPAN × length (± LENGTH_RANDOM) ほど進む、
    ギザギザの線 (points 個の点)。"""
    points = max(2, int(points))
    out = []
    for v in range(VARIANTS):
        rng = random.Random("%s-sphere-%d" % (seed, v))
        strands = []
        for _ in range(int(count)):
            a = _random_dir(rng)
            side = _unit(_cross(a, _random_dir(rng)))
            span = math.radians(SPHERE_SPAN * max(0.02, _jitter_length(rng, length)))
            pts = []
            for i in range(points):
                s = i / float(points - 1)
                ang = span * s
                p = tuple(math.cos(ang) * x + math.sin(ang) * y for x, y in zip(a, _cross(side, a)))
                if 0 < i < points - 1:
                    k = jag * 0.35
                    p = tuple(c + (rng.random() - 0.5) * k for c in p)
                pts.append(_unit(p))
            strands.append(pts)
        out.append(strands)
    return out


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def ribbon(points, normals, width):
    """折れ線 points (表面の向き normals) を、幅 width の帯にする。(頂点, 面)。
    点ごとに 2 頂点 (線の向きと表面の向きに直角な方向へ ± 幅 / 2)。"""
    verts, faces = [], []
    n = len(points)
    for i, (p, nrm) in enumerate(zip(points, normals)):
        a = points[max(0, i - 1)]
        b = points[min(n - 1, i + 1)]
        d = tuple(y - x for x, y in zip(a, b))
        side = _unit(_cross(nrm, d))
        verts.append(tuple(c + s * width * 0.5 for c, s in zip(p, side)))
        verts.append(tuple(c - s * width * 0.5 for c, s in zip(p, side)))
    for i in range(n - 1):
        faces.append((2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2))
    return verts, faces
