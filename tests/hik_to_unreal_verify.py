# -*- coding: utf-8 -*-
"""HumanIK → Unreal Engine (hik_to_unreal/) を、本物の Maya と Unreal Engine で確かめる。

    python tests/hik_to_unreal_verify.py

1. mayapy で、Maya 付属の HumanIK のサンプルから 4 体のシーンを作って書き出す (一時フォルダ)
2. Unreal Engine を画面なしで起動して、書き出し先の import_hik_to_unreal.py で読み込む
3. シーケンスを再生 (シミュレート) して、全部のボーンのワールド位置を Maya の値と比べる (fk / layered / none のそれぞれ)。
   コントロールにキーを打って、その骨だけ変わることも確かめる
4. 「骨の動きだけ」で書き出して、完成モデルに割り当てる。同じ骨格 → 位置が Maya と同じ。体型の違う同じ名前の骨格・
   Unreal 付属の Manny → 手足の向きと立ち位置が Maya と同じ。モデルなし → 仮のメッシュ
5. BG (動かない物・動く物。動く物は FBX と Alembic の両方) と Dummy Effect Maker のエフェクトも、位置・大きさ・色の動きを Maya と比べる
   (画面なしのエディタではワールドがティックせず、Control Rig のポーズが反映されない → 再生して測る)

場所は環境変数 DFX_MAYAPY / DFX_UNREAL で変えられる。DFX_VERIFY_KEEP=1 で作業フォルダを残す。
"""
from __future__ import print_function

import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MODE = os.environ.get("HIK_VERIFY_MODE", "")
MAYAPY = os.environ.get("DFX_MAYAPY", "C:/Program Files/Autodesk/Maya2027/bin/mayapy.exe")
UNREAL = os.environ.get("DFX_UNREAL", "C:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor-Cmd.exe")
RIGS = os.path.join(os.path.dirname(os.path.dirname(MAYAPY)), "Examples/Animation/Rigs").replace("\\", "/")
START, END = 1001, 1025
FRAMES = (1001, 1008, 1017, 1024, 1025)
PLUGINS = ("PythonScriptPlugin", "SequencerScripting", "EditorScriptingUtilities", "ControlRig", "Interchange",
           "InterchangeEditor", "IKRig", "GeometryCache", "AlembicImporter", "GeometryScripting")
MANNEQUINS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(UNREAL)))),
                          "Templates/TemplateResources/High/Characters/Content/Mannequins")
MANNY = "/Game/Characters/Mannequins/Meshes/SKM_Manny_Simple"


def save(path, data):
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(u"%s" % json.dumps(data, ensure_ascii=False))


