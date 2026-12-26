# Kiso Code 操作ガイド

[最初に読む](../README.md) · [作業の流れと画面例](WORKFLOWS.md) · [接続先](MODELS.md) · [Python と自動化](SDK.md) · [安全な運用](../SECURITY.md) · [互換性](COMPATIBILITY.md)

例は POSIX シェルで `kiso` コマンドを使っています。uv では `uv run kiso`、単体版では `python3 /保存先/kiso.pyz` に置き換えられます。[.env での認証方法](MODELS.md#env-からの認証)はどの起動方法でも共通です。日本語入力には UTF-8 の端末を推奨します。コマンド名は英語です。`--help` は起動オプション、対話中の `/help` は読み込んだスキルや MCP プロンプトを含む一覧です。

## 使い方を日本語で調べる

`kiso help 検索語` はプロジェクトの設定やフックを読み込まず、モデルにも接続せずに検索します。名前が一致するとその項目を優先します。それ以外は説明にも部分一致で検索します。起動済みの対話では `/help 検索語` です。

```sh
kiso help モデル
kiso help /agents
kiso help agents
kiso help --plan-model
kiso help Edit --output-format json
```

`/agents` は対話中の子エージェント、`kiso agents` はバックグラウンドのワーカーを扱います。`kiso help tools` は組み込みツールの一覧です。管理コマンド自体を調べるときは `kiso help kiso tools` とします。ほかに `cli`、`commands`、`skills`、`options`、`hooks`、`all` を指定できます。`--output-format json` では常に項目の配列を返し、ツールには入力の JSON Schema を付けます。

[コマンド早見表](COMMANDS.md)と同じ説明が単体版にも含まれます。拡張の有無、許可モードや環境により使えない項目もあります。

## まず手元で試す

```sh
# カレントディレクトリ内のファイル名を確認するだけのオフラインデモ
kiso --bare --demo --no-session-persistence --tools Glob -p '一覧'

# ローカルで読み取りから始める。事前にモデルのサーバーを起動しておく
kiso models list --backend ollama
kiso --backend ollama --model qwen3:8b --name onboarding \
  --bare --restricted --tools 'Read,Glob,Grep'
```

対話中の入力例です。

```text
/status
@README.md を手掛かりに、テストの起動方法と根拠を教えて
/context
/usage
/branch check-tests
/model 別のモデルID
既存のテストでカバーしていない条件を調べて
/exit
```

同じサーバーの別モデルには `/model ID`、別の接続先には `/model 名前:ID` か `/backend プロファイル名` を使います。変更後の最初の依頼で以前の履歴も送られます。`/branch` は履歴を複製します。以前の会話を渡さない場合は `/clear` を使います。接続先ごとにプロジェクトや状態の置き場も分離したい場合は `--cwd` と `--home` を別々に指定します。

編集が必要になったら、作業内容とアクセス範囲を決め直して再開します。`--tools` はプロセス起動時の上限です。以下の設定では通常ファイルの編集には毎回確認が入ります。

```sh
kiso --resume onboarding --backend ollama --model qwen3:8b \
  --bare --restricted --tools 'Read,Glob,Grep,Write,Edit,MultiEdit'
```

```text
@src/greeting.py の引数が空のときに、わかりやすい例外を返すようにして
/diff
/undo
```

Git で管理している場所では `/diff` で作業ツリー全体を確認できます。Git がなくても `/diff session` でエージェントが記録した変更を確認できます。ソース ZIP の [サンプルプロジェクト](../examples/project/CLAUDE.md) には実際に試せる `src/greeting.py` が入っています。

## 端末とブラウザ

### 通常の端末

- `@src/main.py` または `@"dir with spaces/file.txt"` で読み取り可能なファイルを添付します。1 回に最大 12 個までです。メールアドレスの途中の `@` は展開されません。
- `@src/main.py#L10-L30` は 10〜30 行目だけを添付します。`--no-file-mentions` で自動添付を止められます。`/map 名前` で定義の範囲を確認できます。[操作例と対象範囲](NAVIGATION.md) を参照してください。
- `@src/ma` に続けて Tab を押すと、閲覧できるパスを補完します。`*`、`?`、`[` はファイル名として扱います。全画面では空白を含むパスも引用符の中で続けて補完できます。
- `!git status --short` はローカルで Bash ツールを呼びます。許可の判定を通り、コマンドと出力が会話に記録されます。秘密情報の表示には使わないでください。
- 行末の `\` と Enter で次行へ進みます。readline があれば Tab 補完、矢印、Ctrl+R と `/vim` が使えます。`/focus` はツール表示を抑えます。`/color plain`、`--no-color`、`--ax-screen-reader` を指定すると端末の色を抑制します。
- `/statusline` で接続中のモデル、作業場所、モードなどを確認できます。`statusLine.command` を設定すると、プロセスの状態が JSON でそのコマンドの標準入力に渡ります。
- 処理中の Ctrl+C で中断、入力待ちの Ctrl+D または `/exit` で終了します。既に完了した変更や発生した API 料金は巻き戻りません。

### 全画面

`kiso --tui fullscreen` または `/tui fullscreen` で curses の全画面に移ります。`/tui classic` で通常の端末へ戻ります。TTY が必要です。環境によっては curses や readline が Python と別配布です。

| 操作 | キー |
| --- | --- |
| 送信、処理中なら待ち行列へ追加 | Enter |
| 改行 | Alt+Enter、Ctrl+J、対応端末では Shift+Enter |
| 補完、権限モードを順に切り替え | Tab、Shift+Tab |
| モデル選択、会話の再開、復元 | Alt+P または `/model`、`/resume`、`/rewind` または空欄で Esc 2 回 |
| 会話とツールの記録、タスク一覧 | Ctrl+O、Ctrl+T |
| 推論量の増減 | Ctrl+X の後に `=` または `-`。対応端末では Shift+↑・↓ |
| 子エージェントの停止 | Ctrl+X の後に Ctrl+K。今の会話に属するバックグラウンドの子に停止を要求 |
| 複数行の移動と入力履歴、履歴検索 | ↑・↓、Ctrl+R。入力の端で履歴に移る |
| 下書きを退避・復元、入力の取り消し | Ctrl+S、Ctrl+_ |
| 外部エディタで下書きを編集 | Ctrl+G または Ctrl+X の後に Ctrl+E |
| 画像の貼り付け、最後に添付した画像の取り外し | Ctrl+V、Ctrl+X の後に Backspace |
| 行頭・行末、カーソルの前後の削除 | Ctrl+A・E、Ctrl+U・K。Home と End は下書きの先頭と末尾 |
| 空白まで削除、削除した文字を貼り戻す、前の削除内容に切り替える | Ctrl+W、Ctrl+Y、直後に Alt+Y |
| 単語の移動、前後の単語の削除 | Alt+B・F、Alt+Backspace・D。英数字や日本語の連続を 1 つの単語とみなす |
| 表示をスクロール、最新へ戻る | PgUp・PgDn またはホイール、Ctrl+L |
| 操作を表示、実行を中断、終了 | 空欄で `?`、Esc または Ctrl+C、空欄で Ctrl+D |

`/scroll-speed 5` でスクロール量を変更できます。許可の入力欄と通常の下書きは分かれています。端末ごとに修飾キーや全角文字の表示幅が異なる場合があります。`/keybindings` は利用可能なキーを表示します。

選択画面では文字を入力して候補を絞り、↑・↓ と Enter で選びます。Esc で戻ります。モデルの選択画面ではユーザーのプロファイル、別名、利用できる接続方式を表示します。対応先では「接続先のモデルを探す」または Ctrl+L で、表示中の接続先に一覧取得を依頼できます。通常の依頼の下書きはこの操作では送信されません。会話そのものを切り替えると表示と入力履歴、退避した下書きはリセットされます。

外部エディタは端末起動時の `VISUAL`、なければ `EDITOR` を使います。プログラムと引数を指定します。シェル構文は使えません。非公開の一時ディレクトリ内に UTF-8 の下書きを作り、エディタが正常終了したときだけ読み戻します。エディタ独自の保存履歴やバックアップには注意してください。

画像は端末を実行しているマシンのクリップボードから取得します。Linux は `wl-paste` または `xclip`、macOS は `osascript`、WSL は `powershell.exe` も利用できます。4 枚、合計 5 MiB までで、通常の依頼で Enter を押すまでモデルには送信しません。承認欄、ローカルコマンド、実行中の待ち行列には画像を送れません。SSH 先に手元のクリップボードは自動転送されません。画像ファイルを `@image.png` で添付する方法もあります。画像の履歴保存とメタデータの扱いはブラウザ画面と同じです。

### キーの割り当て

全画面はユーザーの `~/.kiso/keybindings.json` を読みます。`--home` や `KISO_HOME` を指定した場合はそのディレクトリです。たとえば次の設定では Ctrl+F でモデルを選び、Ctrl+K の後に Ctrl+E で外部エディタを開き、Ctrl+S の割り当てを解除します。

```json
{
  "bindings": [
    {
      "context": "Chat",
      "bindings": {
        "ctrl+f": "chat:modelPicker",
        "ctrl+k ctrl+e": "chat:externalEditor",
        "ctrl+s": null
      }
    },
    {
      "context": "Select",
      "bindings": {
        "alt+j": "select:next",
        "alt+k": "select:previous"
      }
    }
  ]
}
```

変更は約 1 秒間隔で確認します。JSON の構文エラーでは直前の設定を保持します。`/keybindings` に現在の割り当てと警告を表示します。キーは最大 4 個の連続入力に対応し、次のキーまで 3 秒で解除します。連続入力の先頭にしたキーは単独の操作には使えなくなる場合があります。Ctrl+C、Ctrl+D などは予約済みです。

`Global`、`Chat`、`Select`、`ModelPicker`、`Transcript`、`MessageSelector`、`DiffDialog`、`Scroll`、`Help` の一部に対応します。[利用できる操作名](../kiso/keybindings.py)の `ACTIONS` から選びます。任意のシェルコマンドの登録、承認・質問欄の変更、端末が区別できないキーの割り当てには対応しません。

`importClaudeUserSettings` を有効にすると `~/.claude/keybindings.json` の対応する操作も先に読みます。プロジェクト側のファイルは読みません。`--bare`、`--safe-mode`、または `--setting-sources` から `user` を外した場合は既定のキーで動作します。

### ローカルの操作画面

[デスクトップ版](DESKTOP.md) は `uv run --locked --extra desktop kiso-desktop` で起動します。メニューの **ファイル → 終了** またはウィンドウを閉じる操作で、すべてのタブのローカルサーバーも終了します。以下はブラウザ版の例です。

```sh
kiso --web --demo
kiso --web --settings examples/settings.json --backend local --port 8765
```

上記はどちらか 1 行を使います。通常の対話環境での `kiso`、`kiso --desktop`、ソースの `Kiso.pyw` では PySide6 があればデスクトップ版が開きます。`--web` では、指定がなければ空きポートを使います。終了はサイドバーの「Kiso を終了」です。タブを閉じてもサーバーは停止しません。`kiso serve --port 0` の場合は表示された秘密の URL を手元で開き、起動した端末で Ctrl+C を押して終了します。URL はセッションの操作権を与えるので、転送や画面共有に注意してください。

![ローカルセッションの画面](assets/panel.png)

現在のサーバー内でモデルを替えるには「接続先のモデルを探す」を押します。対応 API は Anthropic、OpenAI の 2 形式、Gemini、Ollama です。表示するたびに一覧を問い合わせ、選択時は取得済みの ID のみを受け付けます。[スマートフォン幅の選択画面](assets/model-picker.png)を参照してください。別プロファイルへの変更後は、その接続先へも次の依頼に過去の会話を含めて送信します。

「資料」から Markdown・テキスト・CSV・TSV・Word・Excel・PowerPoint を読み込めます。入力欄のクリップやドロップでは、PNG、JPEG、GIF、WebP、PDF にも対応します。最大 4 件、合計 5 MiB、抽出本文は合計 10 万文字までです。送信前に送信先と添付を確認してください。添付は通常の会話と業務スキルで利用できます。[業務スキル、資料の編集、対応形式と制限](WORKSPACE.md)も参照してください。

送信時には画像・PDF のデータをそのまま処理します。メタデータは削除しません。プロジェクトの中にコピーは作りませんが、会話の保存が有効なら履歴に残ります。再開やモデル切り替え後も同じです。内容を送ってよいモデルとプロジェクトを選び、保存を避けたい場合は `--no-session-persistence` で起動してください。受け取れる形式とサイズはモデルによっても異なります。

画面では入力、途中出力、停止、編集差分の承認、単一・複数選択への回答、タスク表示、権限とプロファイルの切り替えを行えます。[狭い画面での承認例](assets/approval-mobile.png) も収録しています。`/help` でブラウザ用コマンドを確認できます。`/diff` では読み取り可能な追跡対象だけを表示します。`/undo` と `/rewind 番号 both` は復元を別途確認します。承認に 10 分以上応答がないとその要求は拒否されます。

`--remote-control`、`--rc`、`--desktop` もループバック用です。通常の端末で `/rc` を入力すると、同じ会話を一時的にブラウザから操作できます。Ctrl+C で戻ります。Anthropic アカウントへの接続、インターネットへの公開、自動的なブラウザ起動は行いません。

## 設定と信頼の範囲

プロジェクトのルートは `--cwd` または現在位置から上に探した Git ルートです。見つからなければ現在位置を使います。既定の状態ディレクトリは `~/.kiso` で、`KISO_HOME` または `--home` で変更できます。

| 読み込む順 | 位置 | 用途 |
| --- | --- | --- |
| 1 | `~/.kiso/settings.json` | 共通設定、プロファイル、信頼するプロジェクト |
| 2 | `.claude/settings.json`、`.kiso/settings.json` | 信頼済みリポジトリの共有設定 |
| 3 | `.claude/settings.local.json`、`.kiso/settings.local.json` | 信頼済みリポジトリのローカル上書き |
| 4 | `--settings FILE` または JSON オブジェクト | 自分で指定した追加設定 |

辞書は再帰的にマージし、設定ファイル間の配列は原則として連結します。明示的な起動オプションと権限による制限も適用します。プロジェクト側から `profiles`、`model`、`backend`、`baseUrl`、`environments`、`voiceCommand` などを直接設定することはできません。`--settings` は信頼した入力として扱います。

- `kiso config`、`/config`、`/privacy-settings` で設定元と送信先を点検できます。値の一部を隠しますが、任意のコマンド文字列や URL 内の秘密を完全に検出する機能はありません。
- `--trust-project` は今回だけプロジェクトの実行設定を有効にします。`kiso trust` はルートのパスをユーザー設定に保存します。解除は `kiso untrust` です。ブランチやリポジトリの内容が変わっても、同じパスの信頼は残ります。
- `--setting-sources user,project,local` で自動設定の読み込み元を絞れます。スキルや指示ファイルの読み込みは別です。`"importClaudeUserSettings":true` をユーザー設定に書くと `~/.claude` も参照します。
- `--bare` は自動の設定ファイル、プロジェクト指示、保存済みキー、スキル等を省きます。環境変数、自分で指定した設定、拡張、履歴保存は別に適用されます。
- `--safe-mode` はプロジェクトの自動設定や指示、フック、MCP、プラグインなどを止めます。`--restricted` はさらにシェル、Web、ワークツリー、LSP などの実行ツールを制限します。`--restricted` 単独では指示やスキルを読み込めます。どちらも許可されたファイルの編集とモデル通信は可能です。
- `--disable-slash-commands` を指定するとスラッシュ入力を通常のテキストとして扱います。機密情報をコマンドに付けて入力しないでください。
- `/restart` は設定を読み直して同じ会話を再開します。永続化を有効にし、バックグラウンド処理とタイマーを終了してから使います。`--script` の再開時は新しく応答ファイルを指定してください。

## ツールの権限

`--tools` はモデルに利用させるツール名の集合、`--allowed-tools` は事前に許可する規則、`--ask-tools` は必ず確認する規則、`--disallowed-tools` は拒否規則です。`--tools ''` はツールを無効にします。複数の名前はコンマ区切りで 1 引数にまとめます。権限規則のオプションは繰り返し指定できます。

```sh
kiso --backend ollama --permission-mode dontAsk \
  --tools 'Read,Glob,Grep,Write,Edit,Bash' \
  --allowed-tools 'Edit(/src/**)' --allowed-tools 'Bash(git status --short)' \
  --ask-tools 'Edit(/src/public.py)' --disallowed-tools 'Read(**/private/**)' \
  -p 'src 内の関数に日本語のドキュメント文字列を追加して'
```

この例では `src/public.py` は確認が必要なため、非対話実行で変更できません。`Write` は `Edit` 規則の対象ですが、`--tools Edit` だけで `Write` も有効になるわけではありません。

| モード | 基本動作 |
| --- | --- |
| `default` | 通常のローカル読み取り、タスク管理などは自動許可。変更やプロセス起動等を確認 |
| `acceptEdits` | 一般ファイルの編集を自動許可。保護対象は確認 |
| `plan` | 直接の編集、シェル、Web などを無効化。計画の終了は確認が必要 |
| `dontAsk` | 未許可の確認を拒否。無人実行向け。明示した許可規則は利用可能 |
| `auto` | 通常編集とごく短い既定コマンドを許可。`autoClassifier` が有効な場合は一部をモデルで判定 |
| `bypassPermissions` | 通常確認を広く省略。明示的な拒否、作業範囲、保護対象などは維持 |

自動判定は安全性の保証になりません。`permissions.disableBypassPermissionsMode` を `"disable"` にすると確認省略モードを無効にできます。`/mode` は選択状態を表示します。`/permissions deny Edit(/generated/**)` などで今回の会話に規則を追加できます。

1. 利用できるツール、モード、作業ディレクトリを先に制限します。原則として `deny`、`ask`、`allow` の順に照合します。親の制約を子エージェントにも引き継ぎます。
2. `Read` の規則は Grep、Glob、LSP にも、`Edit` は Write、MultiEdit、NotebookEdit にも、`Bash` は Monitor にも適用します。読み取りを拒否したパスにはファイルツールで書き込めません。
3. `/src/**` はプロジェクトのルートから、`./src/**` は現在位置から、`~/` はユーザーホームから、POSIX の `//tmp/**` は OS のルートからの指定です。単一の `*` はパスの区切りを越えません。`--add-dir PATH` や `/add-dir PATH` で作業範囲を追加できます。
4. `WebFetch(domain:docs.example.org)`、`Agent(Explore)`、`Skill(check-api)`、`mcp__docs__search` のように対象を指定できます。`mcp__docs` はそのサーバーの全ツールに一致します。
5. シェルのワイルドカード許可では複合構文を一部除外しますが、コマンドの意味や呼び出し先まで検証しません。`Bash(*)`、`Bash(python *)`、`Bash(git *)` は広い実行権限になります。新しいリポジトリでは `--tools 'Read,Glob,Grep'` を推奨します。

[安全な運用](../SECURITY.md) で、秘密ファイル、サンドボックス、シェルからのアクセス、子プロセス、プロンプトインジェクションの扱いを説明しています。

### 自動モードの判定を確認する

`kiso auto-mode defaults` で Kiso の判定用の指針、`kiso auto-mode config` でユーザー設定を反映した内容を表示します。`--label Credentials` のように項目の先頭で検索できます。`kiso auto-mode critique` は重複や矛盾、組み込み規則の置き換えをローカルで点検します。これらのコマンドはモデルに接続しません。

`auto` では `Bash` 全体や `Bash(python *)` など、シェル系のワイルドカード許可を保留します。`Bash(git status --short)` のような完全一致の許可は有効です。`autoMode.classifyAllShell` を有効にすると、シェルの完全一致許可や `pwd` 等の短いコマンドも自動判定の対象になります。明示的な拒否や確認が優先されます。判定できない操作は許可されません。

次の例は `~/.kiso/settings.json` または自分で指定した `--settings` に置きます。`autoClassifier` と `autoMode` は信頼済みプロジェクトからも取り込みません。

```json
{
  "autoClassifier": true,
  "autoMode": {
    "classifyAllShell": true,
    "hard_deny": ["$defaults", "外部への公開やデプロイは認めない"],
    "soft_deny": ["$defaults", "大きなモデルをダウンロードする処理"],
    "allow": ["$defaults", "手元の読み取り専用の構文検査"],
    "environment": ["$defaults", "開発用の一時プロジェクト"]
  }
}
```

`autoClassifier` が真のとき、必要な自動判定では同じモデルにツール名、入力、直近の会話、指針を送り、追加費用が発生することがあります。リストの `"$defaults"` はその項目の組み込み指針を表します。省くと入力したリストだけを使います。**自然文の指針はモデルへの判断材料です。** 常に拒否する操作は `permissions.deny` で指定し、必要に応じて OS 側でも隔離してください。

`/auto-mode-setup 説明` は今の会話だけに環境情報を追加します。`kiso auto-mode reset --dry-run` でリセット対象を確認できます。`kiso auto-mode reset` は確認後、ユーザー設定の `autoMode` だけを取り除きます。`autoClassifier` の有効・無効とファイルの許可は変えません。

## 作業中の道具

`kiso tools` で使えるツール名、`kiso tools --output-format json` で引数のスキーマを確認できます。設定した MCP サーバーの探索も行います。ツールの定義は [catalog.py](../kiso/catalog.py)、実行と共通の認可経路は [tools.py](../kiso/tools.py) にあります。

| 分類 | ツールと動作 |
| --- | --- |
| 読む | `Read` は行番号と行数を指定できます。ディレクトリ、Jupyter、画像、PDF にも対応します。通常ファイルは 8 MiB までです |
| 探す | `Glob` は `**/*.py` などを更新時刻順で検索。`Grep` は Python の正規表現を時間制限付きの別プロセスで実行します。`.gitignore`、`.ignore`、`.kisoignore` の基本パターンを反映します |
| 書く | `Write`、`Edit`、`MultiEdit`、`NotebookEdit`。既存ファイルの操作にはまず読み取りが必要です。`Edit` の対象が複数一致すると、明示的に全置換にした場合以外は停止します |
| 実行する | `Bash`、`PowerShell`。タイムアウトはツール引数ではミリ秒です。`run_in_background`、`Monitor`、`TaskOutput`、`TaskStop` を組み合わせられます |
| 質問・計画 | `AskUserQuestion` は最大 4 問。`EnterPlanMode` と `ExitPlanMode` で計画を作り、続行の許可を求めます |
| 調査・レビュー | `WebSearch`、`WebFetch`、`ReportFindings`。`--advisor MODEL` はツールなしの別モデルに意見を求める `Advisor` を有効にします |
| 成果物 | `Artifact` は既存の HTML、`SendUserFile` は既存のローカルファイルを登録してパスを示します。`/artifacts` は現在位置の HTML を表示します。アップロードは行いません |
| 大量の拡張 | `ToolSearch` で後から定義を読み込めます。`toolSearchThreshold` は既定 16、負値で MCP の遅延を解除します。`compactTools` も指定できます |

画像は PNG、JPEG、GIF、WebP の内容を認識して渡します。モデルや API によって対応が異なります。PDF は `pdftotext` があれば既定で先頭 20 ページ、`pages` 指定で連続 20 ページ以内のテキストを取り出します。ない場合は PDF 全体を添付し、ページ指定はエラーになります。Ollama の画像 API には PDF をそのまま渡せないため、Poppler を利用してください。

Web 検索は `KISO_SEARCH_URL` に設定した SearXNG の JSON 検索エンドポイント、`BRAVE_SEARCH_API_KEY` が有効な Brave Search、公開 HTML 検索の順で方式を選びます。結果の取得にはネットワーク接続が必要です。検索サービスの制限やページ構造の変化で失敗することがあります。`WebFetch` は公開 URL が対象で、JavaScript を実行しません。`webSummarize` を有効にすると要約用に追加のモデル呼び出しが発生します。

## 会話、差分、復元

| 目的 | 操作 |
| --- | --- |
| 作成、名前変更、一覧 | `kiso --name trial`、`/rename 名前`、`/sessions`、`kiso sessions` |
| 再開 | `kiso --continue`、`kiso --resume ID_OR_NAME`、`/resume ID_OR_NAME`。同じプロジェクト内で探します |
| 分岐 | `/branch 別案`、`/fork 新しい依頼`、`kiso -c --fork-session --name 別案` |
| メタデータ | `--metadata sprint=7`、`/tags sprint=7`、`/tags clear`、`/project 表示名` |
| PR との対応付け | `--link-pr 42`、`/pr 42`、`--from-pr 42`。ローカルの履歴の検索用です |
| 文脈の管理 | `/pin 方針`、`/pins`、`/unpin 1`、`/context`、`/compact 残したい内容`、`/autocompact 12000`、`/autocompact off` |
| 履歴に残さない追加の質問 | `/btw 質問`、`/recap`。現在の履歴を使ってツールなしで問い合わせます。利用量は記録します |
| 会話の書き出し | `/export 記録.md`、`kiso export ID file.jsonl`、`kiso history ID`、`/copy 2` |
| 発言の検索 | `/search 検索語`、`kiso search 検索語 --resume 会話ID` |
| 取り消し | `/undo-file パス`、`/rewind`、`/rewind 番号 files`、`/rewind 番号 chat`、`/rewind 番号 both`、`/undo` |
| 統計 | `/usage` はモデル別の使用量、`/insights` はプロジェクト全体の呼び出し回数などを表示します |

チェックポイントは依頼の開始前に作られます。ファイルの復元はその番号以降の Kiso ファイルツールによる変更を対象にします。新規作成ファイルは削除対象になります。内容が別の処理で変わっているときは復元を中止します。`chat` を選ぶと、該当範囲の会話とチェックポイントを削除します。そこでのファイル復元情報も失われるため、両方戻したければ最初に `both` を選びます。タスク、費用、シェルや外部ツールの副作用、子エージェントの別セッションは一緒には戻りません。分岐はファイルや過去の復元用データを複製しません。

```sh
kiso rewind trial
kiso rewind trial 12 files
kiso rewind trial 12 files apply
```

`12` は表示された番号で置き換えます。`apply` のないコマンドは対象の確認用です。`/compact` は直近の要約から後をモデルに渡し、古いログは保存します。長い会話、添付、巨大なツール定義があると自動要約でもモデルの上限を超えることがあります。`--max-turns` は 1 件の依頼に対するメインループのモデル呼び出し数で既定は 50 回です。`--max-budget-usd` と `--prices` の詳細は [モデル別の費用](MODELS.md) を参照してください。

### Git を使わずに変更を比較する

`/diff session` はこの会話で記録したファイル編集をまとめて表示します。`/diff session 12` はチェックポイント 12 の依頼だけを比較します。番号は `/rewind` で確認できます。全画面で `/diff` を開くと、比較元とファイルを選び、Enter で内容を表示できます。閉じるには Esc を押します。`/diff git main` では Git の基準を指定できます。

```sh
kiso diff --resume trial
kiso diff --resume trial 12 --output-format json
kiso diff --continue
```

会話にひも付いたファイル編集の記録から、編集前と編集後の内容を比較します。新規ファイルも含みます。後続の編集前の内容または現在のファイルが、保存したハッシュと一致する場合だけ差分を表示します。別の手段で書き換えた場合などに「比較不可」となります。権限で読めないパス、記録のないシェル操作や他の会話での編集は対象外です。会話の復元や削除で失った記録は表示できません。

`/review --session` や `/review --session 12` で、表示対象の差分をモデルにレビューさせることもできます。差分がモデルの接続先に送られます。修正まで依頼する場合は `--fix` を付けます。

### ローカルの履歴を削除する

`kiso purge --dry-run` は現在のプロジェクトについて、セッション ID、タスク数、チェックポイント数、ファイルの場所を列挙します。会話の本文やコードを表示しません。別の場所は `kiso purge /path/to/project --dry-run`、すべてのプロジェクトは `kiso purge --all --dry-run` で確認できます。

実行する場合は該当する会話やワーカーを終了し、`kiso purge` の一覧を確認して端末から `yes` と入力します。`--keep-memory` でプロジェクトのメモだけ残せます。非対話や JSON 出力では既定でプレビューのみです。`--yes` は確認を省略し、対象の会話、子エージェントの履歴、復元用データ、タスク、使用量、ワーカーのログと引数、メモリを削除します。元には戻せません。

作業ディレクトリのソース、共通設定、信頼したパスの設定、API や MCP の認証情報、書き出したファイル、共通デバッグログ、レポートは残ります。クラウドやバックアップを含む完全消去は保証できません。該当する履歴やメモがない場合は終了コード 1 です。

### レビューと Git

対話中の `/ultrareview main` は、基準ブランチからの差分を 3 つの観点で並行して調査し、結果をまとめます。非対話の例は `kiso ultrareview main --allowed-tools Workflow --output-format json` です。コードの変更は許可しません。複数モデル呼び出しの費用がかかる場合があります。

- `/review` はローカルの Git 差分を使い、読み取り可能な追跡ファイルから最大 400 件を対象にします。`/review --base main` は指定コミットとの比較です。未追跡ファイルは差分に含まれません。ファイル名の一覧と各パッチの見出しを照合します。制御文字、二重引用符、バックスラッシュを含むパスや UTF-8 に変換できない名前は省きます。Git から取得するデータが 16 MB を超えた場合は処理を中止します。
- 通常のレビューと `/security-review` は独自ツールを含む変更系ツールを除外します。`/review --fix` は修正を依頼するため通常の実行権限を使います。`/verify` はハーネスがテストを実行し、`/verify --fix` は失敗時に修正と再検証を行います。[テストと権限](WORKFLOWS.md#テストを起点に修正する)を参照してください。`/simplify` と `/commit` は専用の指示でモデルに依頼します。結果と実際の変更を確認してください。
- `/ultrareview` は 3 人分の独立したローカルレビューを実行して集約します。`/deep-research 質問` は 3 つの観点から資料を調査します。いずれも `Workflow` と `Agent` が必要です。Web 調査には Web ツールの許可も必要です。
- `kiso --worktree experiment` で `.kiso/worktrees/experiment` に `kiso/experiment` ブランチを用意します。`kiso worktree` で一覧、`kiso worktree remove experiment` で未保存・未追跡・無視対象の変更がない作業ツリーだけを削除します。ブランチは残ります。`.kiso/worktrees/` を Git の除外対象にすることを推奨します。
- tmux があれば `kiso --tmux --worktree experiment` で端末を分けられます。`--teammate-mode tmux` は作業中の子エージェントの状態を別ペインに出します。既定は `in-process` です。

### PR のコメントと CI

`kiso pr-comments` と `/pr-comments` は、レビューコメントとチェックの状態を直接表示します。この操作だけではコメントを会話に追加せず、モデルにも渡しません。GitHub では `gh` の認証があれば、現在のブランチ、番号、URL で確認できます。現在のブランチや番号で指定するときは `origin` が github.com を指している必要があります。

```sh
kiso pr-comments
kiso pr-comments 13 --output-format json
kiso pr-comments https://github.com/OWNER/REPO/pull/13
```

API を直接使うには、確認したいリポジトリと PR を固定します。次は `pr.json` の例です。手元の値に置き換えます。プロジェクト内の自動設定からは `codeHost` を読みません。ユーザー設定に保存する場合は他のプロジェクトで起動したときも同じ PR が対象になることに注意してください。

```json
{
  "codeHost": {
    "provider": "gitlab",
    "repository": "team/project",
    "pullRequest": 13,
    "tokenEnv": "GITLAB_TOKEN",
    "allowWrites": false
  }
}
```

```sh
kiso pr-comments --settings pr.json
kiso --settings pr.json --backend ollama --model qwen3:8b \
  --tools Read,Glob,Grep,CodeHost --allowed-tools 'CodeHost(read)' \
  -p 'CodeHost でレビュー指摘を調べ、妥当性をコードと照合して'
```

2 番目の例は取得結果をモデルに送ります。モデルに公開される `CodeHost` はこの PR 専用で、`/pr` で記録した履歴用の番号や、コメント中のリンクで対象が変わることはありません。親の通常セッションだけで使用できます。`--safe-mode` と `--restricted` では連携を止めます。

| provider | repository | 既定の環境変数 | 投稿以外に有効化できる操作 |
| --- | --- | --- | --- |
| `github` | 所有者/リポジトリ | `GITHUB_TOKEN` | 対象コミットで失敗またはタイムアウトした Actions のジョブを再実行 |
| `gitlab` | グループ/プロジェクト。サブグループも可 | `GITLAB_TOKEN` | ディスカッション解決、現在の MR のパイプラインで失敗したジョブの再実行 |
| `bitbucket` | ワークスペース/リポジトリ名 | `BITBUCKET_TOKEN` に OAuth アクセストークン | コメントの解決 |
| `azure` | 組織/プロジェクト/リポジトリ名または ID | `AZURE_DEVOPS_EXT_PAT` | スレッド解決、対象 PR のマージ用参照で失敗したビルドの再実行 |

直接接続では各社の公開サービスの API ドメインだけを使います。リポジトリ名の各部分は英数字と `_`、`-`、`.` に対応します。セルフホスト版や空白を含む名前は対象外です。コレクションの取得は各 1 ページまでです。出力はコメントとチェックそれぞれ最大 100 件で、本文やツール出力には別途長さの上限があります。一覧が完全であることを前提に自動判断しないでください。

`allowWrites` は既定で無効です。`true` を設定すると `comment` と本文 `body`、対応サービスでは `resolve` と文字列 `thread_id`、`retry` と数値 `check_id` を受け付けます。GitHub はワークフロー実行 ID、GitLab はジョブ ID、Azure はビルド ID を使います。Azure のステータス一覧にはビルド ID が含まれないため、別途確認します。変更時は接続先、対象 PR、内容を毎回確認します。SDK の場合は信頼できる承認コールバックが必要です。タイムアウト時に書き込みを自動再送しません。再試行の前にサービス側を確認してください。

`/ship`、`/steward` は人が開始する作業手順です。公式クラウドの常時監視、マージ、定期的な自動 push は行いません。PR 連携の入出力と拒否の動作は模擬応答で検証しています。実アカウントでの動作は未確認です。

## 指示、メモリ、スキル

- 起動時にユーザー側とプロジェクト側の `CLAUDE.md`、`CLAUDE.local.md`、`.claude/CLAUDE.md`、`.kiso/KISO.md` などを確認します。既定でプロジェクト側に Claude 用の指示がなければ `AGENTS.md` も読みます。両方使うには `"instructionFiles":"claude-md-and-agents-md"` を指定します。
- 独立した行に `@docs/style.md` と書くと、その指示ファイルからの相対参照を読み込みます。深さは最大 5 段で、読み取り範囲と拒否規則を適用します。`claudeMdExcludes` に除外パターンも設定できます。
- `.kiso/rules/*.md`、`.claude/rules/*.md` に置いたルールの先頭に `paths: ["src/**/*.py"]` を含むフロントマターを設定すると、該当するファイルを扱った時点で有効になります。下位ディレクトリの指示も必要に応じて読みます。
- `/memory` は読み込んだ指示とメモ、`/memory 残したい事項` はメモの追記です。`MemoryRead`、`MemoryWrite` はプロジェクト別の `~/.kiso/projects/識別子/memory/MEMORY.md` などを使います。`"autoMemoryEnabled":false` で無効化できます。モデルの永続メモに個人情報や秘密鍵を保存させないでください。
- `--system-prompt` は基本指示を置き換えます。`--append-system-prompt` と `--append-subagent-system-prompt` で追加も可能です。各指定には `-file` 版があります。`--system-prompt-snapshot off` で保存した静的なシステム指示の再利用を無効化できます。

### チュートリアル用の拡張を使う

ソースのルートから起動します。先に [スキル](../examples/project/.kiso/skills/check-api/SKILL.md)、[エージェント](../examples/project/.kiso/agents/qa.md)、[並列ワークフロー](../examples/project/.kiso/workflows/audit.json) を確認してください。

```sh
kiso --cwd examples/project --backend ollama --model qwen3:8b
```

```text
/skills
/check-api src/greeting.py
/agents
/workflows
/workflow audit
/tasks
```

スキルの配置先は `.kiso/skills/名前/SKILL.md` または `.claude/skills/名前/SKILL.md` です。`commands/名前.md` 形式にも対応します。ユーザー共通の配置先は `~/.kiso/skills/` です。以下は手動でのみ実行する例です。

```markdown
---
name: explain-api
description: 指定したファイルの公開関数を調べる
arguments: [module]
disable-model-invocation: true
disallowed-tools: [Edit, Bash, PowerShell, REPL]
---
$module の公開関数について呼び出し元とテストを調べ、根拠の行番号を示してください。
```

`/explain-api src/greeting.py` で展開します。`$ARGUMENTS`、`$0`、`$ARGUMENTS[1]` 等にも対応します。`user-invocable: false` はユーザーからの直接実行を無効にします。`context: fork` と `agent: Explore` は子エージェントで実行する指定です。フロントマターは JSON または限定した YAML 形式です。任意の YAML タグやアンカーは使えません。

信頼したスキルの `allowed-tools`、`model`、`hooks` と埋め込みコマンドには、使用前に内容の確認が必要です。埋め込みコマンドは通常のツール許可を通ります。未確認の引数をシェルに展開しないでください。`/skill-doctor` で問題を点検し、`/reload-skills` で再読み込みできます。`/suggestions` でモデルが提案したスキルを確認し、`/suggestions save ID` または `/suggestions dismiss ID` で扱いを決めます。

## 複数のエージェントとバックグラウンド処理

`Agent` ツールは会話を分離した子エージェントを作ります。`Explore`、`Plan`、`reviewer`、`researcher`、`general-purpose` を標準で用意しました。`.kiso/agents/名前.md`、`.claude/agents/名前.md` または `--agents` の JSON で追加できます。`--agent qa` はメインの役割を選びます。子は親の許可上限を引き継ぎ、別の API 接続先・認証プロファイルに勝手に移動できません。再帰の深さは `--max-depth` で制御し、既定は 2 です。

| 使い分け | 操作 |
| --- | --- |
| セッション内で調査を任せる | `/subtask テスト不足を調べて`、`/agents`、`/send 名前 追加条件`、`/notifications` |
| 依存関係のあるタスクを整理する | `/task 結合テストを書く`、`/tasks`。モデルは `TaskCreate`、`TaskUpdate` 等で担当と依存関係を変更します。循環と未完了の前提タスクを検査します |
| 複数の調査を並行して行う | `/workflow 名前`。JSON の `steps` は 16 件以内、同時実行は既定 4、最大 8 です。`parallelism` で調整します |
| セッション内で止める | `/stop ID`。会話内の実行中ジョブまたはタイマーを対象にします |
| 達成を確認して続ける | `/goal すべてのテストが成功するまで確認して`。完了判定にもモデルを使用します。解除は `/goal clear` |

子の履歴は独立していても、普通のファイルは共有されます。並行編集が衝突する場合は `isolation: worktree` を選択し、Git の作業ツリーを分けてください。タスク一覧とモデル費用の集計は共有します。バックグラウンドの子は対話で承認を要求できません。

### 別プロセスで実行する

```sh
kiso --bg --name nightly --backend ollama --tools 'Read,Glob,Grep' 'テストの構成を確認して'
kiso agents
kiso logs nightly
kiso attach nightly
```

`attach` は出力を追いかけ、完了後に端末なら対話を再開します。別の端末で `kiso stop nightly` を実行すると中止を要求します。`kiso respawn nightly` は同じ依頼を再実行します。副作用も再発生する場合があります。`kiso rm nightly` は停止済みの一覧項目を外し、会話やログは残します。`/background 続きの依頼` は現在の会話を引き継いで端末を離れられます。

`/background` は選択中の実装モデル、計画用の指定、作業場所、必須ツール、文脈長、システム指示などを次のプロセスに引き継ぎます。新しいプロセスで設定ファイルや拡張を再読み込みします。端末内のタイマーや子プロセスは移りません。起動時や `respawn` 時に保存した主モデルの名前、接続先、認証変数などと異なる場合は、送信前にワーカーを停止します。モデルや権限を変えて続けるには `kiso --bg --resume nightly --backend 新しい接続名 '次の依頼'` を使います。

`kiso --bg --exec 'コマンド'` はユーザー自身による直接のコマンド起動です。モデルによる計画や確認は入りません。拒否規則と制限されたモードは適用されます。`--worktree 名前` で新しい作業ツリーを用意し、その会話を再開すると同じ作業ツリーを使います。作業ツリーが失われている場合は中止します。永続化が必要で、起動引数や出力が `~/.kiso/workers/` に残ります。

### タイマー

`/loop 15m 進捗の変化を確認して`、`/schedule add "0 9 * * 1-5" 平日の確認`、`/schedule once "0 12 * * *" 再点検` で、開いている対話セッションにタイマーを追加できます。ローカル時刻を使用します。`/timers` で確認し、`/loop cancel ID` か `/schedule cancel ID` で停止します。次の入力待ちで処理するため、実行時刻の保証はありません。プロセス終了時に消えます。端末に届くイベントやタイマーによって自動的にモデルが呼ばれるので、利用料金に注意してください。

## フック

ユーザー設定、信頼済みプロジェクト、プラグインなどから登録できます。全イベント名は [公開名の照合結果](REFERENCE.md) にあります。例としてプロジェクトの `scripts/check_change.py` が特定のファイルへの編集を拒否する設定です。

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "^(Edit|Write|MultiEdit)$",
        "hooks": [
          {
            "type": "command",
            "command": "python3",
            "args": ["scripts/check_change.py"],
            "timeout": 5,
            "onFailure": "block"
          }
        ]
      }
    ]
  }
}
```

```python
import json
import sys
from pathlib import Path

