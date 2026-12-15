# -*- coding: utf-8 -*-
# 構図ガイド: Maya のスクリプトエディタ (Python タブ) に貼り付けて実行する起動スクリプト (開発中向け)。
# シェルフにドラッグしてボタンにしておくと便利。
# REPO_PATH をこのリポジトリを置いた場所に書き換えてください。
import sys

REPO_PATH = r"C:/path/to/DummyEffectMaker"

if REPO_PATH not in sys.path:
    sys.path.insert(0, REPO_PATH)

# 毎回最新のコードを読み込み直してから開く
for _name in list(sys.modules):
    if _name == "composition_guide" or _name.startswith("composition_guide."):
        del sys.modules[_name]

import composition_guide  # noqa: E402

composition_guide.show()
