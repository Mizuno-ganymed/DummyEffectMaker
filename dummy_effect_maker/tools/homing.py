# -*- coding: utf-8 -*-
"""ビーム (旧名: 追尾弾): ロケータ A → B → … → 最後 (着弾点) を通る軌道に、弾を一定間隔で撃ち続ける。
弾は軌道に沿って曲がりながら飛ぶ (ビーム)。ロケータの数はオプション「ロケータの数」で決め、作成後も
変えて「ビームを更新」で足す・減らす (今の軌道の形はできるだけ残す)。

構成:
    dfx_homingN                  ルート (移動ロック。パラメータをアトリビュートで持つ)
      dfx_homingN_locA           発射位置 (B, C, … : 経由点 / 最後: 着弾点)。動かすと弾道が追従
      dfx_homingN_locB
      ...
      dfx_homingN_path           軌道カーブ (全部のロケータを通る。エクスプレッションがロケータに合わせる)
      dfx_homingN_bullets
        dfx_homingN_bullet_001   弾の先頭 (モーションパスで飛ぶ。表示/非表示のキー)
          dfx_homingN_bullet_001_beam   曲がる弾のメッシュ (輪ごとにジョイントへスキン。inheritsTransform 0)
      dfx_homingN_joints         輪ごとのジョイント (それぞれモーションパスで軌道に乗る)

弾の長さ = 直径 × (つぶれた球体なら伸び率)。輪 k (0 = 先頭) は、先頭から 長さ × k / 輪の数 だけ後ろの
軌道の上に置き、太さは楕円 (両端 0、真ん中 = 半径)。発射直後と着弾の手前は、軌道の端で縮む。
軌道・輪の位置の計算は Python の path_control_points / PolyPath / beam_ring_u と同じ (Blender 版も使う)。

作成後の調整:
    LIVE_PARAMS (色・半径・形・伸び率) は即反映。
    REBUILD_PARAMS (タイミング・軌道・ロケータの数・分割数など) は表示名に「(更新)」が付き、
    「ビームを更新」で作り直すと反映される。
"""
from __future__ import absolute_import

import math

from .. import aura
from ..core import BaseTool, Param, ToolError

EFFECT_TYPE = "homing"

PATH_SMOOTH = u"なめらか"
PATH_LINEAR = u"折れ線"
SHAPE_SPHERE = u"球体"
SHAPE_SQUASHED = u"つぶれた球体"
# 弾はモーションパスの follow で X 軸が進行方向を向く。
# つぶれた球体は X (進行方向) だけを伸び率倍して、パスに沿って伸びた形にする

MAX_BULLETS = 2000

LOCATOR_ATTR_PREFIX = "dfx_locator"   # dfx_locatorA, B, C, ... (並び順 = 文字の順。ロケータへのメッセージ)
# 作成時のロケータ配置にだけ使うもの (作成後はロケータを直接動かす)
CREATE_PARAMS = ("length", "height")
# チャンネルボックスで変えるとすぐ反映されるもの
LIVE_PARAMS = ("color", "radius", "shape", "stretch", "round_head") + aura.LIVE
# 「ビームを更新」で作り直すと反映されるもの
REBUILD_PARAMS = ("locator_count", "start_frame", "end_frame", "interval", "travel_frames",
                  "speed_mode", "min_speed", "path_type", "segments", "subdivisions") + aura.REBUILD
BEAM_BIND_STEP = 0.001   # 作る時の輪の間隔 (輪の間に置く雷が、スキンで軌道からずれないように小さく)

SPEED_CONSTANT = u"なし (等速)"
SPEED_LINEAR = u"リニア"
SPEED_QUADRATIC = u"2乗"
# 減速ありのとき、1 フレームあたりに打つ uValue のキー数 (キーの間は直線補間)
SPEED_KEYS_PER_FRAME = 4


# ---------------------------------------------------------------- 純粋な計算
def compute_fire_frames(start, end, interval):
    """start から end まで (end を含む) interval ごとの発射フレーム。"""
    if interval <= 0:
        raise ValueError("interval must be positive")
    frames = []
    i = 0
    while True:
        f = start + i * interval
        if f > end + 1e-6:
            break
        frames.append(round(f, 4))
        i += 1
    return frames


def bezier_control_through(a, b, c):
    """2 次ベジェが t=0.5 で b を通るための中間制御点。

    P(0.5) = 0.25A + 0.5P1 + 0.25C = B  →  P1 = 2B - 0.5(A + C)
    """
    return tuple(2.0 * b[i] - 0.5 * (a[i] + c[i]) for i in range(3))


# ---------------------------------------------------------------- 軌道 (N 個のロケータ) とビームの形
MAX_LOCATORS = 26          # ロケータの名前は A〜Z
PATH_SAMPLES_PER_SEGMENT = 32   # 弧長を測る時の、ロケータの間 1 つあたりの点の数


def locator_letter(index):
    """index 番目 (0 から) のロケータの名前の文字 (A, B, C, ...)。"""
    return chr(ord("A") + index)


def initial_locator_positions(count, length, height, up=1):
    """作成時のロケータの位置: 0 〜 length (X) を等分し、山なり (真ん中が height) に並べる。
    up は高さの軸 (Maya は Y = 1、Blender は Z = 2)。3 個なら (0, 0) / (length/2, height) / (length, 0)。"""
    out = []
    for i in range(count):
        s = i / float(count - 1)
        p = [length * s, 0.0, 0.0]
        h = height * math.sin(math.pi * s)
        p[up] = 0.0 if abs(h) < 1e-9 else h
        out.append(tuple(p))
    return out


def path_control_points(points, smooth):
    """軌道カーブの制御点。なめらか: 全部のロケータを通る 3 次 (区間ごとのベジェ。向きは前後の点から =
    キャットムル・ロム。両端は外側に折り返した点を使う)。折れ線: ロケータそのもの (1 次)。
    なめらかの制御点の数は 3 × (ロケータの数 - 1) + 1。"""
    pts = [tuple(float(c) for c in p) for p in points]
    if not smooth or len(pts) < 2:
        return pts
    n = len(pts)

    def at(i):
        if i < 0:
            return tuple(2 * a - b for a, b in zip(pts[0], pts[1]))
        if i >= n:
            return tuple(2 * a - b for a, b in zip(pts[-1], pts[-2]))
        return pts[i]

    cvs = [pts[0]]
    for i in range(n - 1):
        p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
        cvs.append(tuple(b + (c - a) / 6.0 for a, b, c in zip(p0, p1, p2)))
        cvs.append(tuple(c - (d - b) / 6.0 for b, c, d in zip(p1, p2, p3)))
        cvs.append(p2)
    return cvs


