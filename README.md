# Kiso Code

**Python 3.11 以降の標準ライブラリで動く、モデルを交換できるコーディングエージェント。**
ターミナル、パイプ、Python、ローカルのブラウザ画面から同じエージェントを操作できます。Claude Code の公開ドキュメントを調べ、コードの読み書き、確認、ツール実行、履歴管理、拡張の仕組みを独自に実装しました。

Anthropic の公式製品ではありません。Claude Code 本体、公式 SDK、アカウントへのログインは不要です。非公開の内部実装やクラウドサービスを含む完全な互換性はありません。[公開仕様との対応表](docs/COMPATIBILITY.md)で、実装範囲と相違点を確認できます。

[画面と操作のガイド](docs/WORKFLOWS.md) · [コマンドを検索](docs/COMMANDS.md) · [モデル設定](docs/MODELS.md) · [変更履歴](CHANGELOG.md)

**0.3.0 の新機能**　[ファイルや関数を検索して必要な行だけを添付](docs/NAVIGATION.md)できます。ブラウザは「コード」、全画面端末は F5 から開きます。`/search 検索語` で以前の会話を探し、`/undo-file パス` で特定のファイルだけを戻せます。

テスト失敗時の修正と再検証には [`/verify --fix`](docs/WORKFLOWS.md#テストを起点に修正する)、調査・実装・レビューごとのモデル選択には [`--auto-route`](docs/WORKFLOWS.md#依頼ごとにモデルを選ぶ)、同じ課題での性能比較には [`kiso bench`](docs/WORKFLOWS.md#同じ課題で比較する) を使えます。

![会話、変更、検証をまとめた Kiso Code の操作画面](docs/assets/panel.png)

## uv で使う

[uv](https://docs.astral.sh/uv/getting-started/installation/) を用意し、リポジトリのルートで実行します。ソース ZIP を展開した場合は `cd kiso-code` から始めます。

```sh
git clone https://github.com/miyokichi/kiso-code.git
cd kiso-code
uv sync --locked
uv run kiso --version
uv run kiso map LocalAdapter.complete
uv run kiso --bare --demo --no-session-persistence -p 'ファイルを一覧にして'
```

初回は uv が `.venv` を作成し、必要に応じて Python とビルド用の setuptools を取得します。仮想環境の手動有効化は不要です。上のデモは API キーなしで動きます。

### API キーを .env に書く

[.env.example](.env.example) を同じ場所に `.env` という名前でコピーします。すでに `.env` がある場合はそのファイルを編集してください。macOS・Linux で新しく作る場合は次のコマンドが使えます。

```sh
test -e .env || (umask 077 && cp .env.example .env)
```

エディタで `.env` を開き、使用する行の `=` の右側にだけ API キーを入れます。OpenAI の Chat Completions と Responses は同じキーを使用します。ローカルの Ollama には通常不要です。

```dotenv
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
```

キーを書いたら、`uv run kiso setup` で使いたい接続先を選んでください。候補の一覧表示には通信せず、キーの値も表示しません。番号を選ぶとユーザー設定に保存します。Enter だけなら変更しません。

| 使いたい画面 | 起動コマンド | 最初の操作 |
| --- | --- | --- |
| ブラウザ | `uv run kiso --desktop` | 表示されたローカル URL を開き、上の「コマンド」を選ぶ |
| 全画面の端末 | `uv run kiso --tui fullscreen` | F2 でスキルを検索、F3 で差分、F4 で検証 |
| 通常の端末 | `uv run kiso` | `/help` でコマンドを検索、`/model` でモデルを変更 |

画面だけ試すときは `uv run kiso --demo --desktop` が使えます。デモの回答は固定です。

毎回接続先を指定することもできます。OpenAI の例では、1 行目はキーを表示せず、通信せずに読み込み元を確認します。`"configured": true` と `"source": ".env"` が表示されたら、2 行目で対話を始められます。実際のモデルへの依頼には料金が発生する場合があります。

```sh
uv run kiso auth status --backend openai
uv run kiso --backend openai
```

`--backend anthropic`、`--backend gemini` でも同じ手順です。対話中は `/model responses:gpt-5` のように切り替えられます。

**キーは手元の `.env` にだけ保存し、Git に追加しないでください。** Kiso が直接読み取るので `source .env` や uv 側の `--env-file` は不要です。すでに設定された環境変数が優先されます。別のプロジェクトを開くときは、たとえば `uv run kiso --cwd ../my-app --env-file .env --backend openai` で起動元のファイルを指定できます。[ファイルの選択と優先順位](docs/MODELS.md#env-からの認証)

以降の `kiso` は `uv run kiso` に置き換えてください。ほかのディレクトリから直接使いたい場合は `uv tool install .` でインストールできます。

## 単体ファイル・wheel で使う

`kiso.pyz` を保存したディレクトリで実行します。次のデモは、外部モデルを起動せずにファイル名を列挙します。

```sh
python3 kiso.pyz --version
python3 kiso.pyz help /model
python3 kiso.pyz --bare --demo -p --no-session-persistence 'ファイルを一覧にして'
```

`python3 kiso.pyz help モデル` で使い方を日本語で検索できます。`help Edit` はツールの必須引数、`help --plan-model` は起動オプションを表示します。ヘルプの検索には設定もモデルも不要です。[コマンド早見表](docs/COMMANDS.md)も同梱しています。

ソースから `python3 -m kiso` でも実行できます。ビルド済み wheel をインストールする場合は次の手順です。

```sh
python3 -m pip install --no-index --no-deps ./kiso_code-0.3.0-py3-none-any.whl
kiso doctor
```

このほか、ソースのルートで `python3 -m pip install .` を実行できます。ソースからのビルドには setuptools が必要です。単体版とビルド済み wheel の実行時に追加の Python パッケージはありません。

### モデルなしでファイル編集と取り消しを試す

ソースのルートで次を実行してください。例は POSIX シェル用です。新しい一時ディレクトリに `hello.py` を作成し、内容を日本語に編集します。

```sh
repo=$(mktemp -d)
state=$(mktemp -d)
python3 -m kiso --cwd "$repo" --home "$state" --bare \
  --script examples/edit.jsonl --name trial --permission-mode dontAsk \
  --allowed-tools 'Edit(/hello.py)' --verbose -p '編集テスト'
cat "$repo/hello.py"
python3 -m kiso --cwd "$repo" --home "$state" diff --resume trial
python3 -m kiso --cwd "$repo" --home "$state" rewind trial
python3 -m kiso --cwd "$repo" --home "$state" rewind trial 1 both
python3 -m kiso --cwd "$repo" --home "$state" rewind trial 1 both apply
```

`rewind` は変更対象をまず表示し、末尾に `apply` を付けた場合だけ復元します。上の `1` は新規データベースの最初のチェックポイントです。既存の環境では一覧に出た番号を使ってください。`--demo` と `--script` は固定応答です。エージェントの動作を再現するためのもので、自然言語の推論は行いません。

## モデルをつなぐ

ローカルに Ollama があり、ツールを使えるモデルがロードされている場合は次のように起動します。

```sh
kiso --local-models-only --backend ollama --model qwen3:8b
```

`--local-models-only` は組み込みモデルの API を `127.0.0.1` と `[::1]` に限定します。外部 API に切り替えたいときはこのオプションを外して起動します。[通信制限の範囲](docs/MODELS.md#モデルの接続先をこのマシンに限定する)も確認してください。

`kiso models` はローカル設定、`kiso models list --backend ollama` は実際のサーバー上のモデルを表示します。`kiso --tui fullscreen` または対話中の `/tui fullscreen` で全画面に移れます。通常表示に戻すには `/tui classic` を使います。

OpenAI 互換サーバーにも接続できます。`local-model` の部分をサーバーのモデル ID に変更してください。`--api-key-env ''` は認証ヘッダーを付けない指定です。

```sh
kiso --backend openai --base-url http://127.0.0.1:1234/v1 \
  --api-key-env '' --model local-model --tools 'Read,Glob,Grep' -p '構成を説明して'
```

外部サービスに送る内容を確認し、利用する API のキーを `.env` または環境変数で設定してください。次の例では、各リクエストで実際に課金が発生する場合があります。

```sh
kiso --model anthropic:claude-sonnet-4-6
kiso --model openai:gpt-4.1
kiso --model responses:gpt-5
kiso --model gemini:gemini-2.5-flash
```

### 同じ会話の途中で切り替える

CLI から名前付きの接続先を登録できます。たとえば、手元の Ollama と OpenAI 互換サーバーを使う場合です。`local-model` を実際のモデル ID に置き換えてください。

```sh
kiso models add desk --backend ollama --model qwen3:8b --context-window 16384
kiso models add studio --backend openai --model local-model \
  --base-url http://127.0.0.1:1234/v1 --api-key-env '' --context-window 16384
kiso models show desk
kiso --backend desk
```

対話中に `/model studio` と入力すると、次の依頼に 2 つ目の接続先を使います。`/model desk` で戻せます。次回起動時の既定値を保存する場合はシェルで `kiso models default desk` を実行します。

計画と実装で使い分けるなら、`kiso --backend studio --plan-model desk --permission-mode plan` で始めます。計画を承認するか、手動で `/mode default` に戻すと `studio` を使います。**切り替え後のモデルにも会話履歴とツール結果が渡ります。** [使用モデルを制限する方法と切り替え時の注意](docs/MODELS.md)も確認してください。

現在のサーバーを維持する場合は `/models list` で一覧を取り、`/model --id モデルID` で選べます。[全画面の端末](docs/GUIDE.md#全画面)では Alt+P でモデル選択を開き、Ctrl+L でサーバーの一覧を取得できます。ブラウザでは「接続先のモデルを探す」から[名前で絞り込めます](docs/assets/model-picker.png)。

設定ファイルでまとめて管理する方法もあります。

[プロファイルの例](examples/settings.json)のモデル名やポートを変更します。起動時にファイルを指定するか、使う項目を `~/.kiso/settings.json` にマージします。

```sh
kiso --settings examples/settings.json --backend local --name sample
```

```text
/status
/model studio
/model 別のモデルID
/backend messages
/model ollama:qwen3:8b
/context
/usage
/exit
```

`/model` でモデル名だけを指定すると、現在の接続先が維持されます。プロファイル名か `backend:model` なら別の接続先に切り替えられます。**新しい送信先には会話履歴、ツール結果、添付ファイル、プロジェクト指示も渡ります。** 既定では新しい外部の送信先を確認します。詳細は[履歴の扱い](docs/WORKFLOWS.md#履歴を渡す範囲)を確認してください。分けたい場合は先に `/clear` で新しい会話にしてください。再開時に保存済みの接続先が変わった場合は明示的な再選択を求めます。

```sh
kiso --settings examples/settings.json --resume sample
kiso --continue --fork-session --name experiment --backend local --settings examples/settings.json
```

[接続先、環境変数、フォールバック、料金、ローカルモデルの実測例](docs/MODELS.md)

## 使い方

| やりたいこと | 操作例 |
| --- | --- |
| 対話する | `kiso`、`/help`、`/status`、`/exit` |
| 調査だけ行う | `kiso --permission-mode plan` または `/plan 移行手順を調べて` |
| ファイルを渡す | `@src/main.py`、`@"space name.txt"` |
| シェルを明示的に実行する | `!git status --short`。通常の許可判定を通ります |
| テストを実行する | `/verify` で終了コードを確認、`/verify --fix` で失敗したときに最大 2 回の修正と再実行 |
| 実装の前提を保持する | `/pin Python 3.11 で動作させる`、`/pins`、`/unpin 1` |
| 組み込み 27 種と追加済みスキルを探す | `kiso skills テスト`、`/diagnose`、`/test-gen`、`/refactor`、`/pr-draft` |
| 用途別にモデルを使う | [自動振り分けとベンチマーク](docs/WORKFLOWS.md#依頼ごとにモデルを選ぶ) |
| 変更を確認する | `/diff`、`/diff session`、`/review --session`、`/review --base main`、`/ultrareview` |
| PR のコメントと CI を調べる | `/pr-comments`、`kiso pr-comments`、[CodeHost の設定と承認](docs/GUIDE.md#pr-のコメントと-ci) |
| 戻す | `/rewind`、`/undo`。ファイルの復元は外部変更があれば中止します |
| 文脈を管理する | `/context`、`/compact 残す情報`、`/branch 別案`、`/btw 質問` |
| 作業を分担する | `/agents`、`/subtask 調査内容`、`/send 名前 内容`、`/tasks` |
| スキルと拡張 | `/skills`、`/hooks`、`/mcp`、`/workflow`、`/reload-plugins` |
| 隔離した Git 作業ツリー | `kiso --worktree experiment`、`kiso worktree` |
| バックグラウンド | `kiso --bg '依頼'`、`kiso agents`、`kiso logs ID`、`kiso attach ID` |
| 1 回だけ実行 | `kiso -p '依頼' --output-format json` |
| ブラウザ画面 | `kiso serve --port 8765` の出力にある秘密の URL を同じ端末のブラウザで開きます |
| 自己管理の別マシン | `kiso --environment lab -p '依頼'`。事前に [接続コマンドを設定](docs/GUIDE.md) します |
| 起動診断 | `kiso doctor`、`kiso tools`、`kiso models`、`kiso --help` |

`/btw` や `/compact`、並列作業は追加のモデル呼び出しを行う場合があります。複数の作業を走らせる前に、対象モデル、料金、上限を確認してください。

### ブラウザから操作する

`kiso --desktop --demo --bare --port 0` でローカル限定の画面を起動できます。表示された秘密の URL は手元だけで使い、終了時は起動した端末で Ctrl+C を押してください。モデルの切り替え、差分の確認、承認、質問への回答、取り消しに対応します。画像対応のモデルを使う場合は、スクリーンショットの貼り付けやドロップもできます。画像は会話履歴に含まれます。

Ctrl+K または ⌘K でコマンドやスキルを検索できます。「変更」では会話内と Git の差分を切り替え、「検証」ではテスト実行と失敗時の修正を選べます。詳しくは[画面の使い方](docs/WORKFLOWS.md#ブラウザ)を参照してください。

![会話の中で変更したファイルの差分](docs/assets/changes.png)

### 自動化で使う

```sh
kiso --bare --restricted --backend ollama --model qwen3:8b \
  --settings examples/ci.json --tools 'Read,Glob,Grep' \
  --json-schema examples/review.schema.json --output-format json \
  -p 'src 内の要確認箇所を列挙して'
```

`-p` は承認を対話で求めません。必要な操作だけを `--allowed-tools` で許可します。実行全体の成否と個々のツールの成否は別です。自動処理では `is_error`、`permission_denials`、`structured_output`、実際の成果物を確認してください。JSON Lines を使った双方向の権限確認もできます。

`--require-tools Read,Edit` を指定すると、実際に両方のツールが成功しなければエラー終了します。呼び出しを文章で返しがちな小型モデルでは、推論サーバーが対応していれば `--tool-format schema` も試せます。[2 モデルで作業を引き継ぐ試験](docs/MODELS.md#会話中に-api-と実モデルを両方変える)と、[日本語で修正とテスト実行まで依頼する試験](docs/MODELS.md#モデルにテスト実行まで依頼する)を用意しました。

### Python で組み込む

```python
from kiso import Agent, Config, Options, Policy

cfg = Config.load(".", bare=True)
with Agent(cfg, route=cfg.route(backend="demo"),
           policy=Policy(cfg, tools="Read,Glob,Grep"),
           options=Options(persist=False)) as agent:
    result = agent.query("ファイル一覧")
    print(result.result)
    print(agent.switch_model("ollama:qwen3:8b").name)
    # 次の agent.query(...) は Ollama に送られます。
```

同期・非同期 API、独自プロバイダーの実装、Agent SDK 形式の移行例を [Python と自動化](docs/SDK.md) にまとめました。オフライン実行例は [同期版](examples/offline_sdk.py) と [非同期版](examples/async_sdk.py) です。

## 安全に使うために

- 最初は `--bare --restricted --tools 'Read,Glob,Grep'` と必要なモデル設定だけでお試しください。`--bare` は自動設定・プロジェクト指示・拡張の読み込みを抑えます。`--restricted` はシェル等の実行系ツールや MCP を止めます。どちらもモデル API 自体の通信を禁止する設定ではありません。
- `kiso trust` や `--trust-project` の前に設定ファイル、フック、MCP サーバー、プラグインを確認してください。フックや拡張は起動直後にユーザー権限でコードを実行できます。
- ファイルの許可規則は OS のアクセス制御とは異なります。シェルや外部サーバーに許可を与えた場合、そのプロセスは他のパスにもアクセスできる場合があります。Linux の `--sandbox` は bubblewrap による追加のシェル隔離です。
- 履歴と復元用のファイル内容は既定で `~/.kiso` の SQLite に保存されます。`--no-session-persistence` で会話をメモリ内だけにできます。外部 API の保存方針は各事業者によります。
- 初回利用前に [セキュリティとデータの扱い](SECURITY.md) をお読みください。

## ドキュメント

- [モデルとプロファイル](docs/MODELS.md)
- [コマンド、オプション、ツール、フックの早見表](docs/COMMANDS.md)
- [CLI、設定、スキル、フック、MCP、ワークフロー](docs/GUIDE.md)
- [Python SDK、JSON Lines、ツール拡張](docs/SDK.md)
- [公開仕様との対応表と制限](docs/COMPATIBILITY.md)
- [調査資料と再現方法](docs/SOURCES.md)
- [ビルドとテスト](docs/TESTING.md)
- [変更履歴](CHANGELOG.md)

