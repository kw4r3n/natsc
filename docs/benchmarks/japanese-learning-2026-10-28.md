# 日本語の候補学習と再起動後の保持（2026-10-28）

現在のNatscには、Mozc由来の候補順位学習と保存が動作している。専用のFcitxテスト入力欄で候補を選びEnterで確定したところ、次の変換で選んだ語が先頭へ上がり、Fcitx/Mozcプロセスを終了して起動し直しても保持された。今回、この動作のための新しい日本語学習処理は追加していない。

| ローマ字入力 | 新規プロファイルの先頭 | 選択した候補 | 選択前の順位 | 選択後 | 別プロセスで再起動後 | 別の未学習プロファイル |
| --- | --- | --- | ---: | --- | --- | --- |
| `koushou` | 交渉 | 公証 | 2 | 公証が先頭 | 公証が先頭 | 交渉が先頭 |
| `hashi` | 橋 | 箸 | 2 | 箸が先頭 | 箸が先頭 | 橋が先頭 |
| `kikan` | 期間 | 機関 | 2 | 機関が先頭 | 機関が先頭 | 期間が先頭 |

## 手順と根拠

試験は公開の合成入力だけを使い、`build/benchmark/japanese-learning-*`以下に毎回新しい保存先を作る。普段の`~/.config/natsc`・Mozcのデータは使わない。scorerのUnix socketが存在しないことを確認し、AIモデルを使わずに実施する。

実際にビルドした`natsc.so`をFcitx testfrontendへ読み込む。ローマ字をキーイベントで送り、Spaceで変換・候補表示し、候補オブジェクトの選択後にEnterで確定する。その後、同じ入力の先頭候補を確認する。候補を調べるだけの入力はEscapeで取り消し、余計な確定をしない。

`instance.save()`から`MozcEngine::save()`を呼び、既存の`MozcDirectClient::SyncData()`で`SYNC_DATA`を実行する。Mozcの同期処理は書き込みスレッドの完了を待つが、その戻り値だけでは保存成功を保証しない。そのため、この試験では実際にそのプロセスを正常終了させ、同じ保存先を新しいFcitx/Mozcプロセスで開き直す。さらに、別の新規保存先の対照実験と比較する。各3例とも、元の2番目の候補が再起動後も1番目にあることをアサートする。

保存先には`segment.db`・`boundary.db`・`.history.db`等が作られた。保存ファイルの内容を表示せず、名前と容量だけを[生の結果JSON](japanese-learning-2026-10-28.json)へ記録した。同JSONには使用addon/probeのSHA-256と、Fcitx全11プロセスのログ保存先も含む。

## 辞書更新と未保存の学習を組み合わせた検証

同じFcitxプロセス内で次も検証した。

1. `koushou`の2番目の候補「公証」を選択・確定する。
2. 履歴ファイル`.history.db`がまだ存在しないことを確認する。保存用一時ファイル`.history.db.tmp`の場所にディレクトリを作り、saveを実行して履歴の書き込みを失敗させる。実際の「Can't save user history data」のログと、保存失敗後も「公証」が先頭に残ることをアサートする。
3. `なつすくじしょとうろく`を変換し、未登録では「夏すく辞書登録」になることを確認する。
4. 別のCLI子プロセスから、この読みと「検証用Natsc登録語」を登録する。次の入力で、その語が先頭に現れる。
5. 同じCLIで登録語を削除する。次の入力で元の「夏すく辞書登録」に戻り、登録語は候補から消える。登録語自体は選択・確定しないため、削除確認を学習履歴で覆い隠さない。
6. もう一度`koushou`を入力し、辞書再読込を挟んでも「公証」が先頭に残ることを確認する。失敗中は`.history.db`が存在しないことを確認し、保存を妨げるディレクトリを除去する。saveにより非空の`.history.db`が実際に作られることを確認して終了し、別プロセスでも「公証」が先頭になることを確認する。候補順位は`segment.db`にも保存されるため、順位だけで履歴予測器の保存成功を判断しない。

このシナリオでは辞書の追加・削除ごとにFcitxを再起動していない。Natscはユーザー辞書だけを再読込し、履歴予測器の再読込を行わない。これにより、履歴の保存に失敗しても、辞書更新のためにメモリー上の未保存学習を古いディスク状態へ戻さない。

## 再実行

リポジトリ直下から、`build/smoke`にNatscのaddon・入力方式定義が準備されている状態で実行する。

```sh
c++ -std=c++20 -O2 -Wall -Wextra -Werror \
  tests/probe_japanese_learning.cc -o build/benchmark/probe_japanese_learning \
  $(pkg-config --cflags --libs Fcitx5Core Fcitx5Module)
python3 tests/verify_japanese_learning.py
```

辞書のライブ再読込と未保存学習の保持も含める場合は、ビルドした登録CLIを指定する。

```sh
python3 tests/verify_japanese_learning.py \
  --dictionary-command build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary
```

`--output PATH`で結果JSONを保存できる。試験プロファイルとログは`build/benchmark/`以下に保持する。候補順位の変更・保存・別プロセスでの再読込、指定時は辞書の追加・削除・未保存学習の保持が一致しなければ失敗する。[C++の実入力probe](../../tests/probe_japanese_learning.cc)、[独立プロセスの比較ハーネス](../../tests/verify_japanese_learning.py)を参照。

検証したのは3つの同音語の明示的な変換・候補確定で、周辺文書のテキストは渡していない。すべての同音語・文脈や一般アプリでの常用、AI候補との順位関係は未検証。
