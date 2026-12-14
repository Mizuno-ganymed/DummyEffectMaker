# Dummy Effect Maker — 開発メモ (Claude Code 用)

プレビズ用のダミーエフェクトを作るツール群。Maya 版 (PySide のランチャー) と Blender 版 (アドオン) があり、
同じパラメータ・同じ計算・同じ書き出しの形式。使い方とエフェクトごとの説明は README.md、受け渡し形式は docs/exchange_format.md。

## やり取りの約束

- **日本語**でやり取りする (コード中のコメント・ツールの表示名も日本語)
- コミット・プッシュは**頼まれた時だけ**。コミットメッセージは英語で、最後に
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` を付ける
- 作業ブランチは `claude/gallant-clarke-bdykc4` (`main` はまだ無い)。リモートは
  `https://github.com/Mizuno-ganymed/DummyEffectMaker.git` (旧 URL から転送される)
- テストの成果物をユーザーの Maya プロジェクト・マイドキュメント・環境設定に書かない (一時フォルダを使う)
- 見た目が大事な変更は、Blender で描画した画像を見て確かめてから渡す (EEVEE、一時フォルダに出力)

## 作り

- `dummy_effect_maker/tools/` … Maya 版のツール (BaseTool を継承すると自動で登録。`tab` / `category` / `order` でボタンの場所)
- `dummy_effect_maker/blender/tools/` … Blender 版 (同じ Param 定義を使い、組み立てだけ Blender で行う)
- `dummy_effect_maker/motion.py` … **Maya と Blender で共通の計算** (Y が上の空間)。Blender 版はこれをそのまま呼ぶ
- Maya 版の動きは **MEL のエクスプレッション**で、motion.py と**同じ式を MEL で書き直したもの**。
  片方を変えたら必ずもう片方も変え、tests/maya_verify.py で一致を確かめる
  - 乱数は `wx.mel_hash` (MEL) と `motion.h` / `_weather.hash01` (Python) が同じ式
  - 粒は `wx.chunked_expressions` で 10 個ずつのエクスプレッション。出力は `wx.mel_store_transform`
    ($p / 正規直交の $X $Y $Z / $S / $vis)
- `dummy_effect_maker/composition.py` … 構図ガイドの線と使い方の文章 (Maya / Blender / 使い方のウインドウで共通。画面の (u, v) で書く)
- `dummy_effect_maker/aura.py` … 弾にまとわりつく雷 (ビーム・エネルギー弾の「雷をまとう」) の形とパラメータ (Maya / Blender で共通)
- `dummy_effect_maker/crayon.py` … 集中線・スピードラインの「質感」(クレヨンのかすれ) のパラメータと計算 (Maya / Blender で共通)。
  Maya は solidFractal → setRange (`focus_lines.build_grain`)、Blender はノイズ → Map Range (`blender/tools/focus_lines.add_grain`)。
  ノイズの散らばり・粒の大きさがホストで違うので `MAYA_STATS` / `BLENDER_STATS` / `MAYA_GRAIN_SCALE` で合わせる
  (実際の描画で測った値。Maya は Viewport 2.0)。紙の目の動き「線と一緒」は、Maya は線ごとのメッシュ + テクスチャ参照オブジェクト
  (`focus_lines.grain_copy`。インスタンスは参照を線ごとに持てない)、Blender は頂点の属性 `dfx_grainco`
