# ショットの受け渡し形式 (DummyEffectMakerShot, 形式 1)

Maya / Blender のプレビズで作ったダミーエフェクトを、Unreal Engine (Niagara) で仕上げるための
「設計図」のファイル。1 ショット 1 ファイルの JSON (UTF-8)。

- 書き出し: Maya の「シーン → 書き出し (Unreal 用)」(`tools/export_shot.py`)
- 読み書きの共通処理: `dummy_effect_maker/core/exchange.py` (Maya にも Blender にも Unreal にも依存しない)
- エフェクトの種類とパラメータの一覧: `dummy_effect_maker/catalog.py`

基本は**タイミング・配置・パラメータ**を書き、質感は Unreal 側で作る。
タイミングと配置はプレビズが正本 (Unreal で直したものは戻さない)。

Maya の書き出しで「モデルも書き出す」が ON (既定) の時は、プレビズの見た目 (板や丸のメッシュと、その動き・色) も
一緒に書き出す (下の「モデル」)。書き出し先にできる `import_DFX_to_unreal.py` (`dummy_effect_maker/unreal/import_shot.py` のコピー)
を Unreal Engine の「ツール → Python スクリプトを実行」で選ぶと、ダミーの見た目のままレベルシーケンスまで読み込む。

## 空間と単位

| 項目 | この形式の中 |
| --- | --- |
| 座標系 | 右手系・**Z が上** (Blender と同じ) |
| 長さ | **メートル** |
| 時間 | フレーム (`time.fps` で秒に直す) |
| 回転 | 四元数 `[x, y, z, w]` |

元のソフトからの変換 (書き出し時):

| 元 | 変換 |
| --- | --- |
| Maya (Y が上・センチ、既定) | 位置 `(x, y, z)` → `(x, -z, y) × 0.01` |
| Maya (Z が上) | 軸はそのまま、単位だけメートルに |
| Blender | そのまま (Z が上・メートル) |

Unreal への変換 (読み込み時。Unreal は左手系・Z が上・センチ):

| 値 | 変換 |
| --- | --- |
| 位置 | `(x, y, z)` → `(x, -y, z) × 100` |
| 四元数 | `(x, y, z, w)` → `(-x, y, -z, w)` |
| 向き (法線・速さ) | `(x, y, z)` → `(x, -y, z)` (速さは × 100) |

`exchange.to_unreal(position, quaternion)` が同じ計算をする (Unreal の Python から使ってよい)。

**オブジェクトのローカル軸の意味は元のまま**。回転は「オブジェクトのローカル軸が、共通の空間でどちらを向くか」を表す。

- カメラ: ローカル **-Z が前、+Y が上** (Maya も Blender も同じ)。Unreal のカメラは +X が前なので、読み込み時に向きを足す
- ロケータなど: 元のソフトのローカル軸 (Maya のロケータなら、作った時の X / Y / Z)

## 全体

```json
{
  "format": "DummyEffectMakerShot",
  "version": 1,
  "source": {"app": "maya", "app_version": "2027", "scene": "...", "tool_version": "0.1.0",
             "up_axis": "y", "linear_unit": "cm"},
  "space": {"up": "Z", "handedness": "right", "unit": "meter"},
  "time": {"fps": 24.0, "start": 1, "end": 120},
  "cameras": [ ... ],
  "effects": [ ... ]
}
```

`version` がツールより新しいファイルは読み込まない (`exchange.read_shot` がエラーにする)。
項目が増えても読めるよう、知らない項目は無視すること。

## トラック (毎フレームの値)

位置・向きなどの時間で変わる値。全フレームで同じなら 1 つにまとめる。

```json
{"static": true, "t": [x, y, z], "q": [x, y, z, w], "s": [sx, sy, sz]}
```

```json
{"static": false, "frames": [1, 2, 3, ...],
 "t": [[x, y, z], ...], "q": [[x, y, z, w], ...], "s": [[sx, sy, sz], ...]}
```

