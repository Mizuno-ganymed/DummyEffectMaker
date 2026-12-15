# -*- coding: utf-8 -*-
"""カメラの背景 (絵・動画・連番の絵) の設定と計算。Maya 版と Blender 版で共通。

Maya / Blender / Qt のどれにも依存しない。

    絵       そのままカメラの背景に貼る
    連番の絵  name.0001.png のように番号の付いた絵の並び。フレームに合わせて変わる
    動画     Blender はそのまま読む。Maya は連番の絵 (jpg) に変換してから貼る (movie.py)
"""
from __future__ import absolute_import

import os
import re

from .settings import Setting

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".bmp", ".exr", ".gif", ".psd", ".iff")
MOVIE_EXTS = (".mp4", ".mov", ".m4v", ".avi", ".webm", ".mkv", ".wmv")

KIND_IMAGE = "image"
KIND_MOVIE = "movie"

FIT_CONTAIN = u"全体を入れる"
FIT_COVER = u"画面を埋める"
FIT_STRETCH = u"引き伸ばす"
FITS = [FIT_CONTAIN, FIT_COVER, FIT_STRETCH]

FRAMES_SUFFIX = "_frames"      # 動画を連番にした絵を入れるフォルダ: <動画の名前>_frames (動画と同じ所)

SETTINGS = [
    Setting("opacity", u"不透明度", 100.0, "float", minimum=0.0, maximum=100.0, step=5.0, decimals=0,
            tooltip=u"背景の濃さ (0 = 見えない、100 = そのまま)"),
    Setting("fit", u"合わせ方", FIT_CONTAIN, "choice", choices=FITS,
            tooltip=u"絵と画面の縦横比が違う時の合わせ方\n"
                    u"全体を入れる: 絵が全部見える (余白ができる)\n"
                    u"画面を埋める: 余白ができない (絵の端が切れる)\n"
                    u"引き伸ばす: 縦横比を無視して画面いっぱいにする"),
    Setting("front", u"手前に重ねる", False, "bool",
            tooltip=u"ON: 物の手前に重ねる (不透明度を下げて、絵コンテや参考の絵をなぞる時に)\n"
                    u"OFF: いちばん奥に置く"),
    Setting("start_frame", u"開始フレーム", 1.0, "float", step=1.0, decimals=0,
            tooltip=u"動画・連番の絵の最初の 1 枚を出すフレーム\n"
                    u"(その前は最初の絵、終わった後は最後の絵のまま)"),
]
BY_NAME = dict((s.name, s) for s in SETTINGS)
NAMES = [s.name for s in SETTINGS]
ANIMATED_ONLY = ("start_frame",)   # 動く背景 (動画・連番) の時だけ効く設定


def defaults():
    return dict((s.name, s.default) for s in SETTINGS)


def clean(values):
    """全部の設定がそろった辞書 (values に無いものは既定値。知らない名前は捨てる)。"""
    out = defaults()
    for name, value in (values or {}).items():
        if name in BY_NAME:
            out[name] = BY_NAME[name].clean(value)
    out["start_frame"] = float(int(round(out["start_frame"])))
    return out


def kind_of(path):
    """ファイルの種類: KIND_IMAGE / KIND_MOVIE / None (使えない)。拡張子で決める。"""
    ext = os.path.splitext(path or "")[1].lower()
    if ext in IMAGE_EXTS:
        return KIND_IMAGE
    if ext in MOVIE_EXTS:
        return KIND_MOVIE
    return None


def file_filter():
    """ファイルを選ぶ画面のフィルタ (Qt の書き方)。"""
    images = " ".join("*" + e for e in IMAGE_EXTS)
    movies = " ".join("*" + e for e in MOVIE_EXTS)
    return u"絵・動画 (%s %s);;絵 (%s);;動画 (%s);;すべて (*)" % (images, movies, images, movies)


# ---------------------------------------------------------------- 連番の絵
_NUMBERED = re.compile(r"^(.*?)(\d+)$")


def split_number(path):
    """name.0012.png → (フォルダ, "name.", "0012", ".png")。番号が無ければ None。"""
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    m = _NUMBERED.match(stem)
    if not m:
        return None
    return folder, m.group(1), m.group(2), ext


