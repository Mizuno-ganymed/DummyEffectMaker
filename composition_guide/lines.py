# -*- coding: utf-8 -*-
"""構図ガイドの線と、使い方の文章 (Maya 版・Blender 版・使い方の図で共通)。

画面の座標は (u, v): 左下が (0, 0)、右上が (1, 1)。aspect は画面の横 / 縦。
3 分割・ファイグリッド・黄金螺旋は画面の大きさに合わせて伸ばす (どの縦横比でも同じ u, v)。
ダイナミックシンメトリーの「直交線」は、本当の画面の上で対角線と直角に交わるので、縦横比で変わる。

Maya / Blender のどちらにも依存しない。
"""
from __future__ import absolute_import

import math

PHI = (1.0 + math.sqrt(5.0)) / 2.0

GUIDE_THIRDS = u"3分割"
GUIDE_PHI = u"ファイグリッド"
GUIDE_DYNAMIC = u"ダイナミックシンメトリー"
GUIDE_SPIRAL = u"黄金螺旋"
GUIDES = [GUIDE_THIRDS, GUIDE_PHI, GUIDE_DYNAMIC, GUIDE_SPIRAL]

DIAGONAL_BOTH = u"両方"
DIAGONAL_RISING = u"左下から右上"
DIAGONAL_FALLING = u"左上から右下"
DIAGONALS = [DIAGONAL_BOTH, DIAGONAL_RISING, DIAGONAL_FALLING]

# 黄金螺旋の渦の中心 (この順番が Maya の enum の番号)
CORNERS = [u"右下", u"左下", u"右上", u"左上"]

SPIRAL_STEPS = 12          # 正方形を切り取る回数
SPIRAL_ARC_SAMPLES = 24    # 1/4 円 1 つの分割数


# ---------------------------------------------------------------- 線
def thirds_lines():
    k = (1.0 / 3.0, 2.0 / 3.0)
    return [[(u, 0.0), (u, 1.0)] for u in k] + [[(0.0, v), (1.0, v)] for v in k]


def phi_lines():
    """ファイグリッド: 1 : 0.618 : 1 に分ける (位置は 1/φ² と 1/φ)。"""
    k = (1.0 / PHI ** 2, 1.0 / PHI)
    return [[(u, 0.0), (u, 1.0)] for u in k] + [[(0.0, v), (1.0, v)] for v in k]


def reciprocal_end(aspect):
    """右下の角から、左下→右上の対角線に直角に引いた線が、画面の端に当たる所 (u, v)。"""
    a2 = max(aspect, 1e-6) ** 2
    if aspect >= 1.0:
        return (1.0 - 1.0 / a2, 1.0)     # 上の辺に当たる
    return (0.0, a2)                     # 左の辺に当たる


def dynamic_lines(aspect, diagonals=DIAGONAL_BOTH):
    """ダイナミックシンメトリー: 対角線と、ほかの 2 つの角からそれに直角に引いた線 (直交線)。

    戻り値は [(組, 線)]。組は "rising" (左下→右上の対角線と、その直交線) か "falling"。
    """
    ru, rv = reciprocal_end(aspect)
    rising = [[(0.0, 0.0), (1.0, 1.0)],
              [(1.0, 0.0), (ru, rv)],
              [(0.0, 1.0), (1.0 - ru, 1.0 - rv)]]
    falling = [[(0.0, 1.0), (1.0, 0.0)],
               [(0.0, 0.0), (1.0 - ru, rv)],
               [(1.0, 1.0), (ru, 1.0 - rv)]]
    out = []
    if diagonals != DIAGONAL_FALLING:
        out += [("rising", l) for l in rising]
    if diagonals != DIAGONAL_RISING:
        out += [("falling", l) for l in falling]
    return out


