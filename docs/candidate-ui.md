# Qt Quick 候補パネル

Natsc の標準候補表示です（[ADR 0008](adr/0008-qt-quick-candidate-ui.md)）。`natscquick` Fcitx 5 UI アドオンと別プロセスの Qt Quick パネルが D-Bus で連携し、日本語 Natsc と外国語 Natsc Latin の候補・注釈・ページ・補足情報を表示します。キーボード入力とアプリ内の未確定文字の描画は、引き続き Fcitx・Natsc と入力先アプリケーションが担当します。

## 特徴と操作

- **非フォーカス表示**: パネルはフォーカスを奪わず、元のアプリケーションでそのまま入力を続けられます。入力欄からフォーカスが離れると表示と保持文字列を消去します。
- **キーボード・マウス操作**: 日本語はクリックで候補を選択して `Enter` で確定、外国語（Natsc Latin）は `Tab` / `Alt+1〜5` / クリックで確定します（`Space` は入力した綴りを確定）。「前へ」「次へ」は実際の候補ページを切り替え、高さが限られる場合も表示します。
- **右側の全文説明欄**: 選択中の候補に長い説明や収まらない文字列がある場合のみ、一覧の右側に全文を折り返して表示する専用欄が開きます。長い説明は `Ctrl+Alt+PageUp` / `PageDown`、マウスホイール、スクロールバーで末尾まで読めます（説明送りは説明が縦にあふれる場合のみ有効で、通常の `PageUp` / `PageDown` による候補移動は維持されます）。候補行は 1 行に収め、長い文字列は中央を省略して末尾を残します。
- **表示先の優先と自動フォールバック**: アプリ側が Fcitx の `ClientSideInputPanel` で候補を描く場合はアプリ側を優先し、Qt Quick を重ねません。パネルサービスが停止している場合、未対応の入力経路の場合、または他の入力メソッドを使う場合は、自動的に Fcitx 標準の Classic UI へ委ねます。

## ビルドとインストール

### 必要な依存関係

- **ビルド・実行**: C++20 コンパイラー、Fcitx 5 と `wayland-client` の開発用ファイル、`wayland-scanner`、`pkg-config`、Python 3、PySide6、PyGObject / Gio、Qt Quick Controls
- **KDE Wayland での利用**: XWayland、KWin スクリプティング
- **テスト実行時（任意）**: Node.js（`node`）、`wayland-server` 開発用ファイル、Xvfb、`python-xlib`

### 手順

`./install.sh`（または `make install`）を実行すると、Qt Quick 候補パネルとユーザーサービスも既定で一括導入されます（Ubuntu 24.04 等で APT に `python3-pyside6.*` がない場合は `~/.local/share/natsc/venv` に `PySide6-Essentials` を自動導入します）。候補パネルだけをビルド・配置する場合は次を実行します。

```sh
make candidate-ui
make install-candidate-ui
systemctl --user daemon-reload
systemctl --user enable --now natsc-candidate-ui.service
```

初回導入時は新規アドオン（`natscquick`）を読み込むため、入力中の未確定文字を確定したうえで Fcitx 5 を一度再起動してください（`fcitx5-remote -r` は設定再読み込みのみのため、通常の再起動を行います）。

`install-candidate-ui` はユーザー領域の `~/.local/share/natsc/candidate-ui/`、Fcitx アドオン定義（`~/.local/share/fcitx5/addon/natscquick.conf`）、systemd ユーザーサービスおよび `.desktop` ファイルのみを配置します。既存ファイルは `$XDG_STATE_HOME/natsc/backups/qtquick-*`（既定 `~/.local/state/natsc/backups/`）へバックアップし、SHA-256 をマニフェストに記録します（シンボリックリンクは上書きしません）。Classic UI のテーマ・設定、辞書、推論サービスは変更しません。

## 表示設定と切り替え

### 表示方式の切り替え（Qt Quick / Classic UI）

**Natsc 設定** の「候補ウィンドウ（即時保存）」で **Qt Quick**（既定）と **Fcitx 標準（Classic UI）** を切り替えられます。設定は即時保存され、Classic UI から Qt Quick へ戻す際は二重表示を防ぐため標準候補ウィンドウを明示的に閉じます。

サービス自体を停止して Classic UI へ戻す場合や状態確認を行う場合は、次を使用します（Fcitx の再起動は不要です）。

```sh
# 停止して Classic UI に戻す
systemctl --user disable --now natsc-candidate-ui.service

# 再開する
systemctl --user enable --now natsc-candidate-ui.service

# 状態とログの確認
systemctl --user status natsc-candidate-ui.service
journalctl --user -u natsc-candidate-ui.service -n 30
```

入力文字や候補内容はパネルのログへ記録しません。

### 表示サイズ・幅・追従待ち時間の調整

アプリ一覧の **Natsc 候補表示の設定**、または次コマンドから調整できます。

