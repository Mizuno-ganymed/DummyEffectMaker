# -*- coding: utf-8 -*-
"""Maya で書き出したショット (モデル付き) を、Unreal Engine に読み込んで確かめる。Maya と Unreal Engine の両方が要る。

    python tests/unreal_verify.py

1. mayapy でシーンを作って書き出す (一時フォルダ。日本語の入ったフォルダ)
2. Unreal Engine を画面なしで起動して (一時フォルダに作ったプロジェクト)、書き出し先の import_DFX_to_unreal.py で読み込む
3. できた物 (ジオメトリ キャッシュ・マテリアル・レベルシーケンス・カメラ) を調べる

場所が違う時は、環境変数 DFX_MAYAPY / DFX_UNREAL (UnrealEditor-Cmd.exe) で指定する。
Unreal Engine が無ければ、何もせずに終わる (SKIP)。約 5 分 (初回はシェーダーの準備でもう少し)。
DFX_VERIFY_KEEP=1 で、作業フォルダ (書き出したファイル・Unreal のプロジェクトとログ) を残す。

このファイルは 3 通りに動く (環境変数 DFX_VERIFY_MODE): 何も無し = 全体の進行、"maya" = mayapy の中、"unreal" = Unreal の中。
"""
from __future__ import print_function

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MODE = os.environ.get("DFX_VERIFY_MODE", "")
MAYAPY = os.environ.get("DFX_MAYAPY", "C:/Program Files/Autodesk/Maya2027/bin/mayapy.exe")
UNREAL = os.environ.get("DFX_UNREAL", "C:/Program Files/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor-Cmd.exe")
START, END = 5, 16
PLUGINS = ("PythonScriptPlugin", "SequencerScripting", "EditorScriptingUtilities", "AlembicImporter", "GeometryCache")


