# -*- coding: utf-8 -*-
"""カメラタブ: スピードライン (トンネル)。消失点が画面の中にあるスピードライン。

カメラがトンネル (円柱) の中にいて、トンネルの内側の壁に並んだ線 (や星・ハート・菱形) が、
軸に沿って奥へ (または手前へ) 流れていく。

    dfx_tunnelN              ルート (パラメータ。カメラとつながる)
      dfx_tunnelN_vanish     消失点 (ロケータ。カメラに付いて動く (offsetParentMatrix)。移動はカメラの空間で、
                             X / Y に動かすと消失点が画面の中で動く)
      dfx_tunnelN_follow     カメラに張り付く (ペアレントコンストレイント)
        dfx_tunnelN_tunnel   トンネルの向き (消失点へのエイムコンストレイント。ローカル -Z が消失点の向き)
          dfx_tunnelN_items  線・形 (毎フレーム、トンネルの空間で置き直す)
          dfx_tunnelN_ghostK 残像 K 段目 (残像を選んだ時。少し前の線・形のコピー。段ごとにマテリアルが別)
          dfx_tunnelN_tails  尾 (尾を選んだ時。形の後ろに引く線)

線・形は「手前の端」と「完全に消える距離」の間を流れ、1 周するごとに壁の上の位置が変わる。
トンネルは軸の周りに回せる (回転 / 回転の速さ)。回り続けると、線・形はらせん (弧) を描いて流れ、
線はその通り道に沿って伸びる。線の太さはスピードラインと同じく、入り・中・終わりの 3 つで決める
(元メッシュの頂点をエクスプレッションで動かす。全部の線に効く)。
「消え始める距離」→「完全に消える距離」で小さくなって消え、カメラのすぐ前 (手前で消える距離) でも小さくなる。
計算は motion.tunnel_item と同じ式 (Blender 版も同じ関数を使う)。
"""
from __future__ import absolute_import

import math

from ..core import BaseTool, Param, ToolError
from . import _weather as wx
from . import focus_lines as fl
from .. import motion as mo

EFFECT_TYPE = "tunnel_lines"
VANISH_ATTR = "dfx_vanish"
SHAPE_LINE = u"線"
SHAPE_STAR = u"星"
SHAPE_HEART = u"ハート"
SHAPE_DIAMOND = u"菱形"
SHAPES = [SHAPE_LINE, SHAPE_STAR, SHAPE_HEART, SHAPE_DIAMOND]
TRAIL_NONE = u"なし"
TRAIL_GHOST = u"残像 (コピー)"
TRAIL_TAIL = u"尾 (線)"
TRAIL_BOTH = u"残像と尾"
TRAILS = [TRAIL_NONE, TRAIL_GHOST, TRAIL_TAIL, TRAIL_BOTH]
REBUILD = ("shape", "count", "trail", "ghost_count")
# 線の元メッシュの、長さ方向の頂点数 (多いほど太さの変化がなめらか)
WIDTH_SAMPLES = 11
H = wx.mel_hash


