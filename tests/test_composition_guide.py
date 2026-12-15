# -*- coding: utf-8 -*-
"""構図ガイド (独立したツール composition_guide) の、Maya も Blender も要らない部分のテスト。

    python tests/run_unit.py        (test_core.py と一緒に動く)
"""
import io
import math
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import composition_guide  # noqa: E402
from composition_guide import background as bgs  # noqa: E402
from composition_guide import lines as cg  # noqa: E402
from composition_guide import movie  # noqa: E402
from composition_guide import settings as st  # noqa: E402


def _close(a, b, tol=1e-9):
    return abs(a - b) <= tol


def test_composition_guide_lines():
    assert len(cg.GUIDES) == 4
    xs = sorted(set(l[0][0] for l in cg.thirds_lines() if l[0][0] == l[1][0]))
    assert _close(xs[0], 1 / 3.0) and _close(xs[1], 2 / 3.0)
    xs = sorted(set(l[0][0] for l in cg.phi_lines() if l[0][0] == l[1][0]))
    assert _close(xs[1] - xs[0], xs[0] / cg.PHI)          # 1 : 0.618 : 1
    assert _close(xs[0] + (xs[1] - xs[0]) + xs[0], 1.0)
    for aspect in (16 / 9.0, 2.39, 1.0, 0.8, 9 / 16.0):
        lines = dict()
        for g, l in cg.dynamic_lines(aspect):
            lines.setdefault(g, []).append([(u * aspect, v) for u, v in l])   # 本当の画面の座標
        for g in ("rising", "falling"):
            diag, r1, r2 = lines[g]
            dx, dy = diag[1][0] - diag[0][0], diag[1][1] - diag[0][1]
            for r in (r1, r2):
                ex, ey = r[1][0] - r[0][0], r[1][1] - r[0][1]
                assert abs(dx * ex + dy * ey) < 1e-9        # 対角線と直角
                u, v = r[1][0] / aspect, r[1][1]
                assert min(u, v) > -1e-9 and max(u, v) < 1 + 1e-9
                assert min(abs(u), abs(u - 1), abs(v), abs(v - 1)) < 1e-9   # 画面の端で止まる
    assert len(cg.dynamic_lines(1.5, cg.DIAGONAL_RISING)) == 3
    pts = cg.spiral_lines(cg.CORNERS[0], squares=False)
    assert len(pts) == 1
    spiral = pts[0][1]
    assert all(-1e-9 <= u <= 1 + 1e-9 and -1e-9 <= v <= 1 + 1e-9 for u, v in spiral)
    assert max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(spiral, spiral[1:])) < 0.08   # つながっている
    eye = cg.spiral_eye(cg.CORNERS[0])
    assert eye[0] > 0.6 and eye[1] < 0.4                   # 右下
    assert _close(math.hypot(spiral[-1][0] - eye[0], spiral[-1][1] - eye[1]), 0.0, 0.02)
    left_top = cg.spiral_lines(u"左上")[0][1]
    assert all(_close(a[0], 1 - b[0]) and _close(a[1], 1 - b[1]) for a, b in zip(left_top, spiral))
    base = dict(diagonals=cg.DIAGONAL_BOTH, spiral_corner=cg.CORNERS[0], spiral_squares=True)
    assert len(cg.focus_points(dict(base, guide=cg.GUIDE_THIRDS), 1.5)) == 4
    assert len(cg.focus_points(dict(base, guide=cg.GUIDE_DYNAMIC), 1.5)) == 4
    for guide in cg.GUIDES:
        assert cg.guide_lines(dict(base, guide=guide), 1.5)
        assert cg.HELP[guide]["how"] and cg.HELP[guide]["summary"]
    html = cg.help_html()
    assert html.count("<svg") == 4 and all(g in html for g in cg.GUIDES)


