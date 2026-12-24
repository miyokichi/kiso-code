# Kiso Code の変更履歴

## 0.3.0 · 2026 年 12 月 24 日

[新機能の使い方と画面例](docs/NAVIGATION.md)

- `kiso map` と `/map` でファイル名や定義を検索できます。全画面の F5、ブラウザの Ctrl+P から内容を確認して参照を挿入できます。
- `@path#L10-L20` と `@"dir with spaces/file.py"#L8` に対応しました。不正な行指定は送信前に停止します。`--no-file-mentions` は自動添付を無効にします。
- `kiso search` と `/search` で原文を検索できます。端末ではプロジェクト内の過去の会話を再開できます。ブラウザの検索範囲は現在の会話です。
- `kiso undo-file` と `/undo-file` で 1 ファイルの変更を確認して復元できます。会話と他のファイルは維持します。外部の編集や確認後の変更を検出したら停止します。
- Python 3.11 以降で動作します。実行時の追加パッケージや検索用の常駐プロセスは不要です。

## 0.2.0 · 2026 年 12 月 24 日

[画面の例と使い方](docs/WORKFLOWS.md)に起動、検証、モデルの振り分け、比較の手順をまとめました。実行時の追加 Python パッケージは引き続き不要です。

- **動作変更**　`/verify` はハーネスがテストを実行し、終了コードを記録します。`/verify --fix` は失敗時に修正して再検証します。`--verify` と `--verify-command` で依頼の後にも実行できます。テスト実行には Bash 権限が必要です。
- **動作変更**　新しい外部宛先への履歴転送は既定で確認します。対話できない環境では未承認の転送が停止するため、複数の外部モデルで自動化する場合は `--history-policy` の範囲を確認してください。
- `setup` と `auth status --all` にモデル候補と認証元を表示します。`--auto-route` で調査・実装・レビュー用のモデルを指定できます。API 別の指示やツール定義の調整は `--tuning` で選べます。
- `/pin`、`/pins`、`/unpin` を追加し、要約後にタスク、編集ファイル、検証結果も引き継ぎます。同じツールと結果を繰り返す処理を停止し、並列実行時は予算枠を共有します。
- `/diagnose`、`/test-gen`、`/refactor`、`/fix-ci`、`/pr-draft`、`/explain`、`/perf`、`/a11y` を追加しました。`skills 検索語` でも探せます。
- ブラウザは会話、変更、検証に分け、キーボード操作、タッチ操作、コードのコピー、入力補完を改善しました。全画面端末は F2 で検索、F3 で差分、F4 で検証を開きます。
- `bench` で合成課題の成功率、速度、トークン数、推定費用を比較できます。GitHub Actions に Python 3.11〜3.14、画面操作、配布物の再現性検査を追加しました。

## 0.1.1 · 2026 年 12 月 24 日

- `uv.lock` を追加し、`uv sync --locked`、`uv run kiso`、`uv tool install .` で起動できるようになりました。実行時の追加 Python パッケージは不要です。
- CLI、ローカル画面、SDK でプロジェクト直下の `.env` から API キーを読みます。`--env-file PATH` でファイルを選択し、`--no-env-file` で無効にできます。キーをプロセスの環境変数に取り込まず、未信頼プロジェクトの `.env` だけで外部モデルを選ぶこともありません。
- `auth status` と `doctor` でキーの取得元を確認できます。[設定例と優先順位](docs/MODELS.md#env-からの認証)を参照してください。ソース ZIP に `.env.example` とロックファイルを同梱しました。

## 0.1.0 · 2026 年 12 月 23 日

Python 3.11 以降向けの初回リリースです。実行時の追加 Python パッケージは不要です。単体の zipapp、wheel、ソース、検証用ハッシュを生成できます。

- Anthropic Messages、OpenAI Chat Completions と Responses、Gemini、Ollama、Bedrock、Vertex AI、Foundry に対応。プロファイル、実行中のモデル変更、代替モデル、利用量、単価設定、ローカルモデル用のツール形式を追加しました。
- `models add`、`models show`、`models default`、`models remove` で接続設定を管理できます。`--context-window` は文脈長と Ollama の `num_ctx` に反映します。
- 同一の接続先でモデルを探して選ぶブラウザ画面と、別名を展開しない `--literal-model` と `/model --id` に対応しました。
- `apiKeyHelper` による期限付きトークン、AWS 署名と `awsCredentialExport` に対応しました。認証用の外部コマンドは設定した場合にだけ起動します。
- `availableModels`、`deniedModels`、`modelOverrides` によるモデル選択の制限とデプロイ名の置換、MCP の一覧変更通知に対応しました。
- `--plan-model`、`planModel`、`anthropic:opusplan` で計画と実装に異なるモデルを選べます。
- `--local-models-only` と `localModelsOnly` で組み込みモデルの API を数字のループバックアドレスに限定できます。ローカル API の通信は環境変数の HTTP プロキシを経由しません。
- ファイルの検索・読み取り・編集と差分確認、シェル、画像やノートブック、Git 作業ツリー、計画、許可の確認、チェックポイントを実装しました。
- `/diff session`、`kiso diff --resume 会話名`、`/review --session` で、Git がない場所でも会話全体または個別の依頼ごとに記録済みの編集を確認できます。
- `pr-comments` と `CodeHost` で GitHub、GitLab、Bitbucket Cloud、Azure DevOps の PR を確認できます。対象を固定し、書き込みを有効にすると、承認後にコメントを投稿できます。スレッドの解決と失敗した CI の再実行はサービスによって異なります。
- 端末、全画面、ループバック用のブラウザ画面、非対話 CLI、JSON Lines、同期・非同期 Python API で同じエージェントを使えます。
- `kiso help 検索語` と `/help 検索語` で日本語の説明と別名を検索できます。[早見表](docs/COMMANDS.md)とツールの入力スキーマもオフラインで参照できます。
- 全画面でのモデル・会話・復元地点の選択、過去の出力の検索、画像の添付、下書きの退避、入力の取り消し、外部エディタに対応しました。
- 全画面でユーザーの `keybindings.json` からキー設定を読み込み、実行中の変更を反映します。承認と質問の入力欄は対象外です。
- Python・TypeScript の公式 Agent SDK を接続する検証用スクリプトを同梱しました。標準入力で渡す設定、ホスト内の MCP、閲覧、承認、復元、プラグイン更新など、一部の操作を検証しました。
- 指示、メモリ、スキル、フック、プラグイン、MCP と OAuth 認可、LSP、サブエージェント、タスク、タイマー、バックグラウンド、自己管理環境への依頼に対応しました。
- `purge` でプロジェクト単位の履歴をプレビュー後に削除できます。`ultrareview` は対話と CLI のどちらでも使えます。
- `--require-tools` で完了に必要な実行を検査し、`--tool-format schema` でサーバー側の構造化出力を使えます。同一エラーの反復を止める機能と `auto-mode` の指針を確認するコマンドを追加しました。
- オフラインの実行例、再現用スクリプト、ユニット・統合試験、実モデル間の切り替え試験を収録しました。

[公開仕様との違い](docs/COMPATIBILITY.md)・[安全ガイド](SECURITY.md)・[試験方法](docs/TESTING.md)
