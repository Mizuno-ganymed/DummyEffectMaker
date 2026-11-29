# -*- coding: utf-8 -*-
"""タブの一番上 (最初のグループの上) に出す説明。Maya のランチャーと Blender のサイドバーで共通。

タブを足したり説明を変えたりする時は、TAB_NOTES に「タブ名: 説明」を足す (改行は \\n)。
"""
from __future__ import absolute_import

TAB_NOTES = {
    u"カメラ": u"カメラを選択して、エフェクトを選択してください。",
}


def note(tab):
    """tab の説明 (無ければ空)。"""
    return TAB_NOTES.get(tab, u"")