def test_composition_guide_settings():
    """設定: 名前・既定値・範囲。範囲の外・知らない値は直す。"""
    assert st.NAMES == ["guide", "diagonals", "spiral_corner", "spiral_squares", "color", "line_width", "distance"]
    d = st.defaults()
    assert d["guide"] == cg.GUIDE_THIRDS and d["diagonals"] == cg.DIAGONAL_BOTH and d["spiral_corner"] == u"右下"
    assert d["spiral_squares"] is True and d["line_width"] == 2.0 and d["distance"] == 1.0
    assert st.BY_NAME["guide"].choices == cg.GUIDES
    # そのガイドの時だけ効く設定 (画面で薄くする)
    assert st.BY_NAME["diagonals"].only == cg.GUIDE_DYNAMIC
    assert st.BY_NAME["spiral_corner"].only == st.BY_NAME["spiral_squares"].only == cg.GUIDE_SPIRAL
    assert all(st.BY_NAME[n].only is None for n in ("guide", "color", "line_width", "distance"))
    v = st.clean(dict(guide=u"無いガイド", line_width=99, distance=-5, color=(2, -1, 0.5), spiral_squares=0,
                      unknown=1))
    assert v["guide"] == cg.GUIDE_THIRDS and v["line_width"] == 10.0 and v["distance"] == 0.001
    assert v["color"] == (1.0, 0.0, 0.5) and v["spiral_squares"] is False and "unknown" not in v
    assert st.clean(None) == d
    assert cg.guide_lines(st.clean(dict(guide=cg.GUIDE_SPIRAL)), 1.5)   # そのまま線の計算に渡せる


def test_composition_guide_background_settings():
    """背景: 設定の名前・既定値・範囲。ファイルの種類。"""
    assert bgs.NAMES == ["opacity", "fit", "front", "start_frame"]
    d = bgs.defaults()
    assert d == dict(opacity=100.0, fit=bgs.FIT_CONTAIN, front=False, start_frame=1.0)
    assert bgs.FITS == [u"全体を入れる", u"画面を埋める", u"引き伸ばす"]
    v = bgs.clean(dict(opacity=250, fit=u"無い", front=1, start_frame=12.6, unknown=3))
    assert v == dict(opacity=100.0, fit=bgs.FIT_CONTAIN, front=True, start_frame=13.0)
    assert bgs.clean(dict(opacity=-5))["opacity"] == 0.0 and bgs.clean(None) == d
    assert bgs.clean(dict(start_frame=-20))["start_frame"] == -20.0        # 開始フレームは負でもよい
    assert bgs.ANIMATED_ONLY == ("start_frame",)
    assert bgs.kind_of("a/b/Shot.PNG") == bgs.KIND_IMAGE and bgs.kind_of("x.jpeg") == bgs.KIND_IMAGE
    assert bgs.kind_of("ref.mp4") == bgs.KIND_MOVIE and bgs.kind_of("ref.MOV") == bgs.KIND_MOVIE
    assert bgs.kind_of("notes.txt") is None and bgs.kind_of("") is None and bgs.kind_of(None) is None
    f = bgs.file_filter()
    assert "*.png" in f and "*.mp4" in f and f.count(";;") == 3
    assert bgs.frames_folder(os.path.join("d", "shots", "ref.v2.mp4")).replace("\\", "/").endswith("d/shots/ref.v2_frames")
    for maya in (True, False):
        html = bgs.help_html(maya)
        assert u"背景" in html and u"開始フレーム" in html and "%s" not in html
    assert u"連番の絵 (jpg) に変換" in bgs.help_html(True) and u"そのまま読みます" in bgs.help_html(False)


def test_composition_guide_background_fit():
    """背景: 画面への合わせ方 (全体を入れる・画面を埋める・引き伸ばす)。"""
    for fw, fh in ((1.0, 9 / 16.0), (1.0, 1.0), (0.5, 1.0)):
        fa = fw / fh
        for ia in (16 / 9.0, 4 / 3.0, 1.0, 0.5, 2.39):
            w, h = bgs.fit_size(fw, fh, ia, bgs.FIT_CONTAIN)
            assert _close(w / h, ia, 1e-9) and w <= fw + 1e-12 and h <= fh + 1e-12      # 縦横比はそのまま・はみ出さない
            assert _close(w, fw) or _close(h, fh)                                        # どちらかが画面いっぱい
            w, h = bgs.fit_size(fw, fh, ia, bgs.FIT_COVER)
            assert _close(w / h, ia, 1e-9) and w >= fw - 1e-12 and h >= fh - 1e-12      # 余白ができない
            assert _close(w, fw) or _close(h, fh)
            assert bgs.fit_size(fw, fh, ia, bgs.FIT_STRETCH) == (fw, fh)
            if _close(ia, fa):
                assert bgs.fit_size(fw, fh, ia, bgs.FIT_CONTAIN) == bgs.fit_size(fw, fh, ia, bgs.FIT_COVER)
    assert bgs.fit_size(16.0, 9.0, 0.5, bgs.FIT_CONTAIN) == (4.5, 9.0)
    assert bgs.fit_size(16.0, 9.0, 0.5, bgs.FIT_COVER) == (16.0, 32.0)


