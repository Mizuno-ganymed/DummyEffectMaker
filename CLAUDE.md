# Dummy Effect Maker — 開発メモ (Claude Code 用)

プレビズ用のダミーエフェクトを作るツール群。Maya 版 (PySide のランチャー) と Blender 版 (アドオン) があり、
同じパラメータ・同じ計算・同じ書き出しの形式。使い方とエフェクトごとの説明は README.md、受け渡し形式は docs/exchange_format.md。

このリポジトリにはツールが 3 つある (**たがいに読み込まない**。片方だけ入れても動く。zip も版も別):

- `dummy_effect_maker/` … Dummy Effect Maker (この文書の大部分)
- `hik_to_unreal/` … HumanIK のキャラクターを全部 Unreal のシーケンサーへ (Maya と Unreal の 2 ファイル。使い方は hik_to_unreal/README.md、
  テストは `python tests/hik_to_unreal_verify.py`。版は `hik_to_unreal/__init__.py`、zip のインストーラは `scripts/dist/hik_to_unreal/`)
  - 動く BG とエフェクトの書き出し・読み込みは、Dummy Effect Maker の `exchange.py`・`export_models.py`・`export_objects.py`・`import_shot.py` の
    **写し** (`hik_to_unreal/_dfx/`)。写しは手で直さず、元を直して `python scripts/build_dist.py --sync` (単体テストが同じ中身かを確かめる。
    zip を作る時は自動)。元を直したら `tests/hik_to_unreal_verify.py` も通す (`export_models`・`import_cache`・`make_material`・
    `assign_materials`・`add_material_tracks` を直接呼んでいる)
  - 動く BG の FBX は `_MovingBackground` (部品ごとの仮の骨 + メッシュの写し。大きさが変わる部品は先の骨に分ける = Unreal は親の大きさで
    子の位置がゆがむため)。作った物を元の形と比べて、ずれたら Alembic に回す。`is_static` にはシェイプも渡す
    (トランスフォームだけだと、メッシュの変形を「動かない」と見まちがえる)
  - バインドポーズの FBX は `_export_bind_pose` (骨格とメッシュの写し。ポーズは skinCluster の bindPreMatrix)。元と同じ名前で書くため、
    一番上で名前がぶつかる元のノードは、書き出す間だけ名前を変える。リファレンスの物に setAttr しない (リファレンスの編集が残る)
  - 図付きの説明書は `hik_to_unreal/manual.html` (1 ファイルで完結。ウインドウの「説明書」ボタンが開く。zip の一番上にも入る)。
    ウインドウの項目・動きを変えたら README と一緒に直し、版を上げたら説明書の版も直す (単体テストが確かめる)。
    ウインドウの絵は中に埋め込んだ画像なので、項目を変えたら撮り直す
- `composition_guide/` … 構図ガイド (下の「構図ガイド (独立したツール)」。0.3.0 までは Dummy Effect Maker のカメラ タブにあった)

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
- **Unreal Engine への持ち出し** (シーン → 書き出し (Unreal 用)。形式は docs/exchange_format.md):
  - `tools/export_shot.py` … ショットの JSON (タイミング・配置・パラメータ)。「モデルも書き出す」が ON なら `tools/export_models.py` も呼ぶ
  - `tools/export_models.py` … エフェクトごとの Alembic (形と動き。ワールド空間・表示/非表示込み) と、マテリアルの説明
    (色・不透明度・テクスチャ・アニメ調の 2 色) を JSON の `effects[].model` に。Maya 版だけ
  - `tools/export_objects.py` … 「選択したモデルも書き出す」(エフェクト以外のモデル → JSON の `objects[]`)。選択からモデルを決める・
    動かない物の見分け (上流をたどる。迷ったら「動く」)・普通のマテリアル → 色とテクスチャ。Alembic の書き出しは `export_models` と共通。
    モデルの下に入っているエフェクト・カメラは、書き出す間だけテンプレートにして外す (`-renderableOnly`)
  - `unreal/import_shot.py` … Unreal Engine の中で動く読み込みスクリプト。**単独で動く** (`dummy_effect_maker` を import しない。
    単体テストがソースを見て確かめる)。書き出しのたびに、書き出し先へ `import_DFX_to_unreal.py` としてコピーする。
    `unreal` が無くても読み込めて、計算の関数 (空間の変換・枠の名前 → マテリアルなど) は単体テストで確かめる
  - マテリアルの見分けは、Alembic のフェースセットの名前 (= シェーディンググループの名前 → Unreal のマテリアルの枠の名前)。
    書き出す間だけ面を 2 組に分ける仕組み (`export_models._export_with_temporary_changes`。下の「つまずいた所」)
  - JSON に項目を足す時は、読み込みスクリプトが「知らない項目は無視、無い項目は既定」で動くようにする (形式の番号は 1 のまま)。
    親マテリアル (`M_DummyEffect` / `M_DummyEffectOpaque`) は、すでにあれば作り直さない。パラメータを足したら、
    古い親マテリアルを持つプロジェクトでは効かないので、説明書に「親マテリアルを消して読み込み直す」と書く

