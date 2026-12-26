# ビルドと検証

[概要](../README.md) · [モデル設定と実機試験](MODELS.md) · [公開資料](SOURCES.md) · [制限](COMPATIBILITY.md)

## GitHub Actions

[CI の定義](../.github/workflows/ci.yml) は main への push、プルリクエスト、手動実行が対象です。Ubuntu 上で Python 3.11、3.12、3.13、3.14 を個別に実行し、コマンド早見表と登録名、固定応答による `bench` の採点も確認します。別のジョブで Chromium の PC とモバイルの操作、PySide6 のデスクトップ操作を検査します。アクションはコミットに固定し、リポジトリの権限は読み取りのみに設定しています。

合格後、Python 3.12 でソース・wheel・zipapp を作り、隔離環境でのオフライン起動と再ビルドを確認します。main への push の場合、成功した実行結果の Artifacts に 14 日間保存します。パッケージレジストリへの公開処理は含みません。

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
| `kiso.pyz` | Python で直接実行できる単一ファイル。本体の Python コード、起動処理とブラウザ用ファイルを格納 |
| `kiso-code-source.zip` | 本体、テスト、例、検証用スクリプト、ドキュメント。展開先に `kiso-code/` を作成 |
| `kiso_code-0.6.0-py3-none-any.whl` | ライブラリ、`kiso` と `kiso-desktop` をインストールする場合 |
| `SHA256SUMS.txt` | 上記の各ファイルの SHA-256。信頼できる経路で取得した値と比較します |

[scripts/check_release.py](../scripts/check_release.py) は**信頼した配布物のみ**で実行してください。ファイルのハッシュ、ZIP の整合性とパス、JSON、文書リンク、オフラインの Python 例を確認した後、一時領域で次の処理を行います。

1. 単体版を `python -I -S` で起動し、デモ、編集、バックエンド変更と再開、復元のプレビューと実行、構造化出力、バックグラウンド処理を検査します。POSIX 環境では固定応答を使い、バックグラウンド実行の `/verify --fix` でテスト失敗、テキストの修正、合格の順になることも確認します。
2. wheel がある場合は追加の実行時依存が任意の `desktop` 構成の PySide6 だけであることを確認し、`pip --no-index --no-deps --target` で一時領域にだけ導入してコマンドを実行します。
3. 同梱ソースだけから全配布物を再ビルドし、ハッシュがすべて一致するか確認します。圧縮ライブラリ、Python、ビルドツールの版が変わると差が出る場合があります。
4. `--tests` があれば ZIP 内のソースからユニット・統合試験も実行します。

## デスクトップの操作テスト

[デスクトップ版](DESKTOP.md) のテストには PySide6 とディスプレイを使います。実際のキーや課金モデルは不要です。テストで使う設定、履歴、`.env` は一時フォルダに作ります。クリップボードがテスト用の文章に変わるため、開発環境では仮想ディスプレイを推奨します。

```sh
uv run --locked --extra desktop python -B scripts/check_desktop.py
```

Linux の仮想ディスプレイで画面や PDF を保存する例です。`xvfb-run`、`xauth`、日本語フォント、Qt 用のシステムライブラリ、PDF の確認には `poppler-utils` が必要です。

```sh
QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-background-networking" \
  xvfb-run -a -s "-screen 0 1600x1000x24" uv run --locked --extra desktop \
  python -B scripts/check_desktop.py --screens /tmp/kiso-desktop
pdftotext /tmp/kiso-desktop/sheet.pdf - | grep Item082
```

[操作テスト](../scripts/check_desktop.py) は Qt のイベントループで実ウィンドウを開き、キーボード、コピー、保存、会話、接続設定を操作します。ファイル選択と印刷先はテスト用に差し替えます。印刷は Qt の PDF 出力で検証し、実機のプリンターには送りません。[標準ライブラリだけで動く試験](../tests/test_desktop.py) は、ブラウザ起動との切り替え、履歴、直接保存の条件、別タブとの分離、サーバー終了処理を検証します。

## 検証記録

### 0.6.0

- Linux 上で Python 3.11〜3.14 の標準構成で各 477 件のテスト、登録名チェック、固定応答ベンチマークを検証しました。
- デスクトップ版の検証環境は Linux、Xvfb、Python 3.12 と PySide6 6.12.1、Python 3.11 と PySide6 6.8.3 です。ブラウザ版は Chromium で PC とスマートフォン幅を確認しました。
- 実アカウント、実課金、Windows・macOS の実機、物理プリンターは検証していません。


### 0.5.0

