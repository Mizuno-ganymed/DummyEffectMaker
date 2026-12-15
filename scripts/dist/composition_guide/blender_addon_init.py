# -*- coding: utf-8 -*-
"""構図ガイド (Blender 版) のアドオン (配布用)。

入れ方: 編集 → プリファレンス → アドオン → 右上の ∨ → 「ディスクからインストール」で、この zip を選び、
有効にする。3D ビューの右のサイドバー (N キー) に「構図ガイド」タブが出る。
ツールのコード (composition_guide) は、このアドオンのフォルダの中にある。
"""
import os
import sys

bl_info = {
    "name": "Composition Guide",
    "description": u"カメラの画面に構図の目安の線 (3 分割・ファイグリッド・ダイナミックシンメトリー・黄金螺旋) を重ねる。"
                   u"カメラの背景に絵・動画も貼れる",
    "version": (0, 0, 0),   # 配布用の zip を作る時に書き換える
    "blender": (4, 2, 0),
    "location": u"3D ビュー > サイドバー > 構図ガイド",
    "category": "Camera",
}

HERE = os.path.dirname(os.path.abspath(__file__))


def register():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import composition_guide.blender as cgb
    cgb.register()


def unregister():
    try:
        import composition_guide.blender as cgb
        cgb.unregister()
    except ImportError:
        pass
    for name in list(sys.modules):   # 次に有効にした時 (入れ直した時) に新しいコードを読むように
        if name == "composition_guide" or name.startswith("composition_guide."):
            del sys.modules[name]
