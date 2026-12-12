# 変更履歴

## v2026.12.12.1 (2026-12-12)

- **Qt Quick 候補パネルのトレイアイコン維持修正**: Fcitx 5 の `NotificationItem` が `enable()` / `disable()` を参照カウンタで管理する仕様に対し、`QuickUI::resume()` 内の重複した `classicui->suspend()` 呼び出しと `QuickUI::hideFallback()` 内の対にならない `notificationitem->enable()` 呼び出しを削除し、UI 切り替えや Fcitx 5 再起動でトレイアイコンが消える・カウンタが不整合になる不具合を修正しました。あわせて `QuickUI::updateFallback()` で停止中 `ClassicUI` への非 `InputPanel` 更新転送を抑止し、`tests/verify_quick_panel.py` にライブ SNI アイテムの一意性および `NotificationItem` 不整合ログ不在の結合検証を追加しました。

## v2026.12.10.1 (2026-12-10)

- **日英自動混在入力のローマ字判定改善**: `えでぃた`（`edelita`）のように `l` 付き小書き母音（`la` / `li` / `lu` / `le` / `lo`）を含むカタカナ語が `絵deliた` のように英単語へ誤分割される不具合を修正しました。直前モーラが日本語由来の組み合わせ（`te` / `de` の後の `li`、`fu` / `hu` / `ku` / `tu` / `tsu` / `u` / `vu` の後の小書き母音、`to` / `do` の後の `lu`、促音付き含む）のときだけ小書き母音を受理し、`file` / `line` / `linux` / `like` / `delete` / `deliver` などの英単語判定を維持しています。あわせて衝突のない拡張ローマ字（`cyi` / `cye` / `twu` / `dwu` / `xn` など）を追加しました。

## v2026.12.08.2 (2026-12-08)

- **`--systemd-dir` オプションの追加**: `install` / `update` / `uninstall` で systemd ユーザーユニット（`natsc-inference.service` / `natsc-candidate-ui.service`）の書き出し先を明示指定できるようにし、`~/.config/systemd/user/` のシンボリックリンク保護を保ったまま dotfiles 管理下の実体ディレクトリへ配置可能にしました。通常の管理対象ユニット更新時に `.service.bak` を残さないようにしています。
- **`update` サブコマンド（`./install.sh update` / `make update`）の追加**: 導入オプション（`systemd_dir`、`with_latin`、`with_themes`、`with_candidate_ui`、`with_icons`）を `$XDG_DATA_HOME/natsc/install-state.json` へ記録し、以降の更新およびアンインストール時に引き継げるようにしました（記録が無い既存環境では配置済みファイルから自動推定します）。

## v2026.12.08.1 (2026-12-08)

- **日本語ライブ変換・日英自動混在・C++ コア修正**: ライブ変換中（`live_conversion()`）のハイライトで日英自動混在判定が崩れる不具合、混在入力の途中無効化による未確定文字列消失、大文字・`live_conversion_delay_msec=0` 時の日本語リプレイ誤変換、同一秒内のユーザー辞書更新取りこぼしを修正。設定 GUI の null 参照・ピクセルフォント対応・`/proc/self/exe` 再起動、辞書 CLI の読み取り専用 `list` 無ロック化、プロンプト NFKC 展開後の 8192 バイト上限調整を実施。
- **Qt Quick 候補パネル安定化**: `CandidatePanel.qml` のバインディングループ解消と補助文 2 行上限、`OffscreenScene` 終了時の QML 破棄リーク・null `TypeError` 解消、KWin 再起動時の自動再接続、リサイズ後の画面外即時クランプ、マルチモニタ中央座標判定、Wayland ホイール速度修正および `wl_seat` 再バインド・ポインタモーション集約を実施。
- **インストーラー・ランタイム・CI / リリース基盤**: `install.sh` の Python 3.11+ 事前検証・引数事前解釈・`curl | sh` 時の `/dev/tty` 再接続、Debian / Ubuntu での `apt update` 後パッケージ再評価、`PySide6` venv 導入条件の厳格化とバージョン上限固定、`install_runtime.py` の systemd ユニットハッシュ追跡、`run_local.py` の認証付き `/health` 起動タイムアウト、`Makefile` の `ld.lld` 対応、`release.yml` のタグ・Latin 検証修正、5 ディストロ CI のテスト拡充（`make -C latin check` + 18 テストモジュール）を実施。
- **Natsc Latin と保守整理**: `SelectionHistory` の WAL 化・eviction 改善・`openat` 堅牢化、利用不能モデル／履歴の再試行、複数語スペル修正候補のコンテキスト分割、不正 UTF-8 接頭辞ガード、古い `experiments/candidate-ui/` の削除を実施。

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