### 新しいエフェクトを足す時に触る所

1. `motion.py` に計算 → `tools/<名前>.py` (Maya。MEL) → `blender/tools/<名前>.py`
2. `catalog.py` の `_WEATHER_GROUPS` (天候の仕組みの種類) と、読み込むモジュールの一覧
3. 更新ボタンが天候の「天候を更新」以外なら `tools/_attr_backend.py` の `UPDATE_TOOLS`
4. 読み込み (プリセット) の作り直しが特別なら `tools/preset.py` の `rebuilder`
5. テスト: `tests/test_core.py` (タブの並び・`wx.KINDS` の数・計算)、`tests/maya_verify.py` に節を 1 つ
   (末尾の `SECTIONS` にも足す)、`tests/blender_verify.py` に節を 1 つ (末尾の一覧にも足す)
6. README.md (タブの説明・エフェクトの節・ファイル一覧) と docs/manual.html (図付きの説明書。カードを 1 つ)、
   `manual.py` の `LABEL_ANCHORS` (ツールの名前の始まり → カードの `id`。タブを足したら `TAB_ANCHORS` も)

## 構図ガイド (独立したツール)

- パッケージは `composition_guide/`。**`dummy_effect_maker` を import しない** (単体テストがソースを見て確かめる)。
  逆も同じ (Dummy Effect Maker から構図ガイドを読まない)。共通で使いたい物が出ても、コピーして持つ
- `lines.py` … 線の位置 (画面の (u, v)。左下が (0, 0))・主役を置く目安の点・使い方の文章。`settings.py` … 設定の定義
  (名前・既定値・範囲・どのガイドの時だけ効くか)。どちらも Maya / Blender に依存しない
- Maya 版: `maya_guide.py` (作る・探す・読み書き・消す) と `ui/window.py` (設定 + 図 + 使い方のウインドウ。Maya の外でも開ける)。
  ルートは `compGuideN`、設定は `cg_<名前>` のアトリビュート (全部すぐ反映。更新の仕組みは無い)。ルートの下に無いノード
  (計算のノード・エクスプレッション) は `cgNodes` (メッセージ) につないでおき、消す時に一緒に消す。
  ウインドウは `backend` (= `maya_guide`) だけを通してシーンを触る。選択・シーンの変化は scriptJob で受ける
  (画面なしの mayapy では scriptJob が作れない → `watch` は空の一覧を返す)
- Blender 版: `blender/__init__.py`。線のメッシュ 1 つ (`compGuide`) がチャイルドオブでカメラに付き、設定は
  `Object.composition_guide` (PropertyGroup)。メッシュは**カメラの座標**で作る (画面の枠は `Camera.view_frame`。
  シフト・センサーの合わせ方込み)。作り直すのは「条件」(設定・枠・解像度) が変わった時だけ (メッシュのカスタムプロパティ
  `compguide_signature` と比べる。depsgraph の知らせの中で作り直しても、次は同じ条件なので止まる)
- **背景 (絵・動画)**: 設定・ファイルの種類・連番の見つけ方・合わせ方の式は `background.py` (Maya / Blender / Qt に依存しない)。
  - Maya: `maya_background.py`。カメラのイメージプレーン `compBackgroundN` (設定は `cgb_<名前>`)。大きさ・不透明度・
    手前/奥・連番の番号は、エクスプレッション `compBackgroundN_fit` が決める (`background.fit_size` / `sequence_frame` と**同じ式**。
    片方を変えたらもう片方も)。`imagePlane.fit` は 4 (大きさに合わせる) で、`sizeX/Y` を画面 (水平アパーチャ × 解像度の縦横比) から出す。
    ウインドウは `backend.background` (= `maya_guide.background`) を通して触る
  - **Maya は mp4 をイメージプレーンに直接貼れなかった** (画面なしの描画で何も出ない) ので、`movie.py` が Maya の中の Qt
    (PySide6 の QtMultimedia。Maya 2025 以降) で連番の jpg に変換する。絵の番号はフレームの時刻から決める
    (保存が間に合わずフレームが飛んでも、後ろがずれない)。結果は動画の隣の `<名前>_frames` (frames.json で使い回す)
  - **イメージプレーンのパスは `|cam|camShape->|compBackground1`** (`->` が入る)。`"|"` で切って親をたどる所は、
    途中の名前がノードにならないので `cmds.objExists` で確かめる (`maya_guide.selected_guides`)
  - `useFrameExtension` を ON にすると Maya が時間を `frameExtension` に自動でつなぐ → 外してからエクスプレッションをつなぐ
  - Blender: `blender/__init__.py` の「背景」の節。カメラの `background_images` に 1 つ足す。どれがこのツールの物かは、
    カメラのデータの `composition_guide_background.image / .clip` と同じデータを指す背景画像、で見分ける
    (だから絵・動画は毎回新しく読む。使う人が貼った同じ絵と取り違えない)。背景画像を消す前に `entry.image = None` にする
    (消すだけでは「使っている数」が減らず、データが残る)
  - テストの絵は一時フォルダに作る。動画は `tests/data/clip.mp4` (Maya のテストは一時フォルダにコピーしてから変換する。
    リポジトリの中に `_frames` フォルダを作らない)
