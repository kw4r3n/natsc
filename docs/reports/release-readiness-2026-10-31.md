# 公開前の検証記録 — 2026-10-31

この日付時点の検証結果と未確認項目。現行の仕様は[README](../../README.md)、公開時の手順は[公開手順](../releasing.md)を参照。

## 実施した確認

| 対象 | 結果 |
| --- | --- |
| Pythonテスト | `QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -p 'test_*.py' -v`：88件成功 |
| ネイティブ設定・接続 | `config_handler_test`、`zenz_unix_socket_client_test`、`natsc_settings_client_test`：3ターゲット成功 |
| 設定GUI | `tests/verify_full_settings.py`：日本語・English、全言語と全機能の保存、表示方式の保存・再表示、プロセス再起動、保存失敗時の保護を確認 |
| 外国語エンジン | `make -C latin smoke`：言語の独立、補完・修正・予測の個別切り替え、学習無効時の未作成、履歴保持、別言語の入力保持、古い候補の拒否、4言語の補完と学習再読込を確認 |
| X11の実接続 | `tests/verify_quick_panel.py`：表示方式の切り替え、標準フォールバックからQt Quickへの復帰時に一つだけ表示、クリック・Tab・Enter、再接続、サービス停止時のフォールバックを確認 |
| native Wayland | 既存のnative-pointer試験を別のKWinと新しいZenプロファイルで拡張し、表示方式の切り替え前後でinput-methodウィンドウが各1個、クリック選択・Enter確定、同じFcitxでのClassic UI復帰を確認。常用デスクトップには合成入力を送っていない |
| 実モデル | `tests/smoke_model.py`：合成入力4件で期待値と一致 |
| ソースの組み立て | 別ディレクトリの固定コミットから全パッチ・overlay・翻訳を生成し、2回目のprepareも成功。固定ソースのGitオブジェクトにはローカルキャッシュを利用 |
| 文書・差分 | Markdownのローカルリンク先と`git diff --check`を確認 |

## アプリ側候補一覧との二重表示の修正

カーソル位置変更の監視処理がQt Quickを直接更新し、Fcitxの`ClientSideInputPanel`判定を迂回していたため、ChatGPTの候補一覧とQt Quickが同時表示された。更新要求をFcitxのUI管理へ戻し、アプリ側表示への切り替え時にはQt Quickも閉じるよう修正した。

別のD-Bus接続で、アプリへ候補一覧が届き、Qt Quickが開かないことを検証した。修正前のバイナリでassertが失敗し、修正後に成功した。途中でアプリ側表示へ変わる場合も、Qt Quickと標準フォールバックの両方が閉じることを確認した。X11および分離したKWin/Waylandでの切り替え・クリック確定・フォールバック試験も通過した。

## 公開前に残る確認

新規環境での全ビルド・`make test`全体、KDE以外の環境、倍率の異なる複数モニター、長時間の常用は未完了。初回公開のバージョンとコミットを確定し、コミット済みソースからアーカイブを作り直す。

バイナリ配布は今回の対象に含めない。配布する場合のライセンス本文・出典・対応ソースは配布物ごとに準備する。[公開手順](../releasing.md)と[既知の制約](../testing.md)を参照。
