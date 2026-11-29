# -*- coding: utf-8 -*-
"""Dummy Effect Maker (Maya 版) のインストール本体。install.mel から呼ばれる。

    1. 同じフォルダの dummy_effect_maker を、Maya のユーザーのスクリプトフォルダ
       (マイドキュメント/maya/scripts) にコピーする。前の版があれば置き換える
    2. 読み込み済みの古い版を忘れさせる (Maya を再起動しなくてよい)
    3. 今のシェルフに「DFX」ボタンを作る (前に作ったボタンは置き換える)
    4. ランチャーを開く

入れる先は環境変数 DFX_INSTALL_DIR で変えられる (テスト用)。
"""
from __future__ import absolute_import

import os
import shutil
import sys

PACKAGE = "dummy_effect_maker"
SHELF_TAG = "dfxDummyEffectMaker"   # このインストーラが作ったシェルフボタンの印
SHELF_COMMAND = "import dummy_effect_maker\ndummy_effect_maker.show()\n"


def install_dir():
    """入れる先 (マイドキュメント/maya/scripts。どの Maya の版からも読まれる)。"""
    override = os.environ.get("DFX_INSTALL_DIR")
    if override:
        return override
    from maya import cmds
    return os.path.join(cmds.internalVar(userAppDir=True), "scripts")


def copy_package(src_dir, dest_root):
    """src_dir/dummy_effect_maker を dest_root に入れる (前の版は消してから)。入れた場所を返す。"""
    src = os.path.join(src_dir, PACKAGE)
    if not os.path.isdir(src):
        raise RuntimeError(u"%s が見つかりません (zip を展開したフォルダから入れてください)" % src)
    dest = os.path.join(dest_root, PACKAGE)
    if not os.path.isdir(dest_root):
        os.makedirs(dest_root)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dest


def forget_loaded():
    """読み込み済みの dummy_effect_maker を忘れさせる (次の import で新しい版を読む)。"""
    for name in list(sys.modules):
        if name == PACKAGE or name.startswith(PACKAGE + "."):
            del sys.modules[name]


def add_shelf_button():
    """今開いているシェルフに「DFX」ボタンを作る (前に作ったものは消す)。作ったシェルフ名を返す。"""
    from maya import cmds, mel
    top = mel.eval("global string $gShelfTopLevel; $dfxTmp = $gShelfTopLevel;")
    if not top or not cmds.tabLayout(top, exists=True):
        return None
    shelf = cmds.tabLayout(top, query=True, selectTab=True)
    for button in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
        if (cmds.shelfButton(button, exists=True)
                and cmds.shelfButton(button, query=True, docTag=True) == SHELF_TAG):
            cmds.deleteUI(button)
    cmds.setParent(shelf)
    cmds.shelfButton(label="DFX", imageOverlayLabel="DFX", image="pythonFamily.png",
                     annotation=u"Dummy Effect Maker (ランチャーを開く)", docTag=SHELF_TAG,
                     command=SHELF_COMMAND, sourceType="python")
    try:
        mel.eval("saveAllShelves $gShelfTopLevel;")
    except RuntimeError:
        pass
    return shelf


def install(src_dir, show=True):
    from maya import cmds
    dest_root = install_dir()
    dest = copy_package(src_dir, dest_root)
    if dest_root not in sys.path:
        sys.path.insert(0, dest_root)
    forget_loaded()
    import dummy_effect_maker
    version = getattr(dummy_effect_maker, "__version__", "?")
    shelf = None
    if not cmds.about(batch=True):
        shelf = add_shelf_button()
    message = u"Dummy Effect Maker %s を入れました: %s" % (version, dest)
    if shelf:
        message += u"\nシェルフ「%s」に DFX ボタンを作りました" % shelf
    print(message)
    if not cmds.about(batch=True):
        cmds.inViewMessage(amg=u"Dummy Effect Maker %s を入れました" % version, pos="midCenter", fade=True)
        if show:
            dummy_effect_maker.show()
    return dest


if __name__ == "__dfx_install__":
    install(os.path.dirname(os.path.abspath(__file__)))