- `dummy_effect_maker/manual.py` … 図付きの説明書 (docs/manual.html) をツールの中から開く (「説明書」ボタン。Maya はランチャーの右上・
  オプション・アトリビュートエディタ、Blender はサイドバー)。タブ名・ツールの名前の始まり → 説明書の中の場所 (`id`) の表を持つ。
  場所を指定して開く時は一時フォルダの中継ページを通す (Windows では file: の URL の # から後ろが捨てられるため)。
  テストでは `manual._launch` を差し替えて、ブラウザを開かない
- `dummy_effect_maker/tab_notes.py` … タブの一番上に出す説明 (タブ名 → 文。ランチャーと Blender のサイドバーで共通)。タブに説明を足す時はここだけ
- Blender は Z が上。motion.py に渡す前に `mo.yup_vector` / `_wx.yup(matrix)` で Y が上に直す
- `catalog.py` … 全部の種類の一覧 (書き出し・アトリビュートエディタ・プリセットが使う)
- パラメータはルートのカスタムアトリビュート `dfx_<名前>` (Blender はカスタムプロパティ)。種類は `dfxEffectType`
- **0〜1 の割合は画面で 0〜100** (`Param.percent`。float で 0 ≤ minimum < maximum ≤ 1 なら自動)。Param の既定値・範囲、
  ツールの計算 (`v`)・プリセット・書き出しは 0〜1 のまま。変換は `to_display` / `from_display`
  - Maya: 見せる・キーを打つのは `dfx_<名前>_pct` (0〜100)。unitConversion で 1/100 にした隠しの `dfx_<名前>` を MEL・シェーダーが読む。
    値の読み書きは `mu.read_param_values` / `write_param_values` / `param_plug` を通す (`dfx_<名前>` に直接 setAttr できない)。
    テストでは `setp(plug, 0〜1 の値)` を使う
  - Blender: カスタムプロパティを 0〜100 で持ち、`rt.read_params` / `rt.prop_at` が 0〜1 に直す (`dfx_percent` に名前の一覧。
    無いルートは古い版で 0〜1 のまま)
- パラメータの保存・読み込みは全部の種類で共通 (`tools/preset.py`。アトリビュートエディタの「保存」「読み込み」から)

### 新しいエフェクトを足す時に触る所

1. `motion.py` に計算 → `tools/<名前>.py` (Maya。MEL) → `blender/tools/<名前>.py`
2. `catalog.py` の `_WEATHER_GROUPS` (天候の仕組みの種類) と、読み込むモジュールの一覧
3. 更新ボタンが天候の「天候を更新」以外なら `tools/_attr_backend.py` の `UPDATE_TOOLS`
4. 読み込み (プリセット) の作り直しが特別なら `tools/preset.py` の `rebuilder`
5. テスト: `tests/test_core.py` (タブの並び・`wx.KINDS` の数・計算)、`tests/maya_verify.py` に節を 1 つ
   (末尾の `SECTIONS` にも足す)、`tests/blender_verify.py` に節を 1 つ (末尾の一覧にも足す)
6. README.md (タブの説明・エフェクトの節・ファイル一覧) と docs/manual.html (図付きの説明書。カードを 1 つ)、
   `manual.py` の `LABEL_ANCHORS` (ツールの名前の始まり → カードの `id`。タブを足したら `TAB_ANCHORS` も)

## 配布

- `python scripts/build_dist.py` で `dist/` に Maya 用 (install.mel をドラッグで入れる) と Blender 用 (アドオン) の zip。
  版は `dummy_effect_maker/__init__.py` の `__version__` (上げる時は docs/manual.html の 2 か所と
  scripts/blender_addon.py の `bl_info` も同じ番号に。説明書の版は単体テストが確かめる)。インストーラ・説明書は `scripts/dist/`
- 図付きの説明書 `docs/manual.html` も両方の zip に入る (1 ファイルで完結。外部の読み込みなし)。zip の一番上 (入れる前に読む用) と、
  `dummy_effect_maker/manual.html` (ツールの「説明書」ボタンが開く) の 2 か所。元は docs/ の 1 つだけ (リポジトリではそれを開く)。
  ツール・パラメータを変えたら README と一緒にこちらも直す
- 配る相手は社内・チーム (説明書は日本語。ライセンス表記は無し)

## テスト

| テスト | 動かし方 | 時間 |
| --- | --- | --- |
| 単体 (Maya・Blender 不要) | `python tests/run_unit.py` | 数秒 |
| Maya 版 (全部) | `PYTHONIOENCODING=utf-8 "C:/Program Files/Autodesk/Maya2027/bin/mayapy.exe" tests/maya_verify.py` | 約 10 分 |
| Maya 版 (一部) | 上の最後に節の名前の始まりを付ける (例: `t53 t45_`) | — |
| Blender 版 | `"C:/Program Files/Blender Foundation/Blender 5.1/blender.exe" -b --factory-startup --python tests/blender_verify.py -- <リポジトリ>` | 約 1 分 |
| Blender 版 (集中線・スピードライン) | 上の `blender_verify.py` を `blender_verify_lines.py` に | 約 1 分 |
| 配布物 (Maya) | `mayapy tests/verify_dist.py maya` (zip を作って一時フォルダに入れて動かす) | 約 30 秒 |
| 配布物 (Blender) | `blender -b --factory-startup --python tests/verify_dist.py -- blender` | 約 30 秒 |

- 長いテスト (Maya の全部) はバックグラウンドで動かす
- 変更したら、少なくとも単体と、関係する Maya の節・Blender を通してから渡す。最後に Maya の全部も通す

- **Maya の見た目を画像で確かめる**: mayapy でシーンを一時フォルダに保存して、
  `"C:/Program Files/Autodesk/Maya2027/bin/Render.exe" -r hw2 -cam persp -x 960 -y 540 -s 1 -e 1 -of png -im <名前> -rd <出力先> <シーン.ma>`
  (Hardware 2.0 = Viewport 2.0 と同じ描画。画面なしで動く。出力は `<名前>.png.0001`。背景は透明)。
  シェーディングの値だけなら `MRenderUtil.sampleShadingNetwork` (tests/maya_verify.py の `_shade`)。ただしソフトウェアの評価なので
  3D テクスチャの値は Viewport 2.0 と少し違い、テクスチャ参照オブジェクトも見ない

## つまずいた所 (繰り返さないように)

- **シェルのヒアドキュメントで Python を書き換えると `\n` が本当の改行になる** (文字列が壊れる)。
  ツールチップなど `\n` を含む文字列の書き換えは Edit ツールで行う
- **MEL の `{ }` の中で `vector $Y = ...` と宣言すると、外の `$Y` とは別の変数になる**。外で宣言した変数には代入だけする
  (`wx.mel_ortho` は宣言を含むので、ブロックの中で外の変数に使わない)
- **Maya 2027 では addDoubleLinear の種類名が `addDL`** (`cmds.nodeType` の結果)。種類名で探す所は両方入れる
- **motionPath の uValue にアニメーションカーブを直接つなぐと、キーごとに位置マーカーができる**。
  後から setAttr で隠すとリドゥで Maya が落ちる。間に中継ノードを挟む (ビーム (旧名: 追尾弾) の `*_uRelay`)
- **インスタンスごとにマテリアルを変えると Arnold で表示されない**。色を変えるなら、色ごとに別のメッシュ (元) を作る
- 透明度は `outTransparency`。surfaceShader の色に不透明度を掛けない (`wx.flat_shader` の説明)
- transform の `boundingBoxMin/Max` は**親の空間** (シェイプのものはローカル)
- Blender のテストは `--factory-startup` の空のシーンで動かす。描画の確認は `tests/` 外の一時フォルダに出す