def _spiral_raw(steps=SPIRAL_STEPS, samples=SPIRAL_ARC_SAMPLES):
    """黄金長方形 (横 φ・縦 1) を、左・上・右・下の順に正方形を切り取って作る螺旋。

    渦の中心は右下寄り。(螺旋の点, 正方形の区切りの線, 残った長方形) を返す (黄金長方形の座標)。
    """
    x0, y0, x1, y1 = 0.0, 0.0, PHI, 1.0
    pts, dividers = [], []
    for k in range(steps):
        side = k % 4
        if side == 0:      # 左の正方形。中心は右下の角
            s = y1 - y0
            c, a0 = (x0 + s, y0), math.pi
            dividers.append([(x0 + s, y0), (x0 + s, y1)])
            x0 += s
        elif side == 1:    # 上の正方形。中心は左下の角
            s = x1 - x0
            c, a0 = (x0, y1 - s), math.pi / 2
            dividers.append([(x0, y1 - s), (x1, y1 - s)])
            y1 -= s
        elif side == 2:    # 右の正方形。中心は左上の角
            s = y1 - y0
            c, a0 = (x1 - s, y1), 0.0
            dividers.append([(x1 - s, y0), (x1 - s, y1)])
            x1 -= s
        else:              # 下の正方形。中心は右上の角
            s = x1 - x0
            c, a0 = (x1, y0 + s), -math.pi / 2
            dividers.append([(x0, y0 + s), (x1, y0 + s)])
            y0 += s
        for j in range(samples + 1):
            if pts and j == 0:
                continue
            a = a0 - (math.pi / 2) * j / samples
            pts.append((c[0] + s * math.cos(a), c[1] + s * math.sin(a)))
    return pts, dividers, (x0, y0, x1, y1)


def _flip(pt, corner):
    u, v = pt
    i = CORNERS.index(corner)
    if i in (1, 3):
        u = 1.0 - u
    if i in (2, 3):
        v = 1.0 - v
    return (u, v)


def spiral_lines(corner=CORNERS[0], squares=True):
    """黄金螺旋 (画面に合わせて横に伸ばす)。[(組, 線)]。組は "spiral" か "squares"。"""
    pts, dividers, _ = _spiral_raw()
    norm = lambda p: _flip((p[0] / PHI, p[1]), corner)
    out = [("spiral", [norm(p) for p in pts])]
    if squares:
        out += [("squares", [norm(p) for p in d]) for d in dividers]
    return out


def spiral_eye(corner=CORNERS[0]):
    """渦の中心 (u, v)。"""
    _, _, (x0, y0, x1, y1) = _spiral_raw(steps=40, samples=1)
    return _flip(((x0 + x1) / 2.0 / PHI, (y0 + y1) / 2.0), corner)


def guide_lines(v, aspect):
    """v (パラメータ) で選んだガイドの線 [(組, [(u, v), ...])]。"""
    guide = v["guide"]
    if guide == GUIDE_THIRDS:
        return [("thirds", l) for l in thirds_lines()]
    if guide == GUIDE_PHI:
        return [("phi", l) for l in phi_lines()]
    if guide == GUIDE_DYNAMIC:
        return dynamic_lines(aspect, v["diagonals"])
    return spiral_lines(v["spiral_corner"], v["spiral_squares"])


# ---------------------------------------------------------------- 主役を置く目安の点 (使い方の図)
def _intersect(a, b):
    (x1, y1), (x2, y2) = a
    (x3, y3), (x4, y4) = b
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def focus_points(v, aspect):
    """主役を置く目安の点 (線の交わる所・渦の中心)。"""
    guide = v["guide"]
    if guide in (GUIDE_THIRDS, GUIDE_PHI):
        lines = thirds_lines() if guide == GUIDE_THIRDS else phi_lines()
        return [(l[0][0], h[0][1]) for l in lines[:2] for h in lines[2:]]
    if guide == GUIDE_DYNAMIC:
        out = []
        for group in ("rising", "falling"):
            lines = [l for g, l in dynamic_lines(aspect, v["diagonals"]) if g == group]
            if lines:
                out += [p for p in (_intersect(lines[0], lines[1]), _intersect(lines[0], lines[2])) if p]
        return out
    return [spiral_eye(v["spiral_corner"])]


