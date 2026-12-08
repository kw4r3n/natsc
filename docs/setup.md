# ビルドとインストール

## かんたん導入（推奨）

ユーザー領域（`~/.local/share`・`~/.config`・`~/.local/state`）へ一括で導入する場合は `./install.sh`（または `make install`）を使います。既存ファイルを上書きする場合は `~/.local/state/natsc/backups/` へバックアップと SHA-256 マニフェストを残し、シンボリックリンクは上書きしません。

対応する GitHub Releases バイナリ（Ubuntu 24.04 / Debian 13 / Fedora / Arch 系 / openSUSE Tumbleweed の x86_64）が公開されている環境では、`git`・コンパイラー・Bazel・CMake などのビルドツールを入れずに、ランタイム依存とビルド済みバイナリ（SHA-256 検証付き）＋既定モデル（約 81 MB）の取得だけで **1 分前後** で導入が完了します。

```sh
# リポジトリを clone せずにビルド済みバイナリから導入する場合
curl -fsSL https://raw.githubusercontent.com/kw4r3n/natsc/main/install.sh | sh

# リポジトリ内から導入する場合（公開バイナリがあれば自動利用、なければソースビルド）
./install.sh
```

> [!NOTE]
> `sudo ./install.sh` や `sudo make install` は実行しないでください。通常ユーザーで実行すると、OS パッケージ導入が必要な場合のみ確認のうえ `sudo` を呼び出し、それ以外はすべてユーザー領域へ配置します。

実行すると次を自動で行います。

1. **導入方式の判定**: 展開済みバンドル・GitHub Releases のビルド済みアーカイブ（SHA-256 検証付き）が利用できればそれを採用し、未公開・非対応環境では自動でソースビルドへフォールバック（`--from-source` で強制可）
2. **依存チェック**: Arch 系・Debian / Ubuntu 系・Fedora 系・openSUSE 系の不足パッケージを 1 行コマンドで表示し、対話時は確認のうえ自動インストール（ビルド済みバイナリ時はランタイム依存のみ確認）
3. **取得・配置**: 必要に応じてビルド・既定モデル取得（SHA-256 検証）・ユーザー領域配置・Fcitx 定義・アイコン・Qt Quick 候補パネル・systemd ユーザーサービス有効化
4. **Fcitx 設定**: 完了時の対話確認で同意された場合のみ、Fcitx 5 の再起動と設定画面（`fcitx5-configtool` / `kcmshell6 kcm_fcitx5`）の起動

対話確認を行わなかった場合は、入力中の文字を確定してから **Fcitx 5 を再起動**し、Fcitx 設定から入力方式に **Natsc** を追加してください（既定 IME の自動切り替えや既存の Mozc データの変更は行いません）。

事前に不足パッケージだけ確認したい場合は `make doctor`（ビルド済みバイナリ向けの最小依存のみ確認する場合は `python3 scripts/doctor.py --runtime-only`、外国語補完も含める場合は `--latin`）を実行します。

主なオプション（`./install.sh` / `scripts/install.py`）:

- `./install.sh --from-source`: ビルド済みバイナリを使わず、ローカルで `make build runtime ...` からビルドします。
- `./install.sh --prebuilt`: ビルド済みバイナリの取得を必須にします（未公開・非対応時はエラー）。
- `./install.sh --prebuilt-file path/to/natsc-<target>.tar.gz`: 手元にあるリリースアーカイブから導入します。
- `./install.sh --with-latin --with-themes`: Natsc Latin（4 言語補完）および Classic UI 用 `Natsc Light` / `Natsc Dark` テーマも合わせて導入します。
- `./install.sh --yes`（`-y`）: 不足パッケージの導入や更新時の `build/` 再準備の確認を自動承諾します。
- `./install.sh --no-install-deps` / `--no-fcitx-setup`: 不足パッケージの自動インストール提案や、完了後の Fcitx 5 再起動・設定画面起動の確認を省略します。
- `./install.sh --refresh-build`: パッチや `overlay/` 更新で `build/` の準備済みソースが古くなっている場合、既存ソースを `build/.natsc-previous-*` へ退避してから再準備します。
- `./install.sh --dry-run`: ファイル変更やコマンド実行を行わず、処理内容だけを確認します。
- `./install.sh --skip-build`: 既存の `build/` 成果物だけを使って配置を行います。
- `./install.sh --no-candidate-ui` / `--no-services`: Qt Quick 候補パネルや systemd ユーザーサービス有効化を省略します。
- `./install.sh --systemd-dir DIR`: systemd ユーザーユニット（`natsc-inference.service` / `natsc-candidate-ui.service`）の書き出し先を指定します（dotfiles 管理下の実体ディレクトリを指定したい場合などに利用できます）。
- `./install.sh update`（または `make update`）: 既存導入で選んだオプション（`--with-latin`・`--with-themes`・`--systemd-dir` 等）を引き継いで更新します（設定記録が無い既存環境では導入済みファイルから自動判定します）。
- `make uninstall`（または `./install.sh uninstall`）: 配置したファイルとサービスを安全に削除します（`~/.config/natsc/` と `~/.local/state/natsc/` の個人データ・バックアップは保持されます）。

