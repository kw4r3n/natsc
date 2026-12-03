# ローカル変換モデルの比較（2026-10-27）

現行のjinen Q5を既定として維持する。Q8の改善は左文脈64文字で1問にとどまり、現行の24文字では差がなかった。Zenz mediumは「折り紙」の文脈を改善したが、推論が遅く、一部入力でHTTP 500も発生した。この200問の結果から、モデル全般の優劣は断定しない。

## 実測結果

現行IMEに合わせた左文脈24文字。Accuracyは許容解のいずれかとの完全一致で、NFKC列は出力と参照解の両方を正規化する。失敗した要求も不正解に含める。

| モデル | 重みファイル容量 | 完全一致 | NFKC一致 | HTTP往復 p50 | p90 | p99 | 180ms超 / 600要求 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| jinen v2 small Q5_K_M（現行） | 81.1 MB | 159/200 | 171/200（85.5%） | 35.11 ms | 87.08 ms | 154.44 ms | 4 |
| jinen v2 small Q8_0 | 117.2 MB | 159/200 | 171/200（85.5%） | 41.02 ms | 102.22 ms | 175.65 ms | 3 |
| Zenz v2.5 medium Q5_K_M | 230.0 MB | 169/200 | 170/200（85.0%） | 190.26 ms | 587.62 ms | 1102.84 ms | 332 |

MBは十進表記で、RAM使用量ではない。正解数は各入力の1回目、遅延は3回分600要求から集計した。3回それぞれのNFKC正解数はQ5が171、Q8が171、mediumが170で変わらなかった。mediumのみ1問で出力表現が変わったが、正解数には影響しなかった。

左文脈64文字でも確認した。

| モデル | NFKC一致 | p50 | p90 | p99 | 180ms超 / 600要求 | HTTPエラー |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| jinen Q5 | 171/200（85.5%） | 30.08 ms | 75.25 ms | 144.27 ms | 1 | 0 |
| jinen Q8 | 172/200（86.0%） | 38.43 ms | 96.59 ms | 143.64 ms | 2 | 0 |
| Zenz medium Q5 | 170/200（85.0%） | 192.72 ms | 548.80 ms | 1164.50 ms | 329 | 3 |

Q8が改善したのはindex `773` の1問で、Q5の「バースデーソングを送ったりする中。」に対して「バースデーソングを贈ったりする仲。」を生成した。24文字条件では両モデルの正誤は全200問で一致した。配布元のベンチ数値とはランタイム等が異なり、完全再現ではない。

## 文脈・結合動作

次の合成入力は各3回とも同じ結果だった。

| 左文脈＋読み | jinen Q5 | jinen Q8 | Zenz medium Q5 |
| --- | --- | --- | --- |
| 折り紙の作り方です。＋カミヲキル | 髪を切る | 髪を切る | 紙を切る |
| 折り紙を作るので、＋カミヲキル | 髪を切る | 髪を切る | 紙を切る |
| ハサミを使って＋カミヲキル | 髪を切る | 髪を切る | 髪を切る |
| 美容院に行って＋カミヲキル | 髪を切る | 髪を切る | 髪を切る |
| 歯が痛いので＋ハイシャ | 歯医者 | 歯医者 | 歯医者 |
| 車が壊れたので＋ハイシャ | 廃車 | 廃車 | 廃車 |

Q8は既存scorerとFcitxテスト入力欄でも確認した。モデルsmokeの4件、文脈から「廃車」への更新、Enter確定、フォーカス移動後の古い結果の取消が通った。「紙」を要求する既存の結合テストは「髪」を表示して失敗し、期待値は変更していない。[結合テスト結果](../benchmarks/q8-integration.json)。

Zenz mediumはモデル単体の評価。現行scorerはjinen用のプロンプトを扱うため、mediumをIMEへ接続するにはv2.5形式への対応が必要で、結合動作は未検証。半角カナの合成入力も、NFKCを行うjinenは変換できたが、公式v2形式をそのまま使うmediumは半角カナを出力した。

## 出力上限・失敗

現行scorerと同じ出力上限64トークンで比較した。トークナイザーが違うため、同じ文字数を出力できるとは限らない。mediumは24文字文脈で4問が上限に達した（3回合計12要求）。jinenの初回測定では停止理由を記録していないため、結果JSONでは上限到達数を`null`にしている。

64文字文脈のmediumではindex `1405` が3回ともHTTP 500を返した。応答は `The model produced output that does not match the expected Content-only format`。失敗として集計し、入力を除外していない。

