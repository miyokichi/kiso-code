# モデルをつなぐ・切り替える

Kiso はモデルに指示、会話履歴、利用可能なツール定義を送り、返されたツール呼び出しを Python 側で検査します。モデルを変えてもファイルの許可判定、取り消しの仕組み、タスク一覧、保存先は同じです。

**モデル本体や API 利用権は付属しません。** `--demo` はファイル一覧のデモ、`--script FILE` は指定した応答を順に返すテスト用の接続先です。自然言語で開発作業を任せるには、次のいずれかを用意します。

**設定 → 接続先 → 追加** で、接続名、サービス、URL、認証とモデルを登録できます。[画面での手順と入力例](SETTINGS.md) を参照してください。保存済みの接続先を使う場合も、個人設定や `.env` を手で書き換える必要はありません。

## 接続先の早見表

ここでの既定値は Kiso 0.5.0 の選択です。各社での利用可否や最新モデル名は、アカウントとリージョンで確認してください。

| `--backend` | API と既定のモデル例 | 認証用の環境変数 | URL の扱い |
| --- | --- | --- | --- |
| `anthropic` | Messages · `claude-sonnet-4-6` | `ANTHROPIC_API_KEY` または `ANTHROPIC_AUTH_TOKEN` | `https://api.anthropic.com` に `/v1/messages` を追加 |
| `openai` | Chat Completions · `gpt-4.1` | `OPENAI_API_KEY` | `https://api.openai.com/v1` に `/chat/completions` を追加 |
| `responses` | Responses · `gpt-5` | `OPENAI_API_KEY` | 上と同じベースに `/responses` を追加。`store` は `false` |
| `gemini` | Gemini API · `gemini-2.5-flash` | `GEMINI_API_KEY` | `https://generativelanguage.googleapis.com/v1beta` にモデルと生成メソッドを追加 |
| `ollama` | Ollama ネイティブ API · `qwen3:8b` | ローカルでは通常不要 | `http://127.0.0.1:11434` に `/api/chat` を追加 |
| `bedrock` | AWS Bedrock の Anthropic Messages | `AWS_BEARER_TOKEN_BEDROCK`、AWS アクセスキーとセッショントークン、または `awsCredentialExport` | `AWS_REGION` または `AWS_DEFAULT_REGION`。既定は `us-east-1` |
| `vertex` | Vertex AI の Anthropic Messages | `VERTEX_ACCESS_TOKEN` | `ANTHROPIC_VERTEX_PROJECT_ID` または `GOOGLE_CLOUD_PROJECT` が必要。`CLOUD_ML_REGION` の既定は `global` |
| `foundry` | Microsoft Foundry の Anthropic Messages | `ANTHROPIC_FOUNDRY_API_KEY` または `ANTHROPIC_FOUNDRY_AUTH_TOKEN` | `ANTHROPIC_FOUNDRY_RESOURCE` を指定。既定のパスは `/anthropic/v1/messages` |

`claude`、`chat`、`openai-compatible`、`openai-responses`、`google` も別名として使えます。Bedrock は Bearer と AWS Signature Version 4 の InvokeModel 系に対応します。クラウド SDK、インスタンスメタデータ、ブラウザのログイン情報から認証情報を自動取得しません。Vertex や Foundry には取得したトークンを渡すか、下記の取得コマンドを明示してください。

## .env からの認証

設定画面に直接入力すると専用の変数が作られます。この接続先のみに別のキーを使い、サービス標準の変数は書き換えません。**標準の認証情報を利用** を選択すると、上の表の変数などを参照します。

[.env.example](../.env.example) のうち、必要な変数だけを `.env` に設定します。`uv run kiso`、単体版、wheel、Python SDK が共通の読み込み処理を使います。`python-dotenv` は不要です。

```sh
uv run kiso auth status --backend anthropic
uv run kiso --backend anthropic
uv run kiso --backend responses --model gpt-5
```

- **読み込み場所**は対象プロジェクトのルートにある `.env` です。`--cwd` または現在のディレクトリから最も近い Git ルートを使います。Git 管理外では指定した作業ディレクトリに限定します。`kiso doctor` の `project` で場所を確認できます。
- **別のファイル**を使うには `uv run kiso --env-file ~/.kiso/.env --backend gemini` とします。相対パスは起動元が基準です。指定したファイルが自動検出分を置き換えます。`uv run --env-file ...` は uv 自身が環境全体に変数を設定するため、Kiso だけにキーを渡すには `kiso` の後ろに指定してください。
- **優先順位**は、同一のキーについて SDK の `env`、起動時の環境変数、`.env`、従来の `credentials.json` です。空の項目はキーとして使いません。環境変数を設定していると `.env` を書き換えてもそちらが優先されます。ファイルを編集したら Kiso を再起動します。
- **モデルの選択**には `--backend` または `--model` を推奨します。未信頼のプロジェクトに置かれた `.env` だけで外部モデルへ自動的に切り替わることはありません。ファイル内のキーで自動選択したい場合は `uv run kiso --env-file .env` と明示します。信頼済みプロジェクトでも自動選択されます。
- **読み込みの停止**には `--no-env-file` を使います。`--bare`、`--safe-mode`、`--setting-sources` で `local` を除いた場合も自動検出を止めます。`--env-file PATH` を明示したときはそのファイルを読みます。
- **使用する値**は表のモデル認証情報、`--api-key-env`、プロファイルの `apiKeyEnv` と `headerEnv` で参照する値、設定画面で接続先にひも付けた MCP の Bearer トークン、設定済みの `CodeHost` 用トークン、`BRAVE_SEARCH_API_KEY` です。AWS の署名用キー一式は環境変数とファイルの間で混合しません。`KISO_BACKEND`、`*_BASE_URL`、モデル ID、リージョン、プロジェクト ID 等は従来どおり起動オプション、設定またはプロセス環境から指定します。
- **書式**は UTF-8 の `名前=値` を 1 行ずつ記述します。空行、`#` のコメント、`export`、単一・二重引用符を扱います。同じ名前が複数ある場合は最後の代入が有効です。シェル実行、変数展開、複数行の値には対応しません。キーは印字可能な ASCII 文字で 16,384 文字まで、ファイルは 1 MiB までです。シンボリックリンクや複数のハードリンクがあるファイルは使いません。

