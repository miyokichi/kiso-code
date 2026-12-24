# ビルドと検証

[概要](../README.md) · [モデル設定と実機試験](MODELS.md) · [公開資料](SOURCES.md) · [制限](COMPATIBILITY.md)

## uv で検証する

ソースのルートで次を実行します。外部のモデル用 API キーは不要です。

```sh
uv lock --check
uv sync --locked
uv run --locked kiso --version
uv run --locked python -S -m unittest discover -v
uv run --locked python -S scripts/build.py
uv run --locked python -S scripts/check_release.py dist --uv
```

`--uv` は、ソース ZIP の展開先で `uv lock --check`、`uv sync --locked`、`uv run --locked kiso` をオフライン実行します。テスト用 `.env` を一時的に作り、ダミーのキーを表示せずに参照できること、再生成時の配布物に変化がないことを確認します。事前に同じ環境と uv キャッシュで `uv sync --locked` を実行してください。Python の標準配布形式が必要な場合は `uv build --no-sources` でソースアーカイブと wheel を生成できます。

## 標準ライブラリで再現する

Python 3.11 以降の通常の CPython を想定しています。ソース ZIP の `kiso-code/` で実行します。`-S` は環境にインストールされたサードパーティーの Python パッケージの自動読み込みを止めます。

```sh
python3 -S -m unittest discover -v
python3 -S scripts/compat.py --check
python3 -S scripts/build.py
python3 -I -S dist/kiso.pyz --bare --demo --no-session-persistence -p 'ファイル一覧'
python3 -S scripts/check_release.py dist --tests
```

モデルの契約や API キーは不要です。テストは一時プロジェクトで、ローカルの HTTP サーバー、ソケット、子プロセス、Git、疑似端末等を使います。外部の LLM に依頼しません。ループバック接続やプロセス起動が禁止された環境では一部の検証は実施できません。利用できない任意の機能にはスキップが発生します。`unittest` の件数、スキップ、終了コードを確認してください。

### wheel も作る場合

```sh
python3 scripts/build.py --wheel --out dist
python3 scripts/check_release.py dist --tests
cd dist
sha256sum -c SHA256SUMS.txt
```

`--wheel` はビルド環境の pip と setuptools、環境によって wheel を使います。ビルド用依存関係のインストールや通信は行いません。成果物は次の通りです。

| ファイル | 用途 |
| --- | --- |
| `kiso.pyz` | Python で直接実行できる単一ファイル。本体の Python コードと起動処理を格納 |
| `kiso-code-source.zip` | 本体、テスト、例、検証用スクリプト、ドキュメント。展開先に `kiso-code/` を作成 |
| `kiso_code-0.1.1-py3-none-any.whl` | ライブラリと `kiso` コマンドをインストールする場合 |
| `SHA256SUMS.txt` | 上記の各ファイルの SHA-256。信頼できる経路で取得した値と比較します |

[scripts/check_release.py](../scripts/check_release.py) は**信頼した配布物のみ**で実行してください。ファイルのハッシュ、ZIP の整合性とパス、JSON、文書リンク、オフラインの Python 例を確認した後、一時領域で次の処理を行います。

1. 単体版を `python -I -S` で起動し、デモ、編集、バックエンド変更と再開、復元のプレビューと実行、構造化出力、バックグラウンド処理を検査します。
2. wheel がある場合は依存パッケージが宣言されていないことを確認し、`pip --no-index --no-deps --target` で一時領域にだけ導入してコマンドを実行します。
3. 同梱ソースだけから全配布物を再ビルドし、ハッシュがすべて一致するか確認します。圧縮ライブラリ、Python、ビルドツールの版が変わると差が出る場合があります。
4. `--tests` があれば ZIP 内のソースからユニット・統合試験も実行します。

## 検証記録

### 0.1.1

Linux x86-64、uv 0.13.9 で検証しました。CPython 3.11.18、3.12.14、3.13.5、3.14.10 の各仮想環境で `uv run --locked` による起動と全 351 件のテストに成功しました。スキップはありません。

- `.env` の検出、別ファイルの指定、読み込み停止、SDK と環境変数との優先順位、独自モデル接続、API キーのマスキング、子プロセスや別プロジェクトとの分離を検証しました。
- ループバックのテストサーバーで認証ヘッダーを検査し、独自 URL に既定のキーを送らないことと、指定したキーで送信した際に HTTP 401 の本文からダミーのキーが伏せられることを確認しました。商用の API にはアクセスしていません。
- `uv run kiso` と `uv run kiso --bg` で模擬 API に接続し、テスト用のキーがリクエスト本文、セッションのデータベース、バックグラウンド処理の記録、デバッグログに残らないことを確認しました。
- `uv tool install .` と `uv build --no-sources` を確認しました。実際の `.env` は配布対象から外し、ソースには `.env.example` と `uv.lock` を含めています。

### 0.1.0

Linux x86-64 で確認しました。以下は 0.1.0 の検証範囲です。使用したパッケージとモデルは検証専用で、配布物に含めていません。

