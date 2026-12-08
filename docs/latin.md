# 外国語の補完（Natsc Latin）

Natsc Latin は、英語（`en`）・フランス語（`fr`）・ドイツ語（`de`）・ハンガリー語（`hu`）の単語補完、スペル修正、次単語予測を行う Fcitx 5 用の入力方式です。日本語の Natsc とは別の入力方式として追加して使用します。

- **完全ローカル・LLM 不使用**: 実行時に LLM やネットワーク通信は使用しません。固定の公開例文コーパス（Tatoeba 由来）とスペル辞書から生成した軽量モデルを使用します。
- **既定で無効**: 導入直後は 4 言語すべてが無効です。「Natsc 設定」の「外国語」タブで、使用する言語と機能（単語補完・スペル修正・次単語予測・学習）を個別に有効化してください（[設定とユーザー辞書](settings-and-dictionary.md#即時保存される設定項目)）。
- **日英混在入力との違い**: 日本語入力中にモード切替なしで英単語を入力したい場合は、日本語 IME 側の[日英自動混在入力](japanese-input.md#日英自動混在入力)を利用できます（生成される `en.sqlite3` は日英混在入力の語彙判定にも利用されます）。

## ビルドとインストール

### 依存関係とビルド

基本の依存関係に加えて **SQLite 3** および **Hunspell** の開発用ヘッダーが必要です。スペル修正は、対象言語の辞書が導入されている場合に Fcitx の Spell アドオンを参照し、残りの候補は生成データに含まれる Hunspell 辞書から補完します。

```sh
make lexical
make test-lexical
```

リポジトリのルートから実行すると、`build/lexical/` 配下にアドオン `natsclatin.so` と 4 言語分のモデル・辞書データ一式が生成され、隔離環境での単体・結合テストが実行されます。

### Fcitx 5 への配置（ユーザー領域）

本体とまとめて一括導入する場合は `./install.sh --with-latin`（ビルド済みバイナリまたはソースビルド）を実行します。Natsc Latin だけを手動でユーザー領域へ配置する場合は次の手順で行います。

自動インストールや既定 IME の切り替えは行いません。Fcitx 5 のデータディレクトリは `$XDG_DATA_HOME`（未設定時は `~/.local/share`）を基準にします。既存のファイルがある場合はバックアップしてから配置してください。

```sh
install -Dm755 build/lexical/addon/natsclatin.so "$HOME/.local/share/natsc/latin/natsclatin.so"
install -Dm644 latin/data/natsclatin.conf "$HOME/.local/share/fcitx5/addon/natsclatin.conf"
sed -i "s|^Library=natsclatin$|Library=$HOME/.local/share/natsc/latin/natsclatin|" "$HOME/.local/share/fcitx5/addon/natsclatin.conf"
install -Dm644 latin/data/natsc-latin-en.conf "$HOME/.local/share/fcitx5/inputmethod/natsc-latin-en.conf"
install -Dm644 latin/data/natsc-latin-fr.conf "$HOME/.local/share/fcitx5/inputmethod/natsc-latin-fr.conf"
install -Dm644 latin/data/natsc-latin-de.conf "$HOME/.local/share/fcitx5/inputmethod/natsc-latin-de.conf"
install -Dm644 latin/data/natsc-latin-hu.conf "$HOME/.local/share/fcitx5/inputmethod/natsc-latin-hu.conf"
mkdir -p "$HOME/.local/share/fcitx5/natsc-latin"
cp build/lexical/share/fcitx5/natsc-latin/* "$HOME/.local/share/fcitx5/natsc-latin/"
```

配置後、Fcitx 5 を再起動し、使用する言語（**Natsc English** / **Natsc Français** / **Natsc Deutsch** / **Natsc Magyar**）だけを Fcitx の入力方式一覧へ追加します。その後、**Natsc 設定** の「外国語」タブで対象の言語を有効にしてください。

> [!NOTE]
> 更新時は入力中の文字を確定し、Fcitx 5 を終了してから上記の配置を行ってください（使用中の `.so` を上書きしないようにします）。またモデル形式は形式 2 のため、アドオン本体と 4 言語のモデルデータをセットで更新してください。

## 操作方法

候補は日本語と同様に Qt Quick 候補パネル（停止時は Classic UI）に表示されます。

- **文字入力**: 単語補完およびスペル修正候補を表示します。
- **`Tab` / `Alt+1〜5` / クリック**: 候補を明示的に選択して確定し、末尾に空白を挿入します。
- **`Space`**: 自動修正を行わず、入力した綴りのまま確定します。
- **`Enter`**: 入力中の文字列をそのまま確定します。
- **`Escape`**: 未確定文字列と候補を取り消します。
- **次単語予測**: 確定した直前 1〜2 語の文脈から次単語の候補を表示し、入力を続けると候補を絞り込みます。

言語が無効、候補生成 3 機能（単語補完・スペル修正・次単語予測）がすべて無効、または辞書データがない場合は、キー入力をアプリへそのまま渡します。設定変更時に未確定文字がある場合はそのまま一度確定します。またパスワード・機密・`NoSpellCheck` 属性の入力欄では補完を行いません。

言語の切り替えは Fcitx のトレイメニューまたは Fcitx 設定のホットキー「Enumerate Input Method Forward」で行います（OS のキーボード配列設定とは独立しており、切り替え時に前の言語の候補と直前 2 語の文脈は破棄されます）。

## 選択学習とリセット

`Tab`・`Alt+1〜5`・クリックで候補を明示選択した場合のみ、言語・正規化した入力・表示語形・選択回数・選択順を端末内に記録し、次回同じ入力で選択候補を上位に提示します（複数回選んだ候補は回数順、同数なら最後に選んだ順）。未入力状態からの次単語選択では直前 2 語の文脈も区別します。通常の `Space`・`Enter`・フォーカス移動による確定や、機密欄での入力は学習しません。

- **保存先**: `$XDG_STATE_HOME/natsc/latin-selections.sqlite3`（未設定または相対パス時は `~/.local/state/natsc/latin-selections.sqlite3`、ディレクトリ `0700`・ファイル `0600`、直近 10,000 組まで保持）
- **異常時の挙動**: 履歴ファイルが破損・読み取り専用であっても公開コーパスによる通常補完は継続し、破損ファイルを上書きしません。

学習データだけをすべて削除したい場合は、Fcitx 5 を終了してから次を実行してください（日本語の辞書・学習や公開コーパスは削除されません）。

```sh
natsc_state_home=${XDG_STATE_HOME:-}
case "$natsc_state_home" in
  /*) ;;
  *) natsc_state_home="$HOME/.local/state" ;;
esac
rm -f -- "$natsc_state_home/natsc/latin-selections.sqlite3"{,-journal,-wal,-shm}
```

## データの出典と制約

- 英語・フランス語の例文は Tatoeba CC0 1.0、ドイツ語・ハンガリー語の例文は著作者表示を保持した Tatoeba CC BY 2.0 FR（各 5 万文）を使用しています（詳細は [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) および `latin/data/source/README.md`）。
- 検索キーには casefold を用いながら、表示はコーパス最頻の元の語形（`Straße`、`groß`、ドイツ語名詞の大文字など）を保持します。
- 限定的な公開例文からの統計モデルであるため、未学習文での次単語 Top-5 一致率は英語 25.49%、フランス語 35.26%、ドイツ語 29.97%、ハンガリー語 23.61% です（詳細は[独洪追加・切替の検証記録](benchmarks/lexical-de-hu-2026-10-28.md)を参照）。
- 自動言語判定や Latin 以外の文字体系、文書全体を参照する予測は含みません。別言語の追加方法は [latin/README.md](../latin/README.md) を参照してください。

[README へ戻る](../README.md)
