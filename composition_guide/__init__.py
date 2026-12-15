# -*- coding: utf-8 -*-
"""構図ガイド (Composition Guide)

カメラの画面に、構図の目安の線 (3 分割・ファイグリッド・ダイナミックシンメトリー・黄金螺旋) を重ねるツール。
追加の機能として、カメラの背景に絵・動画 (mp4 など) を貼れる (ウインドウの「背景」タブ)。
Maya 版 (このウインドウ) と Blender 版 (composition_guide.blender。アドオン) がある。
ほかのツール (Dummy Effect Maker など) には依存しない。これだけで動く。

Maya のスクリプトエディタ (Python) から:

    import composition_guide
    composition_guide.show()
"""
from __future__ import absolute_import

import importlib
import sys

__version__ = "1.1.0"

_window = None


def maya_backend():
    """Maya の中なら、シーンを触るモジュール (maya_guide)。Maya の外なら None。"""
    try:
        from maya import cmds
        cmds.about(version=True)
    except Exception:   # Maya が無い・Maya の外 (mayapy で初期化前も含む)
        return None
    from . import maya_guide
    return maya_guide


def _maya_main_window():
    try:
        from maya import OpenMayaUI as omui
        from .ui.qt import QtWidgets, wrapInstance
        ptr = omui.MQtUtil.mainWindow()
        return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    except Exception:
        return None


def show():
    """ウインドウを開く (既に開いていれば閉じて開き直す)。"""
    global _window
    from .ui.qt import QtWidgets
    from .ui.window import GuideWindow, WINDOW_OBJECT_NAME

    if QtWidgets.QApplication.instance() is None:
        raise RuntimeError("QApplication がありません。Maya の外では run_composition_guide.py を使ってください")
    for widget in QtWidgets.QApplication.topLevelWidgets():
        if widget.objectName() == WINDOW_OBJECT_NAME:
            widget.close()
            widget.deleteLater()
    backend = maya_backend()
    _window = GuideWindow(backend, parent=_maya_main_window() if backend else None)
    _window.show()
    return _window


def reload_and_show():
    """パッケージを丸ごと読み直してウインドウを開き直す (開発用)。"""
    name = __name__
    for mod_name in list(sys.modules):
        if mod_name == name or mod_name.startswith(name + "."):
            del sys.modules[mod_name]
    return importlib.import_module(name).show()