| 対象 | 検証内容 |
| --- | --- |
| CPython 3.11.18、3.12.14、3.13.5、3.14.10 | 各版で `-S -m unittest discover` を実施。334 件成功、スキップなし |
| 本体の行カバレッジ | Python 3.12 で `coverage run --source=kiso -m unittest discover` を実施し、85% を通過。別プロセスでの実行と JavaScript の網羅性は含みません |
| CLI と SDK | 疑似端末、JSON Lines、質問・承認、ツール実行、履歴、キャンセル、予算、ストリーム、モードと接続先の変更 |
| 全画面 | 日本語と折り返し、下書き、復元と差分、モデル選択、キー設定の更新、承認欄の分離。クリップボードと外部エディタはテスト専用の別プロセスで入出力と制限を確認しました。OS 固有の実機操作は未確認です |
| ファイルと権限 | 範囲外パス、リンク、秘密ファイル、競合、CRLF、UTF-16、ノートブック、正規表現の実行時間、復元、子への制限継承 |
| モデル連携 | ローカル HTTP・SSE・NDJSON、分割されたツール引数、途中切断、リトライ、署名付き履歴の扱い、モデル一覧、入力変換、Bedrock イベントストリームの検査。ローカル限定時の外部宛て拒否、HTTP プロキシが有効な場合のループバックへの直接接続も確認 |
| モデル認証 | 模擬サーバーでキー取得、期限、401/403 再取得、並行更新、送信先の固定、AWS 一時認証情報を検査。SigV4 は `botocore 1.45.7` とオフラインで 32 ケース照合 |
| ローカル実モデル | Qwen3-0.6B、Qwen2.5-Coder-1.5B-Instruct。ファイル読み書き、再開、Chat Completions 互換から Messages 互換、Responses 互換、Ollama ネイティブへの切り替え、日本語の依頼で `Read`、`Edit`、テスト用の `Bash` を実行。推論には llama-cpp-python、llama.cpp、Ollama を使用 |
| 拡張と実行環境 | MCP クライアントとサーバー、模擬 OAuth 認可サーバーでの動的登録・認可・更新・失効、LSP、フック、ローカルカタログ、取り込み、Git、tmux、Node.js、ローカル別プロセスでのリレー |
| ローカル状態 | 接続先プロファイルの登録と削除、複数プロジェクトの分離、履歴の削除計画、ロック・同時変更・書き込みエラー時の復旧 |
| レビュー | 会話別の差分、外部で変更されたファイル、閲覧制限を検査。PR 連携は 4 サービスの模擬応答で、リクエストの内容、対象の固定、書き込みの承認、エラー時に再投稿しないことを確認。実際のサービスへの投稿や CI 再実行は行っていません |
| Git とバックグラウンド | ファイルと同名ディレクトリの置き換え、改名、初回コミット前、作業ツリーの再開、ワーカーへの作業場所・制約の引き継ぎ、モデル変更後の再実行の拒否 |
| ブラウザ | Chromium の 1320×820 と 390×844。入力、画像の選択と貼り付け・ドロップの模擬イベント、承認、拒否、複数の質問、復元、権限モード、プロファイル、同一サーバー内のモデル検索と選択、横幅の検査 |
| 公式 Python クライアント | `claude-agent-sdk==0.2.204` から Kiso に接続。ツール呼び出し、複数ターン、制御要求、ホストのフックと MCP、2 種類のローカル実モデル間での切り替えと編集承認。[警告と範囲](SDK.md)を参照 |
| 公式 TypeScript クライアント | Node.js 24.22.3、`@anthropic-ai/claude-agent-sdk@0.3.357` で固定応答を使い、ツール呼び出し、モデル切り替え、ファイル閲覧、復元プレビュー、拡張更新、サーバーの入れ替え、標準入力からの設定、JSON の修正を試験。[試験方法](SDK.md) |
| 配布環境 | Python 3.12.14、pip 26.2.2、setuptools 84.2.1、wheel 0.48.0 |

**未検証・環境依存の部分**もあります。商用ベンダーの課金 API や実アカウントでの認証更新、実際の SSH 越しの運用、公式クラウド・アプリ、Windows・macOS 上の全動作は確認していません。商用 API 形式の検査にはローカルサーバーまたは記録した仕様に基づく合成データを使っています。WebFetch は公開資料で動作を確認しました。公開 HTML 検索は接続先の自動アクセス制限を受けたため、実検索の成功を保証しません。検索の解析とエラー処理はテストで検証しています。

## 追加の検証を行う場合

必要な項目だけ検証用の別環境に用意します。通常の起動時に導入する必要はありません。

- ローカルモデルは [MODELS.md の手順](MODELS.md)でサーバーを起動し、`scripts/check_local_model.py` と `scripts/check_model_switch.py` を実行します。ループバックに限定し、成功の判定にツールの実行記録と実ファイルを使います。
- [AWS 署名の照合](../scripts/check_aws.py) はテスト専用に botocore を用意し、`python3 scripts/check_aws.py` で実行します。固定時刻と架空のキーを使い、AWS には接続しません。
- [公式クライアントからの試験](../scripts/check_agent_sdk.py)には上表の Python SDK、[ブラウザの試験](../scripts/check_panel.py)には Playwright と Chromium が必要です。`--screens` は任意です。
- 本体の静的検査には Ruff を使いました。追加のカバレッジ測定には coverage.py を使用できます。`compat.py` はオフラインの公開名一覧を検査します。新しい資料との比較は [SOURCES.md](SOURCES.md) を参照してください。

```sh
python3 scripts/check_agent_sdk.py dist/kiso.pyz
python3 scripts/check_panel.py --screens /tmp/kiso-panel
ruff check kiso tests scripts examples
ruff format --check kiso tests scripts examples
python3 -m coverage run --source=kiso -m unittest discover -q
python3 -m coverage report
```

新しいモデルへの移行時は、対象のツールを一つずつ公開し、履歴の引き継ぎ、許可と拒否、意図した差分、既存テスト、追加コストを確認してください。単体のツール試験が通っても長時間の自律作業の品質までは評価できません。