- `t` 位置 (メートル)、`q` 回転、`s` 拡大縮小 (負なら裏返し)
- 種類によって `visible` (表示)、`focal_length` (焦点距離 mm)、`velocity` / `drift` (風) などが付く
- 値は毎フレーム (`time.start` 〜 `time.end`)。間のフレームは直線補間 (`exchange.track_value`)

## カメラ

```json
{"name": "shotCam1", "film_aperture_mm": [36.0, 24.0], "clip": [0.001, 100.0],
 "track": {"t": ..., "q": ..., "s": ..., "focal_length": ...}}
```

画ぶれ・手ブレを付けたカメラは、ブレ込みの動きになる。書き出すのは、エフェクトにつながったカメラと、
書き出す時に選択していたカメラ。

## エフェクト

```json
{
  "type": "vulcan", "label": "バルカン砲", "group": "bullets", "name": "dfx_vulcan1",
  "baked": false,
  "params": {"interval": 5.0, "color": [1.0, 0.85, 0.4], ...},
  "param_info": {"interval": {"label": "...", "kind": "float", "default": 1.0, "min": 0.01,
                              "live": false}, ...},
  "links": {"dfx_camera": "shotCam1", "dfx_wind": "dfx_wind1"},
  "controls": [{"name": "dfx_vulcan1_target", "role": "child", "shape": "locator",
                "track": {...}}],
  "data": {...}
}
```

| 項目 | 内容 |
| --- | --- |
| `type` | 種類 (下の表)。Unreal 側は種類ごとに Niagara のテンプレートを用意する |
| `group` | 大まかな分類 (`bullets` / `camera` / `burst` / `particles` / `layers` / `motion` / `control`) |
| `params` | ルートのパラメータの値。色は `[r, g, b]` (0〜1)、選択肢は選んだ項目の文字列 (日本語)。不透明度・ばらつきなどの割合は、画面では 0〜100 で見せていても、ここでは 0〜1 |
| `param_info` | パラメータの定義 (表示名・種類・既定値・範囲・選択肢・すぐ反映か) |
| `links` | つながった物 (カメラ・風・付けたオブジェクト・弾のルートなど)。名前は短い名前。画ぶれ・手ブレの `dfx_camera` は「ぶらす物」で、カメラとは限らない (カメラだけが `cameras` に入る) |
| `controls` | 動かして決める物 (ロケータ・範囲の箱・出る場所・中心の円など) の動き。`role` はルートの子なら `child`、つながりならアトリビュート名 |
| `data` | 種類ごとの追加の情報 (下) |

パラメータの単位は元のソフトのまま (例: 速さは「1 フレームに進む距離 (元の単位)」)。
距離のパラメータを使う時は `source.linear_unit` で直す。

### data

| 種類 | data |
| --- | --- |
| 弾 (`homing` / `vulcan` / `energy_ball`) | `bullets`: 弾ごとの `{"name", "track"}`。track に `visible` (爆発で消えた後は false) |
| 爆発 (`explosion`) | `hits`: `{"frame", "bullet" (弾の番号), "position", "normal" (面の外向き)}` |
| 風 (`wind`) | `wind`: トラック。`velocity` (その時の風、メートル / フレーム)、`drift` (流された距離、メートル) |
| 衝撃波 (`shockwave`) | `ring_normal`: トラック。`normal` (輪の面の向き。Maya は中心のロケータのローカル Y、Blender はローカル Z) |
| そのほか | 空 (パラメータと controls から作る) |

## モデル (ダミーの形・動き・色)

「モデルも書き出す」が ON の時だけ付く。ショットの一番上に `models`、メッシュのあるエフェクトに `model`。
OFF の時はどちらも無い (これまでのファイルと同じ)。形式の番号は 1 のまま (知らない項目は無視、の約束どおり)。

