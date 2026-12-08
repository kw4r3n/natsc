# 公開・リリース手順

バージョン番号・リリースタグを確定し、公開用ソースアーカイブやリポジトリを公開する際の手順です。本リポジトリの検証環境外での動作保証やバイナリ配布を行う場合は、別途対象の検証とライセンス確認が必要です。

過去の確認記録は [2026-10-31 の公開前検証記録](reports/release-readiness-2026-10-31.md) も参照してください。

## 配布物の範囲とライセンス境界

- **ソースアーカイブ**: 新規作成コードには [MIT License](../LICENSE) が適用され、上流由来のコード・パッチ対象部分・固定例文（`latin/data/source/`）・公開モデル・辞書・評価データには [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) に記載の個別ライセンス・出典表示が適用されます。`latin/data/source/` の固定例文と出典表示は必ず保持してください。
- **ビルド済みバンドル（`natsc-<target>.tar.gz` ＋ `SHA256SUMS.txt`）**: GitHub Releases で配布するバンドルには、`natsc.so` / `natsc_scorer` / `natsc_settings` / `natsc_dictionary` / `llama-server`（`GGML_NATIVE=OFF` でビルド）/ `libnatscquick.so` / `natsclatin.so` ＋補完データに加え、[LICENSE](../LICENSE)・[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)・[upstream.json](../upstream.json)・`natsc-latin` 側の `SOURCES.json` / 著作権表示 / GPL v2 本文を同梱します。公開前に各ライセンス・対応ソース提供要件（Mozc / Fcitx / ドイツ語 GPL v2 辞書等）が満たされていることを確認してください。
- **配布対象に含めないもの**: `build/` 作業ツリー全体、81 MB の GGUF 推論モデル（導入時に Hugging Face から SHA-256 検証付きで個別取得）、個人設定、ユーザー辞書、学習履歴、認証キー、開発ツールの一時ファイル、検証画像・生ログ、バックアップファイルは配布しません。検証画像は合成入力を使って `build/` 配下へ再生成する運用とします。公開する測定資料には個人固有のパスや不要な PID・起動時刻を残さないようにしてください。

## 公開前チェックリスト

1. **未コミット変更の整理と変更履歴更新**: `git status --short` で作業ツリーを確認し、公開対象だけをコミットします。バージョン番号を決定して [CHANGELOG.md](../CHANGELOG.md) を更新し、`data/natsc-addon.conf` と `latin/data/natsclatin.conf` の `Version=` がリリースバージョンと一致していることを確認します。
2. **クリーン環境での新規ビルド**: 別の作業ディレクトリへ公開予定コミットをチェックアウトし、[ビルドとインストール](setup.md) に沿って一からビルドします。普段使いの `build/` を流用せず、未追跡ファイルへの依存がないことを確認します。
3. **テストスイートの実行**: 隔離環境で全テストを実行し、必要に応じて[AI 結合試験](testing.md#ai-結合試験)も確認します。既知の品質課題（`--ai-paper` 等）がある場合は隠さず記録し、実行環境・結果・未検証項目をリリースノートへ明記します。

   ```sh
   QT_QPA_PLATFORM=offscreen make test smoke test-gui test-lexical test-candidate-ui test-japanese-learning
   ```

4. **GitHub Actions による複数ディストロ検証**: 軽量 CI（`.github/workflows/ci.yml`）の通過を確認し、必要に応じて手動ワークフロー **Full Install**（`.github/workflows/full-install.yml`, `distro=all`）を実行して 5 ディストロ（Ubuntu 24.04 / Debian 13 / Fedora / Arch Linux / openSUSE Tumbleweed）でのフルビルドおよびクリーン環境プリビルド導入（`ldd` 検証含む）がすべて通ることを確認します。
5. **初期状態と機能切替の確認**: 新しい隔離プロファイルで外国語補完が既定で無効であること、設定画面からの有効化・無効化と再起動後の保持、通常の日本語入力・日英混在入力・候補表示・推論停止時のフォールバック動作を確認します。
6. **配置とアンインストールの確認**: [ユーザー領域への配置・アンインストール手順](setup.md#更新とアンインストール) を実施し、既存の Mozc 設定や Natsc の辞書・履歴が意図せず破壊されないことを確認します。
7. **体裁・機密情報の確認**: `git diff --check`、出典・ライセンス表記、ドキュメント内のローカルリンク切れ、公開対象ファイル内の機密情報・個人パス・資格情報の有無を確認します。

## ビルド済みバイナリの自動リリース（GitHub Actions）

[release.yml](../.github/workflows/release.yml) により、5 種類の x86_64 環境向けコンテナ内で `GGML_NATIVE=OFF make build runtime candidate-ui lexical smoke` と `scripts/prebuilt.py package` を実行し、クリーンコンテナ上での `--with-latin` プリビルド導入・`ldd` 共有ライブラリ検証・`PySide6+GI` 起動・アンインストールまで自動確認します。

- **タグ駆動の公開（推奨）**: `git tag v2026.x.y && git push origin v2026.x.y` のように `v*` タグをプッシュすると、全 5 ターゲットの検証完了後に `SHA256SUMS.txt` を生成し、GitHub Release を自動作成・公開します。
- **手動実行**: GitHub Actions の **Release → Run workflow** から `publish=false` でテストビルドのみ、`publish=true` ＋ `tag` 指定で指定タグへのリリース作成・更新を行えます。

## リポジトリを公開する場合の注意

`git archive` とは異なり、Git リポジトリ自体の公開には過去の全コミット履歴が含まれます。現行ツリーから削除済みの内部資料・画像・ログ、一般化する前の個人パス、コミットの著者名・メールアドレス等が履歴に残っていないか確認してください（`.gitignore` への追記や削除コミットだけでは過去の履歴から消えません）。内部履歴を公開しない場合は、元の履歴を非公開で保管し、確認済みのソースツリーから公開用リポジトリを作成してください。

## ソースアーカイブの作成

すべての変更をコミットしたうえで実行します（`git archive` は未コミット変更と未追跡ファイルを含みません）。タグを打ってリリースする場合は、`HEAD` を確定したタグ名に置き換え、配布したコミットハッシュをリリース情報に明記してください。

```sh
mkdir -p build/release
git archive --format=tar.gz --prefix=natsc/ -o build/release/natsc-source.tar.gz HEAD
sha256sum build/release/natsc-source.tar.gz > build/release/SHA256SUMS
tar -tzf build/release/natsc-source.tar.gz
```

展開先で `LICENSE`、`THIRD_PARTY_NOTICES.md`、`upstream.json`、`patches/`、`overlay/`、固定例文（`latin/data/source/`）、ドキュメント一式が揃っていることを確認してから公開・リリース作成を行ってください。

[README へ戻る](../README.md)
