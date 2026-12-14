# -*- coding: utf-8 -*-
"""集中線・スピードラインの「質感」: クレヨンで画用紙に描いたような、ボソボソのかすれ (Maya / Blender で共通)。

ノイズ (Maya: solidFractal、Blender: ノイズテクスチャ) を画面 (_frame の座標。画面の横幅の半分 = 1) に貼り、
ノイズの低い所 (紙のくぼみ) を透かす。「ざらつきが変わる間隔」を付けると、その間隔ごとに紙の目が変わる
(手描きのコマのように)。

紙の目の動き (grain_motion):
    画面に固定  紙の目は画面に貼り付いていて、線が動いても動かない (線が紙の目の上を滑る)
    流す        紙の目を、向き (度) と速さを決めて流す (scroll)
    線と一緒    紙の目を線ごとに貼り付ける。線ごとに違う模様で、線と一緒に動く
                (ノイズを読む場所 = 線の根元からの位置 + 線ごとのずれ (line_offset)。
                 Maya はテクスチャ参照オブジェクト、Blender は頂点の属性で渡す)

    不透明度 = 不透明度 × かすれの形
    かすれの形 = clamp((ノイズ - 下) / (上 - 下), 0, 1)   (質感が「なし」なら 1)

ノイズの値の散らばり (平均・標準偏差) は Maya と Blender で違うので、それぞれの値 (MAYA_STATS / BLENDER_STATS) で
「かすれ」を同じ割合の透け方にする。粒の大きさも違うので、Maya は MAYA_GRAIN_SCALE 倍細かくして見た目を合わせる。
「紙の目の動き」だけ作り直し (更新) が要る。ほかはすぐ反映。
"""
from __future__ import absolute_import

import math

from .core import Param

TEXTURE_NONE = u"なし"
TEXTURE_CRAYON = u"クレヨン"
TEXTURES = [TEXTURE_NONE, TEXTURE_CRAYON]

MOTION_FIXED = u"画面に固定"
MOTION_SCROLL = u"流す"
MOTION_ATTACHED = u"線と一緒"
MOTIONS = [MOTION_FIXED, MOTION_SCROLL, MOTION_ATTACHED]

# すぐ反映する項目と、作り直し (更新) が要る項目 (ツールの LIVE_PARAMS / REBUILD_PARAMS に足す)
LIVE_NAMES = ("texture", "grain_size", "grain_amount", "grain_interval", "grain_angle", "grain_speed")
REBUILD_NAMES = ("grain_motion",)
PARAM_NAMES = ("texture", "grain_size", "grain_amount", "grain_interval", "grain_motion", "grain_angle",
               "grain_speed")

# ざらつきの大きさ 0 → 画面の横幅の半分に GRAIN_FINEST 個、1 → GRAIN_COARSEST 個
GRAIN_FINEST = 200.0
GRAIN_COARSEST = 5.0
# かすれ 0 → 平均 - 2.5σ (ほぼ透けない)、0.5 → 平均 - 0.5σ (3 割ほど透ける)、1 → 平均 + 1.5σ (ほとんど透ける)。
# SOFT は境目のぼかし (σ の何倍か)
THRESHOLD_FROM = -2.5
THRESHOLD_SPAN = 4.0
SOFT = 0.16
# ノイズの値の (平均, 標準偏差)。実際の描画で測った値 (粒を大きくして、画素のぼかしが混ざらないようにして測る)。
#   Maya: solidFractal depth 1〜3 を Viewport 2.0 (Hardware 2.0) で描画した値。
#         ソフトウェアの評価 (sampleShadingNetwork) は標準偏差が約 0.118 と小さく、同じ「かすれ」でも透ける所が少ない
#   Blender: ノイズテクスチャ (細かさ 2) を EEVEE で描画した値
MAYA_STATS = (0.51, 0.155)
BLENDER_STATS = (0.5, 0.080)
# solidFractal の粒は Blender のノイズより大きい。Maya はこの倍率だけ細かくする (描画を見比べて合わせた)
MAYA_GRAIN_SCALE = 1.5
# ざらつきが変わる時に紙の目をずらす量 (ざらつきの粒の何個分か)
SHIFT = 50.0
# 線と一緒: 線ごとにノイズを読む場所をずらす量 (画面の横幅の半分 = 1。奥行き方向に i 本目は (i + 1) 倍)
LINE_STEP = 0.37