payload = json.load(sys.stdin)
if Path(payload["tool_input"]["file_path"]).name == "generated.py":
    print("自動生成ファイルの変更は生成元で行ってください", file=sys.stderr)
    sys.exit(2)
```

この例のパスはフック実行時のカレントディレクトリからの相対指定です。ユーザー共通の設定では自分が所有する固定の絶対パスを使ってください。単に書き込みを止めるだけなら `permissions.deny` の方が単純です。

- `command` は `args` があると引数配列で直接実行し、ないときは Bash、`shell: powershell` のときは PowerShell で実行します。標準入力に JSON を渡します。終了コード 2 はブロック、通常の失敗は既定で続行します。重要な検査には `onFailure: block` を指定します。
- 結果には `hookSpecificOutput.permissionDecision`、`updatedInput`、`additionalContext` などを使えます。ツール入力が変わると再検査します。フックで明示的な拒否を解除できません。`async: true` は結果を待たないので、必須の確認には使えません。
- `http` は指定先への HTTP POST、`mcp_tool` はサーバーのツール、`prompt` と `agent` はモデルによる判定です。イベントには会話やツールの入力・出力が含まれることがあります。
- `--init-only` は初期化用のフックを実行して終了します。`--init`、`--maintenance` は起動時に処理を追加します。`CLAUDE_ENV_FILE` はリテラル形式の環境変数代入だけを読み込みます。シェルスクリプトとして評価しません。
- `/hooks` で構成を確認できます。ファイルの変更はポーリングして検出します。スキルの更新は再読み込み可能です。実行プログラムや権限の設定を変更したときは確認後に再起動してください。

## MCP とエディター連携

### 利用者側

```sh
# この例のコマンドや URL は、自分が確認したサーバーのものに変更する
kiso mcp add docs -- /absolute/path/to/document-server --stdio
kiso mcp add -s project -t http remote https://example.invalid/mcp
kiso mcp list
kiso mcp get docs --check
kiso mcp remove docs
kiso mcp remove -s project remote
```

`-s user` が既定です。`-s project` は `.mcp.json`、`-s local` は `.kiso/settings.local.json` を更新します。通常の一覧は登録内容を表示し、`--check` は実際に接続します。stdio、Streamable HTTP、旧式の SSE を扱います。

`--mcp-config FILE` は起動時に追加できます。`--strict-mcp-config` は自分で指定した MCP 設定に絞ります。次はファイルの例です。認証値は環境変数で指定し、設定ファイルには保存しません。

```json
{
  "mcpServers": {
    "docs": {
      "type": "http",
      "url": "https://example.invalid/mcp",
      "headers": {"Authorization": "Bearer ${DOCS_TOKEN}"},
      "timeout": 15
    }
  }
}
```

モデルからは `mcp__docs__search` のような名前でツールが見えます。サーバー側のプロンプトは `/mcp__サーバー__名前` で実行できます。`ListMcpResourcesTool`、`ReadMcpResourceTool` はリソースを扱います。`/mcp`、`/mcp disable docs`、`/mcp reconnect docs` で状態を確認・変更します。

接続中に `notifications/tools/list_changed` を受けると、次の要求前などに一覧を更新します。対話中は `notifications/prompts/list_changed` も処理します。取得に失敗した場合は前の一覧を残し、`/mcp` の `refresh_error` と `McpEvents` で理由を確認できます。リソースは都度取得します。標準入出力、SSE、HTTP の応答中に実際に受信した通知が対象です。Streamable HTTP の独立した通知受信用 GET 接続は維持しません。

`--channels server:docs` は指定したサーバーからのメッセージを会話に取り込む設定です。外部入力からモデルやツールの実行が始まる可能性があります。信頼する送信者の制限はサーバー側で実施してください。`--dangerously-load-development-channels` も明示した開発サーバー向けです。

### MCP の OAuth ログイン

HTTP または SSE で OAuth に対応しているサーバーを登録する場合の例です。以下のアドレスと要求スコープを実際の接続先に合わせます。明示的な `Authorization` ヘッダーを設定した場合、そちらが使われます。

```sh
kiso mcp add -t http --oauth-scopes 'docs:read' library https://example.invalid/mcp
kiso mcp login library
kiso mcp get library --check
# 使い終わったとき
kiso mcp logout library
kiso mcp remove library
```

- `login` は認可用 URL を表示し、ブラウザが `http://localhost:ランダムポート/callback` に戻るのを待ちます。発行元と要求範囲を確認し、自分で開きます。既定の待ち時間は 300 秒です。別マシンでブラウザを使う場合は `kiso mcp login library --paste` とし、最後にアドレス欄に出たコールバック URL 全体を端末に貼り付けます。認可中の URL をチャットやログに貼らないでください。
- 公開クライアントの動的登録に対応します。登録済みアプリを使う場合は `mcp add` に `--client-id ID --callback-port 8080` を指定します。設定ファイルでは `oauth.clientId`、`oauth.callbackPort`、`oauth.scopes`、`oauth.authServerMetadataUrl` です。自動検出で接続できないとき、`--auth-server-metadata-url` に信頼する公開メタデータの HTTPS URL を指定できます。
- 秘密を使うクライアントの場合は登録時に ID とメタデータ URL を指定し、`kiso mcp login library --client-secret` で入力します。`client_secret_basic` と同一オリジンのトークン発行先が必要です。PKCE の S256 を明示するサーバー、Bearer トークンに対応します。OAuth に使う接続先の URL にクエリやフラグメントは指定できません。開発用の HTTP はループバックだけです。
- 保存先は `~/.kiso/mcp-oauth.sqlite3` です。認証情報はサーバー名、URL、OAuth 設定ごとに記録されます。認可時に入力した秘密を含め平文で保存します。`--bare` では利用しません。更新用トークンがある場合は期限前に更新し、HTTP 401 の場合も更新後に 1 回だけ試します。HTTP 403 を受けた場合には操作を再送しません。
- `needs-auth` が出たら、権限や接続先を確認し `kiso mcp login 名前`、対話中なら `/mcp reconnect 名前` を使います。`logout` はローカルの記録を消し、失効先があるときは取り消しを要求します。`--local-only` または `mcp remove` は手元の記録だけを削除します。接続先や設定を変更する前にログアウトしてください。

