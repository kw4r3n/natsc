# Natsc

Linux の Fcitx 5 上で動作する、Mozc ベースのローカル AI ライブ変換 IME です。
[Mozkey](https://github.com/koyasi777/mozkey) のライブ変換・非同期 AI 補正と、[fcitx/mozc](https://github.com/fcitx/mozc) のフロントエンドを組み合わせています。推論は端末内で完結し（既定モデル: `jinen v2 small Q5_K_M`）、入力内容を外部へ送信しません。

## 主な機能

- **日本語ライブ変換とローカル AI 文脈補正**: Space を押さずに Mozc でライブ変換し、入力停止後にローカル AI が文脈を踏まえて補正します。Enter で表示どおり確定でき、入力変更やフォーカス移動後の古い補正結果は採用しません。推論プロセスが停止・失敗した場合も、通常の Mozc 変換で入力を継続できます（[日本語入力と日英混在](docs/japanese-input.md)）。
- **日英自動混在入力**: ひらがな・ローマ字入力のまま英単語を自動判別し、入力方式を切り替えずに日本語と英語を混在入力できます。`F10`（英語）／`F6`（日本語）での修正結果を確定時に学習でき、Fcitx 側の `AutoMixedInput` 設定で有効・無効を切り替えられます（[日本語入力と日英混在](docs/japanese-input.md)）。
- **Qt Quick 候補パネル**: 候補・注釈・ページ操作を表示し、選択中の候補に長い説明がある場合は右側の専用欄に全文を表示します。表示サイズ・一覧幅・説明欄幅を調整でき、設定から Fcitx 標準の Classic UI との切り替えやフォールバックにも対応します（[Qt Quick 候補パネル](docs/candidate-ui.md)）。
- **専用の設定 GUI・ユーザー辞書 GUI / CLI**: 日本語 / English の表示切り替えに対応し、変換設定・ユーザー辞書・学習データは Natsc 専用領域に分離して保存します。既存の Mozc データは変更・自動移行しません（[設定とユーザー辞書](docs/settings-and-dictionary.md)）。
- **外国語補完（Natsc Latin）**: 英語・フランス語・ドイツ語・ハンガリー語の単語補完・スペル修正・次単語予測・明示選択学習を、AI や通信を使わない別の入力方式として提供します。各言語は既定で無効で、「Natsc 設定」の「外国語」タブから言語と機能を個別に有効化できます（[外国語の補完](docs/latin.md)）。

## クイックスタート

ユーザー領域へ一括で導入するインストーラーを用意しています（`sudo ./install.sh` ではなく、必ず通常ユーザーで実行してください。詳細な依存関係や手動配置は[ビルドとインストール](docs/setup.md)を参照してください）。

```sh
./install.sh
```

または `make install` を実行します（Arch 系・Debian / Ubuntu 系・Fedora 系・openSUSE 系に対応）。依存パッケージのチェック（不足時はディストリ別の導入コマンド提示および対話での自動インストール）、Bazelisk・既定モデルの検証付き取得、ビルド、ユーザー領域配置、Fcitx 定義・アイコン・Qt Quick 候補パネル・サービス有効化までを一括で行います（`lrelease` が `/usr/lib/qt6/bin/lrelease` 等にある場合も自動検出します）。

導入完了時に対話確認で「y」を選ぶと **Fcitx 5 の再起動と設定画面の起動**まで進めます（既定 IME の自動切り替えや既存の Mozc データの変更は行いません）。

- **事前に不足パッケージだけ確認する場合**: `make doctor`（外国語補完も含める場合は `python3 scripts/doctor.py --latin`）を実行します。
- **外国語補完（Natsc Latin）や Classic UI テーマも同時に入れる場合**: `./install.sh --with-latin --with-themes` を実行します。
- **処理内容だけ先に確認する場合**: `./install.sh --dry-run` を実行します。
- **サービスを使わずにローカル推論だけ試す場合**: `make build runtime model` の後、`python3 scripts/run_local.py` で起動できます（推論未起動でも Mozc のライブ変換は動作します）。
- **削除する場合**: `make uninstall`（または `./install.sh uninstall`）で配置ファイルとサービスを削除できます（設定・辞書・学習データは保護されます）。

## ドキュメント

### 利用ガイド

- [ビルドとインストール](docs/setup.md): 依存関係、ローカル推論、常用環境の配置、Fcitx 5 への追加、更新と削除。
- [日本語入力と日英混在](docs/japanese-input.md): ライブ変換、ローカル AI 補正、日英自動混在入力、`F10` / `F6` 修正学習。
- [設定とユーザー辞書](docs/settings-and-dictionary.md): Natsc 設定 GUI、表示言語、ユーザー辞書 GUI / CLI、データ保存先一覧。
- [Qt Quick 候補パネル](docs/candidate-ui.md): パネルのビルド・導入・表示設定、Wayland / X11 対応、Classic UI への切り替え。
- [外国語の補完（Natsc Latin）](docs/latin.md): 英語・フランス語・ドイツ語・ハンガリー語の導入・操作・学習リセット。

### 設計・検証・開発

- [検証と既知の制約](docs/testing.md): テスト手順、AI 結合試験の挙動、検証済み環境と制約。
- [UI デザイン仕様](docs/design.md): 設定・辞書 GUI、Classic UI テーマ、Qt Quick 候補パネルの設計仕様。
- [設計判断記録（ADR）](docs/adr/README.md): 主要な設計判断の経緯一覧。
- [検証・比較レポート](docs/reports/README.md): モデル比較・性能改善・学習検証などの記録。
- [公開・リリース手順](docs/releasing.md) / [変更履歴](CHANGELOG.md)。

## 対応環境と既知の制約

- **検証環境**: CachyOS、Fcitx 5.1.23、GCC 16 を中心に自動テストおよび結合試験を実施しています。すべてのブラウザー・エディター・端末での長時間常用や、異なる倍率のマルチモニター構成は未網羅です。
- **Qt Quick 候補パネル**: KDE Plasma 6（Wayland / X11）が対象です。native Wayland v2 など未対応の経路やパネル停止時は Classic UI へ自動的にフォールバックします。
- **AI 補正の制約**: 生成モデル（jinen v2 small Q5_K_M）と逆変換による読み保持検証の仕組み上、期待する候補を選ばない場合や正しい候補を拒否する場合があります。
- **機密入力欄**: アプリ側がパスワード・機密属性を通知しない場合、属性の検出は保証できません。

詳細は[検証と既知の制約](docs/testing.md)を参照してください。

## ライセンス

Natsc で新規作成したコードは [MIT License](LICENSE) のもとで公開されています。上流から取得・派生したコード、公開モデル、コーパス、辞書、評価データの出典とライセンス条件は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を参照してください。