# ================================================================ Maya の中
def maya_part(work):
    import maya.standalone
    maya.standalone.initialize(name="python")
    from maya import cmds, mel
    import maya.api.OpenMaya as om
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), u"%s" % (detail,)))

    try:
        sys.path.insert(0, REPO)       # テストのエフェクトを作るため。maya_export は dummy_effect_maker を使わない
        sys.path.insert(0, os.path.join(REPO, "hik_to_unreal"))
        import maya_export as ex
        for plugin in ("mayaHIK", "fbxmaya"):
            cmds.loadPlugin(plugin, quiet=True)
        mel.eval("source hikGlobalUtils.mel")
        cmds.file(new=True, force=True)
        cmds.currentUnit(time="film")
        # 同じリグを 2 回リファレンス (名前空間ちがい) + 別のリグ
        for namespace, rig in (("a", "eric"), ("b", "eric"), ("c", "janna")):
            cmds.file("%s/rp_%s_rigged_HIK_arnold.ma" % (RIGS, rig), reference=True, namespace=namespace,
                      ignoreVersion=True, prompt=False)
        cmds.playbackOptions(minTime=START, maxTime=END, animationStartTime=START, animationEndTime=END)
        # リグのエフェクタを動かす (スケルトンにはキーが無く、HumanIK のソルバーだけで動く)
        for index, (namespace, rig) in enumerate((("a", "eric"), ("b", "eric"), ("c", "janna"))):
            prefix = "%s:rp_%s_rigged_Ctrl_" % (namespace, rig)
            for effector, offset in (("HipsEffector", (200.0 * index, -15, 80)), ("LeftWristEffector", (0, 60, 30)),
                                     ("RightAnkleEffector", (0, 25, 40))):
                node = prefix + effector
                base = cmds.getAttr(node + ".translate")[0]
                for axis, value, add in zip("XYZ", base, offset):
                    place = 200.0 * index if axis == "X" else 0.0
                    cmds.setKeyframe(node, attribute="translate" + axis, time=START, value=value + place)
                    cmds.setKeyframe(node, attribute="translate" + axis, time=END,
                                     value=value + place + (add if axis != "X" else 50.0))
            cmds.setKeyframe(prefix + "HipsEffector", attribute="rotateY", time=START,
                             value=cmds.getAttr(prefix + "HipsEffector.rotateY"))
            cmds.setKeyframe(prefix + "HipsEffector", attribute="rotateY", time=END,
                             value=cmds.getAttr(prefix + "HipsEffector.rotateY") + 40)
        # メッシュの無い骨格だけのキャラクター (動いているグループの下)
        cmds.select(clear=True)
        group = cmds.group(empty=True, name="moverGrp")
        cmds.setKeyframe(group, attribute="translateZ", time=START, value=-300)
        cmds.setKeyframe(group, attribute="translateZ", time=END, value=-150)
        cmds.setAttr(group + ".rotateY", 30)
        hik_names = {}
        for name, hik, parent, pos in (("d_root", "Reference", group, (0, 0, 0)), ("d_hips", "Hips", "d_root", (0, 100, 0)),
                                       ("d_spine", "Spine", "d_hips", (0, 15, 0)), ("d_head", "Head", "d_spine", (0, 50, 0)),
                                       ("d_larm", "LeftArm", "d_spine", (18, 35, 0)), ("d_lfore", "LeftForeArm", "d_larm", (28, 0, 0)),
                                       ("d_lhand", "LeftHand", "d_lfore", (26, 0, 0)),
                                       ("d_rarm", "RightArm", "d_spine", (-18, 35, 0)), ("d_rfore", "RightForeArm", "d_rarm", (-28, 0, 0)),
                                       ("d_rhand", "RightHand", "d_rfore", (-26, 0, 0)),
                                       ("d_lup", "LeftUpLeg", "d_hips", (10, 0, 0)), ("d_lleg", "LeftLeg", "d_lup", (0, -45, 0)),
                                       ("d_lfoot", "LeftFoot", "d_lleg", (0, -45, 0)),
                                       ("d_rup", "RightUpLeg", "d_hips", (-10, 0, 0)), ("d_rleg", "RightLeg", "d_rup", (0, -45, 0)),
                                       ("d_rfoot", "RightFoot", "d_rleg", (0, -45, 0))):
            joint = cmds.createNode("joint", name=name, parent=parent)
            cmds.setAttr(joint + ".translate", *pos)
            hik_names[hik] = joint
        dummy = cmds.createNode("HIKCharacterNode", name="dummyChar")
        for hik, joint in hik_names.items():
            if not cmds.attributeQuery("Character", node=joint, exists=True):
                cmds.addAttr(joint, longName="Character", attributeType="message")
            cmds.connectAttr(joint + ".Character", "%s.%s" % (dummy, hik))
        cmds.setKeyframe("d_larm", attribute="rotateZ", time=START, value=0)
        cmds.setKeyframe("d_larm", attribute="rotateZ", time=END, value=70)

        # カメラ 2 台: 位置・向き・焦点距離が動く物と、動くグループの下の物 (フィルムの比率が画面とちがう)
        cmds.setAttr("defaultResolution.deviceAspectRatio", 1.7777)
        cam = cmds.rename(cmds.camera(focalLength=35)[0], "shotCam")
        for attribute, a, b in (("tx", 100, 320), ("ty", 150, 210), ("tz", 700, 520), ("rx", -5, -20), ("ry", -170, -200),
                                ("rz", 0, 12)):
            cmds.setKeyframe(cam, attribute=attribute, time=START, value=a)
            cmds.setKeyframe(cam, attribute=attribute, time=END, value=b)
        lens = cmds.listRelatives(cam, shapes=True)[0]
        cmds.setKeyframe(lens, attribute="focalLength", time=START, value=35)
        cmds.setKeyframe(lens, attribute="focalLength", time=END, value=85)
        side = cmds.rename(cmds.camera(horizontalFilmAperture=0.98, verticalFilmAperture=0.735, filmFit="vertical",
                                       nearClipPlane=1.0)[0], "sideCam")
        side = cmds.ls(cmds.parent(side, group, relative=True)[0])[0]
        cmds.setAttr(side + ".translate", 0, 120, 400)
        check(u"Maya: 書き出せるカメラは、作った物が先で persp が最後 (平行投影は無し)",
              ex.find_cameras() == ["shotCam", "sideCam", "persp"] and ex.default_cameras() == ["shotCam", "sideCam"],
              ex.find_cameras())

        def camera_truth(node, frames):
            rows = {}
            for frame in frames:
                cmds.currentTime(frame)
                path = om.MSelectionList().add(node).getDagPath(0)
                lens_ = om.MFnCamera(path.extendToShape())
                path = om.MSelectionList().add(node).getDagPath(0)
                eye = lens_.eyePoint(om.MSpace.kObject)
                matrix = path.inclusiveMatrix()
                rows[str(frame)] = [list(om.MPoint(eye) * matrix)[:3], list(om.MVector(0, 0, -1) * matrix),
                                    list(om.MVector(0, 1, 0) * matrix),
                                    [math.degrees(v) for v in lens_.getPortFieldOfView(1777, 1000)]]
            return rows

        fits = []
        for fit in range(4):      # 画角の計算を、Maya 自身の値と比べる
            for aperture in ((1.417, 0.945), (2.0, 0.8)):
                cmds.setAttr(lens + ".filmFit", fit)
                cmds.setAttr(lens + ".horizontalFilmAperture", aperture[0])
                cmds.setAttr(lens + ".verticalFilmAperture", aperture[1])
                width, height = ex._sensor(lens)
                focal = cmds.getAttr(lens + ".focalLength")
                real = camera_truth("shotCam", [cmds.currentTime(query=True)])
                fits.append([fit, aperture] + [abs(math.degrees(2 * math.atan(s / 2 / focal)) - v)
                                               for s, v in zip((width, height), list(real.values())[0][3])])
        check(u"Maya: 画角が Maya の値と同じ (フィット 4 種類 × フィルムの比率 2 つ)",
              all(max(row[2:]) < 0.02 for row in fits), fits)
        cmds.setAttr(lens + ".filmFit", 0)
        cmds.setAttr(lens + ".horizontalFilmAperture", 1.417)
        cmds.setAttr(lens + ".verticalFilmAperture", 0.945)

        # BG: 動かないグループ (回した壁・絵の付いた床・曲げたスキンのパイプ)。中にエフェクト (霧) も入っている
        def material(name, kind, attribute, color, meshes):
            shader = cmds.shadingNode(kind, asShader=True, name=name)
            cmds.setAttr("%s.%s" % (shader, attribute), *color, type="double3")
            sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
            cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader")
            cmds.sets(meshes, edit=True, forceElement=sg)
            return shader

        wall = cmds.polyCube(name="wall", width=500, height=300, depth=20, ch=False)[0]
        ground = cmds.polyPlane(name="ground", width=2000, height=1500, sx=4, sy=4, ch=False)[0]
        pipe = cmds.polyCylinder(name="pipe", radius=10, height=200, sy=10, ch=False)[0]
        secret = cmds.polyCube(name="secret", width=9000, ch=False)[0]
        cmds.setAttr(secret + ".visibility", False)
        stage = cmds.group(wall, ground, pipe, secret, name="stage")
        cmds.setAttr(stage + ".translate", 50, 0, -400)
        cmds.setAttr(stage + ".rotateY", 25)
        cmds.setAttr(wall + ".translate", 100, 150, -300)
        cmds.setAttr(wall + ".scaleX", 1.5)
        cmds.select(clear=True)
        bones = [cmds.joint(name="pipeA", position=(0, -100, 0)), cmds.joint(name="pipeB", position=(0, 0, 0))]
        cmds.parent(bones[0], stage, relative=True)
        cmds.skinCluster(bones, pipe, toSelectedBones=True)
        cmds.setAttr("pipeB.rotateZ", 60)
        material("wallMat", "standardSurface", "baseColor", (0.7, 0.2, 0.1), [wall, pipe])
        picture = os.path.join(work, "ground_dif.png")
        from dummy_effect_maker.tools import export_models as dfx_models, weather, weather_layers, nuke
        dfx_models.write_png(picture, 4, 4, [bytes(bytearray((90, 140, 60, 255)) * 4)] * 4)
        tex = cmds.shadingNode("file", asTexture=True, name="groundTex")
        cmds.setAttr(tex + ".fileTextureName", picture, type="string")
        cmds.connectAttr(tex + ".outColor", material("groundMat", "lambert", "color", (1, 1, 1), [ground]) + ".color")
        # 動く小物: 単独の物と、キャラクターと同じ (動く) グループの中の物
        crate = cmds.polyCube(name="crate", width=80, height=60, depth=40, ch=False)[0]
        for attribute, a, b in (("translateX", -300, -100), ("rotateY", 0, 110), ("scaleY", 1, 2)):
            cmds.setKeyframe(crate, attribute=attribute, time=START, value=a)
            cmds.setKeyframe(crate, attribute=attribute, time=END, value=b)
        material("crateMat", "lambert", "color", (0.1, 0.3, 0.8), [crate])
        cart = cmds.parent(cmds.polyCylinder(name="cart", radius=30, height=20, ch=False)[0], group, relative=True)[0]
        # 部品のある小物: 動くグループ (ピボットがずれている) の中で、車輪は回り、鏡に写した箱と、大きさの変わる箱 (子つき)
        car = cmds.group(empty=True, name="car")
        cmds.setAttr(car + ".rotatePivot", 30, 0, 10)
        cmds.setAttr(car + ".scale", 1.5, 1.5, 1.5)
        for attribute, a, b in (("translateX", 300, 600), ("translateZ", -200, 100), ("rotateY", 0, 250)):
            cmds.setKeyframe(car, attribute=attribute, time=START, value=a)
            cmds.setKeyframe(car, attribute=attribute, time=END, value=b)
        body = cmds.parent(cmds.polyCube(name="body", width=100, height=30, depth=50, ch=False)[0], car, relative=True)[0]
        wheels = cmds.group(empty=True, name="wheels", parent=car)
        for index, name in enumerate(("front", "back")):
            holder = cmds.group(empty=True, name=name, parent=wheels)
            cmds.setAttr(holder + ".translate", 40 - 80 * index, -15, 30)
            wheel = cmds.parent(cmds.polyCube(name="wheelMesh", width=20, height=20, depth=5, ch=False)[0], holder, relative=True)[0]
            wheel = "|car|wheels|%s|%s" % (name, wheel.split("|")[-1])
            cmds.setKeyframe(wheel, attribute="rotateZ", time=START, value=0)
            cmds.setKeyframe(wheel, attribute="rotateZ", time=END, value=-900)
        mirror = cmds.parent(cmds.polyCube(name="mirrored", width=20, height=10, depth=10, ch=False)[0], car, relative=True)[0]
        cmds.setAttr(mirror + ".translate", -20, 20, 0)
        cmds.setAttr(mirror + ".scaleX", -2)
        cmds.polyNormalPerVertex(mirror, freezeNormal=True)
        grow = cmds.parent(cmds.polyCube(name="grow", width=10, height=10, depth=10, ch=False)[0], car, relative=True)[0]
        cmds.setAttr(grow + ".translate", 0, 30, 0)
        cmds.setKeyframe(grow, attribute="scaleY", time=START, value=0)      # 大きさ 0 から出てくる
        cmds.setKeyframe(grow, attribute="scaleY", time=END, value=4)
        rider = cmds.parent(cmds.polyCube(name="rider", width=6, height=2, depth=6, ch=False)[0], grow, relative=True)[0]
        cmds.setAttr(rider + ".translateY", 6)
        red = material("carRed", "lambert", "color", (0.8, 0.05, 0.05), [body])
        cmds.sets(["|car|body.f[0:2]"], edit=True, forceElement="crateMatSG")      # 面ごとに違うマテリアル
        # スキニングした物 (骨が曲がる)・波打つ物・途中で消える物
        rope = cmds.polyCylinder(name="rope", radius=6, height=200, sy=12, ch=False)[0]
        ropes = cmds.group(rope, name="ropes")
        cmds.setAttr(ropes + ".translate", -400, 100, 200)
        cmds.select(clear=True)
        links = [cmds.joint(name="link%d" % i, position=(-400, 100 * i, 200)) for i in range(3)]
        cmds.skinCluster(links, rope, toSelectedBones=True, maximumInfluences=3)
        for link, value in zip(links, (10, 35, 50)):
            cmds.setKeyframe(link, attribute="rotateZ", time=START, value=0)
            cmds.setKeyframe(link, attribute="rotateZ", time=END, value=value)
        flag = cmds.polyPlane(name="flag", width=100, height=100, sx=8, sy=8, ch=False)[0]
        cmds.setAttr(flag + ".translate", 500, 200, 300)
        wave = cmds.nonLinear(flag, type="sine")[0]
        cmds.setAttr(wave + ".amplitude", 0.1)
        cmds.setKeyframe(wave, attribute="offset", time=START, value=0)
        cmds.setKeyframe(wave, attribute="offset", time=END, value=2)
        blink = cmds.polyCube(name="blink", width=30, height=30, depth=30, ch=False)[0]
        cmds.setAttr(blink + ".translate", -100, 300, 300)
        cmds.setKeyframe(blink, attribute="visibility", time=START, value=1)
        cmds.setKeyframe(blink, attribute="visibility", time=START + 12, value=0)
        # エフェクト: 霧 (BG のグループの中)・きのこ雲 (色と不透明度が変わる)・骨に付けた雨
        from dummy_effect_maker.core import ToolContext, execute
        from dummy_effect_maker.core import host as host_mod
        project = os.path.join(work, "maya_project").replace("\\", "/")     # テクスチャの置き場所 (一時フォルダ)
        os.makedirs(project)
        cmds.workspace(project, newWorkspace=True)
        cmds.workspace(project, openWorkspace=True)

        def effect(cls, **values):
            before_ = set(cmds.ls("*.dfxEffectType", objectsOnly=True, long=True) or [])
            cmds.select(clear=True)
            tool = cls()
            tool.set_values(values)
            execute(tool, ToolContext(host_mod.detect(), log=lambda m: None))
            return (set(cmds.ls("*.dfxEffectType", objectsOnly=True, long=True)) - before_).pop()

        rain = effect(weather.RainTool, count=20).split("|")[-1]
        blast = effect(nuke.NukeTool, start_frame=float(START)).split("|")[-1]
        fog = effect(weather_layers.FogTool)
        fog = cmds.ls(cmds.parent(fog, stage)[0])[0]
        listed = ex.find_backgrounds()
        check(u"Maya: BG の一覧 (キャラクター・エフェクト・隠した物は入らない。キャラクターと同じグループの物は単独で)",
              listed == ["blink", "car", "cart", "crate", "flag", "ropes", "stage"], listed)
        check(u"Maya: エフェクトの一覧", ex.find_effects() == sorted([rain, blast, fog]), (ex.find_effects(), rain, blast, fog))

        def bounds(meshes):
            low, high = [1e30] * 3, [-1e30] * 3
            for path in meshes:
                parts = path.split("|")
                if not all(cmds.getAttr("|".join(parts[:i]) + ".visibility") for i in range(2, len(parts) + 1)):
                    continue
                points = cmds.xform(path + ".vtx[*]", query=True, worldSpace=True, translation=True)
                for axis in range(3):
                    low[axis] = min(low[axis], min(points[axis::3]))
                    high[axis] = max(high[axis], max(points[axis::3]))
            return low + high if low[0] < 1e29 else None

        found = ex.find_characters()
        check(u"Maya: 4 体を見つける", [c["node"] for c in found]
              == ["a:rp_eric_rigged", "b:rp_eric_rigged", "c:rp_janna_rigged", "dummyChar"]
              and not any(c["problem"] for c in found), [(c["node"], c["root"], c["problem"]) for c in found])
        cmds.select(dummy)
        cmds.currentTime(1010)
        cmds.file(modified=False)
        before = set(cmds.ls(long=True))
        folder = os.path.join(work, u"ショット_cut010")
        result = ex.export_characters(folder, cameras=["shotCam", "sideCam"], backgrounds=listed, effects=ex.find_effects())
        alembic = ex.export_characters(os.path.join(work, "alembic", os.path.basename(folder)), [dummy],
                                       backgrounds=["crate", "cart", "stage"], moving_format="alembic")
        anim = ex.export_characters(os.path.join(work, "anim", os.path.basename(folder)), content="anim", bind_pose=True)
        after = set(cmds.ls(long=True))
        check(u"Maya: シーンを変えない (ノード・選択・時刻・変更あり)", before == after
              and cmds.ls(selection=True) == [dummy] and cmds.currentTime(query=True) == 1010
              and not cmds.file(query=True, modified=True), list(before ^ after)[:8])
        check(u"Maya: 警告は、メッシュの無いキャラクターと、FBX にできない動く BG 2 つだけ", len(result["warnings"]) == 3
              and [w.split(":")[0] for w in result["warnings"][1:]] == ["blink", "flag"], result["warnings"])
        check(u"Maya: FBX が 4 つ", len(result["characters"]) == 4
              and all(os.path.getsize(os.path.join(folder, c["file"])) > 10000 for c in result["characters"]),
              sorted(os.listdir(folder)))
        files = sorted(os.listdir(os.path.dirname(anim["manifest"])))
        check(u"Maya: 骨の動きだけ: 動きと基準の骨格が 4 体ずつ・警告なし", len([f for f in files if f.endswith("_ref.fbx")]) == 4
              and len([f for f in files if f.endswith(".fbx")]) == 12, (files, anim["warnings"]))
        check(u"Maya: バインドポーズの FBX が 4 つ。知らせは、スキンの無いキャラクターだけ", len([f for f in files if f.endswith("_bindpose.fbx")]) == 4
              and [w.split(" (")[0] for w in anim["warnings"]] == ["dummyChar"]
              and not any(c["bind_pose"] for c in result["characters"]), (files, anim["warnings"]))
        expect = {"manifest": result["manifest"], "anim": anim["manifest"], "positions": {}, "points": {}}
        for item, character in zip(found, result["characters"]):
            rows = {}
            for frame in FRAMES:
                cmds.currentTime(frame)
                rows[str(frame)] = dict((j.split("|")[-1].split(":")[-1],
                                         cmds.xform(j, query=True, worldSpace=True, translation=True))
                                        for j in ex.skeleton_joints(item["root"]))
            expect["positions"][character["name"]] = rows
        expect["cameras"] = dict((c, camera_truth(c, FRAMES)) for c in ("shotCam", "sideCam"))
        kinds = lambda r: dict((b["name"], "rig" if b.get("rig") else "fbx" if "file" in b else "alembic") for b in r["backgrounds"])
        check(u"Maya: 動く BG は FBX。形が変わる物・途中で消える物は Alembic", kinds(result) == {
            "blink": "alembic", "flag": "alembic", "car": "rig", "cart": "rig", "crate": "rig", "ropes": "rig", "stage": "fbx"},
              kinds(result))
        check(u"Maya: Alembic を選ぶと、動く BG は全部 Alembic", kinds(alembic) == {
            "cart": "alembic", "crate": "alembic", "stage": "fbx"} and len(alembic["warnings"]) == 1, (kinds(alembic), alembic["warnings"]))
        check(u"Maya: エフェクト 3 つ・骨の動きだけの方には入らない", len(result["effects"]) == 3
              and not anim["backgrounds"] and not anim["effects"], result["backgrounds"])
        expect["boxes"] = {}
        for frame in sorted(set(FRAMES) | set(f + 1 for f in FRAMES)):
            cmds.currentTime(frame)
            for name, root in (("stage", "|stage"), ("crate", "|crate"), ("cart", "|moverGrp|cart"), ("car", "|car"),
                               ("ropes", "|ropes"), ("flag", "|flag"), ("blink", "|blink"), (blast, "|" + blast),
                               (rain, "|" + rain), (fog, "|stage|" + fog)):
                paths = ["|stage|wall", "|stage|ground", "|stage|pipe"] if name == "stage" \
                    else dfx_models.mesh_paths(cmds, root)
                expect["boxes"].setdefault(name, {})[str(frame)] = bounds(paths)
        # 動く BG (FBX) の頂点: メッシュのトランスフォームごとに 8 点
        expect["corners"] = {}
        for frame in FRAMES:
            cmds.currentTime(frame)
            for name, root in (("crate", "|crate"), ("cart", "|moverGrp|cart"), ("car", "|car"), ("ropes", "|ropes")):
                expect["corners"].setdefault(name, {})[str(frame)] = [
                    p for path in sorted(dfx_models.mesh_paths(cmds, root)) for p in
                    [cmds.xform("%s.vtx[%d]" % (path, i), query=True, worldSpace=True, translation=True)
                     for i in range(0, cmds.polyEvaluate(path, vertex=True), 1 if name != "ropes" else 7)]]
        expect["alembic"] = alembic["manifest"]
        expect["blast"], expect["effects"] = blast, sorted([rain, blast, fog])
        check(u"Maya: カメラを選ばなければ書き出さない", len(result["cameras"]) == 2 and not anim["cameras"], "")
        a = expect["positions"]["a_rp_eric_rigged"]
        check(u"Maya: テストの動きが入っている", abs(a["1001"]["hip"][2] - a["1025"]["hip"][2]) > 20,
              (a["1001"]["hip"], a["1025"]["hip"]))
        # 骨格の背を高くして、同じ名前のフォルダに書き出し直す (Unreal で読み込み直した時に新しくなるか)
        cmds.setAttr("d_head.translateY", 120)
        expect["again"] = ex.export_characters(os.path.join(work, "again", os.path.basename(folder)), [dummy])["manifest"]
        # Z が上のシーン
        cmds.upAxis(axis="z", rotateView=False)
        expect["zup"] = ex.export_characters(os.path.join(work, "zup"), [dummy], cameras=["sideCam"])["manifest"]
        expect["zup_camera"] = camera_truth("sideCam", FRAMES)
        expect["zup_bones"] = dict((str(f), cmds.getAttr("d_lhand.worldMatrix", time=f)[12:15]) for f in FRAMES)
        expect["bind_rest"] = dict((j.split("|")[-1].split(":")[-1], list(m)[12:15]) for j, m in ex._bind_pose(
            ex.skeleton_joints(found[0]["root"])).items())
        bind_pose_part(work, ex, check, expect)
        save(os.path.join(work, "expect.json"), expect)
    except Exception:
        check(u"例外 (Maya)", False, traceback.format_exc())
    finally:
        save(os.path.join(work, "results_maya.json"), results)
        maya.standalone.uninitialize()


