"""Optional curses renderer. Only the main thread ever touches the terminal."""

from __future__ import annotations

import collections
import contextlib
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass, field

from . import __version__
from .io import resolve_answer
from .keybindings import ALT, Keymap
from .line_editor import MAX_DRAFT, Editor, cells, fit, wrap
from .picker import Picker, Selection, one_line
from .terminal_io import clipboard_image, edit_draft
from .util import Cancelled, KisoError, clip, dumps, redact, terminal

KEY_HELP = """全画面のキー操作
Enter 送信・待ち行列へ追加    Alt+Enter / Ctrl+J 改行    Tab 補完
F2 / Alt+K コマンドとスキル    F3 / Alt+G 差分    F4 / Alt+T テストで検証
F5 / Alt+M ファイルと定義を挿入    /search 語句 過去の会話を検索    /undo-file パス 1 件復元
Alt+P モデル選択    Shift+Tab モード    Ctrl+X = / - 推論量を変更
Ctrl+O 記録を検索    Ctrl+T タスク    /resume 会話を選択    /diff 差分    Esc 2 回 復元
Ctrl+S 下書きを退避・復元    Ctrl+G 外部エディタ    Ctrl+_ 入力を元に戻す
Ctrl+V 画像を貼り付け    Ctrl+X Backspace 最後の画像を外す
Ctrl+X Ctrl+K バックグラウンドの子エージェントを停止
↑↓ 入力内を移動・履歴    Ctrl+R 履歴を検索    Ctrl+A / E 行頭・行末
Ctrl+U / K 行頭・行末まで削除    Ctrl+W 空白まで削除    Ctrl+Y 貼り戻す
Alt+B / F 単語移動    Alt+D 次の単語を削除    Alt+Y 貼り戻す内容を変更
PgUp / PgDn / ホイール スクロール    Ctrl+L 最新へ移動
Esc / Ctrl+C 中断    Ctrl+D 終了    ? 操作の表示・非表示

承認は下書きと別の欄で行います。Enter だけなら拒否、y と Enter で今回だけ許可します。"""


class Writer:
    def __init__(self, events, style):
        self.events, self.style = events, style

    def write(self, value):
        if value:
            self.events.put(("text", self.style, terminal(value).expandtabs(4)))
        return len(value)

    def flush(self):
        pass

    def isatty(self):
        return True


@dataclass
class Question:
    title: str
    detail: str
    yes_no: bool = True
    reply: queue.Queue = field(default_factory=lambda: queue.Queue(maxsize=1))
    editor: Editor = field(default_factory=Editor)
    session_scope: bool = False


