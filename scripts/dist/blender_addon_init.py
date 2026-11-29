# -*- coding: utf-8 -*-
"""Dummy Effect Maker (Blender 版) のアドオン (配布用)。

入れ方: 編集 → プリファレンス → アドオン → 右上の ∨ → 「ディスクからインストール」で、この zip を選び、
有効にする。3D ビューの右のサイドバー (N キー) に「Dummy Effect」タブが出る。
ツールのコード (dummy_effect_maker) は、このアドオンのフォルダの中にある。
"""
import os
import sys

bl_info = {
    "name": "Dummy Effect Maker",
    "description": u"プレビズ用のダミーエフェクト (Maya 版と同じパラメータ・Unreal 用の書き出し)",
    "version": (0, 0, 0),   # 配布用の zip を作る時に書き換える
    "blender": (4, 2, 0),
    "location": u"3D ビュー > サイドバー > Dummy Effect",
    "category": "Animation",
}

HERE = os.path.dirname(os.path.abspath(__file__))


def register():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import dummy_effect_maker.blender as dfx
    dfx.register()


def unregister():
    try:
        import dummy_effect_maker.blender as dfx
        dfx.unregister()
    except ImportError:
        pass
    for name in list(sys.modules):   # 次に有効にした時 (入れ直した時) に新しいコードを読むように
        if name == "dummy_effect_maker" or name.startswith("dummy_effect_maker."):
            del sys.modules[name]
