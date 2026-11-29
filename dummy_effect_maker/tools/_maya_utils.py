# -*- coding: utf-8 -*-
"""Maya 用ツールの共通処理。

ファイル名が "_" で始まるのでツールとしては登録されない。
maya.cmds を import するため、ツール側では run() の中で import すること
(スタンドアロンでもツール一覧の読み込み自体は成功させるため)。
"""
from __future__ import absolute_import

import os

from maya import cmds

from ..core import ToolError
from ..core import settings

# このツール群が作ったノードに付ける目印。一括削除に使う
TAG_ATTR = "dfxDummy"


def tag(*nodes):
    for node in nodes:
        if not cmds.attributeQuery(TAG_ATTR, node=node, exists=True):
            cmds.addAttr(node, longName=TAG_ATTR, attributeType="bool",
                         defaultValue=True)


def list_tagged():
    return cmds.ls("*." + TAG_ATTR, objectsOnly=True, recursive=True,
                   long=True) or []


def lock_transform(node):
    """移動・回転・スケールをロックし、チャンネルボックスからも隠す。"""
    for attr in ("t", "r", "s"):
        for axis in "xyz":
            plug = "%s.%s%s" % (node, attr, axis)
            cmds.setAttr(plug, lock=True)
            cmds.setAttr(plug, keyable=False, channelBox=False)


# ------------------------------------------------- 作成後に調整できるエフェクト
# エフェクトのルートには種類 (EFFECT_TYPE_ATTR)、パラメータ (PARAM_PREFIX + 名前)、
# 自分が作ったノード (OWNED_ATTR へのメッセージ接続) を持たせる。
# パラメータはチャンネルボックスで編集でき、作り直しはルートの値から行う。
EFFECT_TYPE_ATTR = "dfxEffectType"
OWNED_ATTR = "dfxOwned"
PARAM_PREFIX = "dfx_"
REBUILD_SUFFIX = u" (更新)"


PERCENT_SUFFIX = "_pct"


def percent_attr(param):
    """0〜1 の割合を 0〜100 で見せるアトリビュートの名前 (dfx_<名前>_pct)。

    割合のパラメータは 2 つのアトリビュートを持つ:
        dfx_<名前>_pct  0〜100。チャンネルボックス・アトリビュートエディタ・キーはこちら
        dfx_<名前>      0〜1。_pct の 1/100 (unitConversion でつながる。隠してある)
    エクスプレッションやシェーダーは今までどおり dfx_<名前> (0〜1) を読む。
    _pct が無いルートは古い版で作った物 (dfx_<名前> を直接 0〜1 で使う)。
    """
    return PARAM_PREFIX + param.name + PERCENT_SUFFIX


def _has_percent(node, param):
    return param.percent and cmds.attributeQuery(percent_attr(param), node=node, exists=True)


def param_plug(node, param):
    """値を読み書き・キーを打つプラグ (割合は 0〜100 の方)。"""
    if _has_percent(node, param):
        return "%s.%s" % (node, percent_attr(param))
    return "%s.%s%s" % (node, PARAM_PREFIX, param.name)


def mark_effect_root(node, effect_type):
    cmds.addAttr(node, longName=EFFECT_TYPE_ATTR, dataType="string")
    cmds.setAttr(node + "." + EFFECT_TYPE_ATTR, effect_type, type="string")
    cmds.addAttr(node, longName=OWNED_ATTR, attributeType="message",
                 multi=True, indexMatters=False)


