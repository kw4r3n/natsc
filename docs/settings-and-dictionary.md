# 設定とユーザー辞書

## Natsc 設定 GUI

Natsc メニューやアプリ一覧の **Natsc 設定** から、Mozc 由来の画面を再利用した専用設定ウィンドウを開けます。構成は次の 6 タブです。

- **一般**: ローマ字・かな入力、句読点・記号、スペース、候補選択、テンキー、キー設定、ローマ字テーブル。
- **辞書**: 学習の設定・消去、文字種ごとの全角・半角ルール、ユーザー辞書 GUI の起動。
- **入力補助**: 自動変換・直接確定、ライブ変換、AI 補正と読み保持など。
- **サジェスト**: 履歴・辞書によるサジェスト、候補数、予測履歴の消去。
- **プライバシー**: シークレットモード等、Linux で利用できる設定。
- **外国語**: 英語・フランス語・ドイツ語・ハンガリー語の有効・無効と、言語ごとの単語補完・スペル修正・次単語予測・学習。

### 即時保存される設定項目

次の項目は変更時に即時保存・反映され、「キャンセル」で元の値に戻りません。

- **候補ウィンドウ**: **Qt Quick**（既定）と **Fcitx 標準（Classic UI）** を選択でき、`ui.ini` の `Candidate/QtQuick` へ保存します。Qt Quick サービス停止中は自動的に標準 UI へ戻り、ここで表示方式を切り替えてもサービスの自動起動設定は変わりません。
- **外国語タブの各項目**: 4 言語それぞれの有効・無効および「単語補完」「スペル修正」「次単語予測」「学習」を個別に切り替えられます（各言語は既定で無効）。`ui.ini` の `Latin_en`・`Latin_fr`・`Latin_de`・`Latin_hu` セクションへ保存します（`Enabled`・`Completion`・`Spelling`・`Prediction`・`Learning`）。学習を無効にしても既存データは削除されません。言語が無効、または候補生成 3 機能をすべて無効にした場合はキー入力をそのままアプリへ渡します。利用には[外国語の補完（Natsc Latin）](latin.md)の導入が必要です。

### 表示言語の切り替え

設定画面・ユーザー辞書画面の **表示言語 / Language** から「システムに従う / System default」「日本語」「English」を選べます。設定は両画面と Fcitx の Natsc メニューで共有され、`ui.ini` の `UI/Language` に保存されます（入力言語そのものとは独立しています）。辞書画面は入力中の内容を保ったまま切り替わり、設定画面は未保存の変更がある場合に破棄を確認したうえで開き直します。アプリ一覧の表記は OS のデスクトップ環境ロケールに従います（[ADR 0007](adr/0007-ui-language.md)）。

### ビルドと起動

ビルドには Qt 6（Core / Gui / Widgets / DBus）および Qt Linguist の `lrelease6`（または `lrelease-qt6`）が必要です。`make build` または `make settings` でビルドできます。起動時には Natsc を読み込んだ Fcitx 5 が動作している必要があります。作業フォルダから直接起動する場合は次を実行します。

```sh
build/mozkey/src/bazel-bin/natsc_settings/natsc_settings
```

変換設定は Natsc 専用の `config1.db` へ原子的に保存し、Fcitx やエンジンの再起動なしで反映されます。保存失敗時に適用済み扱いにせず、キー設定・ローマ字テーブルも保護します。既存 Mozc サーバーの起動や Windows/macOS 固有項目の表示は行いません。

## Fcitx 5 側のアドオン設定

Fcitx 5 のアドオン設定画面（`fcitx5-configtool` の Natsc 設定）では、専用設定画面を開くボタンに加えて Fcitx 連携固有の項目を扱います。

