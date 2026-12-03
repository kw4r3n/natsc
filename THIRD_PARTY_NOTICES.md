# Third party sources

Natscで新規作成したコードはルートの[MIT License](LICENSE)に従う。上流から取得・派生したコードとパッチの対象部分、例文・辞書・モデル・評価データには、それぞれ元のライセンスと著作権表示を保持する。ルートのライセンスでこれらを再ライセンスするものではない。

Natscは次のソースを固定版で取得して組み合わせる。元のライセンス・著作権表示は取得したソース内に保持する。バイナリを再配布する場合は、それぞれの条件とソース提供要件を確認する。

| 対象 | 出典 | 表示されているライセンス |
| --- | --- | --- |
| MozcとMozkeyの変換・補正処理 | [Mozkey](https://github.com/koyasi777/mozkey/tree/51958b25efb758f6ab702f84a329369c8fca02f7) | LICENSE参照。MozcコードはBSD 3-Clause、辞書には別の条件も含む |
| Fcitx 5との接続コード | [fcitx/mozc](https://github.com/fcitx/mozc/tree/58def27523e896b2d55f18c7e2a1604434b6d959/src/unix/fcitx5) | ファイルごとのBSD系・LGPL表記を保持 |
| 推論ランタイム | [llama.cpp](https://github.com/ggml-org/llama.cpp/tree/16d222fc5ead59d20039501a37251c9ed457a454) | MIT |
| 推論プロンプトのNFKC正規化 | [utf8proc](https://github.com/JuliaStrings/utf8proc) | MIT。Unicodeデータの表示は上流のLICENSE.md参照 |
| jinen v2 small Q5_K_M・比較用Q8_0 | [togatogah/jinen-v2-small.gguf](https://huggingface.co/togatogah/jinen-v2-small.gguf/tree/3461d0573ab447985badde3174165b967d06076c) | CC BY-SA 4.0。学習コーパスの一部に国立国会図書館の全国書誌データ・国立国会図書館サーチの書誌データ（2026年7月9日取得）を加工して使用。加工・モデル作成はHitoshi Togasaki |
| 比較用Zenz v2.5 medium | [Miwa-Keita/zenz-v2.5-medium](https://huggingface.co/Miwa-Keita/zenz-v2.5-medium/tree/623bc8edf5417129b8269b628223d08245e9c68e) | CC BY-SA 4.0。Keita MiwaによるモデルをローカルでGGUF F16へ変換しQ5_K_Mに量子化 |
| 比較用AJIMEE-Bench JWTD_v2/v1 | [azooKey/AJIMEE-Bench](https://github.com/azooKey/AJIMEE-Bench/tree/401666cd56d1a570c2021798b64b6da4396bfd45) | CC BY-SA 3.0。日本語Wikipedia入力誤りデータセットv2を基に構築。比較結果JSON内の評価入力・参照解にも適用 |
| 通常補完の公開例文 | [Tatoeba CC0部分](https://tatoeba.org/en/downloads) | CC0 1.0。英語・フランス語の検証済み圧縮スナップショットを`latin/data/source/`に保持。由来・SHA-256・分割と評価は生成物の`SOURCES.json`参照 |
| ドイツ語・ハンガリー語の公開例文 | [Tatoeba詳細例文](https://tatoeba.org/en/downloads) | [CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/)。Tatoeba contributors。名前付き著作者の先頭5万行を各言語から抽出し、元の文ID・本文・ユーザー名を圧縮スナップショットへ保持。全著作者の一覧を生成物の`README_corpus_de.txt`・`README_corpus_hu.txt`へ同梱。モデルは正規化・トークン化・集計した派生物。原本取得ハッシュと抽出条件は`latin/data/source/de-hu-selection.json`参照 |
| フランス語スペル辞書 | [LibreOffice/dictionaries](https://github.com/LibreOffice/dictionaries/tree/4f1df64b2e8e14751aa7c2205d170ca016071315/fr_FR/dictionaries) | MPL 2.0。Olivier R. / Grammalecte。`fr.aff`・`fr.dic`と上流の`README_dict_fr.txt`を保持 |
| ドイツ語スペル辞書 | [LibreOffice/dictionaries/de](https://github.com/LibreOffice/dictionaries/tree/4f1df64b2e8e14751aa7c2205d170ca016071315/de) | GPL v2またはv3からv2を選択。Bjoern Jacke / Franz Michael Baumann、igerman98/frami。原本はISO-8859-1、生成時にUTF-8へ変換しaffixへ`SET UTF-8`・`FLAG UTF-8`を指定。上流のREADMEとGPL v2本文を同梱し、原本・変換後のSHA-256と固定版URLを`SOURCES.json`へ保持 |
| ハンガリー語スペル辞書 | [LibreOffice/dictionaries/hu_HU](https://github.com/LibreOffice/dictionaries/tree/4f1df64b2e8e14751aa7c2205d170ca016071315/hu_HU) | MPL 2.0またはLGPL v3+からMPL 2.0を選択。László Németh & Ferenc Godó、2025、Magyar Ispell 1.9。辞書・affixは未変更のUTF-8原本、上流READMEを同梱 |
| 日英自動混在入力・外国語補完のライブラリ | Fcitx Spell、SQLite 3、Hunspell | 導入済みシステムライブラリを利用。各パッケージのライセンス・著作権表示を参照 |
| Vulkan構築用ヘッダー | [KhronosGroup/SPIRV-Headers](https://github.com/KhronosGroup/SPIRV-Headers/tree/fbf86836a9b1966586faf7be7bb8a6440e156d62) | 上流LICENSE参照。検証用の作業領域内に配置 |

Mozkey独自のdaily辞書は取り込まない。jinenモデルは国立国会図書館が作成・提供・保証するものではない。モデルの利用・再配布条件と出典は、固定版リポジトリのモデルカードを参照。

## 候補パネルの Wayland プロトコル

`candidate-ui/protocol/input-method-unstable-v1.xml` は [wayland-protocols 1.45](https://github.com/wayland-mirror/wayland-protocols/blob/1.45/unstable/input-method/input-method-unstable-v1.xml) の未変更の定義。Copyright © 2012, 2013 Intel Corporation、MIT と同等の許諾・著作権・免責文をファイル内に保持する。ビルド時にシステムの wayland-scanner で C 宣言を生成し、導入済み libwayland-client を利用する。

## Fcitx Classic UI 互換パッチ

任意のユーザー領域向け Classic UI ビルドでは、[fcitx/fcitx5](https://github.com/fcitx/fcitx5) の Fcitx 5.1.23（コミット `27cca6e0239938b2d53937061d0980c087856b22`）を使用します。
Classic UI のソースコードは LGPL-2.1-or-later に従い、著作権は CSSlayer および他の Fcitx コントリビューターに帰属します。
本リポジトリに含まれるソースパッチは `candidate-ui/patches/fcitx5-5.1.23-foreign-surface.patch` であり、`scripts/build_classicui_pointer_safe.py` が対応するソースおよび固定版サブモジュールを取得して修正版ライブラリをビルドします。取得したソース内には上流のライセンスおよび著作権表示をそのまま保持し、コンパイル済みのサードパーティ製ライブラリはリポジトリに同梱しません。
