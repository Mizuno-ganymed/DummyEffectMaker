# -*- coding: utf-8 -*-
"""Maya から書き出した HumanIK のキャラクターを、全部まとめてレベルシーケンスに読み込む (Unreal Engine 5.8 用)。

使い方 (どちらか):
    1. メニューの「ツール → Python スクリプトを実行...」で、書き出し先にあるこのファイルを選ぶ
    2. 出力ログの入力欄 (Cmd) から:
           py "D:/shots/cut010/import_hik_to_unreal.py"
       編集のしかたを変える時は、後ろに fk / layered / none を付ける:
           py "D:/shots/cut010/import_hik_to_unreal.py" layered

「骨の動きだけ」で書き出した時は、キャラクターごとに Unreal の完成モデル (スケルタル メッシュ) を選ぶ画面が出る。
選んだモデルは覚えていて、次からは初めから入っている。コマンドで決める時は、後ろに <キャラクター>=<アセット> を付ける (画面は出ない):
           py "D:/shots/cut010/import_hik_to_unreal.py" hero=/Game/Characters/Hero/SKM_Hero
    骨格が同じモデル → 動きをそのまま入れる。違うモデル → IK Retargeter を作って、体型に合わせて動きを移す

必要なプラグイン (どれも Unreal Engine に入っている): Python Editor Script Plugin、Sequencer Scripting、
Control Rig、Interchange (Interchange Editor・Interchange Framework)、IK Rig。
Dummy Effect Maker のエフェクトか、Alembic の動く BG も書き出した時は、Alembic Importer と Geometry Cache も。

できる物 (/Game/HIKCharacters/<書き出しフォルダの名前>/):
    <キャラクター>/              スケルタル メッシュ・スケルトン・マテリアル
    Background/<BG>/            動かない BG のスタティック メッシュ・マテリアル
    MovingBackground/<BG>/      動く BG (FBX) のスケルタル メッシュ・スケルトン・マテリアル
    LS_<フォルダの名前>          レベルシーケンス (キャラクター全員と、書き出したカメラ・BG・エフェクトがスポーナブルで入っている)
    LS_<フォルダの名前>_Anim/    そのシーケンスが使うアニメーション (Cache/ は、エフェクトと Alembic の動く BG のジオメトリ キャッシュ)

もう一度読み込むと、レベルシーケンスとアニメーションは _002, _003 ... と別に作る (Unreal で編集したシーケンスは変わらない)。
キャラクターと、FBX の BG のメッシュは共通で、新しい内容に置き換わる。
"""
from __future__ import print_function

import io
import json
import os
import re
import sys

try:
    import unreal
except ImportError:      # 計算の関数だけを Unreal の外で確かめる時
    unreal = None

FORMAT_VERSION = 5
PROXY_SUFFIX = "_hikProxy"       # maya_export.py と同じ
MANIFEST = "hik_characters.json"
CONTENT_ROOT = "/Game/HIKCharacters"
EDIT_MODES = ("fk", "layered", "none")
CACHE_IMPORTER = "import_DFX_to_unreal.py"      # 書き出し先の cache/ にある (Dummy Effect Maker の読み込みスクリプトと同じ物)
EXACT_COMPRESSION = "/Engine/Animation/DefaultRecorderBoneCompression"
BG_MATERIAL = "M_HIKBackground"                  # 動く BG のマテリアルの親 (ライティングあり)
TITLE = u"HumanIK → Unreal Engine"
REQUIRED = (("LevelSequenceEditorBlueprintLibrary", u"Sequencer Scripting"),
            ("MovieSceneSequenceExtensions", u"Sequencer Scripting"),
            ("ControlRigSequencerLibrary", u"Control Rig"),
            ("IKRetargeterController", u"IK Rig"),
            ("InterchangeGenericAssetsPipeline", u"Interchange Framework"))


class ImportError_(Exception):
    """使う人に見せるエラー。"""


# ================================================================ Unreal に依存しない計算
def read_manifest(path):
    if not os.path.isfile(path):
        raise ImportError_(u"%s がありません。Maya から書き出したフォルダの中の %s を実行してください"
                           % (path, os.path.basename(__file__)))
    with io.open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("format") != "hik_to_unreal":
        raise ImportError_(u"HumanIK の書き出しファイルではありません: %s" % path)
    if data.get("version", 0) > FORMAT_VERSION:
        raise ImportError_(u"新しい形式のファイルです。Maya から書き出し直した import_hik_to_unreal.py を使ってください")
    return data


def asset_name(text):
    return re.sub(r"[^0-9A-Za-z_]+", "_", text).strip("_") or "shot"


def frame_rate(fps):
    """fps → (分子, 分母)。23.976 などは 1001 で割る形にする。"""
    for base in (24, 30, 48, 60, 120):
        if abs(fps - base * 1000.0 / 1001.0) < 0.01:
            return base * 1000, 1001
    if abs(fps - round(fps)) < 1e-6:
        return int(round(fps)), 1
    return int(round(fps * 1000)), 1000


def free_name(base, exists):
    """exists(名前) が False になる名前。base, base_002, base_003 ..."""
    name, count = base, 2
    while exists(name):
        name = "%s_%03d" % (base, count)
        count += 1
    return name


def hik_chains(hik):
    """HumanIK の定義 {HIK の名前: ボーン} → リターゲットのチェーン [(名前, 最初のボーン, 最後のボーン)]。

    名前は Unreal の自動設定 (IK Rig の Auto Characterizer) に合わせる。
    """
    def run(names):
        return [hik[n] for n in names if n in hik]

    numbers = [""] + [str(i) for i in range(1, 10)]
    rows = [("Spine", run(["Spine" + n for n in numbers])), ("Neck", run(["Neck" + n for n in numbers])),
            ("Head", run(["Head"]))]
    for side in ("Left", "Right"):
        rows.append((side + "Clavicle", run([side + "Shoulder"])))
        for name, first, middle, last in (("Arm", "Arm", "ForeArm", "Hand"), ("Leg", "UpLeg", "Leg", "Foot")):
            limb = run([side + first, side + middle, side + last])
            rows.append((side + name, limb if len(limb) == 3 else []))
        rows.append((side + "Foot", run([side + "ToeBase"])))
        for finger in ("Thumb", "Index", "Middle", "Ring", "Pinky"):
            rows.append((side + finger, run(["%sHand%s%d" % (side, finger, i) for i in (1, 2, 3)])))
    return [(name, bones[0], bones[-1]) for name, bones in rows if bones]