個別のビルド・試用・システム領域への配置を行う場合は、以降の手順を参照してください。

## 依存関係

### ビルド済みバイナリ導入時のランタイム依存（`--runtime-only`）

GitHub Releases のビルド済みバンドルから導入する場合は、Git・C++ コンパイラー・CMake・Ninja・Bazelisk・`*-dev` / `*-devel` ヘッダーは不要で、次の実行時パッケージのみ必要です（`./install.sh` が不足分を検出し、ディストリ別の導入コマンド提示・自動インストールを行います）。

- **基本ランタイム**: Python 3.11 以降、Fcitx 5、Qt 6 ランタイム（Core / Gui / Widgets / DBus）、utf8proc、SQLite 3、OpenMP（`libgomp`）
- **Qt Quick 候補パネル・辞書 GUI**: `libwayland-client`、PySide6（Ubuntu 24.04 等は `python3-venv` 経由で `~/.local/share/natsc/venv` に自動導入）、PyGObject/Gio、Qt Quick Controls、GTK 3（`gtk-launch`）
- **外国語補完（`--with-latin`）**: Hunspell 共有ライブラリ

事前にランタイム依存だけ確認したい場合は `python3 scripts/doctor.py --runtime-only`（外国語補完も含める場合は `--latin` を併用）を実行してください。

### ソースビルド時の依存関係

#### 基本ビルド（IME 本体・推論ランタイム・設定・辞書）

- Git、Python 3.11 以降、C++20 コンパイラー、Make、pkg-config
- Fcitx 5、utf8proc、SQLite 3 の開発用ヘッダー（`sqlite3.h` / `libsqlite3` は日英自動混在入力の英語語彙参照に使用）
- Qt 6（Core / Gui / Widgets / DBus）および Qt Linguist（`lrelease6` / `lrelease-qt6` / `/usr/lib/qt6/bin/lrelease` 等を自動検出）
- CMake、Ninja（Bazelisk は未導入でも x86_64 / arm64 Linux ではビルド時に `build/tools/bazelisk` へ SHA-256 検証付きで自動取得します）

### 任意コンポーネントの追加依存

