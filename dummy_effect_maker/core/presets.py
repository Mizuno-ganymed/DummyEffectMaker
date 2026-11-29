# -*- coding: utf-8 -*-
"""パラメータのプリセット (JSON ファイル) の保存と読み込み。

Qt にも Maya にも依存しない。値の検証は Param.coerce に任せる。

ファイル形式:
    {
      "format": "DummyEffectMaker preset",
      "version": 2,
      "type": "homing",
      "params": {"radius": 0.1, "color": [1.0, 0.75, 0.3], ...},
      "keys": {                                   (版 2。キーを打ってあったパラメータだけ)
        "opacity": {"unit": "percent", "weighted": false, "pre": "constant", "post": "constant",
                    "keys": [{"t": 1.0, "v": 20.0, "itt": "auto", "ott": "auto",
                              "ia": 0.0, "oa": 0.0, "iw": 1.0, "ow": 1.0, "lock": true}, ...]},
        "color.R": {...}                          (色は R / G / B ごと)
      }
    }
キーの値はアトリビュートの単位のまま ("unit": "percent" は 0〜100、"value" は 0〜1 などそのまま)。
版 1 (キー無し) のファイルも読める。版 1 しか知らない古い版は "keys" を無視して値だけ読む。
"""
from __future__ import absolute_import

import io
import json

from .tool import ToolError

FORMAT_NAME = "DummyEffectMaker preset"
FORMAT_VERSION = 2
KEY_FIELDS = ("t", "v", "itt", "ott", "ia", "oa", "iw", "ow", "lock")
KEY_UNITS = ("value", "percent")
FILE_FILTER = u"プリセット (*.json)"


def save_preset(path, effect_type, params, values, keys=None):
    """params の値 (values) と、キー (keys: チャンネル → カーブ。key_channels を参照) を path に保存する。"""
    data = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "type": effect_type,
        "params": dict((p.name, _to_json(values[p.name])) for p in params),
    }
    if keys:
        data["keys"] = dict(keys)
    try:
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
    except (IOError, OSError) as e:
        raise ToolError(u"プリセットを保存できません: %s" % e)


def load_preset(path, effect_type, params):
    """path のプリセットを読み、{name: 値} を返す。

    ファイルに無いパラメータは含めない (呼び出し側で今の値のままにする)。
    知らないキーは無視する。種類が違う・値が不正ならユーザー向けエラー。
    """
    try:
        with io.open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (IOError, OSError, ValueError) as e:
        raise ToolError(u"プリセットを読み込めません: %s" % e)
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise ToolError(u"Dummy Effect Maker のプリセットファイルではありません")
    if data.get("type") != effect_type:
        raise ToolError(u"種類の違うプリセットです (ファイル: %s / 必要: %s)"
                        % (data.get("type"), effect_type))

    raw = data.get("params")
    if not isinstance(raw, dict):
        raise ToolError(u"プリセットにパラメータがありません")
    by_name = dict((p.name, p) for p in params)
    values = {}
    for name, value in raw.items():
        param = by_name.get(name)
        if param is None:
            continue
        try:
            values[name] = param.coerce(value)
        except (ValueError, TypeError):
            raise ToolError(u"プリセットの値が不正です: %s = %r" % (param.label, value))
    return values


def key_channels(params):
    """キーを保存できるチャンネル名 → (パラメータ, 色の成分 "R" / "G" / "B" か None)。"""
    out = {}
    for p in params:
        if p.kind in ("str", "file"):
            continue
        if p.kind == "color":
            for c in "RGB":
                out["%s.%s" % (p.name, c)] = (p, c)
        else:
            out[p.name] = (p, None)
    return out


def load_preset_keys(path, effect_type, params):
    """path のプリセットのキー {チャンネル: カーブ} (無ければ {})。知らないチャンネルは無視する。"""
    try:
        with io.open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (IOError, OSError, ValueError) as e:
        raise ToolError(u"プリセットを読み込めません: %s" % e)
    if not isinstance(data, dict) or data.get("type") != effect_type:
        return {}
    raw = data.get("keys") or {}
    if not isinstance(raw, dict):
        raise ToolError(u"プリセットのキーが不正です")
    channels = key_channels(params)
    out = {}
    for name, curve in raw.items():
        if name not in channels:
            continue
        try:
            keys = [dict((f, k[f]) for f in KEY_FIELDS) for k in curve["keys"]]
            for k in keys:
                k["t"], k["v"] = float(k["t"]), float(k["v"])
            unit = curve.get("unit", "value")
            if unit not in KEY_UNITS or not keys:
                raise ValueError(unit)
            out[name] = {"unit": unit, "weighted": bool(curve.get("weighted", False)),
                         "pre": curve.get("pre", "constant"), "post": curve.get("post", "constant"),
                         "keys": keys}
        except (KeyError, TypeError, ValueError):
            raise ToolError(u"プリセットのキーが不正です: %s" % name)
    return out


def _to_json(value):
    return list(value) if isinstance(value, tuple) else value