def sequence_of(path, names=None):
    """path が連番の絵の 1 枚なら、その連番の情報。違えば None。

    同じフォルダに「同じ名前 + 同じけた数の番号 + 同じ拡張子」の絵が 2 枚以上ある時に連番とみなす。
    names: フォルダの中のファイル名 (テスト用。渡さなければフォルダを読む)。
    返す辞書: first (最初の絵のパス) / start (最初の番号) / end / count (枚数 = end - start + 1) / missing (抜けている数)
    """
    if kind_of(path) != KIND_IMAGE:
        return None
    parts = split_number(path)
    if parts is None:
        return None
    folder, prefix, digits, ext = parts
    if names is None:
        try:
            names = os.listdir(folder or ".")
        except OSError:
            return None
    pat = re.compile(r"^%s(\d{%d})%s$" % (re.escape(prefix), len(digits), re.escape(ext)), re.IGNORECASE)
    numbers = sorted(int(m.group(1)) for m in (pat.match(n) for n in names) if m)
    if len(numbers) < 2:
        return None
    start, end = numbers[0], numbers[-1]
    first = os.path.join(folder, "%s%0*d%s" % (prefix, len(digits), start, ext))
    return dict(first=first, start=start, end=end, count=end - start + 1,
                missing=(end - start + 1) - len(numbers))


def sequence_frame(frame, start_frame, first, count):
    """シーンのフレーム → 出す絵の番号。

    start_frame のフレームに最初の絵 (番号 first) を出し、前は最初の絵、後は最後の絵のまま。
    (Maya 版のエクスプレッションと同じ式)
    """
    k = int(round(frame - start_frame))
    k = min(max(k, 0), max(int(count), 1) - 1)
    return int(first) + k


def frames_folder(movie_path):
    """動画を連番にした絵を入れるフォルダ (動画と同じ所の <動画の名前>_frames)。"""
    folder, name = os.path.split(os.path.abspath(movie_path))
    return os.path.join(folder, os.path.splitext(name)[0] + FRAMES_SUFFIX)


# ---------------------------------------------------------------- 画面への合わせ方
def fit_size(frame_w, frame_h, image_aspect, fit):
    """画面 (frame_w × frame_h) の中に置く絵の (幅, 高さ)。image_aspect は絵の 横 / 縦。

    (Maya 版のエクスプレッションと同じ式)
    """
    ia = max(float(image_aspect), 1e-6)
    fa = frame_w / max(frame_h, 1e-12)
    if fit == FIT_STRETCH:
        return frame_w, frame_h
    wide = ia >= fa                      # 絵のほうが横長
    if (fit == FIT_CONTAIN) == wide:     # 横幅を画面に合わせる
        return frame_w, frame_w / ia
    return frame_h * ia, frame_h         # 高さを画面に合わせる


HELP_HTML = (
    u"<h2>背景 (絵・動画)</h2>"
    u"<p>カメラの画面の奥 (または手前) に、絵や動画を貼ります。絵コンテ・レイアウト・実写の参考・"
    u"前のカットの動画などを見ながら、構図やタイミングを合わせる時に使います。</p>"
    u"<h3>使い方</h3><ul>"
    u"<li>カメラを選んで「絵・動画を選んで貼る」を押し、ファイルを選びます (未選択ならアクティブなビューのカメラ)。</li>"
    u"<li>背景は、そのカメラから見た時だけ出ます。カメラを動かしても画面に付いたままです。</li>"
    u"<li>1 つのカメラに貼れる背景は 1 つです。もう貼ってあるカメラで選び直すと、絵が入れ替わります。</li>"
    u"<li>「手前に重ねる」を ON にして不透明度を下げると、絵をなぞるように物を置けます。</li>"
    u"<li>動画・連番の絵は、タイムラインに合わせて進みます。「開始フレーム」で出し始めをずらせます。</li>"
    u"</ul>"
    u"<p><b>動画 (mp4 など):</b> %s</p>"
    u"<p style='color:gray'>図: 画面の枠と、今の「合わせ方」での絵の置かれ方</p>"
)
HELP_MOVIE_MAYA = (u"Maya では、最初に連番の絵 (jpg) に変換してから貼ります。動画の長さと同じくらいの時間がかかり、"
                   u"動画と同じ場所に「動画の名前_frames」フォルダができます。同じ動画をもう一度選んだ時は、変換し直しません。")
HELP_MOVIE_BLENDER = u"Blender では、動画をそのまま読みます。"


def help_html(maya=True):
    return HELP_HTML % (HELP_MOVIE_MAYA if maya else HELP_MOVIE_BLENDER)