### 機能を提供する側

別の MCP クライアントから、プロセスとして `kiso mcp serve --cwd /absolute/project` を起動します。標準入出力に JSON-RPC を流すため、通常の対話には使いません。既定のツールは `Read,Glob,Grep`、モードは `dontAsk` です。許可できるツールの範囲は [mcp_server.py](../kiso/mcp_server.py) に限定しています。このプロセス自体は推論を行いません。

### LSP・IDE・ブラウザ

```json
{
  "lspServers": {
    "python": {
      "command": "pyright-langserver",
      "args": ["--stdio"],
      "extensionToLanguage": {".py": "python"},
      "timeout": 20
    }
  }
}
```

言語サーバーは別途用意します。`LSP` ツールの行と文字位置は 1 始まりで、サーバーには UTF-16 の位置に変換します。定義、参照、ホバー、シンボル、実装、呼び出し階層、診断などの結果を返します。

`--ide` は `"integration":"ide"` の MCP サーバー、または 1 件の LSP を使います。`--chrome` は `"integration":"chrome"` の MCP ブリッジを使います。`/ide`、`/chrome` の引数には `enable`、`disable`、`reconnect` を指定できます。専用の VS Code 拡張や Chrome 拡張は同梱していません。ブラウザの認証情報を探す処理もありません。

