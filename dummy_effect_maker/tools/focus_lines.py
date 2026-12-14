# -*- coding: utf-8 -*-
"""集中線: カメラに張り付き、画面の端から「中心の円」へ向かう線を並べる。

構成:
    dfx_focusLinesN                  ルート (移動ロック。パラメータをアトリビュートで持つ)
      dfx_focusLinesN_follow         カメラにペアレントコンストレイントで張り付く
        dfx_focusLinesN_frame        カメラ前方「カメラからの距離」の位置。画面の大きさに合わせて拡大
          dfx_focusLinesN_focus      中心の円 (動かす・拡大縮小する。キーも打てる)
          dfx_focusLinesN_lineSrc    線の元メッシュ (画面の端 → 先端。非表示。インスタンス元)
          dfx_focusLinesN_tailSrc    画面の外への延長の元メッシュ (長方形)
          dfx_focusLinesN_tipSrc     丸い先端の元メッシュ (円)
          dfx_focusLinesN_lines
            dfx_focusLinesN_line_001 線の本体 (画面の端から先端まで。先端は円の中心向き)
            ...
          dfx_focusLinesN_tails
            dfx_focusLinesN_tail_001 本体の根元から画面の外へ一定の長さだけ延ばす部分
          dfx_focusLinesN_tips
            dfx_focusLinesN_tip_001  丸い先端 (先端の形が「丸い」の時だけ表示)

延長を本体と分けている理由: 本体は長さに合わせて X 方向に拡大縮小するので、
根元を本体に含めると、短い線 (伸び始めなど) の根元が画面の端のすぐ外までしか届かず、
斜めの線では平らな根元が画面の中に見えてしまう。
丸い先端を分けている理由も同じで、本体は縦横で倍率が違うので、本体に丸みを付けると潰れる。

カメラの子にしない理由: Maya Software ではレンダーカメラの子のジオメトリが
レンダリングされない (Maya 2027 で確認)。コンストレイントなら描画される。

frame の中は「画面の横幅の半分 = 1」の座標。frame の大きさはカメラの
焦点距離とフィルムアパーチャにつないであるので、ズームしても画面を覆い続ける
(フィルムゲートの合わせ方は「水平」前提)。

線は円の中心から見た角度 (線の dfx_angle) の方向に並び、画面の端から円の中心へ向かう。
長さは「画面の端〜円の縁」の距離 × 線の長さ × 線ごとの倍率 (dfx_len) なので、
線の長さ 1 以下なら円の中には入らない。位置・向き・長さは線ごとのエクスプレッションが
円の位置と大きさ (scaleX / scaleY。楕円にもできる) から毎フレーム計算するので、
円を動かす・キーを打つと線の向かう先がそのまま変わる。

作成後の調整はチャンネルボックスで行う (ビームと同じ仕組み)。
LIVE_PARAMS (色・不透明度・長さ・太さ・距離) はすぐ反映、
REBUILD_PARAMS (本数・ばらつき・シード・ちらつき) は「集中線を更新」で反映。
円は更新しても (位置・大きさ・キーごと) そのまま残る。
"""
from __future__ import absolute_import

import bisect
import math
import random

from ..core import BaseTool, Param, ToolError
from .. import crayon

EFFECT_TYPE = "focus_lines"
CAMERA_ATTR = "dfx_camera"
FOCUS_ATTR = "dfx_focus"
TAB = u"カメラ"
CATEGORY = u"集中線"

# 線ごとのアトリビュート (エクスプレッションが読む。伸びて移動・ちらつきのキーはここに打つ)
LINE_ANGLE_ATTR = "dfx_angle"       # 円の中心から見た向き (度)
LINE_LENGTH_ATTR = "dfx_len"        # 長さの倍率 (0〜1)
LINE_THICKNESS_ATTR = "dfx_thick"   # 太さの倍率

# 作成時の円の大きさにだけ使う (作成後は円を直接拡大縮小する)
CREATE_PARAMS = ("focus_radius",)
FOCUS_DEFAULT_RADIUS = 0.3
LIVE_PARAMS = ("length", "thickness", "tip_shape", "tip_width", "overscan",
               "color", "opacity") + crayon.LIVE_NAMES + ("distance", "density_show")
DENSITY_VIEW_COLOR = (0.2, 0.85, 1.0)   # むらの表示の線の色 (水色)
VIEW_ONLY_ATTR = "dfx_viewOnly"         # ビューポートで見るだけの物 (ベイクで消す)
REBUILD_PARAMS = ("count", "length_random", "thickness_random", "density_noise", "density_clumps",
                  "density_period", "seed", "motion", "grow_frames", "flicker_interval") + crayon.REBUILD_NAMES
# 前の版で作った集中線 (このアトリビュートが無い) を更新する時の値 (見た目が変わらないように)
OLD_DEFAULTS = {"density_noise": 0.0}

TIP_SHARP = u"とがる"
TIP_ROUND = u"丸い"

MOTION_STATIC = u"静止"
MOTION_FLICKER = u"ちらつき"
MOTION_GROW = u"伸びて移動"
# 伸びて移動: 次に出る場所は、直前の場所からこの角度以上離す
MIN_MOVE_ANGLE = math.radians(30.0)
# 伸びて移動: 移動先の候補数 (多いほど均等、少ないほどランダム)
GROW_CANDIDATES = 16

# フィルムアパーチャ (inch) の半分 → mm
HALF_INCH_MM = 12.7
MAX_LINES = 1000


# ---------------------------------------------------------------- 純粋な計算
def edge_distance(angle, aspect, center=(0.0, 0.0)):
    """center から angle 方向に進んで画面の端に当たるまでの距離 (横幅の半分 = 1)。

    center が画面の外のときは、その方向の「奥側の端」までの距離 (画面を横切る
    方向の線は画面の外の円へ向かう。画面に入らない方向は 0 か画面外の位置になる)。
    """
    half_w, half_h = 1.0, 1.0 / aspect
    cx, cy = center
    c, s = math.cos(angle), math.sin(angle)
    hits = []
    if c > 1e-9:
        hits.append((half_w - cx) / c)
    elif c < -1e-9:
        hits.append((-half_w - cx) / c)
    if s > 1e-9:
        hits.append((half_h - cy) / s)
    elif s < -1e-9:
        hits.append((-half_h - cy) / s)
    return max(0.0, min(hits))


def ellipse_radius(angle, rx, ry):
    """半径 (rx, ry) の楕円の、中心から angle 方向の縁までの距離。"""
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9:
        return 0.0
    c, s = math.cos(angle), math.sin(angle)
    return rx * ry / math.sqrt((ry * c) ** 2 + (rx * s) ** 2)


def line_geometry(angle, aspect, center, radius, length):
    """線の (画面の端の位置, 先端の位置)。length = 線の長さ × 線ごとの倍率。

    先端は「画面の端〜円の縁」を length の割合だけ進んだ所 (エクスプレッションと同じ式。検証用)。
    """
    edge = edge_distance(angle, aspect, center)
    room = max(0.0, edge - ellipse_radius(angle, radius[0], radius[1]))
    c, s = math.cos(angle), math.sin(angle)
    tip = edge - length * room
    return ((center[0] + c * edge, center[1] + s * edge),
            (center[0] + c * tip, center[1] + s * tip))


