# Mozc候補のjinen再評価実験

本番の推論経路を変更せず、Mozcの実候補をjinen Q5で評価する。入力は公開AJIMEE-Benchの200問から5問おきに選んだ40問と、合成6問だけを使用する。

## 方法

1. 新しい一時プロファイルとincognito設定で、Mozc `StartConversion` の通常の先頭結果を取得する。
2. `StartPrediction` を実変換器有効で実行し、候補の `key` が入力読み全体と一致する全文候補だけを取得する。通常の先頭結果を含め、NFKCで重複を除いた最大8候補。正解から候補を追加しない。
3. jinenの公式形式で、左文脈24文字・読み・候補をNFKC正規化する。
4. llama.cpp C APIで `sum log p(候補の各トークンとEOS | プロンプト)` を計算し、最大値の候補を選ぶ。長さ正規化やMozcコストの混合は行わない。
5. 同じC API・同じモデル・同じ入力でgreedy生成（最大64トークン）も行う。各方式3回。候補評価の間では一致するプロンプトのKVだけを再利用し、greedyと候補評価の前にはKVを消す。

得られた候補内に正解が存在する割合（oracle）も別に記録する。正解が候補外なら、この再評価だけでは回復できない。候補はMozc辞書の読みを保持するが、本番Natscの逆変換による採用検証はこの実験では実行しない。

## ビルド

既存の`make build`で準備されたMozcソース・辞書と、同じ版のllama.cpp静的CPUライブラリーを使う。`$LLAMA_BUILD`はそのビルドディレクトリに読み替える。この環境での測定は`/tmp/natsc-llama-build`のライブラリーを使用した。`/tmp`の空きが少ないため新しい実験出力はすべて`build/benchmark/`以下に置く。

```sh
mkdir -p build/mozkey/src/natsc_rerank build/benchmark
cp experiments/candidate-rerank/mozc_candidates.cc experiments/candidate-rerank/BUILD.bazel build/mozkey/src/natsc_rerank/
cd build/mozkey/src
bazelisk build //natsc_rerank:mozc_candidates --dynamic_mode=off --copt=-fvisibility=hidden --linkopt=-Wl,--exclude-libs,ALL
cd ../../..
cp -p build/mozkey/src/bazel-bin/natsc_rerank/mozc_candidates build/benchmark/rerank-mozc-candidates
```

```sh
LLAMA_BUILD=/tmp/natsc-llama-build
c++ -O3 -std=c++20 -Wall -Wextra -Werror \
  -Ibuild/llama.cpp/include -Ibuild/llama.cpp/ggml/include \
  experiments/candidate-rerank/score_candidates.cc \
  -Wl,--start-group "$LLAMA_BUILD/src/libllama.a" \
  "$LLAMA_BUILD/ggml/src/libggml.a" "$LLAMA_BUILD/ggml/src/libggml-cpu.a" \
  "$LLAMA_BUILD/ggml/src/libggml-base.a" -Wl,--end-group \
  -lgomp -lpthread -ldl -o build/benchmark/rerank-scorer
build/benchmark/rerank-scorer --self-test
python3 -m unittest discover -s tests -p test_candidate_rerank.py -v
```

## 測定

CPU/GPUの別の測定やビルドが終了してから実行する。

```sh
python3 experiments/candidate-rerank/benchmark.py
python3 experiments/candidate-rerank/benchmark.py --hybrid
```

CPU 4スレッド、context 1024、batch/ubatch 512。モデルロードと合成入力のウォームアップは推論時間に含めない。候補評価時間は全候補のトークン化・decode・log-softmaxを含み、候補抽出時間を加えた値も別に記録する。Fcitx、IPC、180msの要求タイムアウト、採用判定は含まない。通常のHTTPサーバー経由の過去の時間と厳密には比較できない。

結果は`docs/benchmarks/rerank-results-2026-10-28.json`。`--hybrid`はその実測greedy出力を候補へ残し、`rerank-hybrid-results-2026-10-28.json`に保存する。正解を候補に追加しない。hybridの実行時間には生成も必要なので、`greedy_plus_rerank_latency`および抽出を加えた値を見る。生成案は辞書の読み保持が証明された候補ではなく、結果の`key`を`null`にして区別する。

この測定のMozc抽出器は初期のBazel `fastbuild`（最適化なし）。スコアラとllama.cpp静的ライブラリーは最適化済み。抽出時間は最適化ビルドで改善し得るため、本番の時間と見なさない。バイナリーを`build/benchmark/rerank-mozc-candidates`へ実体コピーしており、後続の本番Bazelビルドによる`bazel-bin`の切り替えに影響されない。

評価入力・参照解は[AJIMEE-Bench](https://github.com/azooKey/AJIMEE-Bench/tree/401666cd56d1a570c2021798b64b6da4396bfd45)由来、CC BY-SA 3.0。モデルと上流コミットはルートの`upstream.json`と既存モデル比較記録を参照。

この実験は候補集合・尤度による順位付けの有効性を調べるもので、本番の既定モデル、AI補正の待ち時間、ユーザー辞書、普段のIME設定は変更しない。