`kiso auth status --backend openai` は設定の有無と読み込み元を表示します。`source` が `.env`、`environment`、`local file` のどれになるかを確認してください。キー自体の有効性や残高は確認しません。`kiso auth login` と `logout` は従来どおり `credentials.json` 専用で、`.env` は編集しません。

## 最初の実行

次の例は `kiso` コマンドを使います。uv では `uv run kiso`、単体版では `python3 /path/to/kiso.pyz`、ソースでは展開先で `python3 -m kiso` に置き換えてください。

```sh
kiso doctor
kiso models
kiso models list --backend ollama
kiso --backend ollama --model qwen3:8b --tools 'Read,Glob,Grep' -p '構成を短く説明して'
```

`kiso models` はローカルに設定した接続先を表示します。`kiso models list` または対話中の `/models list` は選択中のサーバーに GET を送り、使えるモデル ID を問い合わせます。`/models list qwen` のように ID と表示名を絞り込めます。Anthropic、OpenAI の 2 形式、Gemini、Ollama に対応します。接続先によっては一覧 API が無効なこともあります。掲載されているモデルがすべてチャットやツールに対応しているとは限りません。ベース URL に `/v1` を含めるかどうかは表の通りです。

LM Studio、llama.cpp、vLLM などが OpenAI 互換の `/v1/chat/completions` を公開している場合に使う例です。モデル ID とポート番号を合わせます。

```sh
kiso --backend openai --base-url http://127.0.0.1:1234/v1 \
  --api-key-env '' --model my-model --tools 'Read,Glob,Grep' \
  --max-tokens 2048 --max-turns 6 -p 'テストを実行する方法を調べて'
```

外部 API はキーが設定済みのときだけ、対象プロジェクトから送るデータを確認して実行します。認証値をコマンドラインやソースに直接書かないでください。

```sh
kiso --model anthropic:sonnet
kiso --backend responses --model gpt-5
kiso --backend gemini --model gemini-2.5-flash
kiso --backend bedrock --model us.anthropic.claude-sonnet-4-6
kiso --backend vertex --model claude-sonnet-4-6
kiso --backend foundry --model claude-sonnet-4-6
```

## 選択方法

`kiso setup` は外部サーバーに接続せずに設定済みの候補を表示します。`kiso setup use openai` のように指定すると、選んだ名前をユーザー設定に保存します。`kiso auth status --all` でも候補と取得元を確認できます。

