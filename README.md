# Kiso Code

**デスクトップとブラウザで使えるローカルアシスタントです。** 文書の下書き、表の集計、コードの読み書きなどを、OpenAI、Anthropic、Gemini、Ollama、互換 API などに依頼できます。Python 3.11 以降に対応しています。

[デスクトップ版の操作ガイド](docs/DESKTOP.md) · [接続先・拡張機能の設定](docs/SETTINGS.md) · [業務スキルと資料](docs/WORKSPACE.md) · [使い方](docs/WORKFLOWS.md) · [モデル設定](docs/MODELS.md) · [変更履歴](CHANGELOG.md)

[![Kiso Code のデスクトップ版。左側に会話履歴と接続先、中央に会話タブ、上部にファイルや編集のメニュー](docs/assets/desktop.png)](docs/DESKTOP.md)

## デスクトップ版を起動する

[uv](https://docs.astral.sh/uv/getting-started/installation/) を用意し、ソースのフォルダで実行します。

```sh
uv run --locked --extra desktop kiso-desktop
```

初回に PySide6 と Qt WebEngine が入ります。Windows では `uv sync --locked --extra desktop` を一度実行すると、Python に関連付けられた [Kiso.pyw](Kiso.pyw) のダブルクリックでも起動できます。モデルを使わずに試すには起動コマンドの末尾に `--demo` を付けます。

- **ファイル → 資料を開く** で文書を確認します。Markdown やテキストは編集し、**保存** できます。モデルに渡す場合は **下書きに添付** して送信します。
- **会話 → 履歴を検索** で過去の会話を再開します。複数の会話はタブで切り替えられます。
- **設定** から接続先、スキル、ツール、MCP、プラグインを管理できます。**接続先 → 追加** でサービスを選び、**接続確認・モデルを取得** でモデルを選んで **保存して使う** を押します。新しく入力した API キーは `.env` に保存します。

メニュー、ツールバー、会話履歴、タブ、ファイル選択や印刷には Qt を使います。会話、資料、設定の画面は Qt WebEngine に組み込み、ブラウザ版と共通化しています。

## 画面でできること

| 目的 | 画面での操作 |
| --- | --- |
| モデルを切り替える | **設定 → 接続先** で今の会話に使う接続先と次回起動時の既定を選択 |
| 指示を再利用する | **設定 → スキル** で作成・編集・複製・有効化。Markdown での読み込み・書き出しにも対応 |
| 操作を制限する | **設定 → ツール** で標準・毎回確認・無効を指定。検索・一括変更も可能 |
| 外部サービスを使う | **設定 → MCP** でサーバーの登録、接続、OAuth ログイン。**プラグイン** で内容確認、導入、更新、解除 |
| 会議メモをまとめる | **議事録** を選び、メモを貼り付けるか、文字起こしを添付。決定事項と担当・期限を表で整理 |
| 文章を作る | **業務スキル** から返信、校正、翻訳、提案書、引き継ぎなど [20 種類](docs/WORKSPACE.md#業務スキル一覧) を選択 |
| Markdown を読む | **資料** からファイルを開くか、文章を貼り付けてプレビュー。回答の表・リスト・引用・コードも生成中から表示 |
| 明細を集計する | **資料** で Excel・CSV・TSV を開き、数値列と分類を選択。集計結果だけをモデルに渡すことも可能 |
| そのまま使う | **本文をコピー** で記号を除いて転記。**文書で開く** から編集して Word・Markdown に保存。表は Excel・CSV に保存 |

資料のプレビュー、編集、集計、書き出しはモデルも API キーも不要です。AI に依頼を送ると、添付と会話履歴が選択中の接続先に渡ります。業務スキルは下書きを返します。メールの送信や予定の登録はしません。

## ブラウザで始める

Python の標準ライブラリだけで起動できます。ソースを展開したフォルダで `python -m kiso --web` または次のコマンドを実行します。

```sh
uv run --locked kiso --web
```

[ブラウザ版の画面例](docs/assets/panel.png) · [接続先の設定例](docs/assets/settings.png)

自動で開けない場合は表示されたローカル URL を同じ PC のブラウザで開いてください。URL は共有しないでください。終了はサイドバーの **Kiso を終了** です。ブラウザのタブを閉じるだけではサーバーが動き続けます。

両方の画面で **資料 → 記入例 → 表示する** から表の表示や Word 保存を試せます。Markdown の解析には同梱の [Marked](kiso/ui/MARKED-LICENSE.txt) を使用し、CDN や Node.js のインストールは不要です。`kiso --desktop` は PySide6 の導入時にデスクトップ版を起動し、未導入時にはブラウザを開きます。

### API キーを設定する

[設定画面の操作例](docs/SETTINGS.md) から、キーの保存、接続テスト、モデル変更まで画面上で行えます。ローカルの Ollama や LM Studio は通常キー不要です。キーを手作業で設定する場合は、次の手順も使えます。

#### .env を自分で編集する場合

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

保存したら Kiso を起動し直し、左の **接続先** でモデルを選んでください。狭い画面では左上のボタンでサイドバーを開けます。接続先が Ollama になっている場合も、ここで `openai`、`anthropic`、`gemini` などを選べます。既定の接続先を保存するには `uv run kiso setup` を使います。

実際のモデルへの依頼には料金が発生する場合があります。次は OpenAI を指定して起動する例です。

```sh
uv run kiso --desktop --backend openai
```

**キーは手元の `.env` にだけ保存し、Git に追加しないでください。** Kiso が直接読み取るので `source .env` や uv 側の `--env-file` は不要です。すでに設定された環境変数が優先されます。別のプロジェクトを開くときは、たとえば `uv run kiso --desktop --cwd ../my-app --env-file .env --backend openai` で起動元のファイルを指定できます。[ファイルの選択と優先順位](docs/MODELS.md#env-からの認証)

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
python3 -m pip install --no-index --no-deps ./kiso_code-0.6.0-py3-none-any.whl
kiso doctor
```

このほか、ソースのルートで `python3 -m pip install .` を実行できます。ソースからのビルドには setuptools が必要です。標準構成では追加の実行時依存はありません。デスクトップ版を使う場合は `python3 -m pip install '.[desktop]'` を実行します。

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

[設定画面](docs/SETTINGS.md) で作成した接続先は CLI と共有されます。CLI からも登録できます。たとえば、手元の Ollama と OpenAI 互換サーバーを使う場合です。`local-model` を実際のモデル ID に置き換えてください。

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

Kiso は Claude Code の公開ドキュメントを参考に独自実装しています。Anthropic の公式製品ではありません。非公開の実装やクラウド機能を含む互換範囲は[対応表](docs/COMPATIBILITY.md)で確認できます。既存の自動化、Python SDK、パイプ入力も利用できます。[コマンド一覧](docs/COMMANDS.md)


| やりたいこと | 操作例 |
| --- | --- |
| 対話する | デスクトップ版は `kiso-desktop`、ブラウザ版は `kiso --web` |
| 調査だけ行う | `kiso --permission-mode plan` または `/plan 移行手順を調べて` |
| ファイルを渡す | `@src/main.py`、`@"space name.txt"` |
| シェルを明示的に実行する | `!git status --short`。通常の許可判定を通ります |
| テストを実行する | `/verify` で終了コードを確認、`/verify --fix` で失敗したときに最大 2 回の修正と再実行 |
| 実装の前提を保持する | `/pin Python 3.11 で動作させる`、`/pins`、`/unpin 1` |
| 組み込み 47 種と追加済みスキルを探す | 「業務スキル」、Ctrl+K、`/minutes`、`/summary`、`/review`、`/diagnose` |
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

`kiso --web --demo` は固定応答でモデルを使わずに試すための起動方法です。`--bare` を指定すると組み込みスキルが読み込まれません。資料の表示や集計は使えます。[業務スキルと資料](docs/WORKSPACE.md)を参照してください。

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

- [設定画面の使い方](docs/SETTINGS.md)
- [モデルとプロファイル](docs/MODELS.md)
- [コマンド、オプション、ツール、フックの早見表](docs/COMMANDS.md)
- [CLI、設定、スキル、フック、MCP、ワークフロー](docs/GUIDE.md)
- [Python SDK、JSON Lines、ツール拡張](docs/SDK.md)
- [公開仕様との対応表と制限](docs/COMPATIBILITY.md)
- [調査資料と再現方法](docs/SOURCES.md)
- [ビルドとテスト](docs/TESTING.md)
- [変更履歴](CHANGELOG.md)