def params():
    """集中線・スピードラインの params に足す Param (色・不透明度の後ろ)。"""
    return [
        Param("texture", u"質感", TEXTURE_NONE, kind="choice", choices=list(TEXTURES),
              tooltip=u"なし: べた塗り\n"
                      u"クレヨン: クレヨンで画用紙に描いたような、ボソボソのかすれ (紙の目で線が透ける)。\n"
                      u"紙の目は画面に貼り付いていて、線が動いても動かない"),
        Param("grain_size", u"ざらつきの大きさ", 0.2, minimum=0.0, maximum=1.0, step=0.05,
              tooltip=u"紙の目 (かすれの粒) の大きさ。小さいほど細かいざらつき"),
        Param("grain_amount", u"かすれ", 0.5, minimum=0.0, maximum=1.0, step=0.05,
              tooltip=u"どのくらい透けるか。0 でほとんど透けない、100 でほとんど消える"),
        Param("grain_interval", u"ざらつきが変わる間隔 (フレーム)", 0, minimum=0, maximum=100,
              tooltip=u"このフレーム数ごとに紙の目が変わる (手描きのコマのようにざわつく)。0 で変わらない"),
        Param("grain_motion", u"紙の目の動き", MOTION_FIXED, kind="choice", choices=list(MOTIONS),
              tooltip=u"画面に固定: 紙の目は画面に貼り付く (線が紙の目の上を滑る)\n"
                      u"流す: 紙の目を「流す向き」「流す速さ」で流す\n"
                      u"線と一緒: 紙の目を線ごとに貼り付ける (線ごとに違う模様で、線と一緒に動く)。\n"
                      u"線の数だけメッシュが増えるので、本数が多いと重くなる"),
        Param("grain_angle", u"流す向き (度)", 0.0, minimum=-360.0, maximum=360.0, step=5.0,
              tooltip=u"「流す」の時: 紙の目が流れる向き。0 で右へ、90 で上へ、180 で左へ"),
        Param("grain_speed", u"流す速さ", 0.1, minimum=0.0, maximum=10.0, step=0.01,
              tooltip=u"「流す」の時: 紙の目が 1 フレームに進む距離 (画面の横幅の半分 = 1)。\n"
                      u"スピードラインの「速さ」と同じ値にすると、線とほぼ一緒に流れる"),
    ]


def frequency(size):
    """ざらつきの大きさ (0〜1) → 画面の横幅の半分あたりの粒の数。"""
    s = max(0.0, min(1.0, float(size)))
    return GRAIN_FINEST * (GRAIN_COARSEST / GRAIN_FINEST) ** s


def threshold(amount, stats):
    """かすれ (0〜1) → (下, 上)。ノイズがこの間で 0 → 1 (透ける → 塗られる) になる。"""
    mean, sd = stats
    t = mean + sd * (THRESHOLD_FROM + THRESHOLD_SPAN * max(0.0, min(1.0, float(amount))))
    return t - SOFT * sd, t + SOFT * sd


def mask(noise, amount, stats):
    """ノイズの値 1 つの、かすれの形 (0 = 透ける、1 = 塗られる)。"""
    lo, hi = threshold(amount, stats)
    return max(0.0, min(1.0, (noise - lo) / (hi - lo)))


def step_of(frame, interval):
    """ざらつきの何コマ目か (間隔 0 なら常に 0)。"""
    interval = int(interval)
    return int(math.floor(float(frame) / interval)) if interval > 0 else 0


def shift(seed, frame, interval):
    """紙の目のずれ (粒の数の単位。x, y, z)。間隔ごとに変わる。間隔 0 なら (0, 0, 0)。"""
    from .motion import h
    if int(interval) <= 0:
        return (0.0, 0.0, 0.0)
    k = step_of(frame, interval)
    return tuple(SHIFT * h(k, c, 7, seed) for c in range(3))


def mel_shift(axis, interval):
    """shift と同じ式の MEL (1 軸分)。$sd に乱数シード、interval は間隔 (MEL の式) を渡す。"""
    from .tools._weather import mel_hash
    k = "floor(frame / max(1, %s))" % interval
    return "((%s) > 0 ? %.1f * %s : 0)" % (interval, SHIFT, mel_hash(k, axis, 7))


def scroll(motion, angle, speed, frame):
    """「流す」の時の、紙の目の移動量 (x, y。画面の横幅の半分 = 1)。ほかの動きでは (0, 0)。"""
    if motion != MOTION_SCROLL:
        return (0.0, 0.0)
    a = math.radians(float(angle))
    d = float(speed) * float(frame)
    return (d * math.cos(a), d * math.sin(a))


def line_offset(index):
    """「線と一緒」の時の、線ごとのノイズのずれ (奥行き方向。画面の横幅の半分 = 1)。"""
    return LINE_STEP * (int(index) + 1)