def add_param_attrs(node, params, values, live_names):
    """params をアトリビュートとして node に追加し、values を設定する。

    live_names に含まれるものはキー設定可能 (変更が即反映される前提)、
    それ以外はチャンネルボックス表示のみで、表示名に「(更新)」を付ける。
    """
    for p in params:
        live = p.name in live_names
        long_name = PARAM_PREFIX + p.name
        nice = p.label if live else p.label + REBUILD_SUFFIX
        plug = param_plug(node, p)
        value = values[p.name]
        if p.kind == "color":
            cmds.addAttr(node, longName=long_name, niceName=nice,
                         attributeType="float3", usedAsColor=True)
            for c in "RGB":
                cmds.addAttr(node, longName=long_name + c, niceName=nice + " " + c,
                             attributeType="float", parent=long_name)
            cmds.setAttr(plug, *value, type="float3")
            for c in "RGB":
                _show_in_channel_box(plug + c, live)
            continue

        if p.percent:
            _add_percent_attrs(node, p, nice, value, live)
            continue

        kw = {}
        if p.kind in ("int", "float"):
            kw["attributeType"] = "long" if p.kind == "int" else "double"
            if p.minimum is not None:
                kw["minValue"] = p.minimum
            if p.maximum is not None:
                kw["maxValue"] = p.maximum
        elif p.kind == "bool":
            kw["attributeType"] = "bool"
        elif p.kind == "choice":
            kw["attributeType"] = "enum"
            kw["enumName"] = ":".join(p.choices)
        else:  # str
            kw["dataType"] = "string"
        cmds.addAttr(node, longName=long_name, niceName=nice, **kw)

        if p.kind == "choice":
            cmds.setAttr(plug, p.choices.index(value))
        elif p.kind in ("str", "file"):
            cmds.setAttr(plug, value, type="string")
        else:
            cmds.setAttr(plug, value)
        if p.kind not in ("str", "file"):
            _show_in_channel_box(plug, live)


def _add_percent_attrs(node, p, nice, value, live):
    """割合: 見せる dfx_<名前>_pct (0〜100) と、計算が読む dfx_<名前> (0〜1。_pct の 1/100)。"""
    inner = PARAM_PREFIX + p.name
    cmds.addAttr(node, longName=inner, niceName=nice + u" (0-1)", attributeType="double",
                 minValue=p.minimum, maxValue=p.maximum)
    shown = percent_attr(p)
    if cmds.attributeQuery(shown, node=node, exists=True):   # 0〜1 の方だけ消えていた
        cmds.deleteAttr(node, attribute=shown)
    cmds.addAttr(node, longName=shown, niceName=nice, attributeType="double",
                 minValue=p.display_minimum, maxValue=p.display_maximum)
    cmds.setAttr("%s.%s" % (node, shown), p.to_display(value))
    conv = cmds.createNode("unitConversion", name="%s_%s" % (node.split("|")[-1], shown))
    cmds.setAttr(conv + ".conversionFactor", 1.0 / p.scale)
    cmds.connectAttr("%s.%s" % (node, shown), conv + ".input")
    cmds.connectAttr(conv + ".output", "%s.%s" % (node, inner))
    _show_in_channel_box("%s.%s" % (node, shown), live)


def _show_in_channel_box(plug, keyable):
    if keyable:
        cmds.setAttr(plug, keyable=True)
    else:
        cmds.setAttr(plug, keyable=False, channelBox=True)


def read_param_values(node, params):
    """add_param_attrs で保存した値を {name: value} で返す。

    アトリビュートが無いもの (後から追加されたパラメータ) は既定値を使う。
    """
    values = {}
    for p in params:
        plug = param_plug(node, p)
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            values[p.name] = p.default
            continue
        if p.kind == "color":
            value = cmds.getAttr(plug)[0]
        elif p.kind == "choice":
            value = cmds.getAttr(plug, asString=True)
        elif p.kind in ("str", "file"):
            value = cmds.getAttr(plug) or ""
        elif _has_percent(node, p):
            value = p.from_display(cmds.getAttr(plug))
        else:
            value = cmds.getAttr(plug)
        values[p.name] = p.coerce(value)
    return values


def write_param_values(node, params, values, skip=()):
    """values の値を node のアトリビュートに書き込む (add_param_attrs の逆)。

    values に無いもの、skip に含まれるもの、アトリビュートが無いものは触らない。
    """
    for p in params:
        if p.name not in values or p.name in skip:
            continue
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        plug = param_plug(node, p)
        value = values[p.name]
        if p.kind == "color":
            cmds.setAttr(plug, *value, type="float3")
        elif p.kind == "choice":
            cmds.setAttr(plug, p.choices.index(value))
        elif p.kind in ("str", "file"):
            cmds.setAttr(plug, value, type="string")
        elif _has_percent(node, p):
            cmds.setAttr(plug, p.to_display(value))
        else:
            cmds.setAttr(plug, value)


