# -*- coding: utf-8 -*-
"""配布用の zip を作る (社内配布用)。

    python scripts/build_dist.py            → dist/ に 4 つの zip を作る (2 つのツール × Maya 用・Blender 用)
    python scripts/build_dist.py <出力先>

Dummy Effect Maker:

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

構図ガイド (独立したツール。Dummy Effect Maker とは別に入れる・別の版):

    CompositionGuide_maya_<版>.zip
        CompositionGuide_maya_<版>/
            install.mel                   ← Maya のビューポートにドラッグ＆ドロップして入れる
            composition_guide_install.py  ← install.mel が呼ぶインストール本体
            composition_guide/            ← ツール (Blender 用のコードは除く)
            INSTALL.txt                   ← 入れ方と使い方
    CompositionGuide_blender_<版>.zip  (Blender の「ディスクからインストール」でそのまま入れる)
        composition_guide_addon/
            __init__.py                   ← アドオン (bl_info。scripts/dist/composition_guide/blender_addon_init.py)
            composition_guide/            ← ツール (Maya 用のコードは除く)
            INSTALL.txt

版は dummy_effect_maker.__version__ と composition_guide.__version__。テスト・__pycache__ は入れない。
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


# 構図ガイド (独立したツール)
CG_PACKAGE = "composition_guide"
CG_ADDON = "composition_guide_addon"
CG_DIST_SRC = os.path.join(DIST_SRC, "composition_guide")
CG_MAYA_ONLY = ("ui", "maya_guide.py", "maya_background.py", "movie.py")   # Blender 用の zip には入れない (一番上のフォルダ・ファイル)
CG_BLENDER_ONLY = ("blender",)           # Maya 用の zip には入れない


def version(package=PACKAGE):
    text = io.open(os.path.join(REPO, package, "__init__.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def package_files(skip_blender, package=PACKAGE, skip_top=()):
    """(ディスクの場所, zip の中のパッケージのフォルダからの場所)。skip_top: 一番上で入れないフォルダ・ファイル。"""
    root = os.path.join(REPO, package)
    skip_top = tuple(skip_top) + (("blender",) if skip_blender else ())
    out = []
    for folder, dirs, files in os.walk(root):
        rel = os.path.relpath(folder, root).replace("\\", "/")
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (rel == "." and d in skip_top))
        for name in sorted(files):
            if name.endswith(SKIP_EXT) or (rel == "." and name in skip_top):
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


def _addon_init(path, ver):
    """アドオンの __init__.py (bl_info の版を入れる)。"""
    init = io.open(path, encoding="utf-8").read()
    numbers = tuple(int(n) for n in re.findall(r"\d+", ver)[:3])
    placeholder = '"version": (0, 0, 0),'
    assert placeholder in init, path
    return init.replace(placeholder, '"version": %r,' % (numbers,)).encode("utf-8")


def build_composition_guide_maya(out_dir, ver):
    top = "CompositionGuide_maya_%s" % ver
    path = os.path.join(out_dir, top + ".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in package_files(False, CG_PACKAGE, skip_top=CG_BLENDER_ONLY):
            z.write(src, "%s/%s/%s" % (top, CG_PACKAGE, arc))
        z.write(os.path.join(CG_DIST_SRC, "install.mel"), top + "/install.mel")
        z.write(os.path.join(CG_DIST_SRC, "composition_guide_install.py"), top + "/composition_guide_install.py")
        z.writestr(top + "/INSTALL.txt", _text(os.path.join(CG_DIST_SRC, "INSTALL_maya.txt"), ver))
    return path


def build_composition_guide_blender(out_dir, ver):
    path = os.path.join(out_dir, "CompositionGuide_blender_%s.zip" % ver)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(CG_ADDON + "/__init__.py", _addon_init(os.path.join(CG_DIST_SRC, "blender_addon_init.py"), ver))
        for src, arc in package_files(False, CG_PACKAGE, skip_top=CG_MAYA_ONLY):
            z.write(src, "%s/%s/%s" % (CG_ADDON, CG_PACKAGE, arc))
        z.writestr(CG_ADDON + "/INSTALL.txt", _text(os.path.join(CG_DIST_SRC, "INSTALL_blender.txt"), ver))
    return path


def _out_dir(out_dir):
    out_dir = out_dir or os.path.join(REPO, "dist")
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    return out_dir


def build(out_dir=None):
    """Dummy Effect Maker の zip (Maya 用, Blender 用)。"""
    out_dir = _out_dir(out_dir)
    ver = version()
    return build_maya(out_dir, ver), build_blender(out_dir, ver)


def build_composition_guide(out_dir=None):
    """構図ガイドの zip (Maya 用, Blender 用)。"""
    out_dir = _out_dir(out_dir)
    ver = version(CG_PACKAGE)
    return build_composition_guide_maya(out_dir, ver), build_composition_guide_blender(out_dir, ver)


def build_all(out_dir=None):
    return build(out_dir) + build_composition_guide(out_dir)


if __name__ == "__main__":
    for p in build_all(sys.argv[1] if len(sys.argv) > 1 else None):
        print(p)
