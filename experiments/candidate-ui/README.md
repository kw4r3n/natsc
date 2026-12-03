# 候補 UI の比較試作

採用前の比較実験。製品の導入には不要です。現行の候補表示は[Qt Quick候補パネル](../../docs/candidate-ui.md)を参照してください。

| 案 | 実際の描画 | 雰囲気 |
|---|---|---|
| KDE Kimpanel | インストール済み Plasma アプレットそのもの | 小さく、KDE のデスクトップになじむ。テーマとフォントは KDE 側が担当する |
| Qt Quick / Natsc | このディレクトリの独自 QML | 読み・候補・ページ操作を分ける。大きめの候補文字、40px の行、明確な選択色 |

両方とも Classic UI のテーマではありません。サンプルの「こうしょう」と9候補を同期して比較します。独自案は Natsc Dark の配色を使用し、Kimpanel は隔離した設定で Breeze Dark を使用します。常用デスクトップのテーマをそのまま再現したものではありません。

## 操作して見る

リポジトリのルートで、デスクトップの端末から実行します。

```sh
python3 experiments/candidate-ui/preview.py
```

片方だけを見る場合:

```sh
python3 experiments/candidate-ui/preview.py --variant kimpanel
python3 experiments/candidate-ui/preview.py --variant custom
```

比較操作ウィンドウで候補選択、ページ送り、仮の確定・キャンセル・再表示ができます。↑↓、PageUp / PageDown、Enter、Esc でも操作できます。独自案は候補クリック、1–5 でも仮確定できます。確定結果は操作ウィンドウにだけ表示します。操作ウィンドウを閉じると試作全体が終了します。

Kimpanel を単体ホストする都合で、小さい「Input Method Panel」ウィンドウも開きます。これは候補表示本体ではありません。

## 範囲と前提

- 日常利用の Fcitx 設定、入力メソッド、辞書、推論サービスは変更しません。D-Bus と設定・キャッシュ用ディレクトリを分離し、試作終了時に片づけます。
- 独自案は見た目と操作の試作です。実際の Fcitx 候補受信、フォーカスを奪わない表示、Wayland でのカーソル追従、アプリ間の互換性は未実装です。常用 IME の置き換えではありません。
- 表示している読みはパネル内のサンプルです。エディタなどの本文内に出る未確定文字はアプリが描画し、この試作では変更しません。
- この試作用の文言は日本語です。製品側の日英対応を変更するものではありません。
- 必要環境: Python 3、PySide6、PyGObject/Gio、Qt Quick Controls、`dbus-run-session`、`plasmawindowed` と Kimpanel、XWayland または X11。キャプチャには追加で Python Xlib と Xvfb が必要です。依存を自動インストールしません。

## 検証・キャプチャ

```sh
python3 -m unittest discover -s experiments/candidate-ui -p 'test_*.py'
python3 experiments/candidate-ui/preview.py --capture build/candidate-ui-comparison
```

キャプチャは専用 Xvfb / D-Bus セッションで作成します。`custom-page1.png`、`custom-page2.png`、`kimpanel-page1.png`、`kimpanel-page2.png`、`controls.png` が実際のネイティブ描画、`provenance.json` はシステム版・プラグインの SHA-256 と生成条件です。正常終了にはページ境界、最終ページの確定、キャンセルと再表示、独自案のキーボード確定チェックも必要です。

Kimpanel のコードを複製・改変していません。システムの `/usr/lib/qt6/plugins/plasma/applets/org.kde.plasma.kimpanel.so` を `plasmawindowed` で読み込み、公開 D-Bus インターフェイスにサンプルを送ります。実装の出典: [KDE plasma-desktop / kimpanel](https://github.com/KDE/plasma-desktop/tree/master/applets/kimpanel)。

これは既存 [docs/design.md](../../docs/design.md) の配色を使った採用前の比較実験です。製品では[Qt Quick候補パネル](../../docs/candidate-ui.md)を採用済みです。この実験は製品の導入には不要です。