def driven_params(node, params):
    """キーや接続で値が決まっていて、書き込んでも効かないパラメータ名。"""
    names = []
    for p in params:
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        plug = param_plug(node, p)
        plugs = [plug] + ([plug + c for c in "RGB"] if p.kind == "color" else [])
        if any(cmds.listConnections(x, source=True, destination=False) for x in plugs):
            names.append(p.name)
    return names


def default_preset_dir(effect_type):
    """環境設定が空のときのプリセット保存先。例: ~/Documents/maya/DummyEffectMaker/presets/homing"""
    return os.path.join(cmds.internalVar(userAppDir=True), "DummyEffectMaker",
                        "presets", effect_type)


def preset_dir(effect_type):
    """プリセットの保存先 (環境設定 → 無ければ既定)。フォルダが無ければ作る。"""
    path = settings.get("preset_dir") or default_preset_dir(effect_type)
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def ask_file(save, directory, caption, file_filter):
    """Maya のファイルダイアログ。キャンセルなら None。"""
    result = cmds.fileDialog2(fileFilter=file_filter, dialogStyle=2,
                              fileMode=0 if save else 1, caption=caption,
                              startingDirectory=directory)
    return result[0] if result else None


def save_preset_dialog(ctx, roots, effect_type, params, caption, noun):
    """roots (1 つだけ) のパラメータをダイアログで選んだファイルに保存する。"""
    from ..core import presets
    if len(roots) > 1:
        raise ToolError(u"保存する%sを 1 つだけ選択してください (現在 %d 個)" % (noun, len(roots)))
    root = roots[0]
    path = ask_file(True, preset_dir(effect_type), caption, presets.FILE_FILTER)
    if not path:
        ctx.log(u"  キャンセルしました")
        return None
    if not path.lower().endswith(".json"):
        path += ".json"
    keys = read_param_keys(root, params)
    presets.save_preset(path, effect_type, params, read_param_values(root, params), keys)
    ctx.log(u"  %s のパラメータを保存しました: %s%s" % (
        root.split("|")[-1], path, (u" (キー: %s)" % u", ".join(sorted(keys))) if keys else u""))
    return path


def load_preset_dialog(ctx, effect_type, params, caption, with_keys=False):
    """ダイアログで選んだプリセットの値を返す。キャンセルなら None。
    with_keys なら (値, キー) を返す (キャンセルなら (None, None))。"""
    from ..core import presets
    path = ask_file(False, preset_dir(effect_type), caption, presets.FILE_FILTER)
    if not path:
        ctx.log(u"  キャンセルしました")
        return (None, None) if with_keys else None
    values = presets.load_preset(path, effect_type, params)
    keys = presets.load_preset_keys(path, effect_type, params) if with_keys else {}
    ctx.log(u"  読み込み: %s (%d 項目%s)" % (path, len(values),
                                          (u"、キー %d 個" % len(keys)) if keys else u""))
    return (values, keys) if with_keys else values


# ---------------------------------------------------------------- パラメータのキー (プリセット)
KEY_TIMING_SAME = u"保存した時と同じフレーム"
KEY_TIMING_NOW = u"今のフレームから"


def ask_key_timing(now):
    """キーの入ったプリセットを読み込む時: キーをどのフレームに置くか。キャンセルなら None。"""
    cancel = u"キャンセル"
    answer = cmds.confirmDialog(
        title=u"キーのフレーム",
        message=(u"このプリセットにはキーがあります。キーをどのフレームに置きますか？\n"
                 u"「今のフレームから」は、最初のキーが今のフレーム (%g) に来るようにずらします。" % now),
        button=[KEY_TIMING_SAME, KEY_TIMING_NOW, cancel], defaultButton=KEY_TIMING_SAME,
        cancelButton=cancel, dismissString=cancel)
    return answer if answer in (KEY_TIMING_SAME, KEY_TIMING_NOW) else None


def _key_plug(node, param, component):
    return param_plug(node, param) + (component or "")