# ================================================================ Maya の中: シーンを作って書き出す
def maya_part(work):
    import maya.standalone
    maya.standalone.initialize(name="python")
    try:
        from maya import cmds
        sys.path.insert(0, REPO)
        from dummy_effect_maker.core import ToolContext, execute
        from dummy_effect_maker.core import host as host_mod
        from dummy_effect_maker.tools import export_shot, nuke, weather, weather_layers
        ctx = ToolContext(host_mod.detect(), log=lambda m: None)

        def run(cls, **values):
            tool = cls()
            tool.set_values(values)
            return execute(tool, ctx)

        cmds.file(new=True, force=True)
        project = os.path.join(work, "maya_project").replace("\\", "/")     # テクスチャの置き場所 (一時フォルダ)
        os.makedirs(project)
        io.open(project + "/workspace.mel", "w").write(u'workspace -fr "sourceImages" "sourceimages";' + u"\n")
        cmds.workspace(project, openWorkspace=True)
        cmds.playbackOptions(minTime=START, maxTime=END)
        cam = cmds.camera(name="shotCam")[0]
        cmds.setAttr(cam + ".translate", 1200, 600, 2000, type="double3")
        cmds.setAttr(cam + ".rotate", -12, 30, 0, type="double3")
        cmds.setKeyframe(cam, attribute="translateX", time=START, value=1200)
        cmds.setKeyframe(cam, attribute="translateX", time=END, value=600)
        shape = cmds.listRelatives(cam, shapes=True)[0]
        cmds.setKeyframe(shape, attribute="focalLength", time=START, value=35)
        cmds.setKeyframe(shape, attribute="focalLength", time=END, value=50)
        roots = {}
        for key, cls, values in (("rain", weather.RainTool, {"count": 20}),
                                 ("fog", weather_layers.FogTool, {}),
                                 ("ground", weather_layers.GroundFogTool, {}),
                                 ("nuke", nuke.NukeTool, {"start_frame": float(START)})):
            cmds.select(cam)
            roots[key] = run(cls, **values).split("|")[-1]
        # エフェクト以外のモデル: 回りながら動く箱 (5 角形以上のふたの円柱付き) と、動かない背景 (2 つのマテリアル)
        hero = cmds.group(cmds.polyCube(name="hero_box", width=200, height=100, depth=50, ch=False)[0],
                          cmds.polyCylinder(name="hero_cyl", radius=40, height=300, ch=False)[0], name="hero")
        for attr, a, b in (("translateX", 0, 330), ("rotateY", 0, 110), ("scaleY", 1, 2)):
            cmds.setKeyframe(hero, attribute=attr, time=START, value=a)
            cmds.setKeyframe(hero, attribute=attr, time=END, value=b)
        bg = cmds.group([cmds.polyCube(name="wall%d" % i, width=500, height=300 + 100 * i, depth=20, ch=False)[0]
                         for i in range(3)], name="bg")
        for i, (name, color) in enumerate((("heroMat", (0.8, 0.1, 0.1)), ("wallMat", (0.2, 0.5, 0.2)),
                                           ("doorMat", (0.1, 0.2, 0.7)))):
            shader = cmds.shadingNode("lambert", asShader=True, name=name)
            cmds.setAttr(shader + ".color", *color, type="double3")
            group = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name=name + "SG")
            cmds.connectAttr(shader + ".outColor", group + ".surfaceShader")
            cmds.sets((["hero_box", "hero_cyl"], ["wall0", "wall1"], ["wall2"])[i], edit=True, forceElement=group)
        for i in range(3):
            cmds.setAttr("wall%d.translate" % i, i * 400 - 400, 150 + i * 50, -600, type="double3")
        cmds.select([hero, bg])
        shot_dir = os.path.join(work, u"ショット 01")
        os.makedirs(shot_dir)
        answer = os.path.join(shot_dir, "cut010")
        original = cmds.fileDialog2
        cmds.fileDialog2 = lambda **kw: [answer]
        try:
            path = run(export_shot.ExportShotTool)
        finally:
            cmds.fileDialog2 = original
        # 比べる値: 毎フレームの、見えているメッシュの大きさ (Maya のワールド。センチ)
        from dummy_effect_maker.tools import export_models

        def visible(path):
            parts = path.split("|")
            return all(cmds.getAttr("|".join(parts[:i]) + ".visibility") for i in range(2, len(parts) + 1))

        def bounds(root):
            # 頂点のワールド位置から測る (exactWorldBoundingBox は、回転した物だと「ローカルの箱を回した箱」で大きめに出る)
            low, high = [1e30] * 3, [-1e30] * 3
            for path in export_models.mesh_paths(cmds, root):
                if not visible(path):
                    continue
                points = cmds.xform(path + ".vtx[*]", query=True, worldSpace=True, translation=True)
                for axis in range(3):
                    values = points[axis::3]
                    low[axis] = min(low[axis], min(values))
                    high[axis] = max(high[axis], max(values))
            return low + high if low[0] < 1e29 else None
        expect = {"roots": roots, "shot": path, "bounds": {}, "objects": {"hero": {}, "bg": {}}}
        for frame in range(START, END + 2):      # Alembic には、最後のフレームの次まで入っている
            cmds.currentTime(frame)
            expect["bounds"][str(frame)] = bounds("|" + roots["nuke"])
            for name in expect["objects"]:
                expect["objects"][name][str(frame)] = bounds("|" + name)
        with io.open(os.path.join(work, "expect.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(expect, ensure_ascii=False))
    finally:
        maya.standalone.uninitialize()


# ================================================================ Unreal Engine の中: 読み込んで調べる
def unreal_part(work):
    import importlib.util
    import unreal
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), u"%s" % (detail,)))

    def finish():
        with io.open(os.path.join(work, "results.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(results, ensure_ascii=False))

    try:
        expect = json.load(io.open(os.path.join(work, "expect.json"), encoding="utf-8"))
        shot_path = expect["shot"]
        roots = expect["roots"]
        shot = json.load(io.open(shot_path, encoding="utf-8"))
        effects = dict((e["name"], e) for e in shot["effects"])
        models = dict(effects, **dict((o["name"], o) for o in shot["objects"]))      # エフェクトと、一緒に書き出したモデル
        spec = importlib.util.spec_from_file_location(
            "dfx_import", os.path.join(os.path.dirname(shot_path), "import_DFX_to_unreal.py"))
        imp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(imp)
        unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).new_level("/Game/VerifyMap")
        actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
        lib = unreal.MaterialEditingLibrary
        res = imp.import_shot(shot_path, open_sequence=False)
        root = "/Game/DummyEffectMaker/cut010"

        check(u"読み込み: エフェクトごとのジオメトリ キャッシュとアクタ、カメラ、警告なし",
              set(res["caches"]) == set(res["actors"]) == set(roots.values()) | set(["hero", "bg"])
              and "shotCam1" in res["cameras"] and not res["warnings"]
              and res["destination"] == root, "%s / %s" % (sorted(res["caches"]), res["warnings"]))
        check(u"読み込み: カメラ カットは作ったカメラ (persp ではない)", res.get("cut_camera") == "shotCam1",
              res.get("cut_camera"))
        check(u"読み込み: アセットの名前 (GC_ / MI_ / T_ / LS_) と親マテリアル 2 つ",
              all(unreal.EditorAssetLibrary.does_asset_exist(p) for p in (
                  root + "/GC_" + roots["nuke"], root + "/LS_cut010", root + "/T_dfx_fog_card_v2",
                  "/Game/DummyEffectMaker/M_DummyEffect", "/Game/DummyEffectMaker/M_DummyEffectOpaque")))

        # マテリアルの枠: 全部の枠に、JSON のマテリアルが入る (親マテリアルのままの枠が無い)
        bad = []
        for name, cache in res["caches"].items():
            slots = [str(s) for s in cache.get_editor_property("material_slot_names")]
            assigned = [m.get_name() for m in cache.get_editor_property("materials")]
            wanted = set("MI_" + imp.asset_name(m["name"]) for m in models[name]["model"]["materials"])
            if len(slots) != len(assigned) or not set(assigned) <= wanted or set(assigned) != wanted:
                bad.append((name, slots, assigned))
        check(u"マテリアル: 全部の枠に、対応するマテリアルが入る (名前なしの枠は既定のマテリアル)", not bad, bad[:1])
        rain_slots = [str(s) for s in res["caches"][roots["rain"]].get_editor_property("material_slot_names")]
        check(u"マテリアル: 雨 (インスタンス 20 個・マテリアル 1 つ) は、枠が 1 つにまとまる", rain_slots == [imp.NO_FACE_SET],
              rain_slots)

        def instance(material):
            return unreal.load_asset("%s/MI_%s" % (root, imp.asset_name(material)))

        mats = dict((m["name"], m) for e in effects.values() if e.get("model") for m in e["model"]["materials"])
        parents = dict((name, instance(name).get_editor_property("parent").get_name()) for name in mats)
        check(u"マテリアル: ずっと不透明な物は不透明の親、ほかは半透明の親",
              all(parents[n] == ("M_DummyEffectOpaque" if mats[n]["opaque"] else "M_DummyEffect") for n in mats)
              and "M_DummyEffectOpaque" in parents.values() and "M_DummyEffect" in parents.values(),
              sorted(set(parents.values())))
        fire = [n for n in mats if "_fire_" in n][0]
        mi = instance(fire)
        color = lib.get_material_instance_vector_parameter_value(mi, "Color")
        shade = lib.get_material_instance_vector_parameter_value(mi, "ShadeColor")
        want = mats[fire]["track"]
        check(u"マテリアル: 火球の色・ふちの色・塗り分け (アニメ調の 2 色)",
              abs(color.r - want["color"][0]) < 1e-4 and abs(color.b - want["color"][2]) < 1e-4
              and abs(shade.g - want["shade_color"][1]) < 1e-4
              and lib.get_material_instance_scalar_parameter_value(mi, "ShadeMix") == 1.0
              and abs(lib.get_material_instance_scalar_parameter_value(mi, "ToonStart") - 0.445) < 1e-4
              and abs(lib.get_material_instance_scalar_parameter_value(mi, "ToonEnd") - 0.455) < 1e-4,
              "%s %s" % (color, shade))
        card = sorted(n for n in mats if "_card_" in n)[0]
        mi = instance(card)
        texture = lib.get_material_instance_texture_parameter_value(mi, "Texture")
        check(u"マテリアル: 霧はテクスチャと不透明度",
              texture and texture.get_name() == "T_dfx_fog_card_v2"
              and abs(lib.get_material_instance_scalar_parameter_value(mi, "Opacity")
                      - mats[card]["track"]["opacity"]) < 1e-5, texture)
        layer = sorted(n for n in mats if "_layer_" in n)[0]
        texture = lib.get_material_instance_texture_parameter_value(instance(layer), "Texture")
        check(u"マテリアル: 地表の霧は焼いた絵 (128 × 128)",
              texture and texture.blueprint_get_size_x() == 128 and texture.blueprint_get_size_y() == 128, texture)

        # レベルシーケンス
        sequence = res["sequence"]
        fps = sequence.get_display_rate()
        check(u"シーケンス: 長さとフレームレート",
              sequence.get_playback_start() == START and sequence.get_playback_end() == END + 1
              and (fps.numerator, fps.denominator) == (24, 1),
              "%s-%s" % (sequence.get_playback_start(), sequence.get_playback_end()))
        kinds = [t.get_class().get_name() for b in sequence.get_bindings() for t in b.get_tracks()]
        check(u"シーケンス: ジオメトリ キャッシュ・マテリアル・カメラのトラックと、カメラ カット",
              kinds.count("MovieSceneGeometryCacheTrack") == len(roots) + 2
              and kinds.count("MovieSceneComponentMaterialTrack") == res["material_tracks"] > 0
              and "MovieScene3DTransformTrack" in kinds
              and [t.get_class().get_name() for t in sequence.get_tracks()] == ["MovieSceneCameraCutTrack"],
              sorted(set(kinds)))
        player = unreal.LevelSequenceEditorBlueprintLibrary
        player.open_level_sequence(sequence)
        boom = res["actors"][roots["nuke"]]
        component = boom.get_component_by_class(unreal.GeometryCacheComponent)
        camera = res["cameras"]["shotCam1"]
        cam_json = [c for c in shot["cameras"] if c["name"] == "shotCam1"][0]["track"]
        shock = [n for n in mats if "_shock_" in n][0]
        slots = [str(s) for s in res["caches"][roots["nuke"]].get_editor_property("material_slot_names")]
        shock_slot = slots.index(shock) if shock in slots else slots.index(imp.NO_FACE_SET)
        times, cams, opacities = [], [], []

        def ue_box(actor=boom):        # Maya の並び (x0, y0, z0, x1, y1, z1) に直した、今の大きさ
            o, e = actor.get_actor_bounds(False)
            return [o.x - e.x, o.z - e.z, o.y - e.y, o.x + e.x, o.z + e.z, o.y + e.y]

        def maya_box(frame, boxes=expect["bounds"]):
            # Unreal Engine のジオメトリ キャッシュの大きさは「今のフレームと次のフレームを合わせた箱」
            # (補間しても必ず収まるように。GeometryCacheTrackStreamable の UpdateBoundsData)
            a, b = boxes.get(str(frame)), boxes.get(str(frame + 1))
            if not a or not b:
                return a or b
            return [min(a[k], b[k]) for k in range(3)] + [max(a[k], b[k]) for k in (3, 4, 5)]
        worst, probe = (0.0, None), {}
        off = dict((name, 0.0) for name in expect["objects"])
        for frame in range(START, END + 1):
            player.set_current_time(frame)
            got, want = ue_box(), maya_box(frame)
            error = max(abs(g - w) for g, w in zip(got, want)) if want else 1e9
            probe[frame] = {"unreal": got, "maya": want}
            if error >= worst[0]:
                worst = (error, frame)
            for name, boxes in expect["objects"].items():
                off[name] = max([off[name]] + [abs(g - w) for g, w in zip(ue_box(res["actors"][name]),
                                                                          maya_box(frame, boxes))])
        with io.open(os.path.join(work, "probe.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(probe, indent=1))
        check(u"再生: 核爆発の大きさと位置が、全部のフレームで Maya と同じ (頂点から測った箱。ずれ 0.05 センチまで)",
              worst[0] < 0.05, u"一番ずれたフレーム %s: %.4f センチ %s" % (worst[1], worst[0], probe.get(worst[1])))
        check(u"モデルも一緒に: 動くモデル・動かないモデルの大きさと位置が、全部のフレームで Maya と同じ", max(off.values()) < 0.05, off)
        lengths = dict((n, res["caches"][n].get_editor_property("end_frame")
                        - res["caches"][n].get_editor_property("start_frame")) for n in ("hero", "bg"))
        looks = {}
        for name in ("hero", "bg"):
            c = res["caches"][name]
            for m in c.get_editor_property("materials"):
                color = lib.get_material_instance_vector_parameter_value(m, "Color")
                looks[m.get_name()] = (round(color.r, 3), round(color.g, 3), round(color.b, 3),
                                       lib.get_material_instance_scalar_parameter_value(m, "ShadeMix"),
                                       m.get_editor_property("parent").get_name())
        check(u"モデルも一緒に: 動かないモデルは 1 フレーム分だけ、色と陰のマテリアル (不透明)",
              lengths["bg"] < lengths["hero"] and looks == {
                  "MI_heroMatSG": (0.8, 0.1, 0.1, 1.0, "M_DummyEffectOpaque"),
                  "MI_wallMatSG": (0.2, 0.5, 0.2, 1.0, "M_DummyEffectOpaque"),
                  "MI_doorMatSG": (0.1, 0.2, 0.7, 1.0, "M_DummyEffectOpaque")}, "%s %s" % (lengths, looks))
        for frame in (START, START + 6, END):
            player.set_current_time(frame)
            index = frame - START
            times.append(abs(component.get_animation_time() - index / 24.0) < 1e-3)
            location = camera.get_actor_location()
            want_location = imp.to_unreal_point(cam_json["t"][index])
            focal = camera.get_cine_camera_component().current_focal_length
            cams.append(all(abs(a - w) < 0.01 for a, w in zip((location.x, location.y, location.z), want_location))
                        and abs(focal - cam_json["focal_length"][index]) < 1e-3)
            material = component.get_material(shock_slot)
            opacities.append(abs(material.get_scalar_parameter_value("Opacity")
                                 - mats[shock]["track"]["opacity"][index]) < 1e-4)
        check(u"再生: ジオメトリ キャッシュの時刻 (最後のフレームで頭に戻らない)", all(times), times)
        check(u"再生: カメラの位置と焦点距離が、JSON と同じ", all(cams), cams)
        check(u"再生: 衝撃波の不透明度のキー (マテリアルのトラック)", all(opacities), opacities)
        rotation = camera.get_actor_rotation()
        check(u"カメラ: 向き (Maya の回転 -12, 30, 0 → ピッチ -12・ヨー -120)",
              abs(rotation.pitch + 12.0) < 0.01 and abs(rotation.yaw + 120.0) < 0.01 and abs(rotation.roll) < 0.01,
              rotation)

        # もう一度読み込む (作り直し。増えない)
        player.close_level_sequence()
        again = imp.import_shot(shot_path, open_sequence=False)
        tagged = [a for a in actors.get_all_level_actors() if a.actor_has_tag(imp.ACTOR_TAG)]
        check(u"読み込み直し: アクタが増えない、シーケンスは同じアセットを作り直す",
              len(tagged) == len(roots) + 2 + len(shot["cameras"]) and not again["warnings"]
              and again["sequence"].get_path_name() == sequence.get_path_name()
              and len(again["sequence"].get_bindings()) == len(sequence.get_bindings()), len(tagged))
    except Exception:
        check(u"例外", False, traceback.format_exc())
    finish()


# ================================================================ 全体の進行
def main():
    if not os.path.isfile(UNREAL):
        print("SKIP: Unreal Engine が見つかりません (%s)。環境変数 DFX_UNREAL で場所を指定できます" % UNREAL)
        return 0
    if not os.path.isfile(MAYAPY):
        print("SKIP: mayapy が見つかりません (%s)。環境変数 DFX_MAYAPY で場所を指定できます" % MAYAPY)
        return 0
    work = tempfile.mkdtemp(prefix="dfx_unreal_")
    try:
        env = dict(os.environ, DFX_VERIFY_WORK=work, PYTHONIOENCODING="utf-8")
        print("1/2 Maya で書き出し ...")
        sys.stdout.flush()
        code = subprocess.call([MAYAPY, os.path.abspath(__file__)], env=dict(env, DFX_VERIFY_MODE="maya"))
        if code != 0 or not os.path.isfile(os.path.join(work, "expect.json")):
            print("[FAIL] Maya の書き出し (終了コード %s)" % code)
            return 1
        project = os.path.join(work, "DfxVerify")
        os.makedirs(project)
        uproject = os.path.join(project, "DfxVerify.uproject")
        with io.open(uproject, "w", encoding="utf-8") as f:
            f.write(json.dumps({"FileVersion": 3, "EngineAssociation": "", "Category": "", "Description": "",
                                "Plugins": [{"Name": name, "Enabled": True} for name in PLUGINS]}, indent=1))
        print("2/2 Unreal Engine で読み込み ...")
        sys.stdout.flush()
        log_path = os.path.join(work, "unreal.log")
        with io.open(log_path, "wb") as log:
            code = subprocess.call([UNREAL, uproject, "-ExecutePythonScript=" + os.path.abspath(__file__),
                                    "-unattended", "-nosplash", "-nopause", "-RenderOffscreen", "-stdout"],
                                   env=dict(env, DFX_VERIFY_MODE="unreal"), stdout=log, stderr=subprocess.STDOUT)
        results_path = os.path.join(work, "results.json")
        if not os.path.isfile(results_path):
            print("[FAIL] Unreal Engine の読み込み (結果のファイルができませんでした。終了コード %s)" % code)
            tail = io.open(log_path, encoding="utf-8", errors="replace").read().splitlines()[-30:]
            print(u"\n".join(tail))
            return 1
        results = json.load(io.open(results_path, encoding="utf-8"))
        fails = [r for r in results if not r[1]]
        for name, ok, detail in results:
            print(u"[%s] %s %s" % ("PASS" if ok else "FAIL", name, detail if not ok else ""))
        print("\nSUMMARY: %d passed, %d failed" % (len(results) - len(fails), len(fails)))
        return 1 if fails else 0
    finally:
        if os.environ.get("DFX_VERIFY_KEEP"):
            print("作業フォルダを残しました: %s" % work)
        else:
            for _ in range(20):      # Unreal Engine の子プロセスがログをつかんでいる間は消せないので、少し待つ
                shutil.rmtree(work, ignore_errors=True)
                if not os.path.isdir(work):
                    break
                time.sleep(1.0)


if MODE == "maya":
    maya_part(os.environ["DFX_VERIFY_WORK"])
elif MODE == "unreal":
    unreal_part(os.environ["DFX_VERIFY_WORK"])
elif __name__ == "__main__":
    sys.exit(main())