DENSITY_SAMPLES = 720     # 密度の表の細かさ (全周)
DENSITY_CONTRAST = 5.0    # 密度 = exp(これ × むら × (ノイズ - 1))。むら 1 で一番まばらな所は密な所の約 1/150


def _knot_set(seed, n, key=None):
    """ノイズの山谷の高さ n 個 (key = 何回目の「むらが動く間隔」か。None は動かない時)。"""
    rng = random.Random("%s-density" % seed if key is None else "%s-density-%d" % (seed, key))
    return [rng.random() for _ in range(n)]


def _smooth(f):
    return f * f * (3.0 - 2.0 * f)


def _density_knots(seed, clumps, frame=0.0, period=0):
    """全周に clumps 個のノイズの山谷の高さ。period > 0 なら、period フレームごとに別の高さへなめらかに移る。"""
    n = max(2, int(clumps))
    if period <= 0:
        return _knot_set(seed, n)
    x = float(frame) / period
    k = int(math.floor(x))
    f = _smooth(x - k)
    return [p + (q - p) * f for p, q in zip(_knot_set(seed, n, k), _knot_set(seed, n, k + 1))]


def _normalized(knots):
    """一番低い山 0・高い山 1 に揃える。"""
    lo, hi = min(knots), max(knots)
    return [(k - lo) / (hi - lo) if hi > lo else 0.5 for k in knots]


def _sample_plan(n, samples):
    """全周を samples 等分した点ごとの (左の山, 右の山, 間の割合 (なめらか))。"""
    plan = []
    for k in range(samples):
        x = float(k) / samples * n
        i = int(math.floor(x))
        plan.append((i % n, (i + 1) % n, _smooth(x - i)))
    return plan


def _density_values(knots, gamma, samples):
    """全周を samples 等分した点ごとの密度 exp(gamma × (ノイズ - 1)) (一番密な山の所が 1)。"""
    return [math.exp(gamma * (knots[i] + (knots[j] - knots[i]) * f - 1.0))
            for i, j, f in _sample_plan(len(knots), samples)]


# ---------------------------------------------------------------- むらの表示
VIEW_SAMPLES = 96           # むらの表示の線の点の数 (全周)
VIEW_RADIUS = 0.12          # むらの表示: 一番まばらな方向の半径 (画面の横幅の半分 = 1)
VIEW_REACH = 0.4            # むらの表示: 一番密な方向で、ここまで外へ張り出す


def density_view(seed, amount, clumps, frame=0.0, period=0, samples=VIEW_SAMPLES):
    """むらの表示: 角度 2π × s / samples ごとの密度 (一番密な所 1。むら 0 なら全部 1)。"""
    knots = _normalized(_density_knots(seed, clumps, frame, period))
    return _density_values(knots, DENSITY_CONTRAST * max(0.0, min(1.0, float(amount))), samples)


def density_view_points(seed, amount, clumps, frame, period, center, samples=VIEW_SAMPLES):
    """むらの表示の線の点 (_frame の座標)。中心の円の中心から、密な方向ほど外へ張り出す閉じた線。
    最後の点は最初と同じ (samples + 1 点)。"""
    dens = density_view(seed, amount, clumps, frame, period, samples)
    pts = []
    for s in range(samples + 1):
        a = 2.0 * math.pi * (s % samples) / samples
        r = VIEW_RADIUS + VIEW_REACH * dens[s % samples]
        pts.append((center[0] + r * math.cos(a), center[1] + r * math.sin(a)))
    return pts


def view_period(v):
    """むらの表示が動く間隔 (むらの場所が動くのは「伸びて移動」の時だけ。ほかは 0 = 動かない)。"""
    return int(v["density_period"]) if v["motion"] == MOTION_GROW else 0


def density_key_range(period, start, end):
    """むらが動く時に使う「間隔の何回目か」の範囲 (最初, 最後)。タイムスライダーの範囲の前後 1 回分も。"""
    if period <= 0:
        return None
    return int(math.floor(float(start) / period)) - 1, int(math.floor(float(end) / period)) + 2


class DensityWarp(object):
    """全周の「均等な位置」u (0〜1) → 角度 (ラジアン)。ノイズの密度 d(角度) が高い所ほど線が集まる。

    d = exp(5 × amount × (n - 1))   (n は全周で clumps 個の山谷がある、なめらかな乱数。一番低い所 0・高い所 1)
    amount = 0 なら u × 2π そのまま (今までと同じ並び)。大きいほど谷が深く、谷の線が間引かれる
    (一番まばらな所は密な所の、むら 0.25 で約 1/3.5、0.5 で約 1/12、1 で約 1/150)。
    period > 0 なら、frame の時点のノイズ (山谷が period フレームごとに別の所へ移る)。
    線の並べ方 (均等に散らす・空いている所を探す) は u の上で行い、最後に角度に直す。
    """

    def __init__(self, seed, amount, clumps, frame=0.0, period=0):
        self.amount = max(0.0, min(1.0, float(amount)))
        self.cdf = None
        if self.amount <= 0.0:
            return
        knots = _normalized(_density_knots(seed, clumps, frame, period))
        dens = _density_values(knots, DENSITY_CONTRAST * self.amount, DENSITY_SAMPLES)
        total = sum(dens)
        cdf, acc = [0.0], 0.0
        for d in dens:
            acc += d / total
            cdf.append(acc)
        cdf[-1] = 1.0
        self.cdf = cdf

    def __call__(self, u):
        """u (0〜1。範囲外は 1 周回す) → 角度 0〜2π。"""
        u = u % 1.0
        if self.cdf is None:
            return 2.0 * math.pi * u
        cdf = self.cdf
        k = min(max(1, bisect.bisect_right(cdf, u)) - 1, DENSITY_SAMPLES - 1)
        span = cdf[k + 1] - cdf[k]
        f = (u - cdf[k]) / span if span > 0 else 0.0
        return 2.0 * math.pi * (k + f) / DENSITY_SAMPLES

    def unit_of(self, angle):
        """角度 → 均等な位置 u (0〜1) (__call__ の逆)。"""
        x = (angle % (2.0 * math.pi)) / (2.0 * math.pi)
        if self.cdf is None:
            return x
        k = min(int(x * DENSITY_SAMPLES), DENSITY_SAMPLES - 1)
        f = x * DENSITY_SAMPLES - k
        return self.cdf[k] + (self.cdf[k + 1] - self.cdf[k]) * f

    # grow_schedule 用: 「u × 2π」で表した位置 ⇔ 角度 (むら 0 なら同じ値をそのまま返す)
    def angle(self, a):
        return a if self.cdf is None else self(a / (2.0 * math.pi))

    def spread(self, angle):
        return angle if self.cdf is None else 2.0 * math.pi * self.unit_of(angle)


