# CPUスレッド数・Vulkanの比較（2026-10-28）

このRyzen 9 5900XではCPU 6スレッドが最も低遅延だった。Vulkanは中央値が短い一方、180msを大きく超える要求が残るため、常用の既定にはしない。CUDAは測定していない。

## 測定

同一のjinen v2 small Q5_K_Mを使い、AJIMEE-Benchの200問から事前に固定した`[::4]`の50問と、既存の合成8問を各3回変換した。各設定174要求。700ms等の入力停止待ち、Mozc、scorer IPC、採用判定は含まず、HTTP要求開始から応答完了までを測る。

| 設定 | p50 | p90 | p99 | 180ms超 | NFKC正解数 / 58 |
| --- | ---: | ---: | ---: | ---: | ---: |
| CPU 4（既存） | 30.70ms | 74.65ms | 134.73ms | 0/174 | 46 |
| CPU 2 | 45.88ms | 112.20ms | 213.91ms | 7/174 | 46 |
| CPU 6 | 25.20ms | 58.92ms | 109.35ms | 0/174 | 46 |
| CPU 8 | 32.82ms | 76.21ms | 131.43ms | 0/174 | 46 |
| Vulkan・CPU補助4 | 14.91ms | 37.40ms | 3372.71ms | 5/174 | 47 |

正解数は各入力の1回目で、3回それぞれの正解数も同じだった。全設定でHTTPエラー・出力上限到達は0件。GPUではCPU4と3問の出力が異なり、正解になったのはindex `1763`の1問。これは少数の固定入力による実験で、モデル全般の精度向上を示さない。

測定順はCPU4→2→6→8→Vulkan4。CPU4の冒頭数秒に別担当の小規模ビルドが重なった可能性があるため、CPU6→4の逆順でも再測定した。

| 再測定 | p50 | p90 | p99 | 180ms超 | NFKC正解数 / 58 |
| --- | ---: | ---: | ---: | ---: | ---: |
| CPU 6 | 22.91ms | 55.47ms | 102.16ms | 0/174 | 46 |
| CPU 4 | 27.56ms | 64.75ms | 129.54ms | 0/174 | 46 |

再測定でも冒頭のCPU6に小規模ビルドが重なった可能性がある。CPU6は両方の測定でCPU4より中央値が約17〜18%短かった。ただしCPU固定・他プロセスの完全排除はしておらず、他の機体や負荷では順位を保証しない。

## GPUの遅延

Vulkanの各周の中央値は22.25 / 11.83 / 13.10msだったが、180ms超の要求は1周目に4件、3周目にも1件あった。index `1825`は1周目3372.71ms、2周目7.03ms、3周目2489.22ms。初回のパイプライン生成だけが原因とは断定できず、原因の切り分けは未実施。

Vulkanサーバーのreadyまでは4343.77ms、最初の合成入力の推論は1006.84msだった。これらは表の174要求から除外している。CPU6ではready101.15ms、最初の推論28.34ms。モデルファイルはページキャッシュにある状態であり、コールドブート時間の測定ではない。

GPUはNVIDIA GeForce RTX 3080 Ti、VRAM 12288MiB、driver 615.78.08。Vulkan0に全層オフロードを指定した。既存のGPU利用は止めていない。利用率は開始時34%、終了時9%、使用VRAMは開始1629MiB / 終了1634MiBだった。共有GPU負荷の変動もあり、秒単位の遅延の原因は未確定。

## 再現

- jinen Q5のSHA-256: `80482707513d6b67dafc31774371cf95d765542abf8d74eebf5f32f92d788bd3`
- llama.cpp: `16d222fc5ead59d20039501a37251c9ed457a454`、Release/nativeビルド。
- 同時要求1、`n_ctx=1024`、左文脈24文字、出力上限64トークン。
- temperature0 / top_k1 / top_p1、cache_prompt有効、入力プロンプトNFKC正規化。
- CPU側は`--gpu-layers 0`、Vulkan側は`--gpu-layers all --device Vulkan0`。`--threads-batch`もそれぞれのCPUスレッド数に合わせた。
- 認証付き127.0.0.1だけを使用し、入力ログを無効化。各設定の終了時に自分のサーバーを停止した。普段のIMEや他のGPUプロセスは変更していない。

[測定スクリプト](../../scripts/benchmark_runtime.py)、[全出力・時間](runtime-results-2026-10-28.json)、[CPU逆順再測定](runtime-cpu-confirm-2026-10-28.json)、[ビルド情報](runtime-build-2026-10-28.json)を保存した。評価入力・参照解は[AJIMEE-Bench](https://github.com/azooKey/AJIMEE-Bench/tree/401666cd56d1a570c2021798b64b6da4396bfd45)のCC BY-SA 3.0に従う。

```sh
python3 scripts/benchmark_runtime.py --vulkan-server build/runtime-vulkan/bin/llama-server
python3 -m unittest discover -s tests -p 'test_benchmark_runtime.py' -v
```

CUDA toolkit/nvccがなかったため、既存のVulkan開発ツールを使った。追加で必要だった[SPIRV-Headers](https://github.com/KhronosGroup/SPIRV-Headers/tree/fbf86836a9b1966586faf7be7bb8a6440e156d62)だけを`build/benchmark/runtime-vulkan-deps`へ配置し、システムのパッケージは変更していない。configure時は`-DCMAKE_PREFIX_PATH="$PWD/build/benchmark/runtime-vulkan-deps"`、build時だけ`CPLUS_INCLUDE_PATH="$PWD/build/benchmark/runtime-vulkan-deps/include"`を指定した。

GPUの秒単位の遅延原因、CUDA、GPUを使ったFcitx結合動作は未検証。CPU6への変更がIME全体へ与える効果も、このHTTP単体測定だけでは保証しない。