def test_composition_guide_background_sequence():
    """背景: 連番の絵の見つけ方と、フレーム → 絵の番号。"""
    names = ["plate.0003.png", "plate.0004.png", "plate.0006.png", "plate.0007.PNG", "plate.png", "plate.03.png",
             "other.0001.png", "plate.0005.jpg", "notes.txt"]
    seq = bgs.sequence_of(os.path.join("d", "plate.0004.png"), names)
    assert seq["start"] == 3 and seq["end"] == 7 and seq["count"] == 5 and seq["missing"] == 1
    assert seq["first"] == os.path.join("d", "plate.0003.png")
    assert bgs.sequence_of(os.path.join("d", "other.0001.png"), names) is None     # 1 枚だけ
    assert bgs.sequence_of(os.path.join("d", "plate.png"), names) is None          # 番号が無い
    assert bgs.sequence_of(os.path.join("d", "plate.03.png"), names) is None       # けた数が違う物は別
    assert bgs.sequence_of(os.path.join("d", "clip.0001.mp4"), ["clip.0001.mp4", "clip.0002.mp4"]) is None
    assert bgs.sequence_of("shot_010.jpg", ["shot_010.jpg", "shot_011.jpg", "shot_012.jpg"])["count"] == 3
    assert bgs.sequence_of("img12.png", ["img12.png", "img13.png"])["start"] == 12
    assert bgs.split_number(os.path.join("d", "a.b.0012.png")) == ("d", "a.b.", "0012", ".png")
    assert bgs.split_number("still.png") is None
    d = tempfile.mkdtemp()
    try:                                                                            # フォルダを読む
        for n in (1, 2, 3):
            open(os.path.join(d, "f.%03d.png" % n), "w").close()
        assert bgs.sequence_of(os.path.join(d, "f.002.png"))["count"] == 3
        assert bgs.sequence_of(os.path.join(d, "none", "f.002.png")) is None
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # 開始フレームに最初の絵。前は最初の絵、後は最後の絵のまま
    assert [bgs.sequence_frame(f, 1, 3, 5) for f in (-4, 1, 2, 5, 6, 40)] == [3, 3, 4, 7, 7, 7]
    assert [bgs.sequence_frame(f, 10, 1, 10) for f in (1, 10, 14, 19, 20)] == [1, 1, 5, 10, 10]
    assert bgs.sequence_frame(5, 1, 7, 1) == 7 and bgs.sequence_frame(5, 1, 7, 0) == 7