## プラグインと移行

```sh
kiso plugin init my-tools
kiso plugin validate ./my-tools
kiso plugin install ./my-tools
kiso plugin list
kiso plugin details my-tools
kiso plugin uninstall my-tools
```

マニフェストは `.claude-plugin/plugin.json` に置きます。`skills`、`commands`、`agents`、`output-styles`、`hooks`、MCP、LSP 等を読み込みます。プラグイン名を先頭に付けた `/my-tools:スキル名` で呼び出せます。インストールはパスを設定に登録します。ローカルのファイルが変わると動作も変わります。

- `--plugin-dir PATH` でディレクトリまたは ZIP を一時的に読み込めます。`--plugin-url 'https://example.invalid/plugin.zip#sha256=64桁の値'` は信頼した HTTPS の ZIP を一時展開します。出所とハッシュを別経路で確認してください。ダウンロードしたプラグインのフックや MCP も実行権限を持ちます。
- `--plugin-dir-no-mcp PATH` では指定したローカルプラグインの MCP 定義を読み込みません。スキル、フック、LSP 等は通常どおり有効になります。信頼できるプラグインだけを指定します。
- `kiso plugin marketplace add ./catalog` でローカルの `.claude-plugin/marketplace.json` を登録し、`kiso plugin marketplace search キーワード`、`kiso plugin install 名前@カタログ名` で検索・登録できます。`update` はローカルの内容を再検査します。Git の取得や依存関係のインストールは行いません。
- `kiso import codex --source /path/to/project --dry-run` で移行候補を表示します。対象は `codex`、`gemini`、`cursor`、`claude`。`--source` は設定ディレクトリの親です。内容を確認し `--yes` を使うと無効な状態のレビュー用コピーを作成します。`--include-mcp` を指定した場合も MCP は無効な状態です。元の設定は変更しません。機密情報の残存と手順の妥当性を確認した後、必要なものだけを有効にしてください。
- `--code-mode` は任意の Node.js 22.13 以降で JavaScript の `REPL` を有効にします。信頼済みプロジェクトで `/workflow inspect src/greeting.py` を試す場合は [inspect.js](../examples/project/.kiso/workflows/inspect.js) を先に読んでください。`await read(path)`、`await tools.Read({file_path: path})` などは共通のツール権限を通ります。Node.js の VM は OS 隔離の代わりにはなりません。