def same_skeleton(source, target, hips, tolerance=0.5):
    """動きをそのまま入れられる骨格か。source / target は {ボーン: (親, 親から見た位置)}。

    親から見た位置はポーズ (T / A ポーズ) では変わらないので、骨の長さと軸の向きを比べられる。
    Hips とその上は、動きの方に位置が入っているので比べない。
    """
    above, bone = set(), hips
    while bone in source and bone not in above:
        above.add(bone)
        bone = source[bone][0]
    for bone, (parent, position) in source.items():
        if bone not in target or target[bone][0] != parent:
            return False
        if bone not in above and max(abs(a - b) for a, b in zip(position, target[bone][1])) > tolerance:
            return False
    return True


def chain_length(info, first, last):
    """first から last までのボーンの数。つながっていなければ 0。"""
    count, bone = 1, last
    while bone and bone != first:
        bone = info[bone][0] if bone in info else ""
        count += 1
    return count if bone else 0


def unwrap_angles(values):
    """角度 (度) の並びを、前の値とのちがいが 180 度以内になるように直す。"""
    result = []
    for value in values:
        if result:
            value -= 360.0 * round((value - result[-1]) / 360.0)
        result.append(value)
    return result


def parse_models(args):
    """["hero=/Game/A", ...] → {"hero": "/Game/A"}。"""
    return dict(a.split("=", 1) for a in args if "=" in a)


# ================================================================ FBX の読み込み
def _pipeline(skeleton=None, frames=None):
    """読み込みの設定 (Interchange)。skeleton が無ければメッシュだけ、あればそのスケルトンのアニメーションだけ。"""
    pipeline = unreal.InterchangeGenericAssetsPipeline()
    pipeline.set_editor_property("use_source_name_for_asset", True)
    pipeline.set_editor_property("asset_type_sub_folders", False)
    meshes = pipeline.get_editor_property("common_meshes_properties")
    meshes.set_editor_property("force_all_mesh_as_type", unreal.InterchangeForceMeshType.IFMT_SKELETAL_MESH)
    meshes.set_editor_property("import_lods", False)
    skeletal = pipeline.get_editor_property("common_skeletal_meshes_and_animations_properties")
    mesh = pipeline.get_editor_property("mesh_pipeline")
    mesh.set_editor_property("import_static_meshes", False)
    mesh.set_editor_property("combine_skeletal_meshes_behavior",
                             unreal.InterchangeCombineSkeletalMeshesBehavior.BY_SKELETON)
    mesh.set_editor_property("import_morph_targets", True)
    animation = pipeline.get_editor_property("animation_pipeline")
    if skeleton is None:
        animation.set_editor_property("import_animations", False)
        return pipeline
    skeletal.set_editor_property("import_only_animations", True)
    skeletal.set_editor_property("skeleton", skeleton)
    animation.set_editor_property("import_animations", True)
    animation.set_editor_property("import_bone_tracks", True)
    # FBX のタイムラインは Maya の再生範囲のままで、終わりの余分なフレームが入らない → 範囲を指定する
    animation.set_editor_property("animation_range", unreal.InterchangeAnimationRange.SET_RANGE)
    interval = unreal.Int32Interval()
    interval.set_editor_property("min", frames[0])
    interval.set_editor_property("max", frames[1])
    animation.set_editor_property("frame_import_range", interval)
    return pipeline


def _static_pipeline():
    """動かない BG の設定: 1 つのスタティック メッシュにまとめる (頂点は Maya のワールドの位置)。"""
    pipeline = unreal.InterchangeGenericAssetsPipeline()
    pipeline.set_editor_property("use_source_name_for_asset", True)
    pipeline.set_editor_property("asset_type_sub_folders", False)
    common = pipeline.get_editor_property("common_meshes_properties")
    common.set_editor_property("force_all_mesh_as_type", unreal.InterchangeForceMeshType.IFMT_STATIC_MESH)
    common.set_editor_property("bake_meshes", True)
    common.set_editor_property("import_lods", False)
    mesh = pipeline.get_editor_property("mesh_pipeline")
    mesh.set_editor_property("import_skeletal_meshes", False)
    mesh.set_editor_property("combine_static_meshes_behavior", unreal.InterchangeCombineStaticMeshesBehavior.ALL)
    mesh.set_editor_property("collision", False)
    mesh.set_editor_property("build_nanite", False)      # 半透明・両面のマテリアルでもそのまま映るように
    pipeline.get_editor_property("animation_pipeline").set_editor_property("import_animations", False)
    return pipeline


def _import(path, destination, pipeline, kind):
    manager = unreal.InterchangeManager.get_interchange_manager_scripted()
    params = unreal.ImportAssetParameters()
    params.is_automated = True
    params.replace_existing = True
    params.override_pipelines = [unreal.SoftObjectPath(pipeline.get_path_name())]
    imported = manager.import_asset(destination, unreal.InterchangeManager.create_source_data(path), params)
    if isinstance(imported, tuple):
        imported = imported[-1]
    return next((a for a in (imported or []) if isinstance(a, kind)), None)


def import_fbx(path, mesh_folder, animation_folder, frames):
    """FBX を読み込む。戻り値は (スケルタル メッシュ, アニメーション シーケンス)。

    メッシュとアニメーションを 2 回に分ける。一緒に読み込むと、2 回目からアニメーションが新しくならない。
    """
    mesh = _import(path, mesh_folder, _pipeline(), unreal.SkeletalMesh)
    if mesh is None:
        raise ImportError_(u"スケルタル メッシュを読み込めませんでした: %s" % path)
    skeleton = mesh.get_editor_property("skeleton")
    animation = _import(path, animation_folder, _pipeline(skeleton, frames), unreal.AnimSequence)
    if animation is None:
        raise ImportError_(u"アニメーションを読み込めませんでした: %s" % path)
    _save(mesh_folder, animation_folder)
    return mesh, animation


def _save(*folders):
    for folder in folders:
        unreal.EditorAssetLibrary.save_directory(folder, only_if_is_dirty=True, recursive=True)


