# 公開名の照合結果

この一覧は名称を照合した結果です。**同名でも仕様や動作は異なります。** 利用条件、ローカルで代替した処理、未対応の領域は[機能対応表](COMPATIBILITY.md)をご覧ください。

参照日 2026-12-23 UTC。公開リファレンスの表で最初に示された長いオプション名、コマンド名、ツール名とフックの見出しを対象にしています。廃止済みの項目も残しています。設定キー、サブコマンド、イベントの全フィールド、非公開 API は集計外です。

| 対象 | 公開名 | 同名の登録 | 同名登録なし | Kiso にのみ登録された名前 |
| --- | ---: | ---: | ---: | ---: |
| [CLI の長いオプション](https://code.claude.com/docs/en/cli-reference) | 83 | 82 | 1 | 58 |
| [スラッシュコマンド](https://code.claude.com/docs/en/commands) | 132 | 118 | 14 | 61 |
| [組み込みツール](https://code.claude.com/docs/en/tools-reference) | 60 | 57 | 3 | 4 |
| [フックイベント](https://code.claude.com/docs/en/hooks) | 35 | 35 | 0 | 0 |

## CLI の長いオプション

### 同名の登録あり

`--add-dir` `--advisor` `--agent` `--agents` `--allow-account-switch` `--allow-dangerously-skip-permissions` `--allowedTools` `--append-subagent-system-prompt` `--append-subagent-system-prompt-file` `--append-system-prompt` `--append-system-prompt-file` `--autocompact` `--ax-screen-reader` `--bare` `--betas` `--bg` `--channels` `--chrome` `--cloud` `--continue` `--correlation-id` `--dangerously-load-development-channels` `--dangerously-skip-permissions` `--debug` `--debug-file` `--desktop` `--disable-slash-commands` `--disallowedTools` `--effort` `--environment` `--exclude-dynamic-system-prompt-sections` `--exec` `--fallback-model` `--fork-session` `--forward-subagent-text` `--from-pr` `--ide` `--include-hook-events` `--include-partial-messages` `--init` `--init-only` `--input-format` `--json-schema` `--maintenance` `--max-budget-usd` `--max-turns` `--mcp-config` `--metadata` `--model` `--name` `--no-chrome` `--no-session-persistence` `--output-format` `--permission-mode` `--permission-prompt-tool` `--permission-prompts` `--plugin-dir` `--plugin-url` `--print` `--prompt-suggestions` `--ref` `--remote` `--remote-control` `--remote-control-session-name-prefix` `--replay-user-messages` `--restricted` `--resume` `--safe-mode` `--session-id` `--setting-sources` `--settings` `--strict-mcp-config` `--system-prompt` `--system-prompt-file` `--system-prompt-snapshot` `--teammate-mode` `--teleport` `--tmux` `--tools` `--verbose` `--version` `--worktree`

### 同名登録なし

`--enable-auto-mode`

### Kiso 側だけにある名前

`--allow-remote-bench` `--allowed-tools` `--api-key-env` `--ask-tools` `--auto-route` `--await-initialize` `--backend` `--background` `--background-timeout` `--base-url` `--bench-guided` `--bench-runs` `--code-mode` `--context-window` `--cwd` `--demo` `--disallowed-tools` `--env-file` `--fix-attempts` `--help` `--history-policy` `--home` `--implementation-model` `--initialize-fields` `--link-pr` `--literal-model` `--local-models-only` `--max-depth` `--max-tokens` `--no-auto-route` `--no-color` `--no-env-file` `--no-file-mentions` `--no-stream` `--output-style` `--plan-mode-instructions` `--plan-model` `--plugin-dir-no-mcp` `--port` `--prices` `--provider` `--rc` `--require-tools` `--research-model` `--retries` `--review-model` `--sandbox` `--script` `--strip-thinking` `--temperature` `--timeout` `--tool-format` `--trust-project` `--tui` `--tuning` `--verify` `--verify-command` `--web`


## スラッシュコマンド

### 同名の登録あり

`/add-dir` `/advisor` `/agents` `/artifact-capabilities` `/artifact-diagramming` `/artifacts` `/auto-mode-setup` `/autocompact` `/background` `/batch` `/branch` `/btw` `/bug` `/cd` `/changelog` `/chrome` `/claude-api` `/claude-approvals` `/claude-in-chrome` `/clear` `/code-review` `/color` `/compact` `/config` `/context` `/copy` `/cost` `/dataviz` `/debug` `/deep-research` `/design` `/design-sync` `/desktop` `/diff` `/doctor` `/effort` `/eval-builder` `/exit` `/export` `/fast` `/feedback` `/fewer-permission-prompts` `/focus` `/fork` `/goal` `/heapdump` `/help` `/hooks` `/ide` `/import` `/init` `/insights` `/keybindings` `/list-agents` `/login` `/logout` `/loop` `/mcp` `/memory` `/model` `/motion` `/notifications` `/output-style` `/permissions` `/plan` `/plugin` `/plugin-authoring` `/powerup` `/pr-comments` `/privacy-settings` `/project` `/rate-limit-options` `/recap` `/reload-plugins` `/reload-skills` `/remote-control` `/remote-env` `/rename` `/restart` `/resume` `/review` `/rewind` `/run` `/run-skill-generator` `/sandbox` `/schedule` `/scroll-speed` `/security-review` `/setup-bedrock` `/setup-vertex` `/ship` `/ship:review` `/simplify` `/skill-doctor` `/skills` `/slides` `/stats` `/status` `/statusline` `/steward` `/stop` `/subtask` `/tags` `/tasks` `/team-onboarding` `/teleport` `/terminal-setup` `/theme` `/tui` `/ultrareview` `/update-config` `/usage` `/verify` `/vim` `/voice` `/whiteboard` `/workflow-authoring` `/workflows`

### 同名登録なし

`/access` `/autofix-pr` `/big-bets` `/buddy` `/install-github-app` `/install-slack-app` `/mobile` `/passes` `/radio` `/stickers` `/ultraplan` `/upgrade` `/usage-credits` `/web-setup`

### Kiso 側だけにある名前

`/?` `/a11y` `/action-items` `/agenda` `/announcement` `/app` `/backend` `/commit` `/compare` `/data-summary` `/diagnose` `/email` `/expenses` `/explain` `/fix-ci` `/fork-session` `/handover` `/map` `/minutes` `/mode` `/models` `/perf` `/permissions-mode` `/pin` `/pins` `/plugins` `/pr` `/pr-draft` `/proofread` `/proposal` `/q` `/quit` `/rc` `/refactor` `/release-notes` `/reply` `/report` `/reset` `/restore` `/search` `/send` `/sessions` `/settings` `/sop` `/spreadsheet` `/suggestions` `/summarize` `/summary` `/survey` `/task` `/test-gen` `/timers` `/tools` `/tp` `/translate` `/undo` `/undo-file` `/unpin` `/weekly` `/work-plan` `/workflow`


## 組み込みツール

### 同名の登録あり

`Agent` `Artifact` `AskUserQuestion` `Bash` `CodeHost` `CronCreate` `CronDelete` `CronList` `Edit` `EndConversation` `EnterPlanMode` `EnterWorktree` `ExitPlanMode` `ExitWorktree` `Glob` `Grep` `LSP` `ListAgents` `ListConnectors` `ListMcpResourcesTool` `ListPlugins` `ListSkills` `McpEvents` `Monitor` `NotebookEdit` `PowerShell` `PushNotification` `REPL` `Read` `ReadMcpResourceTool` `ReadNotifications` `ReportFindings` `ScheduleWakeup` `SearchMcpRegistry` `SearchPlugins` `SearchSkills` `SendMessage` `SendUserFile` `Skill` `SubagentHandback` `SuggestConnectors` `SuggestPluginInstall` `SuggestSkills` `TaskCreate` `TaskGet` `TaskList` `TaskOutput` `TaskStop` `TaskUpdate` `TodoWrite` `ToolSearch` `WaitForMcpServers` `WebFetch` `WebSearch` `Workflow` `Write` `propose_skills`

### 同名登録なし

`RemoteTrigger` `SendFeedback` `ShareOnboardingGuide`

### Kiso 側だけにある名前

`Advisor` `MemoryRead` `MemoryWrite` `MultiEdit`


## フックイベント

### 同名の登録あり

`ConfigChange` `CwdChanged` `DirectoryAdded` `Elicitation` `ElicitationResult` `FileChanged` `InstructionsLoaded` `Interrupt` `MessageDisplay` `Notification` `PermissionDenied` `PermissionRequest` `PostCompact` `PostModelSwitch` `PostToolBatch` `PostToolUse` `PostToolUseFailure` `PreCompact` `PreModelSwitch` `PreSkillShellCommand` `PreToolUse` `SessionEnd` `SessionStart` `Setup` `Stop` `StopFailure` `SubagentStart` `SubagentStop` `TaskCompleted` `TaskCreated` `TeammateIdle` `UserPromptExpansion` `UserPromptSubmit` `WorktreeCreate` `WorktreeRemove`

このファイルは `python3 scripts/compat.py --write` で生成します。公開名のスナップショットは [reference.json](reference.json) に収録しています。