- **ユーザー辞書 GUI の実行**: PySide6、`gtk-launch`（GTK 3）
- **Qt Quick 候補パネル**: `wayland-client`・`wayland-scanner`・PySide6・PyGObject/Gio・Qt Quick Controls など（詳細は[Qt Quick 候補パネル](candidate-ui.md#ビルドとインストール)）
  - Ubuntu 24.04 など APT に `python3-pyside6.*` がない環境では、`./install.sh` が `python3-venv` を使って `~/.local/share/natsc/venv` に `PySide6-Essentials` を自動導入します（`make uninstall` で削除されます）。
- **外国語補完（Natsc Latin）**: Hunspell の開発用ヘッダー（詳細は[外国語の補完](latin.md#ビルドとインストール)）

## ビルドとモデル取得

Mozc 本体も最適化あり（Bazel の `-c opt`）でビルドします。

```sh
make build runtime model
```

`upstream.json` に固定したコミットで公開ソースを `build/` 以下へ取得し、既定モデル [jinen v2 small Q5_K_M](https://huggingface.co/togatogah/jinen-v2-small.gguf)（約 81 MB、リビジョン `3461d0573ab447985badde3174165b967d06076c`）を取得して公開 SHA-256 と照合します。ビルド時にはインターネット接続による公開ソース・依存関係のダウンロードが必要です。

`scripts/prepare.py` は `build/` 内の既存編集を上書きしません。パッチや固定版を更新した後に再準備する場合は、必要な作業内容を保存してから `build/` を退避して再実行してください。初回準備・更新時の異常終了では元のツリーを復元するか、`build/.natsc-prepare-*/<ソース名>.previous` へ退避します（無視対象のローカルファイルを含むため、不要を確認してから削除してください）。

主な生成物は次のとおりです。

- `build/mozkey/src/bazel-bin/unix/fcitx5/natsc.so`
- `build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer`
- `build/mozkey/src/bazel-bin/natsc_settings/natsc_settings`
- `build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary`
- `build/runtime/bin/llama-server`
- `build/models/jinen-v2-small-Q5_K_M.gguf`

## ローカル推論の起動（試用）

作業ディレクトリからローカル推論を直接起動して試す場合は、次を実行します。

```sh
python3 scripts/run_local.py
```

CPU 版 `llama-server` と `natsc_scorer` を起動します。接続先は `127.0.0.1` とユーザー専用の Unix ドメインソケットのみに限定し、起動ごとに認証キーを生成します。入力内容を含む推論ログは無効化されており、`Ctrl+C` で両プロセスを終了できます。

CPU スレッド数は既定で最大 6 スレッドを使用し、`--threads 4` のように変更できます（実測比較は[CPU/GPU 測定記録](benchmarks/runtime-performance-2026-10-28.md)を参照）。未設定プロファイルの既定待ち時間は通常ライブ変換 100 ms、AI 補正の追加待ち時間 0 ms です（[二重待ちの解消](benchmarks/single-wait-2026-10-28.md)）。

Vulkan 版は実験用です。Vulkan 開発環境で `make runtime-vulkan` を実行した後、次で起動できます。検証環境では中央値が短縮された一方で秒単位の遅延も残ったため、既定にはしていません（構築条件は上記の測定記録を参照）。

```sh
python3 scripts/run_local.py --backend vulkan --threads 4
```

AI へのプロンプト生成時のみ `utf8proc` で NFKC 正規化を行い、元の入力や周辺テキスト自体は書き換えません。推論プロセスを起動していない場合でも、通常の Mozc ライブ変換はそのまま利用できます。

## 常用環境のインストール

作業フォルダを移動・改名・削除しても推論や設定ツールを継続利用できるよう、ビルド・モデル取得後にユーザー領域へ実ファイルを配置します（[配置方針](adr/0004-runtime-independent-of-source.md)）。

```sh
make install-runtime
systemctl --user daemon-reload
systemctl --user restart natsc-inference.service
```

新規に自動起動を有効化する場合は、続けて次を実行します。既存の有効・無効設定は自動変更しません。

```sh
systemctl --user enable --now natsc-inference.service
```

`make install-runtime` は推論バイナリ・モデル・起動スクリプト・IME 本体（`lib/natsc.so`）・設定 GUI（`bin/natsc_settings`）・辞書 GUI/CLI（`bin/natsc_dictionary`）を `$XDG_DATA_HOME/natsc/runtime`（未設定時は `~/.local/share/natsc/runtime`）へコピーし、ユーザーサービス `natsc-inference.service` とアプリ一覧用の `.desktop` ファイルを配置します。

既知の旧サービス設定を更新する場合は `.service.bak` を残します。サービスを手動でカスタマイズしていた場合は上書きせず終了するため、既存の引数等を保ったまま起動先を手動で更新してください。

配置済みの辞書コマンドは次のように直接利用できます。

```sh
~/.local/share/natsc/runtime/bin/natsc_dictionary list
```

バージョンアップ等で再配置する際は、新しい作業フォルダでビルドし直してから `make install-runtime` とサービス再起動を実行してください（Bazel/CMake の開発キャッシュはディレクトリ移動に対応しません）。

## Fcitx 5 への追加

自動インストールや既定 IME の切り替えは行いません。Fcitx 5 のデータディレクトリは `$XDG_DATA_HOME`（未設定時は `~/.local/share`）を基準にします。既に設定ファイルがある場合はバックアップしてから配置してください。

### ユーザー領域へ追加する場合（推奨）

`make install-runtime` で配置した `lib/natsc.so` を参照します。管理者権限は不要です。

```sh
mkdir -p "$HOME/.local/share/fcitx5/addon" "$HOME/.local/share/fcitx5/inputmethod"
cp data/natsc-addon.conf "$HOME/.local/share/fcitx5/addon/natsc.conf"
sed -i "s|^Library=natsc$|Library=$HOME/.local/share/natsc/runtime/lib/natsc|" "$HOME/.local/share/fcitx5/addon/natsc.conf"
install -Dm644 data/natsc-inputmethod.conf "$HOME/.local/share/fcitx5/inputmethod/natsc.conf"
```

### システム全体へ追加する場合

管理者権限でシステム領域へ配置する場合、上記のユーザー側 `addon/natsc.conf` で `Library` を書き換えたファイルとは併用せず、代わりに次の 3 ファイルを配置します。

```sh
sudo install -Dm755 build/mozkey/src/bazel-bin/unix/fcitx5/natsc.so "$(pkg-config --variable=libdir Fcitx5Core)/fcitx5/natsc.so"
install -Dm644 data/natsc-addon.conf "$HOME/.local/share/fcitx5/addon/natsc.conf"
install -Dm644 data/natsc-inputmethod.conf "$HOME/.local/share/fcitx5/inputmethod/natsc.conf"
```

システム配置の場合も、Natsc メニューから「Natsc 設定」「Natsc ユーザー辞書」を開くには `make install-runtime`（または同等の `.desktop` 配置）が必要です。

### Fcitx 5 の再起動とデータ分離

入力中の文字があれば確定したうえで Fcitx 5 を再起動し、Fcitx 設定から入力方式 **Natsc** を追加します。

Natsc の設定・辞書・学習データは `$XDG_CONFIG_HOME/natsc`（未設定時は `~/.config/natsc`）に保存され、Fcitx 側の設定も `conf/natsc.conf` に分離されます。既存の Mozc の設定・辞書・履歴は変更・自動移行しません。

## Qt Quick 候補パネル・テーマ・アイコン

### Qt Quick 候補パネル

Natsc の標準候補表示です。ビルド・設定・Wayland/X11 の対応範囲は[Qt Quick 候補パネル](candidate-ui.md)を参照してください。

```sh
make install-candidate-ui
systemctl --user daemon-reload
systemctl --user enable --now natsc-candidate-ui.service
```

初回導入時は Fcitx 5 の再起動が一度必要です。サービス停止時や未対応環境では Classic UI が使われます。

### Classic UI の候補テーマ

Classic UI 利用時の候補テーマとして `Natsc Light` と `Natsc Dark` を用意しています。

```sh
make install-themes
fcitx5-configtool
```

Fcitx の「アドオン」→「クラシックユーザーインターフェース」→「テーマ」から選択できます。システム配色の切り替えに追従させる場合は、通常テーマを `Natsc Light`、暗色テーマを `Natsc Dark` に設定して追従を有効にしてください。`make install-themes` はテーマファイルの配置のみを行い、テーマ選択・フォント・候補配置・既定 IME は変更しません。

**注意**: Classic UI のテーマは Fcitx 上で Classic UI が描画する**他の入力方式にも共通で適用**されます。Kimpanel 等が描画する環境では適用されません。

### アイコン

日本語用（橙の猫）と外国語補完用（青の猫）のアイコンを配置します。

```sh
make install-icons
```

## 未確定文字の表示について

入力中の未確定文字（プリエディット）の下線・選択色・フォントは、入力先のアプリケーション側が描画します（Fcitx の標準フラグのみを渡しています）。候補表示のパネルおよびテーマ側でアプリ内の未確定文字の見た目を上書きすることはできません。

## 更新とアンインストール

### 更新手順

かんたん導入（`./install.sh` または `curl -fsSL https://raw.githubusercontent.com/kw4r3n/natsc/main/install.sh | sh`）を使っている場合は、入力中の文字を確定してから `./install.sh update`（または `make update`）を実行すると、前回指定したオプション（`--with-latin`・`--systemd-dir` 等）を引き継いだまま設定・辞書・学習データを保持して更新できます（更新前のファイルは `~/.local/state/natsc/backups/` へ退避されます）。初回やオプションを変更してやり直す場合は同じコマンドへ必要なフラグを付けて実行し、ソースビルドを強制する場合は `./install.sh update --from-source --refresh-build` を実行してください。

個別の手動ビルドで更新する場合は次の手順で行います。

1. 必要に応じて `~/.local/share/natsc/`、Fcitx の `addon`/`inputmethod` 定義、systemd ユーザーサービスをバックアップします。
2. 入力中の文字を確定し、Fcitx 5 を終了します。
3. 新しいソースで再ビルドしたうえで、`make install-runtime`（および導入済みなら `make install-candidate-ui`、[外国語の補完](latin.md)の配置）を実行します。
4. `systemctl --user daemon-reload`、推論・候補サービスの再起動、Fcitx 5 の起動を行います。

### アンインストール手順

一括導入を行った場合やユーザー領域の配置をまとめて撤去したい場合は、`make uninstall`（または `./install.sh uninstall`）で配置ファイルと systemd ユーザーサービスを安全に削除できます（Fcitx 入力方式一覧からの削除と Fcitx 5 再起動は別途行い、native Wayland 用互換ローダーを入れている場合は `python3 scripts/install.py uninstall --with-classicui` を指定してください）。

手動で確認・削除する場合の手順は次のとおりです。

1. Fcitx の入力方式一覧から **Natsc** と追加済みの **Natsc Latin** 各言語を外し、別の入力方式へ切り替えます。
2. 導入済みのユーザーサービスを停止・無効化します。

```sh
systemctl --user disable --now natsc-inference.service
# Qt Quick 候補パネルを導入した場合
systemctl --user disable --now natsc-candidate-ui.service
```

3. ユーザー領域へ配置した Natsc 用ファイルのみを削除します（`XDG_DATA_HOME`・`XDG_CONFIG_HOME` を変更している場合は各パスに読み替えてください。システム領域に配置した場合は管理者権限で削除してください）。
   - `~/.local/share/natsc/runtime/`、`~/.local/share/natsc/candidate-ui/`、`~/.local/share/natsc/venv/`（自動作成された PySide6 用仮想環境）、導入済みなら `~/.local/share/natsc/latin/`
   - `~/.local/share/fcitx5/addon/natsc.conf`、`natscquick.conf`、導入済みなら `natsclatin.conf`
   - `~/.local/share/fcitx5/inputmethod/natsc.conf`、導入済みの `natsc-latin-{en,fr,de,hu}.conf`
   - 導入済みなら `~/.local/share/fcitx5/natsc-latin/`（公開補完データ）
   - `~/.local/share/applications/natsc-settings.desktop`、`natsc-dictionary.desktop`、`natsc-candidate-ui.desktop`
   - `~/.config/systemd/user/natsc-inference.service`、`natsc-candidate-ui.service`
   - 導入した専用アイコン（`~/.local/share/icons/hicolor/` 内の `natsc`・`natsc-latin`）と候補テーマ（`~/.local/share/fcitx5/themes/natsc-light/`・`natsc-dark/`）
   - native Wayland 用マウス互換ローダーを導入していた場合は、[互換ローダーの削除手順](candidate-ui.md#互換ローダーの削除)に沿って `~/.local/lib/fcitx5/` のファイルも削除します。
4. `systemctl --user daemon-reload` を実行し、Fcitx 5 を再起動します。

個人データ（`~/.config/natsc/` 内の設定・ユーザー辞書・日本語学習・混在学習、`~/.local/state/natsc/latin-selections.sqlite3`、`~/.local/state/natsc/backups/`、`.service.bak`）は自動削除されません。再導入に不要な場合のみ、必要に応じてバックアップしたうえで手動削除してください。

[README へ戻る](../README.md)
