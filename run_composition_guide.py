# -*- coding: utf-8 -*-
"""Maya の外で構図ガイドのウインドウを開く (図と使い方を見る用・画面の確認用)。

    python run_composition_guide.py

シーンを触るボタン (カメラに付ける・削除など) は押せない状態で表示される。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from composition_guide.ui.qt import QtWidgets  # noqa: E402


def main():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    import composition_guide
    composition_guide.show()
    run = getattr(app, "exec", None) or app.exec_
    return run()


if __name__ == "__main__":
    sys.exit(main())
