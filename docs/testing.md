# 検証と既知の制約

Natsc の自動テストおよび結合試験は、普段利用しているデスクトップの設定・辞書・履歴へ影響を与えないよう隔離された一時プロファイル・D-Bus セッションを使用して実行します。

## テストの実行

| テスト対象 | コマンド | 内容・追加で必要な依存 |
| --- | --- | --- |
| 単体テスト全般 | `make test` | Python 単体テスト（`QT_QPA_PLATFORM=offscreen`）および Bazel ネイティブテスト（`//natsc_mixed:mixed_test`、プロンプト・ソケット・設定クライアント等） |
| 日本語基本結合 | `make smoke` | Fcitx テスト入力欄を起動し、Space なし変換・表示と Enter 確定の一致・フォーカス移動後の古い結果取り消しを検証 |
| 設定・辞書 GUI | `make test-gui` | 隔離 D-Bus / プロファイルでのネイティブ設定 GUI（`verify_full_settings.py`）および辞書 GUI（PySide6 が必要） |
| 辞書 CLI | `make test-dictionary` | ユーザー辞書 CLI の登録・一覧・削除・正規化・原子的保存・破損時の保護を検証 |
| 日本語候補学習 | `make test-japanese-learning` | 隔離プロファイルでの通常候補の順位学習と再起動後の保持を検証 |
| 外国語補完 | `make test-lexical` | 4 言語のモデル生成・単体試験・Fcitx 結合試験（補完・修正・予測・学習・切替・機密欄除外等） |
| Qt Quick 候補パネル | `make test-candidate-ui` | Wayland ワイヤー試験、オフスクリーン QML・配置試験、Xvfb 上の Fcitx 実接続試験（PySide6、PyGObject、Node.js、`wayland-server`、Xvfb、`python-xlib` が必要） |

ダークテーマでの設定 GUI 検証や Classic UI テーマのキャプチャは個別でも実行できます。

```sh
NATSC_TEST_DARK=1 python3 tests/verify_full_settings.py
python3 tests/preview_candidates.py
```

### AI 結合試験

ローカル推論を起動した状態で、別の端末から結合テストを実行します。

```sh
# 端末 1
python3 scripts/run_local.py

# 端末 2
python3 tests/smoke_model.py
build/smoke_fcitx build/smoke --ai
```

`--ai` は文脈「車が壊れたので」＋`haisha` に対し、Mozc 表示から AI による「廃車」への更新と確定を検証します（テストには固定の合成入力のみを使用します）。

## AI 変換の既知の挙動

- 旧モデルで通っていた文脈「折り紙の作り方です。」＋`kamiwokiru` は、現行の既定モデル `jinen v2 small Q5_K_M` では「髪を切る」を選び、期待する「紙を切る」になりません。この品質ケースは `build/smoke_fcitx build/smoke --ai-paper` で再現できます（現行モデルでは失敗します）。
- `jinen Q8_0` や `Zenz v2.5 medium` との比較結果については[ローカル変換モデルの比較](reports/model-comparison-2026-10-27.md)を参照してください（精度とレイテンシのバランスから既定は Q5_K_M を維持しています）。
- 逆変換による厳密な読み保持の検証を有効にしているため、生成側が出力した正しい表記であっても読み検証で拒否される場合があります。

## 対応環境と既知の制約

### 検証済み環境

- **OS・Fcitx・コンパイラ（デスクトップ実機）**: CachyOS、Fcitx 5.1.23、GCC 16 を中心に検証しています。
- **複数ディストロ自動検証（GitHub Actions）**: Ubuntu 24.04（Fcitx 5.1.7）・Debian 13（Trixie）・Fedora・Arch Linux・openSUSE Tumbleweed のコンテナ／ランナー環境で、フルビルド、`make smoke`、およびクリーン環境でのプリビルド導入・`ldd` 共有ライブラリ検査・`PySide6+GI` 読み込み・アンインストールを通し検証しています。
- **手動・結合確認**: Fcitx テスト入力欄での基本・AI 結合動作、Zen Browser 上での候補位置および継続表示（native Wayland 含む）、隔離 Xvfb / D-Bus 環境での GUI・候補パネル検証を実施しています。
- **未網羅の範囲**: すべてのブラウザー・エディター・端末エミュレーターでの長時間常用、異なる拡大率の複数モニター構成、および CachyOS 以外の実デスクトップ環境での網羅的な対話入力確認は完了していません。

### 機能ごとの制約

- **日本語 AI 変換・日英混在入力**: 変換設定は専用画面、Fcitx 固有設定は Fcitx 標準画面で扱い、既存 Mozc の辞書・履歴は自動移行しません。アプリ側がパスワード・機密属性を通知しない場合、属性の検出は保証できません。日英混在入力はひらがな・ローマ字モード時のみ動作します。
- **Qt Quick 候補パネル**: KDE Plasma 6（Wayland / X11）を対象としており、KDE 以外の Wayland コンポジターや `input_method_v2` ホストは対象外（Classic UI へ自動フォールバック）です。X11 / XWayland での日本語開始位置推定では、未観測の折り返しやスクロール等を完全には判別できません。詳細は[Qt Quick 候補パネル](candidate-ui.md#対応範囲と既知の制約)を参照してください。
- **設定・辞書 GUI と Classic UI テーマ**: Qt のデスクトップ配色に依存するため、画面を開いたまま OS テーマを切り替えた場合や特殊なカスタム配色すべてでの表示は未検証です。Classic UI の候補テーマは Classic UI が描画する他の入力方式にも共通適用され、アプリ内の未確定文字の見た目までは変更しません。スクリーンリーダー等の支援技術での検証は未実施です。
- **Natsc Latin**: 英語・フランス語・ドイツ語・ハンガリー語それぞれの入力方式として手動で切り替えて使用します（自動言語判定や Latin 以外の文字体系は対象外）。公開例文コーパスに基づく統計モデルの制約は[外国語の補完](latin.md#データの出典と制約)を参照してください。

## 検証とベンチマーク記録

過去の測定条件・生データ・詳細レポートは[検証・比較レポート一覧](reports/README.md)を参照してください。

## GitHub Actions による自動検証

- **軽量 CI（`.github/workflows/ci.yml`）**: push / PR ごとに実行され、`ubuntu-24.04` およびコンテナ 4 環境（`debian:trixie`・`fedora:latest`・`archlinux:latest`・`opensuse/tumbleweed`）で依存検出、`prepare`、`candidate-ui`、`lexical`、`make -C latin check`、および Bazel 不要の Python 単体テスト（`tests/test_*.py` のうち `test_dictionary_cli.py`・`test_natsc_scorer.py` を除く全件）を検証します。Bazel ビルドを伴う単体テストや結合検証はローカルの `make test` または手動ワークフロー `full-install.yml` で実行します。
- **フルインストール検証（`.github/workflows/full-install.yml`）**: 手動実行（`workflow_dispatch`）専用のワークフローです。対象ディストロ（個別または `all`）ごとに、① `./install.sh --from-source --with-latin` でのフルビルド・`make smoke`・バンドル生成・アンインストール、② 開発ツールなしのクリーンコンテナで `./install.sh --prebuilt-file ... --with-latin` を使った高速導入・全バイナリの `ldd` 共有ライブラリ検証・`PySide6+GI` 読み込み・アンインストールを続けて検証します。
- **リリースビルド（`.github/workflows/release.yml`）**: `v*` タグのプッシュ時または手動公開指定時に 5 環境向けプリビルドアーカイブを検証・生成し、GitHub Releases へ公開します。

[README へ戻る](../README.md)