```
cut010.json                  ショットのファイル
cut010_models/dfx_nuke1.abc  エフェクトごとの形と動き (Alembic)
cut010_models/hero.abc       一緒に書き出したモデル (エフェクト以外。下の objects)
cut010_models/*.png          テクスチャ (元の絵のコピー、または焼いた絵)
import_DFX_to_unreal.py      Unreal Engine 用の読み込みスクリプト
```

```json
"models": {"format": "alembic", "folder": "cut010_models", "importer": "import_DFX_to_unreal.py",
           "frames": [1, 121], "twin_suffix": "__dfx", "up_axis": "y", "linear_unit": "cm"}
```

| 項目 | 内容 |
| --- | --- |
| `frames` | Alembic に入っているフレームの範囲。**最後のフレームの次まで**書く (Unreal Engine のジオメトリ キャッシュは、長さちょうどの時刻で頭に戻るため) |
| `up_axis` / `linear_unit` | Alembic の中の空間 (元のソフトのまま。JSON の `space` とは別)。ワールド空間で、表示/非表示込み |
| `twin_suffix` | フェースセットの名前の後ろに付くことがある文字 (下) |

```json
"model": {"file": "cut010_models/dfx_nuke1.abc", "default_material": "dfx_nuke1_cloud_matSG",
          "materials": [{"name": "dfx_nuke1_fire_matSG", "shader": "dfx_nuke1_fire_mat",
                         "texture": null, "texture_source": null, "opaque": true,
                         "toon": {"range": [0.45, 0.45]},
                         "track": {"static": true, "color": [1.0, 0.8, 0.35], "shade_color": [0.95, 0.35, 0.08],
                                   "opacity": 1.0, "uv_repeat": [1.0, 1.0], "uv_offset": [0.0, 0.0]}}]}
```

| 項目 | 内容 |
| --- | --- |
| `file` | Alembic (ショットのファイルのフォルダからの場所) |
| `frames` | 動かないモデルの時だけ。この Alembic に入っているフレームの範囲 (`models.frames` の代わり)。1 フレーム分だけなので、くり返して使う |
| `materials[].name` | マテリアルの名前 (Maya のシェーディンググループ)。**Alembic のフェースセットの名前**と同じ |
| `default_material` | フェースセットの無いメッシュのマテリアル (エフェクトの中で一番多く使われている物。無ければ null) |
| `texture` / `texture_source` | テクスチャ (ショットのフォルダからの場所。無ければ null)。`file` = 元の絵のコピー、`baked` = ランプ・ノイズなどを 128 × 128 に焼いた絵 (最初のフレームの見た目。動かない) |
| `opaque` | ずっと不透明か (不透明度が 1 のままで、絵の透明度も使わない)。Unreal 側は不透明のマテリアルにする (前後の重なりが正しく出る) |
| `toon` | アニメ調の 2 色 (見る向きで塗り分ける) の時だけ。`range` は「ふちの色に切り替わる向き (0 = 真横、1 = 正面)」の始まりと終わり (同じ値ならくっきり)。違えば null |
| `track` | 毎フレームの `color` (r, g, b)・`opacity`・`uv_repeat`・`uv_offset` (Maya の place2dTexture と同じ意味)、アニメ調なら `shade_color` (ふちの色) |

見た目は「色 = `color` × テクスチャの色、不透明度 = `opacity` × テクスチャの透明度」。ライティングは無し。

**フェースセットの名前**: Maya の Alembic の書き出しは、メッシュ全体が 1 つのマテリアルだと、フェースセット (= 名前) を書かない。
そこで書き出す間だけ、最後の面を「同じ見た目の、もう 1 つのシェーディンググループ」(名前の後ろに `twin_suffix`) に移して
2 組に分ける (終わったら元に戻す)。読み込む側は、`twin_suffix` を外した名前のマテリアルを入れる。
エフェクトの中で一番多いマテリアルは分けずに、`default_material` として伝える (インスタンスが数百個あっても速い)。
5 角形以上の面は、書き出す間だけ三角形に分ける (Unreal Engine の Alembic の読み込みは 3・4 角形だけ)。

