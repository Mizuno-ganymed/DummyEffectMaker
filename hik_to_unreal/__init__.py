# -*- coding: utf-8 -*-
"""HumanIK → Unreal Engine: HumanIK のキャラクターを全部 (カメラ・BG・エフェクトも)、Unreal Engine のシーケンサーへ持っていく (Maya のツール)。

    import hik_to_unreal
    hik_to_unreal.show()

maya_export.py が Maya の中、import_hik_to_unreal.py が Unreal Engine の中で動く (書き出し先にコピーされる)。
"""
__version__ = "1.2.1"


def show():
    """書き出しのウインドウを開く。"""
    from . import maya_export
    maya_export.show()
