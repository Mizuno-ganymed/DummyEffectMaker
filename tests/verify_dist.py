# -*- coding: utf-8 -*-
"""配布用の zip を作って、入れて動くかを確かめる (ユーザーのフォルダには書かない。全部一時フォルダ)。

    Maya:    mayapy tests/verify_dist.py maya
    Blender: blender -b --factory-startup --python tests/verify_dist.py -- blender

Maya:    zip を展開 → install.mel を source (入れる先は DFX_INSTALL_DIR で一時フォルダ) →
         入れた所から読み込まれる・ツールが全部ある・エフェクトを作れる・入れ直せる
Blender: zip を展開 → アドオン (dummy_effect_maker_addon) を読み込んで register → タブ・ツールがある・
         エフェクトを作れる → unregister
"""
from __future__ import print_function

import os
import shutil
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import build_dist  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print("[%s] %s %s" % ("PASS" if cond else "FAIL", name, detail))


def finish():
    fails = [n for n, ok in RESULTS if not ok]
    print("\nSUMMARY: %d passed, %d failed" % (len(RESULTS) - len(fails), len(fails)))
    sys.stdout.flush()
    os._exit(1 if fails else 0)


def build_and_extract():
    tmp = tempfile.mkdtemp(prefix="dfx_dist_")
    maya_zip, blender_zip = build_dist.build(os.path.join(tmp, "dist"))
    out = os.path.join(tmp, "extracted")
    for z in (maya_zip, blender_zip):
        zipfile.ZipFile(z).extractall(os.path.join(out, os.path.basename(z)[:-4]))
    return tmp, out, maya_zip, blender_zip


def run_maya():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    tmp, out, maya_zip, _ = build_and_extract()
    ver = build_dist.version()
    src = os.path.join(out, os.path.basename(maya_zip)[:-4], "DummyEffectMaker_maya_%s" % ver)
    check("Maya の zip: install.mel・説明書・README・図付きの使い方・ツール (Blender のコードは入れない)",
          all(os.path.exists(os.path.join(src, n)) for n in ("install.mel", "dfx_install.py", "INSTALL.txt",
                                                              "README.md", "manual.html",
                                                              "dummy_effect_maker/__init__.py"))
          and not os.path.exists(os.path.join(src, "dummy_effect_maker", "blender")))
    dest = os.path.join(tmp, "user_maya_scripts")
    os.environ["DFX_INSTALL_DIR"] = dest
    os.environ["DUMMY_EFFECT_MAKER_SETTINGS"] = os.path.join(tmp, "settings.json")
    import maya.standalone
    maya.standalone.initialize(name="python")
    from maya import cmds, mel
    # リポジトリからは読まない (入れた所から読まれることを確かめる)
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != os.path.normcase(REPO)]
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import dummy_effect_maker
    where = os.path.normcase(os.path.dirname(os.path.abspath(dummy_effect_maker.__file__)))
    check("install.mel で入る (入れた所から読み込まれる)",
          where == os.path.normcase(os.path.join(dest, "dummy_effect_maker"))
          and dummy_effect_maker.__version__ == ver, where)
    from dummy_effect_maker.core import registry, ToolContext, execute, host as host_mod
    errors = []
    tools = registry.discover("dummy_effect_maker.tools", on_error=lambda m, tb: errors.append(m))
    check("ツールが全部読み込める", not errors and len(tools) > 50, str(errors or len(tools)))
    ctx = ToolContext(host_mod.detect(), log=lambda m: None)
    from dummy_effect_maker.tools import homing, focus_lines
    cmds.select("persp")
    root = execute(focus_lines.FocusLinesTool(), ctx)
    beam = execute(homing.HomingTool(), ctx)
    check("入れたツールでエフェクトを作れる (集中線・ビーム)", cmds.objExists(root) and cmds.objExists(beam))
    from dummy_effect_maker import manual
    check("説明書も一緒に入る (ツールの「説明書」ボタンが、入れた所の manual.html を開く)",
          os.path.normcase(manual.path() or "") == os.path.normcase(os.path.join(dest, "dummy_effect_maker",
                                                                                 "manual.html")), str(manual.path()))
    # 入れ直し (新しい版で上書き): 前の版は置き換わり、読み込み直される
    marker = os.path.join(dest, "dummy_effect_maker", "old_file.txt")
    open(marker, "w").close()
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import dummy_effect_maker as again
    check("入れ直すと前の版は置き換わる", not os.path.exists(marker) and again is not dummy_effect_maker)
    check("ユーザーのフォルダには書いていない", dest.startswith(tempfile.gettempdir()))
    shutil.rmtree(tmp, ignore_errors=True)
    finish()


def run_blender():
    import bpy
    tmp, out, _, blender_zip = build_and_extract()
    folder = os.path.join(out, os.path.basename(blender_zip)[:-4])
    check("Blender の zip: アドオンのフォルダ (dummy_effect_maker_addon) に __init__.py とツール",
          os.path.isfile(os.path.join(folder, "dummy_effect_maker_addon", "__init__.py"))
          and os.path.isdir(os.path.join(folder, "dummy_effect_maker_addon", "dummy_effect_maker", "blender")))
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != os.path.normcase(REPO)]
    sys.path.insert(0, folder)
    import dummy_effect_maker_addon as addon
    check("bl_info の版が zip の版", ".".join(str(n) for n in addon.bl_info["version"]) == build_dist.version(),
          str(addon.bl_info["version"]))
    addon.register()
    import dummy_effect_maker
    where = os.path.normcase(os.path.dirname(os.path.abspath(dummy_effect_maker.__file__)))
    check("アドオンの中のツールが読み込まれる",
          where == os.path.normcase(os.path.join(folder, "dummy_effect_maker_addon", "dummy_effect_maker")), where)
    from dummy_effect_maker.blender import ui
    from dummy_effect_maker.blender.tools import homing as bh
    check("サイドバーのタブ・ツールが登録される", len(ui._TOOLS) > 40 and hasattr(bpy.types, "DFX_PT_selected"))
    from dummy_effect_maker import manual
    opened = []
    manual._launch = opened.append   # テストではブラウザを開かない
    res = bpy.ops.dfx.open_manual(anchor="")
    inside = os.path.join(folder, "dummy_effect_maker_addon", "dummy_effect_maker", "manual.html")
    check("説明書もアドオンの中に入る (「説明書」ボタンがそれを開く)",
          res == {"FINISHED"} and os.path.normcase(manual.path() or "") == os.path.normcase(inside)
          and opened == [manual.file_url(inside)], str((manual.path(), opened)))
    tool = [t for t in ui._TOOLS if isinstance(t, bh.HomingTool)][0]
    tool.reset_values()
    cat, name = ui.operator_idname(tool).split(".")
    res = getattr(getattr(bpy.ops, cat), name)()
    check("アドオンでエフェクトを作れる (ビーム)", res == {"FINISHED"} and bpy.data.objects.get("dfx_homing1"))
    addon.unregister()
    check("無効にすると外れる", not hasattr(bpy.types, "DFX_PT_selected")
          and "dummy_effect_maker" not in sys.modules)
    shutil.rmtree(tmp, ignore_errors=True)
    finish()


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if args and args[0] == "blender":
        run_blender()
    else:
        run_maya()
