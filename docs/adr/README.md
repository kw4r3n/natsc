# 設計判断記録（ADR）一覧

Natsc の主要なアーキテクチャおよび設計上の判断を時系列で記録しています。後続の ADR によって範囲が更新されている項目については、最新の ADR および利用ガイドを参照してください。

| ADR | 概要 | 状態・補足 |
| --- | --- | --- |
| [0001](0001-linux-local-conversion.md) | Linux / Fcitx 5 向けローカル AI ライブ変換の基本構成 | 初期方針（`jinen v2 small Q5_K_M`） |
| [0002](0002-performance-and-multilingual.md) | 応答速度改善の実験と AI を使わない多言語通常補完 | 実装・測定済み |
| [0003](0003-user-dictionary-and-selection-learning.md) | ユーザー辞書ストレージと候補選択学習 | 採用（GUI 方針は 0005・0006 で拡張） |
| [0004](0004-runtime-independent-of-source.md) | 作業フォルダに依存しない常用ランタイムの配置 | 採用 |
| [0005](0005-settings-and-dictionary-gui.md) | 設定とユーザー辞書 GUI の初期設計 | 採用（設定画面は 0006 で統合） |
| [0006](0006-full-mozc-settings.md) | Mozc 設定画面の再利用と設定保存の一元化 | 採用（現行の設定画面） |
| [0007](0007-ui-language.md) | 日本語・英語の UI 表示言語切り替え | 採用 |
| [0008](0008-qt-quick-candidate-ui.md) | Qt Quick 候補パネルの正式採用・選択制・追従仕様 | 採用（現行の候補表示） |

[README へ戻る](../../README.md)
