# -*- coding: utf-8 -*-
"""HumanIK → Unreal Engine (hik_to_unreal/) を、本物の Maya と Unreal Engine で確かめる。

    python tests/hik_to_unreal_verify.py

1. mayapy で、Maya 付属の HumanIK のサンプルから 4 体のシーンを作って書き出す (一時フォルダ)
2. Unreal Engine を画面なしで起動して、書き出し先の import_hik_to_unreal.py で読み込む
3. シーケンスを再生 (シミュレート) して、全部のボーンのワールド位置を Maya の値と比べる (fk / layered / none のそれぞれ)。
   コントロールにキーを打って、その骨だけ変わることも確かめる
4. 「骨の動きだけ」で書き出して、完成モデルに割り当てる。同じ骨格 → 位置が Maya と同じ。体型の違う同じ名前の骨格・
   Unreal 付属の Manny → 手足の向きと立ち位置が Maya と同じ。モデルなし → 仮のメッシュ
5. BG (動かない物・動く物) と Dummy Effect Maker のエフェクトも、位置・大きさ・色の動きを Maya と比べる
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
           "InterchangeEditor", "IKRig", "GeometryCache", "AlembicImporter")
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
              listed == ["cart", "crate", "stage"], listed)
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
        anim = ex.export_characters(os.path.join(work, "anim", os.path.basename(folder)), content="anim")
        after = set(cmds.ls(long=True))
        check(u"Maya: シーンを変えない (ノード・選択・時刻・変更あり)", before == after
              and cmds.ls(selection=True) == [dummy] and cmds.currentTime(query=True) == 1010
              and not cmds.file(query=True, modified=True), list(before ^ after)[:8])
        check(u"Maya: 警告は、メッシュの無いキャラクターの 1 件だけ", len(result["warnings"]) == 1, result["warnings"])
        check(u"Maya: FBX が 4 つ", len(result["characters"]) == 4
              and all(os.path.getsize(os.path.join(folder, c["file"])) > 10000 for c in result["characters"]),
              sorted(os.listdir(folder)))
        files = sorted(os.listdir(os.path.dirname(anim["manifest"])))
        check(u"Maya: 骨の動きだけ: 動きと基準の骨格が 4 体ずつ・警告なし", len([f for f in files if f.endswith("_ref.fbx")]) == 4
              and len([f for f in files if f.endswith(".fbx")]) == 8 and not anim["warnings"], (files, anim["warnings"]))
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
        check(u"Maya: 動かない BG は FBX、動く BG は Alembic", [("file" in b, "model" in b) for b in result["backgrounds"]]
              == [(False, True), (False, True), (True, False)] and len(result["effects"]) == 3
              and not anim["backgrounds"] and not anim["effects"], result["backgrounds"])
        expect["boxes"] = {}
        for frame in sorted(set(FRAMES) | set(f + 1 for f in FRAMES)):
            cmds.currentTime(frame)
            for name, root in (("stage", "|stage"), ("crate", "|crate"), ("cart", "|moverGrp|cart"), (blast, "|" + blast),
                               (rain, "|" + rain), (fog, "|stage|" + fog)):
                paths = ["|stage|wall", "|stage|ground", "|stage|pipe"] if name == "stage" \
                    else dfx_models.mesh_paths(cmds, root)
                expect["boxes"].setdefault(name, {})[str(frame)] = bounds(paths)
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
        save(os.path.join(work, "expect.json"), expect)
    except Exception:
        check(u"例外 (Maya)", False, traceback.format_exc())
    finally:
        save(os.path.join(work, "results_maya.json"), results)
        maya.standalone.uninitialize()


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

    def play(sequence, positions, out, raw=None):
        """再生して測る。out[キャラクター][フレーム] = {ボーン: Maya との距離}。

        raw を渡すと、距離でなく raw[メッシュ][フレーム] = {ボーン: Maya の座標での位置} に入れる。
        """
        editor.close_level_sequence()
        for table in (cams, boxes, colors):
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
        check(u"[%s] 編集用のリグの数" % mode, len(rigs) == (0 if mode == "none" else 4), len(rigs))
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
        names = set(["stage", "crate", "cart"]) | set(expect["effects"])
        check(u"[%s] BG 3 つとエフェクト 3 つがシーケンスに入る" % mode, set(boxes) == names
              and set(res["backgrounds"]) | set(res["effects"]) == names, (sorted(boxes), sorted(names)))
        wrong = []
        for name, truth in expect["boxes"].items():
            for frame in FRAMES:
                sides = [b for b in (truth[str(frame)], truth[str(frame + 1)]) if b]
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
            crate = res["backgrounds"]["crate"]["asset"].get_editor_property("materials")[0]
            base = crate.get_editor_property("parent")
            check(u"BG: 動く小物のマテリアルはライティングあり", base.get_name() == "M_HIKBackground"
                  and base.get_editor_property("shading_model") == unreal.MaterialShadingModel.MSM_DEFAULT_LIT, base.get_name())
            level_actors = [a.get_actor_label() for a in actors.get_all_level_actors() if isinstance(a, (
                unreal.GeometryCacheActor, unreal.StaticMeshActor)) and a.get_actor_label() in names]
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