# ---------------------------------------------------------------- 形 (Blender 版も使う。XY 面、Z を向く)
def shape_points(shape):
    """(頂点, 面)。線は長さ 1 (Y = -1〜0。尻尾が -1、先頭が 0)、ほかは大きさ約 1 (中心が 0)。

    線の頂点は、左側 (X = -1) と右側 (X = 1) を WIDTH_SAMPLES 個ずつ (尻尾 → 先頭)。X は左右の目印で、
    本当の X は ±motion.tunnel_width_at (Maya は頂点のエクスプレッション、Blender は毎フレーム置き直す)。
    """
    if shape == SHAPE_LINE:
        n = WIDTH_SAMPLES
        ys = [-1.0 + j / float(n - 1) for j in range(n)]
        pts = [(-1.0, y, 0.0) for y in ys] + [(1.0, y, 0.0) for y in ys]
        return pts, [[j, n + j, n + j + 1, j + 1] for j in range(n - 1)]
    if shape == SHAPE_STAR:
        rim = []
        for k in range(10):
            a = math.pi / 2 + math.pi * k / 5
            rad = 0.5 if k % 2 == 0 else 0.2
            rim.append((rad * math.cos(a), rad * math.sin(a), 0.0))
    elif shape == SHAPE_HEART:
        rim = []
        for k in range(24):
            t = 2 * math.pi * k / 24
            x = 16 * math.sin(t) ** 3
            y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
            rim.append((x / 34.0, (y + 2.5) / 34.0, 0.0))
    else:   # 菱形
        rim = [(0.0, 0.5, 0.0), (-0.32, 0.0, 0.0), (0.0, -0.5, 0.0), (0.32, 0.0, 0.0)]
    pts = [(0.0, 0.0, 0.0)] + rim
    n = len(rim)
    return pts, [[0, 1 + k, 1 + (k + 1) % n] for k in range(n)]


def ghost_levels(v):
    """残像の段の数 (残像を使わない時は 0)。"""
    return int(v["ghost_count"]) if v["trail"] in (TRAIL_GHOST, TRAIL_BOTH) else 0


def has_tail(v):
    """尾を引くか (線には引かない)。"""
    return v["shape"] != SHAPE_LINE and v["trail"] in (TRAIL_TAIL, TRAIL_BOTH)