def line_layout(count, aspect, seed, length_random, thickness_random, density_noise=0.0,
                density_clumps=5):
    """各線の (角度, 画面の端までの距離, 長さの倍率, 太さの倍率)。

    角度は全周を count 等分した区間の中でランダム (偏りなく、でも規則的すぎない)。
    density_noise > 0 なら、その等分をノイズの密度でゆがめる (DensityWarp。密な所とまばらな所ができる)。
    線の先端は 端までの距離 × (1 - 線の長さ × 長さの倍率) の位置に来る。
    """
    rng = random.Random(seed)
    warp = DensityWarp(seed, density_noise, density_clumps)
    lines = []
    for i in range(count):
        angle = warp.angle(2.0 * math.pi * (i + rng.random()) / count)   # むら 0 なら今までと同じ式
        length = 1.0 - length_random * rng.random()
        thickness = 1.0 - thickness_random * rng.random()
        lines.append((angle, edge_distance(angle, aspect), length, thickness))
    return lines


def angle_gap(a, b):
    """2 つの角度の差 (0〜π)。"""
    d = abs(a - b) % (2.0 * math.pi)
    return min(d, 2.0 * math.pi - d)


def _nearest_gap(sorted_angles, angle):
    """sorted_angles (0〜2π の昇順) の中で angle に一番近いものとの角度差。"""
    if not sorted_angles:
        return math.pi
    i = bisect.bisect_left(sorted_angles, angle)
    return min(angle_gap(angle, sorted_angles[i % len(sorted_angles)]),
               angle_gap(angle, sorted_angles[i - 1]))


def grow_schedule(seed, count, start, end, grow_frames, aspect, length_random,
                  min_move=MIN_MOVE_ANGLE, candidates=GROW_CANDIDATES, density_noise=0.0,
                  density_clumps=5, density_period=0):
    """伸びて移動: 線ごとの [(開始フレーム, 角度, 端までの距離, 長さの倍率), ...] のリスト。

    均等に散らすため、全部の線をまとめて決める:
      - 最初は全周を count 等分した区間に 1 本ずつ
      - 伸び始めのずれ (位相) は 0〜grow_frames-1 を均等に割り振る
        (毎フレーム同じくらいの本数が移動し、一斉には移動しない)
      - 移動するときは、ランダムな候補を candidates 個作り、直前の場所から
        min_move 未満のものを除いて、今出ているほかの線から一番離れた候補を選ぶ
        (空いている所から優先的に出る。ランダムさは残る)
    最初の 1 回は start 以前に始まることがある (start の時点で伸びている途中から)。
    density_noise > 0 なら、場所選びは「均等な位置」(u × 2π) の上で行い、角度は DensityWarp で決める
    (空いている所を探しても、まばらな所はまばらなまま)。density_period > 0 なら、そのフレームの
    ノイズを使う (密な所・まばらな所が period フレームごとに別の所へ移る)。
    """
    rng = random.Random("%s-grow" % seed)
    warps = {}

    def warp_at(t):
        key = t if density_period > 0 else 0
        w = warps.get(key)
        if w is None:
            w = warps[key] = DensityWarp(seed, density_noise, density_clumps, key, density_period)
        return w

    s0 = int(math.floor(start))
    phases = [i % grow_frames for i in range(count)]
    rng.shuffle(phases)

    def length():
        return 1.0 - length_random * rng.random()

    w0 = warp_at(s0)
    current = [w0.angle(2.0 * math.pi * (i + rng.random()) / count) for i in range(count)]   # 角度
    schedules = [[(s0 - phases[i], a, edge_distance(a, aspect), length())]
                 for i, a in enumerate(current)]
    next_start = [s0 - phases[i] + grow_frames for i in range(count)]

    t = min(next_start) if count else end + 1
    while t <= end:
        movers = [i for i in range(count) if next_start[i] == t]
        rng.shuffle(movers)
        if movers:
            w = warp_at(t)
            # 消えていく線 (今回移動するもの) は場所の取り合いから外す。空きは均等な位置 (u × 2π) で測る
            moving = set(movers)
            occupied = sorted(w.spread(current[j]) for j in range(count) if j not in moving)
        for i in movers:
            prev_angle = current[i]
            best, best_gap = None, -1.0
            for _ in range(candidates):
                a = 2.0 * math.pi * rng.random()
                if angle_gap(w.angle(a), prev_angle) < min_move:
                    continue
                gap = _nearest_gap(occupied, a)
                if gap > best_gap:
                    best, best_gap = a, gap
            if best is None:  # 候補が全部近すぎた (ほぼ起きない): 反対側へ
                best = (w.spread(prev_angle) + math.pi) % (2.0 * math.pi)
            bisect.insort(occupied, best)
            angle = w.angle(best)
            current[i] = angle
            schedules[i].append((t, angle, edge_distance(angle, aspect), length()))
            next_start[i] = t + grow_frames
        t += 1
    return schedules


def flicker_lengths(seed, index, key_count, length_random):
    """ちらつき用に、線 index の長さの倍率を key_count 個返す (シードで再現可能)。"""
    rng = random.Random("%s-%d" % (seed, index))
    return [1.0 - length_random * rng.random() for _ in range(key_count)]


