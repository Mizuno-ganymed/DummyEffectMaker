# -*- coding: utf-8 -*-
"""配布用の zip を作る (社内配布用)。

    python scripts/build_dist.py            → dist/ に 2 つの zip を作る
    python scripts/build_dist.py <出力先>

    DummyEffectMaker_maya_<版>.zip
        DummyEffectMaker_maya_<版>/
            install.mel          ← Maya のビューポートにドラッグ＆ドロップして入れる
            dfx_install.py       ← install.mel が呼ぶインストール本体
            dummy_effect_maker/  ← ツール (Blender 用のコードは除く)
                manual.html      ← 同じ説明書 (ランチャーの「説明書」ボタンが開く)
            INSTALL.txt          ← 入れ方
            manual.html          ← 図付きの使い方 (ブラウザで開く。docs/manual.html)
            README.md            ← 使い方 (全部)
    DummyEffectMaker_blender_<版>.zip  (Blender の「ディスクからインストール」でそのまま入れる)
        dummy_effect_maker_addon/
            __init__.py          ← アドオン (bl_info。scripts/dist/blender_addon_init.py)
            dummy_effect_maker/  ← ツール (全部。manual.html も。サイドバーの「説明書」ボタンが開く)
            INSTALL.txt
            manual.html

版は dummy_effect_maker.__version__。テスト・__pycache__ は入れない。
"""
from __future__ import absolute_import

import io
import os
import re
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_SRC = os.path.join(REPO, "scripts", "dist")
MANUAL = os.path.join(REPO, "docs", "manual.html")
PACKAGE = "dummy_effect_maker"
ADDON = "dummy_effect_maker_addon"
SKIP_DIRS = ("__pycache__",)
SKIP_EXT = (".pyc", ".pyo")


def version():
    text = io.open(os.path.join(REPO, PACKAGE, "__init__.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def package_files(skip_blender):
    """(ディスクの場所, zip の中の dummy_effect_maker/ からの場所)。"""
    root = os.path.join(REPO, PACKAGE)
    out = []
    for folder, dirs, files in os.walk(root):
        rel = os.path.relpath(folder, root).replace("\\", "/")
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                         and not (skip_blender and rel == "." and d == "blender"))
        for name in sorted(files):
            if name.endswith(SKIP_EXT):
                continue
            arc = name if rel == "." else rel + "/" + name
            out.append((os.path.join(folder, name), arc))
    return out


def _text(path, ver):
    """説明書 (版を入れる)。メモ帳で文字化けしないよう BOM 付き UTF-8・改行 CRLF。"""
    text = io.open(path, encoding="utf-8").read().replace("{version}", ver)
    return (u"﻿" + text.replace(u"\r\n", u"\n").replace(u"\n", u"\r\n")).encode("utf-8")


def build_maya(out_dir, ver):
    top = "DummyEffectMaker_maya_%s" % ver
    path = os.path.join(out_dir, top + ".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in package_files(skip_blender=True):
            z.write(src, "%s/%s/%s" % (top, PACKAGE, arc))
        z.write(os.path.join(DIST_SRC, "install.mel"), top + "/install.mel")
        z.write(os.path.join(DIST_SRC, "dfx_install.py"), top + "/dfx_install.py")
        z.writestr(top + "/INSTALL.txt", _text(os.path.join(DIST_SRC, "INSTALL_maya.txt"), ver))
        z.write(os.path.join(REPO, "README.md"), top + "/README.md")
        z.write(MANUAL, top + "/manual.html")
        z.write(MANUAL, "%s/%s/manual.html" % (top, PACKAGE))   # ツールの「説明書」ボタンが開く分
    return path


def build_blender(out_dir, ver):
    path = os.path.join(out_dir, "DummyEffectMaker_blender_%s.zip" % ver)
    init = io.open(os.path.join(DIST_SRC, "blender_addon_init.py"), encoding="utf-8").read()
    numbers = tuple(int(n) for n in re.findall(r"\d+", ver)[:3])
    init = init.replace('"version": (0, 0, 0),', '"version": %r,' % (numbers,))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(ADDON + "/__init__.py", init.encode("utf-8"))
        for src, arc in package_files(skip_blender=False):
            z.write(src, "%s/%s/%s" % (ADDON, PACKAGE, arc))
        z.writestr(ADDON + "/INSTALL.txt", _text(os.path.join(DIST_SRC, "INSTALL_blender.txt"), ver))
        z.write(MANUAL, ADDON + "/manual.html")
        z.write(MANUAL, "%s/%s/manual.html" % (ADDON, PACKAGE))
    return path


def build(out_dir=None):
    out_dir = out_dir or os.path.join(REPO, "dist")
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    ver = version()
    return build_maya(out_dir, ver), build_blender(out_dir, ver)


if __name__ == "__main__":
    for p in build(sys.argv[1] if len(sys.argv) > 1 else None):
        print(p)