# ================================================================ 完成モデルへ動きを移す
def skeleton_info(mesh):
    """{ボーン: (親, 親から見た位置)}。メッシュの基準のポーズから。仮のメッシュのノードも骨になるので、除く。"""
    component = unreal.new_object(unreal.SkeletalMeshComponent)
    component.set_skinned_asset_and_update(mesh)
    rig = unreal.IKRigController.get_controller(unreal.new_object(unreal.IKRigDefinition))
    rig.set_skeletal_mesh(mesh)
    names = [str(component.get_bone_name(i)) for i in range(component.get_num_bones())]
    names = [n for n in names if not n.endswith(PROXY_SUFFIX)]
    poses = dict((n, rig.get_ref_pose_transform_of_bone(n)) for n in names)
    result = {}
    for name in names:
        parent = str(component.get_parent_bone(name))
        position = poses[name].translation
        if parent in poses:
            position = poses[parent].inverse_transform_location(position)
        result[name] = (parent if parent in poses else "", (position.x, position.y, position.z))
    return result


def _create(path, cls, factory):
    folder, name = path.rsplit("/", 1)
    return unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, folder, cls, factory)


def _rig_from_names(path, mesh, hik, extra=()):
    """HumanIK の定義のボーンの名前で IK Rig を作る。extra は、1 本だけのチェーンにするボーン。"""
    asset = _create(path, unreal.IKRigDefinition, unreal.IKRigDefinitionFactory())
    rig = unreal.IKRigController.get_controller(asset)
    rig.set_skeletal_mesh(mesh)
    rig.set_retarget_root(hik["Hips"])
    for name, first, last in hik_chains(hik):
        rig.add_retarget_chain(name, first, last, "")
    for bone in extra:
        rig.add_retarget_chain("Bone_" + bone, bone, bone, "")
    return asset


def _extra_bones(source, target, hik):
    """HumanIK の定義に入っていなくて、両方のモデルに同じ名前であるボーン (あご・目・ねじり・揺れ物など)。"""
    covered = set()
    for _, first, last in hik_chains(hik):
        bone = last
        while bone and bone != first:
            covered.add(bone)
            bone = source[bone][0]
        covered.add(first)
    bone = hik["Hips"]
    while bone:
        covered.add(bone)
        bone = source[bone][0]
    return [b for b in source if b in target and b not in covered]


def make_retargeter(folder, name, source_mesh, target_mesh, hik, source_info, target_info):
    """IK Retargeter を用意する。すでにあれば、使う人が調整した物としてそのまま使う。戻り値は (アセット, 新しく作ったか)。"""
    library = unreal.EditorAssetLibrary
    target_name = str(target_mesh.get_name())
    path = "%s/RTG_%s_to_%s" % (folder, name, target_name)
    if library.does_asset_exist(path):
        return unreal.load_asset(path), False
    same_names = all(bone in target_info for _, first, last in hik_chains(hik) for bone in (first, last)) \
        and hik["Hips"] in target_info
    extra = _extra_bones(source_info, target_info, hik) if same_names else []
    for side in ("Source", "Target"):      # 前に途中で止まった時の残り
        if library.does_asset_exist("%s/IKR_%s_%s" % (folder, side, target_name)):
            library.delete_asset("%s/IKR_%s_%s" % (folder, side, target_name))
    target_path = "%s/IKR_Target_%s" % (folder, target_name)
    if same_names:
        target_rig = _rig_from_names(target_path, target_mesh, hik, extra)
    else:
        target_rig = _create(target_path, unreal.IKRigDefinition, unreal.IKRigDefinitionFactory())
        rig = unreal.IKRigController.get_controller(target_rig)
        rig.set_skeletal_mesh(target_mesh)
        if not rig.apply_auto_generated_retarget_definition():
            library.delete_asset(target_path)
            raise ImportError_(
                u"%s: %s の骨格を自動で見分けられません。Maya のダミーと骨の名前をそろえるか、Unreal で IK Retargeter を作って、"
                u"次の名前で置いてから読み込み直してください: %s (ソース: %s)"
                % (name, target_name, path, source_mesh.get_path_name().split(".")[0]))
    source_rig = _rig_from_names("%s/IKR_Source_%s" % (folder, target_name), source_mesh, hik, extra)

    retargeter = _create(path, unreal.IKRetargeter, unreal.IKRetargetFactory())
    control = unreal.IKRetargeterController.get_controller(retargeter)
    source, target = unreal.RetargetSourceOrTarget.SOURCE, unreal.RetargetSourceOrTarget.TARGET
    control.set_ik_rig(source, source_rig)
    control.set_ik_rig(target, target_rig)
    control.set_preview_mesh(source, source_mesh)
    control.set_preview_mesh(target, target_mesh)
    control.remove_all_ops()
    control.add_default_ops()
    control.auto_map_chains(unreal.AutoMapChainType.EXACT, True)
    # 基準のポーズをそろえる (完成モデルが A ポーズでもよい)。足は、床に平らなままにする
    control.auto_align_all_bones(target)
    rig = unreal.IKRigController.get_controller(target_rig)
    feet = [rig.get_retarget_chain_end_bone(side + part) for side in ("Left", "Right") for part in ("Leg", "Foot")]
    control.reset_retarget_pose(control.get_current_retarget_pose_name(target),
                                [b for b in feet if str(b) != "None"], target)
    for index in range(control.get_num_retarget_ops()):
        op = control.get_op_controller(index)
        if isinstance(op, unreal.IKRetargetPelvisMotionController):
            # 立ち位置 (水平) は Maya と同じ場所、高さは体型の比率に合わせる
            settings = op.get_settings()
            settings.set_editor_property("blend_to_source_translation", 1.0)
            settings.set_editor_property("blend_to_source_translation_weights", unreal.Vector(1.0, 1.0, 0.0))
            op.set_settings(settings)
        elif isinstance(op, unreal.IKRetargetFKChainsController):
            # 初めの設定は、長さの比で回転を混ぜる (体型が違うと、ひざ・ひじがずれる)。骨の数が同じなら 1 対 1 にする
            rigs = [unreal.IKRigController.get_controller(a) for a in (source_rig, target_rig)]
            settings = op.get_settings()
            chains = settings.get_editor_property("chains_to_retarget")
            changed = []
            for chain in chains:
                key = chain.get_editor_property("target_chain_name")
                counts = [chain_length(info, str(c.get_retarget_chain_start_bone(key)), str(c.get_retarget_chain_end_bone(key)))
                          for info, c in zip((source_info, target_info), rigs)]
                if counts[0] and counts[0] == counts[1]:
                    chain.set_editor_property("rotation_mode", unreal.FKChainRotationMode.ONE_TO_ONE)
                changed.append(chain)
            settings.set_editor_property("chains_to_retarget", changed)
            op.set_settings(settings)
        elif isinstance(op, unreal.IKRetargetRunIKRigController):
            control.set_retarget_op_enabled(index, False)      # IK の設定は作っていない
    return retargeter, True


