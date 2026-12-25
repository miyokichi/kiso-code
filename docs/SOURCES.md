# 調査資料と再現方法

調査日 2026 年 12 月 23 日 UTC。Claude Code の公開インターフェースと、各モデルの公開 API を基に、必要な状態と処理を Python で設計しました。公式製品のバイナリ、内部プロンプト、サーバー側の処理、契約機能の実装は同梱していません。クラウド機能には、利用者が管理するマシンで動く別の方式を採用したものがあります。

[対応範囲](COMPATIBILITY.md) · [名称の照合結果](REFERENCE.md) · [Kiso の早見表](COMMANDS.md) · [検証方法](TESTING.md)

[名前と検証情報のスナップショット](reference.json)に、取得した全文のバイト数、SHA-256、抽出した名称を記録しています。

## ブラウザに同梱する Markdown パーサー

[Marked 18.4.4](https://www.npmjs.com/package/marked/v/18.4.4) の `package/lib/marked.umd.js` と [ライセンス](../kiso/ui/MARKED-LICENSE.txt) を同梱しています。2026 年 12 月 25 日 UTC に npm の配布アーカイブの整合性と同梱ファイルを照合しました。Markdown のトークン分割に使用し、HTML のレンダリングは Kiso 側で行います。実行時に npm や CDN への接続はありません。

| 対象 | 検証値 |
| --- | --- |
| `marked-18.4.4.tgz` | `sha512-ckL5Z3LCJOwBqkBvc8CyXeLTQEuudO3UPs7aqAt//ffRQX8vsX/T5aIHmyl4ppMXUwQbZCRzGCQVtlYRgPbGkA==` |
| [marked.umd.js](../kiso/ui/marked.umd.js) | `SHA-256 0ed2fd79984286a663bb6e8f0b049bf0b2013cbc1a8c577c00e219d60903571c` |

更新や再照合の際は、ソース外の一時ディレクトリで `npm pack marked@18.4.4 --ignore-scripts` を実行し、`npm view marked@18.4.4 dist.integrity`、ライセンス、`package/lib/marked.umd.js` の内容を確認します。配布物を更新する場合はブラウザとパッケージの [検査](TESTING.md) も実行します。

## 日常操作の調査

2026 年 12 月 24 日 UTC に次の公開資料を追加で調べました。[0.3.0 の操作例](NAVIGATION.md) で動作を確認できます。参照したツールのコードを組み込まず、標準ライブラリと既存のファイル権限・会話ログを使って実装しています。

| 参考にした操作 | Kiso に取り入れた点 |
| --- | --- |
| [Aider の repository map](https://github.com/Aider-AI/aider/blob/main/aider/website/docs/repomap.md) | ファイルと主な定義をまとめて探せるようにしました。一覧はローカルで表示し、選んだ範囲を下書きに入れます。依存グラフによる順位付けや毎回の自動送信は行いません。 |
| [GitHub のコード行へのリンク](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-a-permanent-link-to-a-code-snippet) | `#L7-L21` の表記をローカルの `@` 添付に使います。送信時に作業中のファイルを読み直すため、コミットに固定されたリンクとは動作が異なります。 |
| [Claude Code のファイル参照](https://code.claude.com/docs/en/common-workflows) | `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1` と Kiso の明示的な無効化オプションを用意しました。Kiso の自動添付時は `Read` 用の事前フックを通します。 |
| [Gemini CLI の会話選択と内容検索](https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/session-management.md) | 発言を探して同じプロジェクト内の会話を再開できます。既存の SQLite から必要な本文を取得し、検索用のコピーを保存しません。 |
| [VS Code の編集内容の確認](https://code.visualstudio.com/docs/copilot/chat/review-code-edits)・[Claude Code のチェックポイント](https://code.claude.com/docs/en/checkpointing) | 依頼単位で戻す機能に、ファイル単位の取り消しを追加しました。既存の編集記録と現在の内容を照合し、確認後にも再検査します。 |

## 公開資料の確認範囲

- [公式の資料索引](https://code.claude.com/docs/llms.txt)と[全文配布ファイル](https://code.claude.com/docs/llms-full.txt)を取得しました。全文は 11,955,613 バイトで、`Source: https://code.claude.com/docs/en/` で始まる見出しが 242 件ありました。章ごとに分け、CLI、権限、ツール、ライフサイクル、SDK、拡張ポイントを中心に照合しました。すべての記述を実機で追試したわけではありません。
- [公式変更履歴](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)は確認時点で先頭のバージョン見出しが `2.1.357`、取得したファイルの Git blob ID が `9b17a2540a9354f782ae746d528c4bf2b30fda94` でした。Kiso の版番号とは別です。
- [公式 Python SDK](https://pypi.org/project/claude-agent-sdk/0.2.204/) は検証時だけ別ディレクトリに導入し、`cli_path` に Kiso の単体版を指定しました。制御メッセージの仕様を確認し、実際のクライアントがメッセージを処理できるところまで試しています。クライアントの検証範囲は [SDK.md](SDK.md) を参照してください。
- [TypeScript Agent SDK の仕様](https://code.claude.com/docs/en/agent-sdk/typescript)と[公開パッケージ 0.3.357](https://www.npmjs.com/package/@anthropic-ai/claude-agent-sdk/v/0.3.357)の型定義から、制御メッセージ、起動時の設定、MCP、復元の仕様を確認しました。`pathToClaudeCodeExecutable` には Kiso を指定し、[クライアントの接続試験](../scripts/check_typescript.mjs)を実施しました。

### 調べたいことから参照する

| 領域 | 主な公式資料 | Kiso 側で確認するファイル |
| --- | --- | --- |
| エージェントの基本構造 | [実行ループ](https://code.claude.com/docs/en/how-claude-code-works) · [機能一覧](https://code.claude.com/docs/en/features-overview) · [提供条件](https://code.claude.com/docs/en/feature-availability) | `agent.py`、`engine.py`、`tools.py` |
| 端末操作 | [CLI オプション](https://code.claude.com/docs/en/cli-reference) · [コマンド一覧](https://code.claude.com/docs/en/commands) · [対話モード](https://code.claude.com/docs/en/interactive-mode) · [全画面](https://code.claude.com/docs/en/fullscreen) · [キー設定](https://code.claude.com/docs/en/keybindings) · [非対話実行](https://code.claude.com/docs/en/headless) | `cli.py`、`commands.py`、`io.py`、`tui.py`、`picker.py`、`keybindings.py`、`diffs.py` |
| モデルと費用 | [モデル設定](https://code.claude.com/docs/en/model-config) · [コスト](https://code.claude.com/docs/en/costs) · [使用量](https://code.claude.com/docs/en/monitoring-usage) | `config.py`、`engine.py`、`providers/` |
| ツールと権限 | [ツール仕様](https://code.claude.com/docs/en/tools-reference) · [許可規則](https://code.claude.com/docs/en/permissions) · [権限モード](https://code.claude.com/docs/en/permission-modes) · [サンドボックス](https://code.claude.com/docs/en/sandboxing) | `catalog.py`、`permissions.py`、`jobs.py` |
| 設定と永続化 | [設定項目](https://code.claude.com/docs/en/settings-reference) · [メモリ](https://code.claude.com/docs/en/memory) · [会話](https://code.claude.com/docs/en/sessions) · [チェックポイント](https://code.claude.com/docs/en/checkpointing) | `storage.py`、`memory.py`、`config.py`、`files.py` |
| 拡張 | [フック](https://code.claude.com/docs/en/hooks) · [スキル](https://code.claude.com/docs/en/skills) · [プラグイン](https://code.claude.com/docs/en/plugins/manifest-reference) · [マーケットプレイス](https://code.claude.com/docs/en/plugins/marketplace-reference) · [コード補助](https://code.claude.com/docs/en/plugins/code-intelligence) | `hooks.py`、`extensions.py`、`markdown.py`、`marketplace.py`、`lsp.py` |
| MCP と通信 | [MCP](https://code.claude.com/docs/en/mcp) · [チャンネル](https://code.claude.com/docs/en/channels-reference) · [MCP 2025-11-25 トランスポート](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) | `mcp.py`、`mcp_server.py`、`rpc.py` |
| 作業の分担 | [サブエージェント](https://code.claude.com/docs/en/sub-agents) · [チーム](https://code.claude.com/docs/en/agent-teams) · [ワークフロー](https://code.claude.com/docs/en/workflows) · [作業ツリー](https://code.claude.com/docs/en/worktrees) · [エージェント一覧](https://code.claude.com/docs/en/agent-view) | `team.py`、`tasks.py`、`git.py`、`workers.py` |
| 定期処理と遠隔操作 | [セッション内のタイマー](https://code.claude.com/docs/en/scheduled-tasks) · [クラウドの定期処理](https://code.claude.com/docs/en/routines) · [遠隔操作](https://code.claude.com/docs/en/remote-control) · [自己管理環境](https://code.claude.com/docs/en/self-hosted-environments-configuration) | `schedule.py`、`server.py`、`relay.py` |
| 組み込み | [Python SDK](https://code.claude.com/docs/en/agent-sdk/python) · [ストリーム](https://code.claude.com/docs/en/agent-sdk/streaming-output) · [カスタムツール](https://code.claude.com/docs/en/agent-sdk/custom-tools) · [ユーザー入力](https://code.claude.com/docs/en/agent-sdk/user-input) · [構造化出力](https://code.claude.com/docs/en/agent-sdk/structured-outputs) | `sdk.py`、`agent_sdk/`、`schema.py`、`io.py` |

### PR と CI の連携

[Claude Code の /ship](https://code.claude.com/docs/en/ship-command) を参照し、PR のコメントや CI の状態を確認して次の操作を承認する部分を [codehost.py](../kiso/codehost.py) で実装しました。サービスごとに操作の単位や必要な権限が異なります。[対象の固定方法と操作表](GUIDE.md#pr-のコメントと-ci)を参照してください。

- GitHub は [gh pr view](https://cli.github.com/manual/gh_pr_view)、[通常のコメント](https://docs.github.com/en/rest/issues/comments)、[レビューコメント](https://docs.github.com/en/rest/pulls/comments)、[ワークフローの実行](https://docs.github.com/en/rest/actions/workflow-runs)を調べました。
- GitLab は公開リポジトリの [Merge Requests](https://github.com/gitlabhq/gitlabhq/blob/master/doc/api/merge_requests.md)、[Discussions](https://github.com/gitlabhq/gitlabhq/blob/master/doc/api/discussions.md)、[Notes](https://github.com/gitlabhq/gitlabhq/blob/master/doc/api/notes.md)、[Jobs](https://github.com/gitlabhq/gitlabhq/blob/master/doc/api/jobs.md) を確認しました。
- Bitbucket Cloud は [Pull requests API](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-pullrequests/) のコメント、解決、状態の取得を参照しました。
- Azure DevOps は [スレッド作成](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-threads/create?view=azure-devops-rest-7.1)、[更新](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-threads/update?view=azure-devops-rest-7.1)、[状態一覧](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/pull-request-statuses/list?view=azure-devops-rest-7.1) と、公開 [Node.js SDK の BuildApi](https://github.com/microsoft/azure-devops-node-api/blob/master/api/BuildApi.ts) の `updateBuild` の `retry` 引数を確認しました。

### プロバイダーと実機試験

- [認証設定](https://code.claude.com/docs/en/settings-reference#apikeyhelper)と [Bedrock の設定](https://code.claude.com/docs/en/amazon-bedrock)を調べ、認証情報の取得コマンド、期限、更新の動作を参考にしました。[AWS Signature Version 4](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html) は公開仕様を基に標準ライブラリで実装し、公式 [botocore](https://github.com/boto/botocore) の生成結果と比較しました。

- [自動モードの設定](https://code.claude.com/docs/en/auto-mode-config)から、指針の種類、`$defaults` の展開、シェル許可の保留、設定の確認とリセットを調べました。Kiso では独自の短い指針と、任意で選択中のモデルを使います。

- [MCP 2025-11-25 認可仕様](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)に基づき、保護リソースのメタデータ、認可サーバーの検出順序、PKCE、resource 指定、トークン更新を実装しました。仕様に対する網羅的な適合試験は行っていません。

- [Anthropic Messages のストリーム](https://platform.claude.com/docs/en/build-with-claude/streaming) から、テキスト、ツール入力の JSON 断片、利用量、終端イベントの扱いを確認しました。
- [OpenAI の関数呼び出し](https://developers.openai.com/api/docs/guides/function-calling)、[Gemini の関数呼び出し](https://ai.google.dev/gemini-api/docs/function-calling)、[Ollama のツール呼び出し](https://docs.ollama.com/capabilities/tool-calling) を参照し、共通の履歴と各 API の形式を相互変換しています。
- Amazon Bedrock は [Messages の入出力](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-anthropic-claude-messages-request-response.html) と [InvokeModelWithResponseStream](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModelWithResponseStream.html)、[Amazon Event Stream 形式](https://smithy.io/2.0/aws/amazon-eventstream.html) を参照しました。ホスト、リクエストパス、API バージョンは [Vertex AI](https://platform.claude.com/docs/en/build-with-claude/claude-on-vertex-ai) と [Microsoft Foundry](https://platform.claude.com/docs/en/build-with-claude/claude-in-microsoft-foundry) の資料も確認しました。
- ローカル推論には [Qwen3-0.6B-GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) の Q8_0 と [llama-cpp-python](https://github.com/abetlen/llama-cpp-python) の OpenAI 互換サーバーを検証環境だけで使いました。モデルの重みや推論ランタイムは配布物に含みません。
- 別途、[llama.cpp b13646](https://github.com/ggml-org/llama.cpp/releases/tag/b13646) の Linux CPU 版で同じ Qwen3 と [Qwen2.5-Coder-1.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF) の Q4_K_M を稼働させ、1 セッションで API とモデルを切り替えました。[試験の再現手順](MODELS.md)を用意しています。
- [Ollama v0.40.25](https://github.com/ollama/ollama/releases/tag/v0.40.25) の Linux amd64 版を取得してリリース記載の SHA-256 と照合し、CPU 版をループバック限定で使用しました。同じ GGUF を取り込み、`/api/tags`、`/api/chat`、`/v1/chat/completions` とツールの構造化出力を試験しました。

| 検証用ファイル | 実際に使った SHA-256 |
| --- | --- |
| Qwen3-0.6B Q8_0 | `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031` |
| Qwen2.5-Coder-1.5B-Instruct Q4_K_M | `cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046` |
| Ollama v0.40.25 · `ollama-linux-amd64.tar.zst` | `48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99` |

## 仕様の差分を再確認する

同梱した [reference.json](reference.json) は公開名と取得メタデータを保存したものです。外部の文書本文は含めていません。以下の照合処理自体はネット接続不要です。

```sh
python3 -S scripts/compat.py --check
python3 -S scripts/compat.py --scan /path/to/llms-full.txt
```

新たに資料を取得する場合は、取得日とハッシュを控えてください。

```sh
curl --fail --location https://code.claude.com/docs/llms-full.txt -o /tmp/claude-code-full.txt
python3 -S scripts/compat.py --scan /tmp/claude-code-full.txt
```

照合対象は表の先頭の名前です。別名が同じ行に並んでいる場合は、先頭だけを数えます。フックはイベント章の見出しから抽出しています。公式資料の表記や構造が変わると、抽出結果も変わります。追加や削除の一覧を実際の資料で確認し、機能を更新した後に `python3 scripts/compat.py --write` で Kiso 側の一覧を再生成できます。この引数は公開名スナップショットを上書きしません。

`--check` と `--write` は Kiso の[コマンド早見表](COMMANDS.md)も検査、再生成します。日本語の説明は [help_ja.py](../kiso/help_ja.py)、別名と入力スキーマは実装の登録情報に基づきます。公開資料から抽出した名前との照合とは別に、未記入や重複した項目も検査します。
