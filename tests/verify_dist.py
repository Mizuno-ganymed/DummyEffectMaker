# -*- coding: utf-8 -*-
"""配布用の zip を作って、入れて動くかを確かめる (ユーザーのフォルダには書かない。全部一時フォルダ)。

    Maya:    mayapy tests/verify_dist.py maya
    Blender: blender -b --factory-startup --python tests/verify_dist.py -- blender

Maya:    zip を展開 → install.mel を source (入れる先は DFX_INSTALL_DIR で一時フォルダ) →
         入れた所から読み込まれる・ツールが全部ある・エフェクトを作れる・入れ直せる
Blender: zip を展開 → アドオン (dummy_effect_maker_addon) を読み込んで register → タブ・ツールがある・
         エフェクトを作れる → unregister
構図ガイド (独立したツール。別の zip) も同じように確かめる (入れる先は COMPOSITION_GUIDE_INSTALL_DIR)。
HumanIK → Unreal Engine の zip (Maya 用だけ) も同じ (入れる先は HIK_TO_UNREAL_INSTALL_DIR)。
どのツールも、片方だけ入れても動く (たがいに読み込まない)。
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
    if "maya.standalone" in sys.modules:
        # Maya をきちんと終わらせる (そのまま抜けると Maya が落ちて、一時フォルダに回復用のシーンを残す)
        import maya.standalone
        maya.standalone.uninitialize()
    os._exit(1 if fails else 0)


CG_ZIPS = []   # 構図ガイドの zip (Maya 用, Blender 用)


def build_and_extract():
    tmp = tempfile.mkdtemp(prefix="dfx_dist_")
    maya_zip, blender_zip = build_dist.build(os.path.join(tmp, "dist"))
    CG_ZIPS[:] = build_dist.build_composition_guide(os.path.join(tmp, "dist"))
    out = os.path.join(tmp, "extracted")
    for z in (maya_zip, blender_zip) + tuple(CG_ZIPS):
        zipfile.ZipFile(z).extractall(os.path.join(out, os.path.basename(z)[:-4]))
    return tmp, out, maya_zip, blender_zip


def loaded(package):
    return sorted(m for m in sys.modules if m.split(".")[0] == package)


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
    check("Dummy Effect Maker だけ入れた時、構図ガイドは読み込まれない (カメラ タブにも無い)",
          not loaded("composition_guide") and not [t for t in tools if u"構図" in t.label])
    run_maya_composition_guide(tmp, out)
    run_maya_hik_to_unreal(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    finish()


def write_png(path, width=64, height=36, rgb=(200, 60, 40)):
    """テスト用の小さな絵 (PNG) を書く (Maya・Blender・Qt を使わない)。"""
    import struct
    import zlib

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)
    row = b"\x00" + bytes(bytearray(rgb)) * width
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))
    return path


def run_maya_composition_guide(tmp, out):
    """構図ガイドの zip (Maya 用): install.mel で別の場所に入れて、カメラに付けられる。"""
    from maya import cmds, mel
    ver = build_dist.version(build_dist.CG_PACKAGE)
    src = os.path.join(out, os.path.basename(CG_ZIPS[0])[:-4], "CompositionGuide_maya_%s" % ver)
    check("構図ガイドの zip (Maya): install.mel・説明書・ツール (Blender のコード・Dummy Effect Maker は入れない)",
          all(os.path.exists(os.path.join(src, n)) for n in ("install.mel", "composition_guide_install.py",
                                                              "INSTALL.txt", "composition_guide/__init__.py",
                                                              "composition_guide/ui/window.py"))
          and not os.path.exists(os.path.join(src, "composition_guide", "blender"))
          and not os.path.exists(os.path.join(src, "dummy_effect_maker")))
    dest = os.path.join(tmp, "user_maya_scripts_cg")   # Dummy Effect Maker とは別の場所 (これだけで動くことを見る)
    os.environ["COMPOSITION_GUIDE_INSTALL_DIR"] = dest
    for name in loaded("dummy_effect_maker"):
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if "user_maya_scripts" not in p or p == dest]
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import composition_guide
    where = os.path.normcase(os.path.dirname(os.path.abspath(composition_guide.__file__)))
    check("構図ガイド: install.mel で入る (入れた所から読み込まれる)",
          where == os.path.normcase(os.path.join(dest, "composition_guide")) and composition_guide.__version__ == ver,
          where)
    from composition_guide import maya_guide
    cmds.file(new=True, force=True)
    cam = cmds.camera(name="distCam")[0]
    cmds.select(cam)
    root, created = maya_guide.attach()
    check("構図ガイド: 入れたツールで、カメラに付けられる",
          created and cmds.objExists(root) and maya_guide.camera_of(root) == cmds.ls(cam, long=True)[0])
    picture = write_png(os.path.join(tmp, "background.png")).replace("\\", "/")
    background = maya_guide.background
    bg, made = background.attach_file(picture, cam, dict(opacity=50))
    check("構図ガイド: 入れたツールで、カメラの背景に絵を貼れる (動画を連番にする部分も入っている)",
          made and background.background_of(cam) == bg and background.info(bg)["file"] == picture
          and abs(background.info(bg)["aspect"] - 64 / 36.0) < 1e-6 and background.read(bg)["opacity"] == 50.0
          and os.path.isfile(os.path.join(dest, "composition_guide", "movie.py")), str(background.info(bg)))
    check("構図ガイド: Dummy Effect Maker を読み込まずに動く", not loaded("dummy_effect_maker"),
          str(loaded("dummy_effect_maker")[:3]))
    marker = os.path.join(dest, "composition_guide", "old_file.txt")
    open(marker, "w").close()
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import composition_guide as again
    check("構図ガイド: 入れ直すと前の版は置き換わる", not os.path.exists(marker) and again is not composition_guide)


def run_maya_hik_to_unreal(tmp):
    """HumanIK → Unreal Engine の zip: install.mel で別の場所に入れて、キャラクターを書き出せる。"""
    from maya import cmds, mel
    ver = build_dist.version(build_dist.HIK_PACKAGE)
    archive = build_dist.build_hik_to_unreal(os.path.join(tmp, "dist"))
    zipfile.ZipFile(archive).extractall(os.path.join(tmp, "extracted_hik"))
    src = os.path.join(tmp, "extracted_hik", "HikToUnreal_maya_%s" % ver)
    check("HumanIK → Unreal の zip: install.mel・説明書・ツール",
          all(os.path.isfile(os.path.join(src, n)) for n in (
              "install.mel", "hik_to_unreal_install.py", "INSTALL.txt", "README.md", "manual.html", "hik_to_unreal/__init__.py",
              "hik_to_unreal/manual.html",
              "hik_to_unreal/maya_export.py", "hik_to_unreal/import_hik_to_unreal.py", "hik_to_unreal/_dfx/tools/export_models.py",
              "hik_to_unreal/_dfx/unreal/import_shot.py")))
    dest = os.path.join(tmp, "user_maya_scripts_hik")
    os.environ["HIK_TO_UNREAL_INSTALL_DIR"] = dest
    for name in loaded("composition_guide"):
        del sys.modules[name]
    sys.path[:] = [p for p in sys.path if "user_maya_scripts" not in p or p == dest]
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import hik_to_unreal
    from hik_to_unreal import maya_export
    where = os.path.normcase(os.path.dirname(os.path.abspath(maya_export.__file__)))
    check("HumanIK → Unreal: install.mel で入る (入れた所から読み込まれる)",
          where == os.path.normcase(os.path.join(dest, "hik_to_unreal")) and hik_to_unreal.__version__ == ver, where)
    cmds.file(new=True, force=True)
    opened, launch = [], maya_export._launch
    maya_export._launch = opened.append      # ブラウザは開かない
    url = maya_export.open_manual()
    maya_export._launch = launch
    check("HumanIK → Unreal: 「説明書」ボタンが、入れた場所の説明書を開く",
          opened == [url] and url.startswith("file:///") and url.endswith("/user_maya_scripts_hik/hik_to_unreal/manual.html"), str(url))

    cmds.loadPlugin("mayaHIK", quiet=True)
    character = cmds.createNode("HIKCharacterNode", name="distChar")
    parent = None
    for hik, name, pos in (("Hips", "hips", (0, 100, 0)), ("Spine", "spine", (0, 20, 0)), ("Head", "head", (0, 40, 0))):
        options = {"parent": parent} if parent else {}
        parent = cmds.createNode("joint", name=name, **options)
        cmds.setAttr(parent + ".translate", *pos)
        cmds.addAttr(parent, longName="Character", attributeType="message")
        cmds.connectAttr(parent + ".Character", "%s.%s" % (character, hik))
    folder = os.path.join(tmp, "hik_shot")
    for name in ("wall", "crate"):
        cmds.polyCube(name=name)
    cmds.setKeyframe("crate", attribute="translateX", time=1, value=0)
    cmds.setKeyframe("crate", attribute="translateX", time=3, value=50)
    for content in ("mesh", "anim"):
        maya_export.export_characters(folder, start=1, end=3, content=content, backgrounds=maya_export.find_backgrounds(),
                                      bind_pose=True)
    check("HumanIK → Unreal: BG も書き出せる (動く物も FBX)", all(
        os.path.isfile(os.path.join(folder, "bg", name)) for name in ("wall.fbx", "crate.fbx"))
          and not os.path.isdir(os.path.join(folder, "cache")))
    maya_export.export_characters(folder, start=1, end=3, backgrounds=["crate"], moving_format="alembic")
    check("HumanIK → Unreal: 動く BG を Alembic でも書き出せる",
          os.path.isfile(os.path.join(folder, "cache", "scene_models", "crate.abc"))
          and os.path.isfile(os.path.join(folder, "cache", "import_DFX_to_unreal.py")))
    check("HumanIK → Unreal: 入れたツールで書き出せて、Unreal 用のスクリプトも付く",
          set(os.listdir(folder)) >= set(("distChar.fbx", "distChar_ref.fbx", "distChar_bindpose.fbx", "hik_characters.json",
                                          "import_hik_to_unreal.py")), str(sorted(os.listdir(folder))))
    check("HumanIK → Unreal: ほかのツールを読み込まずに動く",
          not loaded("dummy_effect_maker") and not loaded("composition_guide"))
    marker = os.path.join(dest, "hik_to_unreal", "old_file.txt")
    open(marker, "w").close()
    mel.eval('source "%s/install.mel";' % src.replace("\\", "/"))
    import hik_to_unreal as again
    check("HumanIK → Unreal: 入れ直すと前の版は置き換わる", not os.path.exists(marker) and again is not hik_to_unreal)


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
    check("Dummy Effect Maker だけ入れた時、構図ガイドは読み込まれない (タブにも無い)",
          not loaded("composition_guide") and not [t for t in ui._TOOLS if u"構図" in t.label]
          and not hasattr(bpy.types, "COMPGUIDE_PT_main"))
    addon.unregister()
    check("無効にすると外れる", not hasattr(bpy.types, "DFX_PT_selected")
          and "dummy_effect_maker" not in sys.modules)
    run_blender_composition_guide(out)
    shutil.rmtree(tmp, ignore_errors=True)
    finish()


def run_blender_composition_guide(out):
    """構図ガイドの zip (Blender 用): アドオンとして読み込んで、カメラに付けられる。"""
    import bpy
    ver = build_dist.version(build_dist.CG_PACKAGE)
    folder = os.path.join(out, os.path.basename(CG_ZIPS[1])[:-4])
    inside = os.path.join(folder, "composition_guide_addon", "composition_guide")
    check("構図ガイドの zip (Blender): アドオンのフォルダ (composition_guide_addon) に __init__.py とツール "
          "(Maya 用のコード・Dummy Effect Maker は入れない)",
          os.path.isfile(os.path.join(folder, "composition_guide_addon", "__init__.py"))
          and os.path.isfile(os.path.join(folder, "composition_guide_addon", "INSTALL.txt"))
          and os.path.isdir(os.path.join(inside, "blender"))
          and not os.path.exists(os.path.join(inside, "ui")) and not os.path.exists(os.path.join(inside, "maya_guide.py"))
          and not os.path.exists(os.path.join(folder, "composition_guide_addon", "dummy_effect_maker")))
    sys.path[:] = [p for p in sys.path if "DummyEffectMaker_blender" not in p and "dummy_effect_maker_addon" not in p]
    sys.path.insert(0, folder)
    import composition_guide_addon as addon
    check("構図ガイド: bl_info の版が zip の版", ".".join(str(n) for n in addon.bl_info["version"]) == ver,
          str(addon.bl_info["version"]))
    addon.register()
    import composition_guide
    where = os.path.normcase(os.path.dirname(os.path.abspath(composition_guide.__file__)))
    check("構図ガイド: アドオンの中のツールが読み込まれる (サイドバーに「構図ガイド」タブ)",
          where == os.path.normcase(inside) and hasattr(bpy.types, "COMPGUIDE_PT_main"), where)
    cam = bpy.data.objects.new("distCam", bpy.data.cameras.new("distCam"))
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    res = bpy.ops.compguide.attach()
    guide = bpy.data.objects.get("compGuide")
    check("構図ガイド: アドオンで、カメラに付けられる",
          res == {"FINISHED"} and guide is not None and guide.composition_guide.camera == cam
          and len(guide.data.polygons) == 4)
    picture = write_png(os.path.join(out, "background.png"))
    res = bpy.ops.compguide.background_set(filepath=picture)
    import composition_guide.blender as cgb
    entry = cgb.background_entry(cam)
    check("構図ガイド: アドオンで、カメラの背景に絵を貼れる (Maya 用のコードは入っていない)",
          res == {"FINISHED"} and entry is not None and tuple(entry.image.size) == (64, 36)
          and hasattr(bpy.types, "COMPGUIDE_PT_background")
          and not os.path.exists(os.path.join(inside, "movie.py"))
          and not os.path.exists(os.path.join(inside, "maya_background.py")))
    check("構図ガイド: Dummy Effect Maker を読み込まずに動く", not loaded("dummy_effect_maker"),
          str(loaded("dummy_effect_maker")[:3]))
    addon.unregister()
    check("構図ガイド: 無効にすると外れる", not hasattr(bpy.types, "COMPGUIDE_PT_main")
          and not loaded("composition_guide"))


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if args and args[0] == "blender":
        run_blender()
    else:
        run_maya()