def apply_to_model(item, folder, mesh_folder, animation_folder, frames, model):
    """骨の動きを完成モデル (model) に割り当てる。戻り値は (スケルタル メッシュ, アニメーション, 方法)。

    model が None なら、骨の形の仮のメッシュのまま。完成モデルとそのスケルトンは変えない。
    """
    name, hik = item["name"], item["hik"]
    path = os.path.join(folder, item["file"])
    source_mesh = _import(os.path.join(folder, item["reference"]), mesh_folder, _pipeline(), unreal.SkeletalMesh)
    if source_mesh is None:
        raise ImportError_(u"基準の骨格を読み込めませんでした: %s" % item["reference"])

    def animation(skeleton, destination):
        result = _import(path, destination, _pipeline(skeleton, frames), unreal.AnimSequence)
        if result is None:
            raise ImportError_(u"アニメーションを読み込めませんでした: %s" % path)
        return result

    source_skeleton = source_mesh.get_editor_property("skeleton")
    if model is None:
        result = source_mesh, animation(source_skeleton, animation_folder), "proxy"
    else:
        source_info, target_info = skeleton_info(source_mesh), skeleton_info(model)
        if same_skeleton(source_info, target_info, hik["Hips"]):
            result = model, animation(model.get_editor_property("skeleton"), animation_folder), "direct"
        else:
            moved = animation(source_skeleton, animation_folder + "/Source")
            retargeter, _ = make_retargeter(mesh_folder, name, source_mesh, model, hik, source_info, target_info)
            _save(mesh_folder)
            inputs = unreal.IKRetargetBatchOperationInputs()
            inputs.assets_to_retarget = [unreal.EditorAssetLibrary.find_asset_data(moved.get_path_name())]
            inputs.source_mesh, inputs.target_mesh = source_mesh, model
            inputs.ik_retarget_asset = retargeter
            inputs.suffix = "_" + str(model.get_name())
            inputs.target_path = animation_folder
            inputs.include_referenced_assets = False
            made = [a.get_asset() for a in unreal.IKRetargetBatchOperation.run_batch_retarget(inputs)]
            made = [a for a in made if isinstance(a, unreal.AnimSequence)]
            if not made:
                raise ImportError_(u"%s: %s に動きを移せませんでした" % (name, model.get_name()))
            result = model, made[0], "retarget"
    _save(mesh_folder, animation_folder)
    return result


def _remembered_path():
    return os.path.join(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_saved_dir()),
                        "HIKCharacters", "models.json")


def remembered_models():
    """前に選んだ完成モデル {キャラクター: アセットのパス}。プロジェクトの Saved に覚えておく。"""
    try:
        with io.open(_remembered_path(), encoding="utf-8") as f:
            return json.load(f)
    except (IOError, OSError, ValueError):
        return {}


def remember_models(models):
    data = dict(remembered_models(), **models)
    path = _remembered_path()
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(u"%s" % json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))


def load_model(path):
    asset = unreal.load_asset(path) if path else None
    if path and not isinstance(asset, unreal.SkeletalMesh):
        raise ImportError_(u"スケルタル メッシュがありません: %s" % path)
    return asset


def _assignment_object(names):
    """モデルを選ぶ画面に出すオブジェクト。キャラクターごとに 1 行 (model_00, model_01, ...)。"""
    rows = dict(("model_%02d" % i, unreal.uproperty(unreal.SkeletalMesh, meta=dict(
        Category=u"キャラクター → 完成モデル", DisplayName=name)))
                for i, name in reversed(list(enumerate(names))))      # 画面には、後に足した物から並ぶ
    holder = unreal.new_object(unreal.uclass()(type("HIKModelAssignment", (unreal.Object,), rows)))
    known = remembered_models()
    for i, name in enumerate(names):
        path = known.get(name)
        asset = unreal.load_asset(path) if path and unreal.EditorAssetLibrary.does_asset_exist(path) else None
        if isinstance(asset, unreal.SkeletalMesh):
            holder.set_editor_property("model_%02d" % i, asset)
    return holder


def ask_models(names):
    """完成モデルを選ぶ画面。戻り値は {キャラクター: アセットのパス ("" = 仮のメッシュのまま)}。キャンセルなら None。"""
    holder = _assignment_object(names)
    options = unreal.EditorDialogLibraryObjectDetailsViewOptions()
    options.show_object_name = False
    options.allow_resizing = True
    options.min_width, options.min_height = 560, 360
    if not unreal.EditorDialog.show_object_details_view(u"完成モデルを選ぶ (空のままなら骨の形の仮のメッシュ)", holder, options):
        return None
    chosen = [(name, holder.get_editor_property("model_%02d" % i)) for i, name in enumerate(names)]
    return dict((name, mesh.get_path_name().split(".")[0] if mesh else "") for name, mesh in chosen)


def fix_materials(mesh, materials, folder):
    """Standard Surface や Arnold のマテリアルは、FBX では色が付かずに黒くなる → Maya で調べた色とテクスチャを入れる。

    もうテクスチャが付いているマテリアル (Lambert など) と、使う人が差し替えたマテリアルは触らない。
    """
    library = unreal.MaterialEditingLibrary
    for slot in mesh.static_materials if isinstance(mesh, unreal.StaticMesh) else mesh.materials:
        material = slot.material_interface
        if not isinstance(material, unreal.MaterialInstanceConstant) or not material.get_path_name().startswith(folder + "/"):
            continue
        info = (materials or {}).get(str(material.get_name()))
        names = [str(n) for n in library.get_texture_parameter_names(material)]
        if not info or "DiffuseColorMap" not in names:
            continue
        if any(str(t.parameter_info.name) == "DiffuseColorMap" and t.parameter_value
               for t in material.get_editor_property("texture_parameter_values")):
            continue
        texture = None
        if info.get("texture") and os.path.isfile(info["texture"]):
            name = asset_name(os.path.splitext(os.path.basename(info["texture"]))[0])
            path = "%s/%s" % (folder, name)
            if unreal.EditorAssetLibrary.does_asset_exist(path):
                texture = unreal.load_asset(path)
            else:
                task = unreal.AssetImportTask()
                task.filename, task.destination_path, task.destination_name = info["texture"], folder, name
                task.automated = task.save = True
                unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
                texture = next(iter(unreal.load_asset(p) for p in task.imported_object_paths), None)
        if isinstance(texture, unreal.Texture):
            library.set_material_instance_texture_parameter_value(material, "DiffuseColorMap", texture)
            library.set_material_instance_scalar_parameter_value(material, "DiffuseColorMapWeight", 1.0)
        else:
            library.set_material_instance_vector_parameter_value(
                material, "DiffuseColor", unreal.LinearColor(*(list(info.get("color") or [0.5] * 3) + [1.0])))
        library.update_material_instance(material)
        unreal.EditorAssetLibrary.save_loaded_asset(material)


