# -*- coding: utf-8 -*-
"""構図ガイドの設定 (名前・表示名・既定値・範囲)。Maya 版と Blender 版で共通。

Maya / Blender のどちらにも依存しない。
"""
from __future__ import absolute_import

from . import lines as cg


class Setting(object):
    """設定 1 つ。kind は "choice" / "bool" / "color" / "float"。

    only: このガイドの時だけ効く設定 (ほかのガイドの時は、画面で薄く表示する)。
    """

    def __init__(self, name, label, default, kind, choices=None, minimum=None, maximum=None,
                 step=1.0, decimals=1, tooltip=u"", only=None):
        self.name = name
        self.label = label
        self.default = default
        self.kind = kind
        self.choices = list(choices or [])
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.decimals = decimals
        self.tooltip = tooltip
        self.only = only

    def clean(self, value):
        """value をこの設定の型・範囲に直す (選択肢に無い値は既定値)。"""
        if self.kind == "choice":
            return value if value in self.choices else self.default
        if self.kind == "bool":
            return bool(value)
        if self.kind == "color":
            return tuple(min(max(float(c), 0.0), 1.0) for c in tuple(value)[:3])
        value = float(value)
        if self.minimum is not None:
            value = max(value, self.minimum)
        if self.maximum is not None:
            value = min(value, self.maximum)
        return value


SETTINGS = [
    Setting("guide", u"ガイド", cg.GUIDE_THIRDS, "choice", choices=cg.GUIDES,
            tooltip=u"画面に重ねる構図の線 (キーも打てる)"),
    Setting("diagonals", u"対角線", cg.DIAGONAL_BOTH, "choice", choices=cg.DIAGONALS, only=cg.GUIDE_DYNAMIC,
            tooltip=u"ダイナミックシンメトリー: どちらの対角線 (と、それに直角な直交線) を出すか"),
    Setting("spiral_corner", u"渦の中心", cg.CORNERS[0], "choice", choices=cg.CORNERS, only=cg.GUIDE_SPIRAL,
            tooltip=u"黄金螺旋: 渦の中心を、画面のどのすみに寄せるか"),
    Setting("spiral_squares", u"正方形の区切り", True, "bool", only=cg.GUIDE_SPIRAL,
            tooltip=u"黄金螺旋: 螺旋を作る正方形の区切りの線も出す"),
    Setting("color", u"色", (1.0, 0.85, 0.2), "color", tooltip=u"線の色"),
    Setting("line_width", u"線の太さ (ピクセル)", 2.0, "float", minimum=1.0, maximum=10.0, step=0.5, decimals=1,
            tooltip=u"線の太さ"),
    Setting("distance", u"カメラからの距離", 1.0, "float", minimum=0.001, step=0.5, decimals=3,
            tooltip=u"線を置く位置。カメラのニアクリップより大きく\n"
                    u"(線は物の手前に描かれるので、物より遠くてもよい)"),
]
BY_NAME = dict((s.name, s) for s in SETTINGS)
NAMES = [s.name for s in SETTINGS]


def defaults():
    return dict((s.name, s.default) for s in SETTINGS)


def clean(values):
    """全部の設定がそろった辞書 (values に無いものは既定値。知らない名前は捨てる)。"""
    out = defaults()
    for name, value in (values or {}).items():
        if name in BY_NAME:
            out[name] = BY_NAME[name].clean(value)
    return out
