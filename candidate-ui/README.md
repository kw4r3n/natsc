# candidate-ui（Natsc Qt Quick 候補表示コンポーネント）

Fcitx 5 上で動作する Natsc / Natsc Latin 用の Qt Quick 候補パネルおよび `natscquick` UI アドオンの実装ディレクトリです。

> [!NOTE]
> インストール手順・表示設定・Wayland/X11 の対応範囲・既知の制約などの利用ガイドは **[docs/candidate-ui.md](../docs/candidate-ui.md)** を参照してください。

## 構成ファイル

- `addon.cc` / `wayland_surface.cc` / `wayland_surface.h`: Fcitx 5 UI アドオン `libnatscquick.so`。候補・注釈・ページ情報の D-Bus 送信と、native Wayland（`input_panel_v1`）への共有メモリ描画を担当します。
- `panel.py` / `CandidatePanel.qml` / `offscreen_scene.py`: 別プロセスで動作する Qt Quick パネル本体、X11 / XWayland 配置および KWin 連携、Wayland 向けオフスクリーン描画。
- `anchor.js`: 候補ウィンドウ配置・空き領域判定の補助ロジック。
- `appearance.py` / `settings.py`: 外観設定（拡大率・一覧幅・説明欄幅・追従待ち時間）の保存（`candidate-ui.ini`）および設定ダイアログ。
- `natscquick.conf`: Fcitx 5 アドオン定義テンプレート。
- `protocol/input-method-unstable-v1.xml`: Wayland `input-method-unstable-v1` プロトコル定義。
- `patches/fcitx5-5.1.23-foreign-surface.patch` / `classicui_loader.cc`: 任意の native Wayland マウス操作互換向け Fcitx 5.1.23 Classic UI パッチとバージョンチェックローダー。

## ビルド・テスト

```sh
make candidate-ui
make test-candidate-ui
```

`make test-candidate-ui` は Wayland ワイヤー試験、オフスクリーン QML・配置試験、Xvfb 上の Fcitx 実接続試験（要 `make smoke lexical`、PySide6、PyGObject、Node.js、`wayland-server`、Xvfb、`python-xlib`）を実行します。外観仕様は [docs/design.md](../docs/design.md) を参照してください。