実装、調査、レビューで使うモデルを分けるには [自動振り分け](WORKFLOWS.md#依頼ごとにモデルを選ぶ)、候補を比較するには [ベンチマーク](WORKFLOWS.md#同じ課題で比較する) が利用できます。`--history-policy ask` が既定です。自動化で別の外部宛先が必要な場合は、[履歴を渡す範囲](WORKFLOWS.md#履歴を渡す範囲)を先に確認してください。


- **最も確実なのは明示指定です。** `--backend 名前 --model ID` または `--model 名前:ID` を使います。`--provider` は `--backend` の別名です。登録済みの接続先名だけを区切り文字の左側として解釈するため、`qwen3:8b` のタグは保持されます。
- サーバーから返った ID が別名と重なる場合は `--backend ollama --model openai:tiny --literal-model` のように指定します。この例は `openai:tiny` を 1 つの ID として Ollama に送ります。既存セッションの再開時は保存された接続先を利用できます。
- 接続先が未指定なら、`CLAUDE_CODE_USE_BEDROCK`、`CLAUDE_CODE_USE_VERTEX`、`CLAUDE_CODE_USE_FOUNDRY` のいずれか 1 つを `1` または `true` に設定して選べます。対話中の `/setup-bedrock 名前 リージョン モデル`、`/setup-vertex 名前 リージョン プロジェクト モデル` は新しいプロファイルを作り、確認後にユーザー設定へ保存できます。トークンは別途用意します。
- 接続先の指定が省略されたときは、環境変数 `KISO_BACKEND`、設定 `backend` または `provider`、モデル名の既知の接頭辞、利用可能なキーの順で候補を決めます。キーの自動選択順は Anthropic、OpenAI、Gemini です。該当しない場合は Ollama を選びます。外部送信先を固定したい場合は自動選択に頼らず、接続先を指定してください。
- モデルだけの既定値には `KISO_MODEL` や設定 `model` を使えます。`--backend` を指定したときは接続先ごとの既定値を使います。`ANTHROPIC_MODEL`、`OPENAI_MODEL`、`GEMINI_MODEL`、`OLLAMA_MODEL` 等にも対応しています。
- `ANTHROPIC_BASE_URL`、`OPENAI_BASE_URL`、`GEMINI_BASE_URL`、`OLLAMA_BASE_URL` または `OLLAMA_HOST`、`ANTHROPIC_BEDROCK_BASE_URL`、`ANTHROPIC_VERTEX_BASE_URL`、`ANTHROPIC_FOUNDRY_BASE_URL` で API のベース URL を指定できます。通常は HTTPS、ローカルでは HTTP の `127.0.0.1`、`localhost`、`[::1]` を使います。URL にユーザー情報、クエリ、フラグメントは指定できません。
- `--base-url` やプロファイルの `baseUrl` で接続先のホストを変えると、標準サービスのキーを自動的には引き継ぎません。専用の `--api-key-env MY_GATEWAY_KEY` か `apiKeyEnv` を指定します。環境変数の `OPENAI_BASE_URL` だけを別ホストに変更した場合も、`.env` や `credentials.json` の標準キーは渡しません。起動時の環境変数で `OPENAI_BASE_URL` と `OPENAI_API_KEY` 等を併用する場合は、その組み合わせを明示的な設定と見なします。`--api-key-env ''` は標準の認証ヘッダーを無効にします。`headerEnv` の追加ヘッダーは別の設定です。
- Anthropic と Foundry は、標準の `*_AUTH_TOKEN` を使う場合に Bearer を選びます。独自の環境変数名で Bearer を使うときは `"bearer":true` を設定します。
- `kiso auth status --backend openai` で状態を確認できます。`kiso auth login --backend openai` は端末からローカルの `credentials.json` に保存し、`kiso auth logout --backend openai` はそこから削除します。保存は平文で、POSIX ではモード 0600 です。環境変数が優先されます。`--bare` は保存済みキーを読み込みません。

### モデルの接続先をこのマシンに限定する

`--local-models-only` で起動すると、組み込みのモデル API には `127.0.0.1` と `[::1]` の HTTP または HTTPS 接続だけを使えます。DNS や hosts ファイルの設定に依存しないように、`localhost` も数字のアドレスに置き換えてください。デモと固定応答は使用できます。

```sh
kiso --bare --restricted --local-models-only --backend ollama \
  --model qwen3:8b --tools Read,Glob,Grep
```

- この例で `/model qwen3:4b` を選ぶと同じ Ollama を使います。`/model openai:gpt-4.1` の宛先が公開 API であれば送信前に止まり、現在のモデルを維持します。ローカルの OpenAI 互換サーバーを選ぶ場合は、`--base-url http://127.0.0.1:1234/v1 --api-key-env ''` などを設定します。
- 設定ファイルでは `"localModelsOnly": true`、Python では `Config.load(".", local_models_only=True)` または `kiso.agent_sdk.ClaudeAgentOptions(local_models_only=True)` を指定できます。プロジェクトの自動設定では変更できません。`/status` と `kiso doctor` の `local_models_only` で確認します。CLI だけの指定は新しい起動のたびに必要です。
- 明示指定がなければキーの有無にかかわらず Ollama を選びます。モデル一覧、再開、計画と実装の変更、代替モデルにも接続先の制約を適用します。リレーのクライアントからの推論依頼も拒否します。数字で指定したループバックへのモデル通信にはシステムのプロキシを使いません。
- この設定が制限するのは Kiso の組み込みモデルへの接続先です。ローカルサーバーから先の転送や、シェル、拡張、MCP、認証コマンド、独自の Python プロバイダーなどの通信は制御できません。ローカルだけで完結させたい場合は、推論サーバーのクラウド機能を無効にし、OS 側で外向きの通信も制限してください。

### モデルの別名と使用制限

`anthropic` で `sonnet`、`opus`、`haiku`、`fable` を指定すると、調査した[公式のモデル設定](https://code.claude.com/docs/en/model-config)に合わせて、それぞれ `claude-sonnet-5-6`、`claude-opus-5-6`、`claude-haiku-5-5`、`claude-fable-5-2` に展開します。`best` は `opus` と同じです。`ANTHROPIC_DEFAULT_SONNET_MODEL` 等で各 ID を固定できます。`ANTHROPIC_DEFAULT_MODEL` は `ANTHROPIC_MODEL` 等の指定がないときに使います。利用できる版はサーバーに依存します。特に互換 API では正確な ID の指定を推奨します。

ユーザー設定または明示した `--settings` で、使用するモデルの範囲を指定できます。次の例は Qwen の特定タグと Claude の Sonnet 系列を許可し、Sonnet の特定の版を除外します。プロファイル `lab` の中では、さらに Qwen だけに絞ります。

```json
{
  "backend": "lab",
  "availableModels": ["qwen3:8b", "sonnet"],
  "availableModelsMatch": "exact",
  "deniedModels": ["claude-sonnet-5-5"],
  "profiles": {
    "lab": {
      "backend": "ollama",
      "model": "qwen3:8b",
      "availableModels": ["qwen3:8b"],
      "availableModelsMatch": "exact"
    }
  }
}
```

- `availableModels` を省略すると、`deniedModels` で拒否されていない ID を使えます。`[]` では外部モデルがすべて禁止されます。`demo` と `script` はオフライン用で対象外です。
- 既定の `prefix` は `gpt-4` と `gpt-4.1` など、ハイフンまたはピリオドで続く ID にも一致します。`exact` は具体的な版を固定します。Claude の系列名はそのまま系列全体に一致し、同じ系列の ID もあればその ID に絞ります。主要な日付付き・プロバイダー付き Claude ID も認識します。`deniedModels` の `claude-opus-5` は 5 系を、`claude-opus-5-0` は 5.0 を拒否します。他のモデルの拒否には正確な ID を列挙します。
- `"modelOverrides": {"claude-sonnet-4-6": "team-prod"}` のようにバージョン付きの Claude ID とデプロイ名を対応させられます。全体の設定は Messages、Bedrock、Vertex、Foundry が対象です。個別プロファイルでも設定できます。拒否規則はデプロイ名と対応する ID の両方を検査します。`--literal-model` は別名と置換を通さず、使用制限は維持します。
- Kiso は既定モデル、再開、切り替え、子エージェント、代替モデルも制限します。`enforceAvailableModels` の値によらず、範囲外の既定モデルでの推論は止めます。別のモデルを明示してください。`kiso models list` は対象サーバーに一覧だけを問い合わせ、許可された ID を表示します。
- この設定はローカルでの誤選択を減らす機能です。組織の強制ポリシーではありません。自動検出したプロジェクト設定からは変更できません。`--bare` はユーザー設定を無視します。プロファイルの制限はその名前で選択したときだけ適用します。接続先の URL、利用者が直接実行したプログラム、外部サーバーが同じ ID の裏で使うモデルは別に管理してください。

### 期限付きの認証情報を取得する

`apiKeyHelper` はモデル送信時または一覧の取得時に外部コマンドを呼びます。`models show`、`auth status`、`doctor` は設定の有無だけを調べます。`~/.kiso/settings.json`、明示した `--settings`、または取り込みを許可したユーザー設定で指定します。プロジェクト設定からの自動指定は無効です。`--safe-mode` と `--restricted` では実行できません。

```json
{
  "profiles": {
    "corp": {
      "backend": "openai",
      "baseUrl": "https://gateway.example.com/v1",
      "model": "my-chat-model",
      "apiKeyHelper": ["/opt/tools/issue-key", "--scope", "chat"],
      "apiKeyHelperTtlMs": 240000
    }
  }
}
```

- `apiKeyHelper` には引数配列、またはシェルコマンドを表す文字列を指定します。配列ならシェルの展開は行いません。絶対パスを推奨します。プログラムをホームディレクトリで起動し、標準出力から空白を含まない 1 個の ASCII トークンを受け取ります。上限は 16,384 文字、制限時間は 30 秒と `--timeout` の小さい方です。実際のキーをコマンド行や設定ファイルに書かないでください。
- 名前付きプロファイルで `apiKeyEnv` と併記することはできません。`--api-key-env` を明示するとコマンドは実行されません。カスタムサーバーには `baseUrl` の明示が必要です。取得したトークンはプロファイル・接続先ごとにメモリで保持し、API 方式に応じたヘッダーで送ります。Anthropic や Foundry で Bearer 認証を使うには `"bearer":true` を設定します。
- 最上位の `apiKeyHelper` は、標準の Anthropic 接続で環境変数や保存済みキーがない場合にのみ使います。この場合は `X-Api-Key` と `Authorization: Bearer` の両方に設定します。
- キャッシュの既定は 5 分です。`apiKeyHelperTtlMs`、`CLAUDE_CODE_API_KEY_HELPER_TTL_MS`、既定値の順で設定します。0 でキャッシュを無効にできます。JWT 形式の `exp` は保持期限を短くするためにだけ使い、有効性の確認は認証先に委ねます。HTTP 401 または 403 を受け取った場合はコマンドを再実行し、1 回だけ再送します。並行した更新は同一プロセス・設定内でまとめます。

### Amazon Bedrock で AWS 認証を使う

標準設定では `AWS_BEARER_TOKEN_BEDROCK` を優先します。これがなく、`AWS_ACCESS_KEY_ID` と `AWS_SECRET_ACCESS_KEY` がある場合、対応する AWS リージョンの公式エンドポイントに限り、SigV4 で本文を署名します。一時キーの場合は `AWS_SESSION_TOKEN` も必要です。`AWS_REGION` の例は `ap-northeast-1` です。利用できるモデル ID は AWS 側の設定に合わせてください。

AWS CLI 等の認証済みプロファイルから一時認証情報を取得する例です。`aws` はこの設定例の実行にだけ必要です。認証や SSO ログインは事前に済ませてください。

```json
{
  "profiles": {
    "aws-dev": {
      "backend": "bedrock",
      "region": "us-east-1",
      "model": "us.anthropic.claude-sonnet-4-6",
      "awsCredentialExport": [
        "aws", "configure", "export-credentials", "--format", "process", "--profile", "dev"
      ]
    }
  }
}
```

`awsCredentialExport` は `AccessKeyId` と `SecretAccessKey`、必要なら `SessionToken` と `Expiration` を含む単一の JSON オブジェクトを返します。`Credentials` の下にまとめた形式も使えます。タイムゾーン付きの ISO 8601 で期限を指定すると、その 5 分前までキャッシュします。省略時は 1 時間です。期限切れや壊れた認証情報は送信しません。最上位の `awsCredentialExport` は組み込みの `bedrock` 接続で利用できます。

カスタム接続で署名を行うにはプロファイルで `"awsSigV4":true` と `baseUrl` の両方を指定します。送信先がアクセスキー ID とセッショントークンを受け取ります。信頼した HTTPS サーバーか、検証用のループバックだけを使ってください。Kiso 自身は `~/.aws`、STS、インスタンスメタデータ、SSO の自動探索・自動ログインを行いません。`awsAuthRefresh` も未実装です。

## プロファイル

### CLI から登録する

接続先を 1 つずつ登録する例です。既存の名前、標準のバックエンドとその別名は上書きできません。`models add`、`show`、`default`、`remove` はモデル API に接続しません。

```sh
kiso models add desk --backend ollama --model qwen3:8b --context-window 16384 --max-tokens 4096 --prices 0,0
kiso models add hosted --backend anthropic --model claude-sonnet-4-6 --api-key-env ANTHROPIC_API_KEY
kiso models show desk
kiso models default desk
```

- 保存先は `~/.kiso/settings.json` です。`--home` または `KISO_HOME` で変更できます。認証値は記録しません。`--api-key-env` にはキーを参照する変数名を渡します。登録のとき URL や変数名を省略すると、以後の起動時の環境変数や標準値を使います。
- `--context-window` は文脈の長さをトークン数で指定します。Kiso の自動要約の目安になり、Ollama には `options.num_ctx` としても渡します。他の推論サーバーの実際の上限はサーバー側でも設定してください。`--max-tokens` は 1 回の応答の上限です。
- `kiso models show` は有効な接続先、`kiso models show 名前` は指定した接続先の概要です。対話では `/models show` と `/models show desk` が使えます。`models list` は実際の接続を試みます。
- `kiso models default 名前` はユーザー設定のトップレベルの `model` を解除し、`backend` を指定先に変更します。環境変数や起動オプションが優先される場合があります。`kiso models remove hosted` は指定したプロファイルの設定だけを削除します。既定値やモデルの別名から使っている場合は、先に参照を変更してください。API キーは削除しません。

### JSON で管理する

完全な例は [examples/settings.json](../examples/settings.json) にあります。プロファイル名を `--backend` または `/model` で選べます。次の `gateway` は自分が管理する HTTPS サーバーの例です。`example.invalid` は実在の接続先に置き換えます。

```json
{
  "backend": "local",
  "profiles": {
    "local": {
      "backend": "ollama",
      "model": "qwen3:8b",
      "contextWindow": 16384,
      "maxTokens": 2048,
      "options": {"num_ctx": 16384},
      "prices": [0, 0]
    },
    "gateway": {
      "backend": "openai",
      "baseUrl": "https://example.invalid/v1",
      "model": "team-code",
      "accountId": "team-dev",
      "apiKeyEnv": "TEAM_API_KEY",
      "headerEnv": {"X-Project": "TEAM_PROJECT_ID"},
      "timeout": 90,
      "retries": 1,
      "streamUsage": false
    }
  },
  "models": {"quick": "local:qwen3:8b", "work": "gateway:team-code"}
}
```

設定したモデル名だけを別プロバイダーへ誤って適用しないようにしてください。特に `--settings` の内容は明示的に信頼されます。プロジェクトから自動で読んだ設定には、接続先定義を変更できない制限があります。

### 会話中の変更と再開

```text
/status
/model local
/model qwen3:14b
/backend gateway
/model quick
/usage
```

`/model` に未修飾のモデル ID を渡すと現在の URL、認証、オプションを保ちます。プロファイル名や `backend:model` は接続先も選び直します。履歴を別の接続先に渡したくない場合は変更前に `/clear` してください。`/branch` は履歴もコピーします。

`/models list` で現在のサーバーにあるモデルを確認し、`/model --id 正確なID` で同じサーバーのモデルに切り替えられます。この構文はプロファイル名や別名を展開しません。ブラウザ画面では「接続先のモデルを探す」を押すと対応サーバーに一覧を要求します。フィルターにはモデル名と ID の両方が使えます。別の接続先へは「モデル / プロファイル」で登録済みの名前を選びます。

共通の保存形式には本文、ツール名、入力、呼び出し ID、結果、添付を保存します。署名付き推論ブロック等のプロバイダー固有情報は、種類、プロファイルを含むモデル名、URL、キー変数名、任意の `accountId` が一致するときだけ再利用します。プロバイダーやモデルの仕様によっては、他形式から変換した過去の呼び出しを拒否する場合があります。その際は新規会話で必要な要点だけを渡します。

`accountId` は自分で設定する短い非機密のラベルです。同じプロファイル名でこの値を変更した場合は、再開時に宛先を確認し `--allow-account-switch` を指定してください。API キーの値や実際のアカウントを自動照合する機能はありません。URL や認証変数名の変更は別途検査します。

再開時に接続先が以前の設定と一致しないと、外部送信前に止まります。元の設定を `--settings` で指定し直すか、移行先を明示します。

```sh
kiso --resume example --backend openai --model local-model \
  --base-url http://127.0.0.1:1234/v1 --api-key-env ''
```

### 計画と実装でモデルを分ける

`--plan-model` は計画モード中だけ使う接続先です。例えば Ollama に 2 つのモデルがある場合、次のように指定します。

```sh
kiso --backend ollama --model qwen2.5-coder:7b \
  --plan-model qwen3:8b --permission-mode plan \
  --plan-mode-instructions '変更の候補と確認方法を短く示してください'
```

1. 計画モードでは `qwen3:8b` を使います。ファイル変更とシェル実行などは禁止されます。
2. `ExitPlanMode` の提案を承認するか、ユーザーが `/mode default` 等で計画モードを終了すると、元のモデルと接続設定に戻ります。拒否時は計画モードのままです。
3. `/plan` や `EnterPlanMode` で再び計画用モデルに切り替わります。`/status` の `model` が現在のモデル、`execution_model` が通常時のモデルです。自動切り替えの間に `/model` で変更した場合、その変更も計画終了まで有効です。

計画用モデルには、同じ接続先の ID、別の `backend:model`、登録したプロファイル名を指定できます。Python では `Options(plan_model="desk")`、プロファイルでは `"planModel": "desk"` を使えます。`--plan-model` が優先されます。`anthropic:opusplan` は通常時に `sonnet`、計画時に `opus` を選びます。プロファイルの設定は再開時も読み込みます。コマンドラインだけで指定した計画用モデルは再開時に指定し直してください。

**異なる事業者のプロファイルを組み合わせると、どちらの事業者にも履歴とツールの出力が送信されます。** モデルからの計画モード開始も切り替えのきっかけになります。意図した宛先だけを指定し、必要に応じて `PreModelSwitch` フックを使ってください。個別のスキルや子エージェントのモデル指定、エラー時の代替モデルも別途確認します。

## ツール形式と生成設定

| 指定 | 動作 |
| --- | --- |
| `--tool-format native` | 既定。API の関数呼び出しを使います。ツール対応モデルを推奨します |
| `--tool-format qwen`、`hermes` | ツール定義を送り、`<tool_call>` に囲まれた JSON の応答も扱います。本文だけの偽装呼び出しを避けるため、指定した書式で応答全体を解析します |
| `--tool-format json` | 本文でツール仕様を指示し、`{"tool_calls":[{"name":"Read","arguments":{"file_path":"README.md"}}]}` 形式を処理します。関数呼び出しを送れない互換サーバー向けです |
| `--tool-format schema` | OpenAI Chat Completions、Responses、Ollama の JSON Schema 指定を使い、1 回に 1 ツールか最終回答のどちらかを要求します。対応するサーバーが必要です |
| `--require-tools Read,Edit` | 依頼ごとに指定した名前のツールが成功したことを検証します。許可は別途必要です |
| `--strip-thinking` | 先頭の `<think>…</think>` を取り除きます。タグを含まない応答では何も除去しません |
| `--tools ''` | ツールのない対話。履歴と自動的に読んだプロジェクト指示は残ります |
| `--no-stream` | API から完成した JSON を取得します。CLI の `--output-format` とは独立した設定です |
| `--max-tokens N` | モデル 1 回の出力上限。プロファイルでは `maxTokens`。既定は 8192 |
| `--temperature 0` | 利用可能なモデルにだけ指定してください。未指定なら Kiso から値を送りません |
| `--effort high` | 接続先に応じて推論量の設定に変換します。値のサポートはモデルに依存します |
| `--timeout 120 --retries 2` | HTTP タイムアウトと一時的な失敗の再試行数。最大 10 回まで再試行できます |

テキストで呼び出しを解析する設定では、応答全体を受信してから表示します。任意のモデルがツール操作を習得する機能はありません。小さなモデルには `--tools Read,Glob,Grep` のように必要なツールだけを見せると、入力が短くなります。`"compactTools":true` でツール定義を絞り、`ToolSearch` で後から追加する方法もあります。

`schema` は最終出力形式の `--json-schema` とは別の設定です。利用可能なツールから、各ステップの許容形式を作ります。ツール名、引数、最終回答を区別し、Markdown のコード例や重複キーを持つ JSON をツール呼び出しとして実行しません。読み取り結果を扱いやすくするため、履歴に `Read` がない最初の読み取りはパスだけを求めます。その後は行やページの範囲も指定できます。全文を取得した場合はモデルに渡す本文から行番号を省きます。ツールのアクセス制御と入力検査は他の方式と共通です。すべてのモデルやサーバーがこの形式のスキーマを処理できるわけではありません。

`schema` と `--require-tools` を併用すると、必須操作が残っている間はツールを呼ぶか、実行できない理由を回答できます。後者は `error_required_tools` で終了します。拒否された操作を自動で再要求したり、許可を広げたりしません。指定されたツール名が成功したという記録だけでは、変更対象や内容が正しいかまでは判定できません。差分とテストで確認してください。

- OpenAI 互換サーバーで `stream_options` が拒否されるときは、プロファイルの `streamUsage` を `false` にします。出力上限のフィールド名は `maxTokensField` で調整できます。`replayReasoning` や `encryptedReasoning` を無効にする設定もあります。
- Anthropic のプロファイルには `cache`、`thinking`、`betas`、`fast` 等を指定できます。既定ではシステム指示に一時キャッシュを指定します。互換ゲートウェイが受け付けないときは `"cache":false` を試してください。
- プロファイルを JSON で直接編集する場合、`contextWindow` は Kiso が要約時期を決めるための値です。Ollama に渡す `options.num_ctx` は別に記述します。CLI の `--context-window` では両方に同じ値を設定します。

## 再試行と費用

`--fallback-model` は複数回指定できます。失敗したリクエストの履歴や添付が予備の接続先にも渡るため、利用を許可した宛先に限ってください。未修飾のモデル名なら現在のサーバーを使います。HTTP 408、409、429、一部の 5xx などは再試行対象で、その後も一時障害が続く場合や 404、410 の場合に予備モデルを試します。認証失敗、生成拒否、表示したテキストの途中での通信断では自動で別の接続先へ移りません。フォールバックは当該呼び出し単位です。

料金はプロファイルの `prices` または `--prices` に、100 万トークンあたりの米ドルで指定します。順序は入力、出力、キャッシュ読み出し、キャッシュ書き込みです。後ろ 2 項目を省略すると入力単価を使います。単価が未設定の場合、金額は `null` です。`prices` をモデル ID から配列への対応表にすることもできます。以下は説明用の仮の単価です。

```sh
kiso --backend openai --model my-model --prices 1,4,0.25,1 \
  --max-turns 5 --max-budget-usd 0.25 --output-format json -p '調査をまとめて'
```

`--max-budget-usd` は依頼ごとに、次のモデル要求を開始する前に検査します。親と並行実行中の子は同じ集計を使います。送信前に概算の入力費用と同時処理中の予約分を引き、残額に合わせて出力上限を縮めます。単価が欠けていると予算付き実行は止まります。**実際の請求を保証する上限ではありません。** 進行中の要求、同時実行、プロバイダーの追加料金、失敗した送信、実測値が得られないときの概算により差が出ます。サービス側でも上限を設定してください。

## ローカルで確認した組み合わせ

Linux CPU で Qwen3-0.6B Q8_0 を `llama-cpp-python` 0.3.38 のローカルサーバーにロードし、次の構成で試しました。これは再現用の小規模試験で、長い開発タスクの品質評価ではありません。

```sh
# モデルとサーバーは別に用意します。Kiso のインストールには含まれません。
python3 -m llama_cpp.server --model /path/to/Qwen3-0.6B-Q8_0.gguf \
  --model_alias qwen3 --host 127.0.0.1 --port 18643 --n_ctx 12288 \
  --n_threads 3 --n_threads_batch 3 --seed 7 --verbose false

# 別の端末でソースのルートから実行
python3 -S scripts/build.py
python3 -S scripts/check_local_model.py dist/kiso.pyz
```

試験は一時フォルダを使い、次を確認します。

1. モデル一覧 API に `qwen3` があることを確認し、`Read` だけを与えて `color.txt` の中から `ultramarine` を取得しました。
2. `Write(/answer.txt)` だけに書き込みを許可し、`violet` の 6 バイトが保存されました。
3. 固定応答バックエンドでファイルを読んだ後、元ファイルを削除しました。全ツールを無効にして別プロセスの実モデルへ切り替え、同じセッション ID の過去の読み取り結果から `ultramarine` と回答できました。

モデルや量子化方式、プロンプトテンプレートの違いで出力は変わります。業務利用の前に、実際のモデルと利用範囲で [検証手順](TESTING.md) を実行してください。

### 会話中に API と実モデルを両方変える

別の試験では、[llama.cpp b13646](https://github.com/ggml-org/llama.cpp/releases/tag/b13646) の Linux CPU 用 `llama-server` を 2 個起動しました。次の 3 つのコマンドをそれぞれ別の端末で実行します。モデルのファイル名は手元のものに合わせてください。

```sh
llama-server --offline --host 127.0.0.1 --no-webui --jinja --reasoning off \
  --ctx-size 12288 --threads 3 --threads-batch 3 --parallel 1 --seed 7 --temp 0 \
  --port 18644 --model /path/to/Qwen3-0.6B-Q8_0.gguf --alias qwen3
```

```sh
llama-server --offline --host 127.0.0.1 --no-webui --jinja --reasoning off \
  --ctx-size 12288 --threads 3 --threads-batch 3 --parallel 1 --seed 7 --temp 0 \
  --port 18645 --model /path/to/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf --alias coder
```

```sh
python3 -S scripts/check_local_model.py dist/kiso.pyz --base http://127.0.0.1:18644/v1 --codec qwen
python3 -S scripts/check_model_switch.py dist/kiso.pyz
python3 -S scripts/check_model_switch.py dist/kiso.pyz --plan-mode
```

[切り替え試験](../scripts/check_model_switch.py)では、足し算を誤って引き算にしてある一時プロジェクトを作成します。最初のテストは `3 != 13` で失敗します。Kiso の同じプロセスで、以下の順序が成立しました。

| 段階 | 接続先 | 確認したこと |
| --- | --- | --- |
| 読み取り | Qwen3-0.6B、OpenAI Chat Completions 互換 | `Read` で `calc.py` の `return left - right` を取得 |
| 切り替え | JSON Lines の `set_model` | 切り替えの成功応答、2 回の結果の同一セッション ID、別々のモデル名 |
| 修正 | Qwen2.5-Coder-1.5B-Instruct、Anthropic Messages 互換 | 先の結果に基づき、再読せずに `Edit` で `return left + right` へ修正 |
| 検証 | Python 標準ライブラリ | 想定したファイル内容とバイト単位で照合した後だけテストを再実行し、正数と負数の 2 例が成功 |

`--plan-mode` の試験では、実装側を通常のモデル、読み取り側を `--plan-model` に選んで起動します。計画モードでの初期ツールが `Read` だけであることを検査し、ホストが `set_permission_mode` で計画を終了します。計画開始と実装復帰の 2 件の `model_switch`、読み取りと編集、修正結果も検査します。

モデルには `Read` と `Edit` のみを公開し、編集対象は `/calc.py` だけに限定しています。両方とも `toolFormat` は `qwen` です。既定の `native` では、呼び出しを通常テキストとして返すことがありました。また、簡単な完了メッセージを指定すると、作業せずそのメッセージだけを返す場合がありました。試験の判定には実行記録、ツールの成功、ファイル内容、テスト結果を使います。これはローカル互換サーバー同士の接続試験であり、各社の商用 API での動作保証はありません。

同じサーバーの `/v1/responses` でも試しました。過去のツール結果を使ったファイル削除後の再開、同じ会話内での Chat Completions から Responses への切り替え、下記の日本語の修正が成功しました。外部の OpenAI アカウントは使用していません。

```sh
python3 -S scripts/check_local_model.py dist/kiso.pyz \
  --backend responses --base http://127.0.0.1:18644/v1 --codec qwen
python3 -S scripts/check_model_switch.py dist/kiso.pyz \
  --editor-backend responses --editor-url http://127.0.0.1:18645/v1
python3 -S scripts/check_model_switch.py dist/kiso.pyz --single-task \
  --editor-backend responses --editor-url http://127.0.0.1:18645/v1
```

### 日本語の依頼を 1 モデルで解く

上で起動した 18645 番の Qwen2.5-Coder-1.5B-Instruct を OpenAI 互換モードで使います。2 つのモデルを切り替える試験とは独立した確認です。

```sh
python3 -S scripts/check_model_switch.py dist/kiso.pyz --single-task
```

入力した依頼は以下の通りです。ファイルの中の変数名や修正に必要なツール引数は伝えず、システム指示は既定のままにしました。

> calc.py の add(8, 5) が 13 でなく 3 になります。ファイルを読んでバグを修正してください。1行だけ変更し、結果を短く報告してください。

`--tool-format schema --tools Read,Edit --require-tools Read,Edit --allowed-tools 'Edit(/calc.py)' --permission-mode dontAsk` を指定すると、実行記録は `{"Read":1,"Edit":1}` になり、`return left - right` が `return left + right` に変わりました。変更後に期待したプログラムとバイト単位で一致したことを確認し、テストが成功しました。作業は一時ディレクトリ内で完結します。

この組み合わせでは `qwen` と `json` で同じ依頼をした初期の試験で、ツール呼び出しの例がコードブロックで出力され、ファイルが更新されませんでした。`schema` によって形式を制限しても、指定範囲が短すぎるなどの判断ミスは防げません。サーバー、チャットテンプレート、量子化、入力、対象プロジェクトが変わると結果は変わります。

### モデルにテスト実行まで依頼する

同じ 18645 番のサーバーを使い、POSIX 環境で次を実行します。

```sh
python3 -S scripts/check_model_switch.py dist/kiso.pyz --test-tool
```

`Read`、`Edit`、`Bash` の 3 ツールを公開し、すべてが成功することを必須にしました。編集先は `calc.py` に限定し、シェルには `python3 -I -S verify.py` だけを許可します。試験用の `verify.py` は、読み込んだファイルとテストが既知のバイト列と一致した場合だけ、別の一時ディレクトリへコピーして実行します。

> calc.py の add(8, 5) が 13 でなく 3 になります。Read で calc.py を読み、Edit で1行だけ修正し、最後に Bash で python3 -I -S verify.py を実行してテストを確認してください。

検証時にはモデルがこの順に 3 ツールを各 1 回呼び出しました。コマンドが返した正数・負数のテスト成功の記録と、検証スクリプトによるファイル内容の照合、別プロセスでの再試験を確認しています。

### Ollama で読み取り、切り替え、日本語の修正を試す

[Ollama v0.40.25](https://github.com/ollama/ollama/releases/tag/v0.40.25) の Linux CPU 版でも同じ GGUF を使いました。次は検証用の別サーバーを起動する例です。ターミナル A で実行します。`OLLAMA_MODELS` には検証用の空のディレクトリを指定してください。

```sh
export OLLAMA_HOST=127.0.0.1:18647 OLLAMA_NO_CLOUD=1
export OLLAMA_MODELS="$(mktemp -d)"
export OLLAMA_CONTEXT_LENGTH=12288 OLLAMA_NUM_PARALLEL=1
ollama serve
```

ターミナル B で GGUF へのパスを手元のものに替え、次を実行します。`kiso-reader` と `kiso-coder` はこの試験用に新規登録する名前です。`ollama create` は既存の同名モデルを上書きするので、検証用サーバーに接続していることを確認してください。

```sh
export OLLAMA_HOST=127.0.0.1:18647
spec=$(mktemp -d)
make_kiso_model() {
  printf 'FROM %s\nPARAMETER num_ctx 12288\nPARAMETER temperature 0\nPARAMETER seed 7\nPARAMETER num_thread 3\n' "$2" > "$spec/Modelfile"
  ollama create "$1" -f "$spec/Modelfile"
}
make_kiso_model kiso-reader /path/to/Qwen3-0.6B-Q8_0.gguf
make_kiso_model kiso-coder /path/to/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf
```

以下はソースのルートで実行します。`--codec` は検証用スクリプトで Kiso の `--tool-format` を指定する引数です。`--enforce` で各操作を `--require-tools` にも指定します。

```sh
python3 -S scripts/build.py
base=http://127.0.0.1:18647
python3 -S scripts/check_local_model.py dist/kiso.pyz --backend ollama \
  --base "$base" --model kiso-reader:latest --codec qwen
python3 -S scripts/check_local_model.py dist/kiso.pyz --backend ollama \
  --base "$base" --model kiso-reader:latest --codec schema --enforce
python3 -S scripts/check_model_switch.py dist/kiso.pyz \
  --reader-url "$base/v1" --reader kiso-reader:latest --reader-codec qwen \
  --editor-backend ollama --editor-url "$base" --editor kiso-coder:latest --editor-codec qwen
python3 -S scripts/check_model_switch.py dist/kiso.pyz --single-task \
  --editor-backend ollama --editor-url "$base" --editor kiso-coder:latest
python3 -S scripts/check_model_switch.py dist/kiso.pyz --test-tool \
  --editor-backend ollama --editor-url "$base" --editor kiso-coder:latest
```

- Qwen3 は `qwen` と `schema --enforce` で、ファイル読み取り、指定先への 6 バイトの書き込み、別バックエンドからの再開に成功しました。`native` ではツールの JSON が本文に出ることがあり、`schema` だけではファイルを読まずに色を推測して失敗することがありました。
- 同じ Ollama の OpenAI 互換 API で Qwen3 に読み取らせ、ネイティブ API の Qwen2.5-Coder に切り替えて、同じセッションで修正できました。切り替え先に既存のツール結果が渡っています。
- Qwen2.5-Coder 単独の日本語修正では、`schema` と `--require-tools Read,Edit` を使って上と同じ 1 行を直し、テストが通りました。サーバーがプロパティをソートする場合にもツール名を先に生成できるよう、`schema` の内部形式では `name` と `parameters` を使います。

終了時にはターミナル A で Ctrl+C を押します。実験用のローカルモデルと推論サーバーは Kiso の配布物には含まれません。