def read_param_keys(node, params):
    """キーを打ってあるパラメータのキー {チャンネル: カーブ} (形式は core/presets.py)。"""
    from ..core import presets
    out = {}
    for name, (p, comp) in presets.key_channels(params).items():
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        plug = _key_plug(node, p, comp)
        if not cmds.listConnections(plug, source=True, destination=False, type="animCurve"):
            continue
        times = cmds.keyframe(plug, query=True, timeChange=True) or []
        if not times:
            continue
        q = dict((f, cmds.keyTangent(plug, query=True, **{flag: True}) or [])
                 for f, flag in (("itt", "inTangentType"), ("ott", "outTangentType"), ("ia", "inAngle"),
                                 ("oa", "outAngle"), ("iw", "inWeight"), ("ow", "outWeight"),
                                 ("lock", "lock")))
        values = cmds.keyframe(plug, query=True, valueChange=True)
        keys = []
        for i, t in enumerate(times):
            keys.append({"t": t, "v": values[i], "itt": q["itt"][i], "ott": q["ott"][i],
                         "ia": q["ia"][i], "oa": q["oa"][i], "iw": q["iw"][i], "ow": q["ow"][i],
                         "lock": bool(q["lock"][i])})
        out[name] = {"unit": "percent" if (comp is None and _has_percent(node, p)) else "value",
                     "weighted": bool((cmds.keyTangent(plug, query=True, weightedTangents=True) or [False])[0]),
                     "pre": cmds.setInfinity(plug, query=True, preInfinite=True)[0],
                     "post": cmds.setInfinity(plug, query=True, postInfinite=True)[0],
                     "keys": keys}
    return out


CLEAR_KEYS_YES = u"キーを消して読み込む"
CLEAR_KEYS_NO = u"キーを残して読み込む"


def ask_clear_keys(lines):
    """プリセットを読み込む前: 読み込み先のキーを消すか。True / False、キャンセルなら None。
    lines: キーのあるエフェクトと項目 (確認に出す)。"""
    cancel = u"キャンセル"
    answer = cmds.confirmDialog(
        title=u"キーを消しますか",
        message=(u"読み込み先にキーがあります。読み込む前に、このエフェクトの全部の項目のキーを消しますか？\n"
                 u"(消さないと、キーのある項目はキーの値のままで、プリセットの値になりません。Ctrl+Z で戻せます)\n\n"
                 + u"\n".join(lines)),
        button=[CLEAR_KEYS_YES, CLEAR_KEYS_NO, cancel], defaultButton=CLEAR_KEYS_YES,
        cancelButton=cancel, dismissString=cancel)
    if answer == CLEAR_KEYS_YES:
        return True
    if answer == CLEAR_KEYS_NO:
        return False
    return None


def keyed_params(node, params):
    """キーを打ってあるパラメータの名前 (色は R / G / B のどれか)。"""
    out = []
    for p in params:
        if p.kind in ("str", "file") or not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        base = param_plug(node, p)
        plugs = [base + c for c in "RGB"] if p.kind == "color" else [base]
        if any(cmds.listConnections(plug, source=True, destination=False, type="animCurve") for plug in plugs):
            out.append(p.name)
    return out


def clear_param_keys(node, params, names):
    """names のパラメータに打ってあるキーを消す (色は R / G / B 全部)。消したパラメータの名前を返す。
    キー以外 (エクスプレッションなど) で決まっている物・ロックした物はそのまま。"""
    cleared = []
    for p in params:
        if p.name not in names or p.kind in ("str", "file"):
            continue
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        base = param_plug(node, p)
        hit = False
        for plug in ([base + c for c in "RGB"] if p.kind == "color" else [base]):
            if cmds.getAttr(plug, lock=True):
                continue
            if cmds.listConnections(plug, source=True, destination=False, type="animCurve"):
                cmds.cutKey(plug, clear=True)
                hit = True
        if hit:
            cleared.append(p.name)
    return cleared