def show_both_sides(mesh, folder):
    """読み込んだマテリアルを両面にする (Maya のビューと同じく、壁や地面が裏からも見える)。"""
    for slot in mesh.static_materials if isinstance(mesh, unreal.StaticMesh) else mesh.materials:
        material = slot.material_interface
        if isinstance(material, unreal.MaterialInstanceConstant) and material.get_path_name().startswith(folder + "/"):
            overrides = material.get_editor_property("base_property_overrides")
            overrides.set_editor_property("override_two_sided", True)
            overrides.set_editor_property("two_sided", True)
            material.set_editor_property("base_property_overrides", overrides)
            unreal.MaterialEditingLibrary.update_material_instance(material)
            unreal.EditorAssetLibrary.save_loaded_asset(material)


# ================================================================ 動く BG とエフェクト (ジオメトリ キャッシュ)
def load_cache_importer(folder):
    """書き出し先にある Dummy Effect Maker の読み込みスクリプトを、部品として読み込む。"""
    import importlib.util
    path = os.path.join(folder, CACHE_IMPORTER)
    if not os.path.isfile(path):
        raise ImportError_(u"%s がありません。Maya から書き出したフォルダを、中身ごと使ってください" % path)
    spec = importlib.util.spec_from_file_location("hik_cache_importer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    missing = module.missing_plugins(unreal)
    if missing:
        raise ImportError_(u"エフェクトと Alembic の動く BG の読み込みに、次のプラグインが要ります: %s\n「編集 → プラグイン」で有効にして、"
                           u"エディタを再起動してください" % u"、".join(missing))
    return module


def lit_material(dfx, content_root):
    """動く BG のマテリアルの親: エフェクトの不透明の親を写して、ライティングありに直した物。すでにあれば使う。"""
    path = "%s/%s" % (content_root, BG_MATERIAL)
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.load_asset(path)
    source = dfx.ensure_parent_material(opaque=True).get_path_name().split(".")[0]
    material = unreal.EditorAssetLibrary.duplicate_asset(source, path)
    library = unreal.MaterialEditingLibrary
    material.set_editor_property("shading_model", unreal.MaterialShadingModel.MSM_DEFAULT_LIT)
    color = library.get_material_property_input_node(material, unreal.MaterialProperty.MP_EMISSIVE_COLOR)
    library.connect_material_property(color, "", unreal.MaterialProperty.MP_BASE_COLOR)
    for value, target in ((0.0, unreal.MaterialProperty.MP_EMISSIVE_COLOR), (0.8, unreal.MaterialProperty.MP_ROUGHNESS)):
        node = library.create_material_expression(material, unreal.MaterialExpressionConstant, 50, 200)
        node.set_editor_property("r", value)
        library.connect_material_property(node, "", target)
    library.recompile_material(material)
    unreal.EditorAssetLibrary.save_loaded_asset(material)
    return material


def import_cache(dfx, item, folder, destination, caches, parents, textures, start, lit):
    """Alembic 1 つを読み込んで、マテリアルを付ける。戻り値は (ジオメトリ キャッシュ, 枠 → マテリアル, マテリアル → 動き)。"""
    model = item["model"]
    path = os.path.join(folder, *model["file"].split("/"))
    if not os.path.isfile(path):
        raise ImportError_(u"Alembic がありません: %s" % path)
    first, last = model.get("frames") or caches["frames"]
    cache = dfx.import_cache(path, destination, "GC_" + asset_name(item["name"]), int(first), int(last), caches)
    by_name, tracks = {}, {}
    for material in model.get("materials", []):
        instance, track = dfx.make_material(material, destination, "MI_" + asset_name(material["name"]), parents,
                                            textures, folder, start)
        if lit:      # 陰はライトで付くので、ふちを暗くする塗り分けは使わない
            unreal.MaterialEditingLibrary.set_material_instance_scalar_parameter_value(instance, dfx.P_SHADE_MIX, 0.0)
            unreal.MaterialEditingLibrary.update_material_instance(instance)
            unreal.EditorAssetLibrary.save_loaded_asset(instance)
        by_name[material["name"]], tracks[material["name"]] = instance, track
    slots = dfx.assign_materials(cache, by_name, parents[0], caches.get("twin_suffix", "__dfx"),
                                 model.get("default_material"))
    return cache, slots, tracks


# ================================================================ レベルシーケンス
def _spawnable(sequence, name, actor_class, setup):
    """アクタを一時的に置いて setup(アクタ) で整え、スポーナブルとして入れる。戻り値はバインディング。"""
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = actors.spawn_actor_from_class(actor_class, unreal.Vector(0.0, 0.0, 0.0))
    try:
        actor.set_actor_label(name)
        setup(actor)
        binding = sequence.add_spawnable_from_instance(actor)
    finally:
        actors.destroy_actor(actor)
    binding.set_display_name(name)
    return binding


def add_background(sequence, name, mesh):
    """動かない BG を入れる。"""
    def setup(actor):
        actor.static_mesh_component.set_mobility(unreal.ComponentMobility.MOVABLE)
        actor.static_mesh_component.set_static_mesh(mesh)
    return _spawnable(sequence, name, unreal.StaticMeshActor, setup)


def add_cache(sequence, dfx, name, loaded, start, end, shadow):
    """ジオメトリ キャッシュを入れて、動きと、途中で変わる色・不透明度のトラックを付ける (sequence を開いておく)。"""
    cache, slots, tracks = loaded

    def setup(actor):
        component = actor.get_component_by_class(unreal.GeometryCacheComponent)
        component.set_geometry_cache(cache)
        for index, material in enumerate(cache.get_editor_property("materials")):
            component.set_material(index, material)
        component.set_editor_property("looping", False)
        component.set_cast_shadow(shadow)

    binding = _spawnable(sequence, name, unreal.GeometryCacheActor, setup)
    section = binding.add_track(unreal.MovieSceneGeometryCacheTrack).add_section()
    params = section.get_editor_property("params")
    params.set_editor_property("geometry_cache_asset", cache)
    section.set_editor_property("params", params)
    section.set_range(start, end + 1)
    if any(dfx.track_varies(tracks[key], k) for key in set(slots.values())
           for k in ("color", "shade_color", "opacity", "uv_repeat", "uv_offset")):
        # 色のトラックはコンポーネントの物。シーケンサーが出した実物から取る (カメラの焦点距離と同じ)
        editor = unreal.LevelSequenceEditorBlueprintLibrary
        editor.refresh_current_level_sequence()
        go_to_frame(start)
        spawned = editor.get_bound_objects(sequence.get_binding_id(binding))
        if not spawned:
            raise ImportError_(u"%s: 色と不透明度の動きを付けられませんでした" % name)
        dfx.add_material_tracks(sequence, spawned[0], slots, tracks, start, end)
        for child in sequence.get_bindings():
            # 今足した物 = 色のトラックだけを持つ物。自分自身を親にするとエディタが落ちるので、確かめてから付ける
            if child.find_tracks_by_exact_type(unreal.MovieSceneComponentMaterialTrack) \
                    and not child.find_tracks_by_exact_type(unreal.MovieSceneGeometryCacheTrack) \
                    and not child.get_parent().is_valid():
                child.set_parent(binding)
    return binding


def _editor_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def make_sequence(destination, name, start, end, fps):
    sequence = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, destination, unreal.LevelSequence, unreal.LevelSequenceFactoryNew())
    if sequence is None:
        raise ImportError_(u"レベルシーケンスを作れませんでした: %s/%s" % (destination, name))
    num, den = frame_rate(fps)
    sequence.set_display_rate(unreal.FrameRate(num, den))
    sequence.set_playback_start(start)
    sequence.set_playback_end(end + 1)
    seconds = den / float(num)
    sequence.set_work_range_start((start - 10) * seconds)
    sequence.set_work_range_end((end + 11) * seconds)
    sequence.set_view_range_start((start - 5) * seconds)
    sequence.set_view_range_end((end + 6) * seconds)
    return sequence


