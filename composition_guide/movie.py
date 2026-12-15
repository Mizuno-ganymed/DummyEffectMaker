# -*- coding: utf-8 -*-
"""動画 (mp4 など) を連番の絵 (jpg) にする。Maya 版の背景で使う。

Maya に入っている Qt の動画の読み込み (PySide6 の QtMultimedia。Maya 2025 以降) を使うので、ほかのソフトは要らない。
Maya 2024 まで (PySide2) では使えない (available() が False。連番の絵を自分で用意して選ぶ)。

    info = movie.convert("D:/shot/ref.mp4")      # → D:/shot/ref_frames/frame.00001.jpg, ...
    info["first"]   最初の絵のパス
    info["count"]   枚数
    info["fps"]     動画のフレームレート
    info["width"], info["height"]

- 動画を等速で再生しながら、来たフレームを保存する (動画の長さと同じくらいの時間がかかる)
- 絵の番号は、フレームの時刻から決める (保存が間に合わずフレームが飛んでも、後ろの絵がずれない。
  飛んだ番号は前の絵のコピーで埋める)
- 同じ動画をもう一度変換する時は、前の結果をそのまま使う (フォルダの中の frames.json で確かめる)
"""
from __future__ import absolute_import

import io
import json
import os
import re
import shutil
import time

from . import background as bgs

FRAME_NAME = "frame.%05d.jpg"
FRAME_PATTERN = re.compile(r"^frame\.\d{5}\.jpg$")
INFO_FILE = "frames.json"
INFO_VERSION = 1


class MovieError(Exception):
    """使う人に見せるエラー (読めない動画、など)。"""


class Cancelled(MovieError):
    """途中でやめた。"""


def _multimedia():
    try:
        from PySide6 import QtCore, QtMultimedia
        return QtCore, QtMultimedia
    except Exception:
        return None


def available():
    """この環境で動画を変換できるか。"""
    return _multimedia() is not None


def _stamp(src):
    st = os.stat(src)
    return dict(source=os.path.abspath(src).replace("\\", "/"), size=int(st.st_size), mtime=int(st.st_mtime))