| 対象 | 確認した内容 |
| --- | --- |
| Python | Linux の 3.11.18、3.12.14、3.13.18、3.14.10。各 469 テストを実行。登録名の照合と固定応答のベンチマークも実施 |
| [設定の保存と権限](../tests/test_panel_settings.py) | 接続先の作成、キーの交換・共有、履歴共有の禁止、競合の検出、保存失敗からの復旧、スキルとツールの制限、MCP の認証、プラグインの登録・更新・解除 |
| [設定画面](../scripts/check_settings.py) | Chromium 156 の 1320×820、390×844 で、設定の変更、モデル切り替え、OAuth の別タブからの復帰・ログアウト、下書きの保持を検査。320、390、720、800、1024 px 幅でも各一覧と追加画面のはみ出しを確認 |
| 通信の範囲 | モデル一覧、MCP、OAuth にはテスト用のローカルサーバーを使用。外部の有料 API、各社の実アカウント認証、実機のスマートフォンは未検証 |

ブラウザ試験は開発用の Playwright と Chromium を用意して `python3 -B scripts/check_panel.py --bundled` で実行できます。アプリ本体の実行にはどちらの追加インストールも必要ありません。

### 0.4.0

| 対象 | 確認した内容 |
| --- | --- |
| Python | Linux の 3.11.18、3.12.14、3.13.18、3.14.10。各 442 テストが `python -BS -W default -m unittest discover -q` で合格。登録名の照合と固定応答のベンチマークも実施 |
| ブラウザ | Chromium 156 の 1320×820、390×844。日本語入力、モデルの切り替え、資料と Markdown の表示・編集、表や本文のコピー、Word・Excel の保存、終了を検査。添付の内容はテスト用のモデルで確認 |
| 資料 | Python 標準ライブラリのみで入出力と集計をテスト。開発時に python-docx 1.2.0、openpyxl 3.1.5、python-pptx 1.0.2 で作った資料を読み、出力の Word と Excel を別のライブラリで開いて確認 |
| 未検証 | 実際の有料 API による業務スキルの出力品質、各 OS のダブルクリック動作、実機のスマートフォン、Microsoft Office 本体での見た目 |

[ブラウザテスト](../scripts/check_panel.py) は [文書とスキルのテスト](../scripts/check_workspace.py) も実行します。回答のストリーミングを表の直後で止め、生成完了前に表として見えることを確認します。集計だけを渡したときに元の明細が含まれず、1 シートを選んだときにほかのシートが含まれないことも検査します。配布物の検証では、ソース ZIP、単体版、wheel それぞれからオフラインでブラウザの HTML と同梱ファイルを読み込みます。

### 0.3.0

Linux x86-64 と uv 0.13.9 で、[コード検索、抜粋、履歴、ファイル復元](NAVIGATION.md) を含む動作を確認しました。外部のモデル API は呼び出していません。

| 検証項目 | 結果 |
| --- | --- |
| CPython 3.11.18、3.12.14、3.13.18、3.14.10 | 各 422 件すべて成功。スキップ 0 件。各環境で `uv sync --locked`、コマンド一覧の照合、`bench fixture` も成功 |
| 自分自身を `/verify` で検査 | 422 件成功、終了コード 0。検証を指示したセッションのモデル呼び出しとトークン消費はいずれも 0 |
| 模擬 API | OpenAI Chat Completions・Responses、Anthropic Messages、Gemini、Ollama の各形式で HTTP リクエストを確認。指定行だけが届くこと、自動添付オフでは本文が届かないこと、全角空白で行指定が分かれると送信前に止まることを検査 |
| 端末と SDK | 定義と抜粋の選択、過去の会話の検索、復元前の確認と拒否、別の編集が入った場合の停止を検査。同期・非同期の API を確認 |
| ブラウザ | Playwright 1.62.0 と Chromium 156 で 1320×820、390×844 の操作を確認。320×568、390×352、768×1024、872×385 でもタッチ操作とレイアウトを確認。スマートフォン実機と OS ごとの IME は未検証 |
| 追加の試験 | 日本語や記号を含む 1 万件の参照を文字列に変換して再解析。720 回の書き込みに対し、単独 80 回と複数履歴 20 回の復元で内容と実行権限を照合 |
| インストール | `uv build --no-sources` と `uv tool install` で wheel を別環境に導入し、オフラインで `kiso map` を実行 |

### 0.2.0

Linux x86-64、uv 0.13.9 で検証しました。実行時に追加の Python パッケージは必要ありません。