class Screen:
    def __init__(self, session):
        self.session = session
        self.agent = session.a
        self.events = queue.SimpleQueue()
        self.lines = collections.deque(maxlen=4000)
        self.partial = ""
        self.partial_style = 0
        self.scroll = 0
        self.pending = collections.deque()
        self.questions = collections.deque()
        self.editor = Editor()
        self.stash = None
        self.edit_width = 80
        self.keymap = Keymap(self.agent.config, getattr(session.ns, "setting_sources", "user"))
        self.session.keymap = self.keymap
        self.last_escape = 0.0
        self.thread = None
        self.status = ""
        self.started = 0.0
        self.last_poll = 0.0
        self.closing = threading.Event()
        self.dirty = True
        self.page_size = 5
        self.exiting = False
        self.paste = False
        self.completion = ""
        self.prev_time = 0
        self.current = None
        self.picker = None
        self.detail = None
        self.detail_scroll = 0
        self.tools = {}
        self.check = ""
        self.activity = ""
        self.last_activity = 0

    def progress(self, event):
        # Keep tool arguments, test output and patch contents out of the status line.
        self.events.put(
            (
                "progress",
                event.get("tool_use_id"),
                event.get("tool_name"),
                event.get("status"),
                event.get("attempt"),
            )
        )

    def metrics(self, width):
        a = self.agent
        route = a.engine.temporary or a.engine.route
        used = a.engine.last_prompt
        pct = min(100, round(100 * used / max(1, route.window)))
        chunks = [a.policy.mode, f"文脈 {pct}%"]
        if width >= 64:
            chunks[1] += f"  {used:,}/{route.window:,}"
        if self.check:
            label = {
                "passed": "成功",
                "failed": "失敗",
                "denied": "未許可",
                "inconclusive": "要確認",
                "running": "実行中",
                "not_run": "未実行",
                "interrupted": "中断",
                "stale": "再実行を推奨",
            }.get(self.check, self.check)
            chunks.append("検証 " + label)
        total = a.engine.meter.total
        budget = a.options.max_budget
        if total is None:
            chunks.append("単価未設定")
        elif total or budget is not None:
            chunks.append(f"${total:.4f}" + (f"/${budget:g}" if budget is not None else ""))
        if self.activity:
            chunks.insert(0, self.activity)
        if self.stash:
            chunks.insert(0, "Ctrl+S 下書き")
        return "  ·  ".join(chunks)

    def update_activity(self):
        from .commands import work_items

        a = self.agent
        active = [j["name"] for j in work_items(a) if j["status"] in ("active", "running")]
        tasks = a.tasks.all()
        summary = []
        if active:
            summary.append(f"実行中 {len(active)}  " + fit(one_line(active[0]), 18))
        if tasks:
            done = sum(t["status"] == "completed" for t in tasks)
            summary.append(f"タスク {done}/{len(tasks)}")
        value = "  ·  ".join(summary)
        if value != self.activity:
            self.activity = value
            self.dirty = True

    def append(self, style, text):
        if not text:
            return
        if self.partial and self.partial_style != style and text != "\n":
            self.lines.append((self.partial_style, self.partial))
            self.partial = ""
        chunks = (self.partial + terminal(text)).split("\n")
        for part in chunks[:-1]:
            self.lines.append((style, clip(part, 12000)))
        self.partial_style = style
        self.partial = clip(chunks[-1], 12000)
        self.dirty = True

    def load_check(self):
        a = self.agent
        report = a.store.info(a.sid)["meta"].get("verification") or {}
        self.check = "stale" if report.get("stale") else report.get("status", "")

    def load_history(self):
        a = self.agent
        self.lines.clear()
        self.partial = ""
        self.scroll = 0
        from .setup import first_run

        history = a.store.recent(a.sid)
        self.load_check()
        self.append(1, f"Kiso Code   {__version__}   ·   {a.policy.cwd.name}   ·   {a.sid[:8]}\n")
        if not history and not a.options.disable_slash:
            self.append(0, "\n何から始めますか？\n")
            self.append(
                4,
                "  F2  コマンドとスキルを検索    F5  ファイル・定義を挿入\n"
                "  F3  この会話と Git の差分    F4  テストで検証\n"
                "  /pin  残しておく方針を固定    /resume  前の会話を続ける\n",
            )
            if hint := first_run(a.config, a.engine.route):
                self.append(3, hint + "\n")
        for row in reversed(history):
            item = row["data"]
            if row["kind"] == "verification_failure":
                continue
            if row["kind"] == "verification_result":
                self.append(4, clip(item["text"], 8000) + "\n")
                continue
            if item["role"] in ("user", "assistant") and item["text"]:
                user = item["role"] == "user"
                self.append(
                    1 if user else 0,
                    ("❯ " if user else "")
                    + clip(item.get("display_text", item["text"]), 8000)
                    + "\n",
                )

    def wait(self, question):
        self.events.put(("question", question))
        while not self.closing.is_set():
            self.agent.check_cancelled()
            try:
                answer = question.reply.get(timeout=0.1)
            except queue.Empty:
                continue
            if answer is None:
                raise Cancelled("Question cancelled")
            return answer
        raise Cancelled("Terminal closed")

    def confirm(self, text):
        return self.wait(Question("確認  Continue?", str(text)))

    def approve(self, name, args, context):
        detail = context.get("diff") or dumps(redact(args), True)
        share = name == "ShareHistory"
        return self.wait(
            Question(
                "履歴の送信を許可しますか" if share else "許可しますか  " + name,
                context.get("reason", "") + "\n" + clip(detail, 8000),
                session_scope=share,
            )
        )

    def ask(self, questions):
        answers = {}
        for q in questions:
            options = q.get("options", [])

            details = [
                f"{i}. {item['label']}  {item.get('description', '')}"
                for i, item in enumerate(options, 1)
            ]
            many = q.get("multiSelect", False)
            msg = q["question"] + "\n" + "\n".join(details)
            value = self.wait(
                Question(
                    "回答  番号または自由入力" + ("（複数はカンマ区切り）" if many else ""),
                    msg,
                    False,
                )
            )
            answers[q.get("header") or q["question"]] = resolve_answer(q, value)
        return answers

    def start(self, text, *, media=None):
        """A single worker owns the conversation, including command dispatch."""
        self.agent.cancel.clear()
        self.started = time.monotonic()
        self.current = text
        self.started_sid = self.agent.sid
        if isinstance(text, str) and (text or media):
            tag = f"[画像 {len(media)} 枚] " if media else ""
            self.append(1, "\n❯ " + tag + text + "\n")
        self.scroll = 0
        self.dirty = True

        def work():
            failure = ""
            try:
                if text is None:
                    self.session._events()
                elif isinstance(text, Selection):
                    self.session.p.say(text.perform(self.session))
                elif isinstance(text, Picker):
                    self.events.put(("loaded", text, text.load(self.agent)))
                elif media:
                    self.agent.query(text, media=media)
                else:
                    value = self.session.execute(text)
                    if value is not None:
                        self.session.p.say(value)
                self.status = self.session.statusline()
            except Exception as exc:  # noqa: BLE001 - Render the worker failure on the main thread.
                if isinstance(text, Picker):
                    self.events.put(("loaded", text, str(exc)))
                else:
                    failure = str(exc) or type(exc).__name__
            finally:
                self.events.put(("done", failure))

        self.thread = threading.Thread(target=work, name="kiso-ui-worker")
        self.thread.start()

    def drain(self):
        if self.keymap.expire():
            self.completion = ""
            self.dirty = True
        if self.keymap.reload():
            self.append(3, ("\n".join(self.keymap.warn) or "キー設定を更新しました。") + "\n")
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event[0] == "text":
                self.append(*event[1:])
            elif event[0] == "progress":
                cid, name, status, attempt = event[1:]
                if attempt:
                    self.check = status
                elif status == "started":
                    self.tools[cid] = name
                else:
                    self.tools.pop(cid, None)
                self.dirty = True
            elif event[0] == "loaded":
                source, result = event[1:]
                source.loading = False
                if self.picker is source:
                    if isinstance(result, Picker):
                        if result.mode == "project":
                            result.filter(source.query)
                        self.picker = result
                    else:
                        source.note = "取得できませんでした。 " + one_line(result)
                    self.dirty = True
            elif event[0] == "question":
                self.picker = self.detail = None
                self.keymap.pending = ()
                q = event[1]
                self.questions.append(q)
                self.append(3, "\n" + q.title + "\n" + q.detail + "\n")
                self.scroll = 0
            elif event[0] == "done":
                self.thread.join()
                self.thread = None
                self.tools.clear()
                self.last_activity = 0
                self.load_check()
                if self.started_sid != self.agent.sid:
                    self.load_history()
                    self.editor = Editor()
                    self.stash = None
                    self.picker = self.detail = None
                if event[1]:
                    self.append(2, event[1] + "\n")
                self.questions.clear()
                self.dirty = True
        now = time.monotonic()
        if now - self.last_activity >= 1:
            self.last_activity = now
            self.update_activity()
        if self.thread or self.picker or self.detail is not None:
            return
        if (
            self.session.detached
            or self.session.renderer != "fullscreen"
            or getattr(self.session.ns, "restart", None)
        ):
            self.exiting = True
        elif self.pending:
            text = self.pending.popleft()
            menus = {
                "/model": "models",
                "/resume": "sessions",
                "/rewind": "checkpoints",
                "/diff": "compare",
            }
            name, _, query = text.partition(" ")
            if not self.agent.options.disable_slash and (
                name == "/map" or name == "/search" and query.strip()
            ):
                self.open_picker("project" if name == "/map" else "past", query.strip())
            elif not self.agent.options.disable_slash and text in menus:
                self.open_picker(menus[text])
            elif text in ("/q", "/quit", "/exit"):
                self.exiting = True
            else:
                self.start(text)
        elif time.monotonic() - self.last_poll >= 1:
            self.last_poll = time.monotonic()
            a = self.agent
            if (
                a.watch.changed()
                or any(x["next"] <= time.time() for x in a.timers.items.values())
                or any(x[0] == a.sid for x in list(a.jobs.queue))
                or a.options.channels
                and any(client.notices for client in a.mcp.clients.values())
            ):
                self.start(None)

    def interrupt(self):
        self.pending.clear()
        while self.questions:
            self.questions.popleft().reply.put(None)
        if self.thread:
            self.agent.interrupt()
            self.append(2, "中断しています…\n")
        else:
            self.editor.discard()
        self.dirty = True

    def open_picker(self, mode, query=""):
        if self.agent.options.disable_slash and mode in (
            "palette",
            "checks",
            "compare",
            "project",
            "past",
        ):
            self.completion = "コマンドは無効です。"
            return
        if self.thread and mode in ("models", "sessions", "project", "past"):
            self.completion = "処理が完了してから開いてください。"
            return
        try:
            if mode in ("project", "past"):
                title = "ファイルと定義" if mode == "project" else "会話の検索"
                self.picker = Picker(self.agent, mode, title, "ローカルで検索中…", [])
                self.picker.query = query
                self.picker.loading = True
                self.start(self.picker)
                return
            self.picker = getattr(Picker, mode)(self.agent)
            if mode == "palette" and re.fullmatch(r"/\S*", self.editor.text):
                self.picker.filter(self.editor.text[1:])
        except (KisoError, OSError, ValueError) as exc:
            self.append(2, str(exc) + "\n")
        self.dirty = True

    def pick(self, key):
        menu = self.picker
        if key in ("ESC", "\x03", "\x04") or (
            key
            in (
                "MODELS",
                "\x0f",
                "\x14",
                "PALETTE",
                "CHECKS",
                "DIFF",
                "F2",
                "F3",
                "F4",
                "F5",
                "PROJECT_MAP",
            )
            and self.detail is None
        ):
            if self.detail is not None:
                self.detail = None
            elif menu.mode == "scope":
                self.open_picker("checkpoints")
            elif menu.mode == "files":
                self.open_picker("compare")
            elif menu.mode == "catalog" and not self.thread:
                self.open_picker("models")
            else:
                self.picker = None
            return
        step = {
            "UP": -1,
            "DOWN": 1,
            "\x10": -1,
            "\x0e": 1,
            "PGUP": -self.page_size,
            "PGDOWN": self.page_size,
            "WHEELUP": -self.session.scroll_speed,
            "WHEELDOWN": self.session.scroll_speed,
        }
        enter = key in ("\r", "\n", "ENTER")
        if enter and menu and menu.mode == "project":
            # Enter inserts the same reference from the results and preview.
            self.detail = None
        if self.detail is not None:
            if (
                key in ("u", "U")
                and menu
                and menu.current
                and menu.current.restorable
                and not self.thread
            ):
                self.picker = self.detail = None
                self.start(menu.selection())
            elif enter or key in ("q", "?"):
                self.detail = None
            else:
                self.detail_scroll = max(0, self.detail_scroll + step.get(key, 0))
        elif menu.loading and menu.mode != "project":
            return
        elif key == "\t" and menu.mode == "project" and menu.current:
            try:
                self.detail = menu.preview(self.agent)
                self.detail_scroll = 0
            except (KisoError, OSError, ValueError) as exc:
                menu.note = one_line(str(exc))
        elif key in ("HOME", "END"):
            menu.move(len(menu.matches) * (-1 if key == "HOME" else 1))
        elif key in ("LEFT", "RIGHT", "EFFORT_UP", "EFFORT_DOWN") and menu.mode in (
            "models",
            "catalog",
        ):
            if not self.thread:
                self.change_effort(-1 if key in ("LEFT", "EFFORT_DOWN") else 1)
                menu.note = (
                    f"推論量  {self.agent.active_effort}   ·   次の依頼で履歴も選択先に渡ります。"
                )
        elif key in step:
            menu.move(step[key])
        elif key in ("BACK", "\x08", "\x7f"):
            menu.filter(menu.query[:-1])
        elif key == "\x15":
            menu.filter("")
        elif (key == "\x0c" and menu.mode in ("models", "catalog")) or (
            enter and menu.current and menu.current.kind == "discover"
        ):
            if not self.thread and (
                menu.mode == "catalog" or any(row.kind == "discover" for row in menu.items)
            ):
                menu.loading = True
                self.start(menu)
        elif enter and menu.current:
            item = menu.current
            if item.kind == "reference":
                editor = self.editor
                if editor.text.lstrip().startswith(("/", "!")):
                    menu.note = (
                        "通常のメッセージに挿入してください。Ctrl+S で下書きを退避できます。"
                    )
                    return
                pos = editor.cursor
                prefix = " " if pos and not editor.text[pos - 1].isspace() else ""
                suffix = "" if editor.text[pos : pos + 1].isspace() else " "
                token = prefix + item.key + suffix
                if len(editor.text) + len(token) > MAX_DRAFT:
                    menu.note = "挿入する空きがありません。入力を短くしてください。"
                    return
                editor.replace(pos, pos, token)
                self.picker = None
                self.completion = (
                    "参照を挿入しました  ·  行番号を編集できます  ·  Ctrl+_ で元に戻す"
                    if self.agent.file_mentions
                    else "自動添付オフ  ·  参照は文字列のみです"
                )
            elif item.kind == "draft":
                draft = self.editor.text
                if self.editor.media or (
                    draft.strip()
                    and (draft.lstrip().startswith(("/", "!")) or menu.mode == "checks")
                    and not re.fullmatch(r"/\S*", draft)
                ):
                    menu.note = "Esc で戻り、Ctrl+S で下書きを退避してから選んでください。"
                    return
                self.picker = None
                end = len(draft) if draft.startswith("/") else 0
                self.editor.replace(0, end, item.key + " ")
                self.editor.cursor = len(self.editor.text)
                self.completion = "Enter で送信  ·  Ctrl+_ で元に戻す"
            elif item.kind == "view":
                self.detail = item.detail + "\n\n" + (item.key or item.label)
                self.detail_scroll = 0
            elif item.kind == "checkpoint":
                self.picker = Picker.scope(self.agent, item)
            elif item.kind == "source" and not self.thread:
                menu.loading = True
                self.start(menu)
            elif not self.thread:
                self.picker = None
                if item.kind != "close":
                    self.start(menu.selection())
        elif isinstance(key, str) and len(key) == 1 and key.isprintable():
            menu.filter(menu.query + key)

    def complete(self):
        editor = self.editor
        if editor.text == "/" and not self.agent.options.disable_slash:
            self.open_picker("palette")
            return
        before = editor.text[: editor.cursor]
        quoted = re.search(r'(?<!\S)@"[^"\n]*\Z', before)
        part = quoted[0] if quoted else re.split(r"\s", before)[-1]
        if not part:
            return
        hits = self.session.completions(part)
        if hits:
            import os

            prefix = os.path.commonprefix(hits)
            if len(prefix) > len(part):
                end = editor.cursor
                if prefix.endswith('"') and editor.text[end:].startswith('"'):
                    end += 1
                editor.replace(editor.cursor - len(part), end, prefix)
            if len(hits) > 1:
                self.completion = " ".join(hits[:14]) + (" …" if len(hits) > 14 else "")

    def external_edit(self):
        if self.thread:
            self.completion = "処理が完了してからエディタを開いてください。"
            return
        c = self.curses
        c.def_prog_mode()
        c.endwin()
        try:
            text = edit_draft(self.agent.config, self.editor.text)
            self.editor.replace(0, len(self.editor.text), text)
        except (KisoError, OSError, ValueError) as exc:
            self.append(2, str(exc) + "\n")
        except KeyboardInterrupt:
            self.completion = "エディタを中断しました。"
        finally:
            c.reset_prog_mode()
            self.window.clearok(True)

    def change_effort(self, direction):
        levels = ("low", "medium", "high", "xhigh", "max", "ultra")
        current = self.agent.options.effort
        idx = levels.index(current) if current in levels else 1
        value = levels[min(len(levels) - 1, max(0, idx + direction))]
        self.agent.active_effort = self.agent.options.effort = value
        self.completion = "推論量  " + value

    def shortcut(self, key):
        if key == "REMOVE_IMAGE" and self.editor.media:
            self.editor.media.pop()
            self.completion = "画像を 1 枚外しました。"
        elif key == "FAST" and not self.thread and not self.agent.options.disable_slash:
            self.pending.append(
                "/fast " + ("off" if self.agent.engine.route.options.get("fast") else "on")
            )
        elif key == "STOP_AGENTS":
            jobs = self.agent.jobs
            with jobs.lock:
                active = [
                    j
                    for j in jobs.items.values()
                    if j.owner == self.agent.sid and j.kind == "agent" and not j.done.is_set()
                ]
                for job in active:
                    job.cancel.set()
            self.completion = (
                f"バックグラウンドの子エージェント {len(active)} 件に停止を要求しました。"
            )

    def contexts(self):
        if self.picker:
            context = {
                "models": "ModelPicker",
                "catalog": "ModelPicker",
                "transcript": "Transcript",
                "checkpoints": "MessageSelector",
                "scope": "MessageSelector",
                "files": "DiffDialog",
                "compare": "DiffDialog",
            }.get(self.picker.mode)
            return ("Select", context) if context else ("Select",)
        if self.detail is not None:
            return ("Help",)
        return ("Scroll", "Chat")

    def handle(self, key):
        self.dirty = True
        self.completion = ""
        question = self.questions[0] if self.questions else None
        editor = question.editor if question else self.editor
        # Never reinterpret keys typed into a permission or question dialog.
        if not question:
            key = self.keymap.resolve(key, self.contexts())
            if key is None:
                if self.keymap.pending:
                    self.completion = "次のキーを入力  ·  Esc でキャンセル"
                return
        if key != "ESC":
            self.last_escape = 0
        if not question and (self.picker or self.detail is not None):
            self.pick(key)
        elif not question and key in ("REMOVE_IMAGE", "STOP_AGENTS", "FAST"):
            self.shortcut(key)
        elif key == "CLEAR_SCREEN" and not question:
            self.partial = ""
            self.lines.clear()
            self.scroll = 0
        elif (
            key in ("DIFF", "F3", "PALETTE", "F2", "CHECKS", "F4", "F5", "PROJECT_MAP")
            and not question
        ):
            mode = {
                "DIFF": "compare",
                "F3": "compare",
                "PALETTE": "palette",
                "F2": "palette",
                "CHECKS": "checks",
                "F4": "checks",
                "F5": "project",
                "PROJECT_MAP": "project",
            }[key]
            if self.thread and mode != "palette":
                self.completion = "処理が完了してから開いてください。"
            else:
                self.open_picker(mode)
        elif key == "\x07" and not question:
            self.external_edit()
        elif key == "\x13" and not question:
            if editor.text or editor.media or self.stash:
                self.editor, self.stash = (
                    self.stash or Editor(history=editor.history),
                    editor if editor.text or editor.media else None,
                )
                self.completion = (
                    "下書きを退避しました。Ctrl+S で復元"
                    if self.stash
                    else "下書きを復元しました。"
                )
        elif key in ("\x16", "PASTE_IMAGE") and not question:
            try:
                editor.media.append(clipboard_image(self.agent.config, editor.media))
            except (KisoError, OSError, ValueError) as exc:
                self.append(2, str(exc) + "\n")
        elif key in ("EFFORT_UP", "EFFORT_DOWN") and not question:
            if not self.thread:
                self.change_effort(1 if key == "EFFORT_UP" else -1)
        elif not question and key in ("MODELS", "\x0f", "\x14"):
            self.open_picker({"MODELS": "models", "\x0f": "transcript", "\x14": "tasks"}[key])
        elif key == "?" and not question and not editor.text:
            self.detail = KEY_HELP
            self.detail_scroll = 0
        elif key in ("PGUP", "PGDOWN", "WHEELUP", "WHEELDOWN"):
            step = self.page_size if key.startswith("PG") else self.session.scroll_speed
            self.scroll = max(0, self.scroll + (step if key.endswith("UP") else -step))
        elif key == "\x0c":
            self.scroll = 0
            if hasattr(self, "window") and hasattr(self.window, "clearok"):
                self.window.clearok(True)
        elif (
            key == "ESC"
            and not question
            and not self.thread
            and not self.agent.options.disable_slash
            and not editor.text
            and not editor.media
        ):
            now = time.monotonic()
            if self.last_escape and now - self.last_escape < 0.8:
                self.open_picker("checkpoints")
                self.last_escape = 0
            else:
                self.last_escape = now
                self.completion = "もう一度 Esc を押すと復元する地点を選べます。"
        elif key == "\x03" or key == "ESC":
            self.interrupt()
        elif key == "\x04" and not editor.text and not editor.media:
            if question or self.thread:
                self.interrupt()
            else:
                self.exiting = True
        elif (
            key == "BACKTAB"
            and not question
            and not self.thread
            and not self.agent.options.disable_slash
        ):
            modes = ["default", "acceptEdits", "plan", "auto"]
            mode = self.agent.policy.mode
            self.pending.append(
                "/mode " + modes[(modes.index(mode) + 1) % len(modes) if mode in modes else 0]
            )
        elif key == "\t" and not question:
            self.complete()
        elif key in ("\r", "\n", "ENTER"):
            if not question and editor.text.endswith("\\") and editor.cursor == len(editor.text):
                editor.key("BACK")
                editor.insert("\n")
                return
            if not question and editor.media:
                if self.thread or self.pending:
                    self.completion = "画像は処理が完了してから送信してください。"
                    return
                if editor.text.lstrip().startswith(("/", "!")):
                    self.completion = "画像は通常の依頼と一緒に送信してください。"
                    return
                media = list(editor.media)
                self.start(editor.take(remember=True), media=media)
                return
            text = editor.take(remember=not question)
            if question:
                if question.yes_no:
                    yes = text.casefold() in {"y", "yes", "はい"}
                    question.reply.put(yes)
                    consent = "この会話で許可\n" if question.session_scope else "今回のみ許可\n"
                    self.append(1 if yes else 2, consent if yes else "拒否\n")
                else:
                    question.reply.put(text)
                self.questions.popleft()
            elif text:
                self.pending.append(text)
        else:
            editor.key(key, self.edit_width)

    def history(self, width, limit):
        data = []
        if self.partial:
            data.append((self.partial_style, self.partial))
        data.extend(reversed(self.lines))
        result = []
        for style, text in data:
            rows = wrap(text, width)[0]
            result.extend((style, row) for row in reversed(rows))
            if len(result) >= limit + self.scroll:
                break
        self.scroll = min(self.scroll, max(0, len(result) - limit))
        return list(reversed(result[self.scroll : self.scroll + limit]))

    def draw_picker(self, draw, height, width):
        c, w, menu = self.curses, self.window, self.picker
        heading = menu.title if menu else "キーボード操作"
        draw(0, 1, "KISO   " + heading, 1, c.A_BOLD)
        draw(1, 1, "─" * (width - 3), 4)
        if self.detail is not None:
            self.page_size = height - 4
            lines = wrap(terminal(self.detail).expandtabs(4), width - 5)[0]
            self.detail_scroll = min(self.detail_scroll, max(0, len(lines) - self.page_size))
            offset = self.detail_scroll
            for i, line in enumerate(lines[offset : offset + self.page_size]):
                style = 0
                if menu and menu.mode == "files":
                    style = (
                        5
                        if line.startswith("+")
                        else 2
                        if line.startswith("-")
                        else 1
                        if line.startswith("@@")
                        else 0
                    )
                draw(2 + i, 2, line, style)
            action = ""
            if menu and menu.current:
                if menu.current.restorable:
                    action = "U このファイルを戻す…   "
                elif menu.mode == "project":
                    action = "Enter 参照を挿入   "
            draw(height - 1, 1, action + "Esc 戻る   ↑↓ 移動   PgUp/PgDn ページ移動", 4, c.A_DIM)
            with contextlib.suppress(c.error):
                w.move(0, 5)
            return
        shown = len(menu.matches)
        label = "取得中…" if menu.loading else f"{menu.index + 1 if shown else 0} / {shown}"
        search = "絞り込み  " + label + "   › "
        remaining = max(1, width - 3 - sum(cells(c) for c in search))
        value = fit(menu.query[::-1], remaining)[::-1]
        draw(2, 1, search + value, 1)
        draw(3, 1, one_line(menu.note), 3 if menu.mode in ("catalog", "models") else 4)
        stride = 2 if height >= 14 else 1
        self.page_size = max(1, (height - 6) // stride)
        start = min(max(0, menu.index - self.page_size // 2), max(0, shown - self.page_size))
        if not shown and not menu.loading:
            draw(5, 2, "該当する項目はありません。", 4)
        for i, item in enumerate(menu.matches[start : start + self.page_size]):
            selected = start + i == menu.index
            row = 5 + i * stride
            text = ("❯ " if selected else "  ") + one_line(item.label)
            if stride == 1:
                text += "  ·  " + one_line(item.detail)
            draw(row, 1, text, 1 if selected else 0, c.A_BOLD if selected else 0)
            if stride == 2:
                draw(row + 1, 3, one_line(item.detail), 4)
        legend = "Enter 選択   Esc 戻る   ↑↓ 移動   Ctrl+U 検索をクリア"
        if menu.mode == "catalog" or any(item.kind == "discover" for item in menu.items):
            legend += "   Ctrl+L 一覧を取得"
        draw(height - 1, 1, legend, 4, c.A_DIM)
        with contextlib.suppress(c.error):
            w.move(2, min(width - 2, 1 + sum(cells(ch) for ch in search + value)))

    def draw(self):
        c, w = self.curses, self.window
        height, width = w.getmaxyx()
        w.erase()

        def draw(row, col, text, style=0, attr=0):
            if not (0 <= row < height and col < width):
                return
            color = self.colors[style] if self.session.p.color else 0
            with contextlib.suppress(c.error):
                w.addstr(row, col, fit(terminal(text), width - col - 1), attr | color)

        if height < 8 or width < 24:
            draw(0, 0, "Kiso  ·  terminal too small")
            w.refresh()
            return
        a = self.agent
        now = time.monotonic()
        q = self.questions[0] if self.questions else None
        if not q and (self.picker or self.detail is not None):
            self.draw_picker(draw, height, width)
            w.refresh()
            self.dirty = False
            self.prev_time = now
            return
        editor = q.editor if q else self.editor
        self.edit_width = width - 6
        data, pos = wrap(editor.text, self.edit_width, editor.cursor)
        size = min(len(data), max(1, min(8, height // 3)))
        start = min(max(0, pos[0] - size + 1), len(data) - size)
        divider = height - size - 2
        available = divider - 2
        self.page_size = max(2, available - 1)
        badge = "承認待ち" if q and q.yes_no else "回答待ち" if q else "待機中"
        if self.thread and not q:
            frame = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(now * 9) % 10]
            label = "検証中" if self.check == "running" else "実行中"
            if self.tools:
                label = fit(one_line(next(iter(self.tools.values()))), 18)
                if len(self.tools) > 1:
                    label += f" +{len(self.tools) - 1}"
            badge = f"{frame} {label}  {now - self.started:.1f}s"
        if self.pending:
            badge += f"   +{len(self.pending)} 件"
        if self.scroll:
            badge += f"   ↑ {self.scroll}"
        draw(0, 1, "KISO  ", 1, c.A_BOLD)
        draw(0, 7, badge, 3 if q else 1, c.A_BOLD)
        used = sum(cells(x) for x in badge) + 10
        if width - used >= 22:
            model = (
                a.engine.temporary.name
                if a.engine.temporary
                else (self.status or a.engine.route.name)
            )
            draw(0, used, "│  " + ("Auto · " if a.options.routing else "") + model, 4)
        draw(1, 1, "─" * (width - 3), 4)
        for i, (kind, row) in enumerate(self.history(width - 4, available)):
            if row.startswith("+") and not row.startswith("+++"):
                kind = 5
            elif row.startswith("-") and not row.startswith("---"):
                kind = 2
            draw(i + 2, 2, row, kind, c.A_BOLD if kind == 1 else 0)
        info = (q.title + ("  [y/N]" if q.yes_no else "")) if q else self.completion
        if not info:
            info = self.metrics(width)
        if editor.media:
            info = f"画像 {len(editor.media)} 枚  ·  " + (
                info if self.completion else "Ctrl+X Backspace で外す  ·  " + info
            )
        draw(divider, 1, "─ " + info + " " + "─" * width, 3 if q else 1, c.A_BOLD if q else 0)
        draw(divider + 1, 1, "? " if q else "❯ ", 3 if q else 1, c.A_BOLD)
        if not editor.text:
            hint = (
                (
                    "y でこの会話中は許可、Enter で拒否"
                    if q.session_scope
                    else "y で今回のみ許可、Enter で拒否"
                )
                if q and q.yes_no
                else "回答を入力"
                if q
                else (
                    "次の依頼を入力できます"
                    if self.thread
                    else "依頼を入力  ·  @ ファイル  ·  / コマンド"
                )
            )
            draw(divider + 1, 4, hint, 4, c.A_DIM)
        for i, row in enumerate(data[start : start + size]):
            draw(divider + 1 + i, 4, row)
        helptext = (
            "Enter 決定   Esc 中断   PgUp/PgDn 詳細"
            if q
            else "Esc 中断   Enter 予約   Ctrl+T タスク   Ctrl+O 記録   ? 操作"
            if self.thread
            else "F2 検索   F3 差分   F4 検証   F5 定義   ? 操作   Alt+P モデル   ⇧Tab 権限   Ctrl+D 終了"
            if width >= 38
            else "F2 検索  ? 操作"
        )
        draw(height - 1, 1, helptext, 4, c.A_DIM)
        with contextlib.suppress(c.error):
            w.move(divider + 1 + pos[0] - start, min(width - 2, 4 + pos[1]))
        w.refresh()
        self.dirty = False
        self.prev_time = now

    def read_key(self):
        c, w = self.curses, self.window
        try:
            key = w.get_wch()
        except c.error:
            return
        if key == "\x1b":
            suffix = ""
            for _ in range(10):
                try:
                    following = w.get_wch()
                except c.error:
                    break
                if not isinstance(following, str):
                    break
                if not suffix and following == "\x1b":
                    self.handle("ESC")
                    return self.handle("ESC")
                suffix += following
                if len(suffix) == 1 and suffix != "[" and suffix.isprintable():
                    return self.handle(ALT.get(suffix.casefold(), "ALT_" + suffix.casefold()))
                shortcuts = {
                    "\x7f": "CUT_BACK",
                    "\x08": "CUT_BACK",
                    "[1;2A": "EFFORT_UP",
                    "[1;2B": "EFFORT_DOWN",
                    "[1;5D": "WORD_BACK",
                    "[1;5C": "WORD_NEXT",
                }
                if suffix in shortcuts:
                    return self.handle(shortcuts[suffix])
                if suffix in ("\r", "\n", "[13;2u", "[27;2;13~"):
                    return self.handle("BREAK")
                if suffix == "[200~":
                    return self.read_paste()
                if suffix[0] != "[" or suffix[-1] in "ABCDZ~u":
                    break
            if suffix in ("[A", "[B", "[C", "[D", "[Z"):
                return self.handle(
                    {"[A": "UP", "[B": "DOWN", "[C": "RIGHT", "[D": "LEFT", "[Z": "BACKTAB"}[suffix]
                )
            if not suffix:
                self.handle("ESC")
            return
        if key == getattr(c, "KEY_MOUSE", None):
            try:
                flags = c.getmouse()[-1]
                if flags & getattr(c, "BUTTON4_PRESSED", 0):
                    self.handle("WHEELUP")
                if flags & getattr(c, "BUTTON5_PRESSED", 0):
                    self.handle("WHEELDOWN")
            except c.error:
                pass
            return
        self.handle(self.bindings.get(key, key))

    def read_paste(self):
        # A bracketed paste may contain complete lines, never dispatch those
        # lines separately or treat a paste as confirmation of a pending action.
        end = "\x1b[201~"
        tail = ""
        data = []
        last = time.monotonic()
        while time.monotonic() - last < 2:
            try:
                char = self.window.get_wch()
            except self.curses.error:
                continue
            if not isinstance(char, str):
                continue
            last = time.monotonic()
            tail += char
            if tail == end:
                break
            while tail and not end.startswith(tail):
                if len(data) < 200000:
                    data.append(tail[0])
                tail = tail[1:]
        if not self.questions and self.detail is None:
            pasted = "".join(data).replace("\r\n", "\n").replace("\r", "\n")
            if self.picker:
                if not self.picker.loading:
                    self.picker.filter(self.picker.query + one_line(pasted))
            else:
                self.editor.insert(pasted)
            self.dirty = True

    def loop(self, window, initial):
        c = self.curses
        self.window = window
        c.raw()
        c.noecho()
        c.nonl()
        window.keypad(True)
        window.timeout(40)
        self.colors = [0] * 6
        self.bindings = {
            "\n": "BREAK",
            c.KEY_UP: "UP",
            c.KEY_DOWN: "DOWN",
            c.KEY_LEFT: "LEFT",
            c.KEY_RIGHT: "RIGHT",
            c.KEY_HOME: "HOME",
            c.KEY_END: "END",
            c.KEY_BACKSPACE: "BACK",
            c.KEY_DC: "DEL",
            c.KEY_PPAGE: "PGUP",
            c.KEY_NPAGE: "PGDOWN",
            c.KEY_ENTER: "ENTER",
            c.KEY_BTAB: "BACKTAB",
        }
        for symbol, action in (
            ("KEY_SR", "EFFORT_UP"),
            ("KEY_SF", "EFFORT_DOWN"),
            ("KEY_F2", "F2"),
            ("KEY_F3", "F3"),
            ("KEY_F4", "F4"),
            ("KEY_F5", "F5"),
        ):
            if hasattr(c, symbol):
                self.bindings[getattr(c, symbol)] = action
        if hasattr(c, "set_escdelay"):
            c.set_escdelay(30)
        with contextlib.suppress(c.error, AttributeError):
            c.mousemask(getattr(c, "BUTTON4_PRESSED", 0) | getattr(c, "BUTTON5_PRESSED", 0))
        with contextlib.suppress(c.error):
            c.curs_set(1)
            if c.has_colors():
                c.use_default_colors()
                for i, color in enumerate(
                    (c.COLOR_CYAN, c.COLOR_RED, c.COLOR_YELLOW, c.COLOR_WHITE, c.COLOR_GREEN), 1
                ):
                    c.init_pair(i, color, -1)
                    self.colors[i] = c.color_pair(i)
        a = self.agent
        self.load_history()
        for warning in self.keymap.warn:
            self.append(3, warning + "\n")
        a.start()
        if not a.config.trusted and (a.config.root / ".mcp.json").is_file():
            self.append(
                3, "プロジェクトの MCP 設定は未承認です。内容を確認してから有効にしてください。\n"
            )
        self.status = self.session.statusline()
        if initial:
            self.pending.append(initial)
        sys.stdout.write("\x1b[?2004h")
        sys.stdout.flush()
        try:
            while not self.exiting:
                self.drain()
                if self.dirty or self.thread and time.monotonic() - self.prev_time > 0.1:
                    self.draw()
                if not self.exiting:
                    self.read_key()
        finally:
            sys.stdout.write("\x1b[?2004l")
            sys.stdout.flush()
            self.closing.set()
            if self.thread:
                a.interrupt()
                self.thread.join()

    def run(self, c, initial):
        self.curses = c
        s, a = self.session, self.agent
        p = s.p
        old = (p.stream, p.stderr, a.approve, a.ask, s.dialog, p.progress)
        p.progress = self.progress
        p.stream, p.stderr = Writer(self.events, 0), Writer(self.events, 2)
        s.dialog = self.confirm
        if a.approve == p.approve:
            a.approve = self.approve
        if a.ask == p.ask:
            a.ask = self.ask
        try:
            c.wrapper(self.loop, initial)
        except c.error as exc:
            raise KisoError(f"Fullscreen unavailable: {exc}") from exc
        finally:
            p.stream, p.stderr, a.approve, a.ask, s.dialog, p.progress = old


def fullscreen(session, initial):
    try:
        import curses
    except ImportError as exc:
        raise KisoError("Your Python does not include curses. Switching to classic mode.") from exc
    Screen(session).run(curses, initial)