### エフェクト以外のモデル (objects)

「選択したモデルも書き出す」が ON (既定) で、キャラクター・背景などを選択して書き出した時だけ、ショットの一番上に付く。

```json
"objects": [{"name": "hero", "node": "|chars|hero", "model": {"file": "cut010_models/hero.abc", ...}}]
```

| 項目 | 内容 |
| --- | --- |
| `name` | 名前 (Alembic のファイル名と同じ。エフェクトの名前とも重ならない。名前空間の `:` は `_`、同じ名前は後ろに番号) |
| `node` | 元のソフトでのパス |
| `model` | エフェクトの `model` と同じ |

- 普通のマテリアル (lambert・standardSurface など) は、色とテクスチャだけを `materials` に書く。見る向きの陰として、
  `toon` の `range` を `[0, 1]` (なめらか)、`shade_color` を色の 0.35 倍にする
- 動かないモデルは 1 フレーム分だけ書いて、`model.frames` に範囲を書く
- エフェクトが 1 つも無く、`objects` だけのファイルもある (`effects` は空)

### Unreal Engine 側 (import_DFX_to_unreal.py)

`/Game/DummyEffectMaker/<ショットの名前>/` に、`GC_<エフェクト>` (ジオメトリ キャッシュ)・`MI_<マテリアル>`・`T_<テクスチャ>`・
`LS_<ショットの名前>` (レベルシーケンス) を作り、開いているレベルにアクタとカメラを置く。

- `objects` も、エフェクトと同じように扱う (`GC_<名前>`・アクタ 1 つ・トラック 1 本)
- 親マテリアルは `/Game/DummyEffectMaker/M_DummyEffect` (ライティングなし・半透明・両面) と `M_DummyEffectOpaque` (不透明)。
  パラメータは `Color` / `Opacity` / `Texture` / `UVScale` / `UVOffset` / `ShadeColor` / `ShadeMix` / `ToonStart` / `ToonEnd`、
  全体の明るさの `Brightness` (読み込みでは触らない。すでにある親マテリアルは作り直さない)
- 途中で変わる色・不透明度・UV は、レベルシーケンスのマテリアルのトラックにキーを打つ
- Alembic は「トラックを 1 つにまとめる」設定で読む (マテリアルの枠がフェースセットの名前ごとにまとまる)
- 空間: 共通の空間の (x, y, z) メートル → Unreal の (x, -y, z) × 100 センチ。カメラはローカル -Z が前、+Y が上
- 同じショットをもう一度読み込むと、同じ名前の物を作り直す (レベルシーケンスの中も)
- 日本語の入ったフォルダの Alembic は、英数字だけの一時フォルダにコピーしてから読む (Alembic のライブラリの制限)

## 種類の一覧

`catalog.describe_all()` で、全部の種類のパラメータの定義を出せる。

| 分類 | 種類 |
| --- | --- |
| bullets | homing (ビーム。旧名: 追尾弾。弾の先頭の通り道), vulcan (バルカン砲), energy_ball (エネルギー弾) |
| camera | focus_lines (集中線), speed_lines (スピードライン), camera_shake (画ぶれ), hand_shake (手ブレ) |
| burst | shockwave (衝撃波), explosion (爆発) |
| motion | afterimage (残像), smear (スミア), trail (軌跡) |
| control | wind (風) |
| particles | rain, snow, dust, dust_mesh, sparks, spark_trail |
| layers | rain_far, snow_far, fog, fog_depth, ground_fog, ground_crawl |

## 今後

- Blender 版も同じ形式で書き出す (Blender は Z が上・メートルなので、座標はそのまま)
- モデルの書き出しは、今は Maya 版だけ
- 形式を変える時は `FORMAT_VERSION` を上げ、古い形式も読めるようにする