## 自己管理する別マシンへ依頼する

Kiso 同士で 1 依頼ずつ標準入出力をつなぐ機能です。たとえば、接続許可のある開発マシンにあらかじめ Kiso とモデルとリポジトリを用意し、SSH の接続先を設定します。秘密鍵や API キーを下記のコマンド配列に含めないでください。

```json
{
  "remoteEnvironment": "lab",
  "environments": {
    "lab": {
      "command": ["ssh", "-T", "devbox", "kiso", "relay", "--cwd", "/project", "--backend", "ollama"],
      "timeout": 900
    }
  }
}
```

```sh
kiso --environment lab --output-format json -p 'テストの構成を報告して'
kiso --environment lab --resume SESSION_ID -p '不足する境界条件は何ですか'
kiso remote-diff SESSION_ID --environment lab
kiso --environment lab --teleport
kiso --environment lab --teleport SESSION_ID -p
```

- 最初の応答にある `session_id` を `SESSION_ID` に指定します。`--cloud` と `--remote` は設定済みの既定環境を選べます。`--correlation-id` は 1 依頼の識別用です。`--max-turns`、`--max-budget-usd` は実行側の上限をさらに狭める場合に指定できます。
- モデル、認証、許可、対象ディレクトリ、ツールは実行側で設定します。既定は `Read,Glob,Grep` と `dontAsk` です。遠隔からの入力はローカルのスラッシュコマンドや `@file` に展開しません。
- 実行側コマンドに `--worktree` を明記した場合に限り、新しい依頼で `--ref main` などを指定できます。既存のリモートリポジトリ内のブランチ、タグ、コミットを対象にします。`remote-diff` は Git 追跡対象の読み取り可能な差分で、ローカルへの適用はしません。
- `--teleport` はセッション一覧、`--teleport ID -p` は現在の会話履歴を新規のローカルセッションとして取得します。`/remote-env lab` と `/teleport ID` も使えます。ファイル、モデル固有の署名、復元用データ、実行プログラムは転送しません。会話に含まれたファイル内容や画像は転送対象です。
- 依頼の上限は 1 MB、応答は 1 フレーム 16 MB、取り込みは 2 万メッセージです。途中で切れた応答や不正な添付を拒否し、履歴の取り込みはまとめて確定します。未完のツール呼び出しには結果が不明という記録を付けます。再実行の前に、実行側の作業ツリーや副作用を確認してください。

