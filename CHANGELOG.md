# 変更履歴

## v2026.12.04.1 (2026-12-04)

- **ビルド済みバイナリ配布と高速インストーラー**: Ubuntu 24.04 / Debian 13 / Fedora / Arch 系 / openSUSE Tumbleweed（`x86_64`）向けのリリースバンドル作成・SHA-256 検証・自動取得（`scripts/prebuilt.py`、`./install.sh --prebuilt` / `--prebuilt-file` / `--from-source`、`curl ... | sh` 単体導入）およびランタイム最小依存チェック（`doctor.py --runtime-only`）を追加。
- **複数ディストロ対応と導入体験の改善**: openSUSE（`zypper`）対応、Arch Linux の `libutf8proc` 指定修正、Debian 13 / Ubuntu 24.04 の `libqt6widgets6` / `*t64` および `PySide6` 自動 `venv` 判別、`lrelease` 自動検出、Bazelisk 自動取得（SHA-256 検証付き）、`sudo` ガード、対話での依存導入および完了後の Fcitx 5 再起動・設定起動案内を追加。
- **移植性・ビルド安定化**: Fcitx 5.1.7（Ubuntu 24.04）および最新コンパイラー向け互換修正（`utf8proc_option_t` 明示キャスト、Addon Factory / Text / EventDispatcher / テストヘルパー互換）、`llama.cpp` の埋め込み WebUI（Hugging Face 取得）無効化と並列ビルド改善。
- **GitHub Actions CI / リリース基盤**: push/PR 向け 5 ディストロ軽量 CI（`.github/workflows/ci.yml`）、手動 5 ディストロ実機フル検証（`.github/workflows/full-install.yml`）、タグ公開リリースワークフロー（`.github/workflows/release.yml`）を整備。

## v2026.12.03.1 (2026-12-03)

初回ソースリリース（バイナリ配布は見送り、ソースビルド＋ユーザー領域導入を対象とします）。

- Mozc ベースの日本語ライブ変換と、端末内の `jinen v2 small Q5_K_M` による非同期 AI 文脈補正。
- 依存関係チェッカー（`make doctor`）およびバックアップ・データ保護付きのユーザー領域一括インストーラー／アンインストーラー（`make install` / `make uninstall`）。
- ひらがな・ローマ字入力中にモード切替なしで英単語を混在入力できる日英自動混在入力（`F10` / `F6` 修正学習、`AutoMixedInput` 設定）。
- 日本語 / English の表示言語切り替えに対応した設定 GUI、ユーザー辞書 GUI と CLI。
- Qt Quick 候補パネル（表示倍率・一覧幅・説明欄幅・カーソル追従待ち時間の調整、説明欄スクロール、Classic UI への切り替えとフォールバック）。
- 英語・フランス語・ドイツ語・ハンガリー語の単語補完・スペル修正・次単語予測・明示選択学習（Natsc Latin、各言語は既定で無効）。
- Qt Quick / Fcitx 標準の候補ウィンドウを設定画面から切り替え可能にし、フォールバックから戻る際に標準候補ウィンドウを閉じる制御を追加。

対応環境と既知の制約は[検証と既知の制約](docs/testing.md)、リリース前の確認手順は[公開・リリース手順](docs/releasing.md)を参照してください。
