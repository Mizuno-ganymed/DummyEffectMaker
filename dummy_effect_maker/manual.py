# -*- coding: utf-8 -*-
"""図付きの説明書 (manual.html) を、ツールの中から開く (Maya / Blender で共通)。

説明書の場所:
    配布物 … このパッケージの中の manual.html (scripts/build_dist.py が入れる)
    開発中 … リポジトリの docs/manual.html (元のファイル。直すのはこちらだけ)

ブラウザで開く。タブ・ツール・エフェクトの種類ごとに、説明書の中の場所 (アンカー) へ飛ぶ。
説明書にカードを足したり、タブ・ツールの名前を変えたりしたら、下の表も直す
(tests/test_core.py の test_manual が、表のアンカーが説明書にあるかを確かめる)。
"""
from __future__ import absolute_import

import io
import os
import tempfile
import webbrowser

try:
    from urllib.request import pathname2url
except ImportError:  # Python 2
    from urllib import pathname2url

FILE_NAME = "manual.html"
REDIRECT_NAME = "dfx_manual_open.html"   # 場所を指定して開く時の中継ページ (一時フォルダ)

LABEL = u"説明書"
TOOLTIP = u"図付きの説明書をブラウザで開きます。"

# タブ名 → 説明書の中の場所
TAB_ANCHORS = {
    u"射撃": "tab-shoot",
    u"カメラ": "tab-camera",
    u"衝撃波": "tab-shock",
    u"お化けブラー": "tab-ghost",
    u"天候": "tab-weather",
    u"爆発": "tab-explosion",
    u"布": "tab-cloth",
    u"シーン": "scene",
}

# ツール・エフェクトの名前の始まり → 説明書の中の場所 (長い方を先に見る)
LABEL_ANCHORS = {
    u"ビーム": "beam",
    u"バルカン砲": "vulcan",
    u"エネルギー弾": "energy",
    u"コリジョン": "impact",
    u"着弾爆発": "impact",
    u"構図ガイド": "comp",
    u"集中線": "focus",
    u"スピードライン": "speed",
    u"スピードライン (トンネル)": "tunnel",
    u"画ぶれ": "shake",
    u"手ブレ": "hand",
    u"衝撃波": "shockwave",
    u"残像": "afterimage",
    u"スミア": "smear",
    u"軌跡": "trail",
    u"お化けブラー": "tab-ghost",
    u"風": "wind",
    u"雨": "rain",
    u"雪": "snow",
    u"落ち葉": "leaves",
    u"土煙": "dust",
    u"足元の砂煙": "footdust",
    u"細い煙": "wisp",
    u"火花": "sparks",
    u"霧": "fog",
    u"地霧": "groundfog",
    u"稲妻": "lightning",
    u"放電": "discharge",
    u"電撃": "electric",
    u"天候を更新": "wx-common",
    u"エフェクトを更新": "blender",   # Blender 版だけにあるツール
    u"爆発 (単体)": "explode",
    u"核爆発": "nuke",
    u"波打つ布": "cloth",
    u"ベイク": "bake",
    u"書き出し": "export",
    u"ダミーエフェクトを全削除": "cleanup",
    u"パラメータを": "preset",
    u"選択したエフェクトを削除": "ae",
}

_launch = webbrowser.open   # テストで差し替える (テストではブラウザを開かない)


def path():
    """説明書のファイル (無ければ None)。"""
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (os.path.join(here, FILE_NAME),
                      os.path.join(os.path.dirname(here), "docs", FILE_NAME)):
        if os.path.isfile(candidate):
            return candidate
    return None


def available():
    return path() is not None


def anchor_for_tab(tab):
    """タブの説明の場所 (無ければ空 = 説明書の最初)。"""
    return TAB_ANCHORS.get(tab, "")


def anchor_for_label(label, tab=None):
    """ツール・エフェクトの名前から、説明の場所。無ければ tab の場所 (それも無ければ空)。"""
    label = label or u""
    for start in sorted(LABEL_ANCHORS, key=len, reverse=True):
        if label.startswith(start):
            return LABEL_ANCHORS[start]
    return anchor_for_tab(tab)


def anchor_for_tool(tool):
    return anchor_for_label(tool.label, getattr(tool, "tab", None))


def file_url(file_path, anchor=""):
    """ブラウザに渡す file: の URL (日本語のフォルダ名も通るように % で書く)。"""
    url = pathname2url(os.path.abspath(file_path))
    url = ("file:" if url.startswith("///") else "file://") + url
    return url + ("#" + anchor if anchor else "")


def redirect_html(url):
    """url へ飛ぶだけのページ。

    Windows では、file: の URL に # (ページの中の場所) を付けてそのまま開くと # から後ろが捨てられる。
    一度このページを開いて、ここから # 付きの URL へ移る。
    """
    return (u"<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
            u"<title>Dummy Effect Maker の説明書</title>"
            u"<script>location.replace(%s);</script></head>"
            u"<body><p><a href=\"%s\">説明書を開く</a></p></body></html>"
            % (_js_string(url), url))


def _js_string(text):
    return u'"%s"' % text.replace(u"\\", u"\\\\").replace(u'"', u'\\"')


def open_manual(anchor="", folder=None):
    """説明書をブラウザで開く。anchor があればその場所へ飛ぶ。

    開いた URL (説明書そのもの。# 付き) を返す。説明書が見つからなければ None (何も開かない)。
    folder は中継ページを書く先 (既定は一時フォルダ)。
    """
    manual = path()
    if manual is None:
        return None
    target = file_url(manual, anchor)
    if anchor:
        relay = os.path.join(folder or tempfile.gettempdir(), REDIRECT_NAME)
        with io.open(relay, "w", encoding="utf-8") as f:
            f.write(redirect_html(target))
        _launch(file_url(relay))
    else:
        _launch(target)
    return target


MISSING = u"説明書 (manual.html) が見つかりません。配布の zip に入っている manual.html を開いてください。"