## 不具合を切り分ける

| 症状 | 確認点 |
| --- | --- |
| 送信前に接続エラー | `kiso doctor` で URL と認証変数を確認し、`kiso models list --backend 名前` に対応した接続先ならモデル ID も確認 |
| ツールを使わず手順だけ返す | モデルの関数呼び出し対応を確認。`--tools Read,Glob,Grep` に絞り、必要なら [テキスト形式](MODELS.md) を指定 |
| ファイル操作が拒否される | `/permissions`、`/add-dir`、`/tools`、`/fewer-permission-prompts` で範囲・拒否・保護対象・確認可否を調べる |
| 応答の途中で打ち切られる | `/context`、`--max-tokens`、モデルサーバー側の文脈長を照合。大きいファイルは部分読み取り |
| MCP が起動しない | `kiso mcp list --check`、`/mcp`、信頼状態、実行プログラムの絶対パス、必要な環境変数を確認 |
| ログを残したい | `--debug-file PATH` で診断情報を記録。`/feedback`、`/bug`、`/heapdump` は確認後にローカルに情報を保存し、外部送信しません |

`/voice once` はユーザー設定の `voiceCommand` にある引数配列を使って、外部の音声認識プログラムを起動します。録音前と、取得した文章をモデルに送る前の 2 回確認します。音声認識サービス自体の動作や送信先は利用者が確認してください。