def add_character(sequence, name, mesh, animation, start, end):
    """キャラクターをスポーナブルで入れて、アニメーションのトラックを付ける。戻り値はバインディング。"""
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = actors.spawn_actor_from_class(unreal.SkeletalMeshActor, unreal.Vector(0.0, 0.0, 0.0))
    try:
        actor.set_actor_label(name)
        actor.skeletal_mesh_component.set_skinned_asset_and_update(mesh)
        # カメラに映っていない間も、いつもポーズを更新する
        actor.skeletal_mesh_component.set_editor_property(
            "visibility_based_anim_tick_option",
            unreal.VisibilityBasedAnimTickOption.ALWAYS_TICK_POSE_AND_REFRESH_BONES)
        binding = sequence.add_spawnable_from_instance(actor)
    finally:
        actors.destroy_actor(actor)
    binding.set_display_name(name)
    track = binding.add_track(unreal.MovieSceneSkeletalAnimationTrack)
    section = track.add_section()
    params = section.get_editor_property("params")
    params.set_editor_property("animation", animation)
    section.set_editor_property("params", params)
    section.set_range(start, end + 2)      # 再生範囲の次のフレームまで (FK へのベイクが end + 1 も見る)
    return binding


def _add_keys(channel, start, values):
    """毎フレームのキーを打つ。ずっと同じ値なら 1 つだけ。"""
    if max(values) - min(values) < 1e-5:
        values = values[:1]
    for i, value in enumerate(values):
        channel.add_key(unreal.FrameNumber(start + i), value, 0.0, unreal.MovieSceneTimeUnit.DISPLAY_RATE,
                        unreal.MovieSceneKeyInterpolation.LINEAR)


def add_camera(sequence, camera, start, end):
    """カメラをスポーナブルで入れて、位置・向き・焦点距離のキーを打つ (sequence をシーケンサーで開いておく)。戻り値はバインディング。"""
    def vector(v):      # Y が上の右手系 → Unreal (Z が上の左手系)
        return unreal.Vector(v[0], v[2], v[1])

    turns = [unreal.MathLibrary.make_rot_from_xz(vector(f), vector(u)) for f, u in zip(camera["forward"], camera["up"])]
    places = [vector(p) for p in camera["position"]]
    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    actor = actors.spawn_actor_from_class(unreal.CineCameraActor, places[0])
    try:
        actor.set_actor_label(camera["name"])
        actor.set_actor_location_and_rotation(places[0], turns[0], False, False)
        component = actor.get_cine_camera_component()
        filmback = component.get_editor_property("filmback")
        filmback.set_editor_property("sensor_width", camera["sensor"][0])
        filmback.set_editor_property("sensor_height", camera["sensor"][1])
        component.set_editor_property("filmback", filmback)
        lens = component.get_editor_property("lens_settings")      # 焦点距離が範囲で切られないように広げる
        lens.set_editor_property("min_focal_length", 1.0)
        lens.set_editor_property("max_focal_length", 10000.0)
        component.set_editor_property("lens_settings", lens)
        focus = component.get_editor_property("focus_settings")      # Maya のビューと同じく、ぼかさない
        focus.set_editor_property("focus_method", unreal.CameraFocusMethod.DISABLE)
        component.set_editor_property("focus_settings", focus)
        component.set_editor_property("current_focal_length", camera["focal"][0])
        if camera["near"] < 10.0:      # Unreal の既定 (10 cm) より手前まで写す
            component.set_editor_property("override_custom_near_clipping_plane", True)
            component.set_editor_property("custom_near_clipping_plane", max(camera["near"], 0.1))
        binding = sequence.add_spawnable_from_instance(actor)
    finally:
        actors.destroy_actor(actor)
    binding.set_display_name(camera["name"])
    for track in binding.find_tracks_by_exact_type(unreal.MovieScene3DTransformTrack):
        binding.remove_track(track)
    section = binding.add_track(unreal.MovieScene3DTransformTrack).add_section()
    section.set_range(start, end + 1)
    columns = [[p.x for p in places], [p.y for p in places], [p.z for p in places]]
    columns += [unwrap_angles([getattr(t, axis) for t in turns]) for axis in ("roll", "pitch", "yaw")]
    for channel, values in zip(section.get_all_channels()[:6], columns):
        _add_keys(channel, start, values)
    # 焦点距離はコンポーネントの物。ひな型からは取れないので、シーケンサーが出した実物から取る
    editor = unreal.LevelSequenceEditorBlueprintLibrary
    editor.refresh_current_level_sequence()
    go_to_frame(start)
    spawned = editor.get_bound_objects(sequence.get_binding_id(binding))
    if not spawned:
        raise ImportError_(u"カメラを作れませんでした: %s" % camera["name"])
    child = sequence.add_possessable(spawned[0].get_cine_camera_component())
    child.set_parent(binding)
    track = child.add_track(unreal.MovieSceneFloatTrack)
    track.set_property_name_and_path("CurrentFocalLength", "CurrentFocalLength")
    section = track.add_section()
    section.set_range(start, end + 1)
    _add_keys(section.get_all_channels()[0], start, camera["focal"])
    return binding