def write_param_keys(node, params, keys, offset=0.0):
    """read_param_keys のキーを node に打つ (そのチャンネルの今のキーは消す)。offset フレームずらす。
    打ったチャンネル名を返す。キー以外 (エクスプレッションなど) で決まっている物・ロックした物は飛ばす。"""
    from ..core import presets
    channels = presets.key_channels(params)
    done = []
    for name, curve in sorted(keys.items()):
        if name not in channels:
            continue
        p, comp = channels[name]
        if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True):
            continue
        plug = _key_plug(node, p, comp)
        if cmds.getAttr(plug, lock=True):
            continue
        sources = cmds.listConnections(plug, source=True, destination=False) or []
        if [s for s in sources if not cmds.objectType(s, isAType="animCurve")]:
            continue
        unit = "percent" if (comp is None and _has_percent(node, p)) else "value"
        scale, keep = 1.0, curve["unit"] == unit   # 単位が違う (古いルート) 時は値だけ直し、傾きは任せる
        if not keep:
            scale = p.scale if unit == "percent" else 1.0 / p.scale
        if sources:
            cmds.cutKey(plug, clear=True)
        for k in curve["keys"]:
            cmds.setKeyframe(plug, time=k["t"] + offset, value=k["v"] * scale)
        cmds.keyTangent(plug, edit=True, weightedTangents=curve["weighted"])
        for k in curve["keys"]:
            t = (k["t"] + offset,) * 2
            try:
                cmds.keyTangent(plug, edit=True, time=t, lock=False)
                if keep:
                    cmds.keyTangent(plug, edit=True, time=t, inAngle=k["ia"], outAngle=k["oa"])
                    if curve["weighted"]:
                        cmds.keyTangent(plug, edit=True, time=t, inWeight=k["iw"], outWeight=k["ow"])
                cmds.keyTangent(plug, edit=True, time=t, inTangentType=k["itt"], outTangentType=k["ott"])
                cmds.keyTangent(plug, edit=True, time=t, lock=k["lock"])
            except RuntimeError:
                pass   # 種類の合わない接線 (ブールなど) はそのまま
        try:
            cmds.setInfinity(plug, preInfinite=curve["pre"], postInfinite=curve["post"])
        except RuntimeError:
            pass
        done.append(name)
    return done


def sync_param_attrs(node, params, values, live_names, keep=()):
    """古いバージョンで作ったルートのアトリビュートを今の params に合わせる。

    params に無くなった PARAM_PREFIX 付きアトリビュートは削除し (keep は残す)、
    足りないものは values の値で追加する。
    """
    known = (set(PARAM_PREFIX + p.name for p in params) | set(keep)
             | set(percent_attr(p) for p in params if p.percent))
    for attr in cmds.listAttr(node, userDefined=True) or []:
        if not attr.startswith(PARAM_PREFIX) or attr in known:
            continue
        if not cmds.attributeQuery(attr, node=node, exists=True):
            continue  # 親と一緒に削除済み
        if cmds.attributeQuery(attr, node=node, listParent=True):
            continue  # dfx_colorR などの子は親で判断する
        cmds.deleteAttr(node, attribute=attr)
    missing = [p for p in params
               if not cmds.attributeQuery(PARAM_PREFIX + p.name, node=node, exists=True)]
    add_param_attrs(node, missing, values, live_names)


def own(root, *nodes):
    """nodes を root のエフェクトが作ったノードとして登録する (作り直し時に削除)。"""
    for node in nodes:
        cmds.connectAttr(node + ".message", root + "." + OWNED_ATTR,
                         nextAvailable=True)


def delete_owned(root):
    nodes = cmds.listConnections(root + "." + OWNED_ATTR, source=True,
                                 destination=False) or []
    nodes = cmds.ls(nodes, long=True) or []
    # 先にエクスプレッションを消す (消している途中のノードを読んで、エラーを出さないように)
    exprs = cmds.ls(nodes, type="expression") or []
    if exprs:
        cmds.delete(exprs)
        nodes = [n for n in nodes if cmds.objExists(n)]
    dag = [n for n in nodes if cmds.objectType(n, isAType="dagNode")]
    if dag:
        cmds.delete(dag)
    rest = [n for n in nodes if cmds.objExists(n)]
    if rest:
        cmds.delete(rest)


def selected_effect_roots(effect_type=None):
    """選択中のノード (またはその親) のうち effect_type のルートを返す。None なら全種類。"""
    roots = []
    for node in cmds.ls(selection=True, long=True, objectsOnly=True) or []:
        parts = node.split("|")
        for i in range(len(parts), 1, -1):
            candidate = "|".join(parts[:i])
            if (cmds.attributeQuery(EFFECT_TYPE_ATTR, node=candidate, exists=True)
                    and (effect_type is None or
                         cmds.getAttr(candidate + "." + EFFECT_TYPE_ATTR) == effect_type)):
                if candidate not in roots:
                    roots.append(candidate)
                break
    return roots


