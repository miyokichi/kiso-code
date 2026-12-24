# Python SDK と自動化

[操作ガイド](GUIDE.md) · [モデルの設定](MODELS.md) · [検証](TESTING.md) · [安全な運用](../SECURITY.md)

| 目的 | 選択 |
| --- | --- |
| Python でモデルやツールを差し替える | `from kiso import Agent, AsyncAgent` |
| 型付きのメッセージや既存の Agent SDK 風コードを使う | `from kiso.agent_sdk import ClaudeSDKClient, ClaudeAgentOptions` |
| 別プロセス、他言語、CI から使う | `kiso -p --output-format json`、または双方向の `stream-json` |

上記はすべて Python 3.11 以降の標準ライブラリで利用できます。`uv sync --locked` 後に `uv run python examples/offline_sdk.py` で実行できます。wheel をインストールするか、ソースのルートを Python のモジュール検索パスに含める方法も使えます。

`Config.load(".")` と `ClaudeAgentOptions(cwd=".")` は[プロジェクトの .env](MODELS.md#env-からの認証) を参照します。`env_file=False` で無効化でき、`env_file="別のパス"` でファイルを指定できます。`ClaudeAgentOptions(env={...})` で渡した認証情報が優先されます。プロセスの `os.environ` は変更しません。

```sh
PYTHONPATH=. python3 -S examples/offline_sdk.py
PYTHONPATH=. python3 -S examples/custom_provider.py
PYTHONPATH=. python3 -S examples/async_sdk.py
```

## 同期 API

ディレクトリを選び、接続設定、権限、実行上限を明示します。以下の例は外部通信なしで動きます。

```python
from kiso import Agent, Config, Options, Policy

cfg = Config.load(".", bare=True)
policy = Policy(cfg, tools="Read,Glob,Grep", mode="dontAsk")
with Agent(
    cfg,
    route=cfg.route(backend="demo"),
    options=Options(persist=False, max_turns=5),
    policy=policy,
) as session:
    result = session.query("ファイルを列挙して", read_only=True)
    if result.is_error:
        raise RuntimeError(result.result)
    print(result.result)
    print(session.engine.context())
    print(session.switch_model("ollama:qwen3:8b").name)
```

- `Agent.query(prompt, *, media=None, manual=True, workflow=None, read_only=False)` は 1 件の依頼を最後まで実行します。戻り値は [Result](../kiso/types.py) です。`.public()` で JSON にできる辞書になります。`query(prompt, **kwargs)` は 1 回用の関数です。
- `manual=False` は `@ファイル`、手動のスキル、MCP プロンプトの展開を抑えます。外部入力ではこれを推奨します。`read_only=True` はその依頼と子をレビュー用のツールに制限します。設定済みフックの停止や通信の禁止は別途必要です。
- `media=[Media("image/png", base64文字列)]` で添付できます。`workflow={"steps":[{"agent":"Explore","prompt":"..."}]}` で事前に依頼を分担できます。`Agent` と `Workflow` の権限を確認してください。
- `emit(event)` は辞書のイベントを受け取ります。`approve(name, args, context)` では明示的な `True` か `{"behavior":"allow"}` で許可します。`context` には理由、ツール呼び出し ID、編集差分などが入ります。`ask(questions)` はヘッダーまたは質問文をキーとする辞書を返します。複数選択の値は文字列の配列です。
- `session.interrupt()` は処理中の依頼を中断します。自作のブロッキング関数や外部サーバーで既に受理された処理はキャンセルできない場合があります。
- `session.switch_model("openai:tiny", literal=True)` は現在の接続先にある `openai:tiny` という ID を選びます。別名の展開や接続先の変更は行いません。非同期版でも使えます。JSON Lines では `set_model` の `request` 内で `"literal":true` を指定します。
- 永続化の既定は有効です。`session.sid` を控え、`Agent(cfg, resume=sid)` で再開します。`fork=True` で複製します。`session.rewind(dry_run=True)` は復元候補、`session.rewind(conversation=False)` はファイルだけを復元します。Python では実行側でユーザー確認を行ってください。
- `session.diff()` は会話内の編集差分、`session.diff(checkpoint=12)` は特定の依頼の差分を辞書で返します。非同期では `await session.diff()` を使います。`files` 内の各要素に `path`、`state`、`edits`、`added`、`removed`、`diff` が入ります。`state` が `unavailable` の場合、他の変更などで確定できない差分を除外しています。[比較範囲と制限](GUIDE.md#git-を使わずに変更を比較する)も参照してください。
- 1 会話あたり同時に 1 件の依頼を扱えます。終了時は `with` または `close()` を使い、子プロセスと DB 接続を片付けます。

[examples/offline_sdk.py](../examples/offline_sdk.py) は固定応答で実際に編集、接続先変更、ファイル復元を行うサンプルです。

### コードと会話の検索

以下は `Agent` のメソッドです。`AsyncAgent` では同じシグネチャで `await` を付けます。これらの操作にモデルの呼び出しはありません。

| 呼び出し | 戻り値 |
| --- | --- |
| `session.project_map("名前", limit=60)` | `items` にパス、定義名、開始・終了行、`reference` を格納。`limited` が真なら一部のファイルや定義を省略 |
| `session.preview_file("src/app.py", 3, 8)` | `text` に行番号付きの抜粋、`lines` に総行数、`tokens` に概算、`reference` に入力用の文字列。終了行を省くと最大 20 行 |
| `session.search_history("語句", current_only=True, limit=30)` | `matches` に会話 ID と発言の抜粋。`current_only` の既定値は `False`。会話を一つだけ公開するアプリでは `True` を指定 |
| `session.undo_file("src/app.py")` | `reason`、`diff`、`delete`、確認時点の `revision`。既定はプレビュー |

ホスト側で対象と差分を表示し、明示的な承認を受けた後に `session.undo_file(path, dry_run=False, revision=plan["revision"])` で適用します。`delete` が真なら、この会話で新規作成したファイルが削除されます。`Options(disable_file_mentions=True)` で入力の `@` 参照を文字列として扱えます。[対象範囲と上限](NAVIGATION.md) も参照してください。

### 検証とモデルの指定

同期 API の `Options` には次の項目を渡せます。設定例の `reader` と `coder` は登録済みのプロファイルを想定しています。

```python
from kiso import Options

options = Options(
    routing={"research": "reader", "implementation": "coder"},
    history_policy="ask",
    tuning="auto",
    verify=True,
    verify_command="python -m unittest discover",
    fix_attempts=2,
)
```

`Agent.query("/verify")` はユーザー操作として検査だけを実行し、`Agent.query("/verify --fix")` は失敗した場合に修正します。`verify_command` だけを指定しても通常の依頼の後で検査します。Shell の実行には通常の Bash 権限が必要です。`result.verification` は未指定時に `None`、検証時に `status`、`attempts` などを持つ辞書です。`result.is_error` と両方確認してください。終了コードは各試行の `exit_code` に入ります。

`Options.routing` は空が既定です。外部の宛先が変わると `approve` に `ShareHistory` の確認が渡ります。確認に応答できない場合、既定ではその送信を拒否します。SDK に直接渡した独自のプロバイダーには自動振り分けや既定の API 固有の指示を適用しません。`kiso.agent_sdk` では `extra_args` に対応する CLI 名を指定できます。

## 自作のモデルとツール

独自モデルには `complete(request, delta) -> Reply` を持つオブジェクトを渡せます。[実行できる完全な例](../examples/custom_provider.py) では、手元の模擬モデルが自作の `Double` ツールを呼び、結果の `42` を受け取ります。別の接続先に移ってから、同じ履歴を保持して戻ることもできます。

```python
from kiso import Call, Reply

class LocalAdapter:
    def complete(self, request, delta):
        last = request.messages[-1]
        if last.role == "user":
            return Reply(calls=[Call("Double", {"n": 21})], stop="tool_use")
        if last.error:
            return Reply(text="ツールを実行できませんでした")
        delta(last.text)
        return Reply(text=last.text)
```

1. `Request` の `system`、`messages`、`tools`、`max_tokens`、`effort` を接続先の形式へ変換します。`Message.role` は `user`、`assistant`、`tool` です。ツール結果の `call_id` を対応する `Call.id` に結び付けます。
2. テキストは `delta(fragment)` に渡し、最終的な全文を `Reply.text` にも入れます。ツールを呼ぶときは辞書の引数を持つ `Call` を返します。実行は Kiso の許可と履歴処理を通してください。
3. `Usage` には通常入力、出力、キャッシュ読み出し、書き込みのトークン数を分離して渡します。報告がない場合は概算します。再試行可能な障害には `kiso.providers.ProviderError` の `transient=True` を使えます。自作プロバイダー側で HTTP のタイムアウト等を管理してください。
4. `Agent(cfg, route=route, provider=LocalAdapter())` で開始し、`switch_provider(route, provider)` で接続オブジェクトを交換します。履歴と権限は同じです。接続オブジェクトは DB に保存しません。自作の `Route("custom", "example")` を使った履歴を別プロセスで再開するときは、同じ `route` と `provider` を明示的に渡します。
5. ツールの登録には `@tool("名前", "説明", JSONスキーマ)` と `register(session, 関数)`、または `session.register_tool(Tool(...), callback)` を使います。戻り値は文字列、JSON にできるオブジェクト、または `Output(text, error=..., media=..., details=...)` です。
6. 同じプロバイダーで並列の子を実行すると `complete` が複数スレッドから呼ばれます。クライアント、コールバック、ログをスレッドセーフにしてください。自作コールバックは同一プロセスで動くため、信頼したものだけ登録します。

## 非同期 API

```python
import asyncio
from kiso import AsyncAgent, Config, Options, Policy

async def main():
    cfg = Config.load(".", bare=True)
    async with AsyncAgent(
        cfg,
        route=cfg.route(backend="demo"),
        policy=Policy(cfg, tools="Glob"),
        options=Options(persist=False),
    ) as session:
        async for event in session.stream("一覧", manual=False, read_only=True):
            if event["type"] == "result":
                print(event["result"])
        await session.switch_model("demo:second")
        print((await session.query("もう一度")).model)

asyncio.run(main())
```

`AsyncAgent` は同期エンジンをワーカースレッドから呼びます。`approve_async` と `ask_async` は呼び出し元のイベントループで実行されます。`session.session` から内側の `Agent` にアクセスできます。`query_stream(...)` は 1 回分の非同期イテレーターです。

`result` を受け取った時点で、そのイテレーターを保持したまま次のモデルに切り替えられます。処理中のモデル切り替えや次の依頼は直前の処理が終わるまで待ちます。承認や質問への応答の中で次の処理を待つと現在の処理が終了できないため、まず応答を返してください。途中で受信をやめる場合は、`contextlib.aclosing` または `await stream.aclose()` でストリームを閉じてください。実行中の依頼には中断を要求します。順番待ちのストリームを閉じても他の依頼には影響しません。

## Agent SDK 風の型付き API

`kiso.agent_sdk` は Python から同一プロセスで使える独自の部分互換レイヤーです。公式パッケージをインストールする必要はありません。

```python
import asyncio
from kiso.agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

async def run():
    opts = ClaudeAgentOptions(
        backend="demo", tools=[], persist=False, extra_args={"bare": None}
    )
    async with ClaudeSDKClient(opts) as client:
        for model in ("demo:one", "demo:two", None):
            await client.set_model(model)
            await client.query("この会話で使っているモデルを確認")
            async for msg in client.receive_response():
                if isinstance(msg, ResultMessage):
                    print(msg.session_id, msg.model, msg.result)

asyncio.run(run())
```

- 単発の `async for message in query(prompt=..., options=...)`、連続した `ClaudeSDKClient.query` と `receive_response`、入力の非同期イテレーターに対応します。`receive_messages` はターンをまたいで受信します。
- `SystemMessage`、`AssistantMessage`、`UserMessage`、`StreamEvent`、`ResultMessage`、`TextBlock`、`ToolUseBlock`、`ToolResultBlock` 等は [models.py](../kiso/agent_sdk/models.py) にあります。フィールドと型を移行前に確認してください。
- `ClaudeAgentOptions(extra_args={"verify-command": "python -m unittest discover", "fix-attempts": 0})` のように検証を設定できます。`ResultMessage.verification` にはステータス、終了コード、試行履歴が入ります。検証を依頼していない場合は `None` です。検証用の Bash 権限は別に設定してください。ハーネス自身が報告する `AssistantMessage` とモデル呼び出しなしで完了した検証の `ResultMessage` には、`model` に `kiso:verification` が入ります。
- `set_model(None)` で開始時の接続に戻ります。`set_permission_mode`、`interrupt`、`get_context_usage`、`get_server_info`、`get_mcp_status`、`stop_task`、`rewind_files` 等を提供します。`rewind_files` はユーザーメッセージの UUID を受け取ります。
- `await client.query("依頼")` はその依頼を順番待ちに入れます。結果を受け取る前に `await client.set_model("別のモデル")` を続けて呼んでも、先の依頼は先に選んでいたモデルで実行します。非同期イテレーターが入力を待つ間にもモデルを変更できます。承認やツールのコールバックの中では変更せず、処理の区切りで行います。
- `toggle_mcp_server("名前", False)` と `reconnect_mcp_server("名前")` は外部 MCP とインプロセスの両方に使えます。`--safe-mode`、`restricted=True` ではインプロセス MCP も無効です。
- `can_use_tool(name, args, context)` は `PermissionResultAllow(updated_input=args)` や `PermissionResultDeny(message=...)` を返せます。`HookMatcher` に Python コールバックを登録できます。`updated_permissions` による永続的な許可変更はサポートしません。
- `@tool` と `create_sdk_mcp_server` で非同期のインプロセスツールも作れます。[examples/async_sdk.py](../examples/async_sdk.py) を参照してください。独自の CLI トランスポートは受け付けません。
- `list_sessions`、`get_session_info`、`get_session_messages`、`rename_session`、`tag_session`、`fork_session` は Kiso のローカル DB が対象です。公式製品の履歴ディレクトリを読み書きしません。

### 公式の Python クライアントを接続した試験

検証用に別途 `claude-agent-sdk==0.2.204` を用意し、実行ファイルの `cli_path` に Kiso の `kiso.pyz` を明示して [試験スクリプト](../scripts/check_agent_sdk.py) を実行しました。POSIX では `chmod +x kiso.pyz` が必要です。公式クライアントが探すほかの CLI に依存しないテストです。

```sh
python3 scripts/check_agent_sdk.py dist/kiso.pyz
```

単発クエリ、ツール呼び出し、部分出力、複数ターン、モデル切り替えとリセット、モード変更、ホスト側の編集承認、メッセージ ID からのファイル復元、`PreToolUse` による拒否、MCP の無効化・再接続・加算ツール呼び出しを試しました。モデルは `--demo` と `--script` です。

実モデルで確認するには、[llama.cpp による切り替え試験](MODELS.md#会話中に-api-と実モデルを両方変える)のサーバー 2 個を起動し、`python3 scripts/check_agent_sdk.py dist/kiso.pyz --live-switch` を実行します。検証時は公式クライアントから `reader:qwen3` でファイルを読み、`await client.set_model("editor")` で `editor:coder` に切り替えました。Python 側の `can_use_tool` で 1 回分の正確な編集だけを許可し、同じセッション ID のまま修正とテストが完了しました。接続先はループバックの 18644 番と 18645 番に固定しています。

**公式クライアントからバージョンに関する警告が出ます。** Kiso は独自のバージョンを返します。公式 CLI のバージョン番号や認証状態を名乗りません。確認したのは上記のクライアント版と操作に限られます。将来の SDK 更新、公式 CLI 専用のコントロール、クラウド連携には互換性を保証できません。

### 公式の TypeScript クライアントを接続した試験

Node.js 24.22.3 と `@anthropic-ai/claude-agent-sdk@0.3.357` でも動作を確認しました。試験用パッケージは Kiso の実行に不要です。以下は POSIX でソースのルートから試す手順です。npm の取得先には空の一時フォルダーを指定します。

```sh
python3 -S scripts/build.py
chmod +x dist/kiso.pyz
sdk_dir="$(mktemp -d)"
npm install --prefix "$sdk_dir" --ignore-scripts --omit=optional @anthropic-ai/claude-agent-sdk@0.3.357 zod
node scripts/check_typescript.mjs dist/kiso.pyz "$sdk_dir"
```

既に SDK が入った Node.js のプロジェクトでは、以下のように実行ファイルを明示します。`extraArgs` の `demo` はモデルを呼ばずに一覧取得を試すオプションです。実モデルを使う場合は `demo` を外し、例えば `model: "ollama:qwen3:8b"` を `options` に追加し、対応する推論サーバーを先に起動します。

```js
import { query } from "@anthropic-ai/claude-agent-sdk";

const session = query({
  prompt: "ファイル一覧",
  options: {
    pathToClaudeCodeExecutable: "/absolute/path/kiso.pyz",
    extraArgs: { bare: null, demo: null },
    persistSession: false,
    settingSources: [],
  },
});
try {
  for await (const message of session) {
    if (message.type === "result") console.log(message);
  }
} finally {
  session.close();
}
```

[接続試験](../scripts/check_typescript.mjs)は単発と連続のクエリ、ストリーム、モデルの変更とリセット、使用量、ファイル閲覧、編集承認、復元のプレビューと実行、フックの拒否、拡張の再読み込み、ホスト内 MCP の追加・削除、JSON 出力の修正を検査します。起動時に設定とローカルプラグイン、標準入出力型 MCP を同時に標準入力で渡す試験も含みます。サービス側のアカウント、課金、リモート接続や他バージョンのクライアントは対象外です。

## 1 回の実行と構造化出力

`--require-tools Read,Edit`、Python の `Options(required_tools=["Read", "Edit"])` または `ClaudeAgentOptions(required_tools=["Read", "Edit"])` で、依頼ごとに必要なツールの成功を検査できます。`tool_successes` にメインの処理で成功したツール名と回数が入ります。過去の依頼、別のサブエージェントでの実行、出力に書かれただけの例は対象外です。指定した名前がすべて成功しなければ `is_error` が真になります。ツールの追加や許可の変更はしません。

未実行のツールがあり、拒否等もないときは、必要に応じて 1 回だけ実行を促します。ターン数と予算の上限は維持します。要件を満たさず終了した場合のエラーは `error_required_tools` です。他のエラーや上限に先に到達した場合はそちらが優先されます。ツールの成功は目的の達成まで保証しません。ファイルの中身やテスト結果も調べてください。

同じツールで引数とエラーが同一の失敗が既定で 3 回続くと、`error_repeated_tool_failure` で停止します。設定ファイルでは `repeatErrorLimit`、Python では `Options(repeat_error_limit=3)` で変更できます。0 でこの条件だけ無効化できます。

```sh
kiso --demo --bare --no-session-persistence -p --output-format json '一覧'
printf '%s\n' 'この文章を要約して' | kiso -p --backend ollama --tools ''
```

`-p` は通常、標準入力のテキストを位置引数の依頼に追記します。入力元がパイプなら EOF まで読みます。ログと組み合わせる場合はシークレットを取り除いてください。

| 出力 | 内容 |
| --- | --- |
| `text` | 最終回答。エラーや詳細ログは標準エラーへ |
| `json` | 結果の JSON オブジェクト 1 個 |
| `stream-json` | UTF-8 の JSON Lines。1 行 1 イベント。各行ごとにフラッシュ |

通常の終了コードは成功 0、実行エラー 1、引数や初期化の問題 2、中断 130 です。ツールのエラーを受けてモデルが別の方法で完了する場合があります。`is_error` だけでなく `permission_denials`、個別の `tool_result.is_error`、検査対象のファイルやテスト結果を確認してください。

`--json-schema FILE` は最終回答を JSON として読み、Python 側で検証します。[レビュー用スキーマ](../examples/review.schema.json) を参考にしてください。`type`、`required`、`properties`、`additionalProperties`、配列、数値境界、`enum`、`const`、`pattern`、`anyOf`、`oneOf`、`allOf`、`not`、ローカルの `$ref` 等をサポートします。対応外のキーワードはエラーです。正規表現は時間制限付きの別プロセスで評価します。標準の検証再試行は 2 回で、追加のモデル呼び出しとして計上されます。結果の `structured_output` を参照してください。

## 双方向の JSON Lines

**標準入力の制御メッセージは信頼したホストだけが送信してください。** MCP のプロセス起動、プラグインの読み込み、モデルやアクセス範囲の変更も可能です。外部の文章を処理するときは `-p --input-format text --bare --restricted --disable-slash-commands --tools ''` を使う方法があります。モデルへの入力送信は別途発生します。

以下は 1 プロセスに 2 回の質問と 1 回のモデル変更を流す例です。外部サービスには送信しません。

```sh
kiso --bare --demo --no-session-persistence --tools '' -p \
  --input-format stream-json --output-format stream-json \
  --replay-user-messages --include-partial-messages <<'END'
{"type":"user","message":{"role":"user","content":"first"}}
{"type":"control_request","request_id":"m1","request":{"subtype":"set_model","model":"demo:second"}}
{"type":"user","message":{"role":"user","content":[{"type":"text","text":"second"}]}}
END
```

`type: user` の `message.content` は文字列またはブロック配列です。対応するブロックは `text`、`image`、`document`。添付の `source` には `type: base64`、`media_type`、`data` を使います。Base64 文字列の上限は 1 ブロック 12,000,000 文字です。

| イベント | 主な情報 |
| --- | --- |
| `system` | 初期化、使用モデル、ツール、権限、警告、要約の境界など |
| `assistant` | 完成したテキスト、ツール呼び出しと ID |
| `user` | ツール結果。`--replay-user-messages` で依頼文も出力 |
| `stream_event` | `--include-partial-messages` で生成断片も出力。完成した本文と二重に連結しないでください |
| `tool_progress` | 開始・完了・エラー、呼び出し ID、時間、編集差分など |
| `control_request`、`control_response` | リクエスト ID を対応させる双方向の制御 |
| `result` | 1 件の最終結果、セッション ID、費用、ツールの拒否、利用量、構造化出力 |
| `prompt_suggestion` | `-p --output-format stream-json --verbose --prompt-suggestions` の場合だけ。追加の推論を使い、結果の後に提案が出ることがあります |

`--include-hook-events` でフックのイベントを、`--forward-subagent-text` で子の本文も出力します。子と親の区別には `parent_tool_use_id` を使います。`control_request` の `request.subtype` は `initialize`、`interrupt`、`set_model`、`set_permission_mode`、`mcp_status`、`mcp_toggle`、`mcp_reconnect`、`stop_task`、`register_repo_root`、`get_context_usage`、`rewind_files` 等を受け付けます。正確な入力は [StreamHost](../kiso/io.py) と [CLI テスト](../tests/test_cli.py) で確認できます。

### 起動時の設定と制御

`--await-initialize` を付けると最初の 1 行に `initialize` を要求します。`--initialize-fields=settings` も付けると、ホストが渡す設定をセッションの作成前に読みます。`--settings` とは併用できません。初期化に失敗したら後続メッセージは実行しません。次の例では最初の依頼から `Glob` を禁止します。

```sh
kiso --bare --demo --no-session-persistence -p \
  --input-format stream-json --output-format stream-json \
  --await-initialize --initialize-fields=settings <<'END'
{"type":"control_request","request_id":"boot","request":{"subtype":"initialize","settings":{"permissions":{"deny":["Glob"]}}}}
{"type":"user","content":"一覧"}
END
```

| 制御 | 動作と制限 |
| --- | --- |
| `initialize` | `settings`、`mcpServers`、`plugins` の起動時読み込みは上記の明示指定が必要です。`settings_applied`、`mcp_servers_applied`、`plugins_applied` は渡された設定を取り込んだことを示します。接続の成否は別に `mcp_status` で確認します |
| `mcp_set_servers` | ホスト側で動く SDK サーバーと、この操作で追加したサーバーを入れ替えます。設定ファイル、プラグイン、起動時に指定した外部サーバーは保持し、同名の置き換えも拒否します |
| `mcp_read_resource` | 接続済みサーバーの `ui://` に限定し、`ReadMcpResourceTool` の許可を確認します。受け取った HTML 等をそのまま実行しないでください |
| `read_file` | `Read` が使え、確認なしで読める通常ファイルだけを対象にします。`max_bytes` は既定 100 万、上限 1000 万バイト。`encoding` は `utf-8` または `base64`。閲覧だけでは編集前の読み取り記録を更新しません |
| `seed_read_state` | 以前の読み取りが確認できるファイルの `path`、更新時刻をミリ秒に切り捨てた `mtime` を渡します。時刻が一致する場合のみ現在の内容を記録し、編集直前に再照合します |
| `rewind_files` | `user_message_id` に対応する変更を復元します。まず `dry_run: true` で対象を確認してください。シェルや外部サービスの操作は復元できません |
| `reload_plugins` | ローカルの `add_plugins` と、MCP の構成や LSP の有無が変わる場合に反映を保留する `hold_on_cache_impact` を受け付けます。`skipMcpDiscovery: true` または CLI の `--plugin-dir-no-mcp DIR` はそのプラグインの MCP 定義だけを除外し、フック等は有効です |
| `reload_skills`、`reload_output_styles` | ユーザーとプロジェクトの文書を再走査します。プラグイン内の変更は `reload_plugins` で取り込みます |

詳細と失敗例は [制御のテスト](../tests/test_sdk_controls.py)にあります。対応外の制御はエラーにします。初期化オブジェクトにあるすべての任意フィールドを解釈するわけではありません。公式サービス固有の権限や制限を引き継ぐ場合は、対応範囲を個別に確認してください。

### ホスト側でツールを承認する

`--input-format stream-json --output-format stream-json --permission-prompt-tool stdio` を指定し、標準入力を開いたままホストアプリから応答します。ツールが確認を求めると、たとえば次の形の要求が届きます。

```json
{
  "type": "control_request",
  "request_id": "r1",
  "request": {
    "subtype": "can_use_tool",
    "tool_name": "Write",
    "input": {"file_path": "out.txt", "content": "ok"},
    "tool_use_id": "call_1",
    "description": "Approval required"
  }
}
```

内容を表示して人の判断を受け取り、同じ `request_id` に応答します。以下は拒否の例です。実際の通信では 1 行にして改行で区切ります。

```json
{
  "type": "control_response",
  "response": {
    "subtype": "success",
    "request_id": "r1",
    "response": {"behavior": "deny", "message": "書き込み不可"}
  }
}
```

許可は `{"behavior":"allow"}`、入力差し替えには `updatedInput` を付けます。更新後のツール入力も検査します。ホストからのフックには `hook_callback`、SDK が提供する MCP サーバーには `mcp_message` の要求が届きます。入力を閉じると保留中の確認を承認できません。`interrupt` は応答待ちでも処理します。

制御用の標準入力には、モデル出力や外部のユーザー入力を無加工で接続しないでください。送信側はモデルや作業ディレクトリを変更できる信頼済みプログラムとして扱います。第三者向けのネットワークサーバーとして公開するプロトコルではありません。