| 検証項目 | 結果 |
| --- | --- |
| CPython 3.11.18、3.12.14、3.13.18、3.14.10 | 各 391 件すべて成功。スキップ 0 件。各環境で `uv sync --locked`、ドキュメント照合、`bench fixture` も成功 |
| 自分自身を `/verify` で検査 | モデル呼び出し 0 回、391 件成功、終了コード 0。非同期 SDK でも成功と失敗の両方を照合 |
| 端末 | 疑似端末で起動、パレット、モデル選択、拒否・承認、通常端末への切り替えを確認。日本語の幅や下書き、差分・検証のキー操作もテスト |
| ブラウザ | Playwright 1.62.0、Chromium 156 と Chrome Headless Shell 151 で PC・モバイル表示を確認。1320×820、390×844 で承認、停止、再利用、変更と復元、検証結果、モデル変更、履歴送信の拒否を操作 |
| タッチと画面幅 | 320×568、390×352、768×1024、872×385 のエミュレーションで改行、サイドバー、入力欄と送信ボタンの表示を確認。実機や各 OS の IME は未検証 |
| 認証・配布 | 架空のキーで Bedrock 署名 32 ケースを botocore 1.45.7 と照合。`uv tool install .`、`uv build --no-sources`、wheel、zipapp、オフライン再ビルドが成功 |

`scripts/check_panel.py` は Python の Playwright と Chromium を使う開発用の確認です。`--bundled` は Playwright が管理するブラウザを選びます。`--screens 出力先` で合成プロジェクトの画面を保存できます。利用者の Kiso にこれらを追加する必要はありません。

```sh
uv run --locked kiso bench fixture --bench-runs 2
uv run --locked kiso bench fixture --bench-guided
```

実モデルを試すときは [再現用のローカルサーバー](MODELS.md#会話中に-api-と実モデルを両方変える) を手元で用意してください。`python3 -BS scripts/check_model_switch.py dist/kiso.pyz --verify-fix` は一時プロジェクトで加算テストを失敗させ、実装用のモデルへ振り分けます。検査スクリプトは期待する修正前後のファイルと一致した場合だけテストします。権限、実際の変更、試行ごとの終了コード、再実行結果を別々に検査します。

#### ローカルの実モデルによる確認

llama.cpp b13646 の CPU サーバーで、OpenAI Chat Completions 互換の Qwen3 にファイルを読ませ、同じ会話を Anthropic Messages 互換の Qwen2.5-Coder に切り替えました。後者は直前の読み取り結果を使って 1 行だけを変更し、2 つの加算例がどちらも成功しました。各社の有料 API は使用していません。

別の試験で `/verify --fix` を日本語で実行し、読み取り用の接続先から実装用の Qwen2.5-Coder に自動で振り分けました。初期の試作ではモデルがテスト用コピーの絶対パスを参照し、権限で拒否されました。次の試作では正しい修正後もツールの呼び出しを続けました。検証用スクリプトが元のプロジェクトに対応する相対パスを返すようにし、小型モデルの編集直後にハーネスが再検証する処理を追加しました。修正後の実測は、初回テストの終了コード 1、`Read` 1 回、`Edit` 1 回、再テストの終了コード 0 でした。

`bench` の開発中に、同じ 3 課題を設定ごとに 1 回ずつ試した記録です。`schema` はサーバー側の JSON Schema 制約を使います。`--bench-guided` は読み取りや編集の成功を明示的に要求します。

| モデル | ツール形式 | 必須ツールの指定 | 成功 | 観測した結果 |
| --- | --- | --- | --- | --- |
| Qwen2.5-Coder 1.5B Instruct Q4_K_M | `schema` | なし | 3/3 | ID、加算、設定変更が一致 |
| 同上 | `qwen` | なし | 0/3 | ファイルの読み取りなし |
| 同上 | `native` | なし | 0/3 | ファイルの読み取りなし |
| Qwen3 0.6B Q8_0 | `schema` | なし | 1/3 | 設定変更のみ成功 |
| 同上 | `schema` | あり | 2/3 | 加算と設定変更は成功、ID の回答は不一致 |

1.5B の設定例です。0.6B を試す場合はポートを `18644`、モデル名を `qwen3` に変更します。3 課題のみの結果で、サーバーの設定、量子化、プロンプト、負荷などで結果が変わります。用途ごとの比較には `--bench-runs` で回数を増やし、実プロジェクトのテストも併用してください。

```sh
uv run kiso --bare --no-env-file --local-models-only bench \
  --backend openai --base-url http://127.0.0.1:18645/v1 --api-key-env "" \
  --model coder --tool-format schema --temperature 0 --prices 0,0 \
  --context-window 12288 --max-tokens 360 --retries 0 --timeout 420
```

このコマンドで 1.5B の `schema` 形式を再試験した結果は 3/3、所要時間の中央値は約 74 秒、合計 6,832 トークンでした。`--prices 0,0` はローカル実行時の API 料金を 0 と置く設定です。機材や電力の費用は含みません。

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
