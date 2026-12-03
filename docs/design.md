---
name: Natsc Native UI
description: Qt の標準操作を土台にした設定・辞書、Fcitx 候補テーマと Qt Quick 候補表示
colors:
  candidate-light-accent: "#245f9d"
  candidate-dark-accent: "#2f6fa6"
  candidate-selected-text: "#ffffff"
  candidate-light-ground: "#f9fafc"
  candidate-light-text: "#192735"
  candidate-light-secondary: "#536474"
  candidate-light-border: "#bac5d0"
  candidate-dark-ground: "#1c2530"
  candidate-dark-text: "#edf2f7"
  candidate-dark-secondary: "#b0c0d1"
  candidate-dark-border: "#64758a"
typography:
  title:
    fontWeight: 700
  table-header:
    fontWeight: 600
rounded:
  control: "6px"
  candidate-panel: "9px"
  candidate-selection: "6px"
spacing:
  tight: "6px"
  row: "8px"
  field-inline: "10px"
  section: "12px"
  action-inline: "14px"
  grid: "16px"
  outer: "24px"
components:
  button:
    rounded: "{rounded.control}"
    padding: "7px 14px"
  input:
    rounded: "{rounded.control}"
    padding: "6px 10px"
  tab:
    padding: "10px 14px"
  table-header:
    typography: "{typography.table-header}"
    padding: "9px 10px"
  dictionary-row:
    height: "36px"
---

# Design System: Natsc Native UI

## Overview

設定・辞書は、日常的に操作する Linux ネイティブのユーティリティとして整える。Qt の標準ウィジェットとタブを使い、見出し、余白、操作対象の状態で優先度を示す。既存の猫アイコンを保ち、設定・辞書には独自の描画エンジンや装飾的な動きは加えていない。

候補表示には、正式採用した Qt Quick パネルを標準として使う。採用の決定は [ADR 0008](adr/0008-qt-quick-candidate-ui.md) に記録する。実際の Fcitx / Natsc の候補データを表示し、設定・辞書の標準 Qt ウィジェットとは描画を分ける。導入・停止・対応範囲は [Qt Quick 候補パネル](candidate-ui.md) を参照する。

