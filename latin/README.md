# latin（Natsc Latin 外国語補完コンポーネント）

英語・フランス語・ドイツ語・ハンガリー語の単語補完、スペル修正、次単語予測、および明示選択による学習を行う Fcitx 5 アドオン `natsclatin` の実装ディレクトリです。

> [!NOTE]
> ビルド・ユーザー領域へのインストール・操作方法・学習データのリセット手順などの利用ガイドは **[docs/latin.md](../docs/latin.md)** を参照してください。

## 構成ファイル

- `addon.cc` / `natsclatin.exports`: Fcitx 5 エンジンアドオン `natsclatin.so`。`ui.ini` の `Latin_<lang>` 設定参照、キー入力処理、Fcitx Spell / Hunspell 連携、機密欄除外を担当します。
- `lexical.cc` / `lexical.h`: モデル形式 2 の SQLite 辞書（単語頻度・bigram / trigram）を用いた補完・予測・スペル候補統合ロジック。
- `history.cc` / `history.h`: 個人用選択履歴データベース（`$XDG_STATE_HOME/natsc/latin-selections.sqlite3`、直近 10,000 組）の読み書き。
- `Makefile`: `natsclatin.so` のビルドと `check` / `smoke` ターゲット定義。
- `data/*.conf`: Fcitx 5 アドオン定義および言語別入力方式定義（`en` / `fr` / `de` / `hu`）。
- `data/source/`: 固定版 Tatoeba 公開例文スナップショットと抽出メタデータ（詳細は `data/source/README.md`）。

## テスト

リポジトリのルートから次を実行します（要 Fcitx 5、SQLite 3、utf8proc、Hunspell の開発用ヘッダーと C++20 コンパイラー）。

```sh
python3 scripts/prepare_lexical.py
make -C latin check smoke
```

## 新しい Latin 系言語の追加方法

1. `scripts/prepare_lexical.py` の `CORPORA` に対応するコーパス定義を追加し、モデルデータを生成します。
2. 生成先と同じディレクトリへ UTF-8 Hunspell 形式の `<言語コード>.aff` および `<言語コード>.dic` を配置します。
3. `LangCode` が一致する入力方式 `.conf` を用意し、Fcitx 5 へ配置します。
4. 「Natsc 設定」の「外国語」タブは既定 4 言語（`en`・`fr`・`de`・`hu`）のみを対象としているため、追加した言語は `$XDG_CONFIG_HOME/natsc/ui.ini`（未設定または相対パス時は `~/.config/natsc/ui.ini`）へ `[Latin_<言語コード>]` セクション（`Enabled=true` 等）を記述して有効化してください。

追加した言語については、別途その言語での品質・動作検証を行ってください。生成データや初期測定の詳細は [docs/benchmarks/lexical-2026-10-28.md](../docs/benchmarks/lexical-2026-10-28.md) および [docs/benchmarks/lexical-de-hu-2026-10-28.md](../docs/benchmarks/lexical-de-hu-2026-10-28.md) を参照してください。
