# Kiso Code コマンド早見表

[操作ガイド](GUIDE.md) · [モデル設定](MODELS.md) · [対応範囲](COMPATIBILITY.md) · [公開名の照合](REFERENCE.md)

`kiso help モデル` のように名前や説明を検索できます。`kiso help /model`、`kiso help --model`、`kiso help Edit` は各項目の詳細を表示します。対話中は `/help 検索語` を使えます。
このページと起動時の `kiso help` は静的な一覧です。プロジェクト設定やモデルを読み込みません。起動後の `/help`、`/tools`、`/skills` では読み込んだ拡張や利用中の設定を確認できます。

角括弧は任意の引数です。別名には本来の名前と同じ引数を渡せます。管理コマンド固有の引数は操作ガイドも参照してください。利用できる機能は OS、外部プログラム、端末、権限、接続先により異なります。例えば `--bare` は同梱スキルを読み込みません。ブラウザ版で使えるコマンドは画面内の `/help` で確認できます。

[起動と管理](#起動と管理) · [スラッシュコマンド](#スラッシュコマンド) · [同梱スキル](#同梱スキル) · [起動オプション](#起動オプション) · [組み込みツール](#組み込みツール) · [フックイベント](#フックイベント)

## 起動と管理

`kiso help cli` で 44 件を表示します。

| 入力 | 説明 |
|---|---|
| `kiso bench [接続先 ...]` | 同じ3課題の成功率、所要時間、推定料金を比較する。無指定はオフラインの採点確認 |
| `kiso help [検索語]` | 実行方法と日本語の機能別ヘルプを調べる。設定やプロジェクトを読み込まない |
| `kiso version` | Kiso の版番号を表示する |
| `kiso run [依頼]` | 通常の対話または非対話処理を開始する。管理コマンド名で始まる入力にも使える |
| `kiso doctor` | 現在のモデル設定、環境、利用できる補助プログラムを診断する |
| `kiso auth [status/login/logout]` | 認証状態を表示し、キーを保存または削除する。status --all で全候補を確認 |
| `kiso setup [use 接続先]` | オフラインで接続先候補を表示する。番号を選ぶか use でユーザーの既定値に保存する |
| `kiso models [操作]` | モデルとプロファイルを管理する。list、show、add、default、remove に対応 |
| `kiso config` | 有効な設定と読み込み元を表示する |
| `kiso trust` | 現在のプロジェクトの実行設定を信頼する。内容を確認してから使う |
| `kiso untrust` | 保存したプロジェクトの信頼を解除する |
| `kiso sessions` | プロジェクト内のセッション ID と名前を一覧表示する |
| `kiso search 検索語 [--resume 会話ID]` | 保存した会話の発言をローカルで検索する。空白区切りで絞り込める |
| `kiso map [名前]` | ファイルとコード定義の行範囲を調べる。--output-format json に対応する |
| `kiso undo-file 会話ID パス [apply]` | 指定した 1 ファイルの復元内容を確認する。末尾に apply を付けると適用する |
| `kiso history [会話ID]` | 保存した会話の記録を表示する |
| `kiso export 会話ID [出力先]` | 会話をローカルの Markdown または .jsonl に書き出す |
| `kiso rewind 会話ID [検査点] [chat/files/both] [apply]` | 検査点と変更範囲を確認する。適用には範囲指定と末尾の apply が必要 |
| `kiso agents` | バックグラウンドセッションの一覧と状態を確認する |
| `kiso logs 会話ID` | バックグラウンドセッションのログを表示する |
| `kiso attach 会話ID` | バックグラウンドセッションの終了まで追跡し、端末では対話を再開する |
| `kiso stop 会話ID` | バックグラウンドセッションに停止を要求する |
| `kiso kill 会話ID` | stop と同じ停止要求を送る |
| `kiso respawn 会話ID` | 停止しているワーカーの依頼を再実行する。副作用も再実行され得る |
| `kiso rm 会話ID` | 停止したセッションをワーカー一覧から外す。履歴とログは残る |
| `kiso purge [オプション]` | プロジェクトの履歴の削除範囲を確認し、明示した場合だけ適用する |
| `kiso auto-mode 操作` | 自動モードの既定値、構成、指針の検査、リセットを扱う |
| `kiso mcp [操作]` | MCP の登録、接続確認、OAuth 認可や解除、サーバーとしての起動を行う |
| `kiso plugin [操作]` | プラグインの作成、検証、登録、解除、マーケットプレイス管理を行う |
| `kiso plugins [操作]` | plugin と同じローカルのプラグイン管理を行う |
| `kiso tools` | 現在の設定で使えるツール名を表示する。JSON では定義も表示する。設定した MCP に接続する |
| `kiso skills` | スキルと説明を一覧表示する。設定した MCP に接続する |
| `kiso import 移行元 [オプション]` | Claude、Codex、Gemini、Cursor の設定取り込みを検討する |
| `kiso diff [基準]` | Git 差分を表示する。diff --resume 会話名 [検査点] で Git を使わずに会話内の編集差分を調べる |
| `kiso pr-comments [番号またはURL]` | 設定した PR のコメントと CI 結果をモデルなしで確認する。codeHost 未設定時は GitHub CLI を使う |
| `kiso worktree [list/add/remove] [名前]` | Git の作業ツリーを一覧表示、作成、削除する |
| `kiso init [補足]` | モデルにプロジェクト指示の作成や改善を依頼する |
| `kiso review [対象]` | Git 差分をモデルにレビューさせる。レビュー用のオプションは -- に続ける |
| `kiso ultrareview [基準]` | 複数の子エージェントにレビューを依頼する |
| `kiso serve [オプション]` | 認証用トークンを必要とするローカルの操作画面を起動する |
| `kiso remote-control [オプション]` | serve と同じローカルの操作画面を起動する |
| `kiso rc [オプション]` | remote-control の短縮形 |
| `kiso relay` | 信頼した標準入出力接続で Kiso の依頼を受ける |
| `kiso remote-diff 会話ID` | 自分で設定したリレーのセッションから差分を取得する |

## スラッシュコマンド

`kiso help commands` で 113 件を表示します。

| 入力 | 説明 | 別名 |
|---|---|---|
| `/help [検索語]` | コマンド、オプション、ツール、フックの使い方を検索する | `/?` |
| `/clear [旧会話名]` | 今の会話を残して新しい会話を開始する | `/reset` |
| `/resume [IDまたは名前]` | 会話を選んで再開する。引数なしで一覧を表示する | — |
| `/sessions` | 現在のプロジェクトの会話を一覧表示する | — |
| `/search 検索語` | このプロジェクトの過去の発言を検索する。全画面では該当する会話を選んで再開できる | — |
| `/map [名前]` | ファイルや定義を検索する。全画面では選んだ @path#L開始-L終了 を入力欄に挿入する | — |
| `/undo-file パス` | この会話の指定ファイルだけを編集前に戻す。差分と新規ファイルの削除は確認後に適用する | — |
| `/rename [名前]` | 今の会話の名前を表示または変更する | — |
| `/branch [新しい名前]` | 会話履歴を複製し、分岐した側に移る | `/fork-session` |
| `/fork [依頼]` | 会話を分岐し、指定した依頼を新しい側で実行する | — |
| `/export [保存先]` | 履歴を Markdown または .jsonl に書き出す。既存のファイルは上書きしない | — |
| `/copy [何件前]` | 回答を新しい順に 1 から選びクリップボードにコピーする。利用できない場合は表示する | — |
| `/rewind [番号] [files/chat/both]` | 検査点を一覧表示する。番号や復元範囲を指定すると確認後に戻す。全画面では選択画面を開く | `/restore` |
| `/undo [番号]` | 確認後にファイル変更を戻す。引数なしで直近の検査点を使う | — |
| `/compact [残したい内容]` | 会話を要約し、後続の依頼で使う文脈を短くする | `/summarize` |
| `/pin メモ` | ユーザーの決定を会話に固定する。最大10件。機密情報は入力しない | — |
| `/pins` | 要約と再開をまたいで保持する固定メモを一覧表示する | — |
| `/unpin 番号` | 固定メモを番号で解除する。過去の送信履歴は削除しない | — |
| `/recap` | モデルに進捗と残作業を短く尋ねる | — |
| `/context` | 推定トークン数、内訳、文脈長、自動要約のしきい値を表示する | — |
| `/btw 質問` | 今の会話を参照してツールなしで別の質問に答える。回答を本筋の履歴に加えない | — |
| `/goal [目標またはclear]` | 目標を設定して作業を開始する。clear で解除する | — |
| `/loop [間隔] [依頼]` | セッション中の反復を予約する。例は /loop 5m 進捗確認。中止は /loop cancel ID | — |
| `/timers` | セッション内のタイマーを一覧表示する | — |
| `/background 依頼` | 保存可能な会話をローカルの別プロセスに引き継ぐ | — |
| `/restart` | セッションを保存し、設定を読み直して再開する | — |
| `/exit` | 対話を終了する | `/quit`、`/q` |
| `/model [接続先:ID、名前、--id ID]` | 現在のモデルを確認または変更する。全画面では選択画面を開く。--id は接続先を維持して ID を渡す | — |
| `/backend [名前]` | 接続方式またはプロファイルを選択する。履歴も新しい送信先に渡る | — |
| `/models [list 検索語、show 名前]` | 登録済みの接続先を確認する。list のときだけサーバーにモデル一覧を問い合わせる | — |
| `/effort [レベル]` | 推論量の指定を表示または変更する。auto で指定を解除する | — |
| `/autocompact [auto/off/数値]` | 自動要約の設定を変更する。数値は 256 以上のトークン数 | — |
| `/output-style [名前]` | 出力スタイルの一覧を確認し、セッションで使うスタイルを選ぶ | — |
| `/usage` | 会話全体と直近の依頼のトークン使用量と推定費用を表示する | `/cost`、`/stats` |
| `/status` | 接続先、モデル、許可モード、作業場所、MCP の状態を確認する | — |
| `/advisor [モデルまたはoff]` | 別のモデルに相談する Advisor ツールを設定する | — |
| `/fast [on/off]` | Anthropic 互換モデルの高速モード指定を切り替える。利用可否と料金は接続先に依存する | — |
| `/init [補足]` | プロジェクトを調査し、CLAUDE.md の作成や改善をモデルに依頼する | — |
| `/add-dir [パス]` | ツールに許可する作業範囲を一覧表示または追加する | — |
| `/cd [パス]` | 許可範囲内で作業ディレクトリを変更する。引数なしでルートに戻る | — |
| `/memory [メモ]` | 読み込んだ指示やメモを確認し、メモを記録する | — |
| `/diff [session [検査点] または git [基準]]` | Git 差分を確認する。session で会話内のファイル編集をまとめて、または依頼ごとに確認する | — |
| `/review [--base 参照 または --session [検査点]] [--fix]` | Git 差分または会話内の編集をモデルがレビューする。--fix では修正を依頼する | `/code-review`、`/ship:review` |
| `/verify [--fix [方針]]` | テストコマンドを実行して終了コードを確認する。--fix で失敗時に修正し再検証する | — |
| `/simplify [対象]` | 変更箇所の重複と複雑さを調べ、振る舞いを保ちながら改善させる | — |
| `/run [補足]` | アプリの起動手順を調査し、ビルドと起動確認を依頼する | — |
| `/commit [補足]` | 意図した変更だけを含むローカルコミットを依頼する。外部への push は指示しない | — |
| `/plan [依頼]` | 計画モードで調査する。解除は /mode default または計画の承認 | — |
| `/mode [モード]` | 許可モードを確認または変更する | `/permissions-mode` |
| `/permissions [allow/ask/deny 規則]` | ツール規則を一覧表示し、今のセッションに規則を追加する | — |
| `/sandbox [on/off]` | シェル用の Linux 隔離設定を確認または変更する。bubblewrap が必要 | — |
| `/agents [検索語]` | 子エージェントの種類と現在のメンバーを表示する | — |
| `/subtask 依頼` | 子エージェントにバックグラウンドで調査や作業を依頼する | — |
| `/list-agents [検索語]` | エージェントの種類と現在のメンバーを確認する | — |
| `/send 宛先 本文` | 同じチームのメンバーにメッセージを渡す | — |
| `/workflows` | 検出されたワークフロー名を表示する | — |
| `/workflow 名前 [引数]` | JSON の手順または信頼した JS ワークフローを実行する | — |
| `/skills [検索語]` | 手動起動できるスキルの名前と説明を表示する | — |
| `/reload-skills` | ユーザーとプロジェクトのスキルや指示文書を再走査する | — |
| `/plugin [検索語]` | 読み込んだプラグインを確認する。登録操作は kiso plugin で行う | `/plugins` |
| `/reload-plugins` | プラグインを再読込し、MCP と言語サーバーの構成を反映する | — |
| `/mcp [enable/disable/reconnect 名前]` | MCP サーバーを一覧表示し、有効化、無効化、再接続する。all で全件を指定する | — |
| `/hooks [検索語]` | 登録したフックをイベントごとに数える | — |
| `/tools [検索語]` | 現在のモードと許可範囲で利用できるツール名を表示する | — |
| `/ide [enable/disable/reconnect]` | 設定した IDE 連携または言語サーバーを確認・操作する | — |
| `/chrome [enable/disable/reconnect]` | 設定した Chrome 向け MCP ブリッジを確認・操作する | — |
| `/import 移行元 [オプション]` | 他の開発ツールからの設定取り込みを事前確認する。明示した場合だけコピーする | — |
| `/suggestions [show/save/dismiss ID]` | 拡張候補の確認や却下、スキル草案の保存を行う | — |
| `/tasks [検索語]` | タスク、バックグラウンド処理、タイマーをまとめて確認する | — |
| `/stop ID` | バックグラウンド処理またはタイマーを止める | — |
| `/notifications` | 未読の処理結果とチャンネル通知を取り出す | — |
| `/task [件名]` | タスクを一覧表示し、件名があれば新しい項目を作る | — |
| `/config [設定名]` | 読み込んだ設定とその出所を表示する。共有前に機密情報を再確認する | `/settings` |
| `/doctor` | モデル接続の設定、利用可能な外部プログラム、環境を診断する | — |
| `/theme [名前]` | 表示設定を切り替える。plain で端末の色を無効にする | — |
| `/color [名前]` | 端末の色を切り替える。plain で無効にする | — |
| `/focus` | 端末でツール実行の途中表示を減らす設定を切り替える | — |
| `/vim` | 通常端末の入力方式を vi と emacs の間で切り替える | — |
| `/statusline` | 現在のステータス行を表示する。設定したコマンドを実行する場合がある | — |
| `/keybindings` | 現在の端末で使えるキー操作を表示する。全画面では keybindings.json の割り当てや警告も確認できる | — |
| `/debug` | 端末での詳細出力を切り替える | — |
| `/insights` | プロジェクトのローカル履歴から使用状況を集計する | — |
| `/artifacts` | 作業ディレクトリ直下の読み取り可能な HTML ファイルを列挙する | — |
| `/security-review [対象]` | 読み取り専用で、変更に伴う入力や機密情報の扱いをレビューさせる | — |
| `/batch 依頼` | 作業を分割し、必要に応じて子エージェントで処理するよう依頼する | — |
| `/ultrareview [基準ブランチ]` | ローカル差分を複数の観点から子エージェントにレビューさせ、指摘を照合する | — |
| `/deep-research 質問` | 一次資料、独立した事例、反例を分担して調べ、結果を照合する | — |
| `/tui [classic/fullscreen]` | 通常端末と全画面の切り替え。全画面には対応端末と curses が必要 | — |
| `/scroll-speed [1〜50]` | 全画面表示でのスクロール量を変更する | — |
| `/skill-doctor` | 読み込んだスキルの状態、制約、警告を確認する | — |
| `/fewer-permission-prompts` | 現在の許可規則と確認回数を減らすための情報を確認する | — |
| `/privacy-settings` | 送信先、永続化、信頼状態、有効な外部連携を確認する | — |
| `/tags [キー=値 またはclear]` | セッションのラベルを表示、追加、消去する | — |
| `/pr [番号、URL、clear]` | この会話に PR の識別子を関連付ける。外部への書き込みは行わない | — |
| `/pr-comments [番号またはURL]` | 設定した PR、または GitHub CLI で選んだ PR のコメントとチェックを確認する。モデルには渡さない | — |
| `/changelog` | Kiso の版とリリース概要を表示する | `/release-notes` |
| `/remote-control [ポート]` | 通常端末からローカルブラウザの操作画面を起動する | `/rc`、`/desktop`、`/app` |
| `/remote-env [名前]` | 自分で登録したリレー接続先を確認または選択する | — |
| `/teleport [会話ID]` | 設定済みのリレーから会話を一覧表示または取り込み、再開する | `/tp` |
| `/auto-mode-setup [説明]` | 自動判定の状態を確認し、同意後にセッション用の環境説明を追加する | — |
| `/bug [説明]` | 不具合報告用のローカルファイルを確認後に保存する。送信しない | — |
| `/feedback [説明]` | 提案と診断情報を確認後にローカル保存する。送信しない | — |
| `/heapdump` | Python のオブジェクト種別ごとの件数と GC 統計を確認後に保存する | — |
| `/login` | 端末から現在の接続先のキーを読み、ローカルの平文ファイルに保存する | — |
| `/logout` | 現在の接続先の保存済みキーを削除する。環境変数とサーバーのキーは残る | — |
| `/powerup [項目]` | モデル変更、レビュー、エージェントなどの練習用コマンドを表示する | — |
| `/project [名前またはclear]` | 会話にローカルのプロジェクト名を設定または解除する | — |
| `/rate-limit-options` | 再試行回数、代替モデル、選択できるプロファイルを確認する | — |
| `/schedule [操作]` | セッション内の cron を管理する。list、add、once、update、run、cancel に対応 | — |
| `/setup-bedrock 名前 リージョン モデル` | Bedrock の接続設定を作り、確認後に保存する | — |
| `/setup-vertex 名前 リージョン プロジェクト モデル` | Vertex AI の接続設定を作り、確認後に保存する | — |
| `/terminal-setup` | 対応する通常端末で、このセッションに改行用のキー設定を加える | — |
| `/voice [once/off]` | 設定した文字起こしコマンドを確認後に起動し、送信前に入力を確認する | — |

## 同梱スキル

`kiso help skills` で 47 件を表示します。

| 入力 | 説明 |
|---|---|
| `/claude-approvals` | 権限の設定や承認の流れを調べる |
| `/artifact-capabilities` | ローカルの成果物の形式や検証手順を検討する |
| `/artifact-diagramming` | SVG 図と説明文を作成する |
| `/dataviz` | 数値を検証してグラフと表を作る |
| `/design` | 画面や複数の表示状態の試作を作る |
| `/design-sync` | 既存の UI 部品やデザイン規則を一覧化する |
| `/slides` | ブラウザで操作できる HTML スライドを作る |
| `/whiteboard` | データを保存できるローカルのホワイトボードを作る |
| `/motion` | オリジナルのブラウザアニメーションを作る |
| `/plugin-authoring` | ローカルプラグインを作り、検証する |
| `/workflow-authoring` | 子エージェントの作業をまとめるワークフローを作る |
| `/run-skill-generator` | プロジェクトの起動と検証に使うスキルを作る |
| `/update-config` | 設定変更を検討し、小さな差分での適用を依頼する |
| `/eval-builder` | レビューの正確さを評価するための試験を作る |
| `/diagnose [症状]` | バグの再現と原因の切り分け、回帰テストを行う |
| `/test-gen [対象]` | 既存の基盤でテストを追加し、正常・異常・境界の挙動を検証する |
| `/refactor [対象]` | 挙動を確認しながら小さな単位でリファクタリングする |
| `/fix-ci [ジョブ]` | CI の失敗をローカルで再現し原因を修正する |
| `/pr-draft [比較元]` | 差分から検証結果付きの PR 本文を作る |
| `/explain [対象]` | ファイルや関数を示してコードの流れを解説する |
| `/perf [対象]` | 性能の測定とボトルネックの特定を行う |
| `/a11y [画面]` | キーボード操作、狭い画面、アクセシビリティを検証する |
| `/claude-api` | Anthropic Messages API 向けコードの開発・移行を行う |
| `/claude-in-chrome` | 自分で設定したブラウザ連携を使い、画面操作を確認する |
| `/team-onboarding` | リポジトリ内の根拠に基づく ONBOARDING.md をローカルで作る |
| `/ship` | レビュー、テスト、PR の準備を行い、外部への反映前に確認を求める |
| `/steward` | 設定された開発用 CLI で PR のチェックと指摘を一度確認し、修正案を作る |
| `/minutes [依頼内容]` | 議事録　会議メモから決定事項、担当、期限を整理 |
| `/agenda [依頼内容]` | 会議のアジェンダ　会議の目的から議題と時間配分を作成 |
| `/action-items [依頼内容]` | タスクの洗い出し　メールやチャットから依頼と期限を抽出 |
| `/work-plan [依頼内容]` | 進行計画　締切から逆算し、段取りと依存関係を整理 |
| `/email [依頼内容]` | メール作成　宛先と要点から件名と本文を下書き |
| `/reply [依頼内容]` | 返信の下書き　受信したメールの質問に漏れなく回答 |
| `/proofread [依頼内容]` | 校正・言い換え　誤字、敬語、読みにくい表現を修正 |
| `/translate [依頼内容]` | 翻訳　数値や固有名詞を保ち、用途に合う文体へ |
| `/announcement [依頼内容]` | お知らせ　社内周知や顧客向けの案内を作成 |
| `/summary [依頼内容]` | 資料の要約　長文の要点、根拠、判断が必要な点を抽出 |
| `/report [依頼内容]` | 報告書　状況と実績を整理し、次の判断につなげる |
| `/weekly [依頼内容]` | 日報・週報　作業メモを成果、課題、次の予定に整理 |
| `/proposal [依頼内容]` | 企画書・稟議　課題、狙い、選択肢、費用と効果を整理 |
| `/compare [依頼内容]` | 比較表　見積もりや複数の資料を同じ基準で比較 |
| `/handover [依頼内容]` | 引き継ぎ書　定例業務と未完了の案件を後任向けに整理 |
| `/sop [依頼内容]` | 業務マニュアル　作業手順、判断基準、例外時の対応を整理 |
| `/data-summary [依頼内容]` | データ集計　CSVやExcelから合計、内訳、変化を説明 |
| `/expenses [依頼内容]` | 経費の整理　支出を費目別に集計し、重複と記載漏れを確認 |
| `/spreadsheet [依頼内容]` | Excel・スプレッドシート　目的に合わせた関数と使い方を提案 |
| `/survey [依頼内容]` | アンケート分析　回答の傾向、自由記述の論点、改善案を整理 |

## 起動オプション

`kiso help options` で 131 件を表示します。

| 入力 | 説明 | 別名 |
|---|---|---|
| `--bench-runs 値` | ベンチマークを繰り返す回数。1 から 10 | — |
| `--bench-guided` | 課題に必要な Read や Edit の成功をモデルに要求し、同じ基準で採点する | — |
| `--allow-remote-bench` | 外部 API でのベンチマークを明示的に有効にする。課金に注意 | — |
| `--help` | 引数一覧を表示して終了する | `-h` |
| `--version` | Kiso の版を表示して終了する | `-v` |
| `--print` | 対話を開かずに依頼を処理する。標準入力のテキストも受け付ける | `-p` |
| `--cwd 値` | 作業を始めるディレクトリ | — |
| `--home 値` | ユーザー設定、履歴、ローカル認証情報の保管場所 | — |
| `--backend 値` | API 方式または名前付きプロファイルを選ぶ | `--provider` |
| `--model 値` | モデル ID、別名、プロファイル名、接続先:ID のいずれかを指定する | `-m` |
| `--literal-model` | モデル名を接続先や別名として展開せず、指定したサーバーの ID として使う | — |
| `--base-url 値` | 接続先 API のベース URL。OpenAI 互換では通常 /v1 まで指定する | — |
| `--api-key-env 値` | API キーを格納する環境変数または .env の項目名。空文字列で既定の認証を外す | — |
| `--env-file PATH` | プロジェクト直下の .env の代わりに、指定したファイルから認証情報を読む | — |
| `--no-env-file` | プロジェクトの .env を読み込まない | — |
| `--verify` | 回答後にテストを実行し、失敗を修正して再検証する | — |
| `--verify-command COMMAND` | 毎回検証するシェルコマンド。Bash の許可規則が適用される | — |
| `--fix-attempts 値` | 検証失敗時の自動修正回数。既定2回、0〜5回 | — |
| `--fallback-model BACKEND:MODEL` | 一時障害などで使う代替モデル。繰り返し指定でき、履歴も代替先に送られる | — |
| `--plan-model BACKEND:MODEL` | 計画モード中だけ使うモデルまたはプロファイル | — |
| `--auto-route` | 依頼の種類に応じて指定したモデルに自動で振り分ける。既定は無効 | `--no-auto-route` |
| `--tuning auto/compact/off` | モデル別の指示とツール説明の調整。auto で自動、compact で短縮、off で無効 | — |
| `--research-model TARGET` | 調査や説明に使うモデルまたはプロファイル | — |
| `--implementation-model TARGET` | 実装や修正に使うモデルまたはプロファイル | — |
| `--review-model TARGET` | レビューに使うモデルまたはプロファイル | — |
| `--history-policy ask/deny/allow` | 会話履歴の転送方針。ask で確認、deny で禁止、allow で許可 | — |
| `--plan-mode-instructions 値` | 計画モード中のモデルに渡す追加の指示 | — |
| `--no-stream` | モデルから生成結果をまとめて受け取る | — |
| `--tool-format native/hermes/json/qwen/schema` | サーバーのツール呼び出し形式を選ぶ。通常は native | — |
| `--strip-thinking` | 応答を一度保持し、先頭の think ブロックを取り除く | — |
| `--effort low/medium/high/xhigh/max/ultra/auto` | 対応するモデルに推論量を指定する | — |
| `--max-tokens 値` | モデル呼び出し 1 回の最大出力トークン数 | — |
| `--context-window 値` | 文脈長を設定する。自動要約と Ollama の num_ctx に使う | — |
| `--temperature 値` | モデルの生成温度を指定する | — |
| `--max-turns 値` | 依頼のモデル呼び出しループに上限を設定する | — |
| `--max-budget-usd 値` | 単価を設定したモデルで費用の上限を米ドルで指定する。実請求の上限は保証しない | — |
| `--prices 値` | 100 万トークンごとの入出力単価をカンマ区切りで指定する。キャッシュ読込、書込の順で追加可能 | — |
| `--timeout 値` | モデル通信のタイムアウトを秒で指定する | — |
| `--retries 値` | 一時的な通信障害等の再試行回数 | — |
| `--autocompact auto\|off\|TOKENS` | 自動要約を auto、off、またはトークン数で指定する | — |
| `--script FILE` | JSON または JSON Lines の固定応答を順に使い、モデルなしでハーネスを試す | — |
| `--demo` | 推論を行わない一覧取得などのオフラインデモを使う | — |
| `--betas 値` | 対応する Messages API にベータ機能名を指定する | — |
| `--advisor MODEL` | 相談用の別モデルを指定し、Advisor を有効にする | — |
| `--continue` | 同じプロジェクトの最新の会話を再開する | `-c` |
| `--resume [ID_OR_NAME]` | 会話の ID または名前を指定して再開する | `-r` |
| `--from-pr NUMBER_OR_URL` | 指定した PR に関連付けたローカルの会話を再開する | — |
| `--fork-session` | 保存済みの会話を複製して分岐先で再開する | — |
| `--allow-account-switch` | 保存時と異なる accountId を明示的に許可する。接続先の変更は別途検査する | — |
| `--link-pr NUMBER_OR_URL` | 会話に PR 番号または URL を関連付ける | — |
| `--metadata KEY=VALUE` | 秘密情報を含まない会話用ラベルを追加する | — |
| `--session-id 値` | 新規のセッション ID を指定する | — |
| `--name 値` | 会話名を指定する | `-n` |
| `--no-session-persistence` | 会話と検査点の保存にメモリ上の DB を使う | — |
| `--worktree [NAME]` | 新しい Git 作業ツリーで開始する | `-w` |
| `--tmux` | 対話用の作業ツリーを tmux で開く | — |
| `--teammate-mode in-process/auto/tmux` | チームメンバーの表示方式を選択する | — |
| `--background` | 別プロセスで依頼を開始し、セッション ID を返す | `--bg` |
| `--exec COMMAND` | バックグラウンドで指定の外部コマンドを実行する。--bg が必要 | — |
| `--background-timeout 値` | バックグラウンド作業の完了を待つ秒数 | — |
| `--remote-control [NAME]` | ローカルの操作画面を開始する | `--rc` |
| `--desktop` | デスクトップ版を起動する（PySide6 未導入時はブラウザで開く） | — |
| `--web` | PySide6 の有無にかかわらず既定のブラウザで操作画面を開く | — |
| `--remote-control-session-name-prefix PREFIX` | ローカル操作画面用のセッション名に接頭辞を付ける | — |
| `--cloud` | 自分で設定した外部の Kiso リレーに依頼する | `--remote` |
| `--environment NAME` | 使用する Kiso リレーの構成名 | — |
| `--ref GIT_REF` | 許可された外部リレーで作業ツリーを作る Git 参照 | — |
| `--correlation-id 値` | リレーへの依頼を識別する ID | — |
| `--teleport [ID]` | リレーの会話を一覧表示またはローカルに取り込む | — |
| `--port 値` | ローカル操作画面のポート。0 で空きポートを選ぶ | — |
| `--agent 値` | 指定したエージェント定義で会話を開始する | — |
| `--agents JSON_OR_FILE` | エージェント定義を JSON またはファイルで追加する | — |
| `--max-depth 値` | 子エージェントの入れ子の深さを制限する | — |
| `--output-style 値` | 回答のスタイルを選ぶ | — |
| `--system-prompt 値` | 既定のシステム指示を指定した文字列で置き換える | — |
| `--system-prompt-file 値` | 指定した UTF-8 ファイルで既定のシステム指示を置き換える | — |
| `--system-prompt-snapshot on/off` | システム指示の固定部分を保存し、再開時にも利用する設定 | — |
| `--exclude-dynamic-system-prompt-sections` | 作業場所やメモ等をシステム指示から分離して最初の入力に移す | — |
| `--append-system-prompt 値` | メインのシステム指示に文字列を加える | — |
| `--append-system-prompt-file 値` | メインのシステム指示に UTF-8 ファイルの内容を加える | — |
| `--append-subagent-system-prompt 値` | 子エージェントの指示に文字列を加える | — |
| `--append-subagent-system-prompt-file 値` | 子エージェントの指示に UTF-8 ファイルの内容を加える | — |
| `--settings JSON_OR_FILE` | 追加で読み込む設定を JSON またはファイルで指定する。実行設定を含むため信頼できるものだけ使う | — |
| `--setting-sources 値` | 自動設定の読み込み元を user、project、local からカンマ区切りで選ぶ | — |
| `--trust-project` | 今回に限りプロジェクトの実行設定を信頼する。先に内容を確認する | — |
| `--bare` | 自動設定、プロジェクト指示、スキル、保存済みキー等を読み込まない。履歴保存は別に制御する | — |
| `--safe-mode` | プロジェクトの自動設定や指示、フック、MCP、プラグイン等を止める | — |
| `--restricted` | シェル、Web、LSP、MCP などのツールを制限する。ファイルの編集やモデルへの送信は可能 | — |
| `--local-models-only` | 組み込みのモデル API の接続先を 127.0.0.1 と [::1] に限定し、クライアントからのリレー推論を止める | — |
| `--sandbox` | Bash を Linux の bubblewrap 内で実行する。隔離できない場合は拒否する | — |
| `--code-mode` | Node.js 22.13 以降の JavaScript REPL ツールを有効にする | — |
| `--add-dir 値` | ファイル操作を認めるディレクトリを追加する。複数回指定できる | — |
| `--permission-mode default/acceptEdits/plan/auto/dontAsk/bypassPermissions` | 確認と実行権限の初期モードを選ぶ | — |
| `--dangerously-skip-permissions` | bypassPermissions で開始する。通常の確認が省略されるため隔離済みの環境向け | — |
| `--allow-dangerously-skip-permissions` | 対話中に /mode bypassPermissions を選べるようにする | — |
| `--allowedTools 値` | 指定した操作を事前に許可する。例は Read や Bash(git status) | `--allowed-tools` |
| `--disallowedTools 値` | 指定した操作を拒否する。例は Bash や Read(./secret/**) | `--disallowed-tools` |
| `--ask-tools 値` | 指定した操作を実行する前に確認する | — |
| `--require-tools NAMES` | 本体の依頼中に成功が必要なツール名を指定する。権限は増えない | — |
| `--tools NAMES` | 利用対象をカンマ区切りで絞る。default で既定、空文字列で無効 | — |
| `--permission-prompt-tool 値` | 許可判断を委ねる MCP ツール名、または標準入出力で確認する stdio を指定する | — |
| `--permission-prompts host/deny/stdio` | 確認方法を標準の対話、拒否、標準入出力から選ぶ。stdio は stream-json の入出力が必要 | — |
| `--mcp-config 値` | 信頼する MCP サーバー設定を JSON またはファイルで加える | — |
| `--strict-mcp-config` | 他の設定からの MCP サーバー追加を制限する | — |
| `--channels 値` | 受信を許可する MCP チャンネルを明示する | — |
| `--dangerously-load-development-channels 値` | 開発用の MCP チャンネルからメッセージを受け取る。信頼できるサーバーに限定する | — |
| `--chrome` | 設定済みの Chrome 用 MCP ブリッジを使うかどうかを選ぶ | `--no-chrome` |
| `--ide` | 設定済みの IDE ブリッジまたは単一の LSP に接続する | — |
| `--plugin-dir 値` | 信頼するローカルのプラグインを追加する | — |
| `--plugin-dir-no-mcp 値` | MCP サーバー定義を除いてローカルのプラグインを加える。フック等は有効 | — |
| `--plugin-url 値` | HTTPS の ZIP を一時プラグインとして信頼し読み込む。末尾に #sha256=ハッシュ を指定できる | — |
| `--disable-slash-commands` | スラッシュコマンドの解釈を止める | — |
| `--no-file-mentions` | @ファイル名や行指定を文字列のまま送る。内容を自動添付しない。Read の権限は変更しない | — |
| `--init` | 初期化用の Setup フックを実行してからセッションを始める | — |
| `--init-only` | 初期化用のフックを実行し、通常のモデル依頼を始めず終了する | — |
| `--maintenance` | 保守用の Setup フックを実行してからセッションを始める | — |
| `--input-format text/stream-json` | 標準入力を通常のテキストか改行区切りの SDK メッセージとして読む | — |
| `--await-initialize` | 信頼した標準入力から最初に SDK の initialize 要求を受け取る。入出力とも stream-json が必要 | — |
| `--initialize-fields settings` | initialize 要求の settings をセッション作成前に読み込む。--await-initialize が必要 | — |
| `--output-format text/json/stream-json` | 結果をテキスト、JSON、または改行区切りのイベントで出力する | — |
| `--json-schema 値` | 最終回答の JSON Schema を直接、またはファイルで指定する | — |
| `--include-partial-messages` | stream-json 出力に生成途中のイベントを含める | — |
| `--replay-user-messages` | 入力したユーザーメッセージを出力イベントにも含める | — |
| `--forward-subagent-text` | 子エージェントのテキストを親側に転送する | — |
| `--include-hook-events` | フックの実行イベントを出力に含める | — |
| `--prompt-suggestions` | 追加のモデル呼び出しで次の依頼を提案する。-p --output-format stream-json --verbose が必要 | — |
| `--verbose` | 実行の詳細を出力する | — |
| `--debug` | 診断イベントをユーザー用ディレクトリの debug.jsonl に追記する | — |
| `--debug-file 値` | 診断イベントを指定ファイルに追記する。機微な内容が含まれ得る | — |
| `--ax-screen-reader` | 端末での文字色の装飾を止める | `--no-color` |
| `--tui classic/fullscreen` | 端末の表示を通常の対話か全画面から選ぶ。全画面には対話端末が必要 | — |

## 組み込みツール

`kiso help tools` で 61 件を表示します。

`kiso help Edit --output-format json` で入力スキーマを取得できます。条件付きの必須項目や実行時の制限はこの表では省略しています。

| 入力 | 説明 | 必須 | 任意 |
|---|---|---|---|
| `Read` | ファイル、画像、PDF、ノートブック、ディレクトリを読む。行番号は 1 から始まる | `file_path` | `offset`、`limit`、`pages` |
| `Write` | ファイルを作成する。既存ファイルの上書きには事前の読み取りが必要 | `file_path`、`content` | — |
| `Edit` | 読み取ったファイル内の一致する文字列を置換する。通常は 1 か所だけを指定する | `file_path`、`old_string`、`new_string` | `replace_all` |
| `MultiEdit` | 同じファイルに対する複数の置換を順に検証してからまとめて書き込む | `file_path`、`edits` | — |
| `NotebookEdit` | Jupyter のセルを ID または 0 からの番号で選び、挿入・削除・置換する | `notebook_path` | `cell_id`、`cell_number`、`new_source`、`edit_mode`、`cell_type` |
| `Glob` | ファイル名のパターンで検索する。**/ は 0 階層以上に一致する | `pattern` | `path`、`limit` |
| `Grep` | ファイル内容を Python 正規表現で検索し、パス、行、件数を返す | `pattern` | `path`、`glob`、`type`、`output_mode`、`context`、`ignore_case`、`multiline`、`head_limit`、`offset`、`-i`、`-n`、`-A`、`-B`、`-C` |
| `Bash` | 作業ディレクトリでシェルを起動する。タイムアウトはミリ秒 | `command` | `description`、`timeout`、`run_in_background` |
| `PowerShell` | pwsh でコマンドを実行する。タイムアウトはミリ秒 | `command` | `description`、`timeout`、`run_in_background` |
| `REPL` | Node.js でツールを呼び出す JavaScript を実行する。明示的な有効化が必要 | `code` | `timeout`、`args` |
| `Monitor` | コマンドを裏で実行し、出力行を通知として取り込む | `command` | `description`、`timeout`、`run_in_background` |
| `TaskOutput` | バックグラウンド処理の状態と出力を取得する。待ち時間はミリ秒 | `task_id` | `block`、`timeout` |
| `TaskStop` | コマンド、監視、子エージェントの処理を止める | `task_id` | — |
| `TaskCreate` | 共有タスクを作成する | `subject`、`description` | `activeForm`、`metadata`、`owner` |
| `TaskList` | 共有タスクの担当者、状態、依存関係を確認する | — | — |
| `TaskGet` | タスク ID で詳細を取得する | `taskId` | — |
| `TaskUpdate` | タスクの進捗、担当、依存関係を更新する | `taskId` | `status`、`addBlocks`、`addBlockedBy`、`subject`、`description`、`activeForm`、`metadata`、`owner` |
| `TodoWrite` | 共有のチェックリストを書き換える | `todos` | — |
| `EnterPlanMode` | 変更を制限した計画モードに入る。設定があれば計画用モデルに切り替える | — | — |
| `ExitPlanMode` | 実装計画を提示し、編集開始の承認を求める | `plan` | `allowedPrompts` |
| `AskUserQuestion` | ユーザーに 4 件までの質問を提示し、回答を受け取る | `questions` | — |
| `WebFetch` | 公開 URL からテキストを取得する。取得結果は外部由来の情報として扱う | `url` | `prompt` |
| `CodeHost` | 利用者が固定した PR の状態を取得する。投稿、スレッド解決、失敗した CI の再実行は明示的な有効化と操作ごとの承認が必要 | `action` | `body`、`thread_id`、`check_id` |
| `WebSearch` | Web 検索を行いタイトルや要約、URL を取得する。検索サービスの制限を受ける | `query` | `allowed_domains`、`blocked_domains` |
| `LSP` | 設定した言語サーバーに定義や参照などを問い合わせる。位置指定は 1 から始まる | `operation`、`filePath` | `line`、`character`、`query` |
| `Skill` | 名前でスキルを読み、手順を会話に取り込む | `skill` | `args` |
| `ListSkills` | モデルから呼び出せるスキルと説明を調べる | — | — |
| `SearchSkills` | インストール済みのスキルを検索する | `query` | — |
| `ListPlugins` | 現在読み込まれているプラグインを一覧表示する | — | — |
| `SearchPlugins` | 設定したローカルカタログでプラグインを検索する | `query` | — |
| `ListConnectors` | 設定済み MCP サーバーの接続状態を確認する | — | — |
| `SearchMcpRegistry` | 登録した MCP カタログを検索する | `query` | — |
| `SuggestConnectors` | 接続候補をユーザーに示す。自動では有効化しない | `names`、`reason` | — |
| `SuggestPluginInstall` | ローカルカタログからプラグインを提案する。インストールには別操作が必要 | `names`、`reason` | — |
| `SuggestSkills` | 利用者が起動できるスキルを提案する | `names`、`reason` | — |
| `propose_skills` | 新しい手動起動用スキルの草案を提案する。保存はユーザーが決める | `name`、`description`、`instructions` | — |
| `MemoryRead` | プロジェクトの永続メモを取得する | — | `name` |
| `MemoryWrite` | 後の会話でも使うプロジェクト情報を保存する。機密情報を記録しない | `content` | `name`、`append` |
| `Agent` | 独立した文脈で子エージェントに作業を依頼する | `prompt` | `description`、`subagent_type`、`name`、`model`、`run_in_background`、`isolation`、`resume`、`team_name`、`schema`、`effort` |
| `Advisor` | 設定した別モデルにツールなしで相談する | `question` | `context` |
| `ListAgents` | 子エージェントの種類と現在のメンバーを表示する | — | — |
| `SendMessage` | チーム内の名前または ID を指定してメッセージを送る | `to`、`message` | — |
| `SubagentHandback` | 子エージェントが作業を終えて親に結果を返す | `message` | — |
| `ReadNotifications` | 未読のメッセージやバックグラウンドの結果を受け取る | — | — |
| `Workflow` | 独立した子エージェントの手順を並行して実行し、結果をまとめる | `steps` | `parallelism`、`run_in_background` |
| `EnterWorktree` | 独立した Git 作業ツリーを作って移動する | — | `name` |
| `ExitWorktree` | 元の作業場所に戻る。既定では作業ツリーを保持する | — | `action` |
| `CronCreate` | 5 項目の cron 式で対話セッション内の実行を予約する | `cron`、`prompt` | `recurring` |
| `ScheduleWakeup` | 秒数を指定して 1 回限りの通知を予約する | `delaySeconds` | `prompt` |
| `CronList` | セッション内の予定を取得する | — | — |
| `CronDelete` | 予約を ID で取り消す | `id` | — |
| `ListMcpResourcesTool` | MCP サーバーが公開するリソースを列挙する | — | `server` |
| `ReadMcpResourceTool` | サーバー名と URI で MCP リソースを読み込む | `server`、`uri` | — |
| `WaitForMcpServers` | MCP の接続状態と検出したツールを表示する | — | `servers` |
| `McpEvents` | バッファーに届いた MCP の通知を受け取る | — | — |
| `ToolSearch` | キーワードまたは select:名前 でツールを選び、後続の要求で定義を使えるようにする | `query` | `max_results` |
| `ReportFindings` | コードレビューの指摘を構造化データで返す | `findings` | — |
| `PushNotification` | ローカルの利用者に通知を表示する | `message` | `title` |
| `Artifact` | 既存の HTML をローカル成果物として提示する。アップロードはしない | `file_path` | `title` |
| `SendUserFile` | 作業範囲内のファイルをローカルパスで提示する。アップロードはしない | `file_path` | — |
| `EndConversation` | 最終メッセージを返して現在の依頼を終了する | `message` | — |

## フックイベント

`kiso help hooks` で 35 件を表示します。

| 入力 | 説明 |
|---|---|
| `SessionStart` | セッションを新規開始または再開したとき |
| `Setup` | 初期化やメンテナンスの指定があるとき |
| `InstructionsLoaded` | プロジェクト指示やルールを読み込んだとき |
| `UserPromptSubmit` | ユーザーの依頼を受け付けたとき |
| `UserPromptExpansion` | スキルなどの手順を入力として展開したとき |
| `PreSkillShellCommand` | スキル内のシェル展開を実行する前 |
| `MessageDisplay` | モデルの回答本文が表示対象になったとき |
| `PreToolUse` | ツールの実行前。入力を変更した場合は再検査する |
| `PermissionRequest` | 操作の承認を求めるとき |
| `PostToolUse` | ツールの実行が成功した後 |
| `PostToolUseFailure` | ツールの実行に失敗した後 |
| `PostToolBatch` | 同じ応答のツール呼び出しを一通り処理した後 |
| `PermissionDenied` | ツール操作が拒否されたとき |
| `Notification` | ユーザーに通知を表示するとき |
| `SubagentStart` | 子エージェントの開始時 |
| `SubagentStop` | 子エージェントの終了時 |
| `TaskCreated` | タスクを作成するとき |
| `TaskCompleted` | タスクを完了するとき |
| `Stop` | モデルが依頼を完了しようとするとき |
| `StopFailure` | エラーにより依頼が中断されたとき |
| `Interrupt` | 処理の中断時 |
| `TeammateIdle` | チームメンバーの待機時 |
| `ConfigChange` | 設定やスキルのファイルの変更を検知したとき |
| `CwdChanged` | 作業ディレクトリが変わったとき |
| `DirectoryAdded` | 作業範囲にディレクトリが追加されたとき |
| `FileChanged` | 監視対象のファイル変更を検知したとき |
| `WorktreeCreate` | Git 作業ツリーを作成するとき |
| `WorktreeRemove` | Git 作業ツリーを削除するとき |
| `PreCompact` | 会話の要約を開始する前 |
| `PostCompact` | 会話の要約が完了した後 |
| `PreModelSwitch` | 接続先やモデルを切り替える前。拒否または確認を求められる |
| `PostModelSwitch` | 接続先やモデルを切り替えた後 |
| `SessionEnd` | セッションを終了するとき |
| `Elicitation` | MCP サーバーが利用者に情報の入力を求めたとき |
| `ElicitationResult` | MCP の入力依頼に対する回答が決まったとき |

生成元は `kiso/help_ja.py` と実装の登録情報です。`python3 -S scripts/compat.py --write` で再生成できます。