def bind_pose_part(work, ex, check, expect):
    """バインドポーズの FBX: 動いている途中から書き出して、Maya に読み直し、バインドした時に記録した形と比べる。"""
    from maya import cmds
    cmds.file(new=True, force=True)
    cmds.upAxis(axis="y")
    joints = {}
    for name, hik, parent, pos in (("root", "Hips", None, (0, 100, 0)), ("spine", "Spine", "root", (0, 20, 0)),
                                   ("head", "Head", "spine", (0, 40, 0)), ("head_end", None, "head", (0, 20, 0)),
                                   ("arm", "LeftArm", "spine", (20, 30, 0)), ("hand", "LeftHand", "arm", (40, 0, 0))):
        joints[name] = cmds.createNode("joint", name=name, **({"parent": parent} if parent else {}))
        cmds.setAttr(name + ".translate", *pos)
    character = cmds.createNode("HIKCharacterNode", name="tester")
    for name, hik in (("root", "Hips"), ("spine", "Spine"), ("head", "Head"), ("arm", "LeftArm"), ("hand", "LeftHand")):
        cmds.addAttr(name, longName="Character", attributeType="message")
        cmds.connectAttr(name + ".Character", "%s.%s" % (character, hik))
    points = lambda path: cmds.xform(path + ".vtx[*]", query=True, worldSpace=True, translation=True)
    # 体: ブレンドシェイプ (値 0.5) → スキン。トランスフォームは回してある
    body = cmds.polyCylinder(name="body", radius=8, height=70, sy=12, ch=False)[0]
    cmds.setAttr(body + ".translate", 0, 130, 0)
    cmds.setAttr(body + ".rotateY", 30)
    smile = cmds.duplicate(body, name="smile")[0]
    cmds.move(0, 0, 15, smile + ".vtx[0:19]", relative=True, objectSpace=True)
    smiled = points(smile)
    face = cmds.blendShape(smile, body, name="face")[0]
    cmds.delete(smile)
    rest = {"body": points(body)}
    cmds.skinCluster(["root", "spine", "head"], body, toSelectedBones=True, maximumInfluences=3)
    cmds.setAttr(face + ".smile", 0.5)
    # 骨に直接置いた物
    hat = cmds.parent(cmds.polyCube(name="hat", width=20, height=5, depth=20, ch=False)[0], "head", relative=True)[0]
    cmds.setAttr(hat + ".translateY", 15)
    rest["hat"] = points(hat)
    # 袖: 腕を下ろしたポーズでバインドした物 (体とはバインドのポーズが違う)
    straight = cmds.polyCylinder(name="sleeve", radius=4, height=40, sy=10, axis=(1, 0, 0), ch=False)[0]
    cmds.setAttr(straight + ".translate", 40, 150, 0)
    rest["sleeve"] = points(straight)
    cmds.skinCluster(["arm"], straight, toSelectedBones=True)
    cmds.setAttr("arm.rotateZ", -60)
    lowered = points(straight)
    cmds.delete(straight)
    sleeve = cmds.polyCylinder(name="sleeve", radius=4, height=40, sy=10, axis=(1, 0, 0), ch=False)[0]
    for i in range(len(lowered) // 3):
        cmds.xform("%s.vtx[%d]" % (sleeve, i), worldSpace=True, translation=lowered[i * 3:i * 3 + 3])
    cmds.skinCluster(["arm", "hand"], sleeve, toSelectedBones=True)
    skeleton = dict((j, cmds.xform(j, query=True, worldSpace=True, translation=True)) for j in joints if j not in ("arm", "hand"))
    for joint, turn in (("root", (10, 40, 0)), ("spine", (0, 0, 25)), ("head", (30, 0, 0)), ("arm", (0, 20, 45))):
        for axis, value in zip("XYZ", turn):
            cmds.setKeyframe(joint, attribute="rotate" + axis, time=1, value=value)
            cmds.setKeyframe(joint, attribute="rotate" + axis, time=5, value=value * 2)
    cmds.setKeyframe("root", attribute="translateX", time=1, value=300)
    cmds.select(body)
    before, posed = set(cmds.ls(long=True)), points(body)
    folder = os.path.join(work, "bind")
    result = ex.export_characters(folder, start=1, end=5, bind_pose=True)
    check(u"バインドポーズ: シーンを変えない (一番上の骨の名前がぶつかっても、元に戻る)", set(cmds.ls(long=True)) == before
          and points(body) == posed and not result["warnings"], (set(cmds.ls(long=True)) ^ before, result["warnings"]))
    path = os.path.join(folder, result["characters"][0]["bind_pose"]).replace("\\", "/")
    expect["bind_fbx"] = path
    cmds.file(new=True, force=True)
    cmds.file(path, i=True, type="FBX")
    check(u"バインドポーズ: 骨の名前と階層が元と同じ・動きは入らない", cmds.ls("root", long=True) == ["|root"]
          and sorted(cmds.ls(type="joint")) == sorted(joints) and cmds.ls("hand", long=True) == ["|root|spine|arm|hand"]
          and not cmds.ls(type="animCurveTL") and not cmds.ls(type="animCurveTA"), cmds.ls(type="joint", long=True))
    apart = lambda a, b: max(abs(p - q) for p, q in zip(a, b)) if len(a) == len(b) else 1e9
    far = dict((j, apart(cmds.xform(j, query=True, worldSpace=True, translation=True), p)) for j, p in skeleton.items())
    check(u"バインドポーズ: 骨の位置がバインドした時と同じ", max(far.values()) < 0.001, far)
    # 腕のバインドのポーズは袖 (下ろした方) の物。袖はその時の形のまま
    rest["sleeve"] = lowered
    far = dict((name, apart(points(name), p)) for name, p in rest.items())
    check(u"バインドポーズ: メッシュの形がバインドした時と同じ (表情の値も抜ける)", max(far.values()) < 0.001, far)
    shape = (cmds.ls(type="blendShape") or [None])[0]
    names = cmds.listAttr(shape + ".weight", multi=True) if shape else []
    if names:
        cmds.setAttr("%s.%s" % (shape, names[0]), 1.0)
    check(u"バインドポーズ: ブレンドシェイプが使える", [n.split(".")[-1] for n in names] == ["smile"]
          and apart(points("body"), smiled) < 0.001, (names, apart(points("body"), smiled)))
    if shape and names:
        cmds.setAttr("%s.%s" % (shape, names[0]), 0.0)
    start = points("hat") + points("sleeve")
    cmds.setAttr("arm.translateX", cmds.getAttr("arm.translateX") + 10)
    cmds.setAttr("head.translateX", cmds.getAttr("head.translateX") + 10)
    moved = max(abs(a - b) for a, b in zip(start, points("hat") + points("sleeve")))
    check(u"バインドポーズ: 骨を動かすとメッシュも動く", 9.0 < moved < 11.0, moved)
    # バインドのポーズが違うメッシュ同士: 同じ骨に付いた 2 つを、1 つのポーズにそろえる
    cmds.file(new=True, force=True)
    cmds.createNode("joint", name="root")
    cmds.createNode("joint", name="tip", parent="root")
    cmds.setAttr("tip.translateX", 10)
    character = cmds.createNode("HIKCharacterNode", name="tester")
    cmds.addAttr("root", longName="Character", attributeType="message")
    cmds.connectAttr("root.Character", character + ".Hips")
    for name, turn in (("one", 0), ("two", 50)):
        cmds.setAttr("root.rotateZ", turn)
        cmds.polyCube(name=name, width=20, ch=False)
        cmds.xform(name, worldSpace=True, matrix=cmds.getAttr("root.worldMatrix[0]"))
        cmds.skinCluster(["root", "tip"], name, toSelectedBones=True)
    cmds.setAttr("root.rotateZ", 80)
    result = ex.export_characters(os.path.join(work, "bind2"), start=1, end=2, bind_pose=True)
    cmds.file(new=True, force=True)
    cmds.file(os.path.join(work, "bind2", result["characters"][0]["bind_pose"]), i=True, type="FBX")
    check(u"バインドポーズ: 別のポーズでバインドしたメッシュも、骨格のポーズにそろう", apart(points("one"), points("two")) < 0.001,
          (points("one")[:6], points("two")[:6]))


# ================================================================ Unreal Engine の中
def unreal_steps(work, results):
    """検証の本体。yield のたびに、エディタを数ティック進める。"""
    import importlib.util
    import unreal

    def check(name, cond, detail=""):
        results.append((name, bool(cond), u"%s" % (detail,)))

    with io.open(os.path.join(work, "expect.json"), encoding="utf-8") as f:
        expect = json.load(f)
    script = os.path.join(os.path.dirname(expect["manifest"]), "import_hik_to_unreal.py")
    spec = importlib.util.spec_from_file_location("hik_import", script)
    imp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(imp)
    editor = unreal.LevelSequenceEditorBlueprintLibrary
    library = unreal.ControlRigSequencerLibrary
    level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    statics = unreal.GameplayStatics
    edited = "a_rp_eric_rigged"

    skinned = {}      # 最後に再生した時の、動く BG (FBX) の頂点 {名前: {フレーム: [位置]}}
    boxes, colors = {}, {}      # 最後に再生した時の BG・エフェクトの箱と、エフェクトのマテリアルの値
    cams = {}      # 最後に再生した時のカメラ {名前: {フレーム: (位置, 前, 上, 画角)}}

    def camera_errors(rows, truth, convert):
        """Maya とのちがいの最大 (位置 cm, 前の向き, 上の向き, 画角 横, 縦)。"""
        worst_ = [0.0] * 5
        for frame, (place, forward, up, fov) in rows.items():
            real = truth[str(frame)]
            for i, (mine, theirs) in enumerate(zip((place, forward, up), real[:3])):
                worst_[i] = max(worst_[i], sum((p - q) ** 2 for p, q in zip(mine, convert(theirs))) ** 0.5)
            for i in (0, 1):
                worst_[3 + i] = max(worst_[3 + i], abs(fov[i] - real[3][i]))
        return worst_

    def posed_points(comp):
        """今のポーズの頂点のワールド位置 (Maya の座標)。"""
        mesh = unreal.DynamicMesh()
        options = unreal.GeometryScriptCopyMeshFromComponentOptions()
        options.set_editor_property("want_normals", False)
        unreal.GeometryScript_SceneUtils.copy_mesh_from_component(comp, mesh, options, True)
        found = unreal.GeometryScript_MeshQueries.get_all_vertex_positions(mesh, False)
        points = unreal.GeometryScript_List.convert_vector_list_to_array(
            next(v for v in found if isinstance(v, unreal.GeometryScriptVectorList)))
        return [(p.x, p.z, p.y) for p in points]

    def play(sequence, positions, out, raw=None):
        """再生して測る。out[キャラクター][フレーム] = {ボーン: Maya との距離}。

        raw を渡すと、距離でなく raw[メッシュ][フレーム] = {ボーン: Maya の座標での位置} に入れる。
        """
        editor.close_level_sequence()
        for table in (cams, boxes, colors, skinned):
            table.clear()
        yield
        holder = actors.spawn_actor_from_class(unreal.LevelSequenceActor, unreal.Vector(0.0, 0.0, 0.0))
        holder.set_sequence(sequence)
        yield
        level.editor_play_simulate()
        for _ in range(8):
            yield
        world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()
        player = statics.get_all_actors_of_class(world, unreal.LevelSequenceActor)[0].sequence_player
        player.play()
        yield
        player.pause()
        for frame in FRAMES:
            params = unreal.MovieSceneSequencePlaybackParams()
            params.set_editor_property("frame", unreal.FrameTime(unreal.FrameNumber(frame)))
            params.set_editor_property("position_type", unreal.MovieScenePositionType.FRAME)
            params.set_editor_property("update_method", unreal.UpdatePositionMethod.SCRUB)
            player.set_playback_position(params)
            yield
            yield
            for actor in statics.get_all_actors_of_class(world, unreal.CineCameraActor):
                lens = actor.get_cine_camera_component()
                vectors = [(v.x, v.y, v.z) for v in (lens.get_world_location(), lens.get_forward_vector(), lens.get_up_vector())]
                wide = lens.get_editor_property("filmback")
                tall = math.degrees(2 * math.atan(wide.sensor_height / 2 / lens.get_editor_property("current_focal_length")))
                name = "shotCam" if wide.sensor_width > 35.0 else "sideCam"      # 再生中のアクタには名前が残らない
                cams.setdefault(name, {})[frame] = vectors + [(lens.get_horizontal_field_of_view(), tall)]
            for kind, get in ((unreal.StaticMeshActor, lambda a: a.static_mesh_component),
                              (unreal.GeometryCacheActor, lambda a: a.get_component_by_class(unreal.GeometryCacheComponent))):
                for actor in statics.get_all_actors_of_class(world, kind):
                    comp = get(actor)
                    asset = comp.static_mesh if kind is unreal.StaticMeshActor else comp.get_editor_property("geometry_cache")
                    if asset is None or asset.get_path_name().startswith("/Engine/"):      # 既定のマップの空など
                        continue
                    name = str(asset.get_name())
                    name = name[3:] if name.startswith("GC_") else name
                    o, e, _ = unreal.SystemLibrary.get_component_bounds(comp)
                    boxes.setdefault(name, {})[frame] = [o.x - e.x, o.z - e.z, o.y - e.y, o.x + e.x, o.z + e.z, o.y + e.y]
                    if name == expect["blast"]:
                        rows = []
                        for i in range(comp.get_num_materials()):
                            mat = comp.get_material(i)
                            if isinstance(mat, unreal.MaterialInstanceDynamic):
                                c = mat.get_vector_parameter_value("Color")
                                rows.append([i, c.r, c.g, c.b, mat.get_scalar_parameter_value("Opacity")])
                        colors[frame] = rows
            for actor in statics.get_all_actors_of_class(world, unreal.SkeletalMeshActor):
                comp = actor.skeletal_mesh_component
                name = comp.get_skeletal_mesh_asset().get_name()
                if "/MovingBackground/" in comp.get_skeletal_mesh_asset().get_path_name():
                    points = posed_points(comp)
                    skinned.setdefault(str(name), {})[frame] = points
                    continue
                if raw is not None:
                    bones = [comp.get_bone_name(i) for i in range(comp.get_num_bones())]
                    places = [comp.get_socket_location(b) for b in bones]
                    raw.setdefault(name, {})[frame] = dict((str(b), (t.x, t.z, t.y)) for b, t in zip(bones, places))
                    continue
                row = out.setdefault(name, {}).setdefault(frame, {})
                for bone, (x, y, z) in positions[name][str(frame)].items():
                    t = comp.get_socket_location(bone)
                    row[bone] = (((t.x - x) ** 2 + (t.y - z) ** 2 + (t.z - y) ** 2) ** 0.5
                                 if comp.get_bone_index(bone) >= 0 else 1e9)
        level.editor_request_end_play()
        for _ in range(6):
            yield
        actors.destroy_actor(holder)
        yield

    def worst(rows):
        return max((distance, bone, frame) for frame, row in rows.items() for bone, distance in row.items())

    paths = []
    for mode in ("none", "layered", "fk"):
        res = imp.import_characters(expect["manifest"], mode)
        yield
        sequence = res["sequence"]
        paths.append(sequence.get_path_name())
        check(u"[%s] 4 体・警告なし" % mode, set(res["characters"]) == set(expect["positions"])
              and not res["warnings"], (sorted(res["characters"]), res["warnings"]))
        check(u"[%s] 範囲と fps" % mode, (sequence.get_playback_start(), sequence.get_playback_end())
              == (START, END + 1) and sequence.get_display_rate().numerator == 24,
              (sequence.get_playback_start(), sequence.get_playback_end(), sequence.get_display_rate()))
        rigs = library.get_control_rigs(sequence)
        check(u"[%s] 編集用のリグの数" % mode, len(rigs) == (0 if mode == "none" else 8), len(rigs))
        measured = {}
        for _ in play(sequence, expect["positions"], measured):
            yield
        for name in sorted(expect["positions"]):
            value = worst(measured[name]) if name in measured else None
            check(u"[%s] %s: 全部のボーンの位置が Maya と同じ (0.05 cm 以内)" % (mode, name),
                  value is not None and value[0] < 0.05, value)
        errors = dict((k, camera_errors(cams.get(k, {}), v, lambda p: (p[0], p[2], p[1])))
                      for k, v in expect["cameras"].items())
        check(u"[%s] カメラ 2 台の位置・向き・画角が Maya と同じ" % mode, set(cams) == set(expect["cameras"])
              and all(len(v) == len(FRAMES) for v in cams.values())
              and all(e[0] < 0.01 and max(e[1:3]) < 1e-4 and max(e[3:]) < 0.02 for e in errors.values()), (list(cams), errors))
        names = set(["stage", "crate", "cart", "car", "ropes", "flag", "blink"]) | set(expect["effects"])
        check(u"[%s] BG 7 つとエフェクト 3 つがシーケンスに入る" % mode, set(boxes) | set(skinned) == names
              and set(skinned) == set(expect["corners"])
              and set(res["backgrounds"]) | set(res["effects"]) == names, (sorted(boxes), sorted(names)))
        far = {}
        for name, truth in expect["corners"].items():
            for frame in FRAMES:
                points = skinned.get(name, {}).get(frame) or [(1e9, 1e9, 1e9)]
                gap = max(min(sum((a - b) ** 2 for a, b in zip(p, q)) for q in points) for p in truth[str(frame)]) ** 0.5
                far[name] = max(far.get(name, (0.0, 0)), (round(gap, 4), frame))
        check(u"[%s] 動く BG (FBX) の頂点の位置が Maya と同じ (0.05 cm 以内)" % mode, max(far.values())[0] < 0.05, far)
        wrong = []
        for name, truth in expect["boxes"].items():
            if name in expect["corners"]:
                continue
            for frame in FRAMES:
                sides = [b for b in (truth[str(frame)], truth[str(frame + 1)]) if b]
                if not sides:      # 途中で消える物の、消えている間
                    continue
                # ジオメトリ キャッシュの箱は、今と次のフレームを合わせた物
                sides = sides[:1] if name == "stage" else sides
                want = [min(b[i] for b in sides) for i in range(3)] + [max(b[i] for b in sides) for i in range(3, 6)]
                mine = boxes.get(name, {}).get(frame) or [1e9] * 6
                size = max(want[i + 3] - want[i] for i in range(3))
                gap = max(abs(p - q) for p, q in zip(mine, want))
                if gap > max(0.1, size * 1e-4):
                    wrong.append((name, frame, round(gap, 3), [round(v, 1) for v in mine], [round(v, 1) for v in want]))
        check(u"[%s] BG とエフェクトの位置と大きさが Maya と同じ" % mode, not wrong, wrong)
        with io.open(expect["manifest"], encoding="utf-8") as f:
            model = next(e["model"] for e in json.load(f)["effects"] if e["name"] == expect["blast"])
        tracks = dict((imp.asset_name(m["name"]), m["track"]) for m in model["materials"])
        cache = res["effects"][expect["blast"]]["asset"]
        owner = [str(m.get_name())[3:] for m in cache.get_editor_property("materials")]
        bad, seen = [], 0
        for frame, rows in colors.items():
            for i, r, g, b, opacity in rows:
                track = tracks[owner[i]]
                if track.get("static"):
                    continue
                at = track["frames"].index(frame)
                want = list(track["color"][at]) + [track["opacity"][at]]
                seen += 1
                if max(abs(p - q) for p, q in zip((r, g, b, opacity), want)) > 0.01:
                    bad.append((frame, owner[i], (r, g, b, opacity), want))
        check(u"[%s] きのこ雲の色と不透明度の動きが Maya と同じ" % mode, seen >= len(FRAMES) and not bad, (seen, bad[:3]))
        cuts = sequence.find_tracks_by_exact_type(unreal.MovieSceneCameraCutTrack)
        bound = [str(sequence.resolve_binding_id(s.get_camera_binding_id()).get_display_name())
                 for t in cuts for s in t.get_sections()]
        check(u"[%s] カメラ カットは初めのカメラ" % mode,
              bound == ["shotCam"], bound)
        if mode == "none":
            stage = res["backgrounds"]["stage"]["asset"]
            rows = {}
            for slot in stage.static_materials:
                mat = slot.material_interface
                rows[str(mat.get_name())] = mat
            lib = unreal.MaterialEditingLibrary
            color = lib.get_material_instance_vector_parameter_value(rows["wallMat"], "DiffuseColor")
            images = [str(t.parameter_value.get_name()) for t in rows["groundMat"].get_editor_property("texture_parameter_values")
                      if t.parameter_value]
            check(u"BG: 壁の色・床のテクスチャ・両面", max(abs(a - b) for a, b in zip((color.r, color.g, color.b), (0.7, 0.2, 0.1))) < 0.01
                  and images == ["ground_dif"] and all(
                      m.get_editor_property("base_property_overrides").get_editor_property("two_sided") for m in rows.values()),
                  (sorted(rows), color, images))
            car = dict((str(m.material_interface.get_name()), m.material_interface) for m in res["backgrounds"]["car"]["asset"].materials)
            check(u"BG: 動く BG (FBX) のマテリアル (面ごとの割り当て・両面)", set(["carRed", "crateMat"]) <= set(car) and all(
                car[n].get_editor_property("base_property_overrides").get_editor_property("two_sided") for n in ("carRed", "crateMat")),
                  sorted(car))
            crate = res["backgrounds"]["flag"]["asset"].get_editor_property("materials")[0]
            base = crate.get_editor_property("parent")
            check(u"BG: 動く小物のマテリアルはライティングあり", base.get_name() == "M_HIKBackground"
                  and base.get_editor_property("shading_model") == unreal.MaterialShadingModel.MSM_DEFAULT_LIT, base.get_name())
            level_actors = [a.get_actor_label() for a in actors.get_all_level_actors() if isinstance(a, (
                unreal.GeometryCacheActor, unreal.StaticMeshActor, unreal.SkeletalMeshActor)) and a.get_actor_label() in names]
            check(u"BG・エフェクトは、レベルには何も残さない (スポーナブル)", not level_actors and all(
                unreal.MovieSceneSequenceExtensions.find_binding_by_name(sequence, n).get_parent() is not None for n in names), level_actors)
            for name in sorted(expect["positions"]):
                if name == "dummyChar":
                    continue
                material = res["characters"][name]["mesh"].materials[0].material_interface
                values = dict((str(t.parameter_info.name), t.parameter_value and str(t.parameter_value.get_name()))
                              for t in material.get_editor_property("texture_parameter_values"))
                check(u"%s: Arnold のマテリアルの色のテクスチャが付く" % name,
                      "_dif" in (values.get("DiffuseColorMap") or ""), values)
            continue
        editor.open_level_sequence(sequence)
        imp.go_to_frame(1008)
        yield
        rig = next(r for r in library.get_control_rigs(sequence)
                   if str(r.proxy.get_display_name()) == edited).control_rig
        frame = unreal.FrameNumber(1008)
        value = library.get_local_control_rig_euler_transform(sequence, rig, "head_CONTROL", frame)
        value.rotation = unreal.Rotator(value.rotation.roll, value.rotation.pitch, value.rotation.yaw + 30.0)
        library.set_local_control_rig_euler_transform(sequence, rig, "head_CONTROL", frame, value)
        yield
        measured = {}
        for _ in play(sequence, expect["positions"], measured):
            yield
        row = measured[edited][1008]
        moved = sorted(b for b, d in row.items() if d > 0.05)
        check(u"[%s] 頭のコントロールにキーを打つと、頭の先の骨だけ動く" % mode,
              row["head_end"] > 3.0 and row["head"] < 0.05 and row["hand_l"] < 0.05, moved)
        check(u"[%s] ほかのキャラクターは変わらない" % mode,
              all(worst(rows)[0] < 0.05 for name, rows in measured.items() if name != edited), "")
        others = [f for f in FRAMES if f != 1008 and max(measured[edited][f].values()) > 0.05]
        check(u"[%s] キーの効く範囲 (fk はそのフレームだけ、layered は全体にずらす)" % mode,
              (not others) if mode == "fk" else len(others) == len(FRAMES) - 1, others)

    old = imp.import_characters(expect["alembic"], "none", content_root="/Game/AlembicBG")
    for _ in play(old["sequence"], {}, {}, {}):
        yield
    check(u"Alembic の動く BG も読み込める", set(boxes) == set(["crate", "cart", "stage"]) and not skinned and not old["warnings"],
          (sorted(boxes), sorted(skinned), old["warnings"]))

    # ---------------------------------------------------------------- 骨の動きだけ → 完成モデル
    root = res["destination"]
    models = {"a_rp_eric_rigged": "%s/a_rp_eric_rigged/a_rp_eric_rigged" % root,      # 同じ骨格
              "c_rp_janna_rigged": "%s/b_rp_eric_rigged/b_rp_eric_rigged" % root,     # 体型の違う、同じ名前の骨格
              "b_rp_eric_rigged": MANNY}                                              # 名前も構造も違う骨格
    skeletons = dict((k, len(imp.skeleton_info(unreal.load_asset(v)))) for k, v in models.items())
    positions = expect["positions"]
    with io.open(expect["anim"], encoding="utf-8") as f:
        hik = dict((c["name"], c["hik"]) for c in json.load(f)["characters"])
    manny = {"Hips": "pelvis", "Head": "head"}
    for side, tail in (("Left", "_l"), ("Right", "_r")):
        for key, bone in (("Arm", "upperarm"), ("ForeArm", "lowerarm"), ("Hand", "hand"), ("UpLeg", "thigh"),
                          ("Leg", "calf"), ("Foot", "foot")):
            manny[side + key] = bone + tail

    def angle(p, q):
        a, b = [[v[1][i] - v[0][i] for i in range(3)] for v in (p, q)]
        dot = sum(x * y for x, y in zip(a, b)) / (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
        return math.degrees(math.acos(max(-1.0, min(1.0, dot))))

    library_ = unreal.EditorAssetLibrary
    for mode in ("none", "fk"):
        res = imp.import_characters(expect["anim"], mode, content_root="/Game/AnimOnly", models=models)
        yield
        check(u"[骨だけ %s] 4 体・警告なし・割り当て方" % mode, res["methods"] == {
            "a_rp_eric_rigged": "direct", "b_rp_eric_rigged": "retarget", "c_rp_janna_rigged": "retarget",
            "dummyChar": "proxy"} and not res["warnings"], (res["methods"], res["warnings"]))
        check(u"[骨だけ %s] シーケンスに出るのは完成モデル" % mode, all(
            res["characters"][k]["mesh"].get_path_name().split(".")[0] == v for k, v in models.items()), "")
        rigs = library.get_control_rigs(res["sequence"])
        check(u"[骨だけ %s] 編集用のリグの数" % mode, len(rigs) == (0 if mode == "none" else 4), len(rigs))
        raw = {}
        for _ in play(res["sequence"], positions, {}, raw):
            yield
        check(u"[骨だけ %s] カメラを書き出さなければ、カメラもカットも無い" % mode, not cams and not res["sequence"].get_tracks(), list(cams))
        for name in ("a_rp_eric_rigged", "dummyChar"):
            rows = raw.get(res["characters"][name]["mesh"].get_name(), {})
            value = max([(sum((x - y) ** 2 for x, y in zip(rows[f][b], p)) ** 0.5 if b in rows[f] else 1e9, b, f)
                         for f in rows for b, p in positions[name][str(f)].items()] or [(1e9, "", 0)])
            check(u"[骨だけ %s] %s: 全部のボーンの位置が Maya と同じ (0.05 cm 以内)" % (mode, name), value[0] < 0.05, value)
        for name, names in (("b_rp_eric_rigged", manny), ("c_rp_janna_rigged", hik["c_rp_janna_rigged"])):
            rows = raw[res["characters"][name]["mesh"].get_name()]
            turns, places, feet = [], [], []
            for frame, row in rows.items():
                maya = positions[name][str(frame)]
                source = hik[name]
                for side in ("Left", "Right"):
                    for p, q in (("Arm", "ForeArm"), ("ForeArm", "Hand"), ("UpLeg", "Leg"), ("Leg", "Foot")):
                        turns.append((round(angle((maya[source[side + p]], maya[source[side + q]]),
                                                  (row[names[side + p]], row[names[side + q]])), 2), side + p, frame))
                a, b = maya[source["Hips"]], row[names["Hips"]]
                places.append((round(((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5, 3), frame))
                feet.append((round(maya[source["LeftFoot"]][1], 2), round(row[names["LeftFoot"]][1], 2), frame))
            check(u"[骨だけ %s] %s: 手足の向きが Maya と同じ (3 度以内)" % (mode, name), max(turns)[0] < 3.0,
                  sorted(turns, reverse=True)[:8])
            check(u"[骨だけ %s] %s: 立ち位置が Maya と同じ (1 cm 以内)" % (mode, name), max(places)[0] < 1.0, places)
            check(u"[骨だけ %s] %s: 軸足の高さが 4 cm 以内" % (mode, name), all(abs(a - b) < 4.0 for a, b, _ in feet), feet)
    # バインドポーズの FBX を完成モデルとして読み込む
    def bone_errors(mesh_, truth):
        info, world = imp.skeleton_info(mesh_), {}
        rig_ = unreal.IKRigController.get_controller(unreal.new_object(unreal.IKRigDefinition))
        rig_.set_skeletal_mesh(mesh_)
        for bone in info:
            p = rig_.get_ref_pose_transform_of_bone(bone).translation
            world[bone] = (p.x, p.z, p.y)
        return max([(max(abs(a - b) for a, b in zip(world[b_], p)) if b_ in world else 1e9, b_) for b_, p in truth.items()])

    bound = imp._import(os.path.join(os.path.dirname(expect["anim"]), "a_rp_eric_rigged_bindpose.fbx"), "/Game/BindPose",
                        imp._pipeline(), unreal.SkeletalMesh)
    morph = imp._import(expect["bind_fbx"], "/Game/BindPoseTest", imp._pipeline(), unreal.SkeletalMesh)
    yield
    check(u"バインドポーズ: Unreal の基準のポーズが Maya のバインドポーズと同じ", bound is not None
          and bone_errors(bound, expect["bind_rest"])[0] < 0.01, bound and bone_errors(bound, expect["bind_rest"]))
    # メッシュ付きの FBX では、骨格と同じグループにあるメッシュのノードも骨になる。バインドポーズの方は骨だけ
    extra = bound and set(imp.skeleton_info(bound)) ^ set(imp.skeleton_info(unreal.load_asset(models["a_rp_eric_rigged"])))
    check(u"バインドポーズ: 骨の名前がメッシュ付きの FBX と同じ (メッシュのノードは除く)",
          extra == set(["renderpeople_eric_rigged_geo"]), extra)
    names = [str(n) for n in morph.get_all_morph_target_names()] if morph else []
    check(u"バインドポーズ: Unreal でブレンドシェイプがモーフになる", names == ["smile"], names)
    if bound:
        res = imp.import_characters(expect["anim"], "none", content_root="/Game/OnBindPose",
                                    models={"a_rp_eric_rigged": bound.get_path_name().split(".")[0]})
        raw = {}
        for _ in play(res["sequence"], positions, {}, raw):
            yield
        rows = raw.get(bound.get_name(), {})
        value = max([(sum((x - y) ** 2 for x, y in zip(rows[f][b], p)) ** 0.5 if b in rows[f] else 1e9, b, f)
                     for f in rows for b, p in positions["a_rp_eric_rigged"][str(f)].items()] or [(1e9, "", 0)])
        check(u"バインドポーズ: 完成モデルとして選ぶと、動きが Maya と同じ (0.05 cm 以内)",
              res["methods"]["a_rp_eric_rigged"] == "direct" and value[0] < 0.05, (res["methods"], value))
    check(u"[骨だけ] 完成モデルのスケルトンを変えない", skeletons == dict(
        (k, len(imp.skeleton_info(unreal.load_asset(v)))) for k, v in models.items()), skeletons)
    check(u"[骨だけ] 読み込み直しで Retargeter を作り直さない", len([
        p for p in library_.list_assets("/Game/AnimOnly") if "/RTG_" in p]) == 2,
          [p for p in library_.list_assets("/Game/AnimOnly") if "/RTG_" in p])
    imp.remember_models(models)
    holder = imp._assignment_object(["a_rp_eric_rigged", "dummyChar"])
    values = [holder.get_editor_property(key) for key in ("model_00", "model_01")]
    check(u"[骨だけ] 選ぶ画面に、前に選んだモデルが入る", values[0] is not None and values[1] is None, values)

    res = imp.import_characters(expect["zup"], "none")
    raw = {}
    for _ in play(res["sequence"], {}, {}, raw):
        yield
    errors = camera_errors(cams.get("sideCam", {}), expect["zup_camera"], lambda p: (p[0], -p[1], p[2]))
    hands = [sum((p - q) ** 2 for p, q in zip(raw["dummyChar"][f]["d_lhand"], (v[0], v[2], -v[1]))) ** 0.5
             for f, v in ((f, expect["zup_bones"][str(f)]) for f in FRAMES)]
    check(u"[Z が上のシーン] キャラクターとカメラの位置・向きが Maya と同じ", len(cams.get("sideCam", {})) == len(FRAMES)
          and errors[0] < 0.01 and max(errors[1:3]) < 1e-4 and max(hands) < 0.05, (errors, hands))

    mesh = unreal.load_asset("%s/dummyChar/dummyChar" % root)
    before = mesh.get_bounds().box_extent.z
    res = imp.import_characters(expect["again"], "none")
    after = res["characters"]["dummyChar"]["mesh"].get_bounds().box_extent.z
    paths.append(res["sequence"].get_path_name())
    check(u"書き出し直し: メッシュが新しくなる", after > before + 10.0, (before, after))
    check(u"読み込み直し: 前のシーケンスを消さない", len(set(paths)) == 4
          and all(unreal.EditorAssetLibrary.does_asset_exist(p) for p in paths), paths)


def unreal_part(work):
    """プロジェクトの init_unreal.py から呼ばれる。終わったら結果を書いて、エディタを閉じる。"""
    import unreal
    results = []
    steps = unreal_steps(work, results)
    state = {"tick": 0, "busy": False}

    def tick(_):
        state["tick"] += 1
        if state["busy"] or state["tick"] < 60 or state["tick"] % 4:
            return
        state["busy"] = True      # 読み込み中の進み具合の表示でも、ティックが呼ばれる
        try:
            next(steps)
            return
        except StopIteration:
            pass
        except Exception:
            results.append((u"例外 (Unreal)", False, traceback.format_exc()))
        finally:
            state["busy"] = False
        unreal.unregister_slate_post_tick_callback(handle)
        save(os.path.join(work, "results.json"), results)
        unreal.SystemLibrary.quit_editor()

    handle = unreal.register_slate_post_tick_callback(tick)


# ================================================================ 全体の進行
def main():
    for path, label in ((MAYAPY, "mayapy"), (UNREAL, "Unreal Engine"), (RIGS, u"Maya の HumanIK のサンプル")):
        if not os.path.exists(path):
            print(u"SKIP: %s が見つかりません (%s)" % (label, path))
            return 0
    work = os.environ.get("HIK_VERIFY_WORK") or tempfile.mkdtemp(prefix="hik_unreal_")
    results = []
    try:
        env = dict(os.environ, HIK_VERIFY_WORK=work, PYTHONIOENCODING="utf-8")
        print(u"1/2 Maya で書き出し ...")
        sys.stdout.flush()
        with io.open(os.path.join(work, "maya.log"), "wb") as log:
            subprocess.call([MAYAPY, os.path.abspath(__file__)], env=dict(env, HIK_VERIFY_MODE="maya"),
                            stdout=log, stderr=subprocess.STDOUT)
        path = os.path.join(work, "results_maya.json")
        results = json.load(io.open(path, encoding="utf-8")) if os.path.isfile(path) else [(u"Maya の結果", False, u"なし")]
        if os.path.isfile(os.path.join(work, "expect.json")):
            project = os.path.join(work, "HikVerify")
            os.makedirs(project)
            save(os.path.join(project, "HikVerify.uproject"),
                 {"FileVersion": 3, "EngineAssociation": "", "Category": "", "Description": "",
                  "Plugins": [{"Name": name, "Enabled": True} for name in PLUGINS]})
            os.makedirs(os.path.join(project, "Content", "Python"))
            shutil.copytree(MANNEQUINS, os.path.join(project, "Content", "Characters", "Mannequins"))
            with io.open(os.path.join(project, "Content", "Python", "init_unreal.py"), "w", encoding="utf-8") as f:
                f.write(u"import runpy\nrunpy.run_path(%r, run_name='hik_verify')\n" % os.path.abspath(__file__))
            print(u"2/2 Unreal Engine で読み込み ...")
            sys.stdout.flush()
            with io.open(os.path.join(work, "unreal.log"), "wb") as log:
                subprocess.call([UNREAL, os.path.join(project, "HikVerify.uproject"),
                                 "-unattended", "-nosplash", "-nopause", "-RenderOffscreen", "-stdout"],
                                env=dict(env, HIK_VERIFY_MODE="unreal"), stdout=log, stderr=subprocess.STDOUT)
            path = os.path.join(work, "results.json")
            results += json.load(io.open(path, encoding="utf-8")) if os.path.isfile(path) else [
                [u"Unreal の結果", False, u"なし (unreal.log を見てください)"]]
        fails = [r for r in results if not r[1]]
        for name, ok, detail in results:
            print(u"[%s] %s %s" % ("PASS" if ok else "FAIL", name, detail if not ok or os.environ.get("DFX_VERIFY_KEEP") else ""))
        print("\nSUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
        return 1 if fails else 0
    finally:
        if os.environ.get("DFX_VERIFY_KEEP"):
            print(u"作業フォルダを残しました: %s" % work)
        else:
            for _ in range(20):
                shutil.rmtree(work, ignore_errors=True)
                if not os.path.isdir(work):
                    break
                time.sleep(1.0)


if MODE == "maya":
    maya_part(os.environ["HIK_VERIFY_WORK"])
elif MODE == "unreal":
    unreal_part(os.environ["HIK_VERIFY_WORK"])
elif __name__ == "__main__":
    sys.exit(main())