def all_effect_roots():
    return cmds.ls("*." + EFFECT_TYPE_ATTR, objectsOnly=True, recursive=True,
                   long=True) or []


# ------------------------------------------------------------------ ベイク
BAKED_ATTR = "dfxBaked"


def is_baked(root):
    return (cmds.attributeQuery(BAKED_ATTR, node=root, exists=True)
            and cmds.getAttr(root + "." + BAKED_ATTR))


def mark_baked(root):
    if not cmds.attributeQuery(BAKED_ATTR, node=root, exists=True):
        cmds.addAttr(root, longName=BAKED_ATTR, attributeType="bool")
    cmds.setAttr(root + "." + BAKED_ATTR, True)


def create_surface_shader(name, color, transparency=0.0):
    """ライティングの影響を受けない surfaceShader を作る。(shader, shadingGroup)"""
    shader = cmds.shadingNode("surfaceShader", asShader=True, name=name)
    cmds.setAttr(shader + ".outColor", *color, type="double3")
    t = float(transparency)
    cmds.setAttr(shader + ".outTransparency", t, t, t, type="double3")
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True,
                   name=shader + "SG")
    cmds.connectAttr(shader + ".outColor", sg + ".surfaceShader")
    tag(shader, sg)
    return shader, sg


def resolve_transforms(names, count, label="ロケータ"):
    """names が全て空なら選択順で、全て指定されていればその名前で transform を返す。"""
    names = [n.strip() for n in names]
    if all(names):
        result = []
        for n in names:
            found = cmds.ls(n, type="transform", long=True)
            if not found:
                raise ToolError(u"%s '%s' が見つかりません" % (label, n))
            if len(found) > 1:
                raise ToolError(u"名前 '%s' に一致するノードが複数あります" % n)
            result.append(found[0])
        return result
    if any(names):
        raise ToolError(u"%sは全て名前で指定するか、全て空欄 (選択順) にしてください" % label)

    selection = []
    for node in cmds.ls(orderedSelection=True, long=True) or []:
        if not cmds.objectType(node, isAType="transform"):
            # シェイプが選択されていたら親の transform を使う
            parents = cmds.listRelatives(node, parent=True, fullPath=True)
            if not parents:
                continue
            node = parents[0]
        if node not in selection:
            selection.append(node)
    if len(selection) != count:
        raise ToolError(u"%sを %d 個、順番に選択してください (現在 %d 個)"
                        % (label, count, len(selection)))
    return selection


def mel_find_node(var, path, fallback_plug, suffix=""):
    """エクスプレッション (MEL) で、ノードの名前を文字列変数 var に入れるコード。

    作った時の名前 path で探し、無ければ (名前や親を変えた時) fallback_plug
    (ルートのメッセージアトリビュート) につながっているノード + suffix を使う。
    エクスプレッションの中では ls を使わない (外側の ls の途中で評価されると、その結果が壊れる)。
    """
    return (u'string %s = "%s";\n'
            u'if (!`objExists %s`) {\n'
            u'    string $found[] = `listConnections -source 1 -destination 0 "%s"`;\n'
            u'    if (size($found) > 0) %s = $found[0] + "%s";\n'
            u'}\n') % (var, path, var, fallback_plug, var, suffix)


def world_position_plug(node, created):
    """node のワールド座標を出力するプラグを返す。

    ロケータならシェイプの worldPosition、それ以外は decomposeMatrix を作る。
    作ったノードは created に追加する。
    """
    shapes = cmds.listRelatives(node, shapes=True, type="locator",
                                fullPath=True) or []
    if shapes:
        return shapes[0] + ".worldPosition[0]"
    try:
        cmds.loadPlugin("matrixNodes", quiet=True)
    except RuntimeError:
        pass
    short = node.split("|")[-1]
    dm = cmds.createNode("decomposeMatrix", name=short + "_dfxWorldPos")
    cmds.connectAttr(node + ".worldMatrix[0]", dm + ".inputMatrix")
    created.append(dm)
    return dm + ".outputTranslate"