def add_camera_cut(sequence, binding, start, end):
    section = sequence.add_track(unreal.MovieSceneCameraCutTrack).add_section()
    section.set_range(start, end + 1)
    section.set_camera_binding_id(sequence.get_binding_id(binding))


def go_to_frame(frame):
    """開いているシーケンスの時刻を変えて、すぐに反映する。"""
    editor = unreal.LevelSequenceEditorBlueprintLibrary
    params = unreal.MovieSceneSequencePlaybackParams()
    params.set_editor_property("frame", unreal.FrameTime(unreal.FrameNumber(int(frame))))
    params.set_editor_property("position_type", unreal.MovieScenePositionType.FRAME)
    params.set_editor_property("update_method", unreal.UpdatePositionMethod.JUMP)
    editor.set_global_position(params)
    editor.force_update()


def add_edit_rig(sequence, binding, mode):
    """FK Control Rig を付ける。fk = 動きを全部キーにする、layered = 元の動きの上に重ねる調整用。"""
    library = unreal.ControlRigSequencerLibrary
    world = _editor_world()
    rig = unreal.FKControlRig.static_class()
    if mode == "fk":
        options = unreal.AnimSeqExportOption()
        return bool(library.bake_to_control_rig(world, sequence, rig, options, False, 0.001, binding, True))
    return library.find_or_create_control_rig_track(world, sequence, rig, binding, True) is not None