def _params():
    return [
        Param("shape", u"形", SHAPE_LINE, kind="choice", choices=SHAPES,
              tooltip=u"流れる物の形 (線は流れる向きに伸びる。ほかは壁に貼り付いて流れる)"),
        Param("count", u"数", 79, minimum=1, maximum=600),
        Param("trail", u"残像", TRAIL_NONE, kind="choice", choices=TRAILS,
              tooltip=u"残像 (コピー): 少し前の位置に、薄く小さいコピーを並べる (線にも使える)\n"
                      u"尾 (線): 形の後ろに線を引く (線の長さ・太さの設定を使う。形の時だけ)\n"
                      u"残像と尾: 両方"),
        Param("ghost_count", u"残像の数", 6, minimum=1, maximum=10,
              tooltip=u"1 つの線・形の後ろに並べるコピーの数"),
        Param("ghost_step", u"残像の間隔 (フレーム)", 4.45, minimum=0.0, step=0.5, decimals=2,
              tooltip=u"コピーを何フレーム前の位置に置くか (1 段ごと)"),
        Param("ghost_fade", u"残像の薄くなり方", 0.2, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ濃さ。1 で後ろほど薄くなる"),
        Param("ghost_shrink", u"残像の小さくなり方", 0.17, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ大きさ。1 で後ろほど小さくなる"),
        Param("direction", u"流れる向き", mo.TUNNEL_AWAY, kind="choice", choices=[mo.TUNNEL_AWAY, mo.TUNNEL_TOWARD],
              tooltip=u"奥へ: カメラの近くから消失点へ遠ざかる / 手前へ: 消失点の方から近づいてくる"),
        Param("speed", u"速さ", 1.82, minimum=0.0, step=0.1, tooltip=u"1 フレームに進む距離"),
        Param("speed_random", u"速さのばらつき", 0.19, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ速さ。1 で 0 〜「速さ」までばらつく (線・形ごとに決まり、ずっと同じ)"),
        Param("roll", u"トンネルの回転 (度)", 0.0, step=5.0, decimals=1,
              tooltip=u"トンネルを軸の周りに回す角度 (キーを打つと、その動きで回る)"),
        Param("roll_speed", u"回転の速さ (度 / フレーム)", 0.0, step=0.5, decimals=2,
              tooltip=u"トンネルが回り続ける速さ。0 以外にすると、線・形が弧を描いて (らせんで) 流れる\n"
                      u"(マイナスで逆回り)"),
        Param("radius", u"トンネルの半径", 2.8, minimum=0.01, step=0.5),
        Param("radius_random", u"半径のばらつき", 0.26, minimum=0.0, maximum=0.95, step=0.1,
              tooltip=u"壁からの浮き沈み (0 できれいな円柱の上)"),
        Param("near", u"手前の端", 0.5, minimum=0.0, step=0.5, tooltip=u"カメラからこの距離より手前には来ない"),
        Param("near_fade", u"手前で消える距離", 3.0, minimum=0.001, step=0.5,
              tooltip=u"手前の端からこの距離の間で小さくなって消える (カメラにぶつからないように)"),
        Param("fade_start", u"消え始める距離", 25.0, minimum=0.0, step=5.0,
              tooltip=u"カメラからこの距離 (トンネルの軸に沿って) から小さくなり始める"),
        Param("fade_end", u"完全に消える距離", 25.0, minimum=0.1, step=5.0,
              tooltip=u"この距離で完全に消える (トンネルの奥の端)"),
        Param("length", u"線の長さ", 2.5, minimum=0.0, step=0.5),
        Param("length_random", u"長さのばらつき", 0.54, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ長さ。1 で 0 〜「線の長さ」までばらつく (1 周するたびに変わる)"),
        Param("width_start", u"線の入りの太さ", 0.0, minimum=0.0, step=0.005, decimals=4,
              tooltip=u"線の後ろの端 (流れてくる側と反対) の太さ"),
        Param("width_mid", u"線の中の太さ", 0.0595, minimum=0.0, step=0.005, decimals=4,
              tooltip=u"線の真ん中の太さ"),
        Param("width_end", u"線の終わりの太さ", 0.0, minimum=0.0, step=0.005, decimals=4,
              tooltip=u"線の先頭の端 (進んでいく側) の太さ"),
        Param("thickness_random", u"太さのばらつき", 0.5, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"0 で全部同じ太さ。1 で 0 〜 決めた太さまでばらつく (1 周するたびに変わる)"),
        Param("size", u"形の大きさ", 0.5, minimum=0.0, step=0.1),
        Param("size_random", u"大きさのばらつき", 0.4, minimum=0.0, maximum=0.95, step=0.1),
        Param("spin", u"形の回転 (度 / フレーム)", 51.0, step=1.0, decimals=1),
        Param("spin_random", u"形の向きのばらつき", 0.6, minimum=0.0, maximum=1.0, step=0.1,
              tooltip=u"1 で形ごとにばらばらの向き、0 でそろう"),
        Param("color", u"色", (1.0, 1.0, 1.0), kind="color"),
        Param("opacity", u"不透明度", 1.0, minimum=0.0, maximum=1.0, step=0.1),
        Param("seed", u"シード", 1, minimum=0, maximum=99999),
    ]


class TunnelLinesTool(BaseTool):
    label = u"スピードライン (トンネル)"
    tab = fl.TAB
    category = u"スピードライン"
    order = 636
    tooltip = (u"カメラがトンネルの中にいるような、消失点が画面の中にあるスピードラインを作ります。\n"
               u"カメラを選んで押してください (未選択ならシーンのカメラ)。\n"
               u"消失点のロケータ (_vanish) を X / Y に動かすと、消失点が画面の中で動きます。\n"
               u"「回転の速さ」を 0 以外にすると、トンネルが回って線が弧を描いて飛んできます。\n"
               u"線のほかに、星・ハート・菱形も流せます。「残像」で、コピーを並べたり尾を引いたりできます。")
    params = _params()

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu
        return wx.create_effect(cmds, mu, ctx, v, KIND)


class TunnelLinesUpdateTool(BaseTool):
    label = u"スピードライン (トンネル) を更新"
    tab = fl.TAB
    category = u"スピードライン"
    order = 637
    tooltip = (u"選択したスピードライン (トンネル) を、ルートのアトリビュートの値で作り直します。\n"
               u"「(更新)」の付いた項目 (形・数・残像・残像の数) を変えた時に使います。消失点のロケータはそのまま。")

    def run(self, ctx, **v):
        from maya import cmds
        from . import _maya_utils as mu
        roots = [r for r in mu.selected_effect_roots()
                 if cmds.getAttr(r + "." + mu.EFFECT_TYPE_ATTR) == EFFECT_TYPE]
        if not roots:
            raise ToolError(u"更新するスピードライン (トンネル) (dfx_tunnelN、またはその中の物) を選択してください")
        return wx.rebuild_effects(cmds, mu, ctx, roots)


# ---------------------------------------------------------------- 構築 (Maya)
def _create_vanish(cmds, mu, root, v, camera=None, target=None):
    prefix = wx.short(root)
    loc = cmds.spaceLocator(name=prefix + "_vanish")[0]
    loc = cmds.ls(cmds.parent(loc, root, relative=True)[0], long=True)[0]
    cmds.setAttr(loc + ".translate", 0.0, 0.0, -20.0, type="double3")
    shape = cmds.listRelatives(loc, shapes=True, fullPath=True)[0]
    cmds.setAttr(shape + ".overrideEnabled", 1)
    cmds.setAttr(shape + ".overrideColor", 17)
    if camera:   # カメラに付いて動く (ロケータの移動はカメラの空間: -Z が前)
        cmds.connectAttr(camera + ".worldMatrix[0]", loc + ".offsetParentMatrix")
    mu.tag(loc)
    wx.link(cmds, root, VANISH_ATTR, loc)
    return loc


def _item_body(r, line, ghost=0):
    """線・形 $i の $p / $X $Y $Z / $S / $vis (トンネルの空間。motion.tunnel_item と同じ)。

    ghost: 残像の段 (motion.tunnel_ghost と同じ。残像の間隔 × 段 フレーム前の物を小さくする)。
    """
    if ghost:
        code = u"float $f = frame - {k} * {r}.dfx_ghost_step;\n".format(r=r, k=ghost)
    else:
        code = u"float $f = frame;\n"
    code += u"""float $nr = {r}.dfx_near;
float $fr = max({r}.dfx_fade_end, $nr + 0.01);
float $span = $fr - $nr;
float $spd = {r}.dfx_speed * (1 - {r}.dfx_speed_random * {h78});
float $n = $spd * $f / $span + {h71};
float $c = floor($n);
float $q = $n - $c;
int $away = ({r}.dfx_direction == 0);
float $depth = $fr - $q * $span;
if ($away) $depth = $nr + $q * $span;
float $th = 6.2831853 * {h72} + deg_to_rad({r}.dfx_roll + {r}.dfx_roll_speed * $f);
float $rr = {r}.dfx_radius * (1 + ({h73} - 0.5) * 2 * {r}.dfx_radius_random);
float $fade = clamp(0, 1, ($fr - $depth) / max($fr - {r}.dfx_fade_start, 1e-3))
            * clamp(0, 1, ($depth - $nr) / max({r}.dfx_near_fade, 1e-3));
float $ct = cos($th); float $st = sin($th);
vector $p = <<$rr * $ct, $rr * $st, -$depth>>;
vector $Zi = <<-$ct, -$st, 0>>;
int $vis = ($fade > 0);
""".format(r=r, h71=H("$i", 0, 71), h72=H("$i", "$c", 72), h73=H("$i", "$c", 73), h78=H("$i", 0, 78))
    if line:
        code += u"""float $L = {r}.dfx_length * (1 - {r}.dfx_length_random * {h77});
float $a = atan2($rr * deg_to_rad({r}.dfx_roll_speed), $spd);
float $dth = $L * sin($a) / max($rr, 1e-6);
float $dz = $L * cos($a);
float $td = $depth + $dz;
if ($away) $td = $depth - $dz;
vector $d = $p - <<$rr * cos($th - $dth), $rr * sin($th - $dth), -$td>>;
float $ch = mag($d);
vector $Y = <<0, 0, 1>>;
if ($away) $Y = <<0, 0, -1>>;
if ($ch > 1e-9) $Y = $d * (1.0 / $ch);
vector $X = cross($Y, $Zi);
if (mag($X) < 1e-6) $X = cross($Y, <<0, 0, 1>>);
$X = unit($X);
vector $Z = cross($X, $Y);
float $tk = 1 - {r}.dfx_thickness_random * {h76};
vector $S = <<$tk * $fade, $ch * $fade, 1>>;
""".format(r=r, h76=H("$i", "$c", 76), h77=H("$i", "$c", 77))
    else:
        code += u"""vector $Z = $Zi;
vector $Y0 = <<0, 0, -1>>;
vector $X0 = cross($Y0, $Z);
float $a = deg_to_rad({r}.dfx_spin * $f + 360.0 * {h75} * {r}.dfx_spin_random);
vector $X = $X0 * cos($a) + $Y0 * sin($a);
vector $Y = $Y0 * cos($a) - $X0 * sin($a);
float $sz = {r}.dfx_size * (1 + ({h74} - 0.5) * 2 * {r}.dfx_size_random) * $fade;
vector $S = <<$sz, $sz, $sz>>;
""".format(r=r, h74=H("$i", "$c", 74), h75=H("$i", "$c", 75))
    if ghost:
        code += u"$S = $S * (1 - {r}.dfx_ghost_shrink * {k} / ({r}.dfx_ghost_count + 1.0));\n".format(r=r, k=ghost)
    return code


def _width_expression(r, shapes):
    """線の元メッシュ (shapes) の頂点に太さを付ける (motion.tunnel_width_at と同じ式。左右の目印 X = ±1 からずらす)。"""
    n = WIDTH_SAMPLES
    out = [u"float $ws = {r}.dfx_width_start;".format(r=r),
           u"float $wm = {r}.dfx_width_mid;".format(r=r),
           u"float $we = {r}.dfx_width_end;".format(r=r),
           u"float $t; float $w;"]
    for j in range(n):
        out.append(u"$t = %r;" % (j / float(n - 1)))
        out.append(u"$w = max(0, $ws * 2 * ($t - 0.5) * ($t - 1) - $wm * 4 * $t * ($t - 1)"
                   u" + $we * 2 * $t * ($t - 0.5));")
        for shape in shapes:
            out.append(u"%s.pnts[%d].pntx = 1 - $w;" % (shape, j))
            out.append(u"%s.pnts[%d].pntx = $w - 1;" % (shape, n + j))
    return u"\n".join(out) + u"\n"


def _ghost_opacity_expression(r, shaders):
    """残像の段ごとの不透明度 (motion.tunnel_ghost_opacity と同じ式)。"""
    out = [u"float $op;"]
    for k, shader in enumerate(shaders, 1):
        out.append(u"$op = {r}.dfx_opacity * (1 - {r}.dfx_ghost_fade * {k} / ({r}.dfx_ghost_count + 1.0));"
                   .format(r=r, k=k))
        out.append(u"{s}.outTransparencyR = 1 - $op; {s}.outTransparencyG = 1 - $op; "
                   u"{s}.outTransparencyB = 1 - $op;".format(s=shader))
    return u"\n".join(out) + u"\n"


def build(cmds, mu, root, v):
    prefix = wx.short(root)
    owned = []
    camera = wx.find_link(cmds, root, wx.CAMERA_ATTR)
    vanish = wx.find_link(cmds, root, VANISH_ATTR)
    if not camera or not vanish:
        raise ToolError(u"%s のカメラか消失点のロケータが見つかりません" % prefix)
    follow = cmds.ls(cmds.group(empty=True, name=prefix + "_follow", parent=root), long=True)[0]
    con = cmds.parentConstraint(camera, follow, maintainOffset=False, name=prefix + "_followCamera")[0]
    owned += [follow, cmds.ls(con, long=True)[0]]
    tunnel = cmds.ls(cmds.group(empty=True, name=prefix + "_tunnel", parent=follow), long=True)[0]
    aim = cmds.aimConstraint(vanish, tunnel, aimVector=(0, 0, -1), upVector=(0, 1, 0), worldUpType="objectrotation",
                             worldUpObject=follow, worldUpVector=(0, 1, 0), name=prefix + "_aimVanish")[0]
    owned += [tunnel, cmds.ls(aim, long=True)[0]]
    line = v["shape"] == SHAPE_LINE
    src_grp =cmds.ls(cmds.group(empty=True, name=prefix + "_src", parent=root), long=True)[0]
    owned.append(src_grp)
    cmds.setAttr(src_grp + ".visibility", 0)
    _, sg = wx.flat_shader(cmds, mu, root, prefix + "_mat", owned, color_attr="color", opacity_attr="opacity")
    count = int(v["count"])
    head = u"float $sd = %s.dfx_seed;\n" % prefix
    line_shapes = []     # 太さを付ける線の元メッシュ

    def make_group(name, item_name, src_name, is_line, shading_group, body):
        src_pts, src_faces = shape_points(SHAPE_LINE if is_line else v["shape"])
        src = wx.make_mesh(cmds, prefix + src_name, src_grp, src_pts, src_faces)
        cmds.sets(src, edit=True, forceElement=shading_group)
        if is_line:
            line_shapes.append(wx.short(cmds.listRelatives(src, shapes=True, fullPath=True)[0]))
        grp = cmds.ls(cmds.group(empty=True, name=prefix + name, parent=tunnel), long=True)[0]
        owned.append(grp)
        nodes = [cmds.instance(src, name="%s%s_%03d" % (prefix, item_name, k + 1))[0] for k in range(count)]
        cmds.parent(nodes, grp, relative=True)
        nodes = cmds.listRelatives(grp, children=True, fullPath=True) or []
        wx.chunked_expressions(cmds, root, prefix + item_name, nodes, wx.TRANSFORM_OUTPUTS, head,
                               lambda a, b: body + wx.mel_store_transform(a), owned)

    make_group("_items", "_item", "_itemSrc", line, sg, _item_body(prefix, line))
    # 残像: 少し前の線・形のコピー (後ろほど薄く・小さく。段ごとにマテリアルを分ける)
    ghost_shaders = []
    for k in range(1, ghost_levels(v) + 1):
        shader, gsg = wx.flat_shader(cmds, mu, root, "%s_ghostMat%02d" % (prefix, k), owned,
                                     color_attr="color", opacity_attr=None)
        ghost_shaders.append(wx.short(shader))
        make_group("_ghost%02d" % k, "_ghost%02d" % k, "_ghostSrc%02d" % k, line, gsg,
                   _item_body(prefix, line, ghost=k))
    if ghost_shaders:
        owned.append(cmds.expression(name=prefix + "_ghostOpacity", alwaysEvaluate=True, unitConversion="all",
                                     string=_ghost_opacity_expression(prefix, ghost_shaders)))
    # 尾: 形の後ろに引く線 (線と同じ長さ・太さの設定)
    if has_tail(v):
        make_group("_tails", "_tail", "_tailSrc", True, sg, _item_body(prefix, True))
    if line_shapes:
        owned.append(cmds.expression(name=prefix + "_lineWidth", alwaysEvaluate=True, unitConversion="all",
                                     string=_width_expression(prefix, line_shapes)))
    wx.finish(cmds, mu, root, owned)


def _live():
    return tuple(p.name for p in _params() if p.name not in REBUILD)


KIND = wx.register(wx.Kind(EFFECT_TYPE, TunnelLinesTool, "dfx_tunnel#", u"スピードライン (トンネル)", _live(), REBUILD,
                           build=build, create=_create_vanish, need_camera=True, need_wind=False,
                           keep=(VANISH_ATTR,)))