- 前の版の `dfx_compGuideN` は扱わない (`catalog.VIEW_ONLY_TYPES` に種類名だけ残してあり、Dummy Effect Maker の
  ベイク・書き出しの「すべて」に巻き込まない)
- 版は `composition_guide/__init__.py` の `__version__` (Dummy Effect Maker の版とは別に上げる)
- 使い方は README.md の「構図ガイド (独立したツール)」と、zip に入る `scripts/dist/composition_guide/INSTALL_*.txt`
  (図付きの説明書 docs/manual.html は Dummy Effect Maker の物。構図ガイドは「別のツールになった」という案内だけ)

## 配布

- `python scripts/build_dist.py` で `dist/` に Maya 用 (install.mel をドラッグで入れる) と Blender 用 (アドオン) の zip。
  2 つのツールの分で 4 つできる (`build()` は Dummy Effect Maker、`build_composition_guide()` は構図ガイド、`build_all()` は両方)。
  構図ガイドのインストーラ・説明書は `scripts/dist/composition_guide/`
  版は `dummy_effect_maker/__init__.py` の `__version__` (上げる時は docs/manual.html の 2 か所と
  scripts/blender_addon.py の `bl_info` も同じ番号に。説明書の版は単体テストが確かめる)。インストーラ・説明書は `scripts/dist/`
- 図付きの説明書 `docs/manual.html` も両方の zip に入る (1 ファイルで完結。外部の読み込みなし)。zip の一番上 (入れる前に読む用) と、
  `dummy_effect_maker/manual.html` (ツールの「説明書」ボタンが開く) の 2 か所。元は docs/ の 1 つだけ (リポジトリではそれを開く)。
  ツール・パラメータを変えたら README と一緒にこちらも直す
- 配る相手は社内・チーム (説明書は日本語。ライセンス表記は無し)

## テスト

| テスト | 動かし方 | 時間 |
| --- | --- | --- |
| 単体 (Maya・Blender 不要。3 つのツールとも) | `python tests/run_unit.py` | 数秒 |
| Maya 版 (全部) | `PYTHONIOENCODING=utf-8 "C:/Program Files/Autodesk/Maya2027/bin/mayapy.exe" tests/maya_verify.py` | 約 10 分 |
| Maya 版 (一部) | 上の最後に節の名前の始まりを付ける (例: `t53 t45_`) | — |
| Blender 版 | `"C:/Program Files/Blender Foundation/Blender 5.1/blender.exe" -b --factory-startup --python tests/blender_verify.py -- <リポジトリ>` | 約 1 分 |
| Blender 版 (集中線・スピードライン) | 上の `blender_verify.py` を `blender_verify_lines.py` に | 約 1 分 |
| 配布物 (Maya) | `mayapy tests/verify_dist.py maya` (zip を作って一時フォルダに入れて動かす。3 つのツールとも) | 約 30 秒 |
| 配布物 (Blender) | `blender -b --factory-startup --python tests/verify_dist.py -- blender` | 約 30 秒 |
| Unreal Engine への持ち出し | `python tests/unreal_verify.py` (mayapy で書き出し → Unreal Engine を画面なしで起動して読み込み。Unreal が無ければ SKIP) | 約 5 分 |
| 構図ガイド (Maya) | `PYTHONIOENCODING=utf-8 mayapy tests/composition_guide_maya_verify.py` (後ろに `c08 c11` などで一部だけ) | 約 1 分 |
| 構図ガイド (Blender) | `blender -b --factory-startup --python tests/composition_guide_blender_verify.py` | 約 10 秒 |