def read_info(folder):
    """folder にある前の変換の結果 (無ければ None)。"""
    try:
        with io.open(os.path.join(folder, INFO_FILE), encoding="utf-8") as f:
            info = json.load(f)
    except (IOError, OSError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("version") == INFO_VERSION else None


def cached(src, folder=None):
    """src を前に変換した結果がそのまま使えれば、その情報。使えなければ None。"""
    folder = folder or bgs.frames_folder(src)
    info = read_info(folder)
    if not info:
        return None
    try:
        stamp = _stamp(src)
    except OSError:
        return None
    if any(info.get(k) != v for k, v in stamp.items()):
        return None
    count = int(info.get("count") or 0)
    if count < 1:
        return None
    first, last = os.path.join(folder, FRAME_NAME % 1), os.path.join(folder, FRAME_NAME % count)
    if not (os.path.isfile(first) and os.path.isfile(last)):
        return None
    return dict(info, first=first, folder=folder, cached=True)


def _clear(folder):
    """前に変換した絵を消す (このツールが作った名前の物だけ)。"""
    for name in os.listdir(folder):
        if FRAME_PATTERN.match(name) or name == INFO_FILE:
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def convert(src, folder=None, progress=None, quality=90, timeout=20.0):
    """動画 src を連番の絵にする。情報の辞書を返す (このモジュールの説明を参照)。

    folder: 絵を入れるフォルダ (既定は動画と同じ所の <動画の名前>_frames)
    progress(済んだ枚数, 全部の枚数): 進み具合の知らせ。False を返すと途中でやめる (Cancelled)
    timeout: この秒数フレームが来なければ、読めない動画とみなす
    """
    if not os.path.isfile(src):
        raise MovieError(u"動画がありません: %s" % src)
    found = cached(src, folder)
    if found:
        return found
    mm = _multimedia()
    if mm is None:
        raise MovieError(u"この Maya では動画を変換できません (Maya 2025 以降が必要です)。\n"
                         u"動画を連番の絵 (name.0001.jpg など) に書き出して、その 1 枚目を選んでください。")
    QtCore, qm = mm
    if QtCore.QCoreApplication.instance() is None:
        raise MovieError(u"動画の変換には Qt のアプリケーションが必要です")
    folder = folder or bgs.frames_folder(src)
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        _clear(folder)
    except OSError as e:
        raise MovieError(u"連番の絵を入れるフォルダを作れません: %s (%s)" % (folder, e))

    state = dict(written=set(), fps=0.0, total=0, size=(0, 0), error=None, cancelled=False,
                 last=time.time(), sequential=0)
    loop = QtCore.QEventLoop()
    player = qm.QMediaPlayer()
    sink = qm.QVideoSink()
    player.setVideoSink(sink)

    def metadata():
        if state["fps"] <= 0:
            try:
                state["fps"] = float(player.metaData().value(qm.QMediaMetaData.Key.VideoFrameRate) or 0.0)
            except Exception:
                state["fps"] = 0.0
        if state["fps"] > 0 and player.duration() > 0:
            state["total"] = max(int(round(player.duration() * state["fps"] / 1000.0)), 1)

    def stop(error=None):
        if error and not state["error"]:
            state["error"] = error
        loop.quit()

    def on_frame(frame):
        if not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        state["last"] = time.time()
        metadata()
        start = frame.startTime()            # マイクロ秒 (分からない時は負)
        if state["fps"] > 0 and start >= 0:
            index = int(round(start * state["fps"] / 1e6)) + 1
        else:                                # 時刻が分からない動画は、来た順
            state["sequential"] += 1
            index = state["sequential"]
        if not image.save(os.path.join(folder, FRAME_NAME % index), "JPG", quality):
            stop(u"絵を保存できません: %s" % folder)
            return
        state["written"].add(index)
        state["size"] = (image.width(), image.height())
        if progress is not None and progress(len(state["written"]), state["total"]) is False:
            state["cancelled"] = True
            stop()

    def on_status(status):
        state["last"] = time.time()
        if status == qm.QMediaPlayer.MediaStatus.EndOfMedia:
            stop()
        elif status == qm.QMediaPlayer.MediaStatus.InvalidMedia:
            stop(u"この動画は読めません: %s" % src)

    def on_error(error, text):
        stop(u"この動画は読めません: %s (%s)" % (src, text))

    def watchdog():
        if time.time() - state["last"] > timeout:
            stop(u"動画の読み込みが止まりました: %s" % src)

    sink.videoFrameChanged.connect(on_frame)
    player.mediaStatusChanged.connect(on_status)
    player.errorOccurred.connect(on_error)
    timer = QtCore.QTimer()
    timer.setInterval(500)
    timer.timeout.connect(watchdog)
    timer.start()
    player.setSource(QtCore.QUrl.fromLocalFile(os.path.abspath(src)))
    player.play()
    try:
        loop.exec()
    finally:
        timer.stop()
        player.stop()
        try:
            sink.videoFrameChanged.disconnect(on_frame)
            player.mediaStatusChanged.disconnect(on_status)
            player.errorOccurred.disconnect(on_error)
        except Exception:
            pass
        player.setVideoSink(None)
        player.deleteLater()
        sink.deleteLater()

    if state["cancelled"]:
        _clear(folder)
        raise Cancelled(u"動画の変換をやめました")
    written = state["written"]
    if state["error"] and not written:
        raise MovieError(state["error"])
    if not written:
        raise MovieError(u"この動画から絵を取り出せませんでした: %s" % src)
    count = max(written)
    filled = _fill_gaps(folder, written, count)
    info = dict(_stamp(src), version=INFO_VERSION, count=count, fps=state["fps"],
                width=state["size"][0], height=state["size"][1], filled=filled)
    with io.open(os.path.join(folder, INFO_FILE), "w", encoding="utf-8") as f:
        f.write(json.dumps(info, ensure_ascii=False, indent=1))
    return dict(info, first=os.path.join(folder, FRAME_NAME % 1), folder=folder, cached=False)


def _fill_gaps(folder, written, count):
    """取りこぼした番号を、前の絵 (最初の方は次の絵) のコピーで埋める。埋めた数を返す。"""
    filled = 0
    first = min(written)
    for index in range(1, count + 1):
        if index in written:
            continue
        source = index - 1 if index > first else first
        shutil.copyfile(os.path.join(folder, FRAME_NAME % source), os.path.join(folder, FRAME_NAME % index))
        filled += 1
    return filled