# ================================================================ 全体
def import_characters(manifest_path, edit_mode=None, content_root=CONTENT_ROOT, models=None):
    """全部のキャラクターを読み込む。戻り値は結果の dict (sequence・characters・warnings)。

    models  「骨の動きだけ」の時の完成モデル {キャラクター: スケルタル メッシュのアセットのパス}
    """
    if unreal is None:
        raise ImportError_(u"Unreal Engine のエディタの中で動かしてください")
    missing = sorted(set(label for attribute, label in REQUIRED if not hasattr(unreal, attribute)))
    if missing:
        raise ImportError_(u"プラグインが有効になっていません: %s\n「編集 → プラグイン」で有効にして、エディタを再起動してください"
                           % u"、".join(missing))
    data = read_manifest(manifest_path)
    mode = edit_mode or data.get("edit_mode", "fk")
    if mode not in EDIT_MODES:
        raise ImportError_(u"編集のしかたが正しくありません: %s (fk / layered / none)" % mode)
    folder = os.path.dirname(os.path.abspath(manifest_path))
    shot = asset_name(os.path.basename(folder))
    destination = "%s/%s" % (content_root, shot)
    start, end = int(data["time"]["start"]), int(data["time"]["end"])
    characters = data["characters"]
    models = models or {}
    unknown = sorted(set(models) - set(c["name"] for c in characters))
    if unknown:
        raise ImportError_(u"キャラクターがありません: %s (あるのは %s)"
                           % (u", ".join(unknown), u", ".join(c["name"] for c in characters)))
    if data.get("content") == "anim":
        targets = dict((name, load_model(path)) for name, path in models.items())
    elif models:
        raise ImportError_(u"メッシュも書き出したファイルです。完成モデルに割り当てるには、Maya で「骨の動きだけ」を選んで書き出してください")
    result = {"sequence": None, "destination": destination, "characters": {}, "warnings": [], "mode": mode, "methods": {}, "cameras": {},
              "backgrounds": {}, "effects": {}}
    backgrounds, effects, caches = data.get("backgrounds") or [], data.get("effects") or [], data.get("caches")
    cache_folder = os.path.join(folder, caches["base"]) if caches else None
    dfx = load_cache_importer(cache_folder) if caches else None
    errors = (ImportError_, dfx.ImportError_) if dfx else ImportError_
    with unreal.ScopedSlowTask(len(characters) * 2 + 1 + len(backgrounds) * 2 + len(effects), u"HumanIK のキャラクターを読み込み中") as task:
        task.make_dialog(False)
        assets = unreal.EditorAssetLibrary
        sequence_name = free_name("LS_" + shot, lambda n: assets.does_asset_exist("%s/%s" % (destination, n))
                                  or assets.does_directory_exist("%s/%s_Anim" % (destination, n)))
        animation_folder = "%s/%s_Anim" % (destination, sequence_name)
        frames = (start, end + int(data["time"].get("tail", 0)))
        loaded = []
        for item in characters:
            name = item["name"]
            task.enter_progress_frame(1, u"FBX: %s" % name)
            path = os.path.join(folder, item["file"])
            if not os.path.isfile(path):
                result["warnings"].append(u"%s: FBX がありません" % item["file"])
                continue
            mesh_folder = "%s/%s" % (destination, name)
            try:
                if data.get("content") == "anim":
                    mesh, animation, method = apply_to_model(item, folder, mesh_folder, animation_folder, frames,
                                                             targets.get(name))
                else:
                    mesh, animation = import_fbx(path, mesh_folder, animation_folder, frames)
                    fix_materials(mesh, item.get("materials"), mesh_folder)
                    method = "mesh"
            except ImportError_ as e:      # 1 体だめでも、ほかのキャラクターは読み込む
                result["warnings"].append(u"%s" % e)
                continue
            result["methods"][name] = method
            loaded.append((name, mesh, animation))
        moving = []
        for item in [b for b in backgrounds if b.get("rig")]:      # 動く BG (FBX): キャラクターと同じように入れる
            name = item["name"]
            task.enter_progress_frame(1, u"BG: %s" % name)
            place = "%s/MovingBackground/%s" % (destination, name)
            try:
                mesh, animation = import_fbx(os.path.join(folder, *item["file"].split("/")), place,
                                             animation_folder + "/MovingBackground", frames)
            except ImportError_ as e:
                result["warnings"].append(u"%s: %s" % (name, e))
                continue
            # 既定の圧縮は、大きい物だと端が 1 ミリほどずれる。骨は少ないので、劣化の無い設定にする
            exact = unreal.load_asset(EXACT_COMPRESSION)
            if exact:
                animation.set_editor_property("bone_compression_settings", exact)
                unreal.EditorAssetLibrary.save_loaded_asset(animation)
            fix_materials(mesh, item.get("materials"), place)
            show_both_sides(mesh, place)
            moving.append((name, mesh, animation))
        if not loaded:
            raise ImportError_(u"読み込めたキャラクターがありません\n" + u"\n".join(result["warnings"]))
        task.enter_progress_frame(1, u"レベルシーケンス")
        sequence = make_sequence(destination, sequence_name, start, end, float(data["time"]["fps"]))
        result["sequence"] = sequence
        bindings = [(name, mesh, animation, add_character(sequence, name, mesh, animation, start, end))
                    for name, mesh, animation in loaded + moving]
        # ベイクは、シーケンサーで開いているシーケンスに対して行われる (スポーナブルが出ている必要もある)
        editor = unreal.LevelSequenceEditorBlueprintLibrary
        editor.open_level_sequence(sequence)
        go_to_frame(start)
        for camera in data.get("cameras") or []:
            binding = add_camera(sequence, camera, start, end)
            if not result["cameras"]:      # 初めの 1 台を、カメラ カットにする
                add_camera_cut(sequence, binding, start, end)
            result["cameras"][camera["name"]] = binding
        for index, (name, mesh, animation, binding) in enumerate(bindings):
            task.enter_progress_frame(1, u"編集用のリグ: %s" % name)
            if mode != "none" and not add_edit_rig(sequence, binding, mode):
                result["warnings"].append(u"%s: 編集用のリグを作れませんでした (動きはアニメーションのトラックに入っています)" % name)
            if index < len(loaded):
                result["characters"][name] = {"mesh": mesh, "animation": animation, "binding": binding}
            else:
                result["backgrounds"][name] = {"asset": mesh, "animation": animation, "binding": binding}
        # BG とエフェクトは、リグを作った後に入れる (ベイクが全フレームを再生するので、先に入れると遅くなる)
        textures = {}
        for item, effect in [(b, False) for b in backgrounds if not b.get("rig")] + [(e, True) for e in effects]:
            name = item["name"]
            task.enter_progress_frame(1, u"%s: %s" % (u"エフェクト" if effect else u"BG", name))
            try:
                if "model" in item:
                    opaque = dfx.ensure_parent_material(opaque=True) if effect else lit_material(dfx, content_root)
                    place = "%s/Cache/%s" % (animation_folder, "Effects" if effect else "Background")
                    asset = import_cache(dfx, item, cache_folder, place, caches, (dfx.ensure_parent_material(), opaque),
                                         textures.setdefault(place, {}), start, not effect)
                    binding = add_cache(sequence, dfx, name, asset, start, end, not effect)
                    asset = asset[0]
                else:
                    place = "%s/Background/%s" % (destination, name)
                    asset = _import(os.path.join(folder, *item["file"].split("/")), place, _static_pipeline(), unreal.StaticMesh)
                    if asset is None:
                        raise ImportError_(u"スタティック メッシュを読み込めませんでした: %s" % item["file"])
                    fix_materials(asset, item.get("materials"), place)
                    show_both_sides(asset, place)
                    _save(place)
                    binding = add_background(sequence, name, asset)
            except errors as e:      # 1 つだめでも、ほかは読み込む
                result["warnings"].append(u"%s: %s" % (name, e))
                continue
            result["effects" if effect else "backgrounds"][name] = {"asset": asset, "binding": binding}
        editor.refresh_current_level_sequence()
        go_to_frame(start)
        unreal.EditorAssetLibrary.save_loaded_asset(sequence)
    for text in result["warnings"]:
        unreal.log_warning(u"[HIK → Unreal] %s" % text)
    unreal.log(u"[HIK → Unreal] %d 体を読み込みました → %s" % (len(result["characters"]), sequence.get_path_name()))
    return result


def _message(text):
    unreal.EditorDialog.show_message(TITLE, text, unreal.AppMsgType.OK)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    mode = next((a for a in args if a in EDIT_MODES), None)
    manifest = next((a for a in args if a.lower().endswith(".json")), None)
    if manifest is None:
        manifest = os.path.join(os.path.dirname(os.path.abspath(__file__)), MANIFEST)
    try:
        data = read_manifest(manifest)
        models = parse_models(args)
        if data.get("content") == "anim" and not models:
            models = ask_models([c["name"] for c in data["characters"]])
            if models is None:
                return None
        for path in models.values():
            load_model(path)
        if models:
            remember_models(models)
        result = import_characters(manifest, mode, models=models)
    except ImportError_ as e:
        _message(u"%s" % e)
        return None
    except Exception as e:
        _message(u"読み込みの途中でエラーになりました (くわしくは出力ログ)。\n%s" % e)
        raise
    lines = [u"キャラクター %d 体%sを読み込みました" % (
                 len(result["characters"]), u"".join(text % len(result[key]) for key, text in (
                     ("cameras", u"・カメラ %d 台"), ("backgrounds", u"・BG %d 個"), ("effects", u"・エフェクト %d 個"))
                     if result[key])),
             u"レベルシーケンス: %s" % result["sequence"].get_path_name().split(".")[0]]
    labels = {"direct": u"動きをそのまま割り当て", "retarget": u"体型に合わせて動きを変換", "proxy": u"モデル未指定 (仮のメッシュ)"}
    lines += [u"%s: %s" % (name, labels[method]) for name, method in sorted(result["methods"].items()) if method in labels]
    if result["warnings"]:
        lines += [u"", u"注意:"] + result["warnings"]
    _message(u"\n".join(lines))
    return result


if __name__ == "__main__":
    main()