# ---------------------------------------------------------------- 使い方
HELP = {
    GUIDE_THIRDS: {
        "summary": u"画面を縦横 3 つずつに分ける、いちばん基本の構図です。",
        "how": [
            u"主役 (顔・目・ぶつかる所) を、線の交わる 4 つの点のどれかに置きます。",
            u"地平線や水平線は、真ん中ではなく上か下の横線に合わせます (空を見せたいなら下の線、地面なら上の線)。",
            u"人物は、縦の線に体の軸を合わせ、顔の向いている側 (視線の先) を広く空けます。",
            u"動いている物は、進む向きの前を広く空けて置くと、動きが止まって見えません。",
        ],
        "tips": u"迷ったらまずこれ。真ん中に置くよりも落ち着きと動きが出ます。",
    },
    GUIDE_PHI: {
        "summary": u"3 分割を黄金比 (1 : 0.618 : 1) で分けたものです。線が 3 分割より真ん中に寄ります。",
        "how": [
            u"使い方は 3 分割と同じです。主役を線の交わる点に置きます。",
            u"3 分割より中央寄りなので、主役を大きく、背景を広く入れたい時に収まりがよくなります。",
            u"左右の余白を少し広く取れるので、引きの絵 (風景の中の人物など) で効きます。",
        ],
        "tips": u"3 分割だと端に寄りすぎると感じた時に切り替えて比べてみてください。",
    },
    GUIDE_DYNAMIC: {
        "summary": (u"対角線と、残りの角から対角線に直角に引いた線 (直交線) で、画面に斜めの流れを作ります。"
                    u"線は今の画面の縦横比で引き直されます。"),
        "how": [
            u"主役や大事な物を、対角線と直交線の交わる点に置きます。",
            u"腕・剣・道・建物のふち・カメラの動きの向きなどの「斜めの線」を、対角線か直交線に沿わせると、"
            u"画面に勢いが出ます。",
            u"「左下から右上」は上っていく・前向きな流れ、「左上から右下」は下っていく・落ちていく流れになりやすいです"
            u" (「対角線」で片方だけにできます)。",
            u"アクションのカットで、動く向きを対角線に合わせると、動きが大きく見えます。",
        ],
        "tips": u"水平・垂直の 3 分割に比べて、動きや緊張感のある構図を作る時に向いています。",
    },
    GUIDE_SPIRAL: {
        "summary": (u"黄金長方形から正方形を切り取り続けてできる螺旋です。"
                    u"画面に合わせて伸ばしてあり、目は渦の中心に吸い寄せられます。"),
        "how": [
            u"いちばん見せたい物 (目・手元・ぶつかる所) を渦の中心に置きます。",
            u"ほかの物 (体・腕・背景の線) を螺旋の曲線に沿って並べると、見る人の目が外から中心へ流れます。",
            u"「渦の中心」で、中心を四すみのどこに寄せるかを選べます。主役のいる側に合わせます。",
            u"正方形の区切りの線も、3 分割の線のように、地平線や柱の位置の目安になります。",
        ],
        "tips": u"人物の寄り・振り向き・回り込むカメラなど、曲線の流れがある絵に向いています。",
    },
}


def help_html(aspect=16.0 / 9.0, v=None):
    """使い方のページ (HTML。図は SVG)。Blender 版で、ブラウザで開くのに使う。"""
    v = dict(v or {})
    v.setdefault("diagonals", DIAGONAL_BOTH)
    v.setdefault("spiral_corner", CORNERS[0])
    v.setdefault("spiral_squares", True)
    w, h = 480.0, 480.0 / aspect
    parts = [u"<!doctype html><html lang='ja'><head><meta charset='utf-8'><title>構図ガイドの使い方</title>",
             u"<style>body{font-family:sans-serif;background:#222;color:#eee;margin:24px;max-width:980px}"
             u"section{display:flex;gap:24px;margin-bottom:32px;align-items:flex-start}"
             u"h2{margin:0 0 8px}svg{flex:none;background:#3a4450}li{margin:4px 0}"
             u".tips{color:#fc6}</style></head><body><h1>構図ガイドの使い方</h1>"]
    for guide in GUIDES:
        vv = dict(v, guide=guide)
        svg = [u"<svg width='%d' height='%d' viewBox='0 0 %f %f'>" % (w, h, w, h)]
        for _, line in guide_lines(vv, aspect):
            pts = u" ".join(u"%.2f,%.2f" % (u * w, (1.0 - y) * h) for u, y in line)
            svg.append(u"<polyline points='%s' fill='none' stroke='#ffd633' stroke-width='1.5'/>" % pts)
        for u, y in focus_points(vv, aspect):
            svg.append(u"<circle cx='%.2f' cy='%.2f' r='7' fill='none' stroke='#ff5050' stroke-width='2'/>"
                       % (u * w, (1.0 - y) * h))
        svg.append(u"</svg>")
        doc = HELP[guide]
        items = u"".join(u"<li>%s</li>" % s for s in doc["how"])
        parts.append(u"<section>%s<div><h2>%s</h2><p>%s</p><ul>%s</ul><p class='tips'>%s</p></div></section>"
                     % (u"".join(svg), guide, doc["summary"], items, doc["tips"]))
    parts.append(u"<p>赤い丸: 主役を置く目安の点。</p></body></html>")
    return u"".join(parts)