def path_knots(count, smooth):
    """path_control_points (count 個のロケータ) の Maya のカーブのノット。"""
    if not smooth:
        return [float(i) for i in range(count)]
    return [float(i) for i in range(count) for _ in range(3)]


def path_points(points, smooth, per_segment=PATH_SAMPLES_PER_SEGMENT):
    """軌道カーブをたどった点 (弧長を測るための折れ線)。"""
    cvs = path_control_points(points, smooth)
    if not smooth or len(cvs) < 4:
        return list(cvs)
    out = [cvs[0]]
    for s in range(0, len(cvs) - 1, 3):
        a, b, c, d = cvs[s:s + 4]
        for k in range(1, per_segment + 1):
            t = k / float(per_segment)
            m = 1.0 - t
            out.append(tuple(m * m * m * pa + 3 * m * m * t * pb + 3 * m * t * t * pc + t * t * t * pd
                             for pa, pb, pc, pd in zip(a, b, c, d)))
    return out


class PolyPath(object):
    """点を結んだ折れ線を、弧長の割合 u (0〜1) でたどる (Blender 版・ビームの形・テストで共通)。"""

    def __init__(self, points):
        self.points = [tuple(float(c) for c in p) for p in points]
        self.lengths = [0.0]
        for p, q in zip(self.points[:-1], self.points[1:]):
            self.lengths.append(self.lengths[-1] + math.sqrt(sum((b - a) ** 2 for a, b in zip(p, q))))

    @property
    def total(self):
        return self.lengths[-1]

    def at(self, u):
        """u の所の (位置, その区間の向き)。"""
        if len(self.points) < 2 or self.total < 1e-12:
            return self.points[0], (1.0, 0.0, 0.0)
        d = min(max(u, 0.0), 1.0) * self.total
        k = min(max(0, _bisect_right(self.lengths, d) - 1), len(self.points) - 2)
        seg = self.lengths[k + 1] - self.lengths[k]
        f = (d - self.lengths[k]) / seg if seg > 1e-12 else 0.0
        p, q = self.points[k], self.points[k + 1]
        return tuple(a + (b - a) * f for a, b in zip(p, q)), tuple(b - a for a, b in zip(p, q))

    def tangent(self, u, smooth=True):
        """u の所の進む向き (なめらかなら前後の少し離れた点から)。"""
        p, d = self.at(u)
        if not smooth:
            return d
        e = 0.5 / max(1, len(self.points) - 1)
        a, _ = self.at(max(0.0, u - e))
        b, _ = self.at(min(1.0, u + e))
        v = tuple(y - x for x, y in zip(a, b))
        return v if sum(c * c for c in v) > 1e-24 else d


def _bisect_right(values, x):
    import bisect
    return bisect.bisect_right(values, x)


def beam_length(v):
    """弾 (ビーム) の、軌道に沿った長さ = 直径 × (つぶれた球体なら伸び率)。"""
    stretch = v["stretch"] if v["shape"] == SHAPE_SQUASHED else 1.0
    return 2.0 * v["radius"] * stretch


def beam_profile(segments, round_head=False):
    """先頭 (0) → 後ろ (segments) の輪の太さの割合。
    頭を丸めない: 楕円 (両端 0、真ん中 1) / 丸める: 頭は半球、後ろは細くなる (beam_layout)。"""
    return [p for _, _, p in beam_layout(segments, round_head)]