# ---------------------------------------------------------------- ツール
class FocusLinesTool(BaseTool):
    label = u"集中線"
    tab = TAB
    category = CATEGORY
    order = 600
    tooltip = (u"カメラに張り付く集中線を作成します。\n"
               u"カメラを選択して押してください (未選択ならアクティブなビューのカメラ)。\n"
               u"線は中心の円 (dfx_focusLinesN_focus) に向かい、円の中には入りません。\n"
               u"円を動かす・拡大縮小すると、線の向かう先と空ける大きさが変わります (キーも打てます)。\n"
               u"作成後はルート (dfx_focusLinesN) のチャンネルボックスで調整できます。")
    params = [
        Param("focus_radius", u"中心の円の大きさ", FOCUS_DEFAULT_RADIUS, minimum=0.0,
              maximum=2.0, step=0.05,
              tooltip=u"作成時の円の半径 (画面の横幅の半分 = 1)。線はこの円の中には入らない。\n"
                      u"作成後は円 (dfx_focusLinesN_focus) を直接拡大縮小する"),
        Param("length", u"線の長さ", 1.0, minimum=0.0, maximum=1.0, step=0.05,
              tooltip=u"画面の端から円へ向かって伸びる長さ。1 で円の縁に届く\n"
                      u"(方向ごとの「画面の端〜円の縁」の距離に対する割合)"),
        Param("thickness", u"線の太さ", 0.015, minimum=0.0, maximum=1.0, step=0.005,
              tooltip=u"画面の端での線の太さ。画面の横幅の半分を 1 とする。先端に向かって細くなる"),
        Param("tip_shape", u"先端の形", TIP_SHARP, kind="choice",
              choices=[TIP_SHARP, TIP_ROUND],
              tooltip=u"とがる: 先端が点になる\n丸い: 先端を丸める (太さは「先端の太さ」)"),
        Param("tip_width", u"先端の太さ (丸い時)", 0.5, minimum=0.01, maximum=1.0, step=0.05,
              tooltip=u"丸い時の先端の太さ。画面の端での太さに対する割合 (1 で同じ太さのまま)"),
        Param("overscan", u"画面の外への延長", 0.5, minimum=0.0, maximum=5.0, step=0.1,
              tooltip=u"線の根元を画面の端から外へ延ばす長さ (画面の横幅の半分 = 1)。\n"
                      u"線の根元が画面の中に見える時 (ゲートの外も写る時など) は大きくする"),
        Param("color", u"色", (1.0, 1.0, 1.0), kind="color"),
        Param("opacity", u"不透明度", 1.0, minimum=0.0, maximum=1.0, step=0.1),
    ] + crayon.params() + [
        Param("distance", u"カメラからの距離", 1.0, minimum=0.001, step=0.5,
              tooltip=u"線を置く位置。物体より手前になるよう小さめに\n"
                      u"(ただしカメラのニアクリップより大きく)"),
        Param("count", u"本数", 38, minimum=3, maximum=MAX_LINES),
        Param("length_random", u"長さのばらつき", 1.0, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ長さ。1 で 0 〜「線の長さ」までばらつく"),
        Param("thickness_random", u"太さのばらつき", 0.95, minimum=0.0, maximum=1.0, step=0.1),
        Param("density_noise", u"密度のむら", 0.92, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"ノイズで、線が密な所とまばらな所を作る (まばらな所は線が間引かれる)。\n"
                      u"0 で全周に均等。100 でまばらな所はほとんど線が無くなる。本数は変わらない"),
        Param("density_clumps", u"むらの数", 30, minimum=2, maximum=32,
              tooltip=u"一周の中の、密な所とまばらな所の数の目安。大きいほど細かいむら。\n"
                      u"むらの形は乱数シードで変わる"),
        Param("density_period", u"むらが動く間隔 (フレーム)", 12, minimum=0, maximum=1000,
              tooltip=u"伸びて移動の時: 密な所・まばらな所が、このフレーム数ごとに別の場所へなめらかに移る。\n"
                      u"小さいほど速く動く。0 で動かない (静止・ちらつきの時は、むらの場所は動かない)"),
        Param("density_show", u"むらを表示", False,
              tooltip=u"中心の円のまわりに、むらの形を水色の線で出す (レンダリングには写らない)。\n"
                      u"線が密な方向ほど外へ張り出す。伸びて移動では、むらが移るのに合わせて形が変わる。\n"
                      u"形は作成・更新した時の「密度のむら」「むらの数」「むらが動く間隔」"),
        Param("seed", u"乱数シード", 1, minimum=0, maximum=99999,
              tooltip=u"変えると線の並びが変わる"),
        Param("motion", u"動き", MOTION_GROW, kind="choice",
              choices=[MOTION_STATIC, MOTION_FLICKER, MOTION_GROW],
              tooltip=u"静止: 動かない\n"
                      u"ちらつき: 「ちらつき間隔」ごとに各線の長さが変わる\n"
                      u"伸びて移動: 画面の端から伸び、伸びきったら別の場所 (直前から 30° 以上離れた所) に移ってまた伸びる\n"
                      u"(動きは作成・更新した時点のタイムスライダーの範囲にキーを打つ)"),
        Param("grow_frames", u"伸びるフレーム数", 3, minimum=2, maximum=200,
              tooltip=u"伸びて移動の時: 1 本が伸びきるまでのフレーム数"),
        Param("flicker_interval", u"ちらつき間隔 (フレーム)", 1, minimum=1, maximum=100,
              tooltip=u"ちらつきの時: 何フレームごとに長さが変わるか"),
    ]

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu

        camera = resolve_camera(cmds, u"集中線")
        root = cmds.group(empty=True, name="dfx_focusLines#", world=True)
        root = cmds.ls(root, long=True)[0]
        mu.tag(root)
        mu.mark_effect_root(root, EFFECT_TYPE)
        mu.add_param_attrs(root, stored_params(), v, LIVE_PARAMS)
        attach_camera(cmds, root, camera)
        mu.lock_transform(root)

        build_effect(cmds, mu, root, v, camera, focus_radius=v["focus_radius"])
        cmds.select(root)
        _log(ctx, root, v, camera)
        return root


class FocusLinesUpdateTool(BaseTool):
    label = u"集中線を更新"
    tab = TAB
    category = CATEGORY
    order = 610
    tooltip = (u"選択した集中線を、ルートのアトリビュートの値で作り直します。\n"
               u"チャンネルボックスで「(更新)」の付いた項目を変えたあとに使います。")

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu

        return rebuild_effects(cmds, mu, ctx, _selected_roots(mu, u"更新する"))


def _selected_roots(mu, purpose):
    roots = mu.selected_effect_roots(EFFECT_TYPE)
    if not roots:
        raise ToolError(u"%s集中線 (dfx_focusLinesN か、その中の線) を選択してください" % purpose)
    return roots


def rebuild_effects(cmds, mu, ctx, roots, overrides=None):
    """roots をアトリビュートの値で作り直す。overrides があれば先にその値を設定する
    (キーや接続で決まっているアトリビュートには書き込まない)。円は位置・大きさ・キーごと残す。
    """
    params = stored_params()
    jobs = []
    for root in roots:
        if mu.is_baked(root):
            raise ToolError(u"%s はベイク済みのため作り直せません (Ctrl+Z でベイク前に戻せます)"
                            % _short(root))
        jobs.append((root, find_camera(cmds, root)))
    for root, camera in jobs:
        values = mu.read_param_values(root, params)
        for name, old in OLD_DEFAULTS.items():   # 前の版の集中線は、見た目を変えない値で足す
            if not cmds.attributeQuery(mu.PARAM_PREFIX + name, node=root, exists=True):
                values[name] = old
        driven = mu.driven_params(root, params) if overrides else []
        if overrides:
            values.update((k, v) for k, v in overrides.items() if k not in driven)
        # 円は一旦ルートの下に退避して、作り直しで戻す
        focus = stored_focus(cmds, root)
        if focus:
            focus = cmds.ls(cmds.parent(focus, root, relative=True)[0], long=True)[0]
        mu.delete_owned(root)
        mu.sync_param_attrs(root, params, values, LIVE_PARAMS, keep=(CAMERA_ATTR, FOCUS_ATTR))
        if overrides:
            mu.write_param_values(root, params, values, skip=driven)
        build_effect(cmds, mu, root, values, camera, focus=focus)
        _log(ctx, root, values, camera)
        ignored = [p.label for p in params if p.name in driven and p.name in overrides]
        if ignored:
            ctx.log(u"  ※ キーが打たれているため変更しませんでした: %s" % u", ".join(ignored))
    result = [job[0] for job in jobs]
    cmds.select(result)
    return result


# ---------------------------------------------------------------- 構築
def stored_params():
    by_name = dict((p.name, p) for p in FocusLinesTool.params)
    return [by_name[n] for n in LIVE_PARAMS + REBUILD_PARAMS]


def _short(node):
    return node.split("|")[-1]


def _log(ctx, root, v, camera):
    ctx.log(u"  %s: %d 本 (カメラ: %s)" % (_short(root), v["count"], _short(camera)))


def resolve_camera(cmds, what):
    """選択中のカメラ → アクティブなビューのカメラ の順に探す (transform を返す)。"""
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        if cmds.objectType(node, isAType="camera"):
            return cmds.listRelatives(node, parent=True, fullPath=True)[0]
        if cmds.listRelatives(node, shapes=True, type="camera"):
            return node
    panel = cmds.getPanel(withFocus=True) if not cmds.about(batch=True) else None
    if panel and cmds.getPanel(typeOf=panel) == "modelPanel":
        cam = cmds.modelPanel(panel, query=True, camera=True)
        if cam:
            if cmds.objectType(cam, isAType="camera"):
                cam = cmds.listRelatives(cam, parent=True, fullPath=True)[0]
            return cmds.ls(cam, long=True)[0]
    raise ToolError(u"%sを付けるカメラを選択してください" % what)


def stored_focus(cmds, root):
    """root の中心の円 (無ければ None。この機能より前に作った集中線など)。"""
    if not cmds.attributeQuery(FOCUS_ATTR, node=root, exists=True):
        return None
    conns = cmds.listConnections(root + "." + FOCUS_ATTR, source=True,
                                 destination=False) or []
    return cmds.ls(conns[0], long=True)[0] if conns else None


def _create_focus(cmds, mu, root, prefix, radius):
    """中心の円を作る (画面に平行。X/Y の移動と拡大縮小だけできる)。"""
    focus = cmds.circle(normal=(0, 0, 1), radius=1.0, sections=32, degree=3,
                        constructionHistory=False, name=prefix + "_focus")[0]
    focus = cmds.ls(cmds.parent(focus, root, relative=True)[0], long=True)[0]
    cmds.setAttr(focus + ".scale", radius, radius, 1.0, type="double3")
    for plug in ("tz", "rx", "ry", "rz", "sz"):
        cmds.setAttr(focus + "." + plug, lock=True, keyable=False, channelBox=False)
    shape = cmds.listRelatives(focus, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideColor", 17)  # 黄
    mu.tag(focus)
    if not cmds.attributeQuery(FOCUS_ATTR, node=root, exists=True):
        cmds.addAttr(root, longName=FOCUS_ATTR, attributeType="message")
    cmds.connectAttr(focus + ".message", root + "." + FOCUS_ATTR, force=True)
    return focus


def build_camera_frame(cmds, root, prefix, camera, distance_plug, owned):
    """root の下に、カメラに張り付く _follow と、その中の画面座標の _frame を作る。

    _frame の中は「画面の横幅の半分 = 1」(スピードラインと共通)。
    """
    cam_shape = cmds.listRelatives(camera, shapes=True, type="camera", fullPath=True)[0]
    # --- カメラに張り付ける (ペアレントコンストレイント)
    follow = cmds.group(empty=True, name=prefix + "_follow", parent=root)
    follow = cmds.ls(follow, long=True)[0]
    constraint = cmds.parentConstraint(camera, follow, maintainOffset=False,
                                       name=prefix + "_followCamera")[0]
    owned.extend([follow, cmds.ls(constraint, long=True)[0]])

    # --- カメラ前方に置き、画面の大きさに合わせる
    #     z = -距離、拡大率 = 距離 × (水平アパーチャ[inch] × 12.7) / 焦点距離[mm]
    frame = cmds.group(empty=True, name=prefix + "_frame", parent=follow)
    frame = cmds.ls(frame, long=True)[0]
    owned.append(frame)
    neg = cmds.createNode("multiplyDivide", name=prefix + "_negDistance")
    cmds.setAttr(neg + ".input2X", -1.0)
    cmds.connectAttr(distance_plug, neg + ".input1X")
    cmds.connectAttr(neg + ".outputX", frame + ".translateZ")
    aperture = cmds.createNode("multiplyDivide", name=prefix + "_apertureDistance")
    cmds.connectAttr(cam_shape + ".horizontalFilmAperture", aperture + ".input1X")
    cmds.connectAttr(distance_plug, aperture + ".input2X")
    size = cmds.createNode("multiplyDivide", name=prefix + "_frameSize")
    cmds.setAttr(size + ".operation", 2)  # divide
    cmds.connectAttr(aperture + ".outputX", size + ".input1X")
    cmds.connectAttr(cam_shape + ".focalLength", size + ".input2X")
    half = cmds.createNode("multiplyDivide", name=prefix + "_halfWidth")
    cmds.connectAttr(size + ".outputX", half + ".input1X")
    cmds.setAttr(half + ".input2X", HALF_INCH_MM)
    for axis in "XYZ":
        cmds.connectAttr(half + ".outputX", frame + ".scale" + axis)
    owned.extend([neg, aperture, size, half])
    return frame


def build_material(cmds, mu, prefix, attr, v, owned, frame=None):
    """色・不透明度がルートのアトリビュートにつながったマテリアル。シェーディンググループを返す。

    frame (画面の横幅の半分 = 1 の空間) を渡すと、質感 (クレヨンのかすれ) も付ける (build_grain)。
    """
    shader, sg = mu.create_surface_shader(prefix + "_mat", v["color"], 1.0 - v["opacity"])
    cmds.connectAttr(attr("color"), shader + ".outColor", force=True)
    inv = cmds.createNode("reverse", name=prefix + "_transparency")
    opacity = build_grain(cmds, prefix, attr, frame, owned) if frame else attr("opacity")
    for axis in "XYZ":
        cmds.connectAttr(opacity, inv + ".input" + axis)
    cmds.connectAttr(inv + ".output", shader + ".outTransparency", force=True)
    owned.extend([shader, sg, inv])
    return sg


def build_grain(cmds, prefix, attr, frame, owned):
    """質感 (crayon): 画面に貼ったノイズで不透明度を削る。かすれた後の不透明度のプラグを返す。

    solidFractal (3D。置き場所 _grainPlace は frame の子なので、紙の目は画面に貼り付く) →
    setRange (ノイズの下〜上 → 0〜不透明度。質感が「なし」の時は下・上をノイズより十分低くして常に不透明度)。
    大きさ・かすれ・ざらつきが変わる間隔はエクスプレッション (_grainExpr) が置き場所と setRange に書く。
    条件分岐・掛け算のノードを使わないのは、ベイクで「動きを作っていたノード」として消されないように。
    """
    place = cmds.shadingNode("place3dTexture", asUtility=True, name=prefix + "_grainPlace")
    place = cmds.ls(cmds.parent(place, frame, relative=True)[0], long=True)[0]
    cmds.setAttr(place + ".visibility", 0)
    tex = cmds.shadingNode("solidFractal", asTexture=True, name=prefix + "_grain")
    cmds.connectAttr(place + ".worldInverseMatrix[0]", tex + ".placementMatrix")
    cmds.setAttr(tex + ".depth", 1, 3)
    rng = cmds.createNode("setRange", name=prefix + "_grainRange")
    cmds.connectAttr(tex + ".outAlpha", rng + ".valueX")
    cmds.setAttr(rng + ".minX", 0.0)
    cmds.connectAttr(attr("opacity"), rng + ".maxX")
    mean, sd = crayon.MAYA_STATS
    r, p, g = attr("x").split(".")[0], _short(place), _short(rng)
    lines = [u"float $sd = {r}.dfx_seed;",
             u"float $s = 1.0 / ({scale} * {fine} * pow({coarse} / {fine}, clamp(0, 1, {r}.dfx_grain_size)));",
             u"{p}.scaleX = $s; {p}.scaleY = $s; {p}.scaleZ = $s;",
             u"float $gX = 0; float $gY = 0; float $gZ = 0;",
             u"if ({r}.dfx_grain_motion == 1) {{   // 流す: 置き場所ごと紙の目を進める",
             u"    $gX = {r}.dfx_grain_speed * frame * cosd({r}.dfx_grain_angle);",
             u"    $gY = {r}.dfx_grain_speed * frame * sind({r}.dfx_grain_angle);",
             u"}}"]
    lines += [u"{p}.translate%s = $g%s + $s * %s;" % (axis, axis, crayon.mel_shift(c, u"{r}.dfx_grain_interval"))
              for c, axis in enumerate("XYZ")]
    lines += [u"float $t = {mean} + {sd} * ({frm} + {span} * clamp(0, 1, {r}.dfx_grain_amount));",
              u"if ({r}.dfx_texture == 0) $t = -10;   // なし: ノイズより十分低い = いつも不透明度のまま",
              u"{g}.oldMinX = $t - {soft}; {g}.oldMaxX = $t + {soft};"]
    expr = cmds.expression(name=prefix + "_grainExpr", alwaysEvaluate=True, unitConversion="all",
                           string=u"\n".join(lines).format(
                               r=_short(r), p=p, g=g, scale=crayon.MAYA_GRAIN_SCALE,
                               fine=crayon.GRAIN_FINEST, coarse=crayon.GRAIN_COARSEST,
                               mean=mean, sd=sd, frm=crayon.THRESHOLD_FROM, span=crayon.THRESHOLD_SPAN,
                               soft=crayon.SOFT * sd))
    owned.extend([place, tex, rng, expr])
    return rng + ".outValueX"


def is_attached(v):
    return v.get("grain_motion") == crayon.MOTION_ATTACHED


def grain_refs_group(cmds, parent, prefix, owned):
    """「線と一緒」の、テクスチャ参照オブジェクトを入れるグループ (隠す)。"""
    grp = cmds.ls(cmds.group(empty=True, name=prefix + "_grainRefs", parent=parent), long=True)[0]
    cmds.setAttr(grp + ".visibility", 0)
    owned.append(grp)
    return grp


def grain_copy(cmds, src, name, parent, ref_parent, index):
    """「線と一緒」の線 1 本分: 元メッシュと同じ形の線と、そのテクスチャ参照オブジェクト。(線, 参照)。

    インスタンスは形 (シェイプ) を共有するので、参照オブジェクトを線ごとに持てない。
    そこで線ごとに別のメッシュ (元メッシュの outMesh をつなぐ。太さのエクスプレッションもそのまま効く) にして、
    同じ形の参照オブジェクトを付ける。3D のノイズは「参照オブジェクトの頂点の位置」で読まれるので、
    参照を動かさなければ、線が動いても模様は線に付いたまま。参照は線ごとに奥行きをずらして置く
    (crayon.line_offset。線ごとに違う模様になる)。回転・大きさは呼ぶ側が線と同じにする。
    """
    src_shape = cmds.listRelatives(src, shapes=True, fullPath=True)[0]
    out = []
    for nm, par in ((name, parent), (name + "Ref", ref_parent)):
        node = cmds.createNode("transform", name=nm, parent=par)
        shape = cmds.createNode("mesh", name=nm + "Shape", parent=node)
        cmds.connectAttr(src_shape + ".outMesh", shape + ".inMesh")
        for a in ("castsShadows", "receiveShadows"):
            cmds.setAttr(shape + "." + a, 0)
        out.append(cmds.ls(node, long=True)[0])
    line, ref = out
    cmds.connectAttr(cmds.listRelatives(ref, shapes=True, fullPath=True)[0] + ".message",
                     cmds.listRelatives(line, shapes=True, fullPath=True)[0] + ".referenceObject")
    cmds.setAttr(ref + ".translateZ", crayon.line_offset(index))
    return line, ref


def make_source(cmds, parent, name, points, owned):
    """parent の下に、インスタンスの元になる 1 枚ポリゴンを作る (影なし)。"""
    node = cmds.polyCreateFacet(point=points, constructionHistory=False, name=name)[0]
    # relative: カメラの下でもワールド位置を保とうとして回転が入らないように
    node = cmds.ls(cmds.parent(node, parent, relative=True)[0], long=True)[0]
    shape = cmds.listRelatives(node, shapes=True, fullPath=True)[0]
    for a in ("castsShadows", "receiveShadows"):
        cmds.setAttr(shape + "." + a, 0)
    owned.append(node)
    return node


def find_camera(cmds, root):
    conns = cmds.listConnections(root + "." + CAMERA_ATTR, source=True,
                                 destination=False) or []
    if not conns:
        raise ToolError(u"%s のカメラが見つかりません" % _short(root))
    return cmds.ls(conns[0], long=True)[0]


def attach_camera(cmds, root, camera):
    cmds.addAttr(root, longName=CAMERA_ATTR, attributeType="message")
    cmds.connectAttr(camera + ".message", root + "." + CAMERA_ATTR)


def build_effect(cmds, mu, root, v, camera, focus=None, focus_radius=FOCUS_DEFAULT_RADIUS):
    """root の下に集中線を作る (作成時と更新時で共通)。

    focus (既存の円) が無ければ半径 focus_radius の円を作る。
    """
    def attr(name):
        return "%s.%s%s" % (root, mu.PARAM_PREFIX, name)

    prefix = _short(root)
    owned = []
    frame = build_camera_frame(cmds, root, prefix, camera, attr("distance"), owned)

    # --- 中心の円 (所有ノードにしない: 更新しても残す。全削除では消える)
    if focus is None:
        focus = _create_focus(cmds, mu, root, prefix, focus_radius)
    focus = cmds.ls(cmds.parent(focus, frame, relative=True)[0], long=True)[0]

    # --- 元メッシュ (どれも x=0 が画面の端、太さ (Y) 1 が画面の端での太さ)
    #     本体: x=0 (太さ 1) → x=-1 (先端。太さは先端の太さ。とがる時は 0 = 三角形)
    #     延長: x=0 → x=1 の長方形 (画面の外側)
    #     丸い先端: 半径 1 の円
    circle_pts = [(math.cos(2 * math.pi * i / 32.0), math.sin(2 * math.pi * i / 32.0), 0.0)
                  for i in range(32)]
    src, tail_src, tip_src = [
        make_source(cmds, frame, prefix + name, pts, owned)
        for name, pts in (("_lineSrc", [(0, 1, 0), (-1, 0, 0), (-1, 0, 0), (0, -1, 0)]),
                          ("_tailSrc", [(0, 1, 0), (0, -1, 0), (1, -1, 0), (1, 1, 0)]),
                          ("_tipSrc", circle_pts))]
    # 本体の先端の太さ (丸い時だけ)。元メッシュの頂点を動かすので全部の線に効く
    src_shape = _short(cmds.listRelatives(src, shapes=True, fullPath=True)[0])
    owned.append(cmds.expression(
        name=prefix + "_tipWidth", alwaysEvaluate=True, unitConversion="all", string=u"""
float $k = 0;
if ({r}.dfx_tip_shape == 1) $k = clamp(0.01, 1, {r}.dfx_tip_width);
{s}.pnts[1].pnty = $k;
{s}.pnts[2].pnty = -$k;
""".format(r=prefix, s=src_shape)))

    # --- マテリアル (色・不透明度はライブ)
    sg = build_material(cmds, mu, prefix, attr, v, owned, frame=frame)
    cmds.sets([src, tail_src, tip_src], edit=True, forceElement=sg)

    # --- 線を並べる (配置の角度だけ使う。端までの距離はエクスプレッションが毎フレーム計算)
    aspect = cmds.getAttr("defaultResolution.deviceAspectRatio") or 1.0
    layout = line_layout(v["count"], aspect, v["seed"], v["length_random"],
                         v["thickness_random"], v["density_noise"], v["density_clumps"])
    motion = v["motion"]
    start = cmds.playbackOptions(query=True, minTime=True)
    end = cmds.playbackOptions(query=True, maxTime=True)
    flicker_times = (_frames(start, end, v["flicker_interval"])
                     if motion == MOTION_FLICKER else [])
    schedules = (grow_schedule(v["seed"], v["count"], start, end, v["grow_frames"],
                               aspect, v["length_random"], density_noise=v["density_noise"],
                               density_clumps=v["density_clumps"], density_period=v["density_period"])
                 if motion == MOTION_GROW else None)
    groups = []
    for name in ("_lines", "_tails", "_tips"):
        grp = cmds.group(empty=True, name=prefix + name, parent=frame)
        groups.append(grp)
        owned.append(grp)
    lines, parts = [], []
    attached = is_attached(v)
    ref_grp = grain_refs_group(cmds, frame, prefix, owned) if attached else None
    for i, (angle, _, length, thickness) in enumerate(layout):
        refs = None
        if attached:   # 線と一緒: 線ごとに別のメッシュ + テクスチャ参照オブジェクト
            pairs = [grain_copy(cmds, s, "%s_%s_%03d" % (prefix, n, i + 1), grp, ref_grp, i)
                     for s, n, grp in zip((src, tail_src, tip_src), ("line", "tail", "tip"), groups)]
            (line, tail, tip), refs = [p[0] for p in pairs], [p[1] for p in pairs]
        else:
            line, tail, tip = [
                cmds.ls(cmds.parent(cmds.instance(s, name="%s_%s_%03d" % (prefix, n, i + 1))[0],
                                    grp, relative=True)[0], long=True)[0]
                for s, n, grp in zip((src, tail_src, tip_src), ("line", "tail", "tip"), groups)]
        parts.extend([line, tail, tip])
        for name, value in ((LINE_ANGLE_ATTR, math.degrees(angle)),
                            (LINE_LENGTH_ATTR, length), (LINE_THICKNESS_ATTR, thickness)):
            cmds.addAttr(line, longName=name, attributeType="double", defaultValue=value)
        if flicker_times:
            factors = flicker_lengths(v["seed"], i, len(flicker_times), v["length_random"])
            for t, f in zip(flicker_times, factors):
                cmds.setKeyframe(line, attribute=LINE_LENGTH_ATTR, time=t, value=f,
                                 inTangentType="linear", outTangentType="step")
        elif schedules:
            _key_grow(cmds, line, schedules[i], v["grow_frames"])
        expr = cmds.expression(name="%s_lineShape_%03d" % (prefix, i + 1),
                               string=_line_expression(root, focus, line, tail, tip, refs),
                               alwaysEvaluate=True, unitConversion="all")
        owned.append(expr)
        lines.append(line)
    cmds.sets(parts, edit=True, forceElement=sg)
    for s in (src, tail_src, tip_src):
        cmds.setAttr(s + ".visibility", 0)
    build_density_view(cmds, root, prefix, frame, focus, v, start, end, owned)

    owned = [n for n in owned if cmds.objExists(n)]
    mu.tag(*owned)
    mu.own(root, *owned)
    return lines


def build_density_view(cmds, root, prefix, frame, focus, v, start, end, owned):
    """むらの表示: 中心の円のまわりの閉じたカーブ (レンダリングに写らない。物の手前に描く)。

    形は density_view_points と同じ式の MEL (乱数の山谷の高さは作成・更新の時に書き込む)。
    表示・非表示はルートの「むらを表示」(dfx_density_show) につなぐ。
    """
    n = max(2, int(v["density_clumps"]))
    v = dict(v, density_period=view_period(v))
    pts = [(x, y, 0.0) for x, y in density_view_points(v["seed"], v["density_noise"], n, start,
                                                         v["density_period"], (0.0, 0.0))]
    curve = cmds.curve(degree=1, point=pts, name=prefix + "_densityView")
    curve = cmds.ls(cmds.parent(curve, frame, relative=True)[0], long=True)[0]
    shape = cmds.listRelatives(curve, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideRGBColors", 1)
    cmds.setAttr(shape + ".overrideColorRGB", *DENSITY_VIEW_COLOR, type="double3")
    cmds.setAttr(shape + ".lineWidth", 2.0)
    cmds.setAttr(shape + ".alwaysDrawOnTop", 1)
    cmds.addAttr(curve, longName=VIEW_ONLY_ATTR, attributeType="bool", defaultValue=True)
    cmds.connectAttr("%s.dfx_density_show" % root, curve + ".visibility")
    owned.append(curve)
    owned.append(cmds.expression(
        name=prefix + "_densityView", alwaysEvaluate=True, unitConversion="all",
        string=_density_view_expression(prefix, _short(focus), _short(shape), v, n, start, end)))
    return curve


def _mel(x):
    """MEL に書く小数 (指数表記にしない)。"""
    return u"%.15f" % x


def _density_view_expression(r, focus, shape, v, n, start, end):
    """むらの表示の MEL (density_view_points と同じ計算)。"""
    seed, period = v["seed"], int(v["density_period"])
    gamma = DENSITY_CONTRAST * max(0.0, min(1.0, float(v["density_noise"])))
    keys = density_key_range(period, start, end)
    if keys is None:
        table = _knot_set(seed, n)
    else:
        table = [h for k in range(keys[0], keys[1] + 1) for h in _knot_set(seed, n, k)]
    code = [u"if ({r}.dfx_density_show) {{".format(r=r),
            u"float $K[] = {%s};" % u", ".join(_mel(h) for h in table),
            u"float $kn[]; int $j;"]
    if keys is None:
        code.append(u"for ($j = 0; $j < {n}; $j++) $kn[$j] = $K[$j];".format(n=n))
    else:
        last = keys[1] - keys[0]
        code += [u"float $x = frame / {p}.0; int $k = floor($x); float $f = $x - $k;".format(p=period),
                 u"$f = $f * $f * (3 - 2 * $f);",
                 u"int $a = $k - ({k0}); int $b = $a + 1;".format(k0=keys[0]),
                 u"if ($a < 0) $a = 0; if ($a > {m}) $a = {m}; if ($b < 0) $b = 0; if ($b > {m}) $b = {m};".format(m=last),
                 u"for ($j = 0; $j < {n}; $j++) $kn[$j] = $K[$a * {n} + $j]"
                 u" + ($K[$b * {n} + $j] - $K[$a * {n} + $j]) * $f;".format(n=n)]
    code += [u"float $lo = $kn[0]; float $hi = $kn[0];",
             u"for ($j = 1; $j < {n}; $j++) {{ $lo = min($lo, $kn[$j]); $hi = max($hi, $kn[$j]); }}".format(n=n),
             u"for ($j = 0; $j < {n}; $j++) {{ if ($hi > $lo) $kn[$j] = ($kn[$j] - $lo) / ($hi - $lo);"
             u" else $kn[$j] = 0.5; }}".format(n=n),
             u"float $cx = {f}.translateX; float $cy = {f}.translateY; float $d;".format(f=focus)]
    plan = _sample_plan(n, VIEW_SAMPLES)
    for s in range(VIEW_SAMPLES + 1):
        i, j, f = plan[s % VIEW_SAMPLES]
        a = 2.0 * math.pi * (s % VIEW_SAMPLES) / VIEW_SAMPLES
        code.append(u"$d = {rad} + {reach} * exp({g} * ($kn[{i}] + ($kn[{j}] - $kn[{i}]) * {f} - 1));"
                    .format(rad=_mel(VIEW_RADIUS), reach=_mel(VIEW_REACH), g=_mel(gamma), i=i, j=j, f=_mel(f)))
        code.append(u"{sh}.controlPoints[{s}].xValue = $cx + $d * {c}; "
                    u"{sh}.controlPoints[{s}].yValue = $cy + $d * {sn};"
                    .format(sh=shape, s=s, c=_mel(math.cos(a)), sn=_mel(math.sin(a))))
    code.append(u"}")
    return u"\n".join(code) + u"\n"


def _frames(start, end, interval):
    times = []
    t = start
    while t <= end + 1e-6:
        times.append(t)
        t += interval
    return times


def tip_layout(length, thickness, tip_round, tip_width):
    """(本体の長さ, 丸い先端の半径)。length は画面の端から先端までの長さ。

    丸い時は先端の円が length の位置でちょうど終わるように本体を短くする
    (円の半径 = 先端の太さ。length が短ければ length まで)。
    """
    if not tip_round:
        return length, 0.0
    radius = min(max(0.01, min(1.0, tip_width)) * thickness, length)
    return length - radius, radius


def _line_expression(root, focus, line, tail, tip, refs=None):
    """線 1 本のエクスプレッション。円の位置・大きさから位置・向き・長さを決める。

    元メッシュは x=0 が画面の端なので、本体・延長は translate = 画面の端、
    rotateZ = 円の中心から見た向き、scaleX = 長さ にする。丸い先端は本体の先に置く。
    refs (「線と一緒」の時の、本体・延長・丸い先端のテクスチャ参照オブジェクト) には、線と同じ向き・大きさを書く。
    位置は線の根元 (画面の端) を原点にしたまま動かさない (丸い先端だけ、根元から見た位置)。
    """
    r, f, l = _short(root), _short(focus), _short(line)
    tl, tp = _short(tail), _short(tip)
    extra = u""
    if refs:
        extra = u"""{rl}.rotateZ = $ang;
{rl}.scaleX = $body;
{rl}.scaleY = $th;
{rt}.rotateZ = $ang;
{rt}.scaleX = {r}.dfx_overscan;
{rt}.scaleY = $th;
{rp}.translateX = -$c * $body;
{rp}.translateY = -$s * $body;
{rp}.scaleX = $cap;
{rp}.scaleY = $cap;
""".format(r=r, rl=_short(refs[0]), rt=_short(refs[1]), rp=_short(refs[2]))
    return extra.join((u"""
float $asp = max(defaultResolution.deviceAspectRatio, 0.001);
float $hh = 1.0 / $asp;
float $px = {f}.translateX;
float $py = {f}.translateY;
float $ra = abs({f}.scaleX);
float $rb = abs({f}.scaleY);
float $ang = {l}.{a};
float $c = cosd($ang);
float $s = sind($ang);
float $d = 1.0e9;
if ($c > 1e-9) $d = min($d, (1.0 - $px) / $c);
else if ($c < -1e-9) $d = min($d, (-1.0 - $px) / $c);
if ($s > 1e-9) $d = min($d, ($hh - $py) / $s);
else if ($s < -1e-9) $d = min($d, (-$hh - $py) / $s);
$d = max($d, 0);
float $rad = 0;
if ($ra > 1e-9 && $rb > 1e-9) $rad = $ra * $rb / sqrt(pow($rb * $c, 2) + pow($ra * $s, 2));
float $room = max($d - $rad, 0);
float $len = {r}.dfx_length * {l}.{n} * $room;
float $th = {r}.dfx_thickness * {l}.{t};
float $cap = 0;
if ({r}.dfx_tip_shape == 1) $cap = min(clamp(0.01, 1, {r}.dfx_tip_width) * $th, $len);
float $body = $len - $cap;
float $ex = $px + $c * $d;
float $ey = $py + $s * $d;
{l}.translateX = $ex;
{l}.translateY = $ey;
{l}.rotateZ = $ang;
{l}.scaleX = $body;
{l}.scaleY = $th;
{tl}.translateX = $ex;
{tl}.translateY = $ey;
{tl}.rotateZ = $ang;
{tl}.scaleX = {r}.dfx_overscan;
{tl}.scaleY = $th;
{tl}.visibility = $len > 1e-6;
{tp}.translateX = $ex - $c * $body;
{tp}.translateY = $ey - $s * $body;
{tp}.scaleX = $cap;
{tp}.scaleY = $cap;
{tp}.visibility = $cap > 1e-6;
""".format(r=r, f=f, l=l, tl=tl, tp=tp, a=LINE_ANGLE_ATTR, n=LINE_LENGTH_ATTR,
           t=LINE_THICKNESS_ATTR), u""))


def _key_grow(cmds, line, cycles, grow_frames):
    """伸びて移動のキーを線のアトリビュート (向き・長さの倍率) に打つ。

    1 回の伸び (開始フレーム t) の中の k フレーム目 (0〜grow_frames-1) で
    長さの倍率 = 倍率 × (k + 1) / grow_frames。最後のフレームで伸びきり、
    次のフレームで別の向きに移って短い状態から伸び直す (向きはステップキー)。
    """
    for t, angle, _, length in cycles:
        last = t + grow_frames - 1
        cmds.setKeyframe(line, attribute=LINE_ANGLE_ATTR, time=t, value=math.degrees(angle),
                         inTangentType="linear", outTangentType="step")
        cmds.setKeyframe(line, attribute=LINE_LENGTH_ATTR, time=t, value=length / grow_frames,
                         inTangentType="linear", outTangentType="linear")
        cmds.setKeyframe(line, attribute=LINE_LENGTH_ATTR, time=last, value=length,
                         inTangentType="linear", outTangentType="step")