```sh
python3 ~/.local/share/natsc/candidate-ui/settings.py
```

- **表示サイズ**: 25〜140%（既定 85%）
- **候補一覧の幅**: 160〜400 px（100% 時、既定 232 px）。未選択候補の長さで毎回伸縮しないため、横位置の揺れを抑えます。
- **説明欄の幅**: 160〜640 px（100% 時、既定 260 px）
- **カーソル追従の待ち時間**: 0〜500 ms（既定 80 ms、X11 / XWayland・D-Bus 経路用。0 ms で即時追従）

設定は `~/.config/natsc/candidate-ui.ini` に保存され、適用後は Fcitx やサービスの再起動なしで次の表示から反映されます（表示言語は `ui.ini` の `UI/Language` を共有）。

## Wayland / X11 での動作とカーソル追従

- **native Wayland（Fcitx frontend 名 `wayland`）**: Fcitx の Wayland 接続上に `input_panel_v1` の overlay surface を作成し、同じ QML 描画を共有メモリー画像として渡します。カーソル付近への配置と画面端での折り返しは KWin が担当します。画像は Fcitx の所有者に限定して送り、セッションバスへ配信しません。
- **X11 / XWayland（D-Bus 経路）**: フォーカスを受け取らないウィンドウを使用し、相対カーソル座標と読み取り専用 KWin スクリプトのアクティブウィンドウ位置を組み合わせて配置します（ウィンドウの移動・操作は行わず、サービス終了時にアンロードします）。初回表示は即時に行い、以降の移動は設定した待ち時間（既定 80 ms）単位で最新位置へ追従します。
- **試用機能（X11 / XWayland 日本語ライブ変換中の開始位置推定）**: 日本語未確定入力中は同じ行で観測した左端を開始位置の基準とし、`Left` / `Right` / `Home` / `End` による明示移動時は通常追従へ戻します。また観測した行範囲を覆わない位置を選び、上下に空きがない場合は一時的に隠します（未観測の折り返しやスクロール等は完全には判別できません）。

## 任意: native Wayland のマウス互換パッチ

native Wayland 環境では、共有接続上の外部 surface に対する Fcitx Classic UI 側のクラッシュを防ぐため、既定では空の入力領域を設定してキーボード操作専用としています。native Wayland でもクリック選択やホイール操作を有効にしたい場合は、Fcitx 5.1.23 用の互換修正版 Classic UI をユーザー領域へ任意で導入できます。

ビルドには追加で CMake、Ninja、ECM、Fcitx 5 の開発依存ライブラリ、`wayland-protocols` が必要です。

```sh
python3 scripts/build_classicui_pointer_safe.py
make candidate-ui
python3 scripts/install_candidate_ui.py --with-classicui
```

ビルド成果物・パッチ（`candidate-ui/patches/fcitx5-5.1.23-foreign-surface.patch`）・固定コミット（`27cca6e0239938b2d53937061d0980c087856b22`）・SHA-256 を検証したうえで、ユーザー addon ディレクトリ（既定 `~/.local/lib/fcitx5`、`--addon-dir` で変更可）にローダー `libclassicui.so` と互換修正版 `libnatsc-classicui.so` を配置します。`FCITX_ADDON_DIRS` にこのディレクトリがシステムより先頭側で含まれる環境で有効になります（例: `FCITX_ADDON_DIRS="$HOME/.local/lib/fcitx5:$(pkg-config --variable=libdir Fcitx5Core)/fcitx5"`）。

システム側の Fcitx が新バージョンへ更新された場合も手動復元は不要です。ローダーがホストのバージョン API を確認し、一致しない場合は自動的にシステムの Classic UI とキーボード操作へ戻ります。

### 互換ローダーの削除

互換ローダーを外してシステムの Classic UI に戻す場合は、ユーザー addon ディレクトリ（既定 `~/.local/lib/fcitx5`）から次の 3 ファイルを削除し、Fcitx 5 を再起動してください。

- `libclassicui.so`
- `libnatsc-classicui.so`
- `.natsc-classicui-installed.json`

## 対応範囲と既知の制約

- **対象環境**: KDE Plasma 6 / Wayland および X11 を対象としています。KDE 以外の Wayland コンポジターや入力方式 v2（`input_method_v2`）のネイティブホストは対象外であり、Classic UI へフォールバックします。
- **マルチモニター・アプリ互換性**: 倍率が異なる複数モニター構成、独自装飾ウィンドウ、一部のアプリ内ポップアップでは位置ずれや等倍ラスタ拡大によるぼやけが生じる場合があります。
- **機能スコープ**: タッチ操作、候補のアクションメニュー、タブ型候補表示には対応していません。

実装の仕様や詳細設計は [UI デザイン仕様](design.md) および [candidate-ui/README.md](../candidate-ui/README.md) を参照してください。

[README へ戻る](../README.md)