def beam_layout(segments, round_head=False):
    """輪 k (0 = 先頭) の (a, b, 太さの割合)。先頭からの距離 = a × 長さ + b × 頭の半径。
    頭の半径 h = min(半径, 長さ / 2) (beam_head_radius)。どれも長さ・半径によらない数なので、
    Maya 版のエクスプレッションは作る時に書き込み、長さ・半径はその時の値を掛ける。

    頭を丸めない: 輪を等間隔に並べ、太さは楕円。
    丸める: 輪の 2/5 (少なくとも 1 つ) を頭の半球に使い、角度で等分して並べる
    (距離 h (1 - cos θ)、太さ sin θ)。残りは頭の付け根 (距離 h) から後ろの端 (距離 = 長さ) まで等間隔で、
    太さは 1 → 0 の 4 分の 1 の楕円 (√(1 - t²))。"""
    s = int(segments)
    if not round_head:
        return [(k / float(s), 0.0, math.sqrt(max(0.0, 1.0 - (2.0 * k / s - 1.0) ** 2)))
                for k in range(s + 1)]
    cap = max(1, (2 * s) // 5)
    out = []
    for k in range(s + 1):
        if k <= cap:
            th = 0.5 * math.pi * k / cap
            out.append((0.0, 1.0 - math.cos(th), math.sin(th)))
        else:
            t = (k - cap) / float(s - cap)
            out.append((t, 1.0 - t, math.sqrt(max(0.0, 1.0 - t * t))))
    return out


def beam_head_radius(radius, length):
    """丸い頭の半径 (弾が直径より短い時は、長さの半分)。"""
    return min(radius, length * 0.5)


def beam_ring_u(u_head, length, total, segments, radius=0.0, round_head=False):
    """先頭が u_head の時の、輪 k (0 = 先頭) の軌道の上の位置 u (0〜1 に収める)。"""
    h = beam_head_radius(radius, length)
    t = max(total, 1e-9)
    return [min(1.0, max(0.0, u_head - (a * length + b * h) / t))
            for a, b, _ in beam_layout(segments, round_head)]


def resize_locator_positions(points, smooth, count):
    """ロケータの数を count に変えた時の位置。最初 (発射位置) と最後 (着弾点) は残す。
    増やす: 一番長い区間の、軌道に沿った真ん中に足す (今の軌道の形のまま)。
    減らす: 両隣を結ぶ線から一番近い (なくしても形が変わりにくい) 間の点を消す。
    戻り値: [(元の番号 または None (新しい点), 位置)] (並び順)。"""
    items = [(i, tuple(p)) for i, p in enumerate(points)]
    count = max(2, min(MAX_LOCATORS, int(count)))
    while len(items) > count:
        best, best_d = None, None
        for j in range(1, len(items) - 1):
            d = _point_segment_distance(items[j][1], items[j - 1][1], items[j + 1][1])
            if best_d is None or d < best_d:
                best, best_d = j, d
        items.pop(best)
    if len(items) < count:
        # 足す点は全部、今の (足す前の) 軌道の上に置く。
        # 軌道の折れ線では、ロケータ j は点 j × per の所 (先頭からの長さ = marks[j])
        pts = [p for _, p in items]
        path = PolyPath(path_points(pts, smooth))
        per = PATH_SAMPLES_PER_SEGMENT if smooth else 1
        marks = [path.lengths[j * per] for j in range(len(pts))]
        while len(items) < count:
            gaps = [marks[j + 1] - marks[j] for j in range(len(marks) - 1)]
            j = max(range(len(gaps)), key=lambda k: gaps[k])
            mid = (marks[j] + marks[j + 1]) * 0.5
            items.insert(j + 1, (None, path.at(mid / max(path.total, 1e-12))[0]))
            marks.insert(j + 1, mid)
    return items


def _point_segment_distance(p, a, b):
    ab = [y - x for x, y in zip(a, b)]
    ap = [y - x for x, y in zip(a, p)]
    n = sum(c * c for c in ab)
    t = 0.0 if n < 1e-24 else max(0.0, min(1.0, sum(x * y for x, y in zip(ap, ab)) / n))
    return math.sqrt(sum((x - (a_ + t * c)) ** 2 for x, a_, c in zip(p, a, ab)))


def speed_at(mode, min_ratio, t):
    """発射からの経過 t (0〜1) での速度。発射時を 1、着弾時が min_ratio。

    リニア: 一定の割合で減速          v = 1 - (1 - m) t
    2乗   : 最初に大きく減速し緩やかに v = m + (1 - m) (1 - t)^2
    """
    m = min_ratio
    if mode == SPEED_LINEAR:
        return 1.0 - (1.0 - m) * t
    if mode == SPEED_QUADRATIC:
        return m + (1.0 - m) * (1.0 - t) ** 2
    return 1.0


def travel_fraction(mode, min_ratio, t):
    """経過 t (0〜1) で進んだ距離の割合 (0〜1)。speed_at の積分を正規化したもの。"""
    t = min(1.0, max(0.0, t))
    m = min_ratio
    if mode == SPEED_LINEAR:
        dist, total = t - (1.0 - m) * t * t / 2.0, (1.0 + m) / 2.0
    elif mode == SPEED_QUADRATIC:
        dist = m * t + (1.0 - m) * (1.0 - (1.0 - t) ** 3) / 3.0
        total = m + (1.0 - m) / 3.0
    else:
        return t
    return dist / total


def travel_keys(mode, min_ratio, start, travel):
    """motionPath.uValue に打つ [(フレーム, 値)]。等速なら始点と終点だけ。"""
    if mode == SPEED_CONSTANT or min_ratio >= 1.0:
        return [(start, 0.0), (start + travel, 1.0)]
    count = max(8, int(math.ceil(travel * SPEED_KEYS_PER_FRAME)))
    return [(start + travel * i / float(count),
             travel_fraction(mode, min_ratio, i / float(count)))
            for i in range(count + 1)]


def check_fire_frames(v):
    """パラメータから発射フレームを求める。不正ならユーザー向けエラー。"""
    if v["end_frame"] < v["start_frame"]:
        raise ToolError(u"発射終了フレームが開始フレームより前になっています")
    frames = compute_fire_frames(v["start_frame"], v["end_frame"], v["interval"])
    if len(frames) > MAX_BULLETS:
        raise ToolError(u"弾数が多すぎます (%d 発 / 上限 %d)。発射間隔を確認してください"
                        % (len(frames), MAX_BULLETS))
    return frames


# ---------------------------------------------------------------- ツール
TAB = u"射撃"        # 射撃タブ (ビーム・バルカン砲・エネルギー弾)
CATEGORY = u"ビーム"


class HomingTool(BaseTool):
    label = u"ビーム"
    tab = TAB
    category = CATEGORY
    order = 10
    tooltip = (u"ロケータ A (発射位置) → B, C, … (経由点) → 最後 (着弾点) を通る軌道と、そこを軌道に沿って\n"
               u"曲がりながら飛ぶ弾 (ビーム) をまとめて作成します。ロケータの数はオプションで決めます。\n"
               u"ロケータはルート (dfx_homingN) の子になり、動かすと弾道が追従します。\n"
               u"作成後はルートのチャンネルボックスでパラメータを調整できます (ロケータの数も「ビームを更新」で変えられる)。")
    params = [
        Param("locator_count", u"ロケータの数", 4, minimum=2, maximum=MAX_LOCATORS,
              tooltip=u"軌道を決めるロケータの数 (最初が発射位置、最後が着弾点)。\n"
                      u"作成後に変えて「ビームを更新」を押すと、今の軌道の形のまま足す・減らす"),
        Param("length", u"発射位置〜着弾点の距離", 10.0, minimum=0.01,
              tooltip=u"作成時のロケータの配置 (最初は原点、最後は X 方向にこの距離。間は等分)"),
        Param("height", u"山の高さ", 2.0,
              tooltip=u"作成時のロケータの配置: 間のロケータを山なりに上げる高さ (真ん中が一番高い)"),
        Param("path_type", u"軌道", PATH_SMOOTH, kind="choice",
              choices=[PATH_SMOOTH, PATH_LINEAR],
              tooltip=u"なめらか: 全部のロケータを通る曲線 / 折れ線: ロケータを直線で結ぶ"),
        Param("start_frame", u"発射開始フレーム", 0.0, decimals=2),
        Param("end_frame", u"発射終了フレーム", 1.0, decimals=2),
        Param("interval", u"発射間隔 (フレーム)", 2.0, minimum=0.1, step=0.5,
              decimals=2, tooltip=u"何フレームごとに 1 発撃つか (小数可)"),
        Param("travel_frames", u"着弾までのフレーム数", 10.0, minimum=0.1,
              step=1.0, decimals=2, tooltip=u"1 発が発射位置から着弾点に到達するまでの時間"),
        Param("speed_mode", u"減速", SPEED_CONSTANT, kind="choice",
              choices=[SPEED_CONSTANT, SPEED_LINEAR, SPEED_QUADRATIC],
              tooltip=u"着弾までのフレーム数は変えずに、途中の速さを変える。\n"
                      u"リニア: 一定の割合で減速する\n"
                      u"2乗: 最初に大きく減速し、だんだん緩やかになる"),
        Param("min_speed", u"最低速度 (%)", 30.0, minimum=0.0, maximum=100.0,
              step=5.0, decimals=1,
              tooltip=u"着弾時の速さ (発射時の速さに対する割合)。減速なしの時は使わない"),
        Param("shape", u"弾の形状", SHAPE_SQUASHED, kind="choice",
              choices=[SHAPE_SPHERE, SHAPE_SQUASHED],
              tooltip=u"球体: 長さ = 直径 / つぶれた球体: 長さ = 直径 × 伸び率 (軌道に沿って曲がる)"),
        Param("radius", u"弾の半径", 0.2, minimum=0.001, step=0.05),
        Param("stretch", u"伸び率", 20.0, minimum=0.01, maximum=20.0, step=0.5,
              tooltip=u"つぶれた球体の時のみ。軌道に沿った長さの倍率 (長さ = 直径 × 伸び率)。\n"
                      u"長いほど、軌道の曲がりに合わせて大きく曲がる"),
        Param("round_head", u"頭を丸める", True,
              tooltip=u"ON: 弾の頭 (進む側) を半球のように丸め、後ろに向かって細くする\n"
                      u"OFF: 両端とも細くなる (楕円)。輪が多い (曲がりの細かさが大きい) ほど丸みがなめらか"),
        Param("segments", u"曲がりの細かさ", 20, minimum=2, maximum=32,
              tooltip=u"弾を軌道に沿って曲げる輪の数 (多いほどなめらかに曲がる。重くなる)"),
        Param("subdivisions", u"周りの分割数", 16, minimum=4, maximum=64,
              tooltip=u"弾の輪 1 つの角の数"),
        Param("color", u"色", (1.0, 0.75, 0.3), kind="color"),
    ] + aura.params(lightning=True, lightning_color=(1.0, 0.0, 0.0), lightning_count=16,
                    lightning_interval=3.0, lightning_jag=0.61, lightning_length=0.215,
                    lightning_offset=1.68, lightning_points=19, lightning_width=0.244)

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu

        frames = check_fire_frames(v)

        root = cmds.group(empty=True, name="dfx_homing#")
        root = cmds.ls(root, long=True)[0]
        mu.tag(root)
        mu.mark_effect_root(root, EFFECT_TYPE)
        mu.add_param_attrs(root, stored_params(), v, LIVE_PARAMS)
        positions = initial_locator_positions(int(v["locator_count"]), v["length"], v["height"])
        locators = _create_locators(cmds, mu, root, positions)
        mu.lock_transform(root)

        build_effect(cmds, mu, root, frames, v, locators)
        cmds.select(root)
        _log_effect(ctx, root, frames, v, locators)
        return root


class HomingUpdateTool(BaseTool):
    label = u"ビームを更新"
    tab = TAB
    category = CATEGORY
    order = 15
    tooltip = (u"選択したビームを、ルートのアトリビュートの値で作り直します。\n"
               u"チャンネルボックスで「(更新)」の付いた項目 (ロケータの数など) を変えたあとに使います。\n"
               u"ルートか、その中の弾などを選択してください (複数可)。")

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu

        roots = _selected_roots(mu, u"更新する")
        return rebuild_effects(cmds, mu, ctx, roots)


# ---------------------------------------------------------------- 構築
def stored_params():
    """ルートに保存するパラメータ (即反映 → 要更新の順。配置用は保存しない)。"""
    by_name = dict((p.name, p) for p in HomingTool.params)
    return [by_name[n] for n in LIVE_PARAMS + REBUILD_PARAMS]


def locator_attr(index):
    return LOCATOR_ATTR_PREFIX + locator_letter(index)


def _locator_attrs(cmds, root):
    """root にある dfx_locatorA, B, ... (文字の順)。"""
    attrs = [a for a in cmds.listAttr(root, userDefined=True) or []
             if a.startswith(LOCATOR_ATTR_PREFIX) and len(a) == len(LOCATOR_ATTR_PREFIX) + 1
             and a[-1].isupper()]
    return sorted(attrs)


def _create_locators(cmds, mu, root, positions):
    """root の子にロケータ A, B, C, ... を positions に作り、root のアトリビュートに接続する。

    接続 (message) で覚えるので、作成後にロケータの名前を変えてもよい。
    ルートは原点から動かないので、ローカル座標 = ワールド座標。
    """
    prefix = root.split("|")[-1]
    locators = []
    for i, pos in enumerate(positions):
        loc = cmds.spaceLocator(name="%s_loc%s" % (prefix, locator_letter(i)))[0]
        loc = cmds.ls(cmds.parent(loc, root)[0], long=True)[0]
        cmds.setAttr(loc + ".translate", *pos, type="double3")
        mu.tag(loc)
        locators.append(loc)
    _link_locators(cmds, root, locators)
    return locators


def _link_locators(cmds, root, locators):
    """root の dfx_locatorA, B, ... を locators (この順) につなぎ直す。"""
    for attr in _locator_attrs(cmds, root):
        cmds.deleteAttr(root, attribute=attr)
    for i, loc in enumerate(locators):
        attr = locator_attr(i)
        cmds.addAttr(root, longName=attr, attributeType="message")
        cmds.connectAttr(loc + ".message", root + "." + attr)


def _resize_locators(cmds, mu, root, locators, count, smooth):
    """ロケータの数を count にする (resize_locator_positions。最初と最後は残す)。
    足したロケータは軌道の上に置く。名前は並び順に A, B, C, ... に付け直す。"""
    world = [tuple(cmds.xform(l, query=True, worldSpace=True, translation=True)) for l in locators]
    plan = resize_locator_positions(world, smooth, count)
    keep = set(i for i, _ in plan if i is not None)
    for i, loc in enumerate(locators):
        if i not in keep:
            cmds.delete(loc)
    prefix = root.split("|")[-1]
    result = []
    for i, pos in plan:
        if i is None:
            loc = cmds.spaceLocator(name=prefix + "_locNew")[0]
            loc = cmds.ls(cmds.parent(loc, root)[0], long=True)[0]
            cmds.xform(loc, worldSpace=True, translation=pos)
            mu.tag(loc)
        else:
            loc = locators[i]
        result.append(loc)
    # 名前を並び順に付け直す (いったん仮の名前にしてから。ぶつからないように)
    uuids = [cmds.ls(l, uuid=True)[0] for l in result]
    for k, uid in enumerate(uuids):
        cmds.rename(cmds.ls(uid, long=True)[0], "%s_locTmp%02d" % (prefix, k))
    for k, uid in enumerate(uuids):
        cmds.rename(cmds.ls(uid, long=True)[0], "%s_loc%s" % (prefix, locator_letter(k)))
    result = [cmds.ls(uid, long=True)[0] for uid in uuids]
    _link_locators(cmds, root, result)
    return result


def _selected_roots(mu, purpose):
    roots = mu.selected_effect_roots(EFFECT_TYPE)
    if not roots:
        raise ToolError(u"%sビーム (dfx_homingN か、その中のロケータや弾) を選択してください"
                        % purpose)
    return roots


def rebuild_effects(cmds, mu, ctx, roots, overrides=None):
    """roots をアトリビュートの値で作り直す。overrides があれば先にその値を設定する。

    全部確認してから作り直す (途中で失敗して一部だけ消えないように)。
    キーや接続で決まっているアトリビュートには overrides を書き込まない。
    「ロケータの数」が今のロケータの数と違えば、足す・減らす。
    """
    params = stored_params()
    jobs = []
    for root in roots:
        if mu.is_baked(root):
            raise ToolError(u"%s はベイク済みのため作り直せません (Ctrl+Z でベイク前に戻せます)"
                            % root.split("|")[-1])
        values = mu.read_param_values(root, params)
        driven = mu.driven_params(root, params) if overrides else []
        if overrides:
            values.update((k, v) for k, v in overrides.items() if k not in driven)
        frames = check_fire_frames(values)
        locators = _stored_locators(cmds, root)
        _check_distinct(locators)
        jobs.append((root, values, frames, locators, driven))

    for root, values, frames, locators, driven in jobs:
        mu.delete_owned(root)
        if not cmds.attributeQuery(mu.PARAM_PREFIX + "locator_count", node=root, exists=True):
            values["locator_count"] = len(locators)   # 前の版の追尾弾: 今の数のまま
        count = int(values["locator_count"])
        if count != len(locators):
            locators = _resize_locators(cmds, mu, root, locators, count,
                                        values["path_type"] == PATH_SMOOTH)
            ctx.log(u"  ロケータを %d 個にしました" % count)
        # 旧バージョンのアトリビュート (つぶれ率など) を今の構成に合わせる
        mu.sync_param_attrs(root, params, values, LIVE_PARAMS, keep=_locator_attrs(cmds, root))
        if overrides:
            mu.write_param_values(root, params, values, skip=driven)
        build_effect(cmds, mu, root, frames, values, locators)
        _log_effect(ctx, root, frames, values, locators)
        ignored = [p.label for p in params if p.name in driven and p.name in overrides]
        if ignored:
            ctx.log(u"  ※ キーが打たれているため変更しませんでした: %s"
                    % u", ".join(ignored))
    result = [job[0] for job in jobs]
    cmds.select(result)
    return result


def _check_distinct(locators):
    if len(set(locators)) != len(locators) or len(locators) < 2:
        raise ToolError(u"ロケータには別々のロケータを 2 つ以上指定してください")


def _stored_locators(cmds, root):
    short = root.split("|")[-1]
    result = []
    attrs = _locator_attrs(cmds, root)
    if len(attrs) < 2:
        raise ToolError(u"%s のロケータが見つかりません (削除された可能性があります)" % short)
    for attr in attrs:
        conns = cmds.listConnections(root + "." + attr, source=True, destination=False) or []
        if not conns:
            raise ToolError(u"%s のロケータ%s が見つかりません (削除された可能性があります)"
                            % (short, attr[-1]))
        result.append(cmds.ls(conns[0], long=True)[0])
    return result


def _log_effect(ctx, root, frames, v, locators):
    ctx.log(u"  %s: %d 発 (フレーム %s 〜 %s, %s フレーム間隔)"
            % (root.split("|")[-1], len(frames), frames[0], frames[-1],
               v["interval"]))
    ctx.log(u"  軌道: %s" % u" → ".join(n.split("|")[-1] for n in locators))


def build_effect(cmds, mu, root, frames, v, locators):
    """root の下に軌道・弾 (ビーム)・マテリアルを作る (作成時と更新時で共通)。

    root には add_param_attrs 済みのアトリビュートがある前提で、
    LIVE_PARAMS はそのアトリビュート (エクスプレッション・シェーダー) につなぐ。
    """
    prefix = root.split("|")[-1]
    owned = []

    # --- 軌道カーブ (ロケータを通る。エクスプレッションがロケータに合わせる) と、その長さ
    plugs = [mu.world_position_plug(n, owned) for n in locators]
    curve = _build_path(cmds, plugs, v["path_type"] == PATH_SMOOTH, prefix, root, owned)
    curve_shape = cmds.listRelatives(curve, shapes=True, fullPath=True)[0]
    info = cmds.createNode("curveInfo", name=prefix + "_pathInfo")
    cmds.connectAttr(curve_shape + ".worldSpace[0]", info + ".inputCurve")
    owned.append(info)

    shader, sg = mu.create_surface_shader(prefix + "_mat", v["color"])
    cmds.connectAttr("%s.%scolor" % (root, mu.PARAM_PREFIX), shader + ".outColor")
    owned.extend([shader, sg])

    # --- 弾
    bullets_grp = cmds.group(empty=True, name=prefix + "_bullets", parent=root)
    joints_grp = cmds.group(empty=True, name=prefix + "_joints", parent=root)
    owned.extend([bullets_grp, joints_grp])
    segments, sides = int(v["segments"]), int(v["subdivisions"])
    travel = v["travel_frames"]
    min_ratio = v["min_speed"] / 100.0
    template = None
    bullets, beams, auras = [], [], []
    tube_variants, aura_sg = None, None
    if v["lightning"]:   # 雷をまとう: 形 (VARIANTS 通り) と、雷のマテリアル (色はすぐ反映)
        tube_variants = aura.tube_for(prefix, v)
        aura_shader, aura_sg = mu.create_surface_shader(prefix + "_lightningMat", v["lightning_color"])
        cmds.connectAttr("%s.%slightning_color" % (root, mu.PARAM_PREFIX), aura_shader + ".outColor")
        owned.extend([aura_shader, aura_sg])
    for i, fire in enumerate(frames):
        name = "%s_bullet_%03d" % (prefix, i + 1)
        bullet = cmds.ls(cmds.createNode("transform", name=name, parent=bullets_grp), long=True)[0]
        bullets.append(bullet)
        motion_path = _attach_motion_path(cmds, bullet, curve_shape, fire, fire + travel,
                                          "%s_motion_%03d" % (prefix, i + 1))
        keys = travel_keys(v["speed_mode"], min_ratio, fire, travel)
        u_curve, relay = _key_travel(cmds, motion_path, keys, template)
        if template is None:
            template = (u_curve, fire)
        owned.extend([motion_path, u_curve, relay])

        # 発射フレームで出現し、着弾の次のフレームで消える (曲がる弾は子なので一緒に消える)
        vis_plug = bullet + ".visibility"
        for t, vis in ((fire - 1, 0), (fire, 1), (fire + travel + 1, 0)):
            cmds.setKeyframe(vis_plug, time=t, value=vis)
        cmds.keyTangent(vis_plug, outTangentType="step")

        beam, joints = _build_beam(cmds, mu, name, bullet, joints_grp, segments, sides, owned)
        beams.append(beam)
        aura_meshes = []
        if v["lightning"]:
            aura_meshes = _build_beam_aura(cmds, name, bullet, joints, tube_variants, v, owned)
            auras.extend(aura_meshes)
        mps = []
        for k, jnt in enumerate(joints):
            mp = _attach_motion_path(cmds, jnt, curve_shape, fire, fire + travel,
                                     "%s_ring_%02d_motion" % (name, k))
            mps.append(mp)
            owned.append(mp)
        owned.append(cmds.expression(
            name=name + "_beam", alwaysEvaluate=True, unitConversion="all",
            string=_beam_expression(prefix, cmds.ls(relay)[0], cmds.ls(info)[0], name,
                                    [m.split("|")[-1] for m in mps],
                                    [j.split("|")[-1] for j in joints])
            + _aura_expression(prefix, [m.split("|")[-1] for m in aura_meshes], i)))

    cmds.sets(beams, edit=True, forceElement=sg)
    if auras:
        cmds.sets(auras, edit=True, forceElement=aura_sg)

    owned = [n for n in owned if cmds.objExists(n)]
    mu.tag(*owned)
    mu.own(root, *owned)
    return bullets


def _build_beam(cmds, mu, name, bullet, joints_grp, segments, sides, owned):
    """弾 1 つの曲がるメッシュ (輪 segments + 1 個 × 角 sides) と、輪ごとのジョイント。

    作る時は輪 k を x = -BEAM_BIND_STEP × k に並べ、ジョイントも同じ所に置いてスキンする (輪 k → ジョイント k だけ)。
    その後ジョイントはモーションパスで軌道に乗り、拡大縮小 (Y / Z) で輪の太さになる。
    メッシュは弾 (先頭) の子だが、inheritsTransform 0 (動きはジョイントだけで決まる)。
    """
    from maya.api import OpenMaya as om
    points, counts, connects = [], [], []
    for k in range(segments + 1):
        for j in range(sides):
            a = 2.0 * math.pi * j / sides
            points.append(om.MPoint(-BEAM_BIND_STEP * k, math.cos(a), math.sin(a)))
    for k in range(segments):
        for j in range(sides):
            j1 = (j + 1) % sides
            counts.append(4)
            connects.extend([k * sides + j, (k + 1) * sides + j, (k + 1) * sides + j1, k * sides + j1])
    xform = cmds.createNode("transform", name=name + "_beam", parent=bullet)
    xform = cmds.ls(xform, long=True)[0]
    cmds.setAttr(xform + ".inheritsTransform", 0)
    sel = om.MSelectionList()
    sel.add(xform)
    om.MFnMesh().create(points, counts, connects, parent=sel.getDependNode(0))
    shape = cmds.listRelatives(xform, shapes=True, fullPath=True)[0]
    cmds.rename(shape, name + "_beamShape")
    shape = cmds.listRelatives(xform, shapes=True, fullPath=True)[0]
    for attr in ("castsShadows", "receiveShadows"):
        cmds.setAttr(shape + "." + attr, 0)
    joints = []
    for k in range(segments + 1):
        jnt = cmds.createNode("joint", name="%s_ring_%02d" % (name, k), parent=joints_grp)
        cmds.setAttr(jnt + ".translate", -BEAM_BIND_STEP * k, 0, 0, type="double3")
        cmds.setAttr(jnt + ".drawStyle", 2)   # 表示しない
        joints.append(cmds.ls(jnt, long=True)[0])
    skin = cmds.skinCluster(joints, xform, toSelectedBones=True, bindMethod=0, maximumInfluences=1,
                            normalizeWeights=1, name=name + "_skin")[0]
    for k, jnt in enumerate(joints):
        cmds.skinPercent(skin, "%s.vtx[%d:%d]" % (xform, k * sides, k * sides + sides - 1),
                         transformValue=[(jnt, 1.0)])
    owned.extend([xform, skin] + joints)
    return xform, joints


def beam_aura_points(strand, segments, offset, width):
    """雷 1 本 (aura.tube_strands の [(t, θ)]) の帯の、作る時の頂点と、乗る輪。
    [(位置 (輪の座標: x は小さく、y / z は半径 1 の輪の上), 輪 k, k + 1 の重み)]。点ごとに 2 頂点
    (筒の周りの向きに ± 幅 / 2。輪の太さに合わせて広がる)。"""
    out = []
    for t, th in strand:
        f = min(max(t, 0.0), 1.0) * segments
        k = min(int(math.floor(f)), segments - 1)
        w = f - k
        c, sn = math.cos(th), math.sin(th)
        for side in (1.0, -1.0):
            y = offset * c - side * 0.5 * width * sn
            z = offset * sn + side * 0.5 * width * c
            out.append(((-BEAM_BIND_STEP * f, y, z), k, w))
    return out


def _build_beam_aura(cmds, name, bullet, joints, variants, v, owned):
    """弾 1 つの雷 (形ごとに 1 つのメッシュ)。弾の輪のジョイントにスキンする (点ごとに、前後の輪へ割合で)。
    メッシュは弾 (先頭) の子 (inheritsTransform 0)。どの形を出すかはエクスプレッション (_aura_expression)。"""
    from maya.api import OpenMaya as om
    from maya.api import OpenMayaAnim as oma
    segments = len(joints) - 1
    meshes = []
    for vi, strands in enumerate(variants):
        pts, counts, connects, weights = [], [], [], []
        for strand in strands:
            base = len(pts)
            for (pos, k, w) in beam_aura_points(strand, segments, v["lightning_offset"], v["lightning_width"]):
                pts.append(om.MPoint(*pos))
                weights.append((k, w))
            for i in range(len(strand) - 1):
                counts.append(4)
                connects.extend([base + 2 * i, base + 2 * i + 1, base + 2 * i + 3, base + 2 * i + 2])
        xform = cmds.ls(cmds.createNode("transform", name="%s_lightning_%d" % (name, vi + 1), parent=bullet),
                        long=True)[0]
        cmds.setAttr(xform + ".inheritsTransform", 0)
        sel = om.MSelectionList()
        sel.add(xform)
        om.MFnMesh().create(pts, counts, connects, parent=sel.getDependNode(0))
        shape = cmds.listRelatives(xform, shapes=True, fullPath=True)[0]
        for attr in ("castsShadows", "receiveShadows"):
            cmds.setAttr(shape + "." + attr, 0)
        skin = cmds.skinCluster(joints, xform, toSelectedBones=True, bindMethod=0, maximumInfluences=2,
                                normalizeWeights=1, name="%s_lightning_%d_skin" % (name, vi + 1))[0]
        # 重みはまとめて書く (点ごとに skinPercent すると遅い)
        sel = om.MSelectionList()
        sel.add(skin)
        sel.add(shape)
        fn = oma.MFnSkinCluster(sel.getDependNode(0))
        path = sel.getDagPath(1)
        comp = om.MFnSingleIndexedComponent()
        comp_obj = comp.create(om.MFn.kMeshVertComponent)
        comp.addElements(list(range(len(pts))))
        infl = om.MIntArray(list(range(len(joints))))
        values = om.MDoubleArray([0.0] * (len(pts) * len(joints)))
        for i, (k, w) in enumerate(weights):
            values[i * len(joints) + k] = 1.0 - w
            values[i * len(joints) + k + 1] = w
        fn.setWeights(path, comp_obj, infl, values, False)
        owned.extend([xform, skin])
        meshes.append(xform)
    return meshes


def _aura_expression(r, meshes, phase):
    """雷の形を「雷が変わる間隔」ごとに切り替える (aura.variant_at と同じ式)。"""
    if not meshes:
        return u""
    n = len(meshes)
    code = [u"int $ac = floor(frame / max({r}.dfx_lightning_interval, 0.01)) + {ph};".format(r=r, ph=int(phase)),
            u"int $av = (($ac % {n}) + {n}) % {n};".format(n=n)]
    for vi, m in enumerate(meshes):
        code.append(u"{m}.visibility = ($av == {vi});".format(m=m, vi=vi))
    return u"\n".join(code) + u"\n"


def _beam_expression(r, relay, info, bullet, mps, joints):
    """輪 k の軌道の上の位置 (beam_ring_u と同じ式) と太さ (beam_profile × 半径。消えている間は 0)。
    頭を丸める (dfx_round_head) は、丸めない / 丸める の両方の輪の並びを書いておき、毎フレーム選ぶ (すぐ反映)。"""
    segments = len(joints) - 1
    plain, rounded = beam_layout(segments, False), beam_layout(segments, True)
    code = [u"float $u = {relay}.output;".format(relay=relay),
            u"float $len = 2 * {r}.dfx_radius;".format(r=r),
            u"if ({r}.dfx_shape == 1) $len = $len * {r}.dfx_stretch;".format(r=r),
            u"float $h = min({r}.dfx_radius, $len / 2);".format(r=r),
            u"int $rh = {r}.dfx_round_head;".format(r=r),
            u"float $arc = max({info}.arcLength, 0.000001);".format(info=info),
            u"float $vis = {b}.visibility;".format(b=bullet),
            u"float $o; float $p;"]
    for k, (mp, jnt) in enumerate(zip(mps, joints)):
        a0, b0, p0 = plain[k]
        a1, b1, p1 = rounded[k]
        code.append(u"$o = {a0:.12f} * $len + {b0:.12f} * $h; $p = {p0:.12f};".format(a0=a0, b0=b0, p0=p0))
        code.append(u"if ($rh) {{ $o = {a1:.12f} * $len + {b1:.12f} * $h; $p = {p1:.12f}; }}"
                    .format(a1=a1, b1=b1, p1=p1))
        code.append(u"{mp}.uValue = clamp(0, 1, $u - $o / $arc);".format(mp=mp))
        code.append(u"{j}.scaleY = {r}.dfx_radius * $p * $vis; {j}.scaleZ = {r}.dfx_radius * $p * $vis;"
                    .format(j=jnt, r=r))
    return u"\n".join(code) + u"\n"


def build_bullet_source(cmds, mu, root, v, attr, prefix, owned):
    """弾の元メッシュ・大きさのネットワーク・マテリアルを作る (バルカン砲と共通)。

    分割数・半径・形・伸び率・色はルートのアトリビュートに接続 (ライブ)。
    (元メッシュ, polySphere, シェーディンググループ, 弾の scale に繋ぐプラグ) を返す。
    """
    src, sphere = cmds.polySphere(radius=1.0, subdivisionsAxis=v["subdivisions"],
                                  subdivisionsHeight=max(2, v["subdivisions"] // 2),
                                  name=prefix + "_bulletSrc")
    sphere = cmds.rename(sphere, prefix + "_bulletSphere")
    half = cmds.createNode("multiplyDivide", name=prefix + "_halfDiv")
    cmds.setAttr(half + ".operation", 2)  # divide
    cmds.setAttr(half + ".input2X", 2)
    cmds.connectAttr(attr("subdivisions"), sphere + ".subdivisionsAxis")
    cmds.connectAttr(attr("subdivisions"), half + ".input1X")
    cmds.connectAttr(half + ".outputX", sphere + ".subdivisionsHeight")
    src = cmds.parent(src, root)[0]
    src = cmds.ls(src, long=True)[0]
    owned.extend([src, sphere, half])

    # 大きさと形: 弾の scale = 半径 × (進行方向 X だけ伸び率)
    scale_plug = _build_scale_network(cmds, attr, prefix, owned)

    shader, sg = mu.create_surface_shader(prefix + "_mat", v["color"])
    cmds.connectAttr(attr("color"), shader + ".outColor")
    cmds.sets(src, edit=True, forceElement=sg)
    owned.extend([shader, sg])
    return src, sphere, sg, scale_plug


def make_bullet(cmds, src, sphere, name, parent, use_instance):
    """src のインスタンス (または複製) を parent の下に作る。"""
    if use_instance:
        bullet = cmds.instance(src, name=name)[0]
    else:
        bullet = cmds.duplicate(src, name=name)[0]
        # 複製でも分割数の変更が反映されるよう、元の球の出力をつなぐ
        dup_shape = cmds.listRelatives(bullet, shapes=True, fullPath=True)[0]
        cmds.connectAttr(sphere + ".output", dup_shape + ".inMesh", force=True)
    return cmds.parent(bullet, parent)[0]


def _build_scale_network(cmds, attr, prefix, owned):
    """scale = 半径 × (X: つぶれた球体なら伸び率・球体なら 1, Y: 1, Z: 1)。

    弾の X 軸はモーションパスの follow で常に進行方向を向くので、
    X だけ伸ばすとカーブの向きに沿って伸びた形になる。
    """
    shape_param = dict((p.name, p) for p in HomingTool.params)["shape"]
    stretch_on = cmds.createNode("condition", name=prefix + "_stretchOn")
    cmds.connectAttr(attr("shape"), stretch_on + ".firstTerm")
    cmds.setAttr(stretch_on + ".secondTerm",
                 shape_param.choices.index(SHAPE_SQUASHED))
    cmds.connectAttr(attr("stretch"), stretch_on + ".colorIfTrueR")
    cmds.setAttr(stretch_on + ".colorIfFalseR", 1.0)
    owned.append(stretch_on)

    scale = cmds.createNode("multiplyDivide", name=prefix + "_scale")
    owned.append(scale)
    cmds.connectAttr(stretch_on + ".outColorR", scale + ".input1X")
    cmds.setAttr(scale + ".input1Y", 1.0)
    cmds.setAttr(scale + ".input1Z", 1.0)
    for axis in "XYZ":
        cmds.connectAttr(attr("radius"), scale + ".input2" + axis)
    return scale + ".output"


def _attach_motion_path(cmds, bullet, curve_shape, start, end, name):
    """bullet を curve_shape に沿って動かす motionPath を作る (進み具合は _key_travel)。

    cmds.pathAnimation はアンドゥチャンク内で使うと、アンドゥ時に
    それ以前の操作が戻らなくなる (Maya 2027 で確認) ため、
    motionPath ノードを直接組む。設定は pathAnimation の
    -fractionMode -follow -followAxis x -upAxis y
    -worldUpType vector -worldUpVector 0 1 0 と同じ。
    """
    mp = cmds.createNode("motionPath", name=name)
    cmds.setAttr(mp + ".fractionMode", 1)  # 弧長基準 (等速)
    cmds.setAttr(mp + ".follow", 1)
    cmds.setAttr(mp + ".frontAxis", 0)     # X
    cmds.setAttr(mp + ".upAxis", 1)        # Y
    cmds.setAttr(mp + ".worldUpType", 3)   # vector
    cmds.setAttr(mp + ".worldUpVector", 0.0, 1.0, 0.0, type="double3")
    cmds.connectAttr(curve_shape + ".worldSpace[0]", mp + ".geometryPath")
    cmds.connectAttr(bullet + ".rotateOrder", mp + ".rotateOrder")
    cmds.connectAttr(mp + ".allCoordinates", bullet + ".translate")
    cmds.connectAttr(mp + ".rotate", bullet + ".rotate")
    # Maya のマニピュレータ表示用 (pathAnimation と同じ接続)
    cmds.connectAttr(mp + ".message", bullet + ".specifiedManipLocation")
    return mp


def _key_travel(cmds, mp, keys, template):
    """進み具合のキーのアニメーションカーブを作り、中継ノードを通して mp.uValue につなぐ。

    (カーブ, 中継ノード) を返す。template (1 発目のカーブ) があれば複製して時間をずらすだけにする
    (減速ありはキーが多いので、弾ごとに打つと遅い)。
    アニメーションカーブを uValue に直接つなぐと、Maya がキーごとに軌道カーブ上に位置マーカー
    (フレーム番号) を作る (減速ありは 1 フレームに 4 キーで数字が並ぶ)。中継ノード (addDoubleLinear)
    を挟むとマーカーはできない。マーカーを後から隠す (setAttr) と、リドゥで Maya が落ちる。
    """
    if template is None:
        curve = cmds.createNode("animCurveTU", name=mp + "_uValue")
        for t, u in keys:
            cmds.setKeyframe(curve, time=t, value=u, inTangentType="linear", outTangentType="linear")
    else:
        template_curve, template_start = template
        curve = cmds.duplicate(template_curve, name=mp + "_uValue")[0]
        offset = keys[0][0] - template_start
        if offset:
            cmds.keyframe(curve, edit=True, relative=True, timeChange=offset)
    relay = cmds.createNode("addDoubleLinear", name=mp + "_uRelay")
    cmds.connectAttr(curve + ".output", relay + ".input1")
    cmds.connectAttr(relay + ".output", mp + ".uValue")
    return curve, relay


def _components(plug):
    """位置のプラグ (ロケータの worldPosition[0] / decomposeMatrix の outputTranslate) の X / Y / Z。"""
    if ".worldPosition[" in plug:
        return [plug + ".worldPosition" + a for a in "XYZ"]
    return [plug + a for a in "XYZ"]


def _build_path(cmds, plugs, smooth, prefix, root, owned):
    """全部のロケータを通る軌道カーブ (path_control_points と同じ制御点)。
    制御点はエクスプレッションがロケータの位置から計算する (ロケータを動かすと付いてくる)。"""
    n = len(plugs)
    points = [cmds.getAttr(p)[0] for p in plugs]
    cvs = path_control_points(points, smooth)
    degree = 3 if (smooth and n >= 2) else 1
    curve = cmds.curve(degree=degree, point=cvs, knot=path_knots(n, smooth and n >= 2),
                       name=prefix + "_path")
    curve = cmds.ls(cmds.parent(curve, root)[0], long=True)[0]
    owned.append(curve)
    cmds.setAttr(curve + ".inheritsTransform", 0)
    cmds.setAttr(curve + ".overrideEnabled", 1)
    cmds.setAttr(curve + ".overrideDisplayType", 1)  # テンプレート
    shape = cmds.listRelatives(curve, shapes=True, fullPath=True)[0]
    short = shape.split("|")[-1]

    code = [u"vector $P[];"]
    for i, plug in enumerate(plugs):
        x, y, z = _components(plug)
        code.append(u"$P[{i}] = <<{x}, {y}, {z}>>;".format(i=i, x=x, y=y, z=z))
    if degree == 3:
        code.append(u"vector $E0 = 2 * $P[0] - $P[1];")
        code.append(u"vector $E1 = 2 * $P[{a}] - $P[{b}];".format(a=n - 1, b=n - 2))

        def pt(i):
            if i < 0:
                return u"$E0"
            if i >= n:
                return u"$E1"
            return u"$P[%d]" % i

        exprs = [pt(0)]
        for i in range(n - 1):
            exprs.append(u"{b} + ({c} - {a}) / 6.0".format(a=pt(i - 1), b=pt(i), c=pt(i + 1)))
            exprs.append(u"{c} - ({d} - {b}) / 6.0".format(b=pt(i), c=pt(i + 1), d=pt(i + 2)))
            exprs.append(pt(i + 1))
    else:
        exprs = [u"$P[%d]" % i for i in range(n)]
    code.append(u"vector $c;")
    for k, e in enumerate(exprs):
        code.append(u"$c = {e}; {s}.controlPoints[{k}].xValue = $c.x; {s}.controlPoints[{k}].yValue = $c.y; "
                    u"{s}.controlPoints[{k}].zValue = $c.z;".format(e=e, s=short, k=k))
    owned.append(cmds.expression(name=prefix + "_pathShape", alwaysEvaluate=False, unitConversion="all",
                                 string=u"\n".join(code) + u"\n"))
    return curve
