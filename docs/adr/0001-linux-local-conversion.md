# Linux向けローカルAIライブ変換

状態: 試作方針。ユーザー確定要件はLinux、ローカル推論、jinen v2 small Q5_K_M。

後続の速度実験とAIを使わない多言語補完は[ADR 0002](0002-performance-and-multilingual.md)で扱う。

## 目的と構成

Mozcのかな漢字変換を土台に、入力中の未確定文字列を自動変換し、ローカルAIで文脈に応じて補正する。「Haykey」はHazkeyを指すものと仮定している。

Fcitx 5の入力処理はfcitx/mozc、ライブ変換・非同期補正・出力検証はMozkeyの既存実装を利用する。両者のコミットをupstream.jsonに固定し、Linux用の差分をpatches/に置く。Mozc全体を独自に書き直さない。

入力 → Fcitx 5 → Mozcの即時表示 → 待機 → Unix socket → scorerのNFKC前処理 → 127.0.0.1のllama-serverとjinen → 未確定表示の更新。

推論モデルはjinen v2 small Q5_K_M（約81MB）に固定する。Zenzを前提としたMozkeyの非同期補正・出力検証を再利用し、モデルへ渡すプロンプトのコピーだけをNFKC正規化する。元の入力・周辺テキストと採用時の読み・表記の検証は維持する。

## 試作で守る動作

- AI推論はMozkeyのワーカーで非同期に実行し、入力イベントを待たせない。
- タイマーから完全なSessionCommandを送り、世代と読みの照合による古い結果の破棄を維持する。
- 新しい入力、確定、キャンセル、フォーカス移動後に古い結果を反映しない。
- フォーカス移動時の確定はFcitx 5の標準動作に従う。
- Enterで表示中の結果を確定する。AIの失敗・期限切れ・検証不合格ではMozcを利用する。
- AIへの接続先はローカルUnix socketと127.0.0.1のみ。入力・周辺文脈を外部へ送る機能は追加しない。
- パスワード・機密入力欄では処理を避ける。アプリがその属性を通知しない場合の検出は保証できない。
- 既存MozcとはFcitxの識別子と保存先を分離し、既存の辞書・学習データを自動移行しない。

## 今回追加しないもの

Windows/macOS対応、汎用クラウドLLM、文章の自由な書き換え、モデル学習、新しい辞書形式、見た目の独自設計。

## 検証と残る判断

ソケット切断・不正応答・期限切れ・キャンセルには既存Mozkeyテストを利用する。Fcitxの停止入力中のタイマー実行、確定と表示の一致、フォーカス移動は追加で検証する。

待機時間は実機測定で調整する。補正は、読みを保った候補の選び直しだけではなく生成を伴う。厳密な読み保持を有効にして試すが、逆変換で正しい候補も拒否される場合がある。Zenz v3.2に対する精度・速度の優位性は同条件での比較が必要。

## 参照

- [jinenの固定版](https://huggingface.co/togatogah/jinen-v2-small.gguf/tree/3461d0573ab447985badde3174165b967d06076c)
- [Mozkeyの固定版](https://github.com/koyasi777/mozkey/tree/51958b25efb758f6ab702f84a329369c8fca02f7)
- [Fcitx版Mozcの固定版](https://github.com/fcitx/mozc/tree/58def27523e896b2d55f18c7e2a1604434b6d959)
- [Hazkey](https://hazkey.hiira.dev/): azooKeyとZenzaiを利用する別の変換エンジン。今回のMozc方式と同じ実装ではない。