def test_composition_guide_movie_cache():
    """動画 → 連番: 前の変換の結果の使い回しと、取りこぼしの穴埋め (Qt が無くても動く部分)。"""
    assert movie.available() in (True, False)
    d = tempfile.mkdtemp()
    try:
        src = os.path.join(d, "ref.mp4")
        with open(src, "wb") as f:
            f.write(b"0" * 100)
        folder = bgs.frames_folder(src)
        assert os.path.basename(folder) == "ref_frames" and movie.cached(src) is None
        os.makedirs(folder)
        for n in (2, 3, 6):
            with open(os.path.join(folder, movie.FRAME_NAME % n), "wb") as f:
                f.write(b"frame%d" % n)
        assert movie._fill_gaps(folder, {2, 3, 6}, 6) == 3
        read = lambda n: open(os.path.join(folder, movie.FRAME_NAME % n), "rb").read()  # noqa: E731
        assert [read(n) for n in range(1, 7)] == [b"frame2", b"frame2", b"frame3", b"frame3", b"frame3", b"frame6"]
        info = dict(movie._stamp(src), version=movie.INFO_VERSION, count=6, fps=24.0, width=4, height=2)
        with io.open(os.path.join(folder, movie.INFO_FILE), "w", encoding="utf-8") as f:
            f.write(u"%s" % __import__("json").dumps(info))
        got = movie.cached(src)
        assert got and got["cached"] and got["count"] == 6 and got["first"] == os.path.join(folder, movie.FRAME_NAME % 1)
        assert movie.convert(src)["cached"]                       # 変換し直さない (Qt を使わない)
        os.remove(os.path.join(folder, movie.FRAME_NAME % 6))     # 絵が欠けていたら使わない
        assert movie.cached(src) is None
        with open(os.path.join(folder, movie.FRAME_NAME % 6), "wb") as f:
            f.write(b"x")
        with open(src, "wb") as f:                                # 動画が変わっていたら使わない
            f.write(b"0" * 101)
        assert movie.cached(src) is None
        with open(os.path.join(folder, "keep.txt"), "w") as f:
            f.write("mine")
        movie._clear(folder)                                      # このツールが作った名前の物だけ消す
        assert os.listdir(folder) == ["keep.txt"]
        try:
            movie.convert(os.path.join(d, "none.mp4"))
            assert False
        except movie.MovieError:
            pass
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_composition_guide_is_independent():
    """ほかのツール (Dummy Effect Maker) を読み込まない。Maya・Blender が無くても読み込める。"""
    root = os.path.join(REPO, "composition_guide")
    for folder, _, files in os.walk(root):
        for name in files:
            if name.endswith(".py"):
                text = io.open(os.path.join(folder, name), encoding="utf-8").read()
                assert "dummy_effect_maker" not in text, name
    assert composition_guide.maya_backend() is None        # Maya の外
    assert composition_guide.__version__.count(".") == 2


def test_composition_guide_dist_zips():
    """配布用の zip: Maya 用は install.mel から入れる形 (Blender のコードは入れない)、Blender 用はアドオン。"""
    import zipfile
    sys.path.insert(0, os.path.join(REPO, "scripts"))
    import build_dist
    d = tempfile.mkdtemp()
    try:
        maya_zip, blender_zip = build_dist.build_composition_guide(d)
        ver = composition_guide.__version__
        assert os.path.basename(maya_zip) == "CompositionGuide_maya_%s.zip" % ver
        assert os.path.basename(blender_zip) == "CompositionGuide_blender_%s.zip" % ver
        top = "CompositionGuide_maya_%s/" % ver
        names = zipfile.ZipFile(maya_zip).namelist()
        assert all(top + n in names for n in ("install.mel", "composition_guide_install.py", "INSTALL.txt",
                                              "composition_guide/__init__.py", "composition_guide/lines.py",
                                              "composition_guide/maya_guide.py", "composition_guide/ui/window.py",
                                              "composition_guide/background.py", "composition_guide/movie.py",
                                              "composition_guide/maya_background.py"))
        assert not [n for n in names if "/blender/" in n or n.endswith(".pyc") or "__pycache__" in n
                    or "dummy_effect_maker" in n]
        text = zipfile.ZipFile(maya_zip).read(top + "INSTALL.txt").decode("utf-8-sig")
        assert ver in text and u"install.mel" in text and "\r\n" in text   # 版入り・メモ帳で読める (CRLF)
        names = zipfile.ZipFile(blender_zip).namelist()
        assert "composition_guide_addon/__init__.py" in names
        assert "composition_guide_addon/INSTALL.txt" in names
        assert "composition_guide_addon/composition_guide/blender/__init__.py" in names
        assert "composition_guide_addon/composition_guide/lines.py" in names
        assert "composition_guide_addon/composition_guide/background.py" in names
        assert not [n for n in names if "dummy_effect_maker" in n or "__pycache__" in n
                    or "/ui/" in n or n.endswith(("maya_guide.py", "maya_background.py", "movie.py"))]   # Maya 用のコードは入れない
        init = zipfile.ZipFile(blender_zip).read("composition_guide_addon/__init__.py").decode("utf-8")
        assert '"version": %r,' % (tuple(int(n) for n in ver.split(".")),) in init
        # Dummy Effect Maker の zip には、構図ガイドは入らない
        dfx_maya, dfx_blender = build_dist.build(d)
        for z in (dfx_maya, dfx_blender):
            assert not [n for n in zipfile.ZipFile(z).namelist() if "composition" in n]
    finally:
        shutil.rmtree(d, ignore_errors=True)