この文書は実装済みの規則を記録する。テーマの導入は[導入手順](setup.md#classic-ui-の候補テーマ)、検証範囲は[検証ガイド](testing.md#機能ごとの制約)を参照する。

## Colors

Qt の設定・辞書には固定の明暗パレットを定義しない。背景は `Window` / `Base`、文字は `WindowText` / `Text`、選択と既定アクションは `Highlight` / `HighlightedText`、補助入力のヒントは `PlaceholderText` を使う。前掲の固定色トークンは、別に選択する Fcitx 候補テーマと、暗色を再利用する Qt Quick 候補表示の値である。

**The Readable Foreground Rule.** この GUI プロセス内の Qt パレットを基準に、Active / Inactive の選択文字とプレースホルダーを、対応する背景に対して 4.5:1 未満の場合だけ補正する。選択文字は黒か白、ヒントは通常文字と背景を 60:40 で混ぜた色を試し、不足する場合は通常文字色を使う。既に読みやすい前景色、背景、アクセント色、Disabled の配色は保つ。通常文字そのものの配色を保証する処理ではない。

候補テーマは明暗それぞれで、地・通常文字・補助文字・枠・選択を分ける。色の正本は [theme.conf](../data/themes/natsc-light/theme.conf) と [暗色の theme.conf](../data/themes/natsc-dark/theme.conf)。選択色は装飾ではなく現在の候補を示す。Qt Quick では暗色の地・文字・補助文字・選択色を再利用し、行のホバー面と区切りを加える。こちらの色の正本は [CandidatePanel.qml](../candidate-ui/CandidatePanel.qml) であり、Classic UI テーマの切り替えとは独立している。

## Typography

フォントは Qt のシステムフォントを継承する。設定・辞書の本文は元のポイントサイズに 1pt を加え、画面タイトルはその本文に 6pt を加えて太字にする。表の見出しは共有スタイルの太さを使う。固定の Web フォントや CSS の書体スタックに読み替えない。

Classic UI の候補フォントは Fcitx の設定を継承する。テーマのコメント文字は通常の 90% とし、撮影用の Sans 12 を製品の既定フォントとして扱わない。

Qt Quick では Qt アプリケーションのフォントを使い、候補本文だけ元のポイントサイズに 3pt を加える。読み・番号・注釈・補足・ページ操作は元のフォントを使う。その後、文字・余白・行高を含むパネル全体に表示倍率を適用する。既定は 85%、設定範囲は 25〜140%。倍率と保存の正本は [appearance.py](../candidate-ui/appearance.py)、調整画面は [settings.py](../candidate-ui/settings.py)。Fcitx のフォントをそのまま使うという規則は、この Qt Quick 表示には適用しない。

## Layout

設定は Mozc 由来の 5 タブと外国語タブを使う。外側は左右 24px・上下 20px、主レイアウトの間隔は 16px。ページ内は左右 16px・上下 12px、グリッドは横 16px・縦 8px。内容は縦にスクロールし、表示言語と保存操作は外側のフッターに残す。入力補助の句読点選択は、有効化のチェックボックスの下へまとめ、長い説明は折り返す。

辞書は見出し・説明・検索・一覧・状態・編集フォーム・言語・操作の順序を保つ。外側は 24px、間隔は 12px、編集フォームは横 16px・縦 10px。初期サイズは 820×680、最小は 600×560。表の選択と編集対象は同じ項目を指す。

Qt Quick 候補パネルの一覧幅は既定232（160〜400に調整可能）、説明欄は既定260（160〜640に調整可能）。説明欄の開閉で全体幅が変わる。基準行高は40、内側余白は12、行間は4。高さが120 logical px未満の場合だけ外側余白3、主要領域の間隔2、ページ操作の高さ20とし、候補1行とページ操作を残す。これらは倍率適用前の QML / Qt 座標であり、画面の物理ピクセル数を保証する値ではない。表示倍率を全体に適用し、画面の使用可能領域に幅・高さを制限する。縦に収まらない内容はスクロールする。native Wayland（Fcitx frontend 名 `wayland`）では、Fcitx が持つ Wayland 接続の `input_panel_v1` overlay role を使い、コンポジターがカーソル付近へ配置する。配置の正本は [addon.cc](../candidate-ui/addon.cc) と [wayland_surface.cc](../candidate-ui/wayland_surface.cc)。X11 / D-Bus の相対座標には [panel.py](../candidate-ui/panel.py) の従来の KWin 補助処理を残す。KDE の配置・DPI の組合せを共通の固定座標規則として扱わない。

## Elevation & Depth

追加の影やぼかしは使わない。Qt の Window / Base の面、区切り、選択色で領域を分ける。Fcitx テーマも透明な飾りや疑似的な立体表現を使わず、細い枠を持つ面とする。Qt Quick 候補表示も影やぼかしを追加せず、暗色の面、選択、ホバー、区切りで状態を示す。

## Shapes

入力欄とボタンは控えめな角丸と細い枠を共用する。Classic UI 候補の外枠と選択行は、元から小さな SVG 図形として作った角丸を使う。写真や描画の代用品ではない。Classic UI 候補の背景はマージン付きの 9 分割で伸縮する。Qt Quick は SVG ではなく QML の Rectangle を使い、外側 9・行 6 の角丸にも表示倍率を適用する。

## Components

- **ボタン:** 通常は Base の面と標準の文字。既定アクションは Highlight、キーボードフォーカスは 2px の枠とし、パディングを各方向 1px 減らして寸法を保つ。無効状態は Qt の Disabled 色を使う。
- **入力欄・コンボボックス:** Base の面、Text、細い Mid の枠。フォーカスは Highlight の枠。コンボの矢印は Qt の描画を維持する。
- **数値欄:** 28px の最小高さだけを指定し、上下ボタン・矢印・フォーカスは標準 Qt に任せる。背景や内部余白を一括で上書きしない。
- **タブ:** 標準のタブ操作を維持し、選択中のタブを面と 2px の下線で示す。
- **辞書一覧:** 行選択、交互の面、罫線を省いた一覧、左揃えの見出し。長い語の表示と編集は標準の省略・横方向の入力スクロールに任せる。
- **Classic UI 候補テーマ:** 候補番号・候補・補助情報・ページ移動を標準 Fcitx のまま描く。縦横配置やフォントはテーマから変更しない。
- **Qt Quick 候補表示:** フォーカスを受け取らないポップアップに、実際の候補・注釈・補足・ページを表示する。X11 / XWayland・D-Bus 経路はクリックで候補を選択し、Enter で確定する。native Wayland 経路は互換修正版 Classic UI の能力と実行バージョンを確認した場合にマウス選択とホイールを有効にする。未確認時は空の入力領域でキーボード操作専用に戻す。ページ操作も実データを切り替える。候補行は短く保ち、選択中の候補の説明を右側の専用欄に全文表示する。一覧幅は既定232 logical pxで160〜400 pxに調整でき、別候補の長さでは変動しない。説明欄の開閉による伸縮は許容する。候補本文の長い1行は中央を省略して末尾を残す。説明は折り返し、長い場合は Ctrl+Alt+PageUp / PageDown、ホイール、スクロールバーで末尾まで読める。説明送りはフォーカスを移さず、現在の説明が縦にあふれる場合だけ受け付ける。通常の PageUp / PageDown は候補操作に残す。ページ操作は高さ制限時も表示し、表示言語は既存の UI/Language に従う。入力先からフォーカスが離れると表示と保持文字列を消す。パネル停止時は Classic UI に戻り、他の入力メソッドも Classic UI が担当する。native Wayland の接続やプロトコルを利用できない場合、および未対応の Wayland frontend（v2 を含む）も Classic UI に戻す。同じ QML を ARGB バッファへ描く native Wayland 経路では、ソフトウェア描画が変更領域だけを更新するため、同じ寸法の画像をフレームごとに消去しない。
- **表示サイズ設定:** 候補表示専用の標準 Qt ダイアログ。表示サイズ・一覧幅・説明欄幅・カーソル追従の待ち時間と、適用・既定に戻す・閉じるを持つ。表示言語は既存の UI/Language とシステムロケールに従う。保存した倍率は再起動なしで次の候補表示から反映する。既存の設定画面・辞書の UI とは別である。

アプリ内の未確定文字は、どちらの候補表示でも入力先アプリが描く。

実装の正本は[共有 QSS](../overlay/src/natsc_settings/appearance.qss)、[設定の組み立て](../overlay/src/natsc_settings/ui_language.cc)、[辞書 GUI](../scripts/natsc_dictionary_gui.py)。共通スタイルは設定バイナリへ埋め込み、辞書の常用 runtime にも同じファイルを配置する。Qt Quick 候補表示の正本は [CandidatePanel.qml](../candidate-ui/CandidatePanel.qml)、[panel.py](../candidate-ui/panel.py)、[addon.cc](../candidate-ui/addon.cc)、[wayland_surface.cc](../candidate-ui/wayland_surface.cc)、[wayland_surface.h](../candidate-ui/wayland_surface.h)、[offscreen_scene.py](../candidate-ui/offscreen_scene.py)、[appearance.py](../candidate-ui/appearance.py)、[settings.py](../candidate-ui/settings.py) と[導入処理](../scripts/install_candidate_ui.py)。

候補表示の接続・描画・配置と既知の制約は[検証ガイド](candidate-ui.md#対応範囲と既知の制約)および[テストと制約](testing.md#機能ごとの制約)を参照する。撮影時の位置・寸法は観測値であり、配置の固定値ではない。

## Do's and Don'ts

- **Do** Qt のシステムフォント・色の役割・キーボード操作を継承する。
- **Do** 日英、通常と暗色、小さいウィンドウ、空・選択・エラー状態を実画面で確認する。
- **Do** 候補テーマが Classic UI 共通であることを、選択前に示す。
- **Don't** 保存・辞書・変換の動作を、見た目の変更に混ぜない。
- **Don't** テーマでアプリ内の未確定文字まで統一できると説明しない。
- **Don't** 撮影に使った配色・フォントを、全デスクトップ共通の既定として固定しない。