- **Auto-detect Japanese and English in mixed input**（`AutoMixedInput`、既定有効）: ひらがな・ローマ字入力中の日英自動混在入力を切り替えます（[日本語入力と日英混在](japanese-input.md#日英自動混在入力)）。
- **入力中でなければ Esc キーで入力メソッドをオフにする**（既定無効）: 未確定文字がないときの `Esc` で入力メソッドグループの先頭（通常は英語キーボード）へ切り替え、`Esc` 自体はアプリにも渡します。切り替えキーで Natsc へ戻るとモードは元のまま維持されます。
- **初期入力モード・候補の縦表示**などの表示関連オプション。

ライブ変換・AI 補正の待ち時間などの変換設定は専用設定画面（`config1.db`）へ統合されており、旧 `conf/natsc.conf` の設定値で上書きされることはありません。

## ユーザー辞書 GUI と CLI

### ユーザー辞書 GUI

実行には Python の **PySide6** と `gtk-launch`（GTK 3）が必要です。ビルド・配置後はアプリ一覧の **Natsc ユーザー辞書**、設定画面の辞書タブ、または作業フォルダから起動できます。

```sh
make dictionary
python3 scripts/natsc_dictionary_gui.py
```

読み・単語・品詞の登録、一覧検索、選択項目の変更・削除を行えます。変更は 1 回の保存で置き換わり、既存のコメントも保持されます。不正入力や保存失敗時に既存データを上書きしません。

### ユーザー辞書 CLI

`make build` または `make dictionary` で生成される CLI からも同様に操作できます（`make install-runtime` 後は `~/.local/share/natsc/runtime/bin/natsc_dictionary` にも配置されます）。

```sh
natsc_dictionary=build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary
"$natsc_dictionary" add なつすく Natsc PROPER_NOUN
"$natsc_dictionary" list
"$natsc_dictionary" remove なつすく Natsc
```

品詞は省略時 `NOUN` で、`PROPER_NOUN`（固有名詞）、`PERSONAL_NAME`（人名）、`PLACE_NAME`（地名）などの Mozc 定義名を指定できます。カタカナの読みはひらがなへ正規化されます。IME 本体は辞書ファイルの更新時刻を次の操作時に検知し、未保存の候補学習を失わずに日本語ユーザー辞書だけを再読込するため、Fcitx の再起動は不要です。

## 日本語の候補学習

日本語の通常候補の順位学習は Mozc の仕組みを利用します。専用プロファイルでの結合検証（`make test-japanese-learning`）において、「こうしょう→公証」「はし→箸」「きかん→機関」を明示選択した後に 2 位から 1 位へ上がり、別プロセスでの再起動後も保持されることを確認しています。これは AI なしの通常候補の挙動であり、AI 生成候補の順位学習を保証するものではありません。

## データ保存先一覧

Natsc のデータおよび配置物はすべて専用のパスに保存され、既存の Mozc 設定・辞書・学習データには触れません（`XDG_CONFIG_HOME` / `XDG_DATA_HOME` / `XDG_STATE_HOME` が絶対パスで指定されている場合は各ディレクトリ配下を使用します）。

| 用途 | 既定の保存先 | 備考 |
| --- | --- | --- |
| 変換設定 | `~/.config/natsc/config1.db` | 専用設定 GUI の設定（原子的保存） |
| 日本語ユーザー辞書 | `~/.config/natsc/user_dictionary.db` | 「Natsc」辞書として保存 |
| UI・候補方式・外国語設定 | `~/.config/natsc/ui.ini` | `UI/Language`、`Candidate/QtQuick`、`Latin_*` |
| 候補パネル外観設定 | `~/.config/natsc/candidate-ui.ini` | 倍率、一覧幅、説明欄幅、追従待ち時間 |
| 日英混在の修正学習 | `~/.config/natsc/mixed_learning.tsv` | `F10` / `F6` 修正語の記録 |
| 外国語補完の選択学習 | `~/.local/state/natsc/latin-selections.sqlite3` | 明示選択した候補（直近 10,000 組） |
| 導入バックアップ・マニフェスト | `~/.local/state/natsc/backups/` | `./install.sh` / `make install-candidate-ui` 時の退避先 |
| 常用ランタイム一式 | `~/.local/share/natsc/runtime/` | `make install-runtime` の配置先 |
| Qt Quick パネル一式 | `~/.local/share/natsc/candidate-ui/` | `make install-candidate-ui` の配置先 |
| PySide6 用仮想環境（該当時のみ） | `~/.local/share/natsc/venv/` | APT 等に PySide6 がない環境で `./install.sh` が作成 |

設定・辞書 GUI の外観設計と配色規則は [UI デザイン仕様](design.md) を参照してください。

[README へ戻る](../README.md)
