# -*- coding: utf-8 -*-
"""HumanIK → Unreal Engine (Maya 用) のインストール本体。install.mel から呼ばれる。

    1. 同じフォルダの hik_to_unreal を、Maya のユーザーのスクリプトフォルダ
       (マイドキュメント/maya/scripts) にコピーする。前の版があれば置き換える
    2. 読み込み済みの古い版を忘れさせる (Maya を再起動しなくてよい)
    3. 今のシェルフに「HIK→UE」ボタンを作る (前に作ったボタンは置き換える)
    4. ウインドウを開く

入れる先は環境変数 HIK_TO_UNREAL_INSTALL_DIR で変えられる (テスト用)。
"""
from __future__ import absolute_import

import os
import shutil
import sys

PACKAGE = "hik_to_unreal"
SHELF_TAG = "hikToUnrealTool"   # このインストーラが作ったシェルフボタンの印
SHELF_COMMAND = "import hik_to_unreal\nhik_to_unreal.show()\n"
SHELF_LABEL = u"HIK→UE"


def install_dir():
    """入れる先 (マイドキュメント/maya/scripts。どの Maya の版からも読まれる)。"""
    override = os.environ.get("HIK_TO_UNREAL_INSTALL_DIR")
    if override:
        return override
    from maya import cmds
    return os.path.join(cmds.internalVar(userAppDir=True), "scripts")


def copy_package(src_dir, dest_root):
    """src_dir/hik_to_unreal を dest_root に入れる (前の版は消してから)。入れた場所を返す。"""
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
    """読み込み済みの hik_to_unreal を忘れさせる (次の import で新しい版を読む)。"""
    for name in list(sys.modules):
        if name == PACKAGE or name.startswith(PACKAGE + "."):
            del sys.modules[name]


def add_shelf_button():
    """今開いているシェルフに「HIK→UE」ボタンを作る (前に作ったものは消す)。作ったシェルフ名を返す。"""
    from maya import cmds, mel
    top = mel.eval("global string $gShelfTopLevel; $hikToUnrealTmp = $gShelfTopLevel;")
    if not top or not cmds.tabLayout(top, exists=True):
        return None
    shelf = cmds.tabLayout(top, query=True, selectTab=True)
    for button in cmds.shelfLayout(shelf, query=True, childArray=True) or []:
        if (cmds.shelfButton(button, exists=True)
                and cmds.shelfButton(button, query=True, docTag=True) == SHELF_TAG):
            cmds.deleteUI(button)
    cmds.setParent(shelf)
    cmds.shelfButton(label=SHELF_LABEL, imageOverlayLabel=SHELF_LABEL, image="pythonFamily.png",
                     annotation=u"HumanIK のキャラクターを Unreal Engine へ (ウインドウを開く)", docTag=SHELF_TAG,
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
    import hik_to_unreal
    version = getattr(hik_to_unreal, "__version__", "?")
    shelf = None
    if not cmds.about(batch=True):
        shelf = add_shelf_button()
    message = u"HumanIK → Unreal Engine %s を入れました: %s" % (version, dest)
    if shelf:
        message += u"\nシェルフ「%s」に「%s」ボタンを作りました" % (shelf, SHELF_LABEL)
    print(message)
    if not cmds.about(batch=True):
        cmds.inViewMessage(amg=u"HumanIK → Unreal Engine %s を入れました" % version, pos="midCenter", fade=True)
        if show:
            hik_to_unreal.show()
    return dest


if __name__ == "__hik_to_unreal_install__":
    install(os.path.dirname(os.path.abspath(__file__)))