- 長いテスト (Maya の全部) はバックグラウンドで動かす
- 変更したら、少なくとも単体と、関係する Maya の節・Blender を通してから渡す。最後に Maya の全部も通す
- mayapy のテストは、最後に `maya.standalone.uninitialize()` してから終わる (`os._exit` でそのまま抜けると Maya が落ちて、
  一時フォルダに回復用のシーン `…[回復-…].ma` を残す)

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
- **`dfx_camera` につながった物がカメラとは限らない** (画ぶれ・手ブレは、キャラクターなどカメラ以外にも付けられる)。
  カメラのシェイプがあるかを確かめてから使う (書き出しがエラーで止まった)
- 透明度は `outTransparency`。surfaceShader の色に不透明度を掛けない (`wx.flat_shader` の説明)
- transform の `boundingBoxMin/Max` は**親の空間** (シェイプのものはローカル)
- **`exactWorldBoundingBox` は、回転した物だと大きめに出る** (ローカルの箱を回した箱)。ほかのソフトと大きさを比べる時は、
  頂点のワールド位置 (`xform -q -ws -t <メッシュ>.vtx[*]`) から測る (Unreal Engine と比べて 1 割ずれて見えたが、頂点で測ると 0.005 センチ以内)。
  Unreal Engine のジオメトリ キャッシュの大きさは「今のフレームと次のフレームを合わせた箱」
- Blender のテストは `--factory-startup` の空のシーンで動かす。描画の確認は `tests/` 外の一時フォルダに出す
- **AbcExport の `-writeFaceSets` は、「オブジェクト全体」へのシェーディンググループの割り当てを書かない**。全部の面をフェースごとに
  割り当て直しても、Maya が「オブジェクト全体」に戻すので同じ。最後の面だけ別のグループ (同じシェーダー) に移して 2 組に分けると書かれる。
  **インスタンスは、パスごとに分けないと、そのパスにしか書かれない** (ファイルの中に名前があるかだけ見て「足りる」と早合点した)。
  パスごとの `sets -forceElement` は数に対して 2 乗で遅くなる (100 個 1.5 秒、200 個 5 秒、800 個で分単位) → 一番多いグループは
  分けずに「既定のマテリアル」として伝える (`export_models.plan_split`)
- **Alembic (Maya の書き出しも、Unreal Engine の読み込みも) は、日本語の入ったパスを開けない** → 英数字だけの一時フォルダを通す
- **Unreal Engine の Alembic の読み込み**: 5 角形以上の面があるとメッシュごと読まない (書き出す間だけ三角形に分ける)。
  「トラックを 1 つにまとめる」(flatten) だと、マテリアルの枠はフェースセットの名前ごと (無いメッシュは `NoFaceSetName`)。
  まとめないと、メッシュごとに枠ができて (雨 800 個 = 枠 800 個)、見えているフレームしか入らず、短いキャッシュが繰り返される
- **Unreal Engine の Alembic の読み込みは、動かないメッシュも全フレーム分の形を持つ** (背景を 120 フレームで読むと 120 倍)
  → 動かないモデルは 1 フレーム分だけ書く (`model.frames`)。短いキャッシュはくり返されるので、見た目は同じ
- **`MRenderUtil.sampleShadingNetwork` は、シェーダーの入力 (`lambert1.color`) を渡すとでたらめな値を返す** (エラーにならない)。
  つながっている元の出力 (`file1.outColor`) を渡す (`export_objects._sample_input`)
- **ジオメトリ キャッシュは、長さちょうどの時刻で頭に戻る** → 最後のフレームの次まで書き出す (`models.frames`)
- **Unreal Engine の Python でマテリアルの枠を入れた後は、必ず保存する** (`cache.modify()` しても「変更あり」にならず、
  エディタを開き直すと既定のマテリアルに戻った)。マテリアル インスタンスを使い回す時は、前の値を消してから入れる
- **Unreal Engine を画面なしで動かす**: `UnrealEditor-Cmd.exe <uproject> -ExecutePythonScript=<py> -unattended -nosplash -nopause
  -RenderOffscreen -stdout` (スクリプトが終わるとエディタも終わる。描画はできない)。描画まで確かめる時は、プロジェクトの
  `Content/Python/init_unreal.py` からスクリプトを呼び、`register_slate_post_tick_callback` で数ティック待ってから
  シーンキャプチャで撮って `quit_editor` する (`-ExecCmds="py ..."` は終わらなかった)。キャプチャは自動露出を切る
  (暗い画面だと白く飛ぶ)。一時フォルダのプロジェクトを使い、ユーザーのプロジェクトには触らない
- **Maya の `Render -r hw2` では、samplerInfo.facingRatio のランプ (アニメ調の 2 色) が、カメラに関係ない向きで塗り分けられる**。
  Unreal 側 (正面は色・ふちは影の色) と見比べる時に、違って見えても仕組みの違いではない