上限到達・エラーの4問を、上限256トークンで各1回再試験した。24文字文脈では1問が不正解から正解へ変わり、元の200問の他の結果と合わせると171/200になる。64文字文脈では正解数の増加はなかった。HTTP 500は24文字で1問、64文字で2問残った。上限増加だけでは解消しない。[補足結果](../benchmarks/medium-long-output.json)と[再試験スクリプト](../benchmarks/probe_long_outputs.py)を参照。

## 条件と再現用データ

- CPU: AMD Ryzen 9 5900X、4スレッド。GPUは使っていない。
- llama.cpp: `16d222fc5ead59d20039501a37251c9ed457a454`、CPU Release/nativeビルド。既存の[トークナイザー識別パッチ](../../runtime/llama-vocab.patch)を適用。
- `n_ctx=1024`、単一スロット、greedy（temperature 0 / top_k 1 / top_p 1）、cache_prompt有効、出力上限64トークン。バッチ処理も4スレッド。
- 各モデルの起動後にウォームアップし、同じ順序の公開200問＋合成8問を3周。24文字条件の後に64文字条件を測定。
- jinenは公式形式 `EE02 + 文脈 + EE00 + 読み + EE01` をNFKC正規化。文脈なしではEE02を省略。
- Zenz v2.5は[公式実装](https://github.com/azooKey/AzooKeyKanaKanjiConverter/blob/04ce2ec3afe2bd6f92fcae1dc15a2357d332c27a/Sources/KanaKanjiConverterModule/ConversionAlgorithms/Zenzai/Zenz/ZenzPromptBuilder.swift)の `EE00 + 読み + EE02 + 文脈 + EE01`。文脈なしではEE02を省略。
- タイムアウトを30秒に延ばして遅い結果も回収。遅延はHTTP要求開始から応答完了までで、起動・モデルロード・Fcitx・IPC・採用検証・入力停止待ちは含まない。実際のIMEでは180msの要求期限があり、ここで正解しても遅れて採用されない場合がある。
- CPU固定や他プロセスの完全排除はしていない。逐次測定であり、遅延の小差は順位を保証しない。

評価データは[AJIMEE-Bench JWTD_v2/v1](https://github.com/azooKey/AJIMEE-Bench/tree/401666cd56d1a570c2021798b64b6da4396bfd45)、200問。日本語Wikipedia入力誤りデータセットv2を基にしたCC BY-SA 3.0の入力・参照解を使用し、結果JSONにも含める。モデル・データの版と取得ファイルのSHA-256は[manifest](../benchmarks/model-comparison-manifest.json)、全出力・遅延は[結果JSON](../benchmarks/results-2026-10-27.json)に保存した。

Q8は[配布済みGGUF](https://huggingface.co/togatogah/jinen-v2-small.gguf/tree/3461d0573ab447985badde3174165b967d06076c)を取得。mediumは[元のBF16重み](https://huggingface.co/Miwa-Keita/zenz-v2.5-medium/tree/623bc8edf5417129b8269b628223d08245e9c68e)をF16 GGUFに変換してQ5_K_Mへ量子化した。変換ツールに[識別パッチ](../benchmarks/zenz-v2.5-converter.patch)を追加し、評価200プロンプト＋Unicode等の2ケースについて元のHFトークナイザーとGGUFのトークンID列の一致を確認した。

変換時のPython依存は[固定一覧](../benchmarks/conversion-requirements.txt)。CPU版torchの取得には`https://download.pytorch.org/whl/cpu`を使う。変換時の主要コマンドは次のとおり。変換ツールのコピーにだけ識別パッチを適用し、通常ビルドのソースは変更しない。

```sh
cp -a build/llama.cpp build/benchmark/llama-converter
git -C build/benchmark/llama-converter apply "$PWD/docs/benchmarks/zenz-v2.5-converter.patch"
build/benchmark/.venv/bin/python build/benchmark/llama-converter/convert_hf_to_gguf.py build/benchmark/zenz-v2.5-medium-hf --outtype f16 --outfile build/models/zenz-v2.5-medium-f16.gguf
cmake --build build/runtime --target llama-quantize -j 4
build/runtime/bin/llama-quantize build/models/zenz-v2.5-medium-f16.gguf build/models/zenz-v2.5-medium-Q5_K_M.gguf Q5_K_M 4
```

モデルとデータを上記の版で`build/`へ取得後、[比較スクリプト](../../tests/compare_models.py)を実行する。通常実行は3モデルを測定し、`build/benchmark/results.json`へ保存する。

```sh
build/benchmark/.venv/bin/python tests/compare_models.py
build/benchmark/.venv/bin/python docs/benchmarks/probe_long_outputs.py
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

既定のダウンロード先・起動モデルはjinen Q5のまま。普段のIME設定は変更していない。GPU、一般アプリでの常用、mediumのIME結合、元HF重みとの生成結果の一致は検証していない。
