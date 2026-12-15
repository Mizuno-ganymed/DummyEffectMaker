# -*- coding: utf-8 -*-
# 構図ガイド: Blender のテキストエディタに貼り付けて「スクリプト実行」する起動スクリプト (開発中向け)。
# 3D ビューの右のサイドバー (N キー) に「構図ガイド」タブが出る。
# REPO_PATH をこのリポジトリを置いた場所に書き換えてください。
# (普段使う時は、配布用の zip をアドオンとして入れる。python scripts/build_dist.py で作る)
import sys

REPO_PATH = r"C:/path/to/DummyEffectMaker"

if REPO_PATH not in sys.path:
    sys.path.insert(0, REPO_PATH)

# 毎回最新のコードを読み込み直して登録し直す
try:
    import composition_guide.blender as _old
    _old.unregister()
except Exception:
    pass
for _name in list(sys.modules):
    if _name == "composition_guide" or _name.startswith("composition_guide."):
        del sys.modules[_name]

import composition_guide.blender as cgb  # noqa: E402

cgb.register()
