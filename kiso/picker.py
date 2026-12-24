"""Searchable fullscreen lists. Choices carry data, never executable prompt text."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from .config import BACKENDS, Route
from .providers.discovery import inventory
from .util import KisoError, clip, dumps, redact, terminal


def one_line(text):
    return " ".join(terminal(text).split())


def origin(route):
    parts = urlsplit(route.base)
    return parts.netloc.split("@")[-1] or route.backend


@dataclass(frozen=True)
class Choice:
    kind: str
    key: str
    label: str
    detail: str = ""
    restorable: bool = False


@dataclass(frozen=True)
class Selection:
    sid: str
    route: Route
    item: Choice

    def perform(self, session):
        a = session.a
        if self.sid != a.sid or self.route is not a.engine.route:
            raise KisoError("会話または接続先が変わりました。一覧を開き直してください。")
        item = self.item
        if item.kind == "resume":
            return session._swap_session(a.store.resolve(a.config.root, item.key), "resume")
        if item.kind == "rewind":
            return session.execute("/rewind " + item.key)
        if item.kind == "view" and item.restorable:
            return session.undo_file(item.label)
        if item.kind == "backend":
            selected = a.switch_model(backend=item.key)
        elif item.kind == "alias":
            selected = a.switch_model(item.key)
        elif item.kind == "model":
            # Server IDs may start with e.g. 'openai:' or look like a slash command.
            selected = a.switch_model(item.key, literal=True)
        else:
            raise KisoError("Unknown selection")
        return f"Model → {selected.name}  ·  {origin(selected)}"


class Picker:
    def __init__(self, agent, mode, title, note, items):
        self.mode, self.title, self.note = mode, title, note
        self.sid, self.route = agent.sid, agent.engine.route
        self.index = 0
        self.query = ""
        self.items = self.matches = list(items)
        self.loading = False
        self.project = None

    @classmethod
    def palette(cls, a):
        from .commands import command_catalog

        catalog = command_catalog(a)
        if not a.options.disable_slash:
            for key in a.mcp.prompts:
                catalog.setdefault(key, "MCP プロンプト")
        top = (
            "review",
            "verify",
            "diff",
            "map",
            "search",
            "pin",
            "diagnose",
            "test-gen",
            "refactor",
            "explain",
            "compact",
            "help",
        )
        order = dict.fromkeys([*top, *catalog])
        return cls(
            a,
            "palette",
            "コマンドとスキル",
            "名前や用途で検索  ·  Enter で下書きに挿入します。送信前に編集できます。",
            [
                Choice("draft", "/" + name, "/" + name, catalog[name])
                for name in order
                if name in catalog and name.isprintable() and len(name.split()) == 1
            ],
        )

    @classmethod
    def checks(cls, a):
        from .verification import command_for

        previous = a.store.info(a.sid)["meta"].get("verification") or {}
        command = command_for(a)
        items = [Choice("draft", "/verify", "テストを実行", "モデルを使わずに終了コードを確認")]
        if a.options.fix_attempts:
            items.append(
                Choice(
                    "draft",
                    "/verify --fix",
                    "失敗時に修正して再検証",
                    f"最大 {a.options.fix_attempts} 回まで修正  ·  モデルを使用",
                )
            )
        if previous:
            attempts = "\n".join(
                f"{i} 回目  {v['status']}  ·  exit {v['exit_code']}  ·  {v['duration_ms']:,} ms"
                for i, v in enumerate(previous["attempts"], 1)
            )
            items.append(Choice("view", attempts, "前回の検証結果", previous["summary"]))
        note = command or "テストを検出できません。起動時に --verify-command を指定してください。"
        if a.policy.mode == "plan":
            note = "計画モードではテストを実行できません。Shift+Tab でモードを切り替えられます。"
        return cls(a, "checks", "テストで検証  ·  Enter で下書きに挿入", note, items)

    @classmethod
    def models(cls, a):
        r, c = a.engine.route, a.config
        items = [Choice("close", "", r.name, "現在のモデル  ·  " + origin(r))]
        if r.backend in {"anthropic", "openai", "responses", "ollama", "gemini"}:
            items.append(
                Choice(
                    "discover", "", "接続先のモデルを探す", f"{origin(r)} で一覧を取得  ·  Ctrl+L"
                )
            )
        profiles = c.selectable()
        for kind, names in (
            ("profile", profiles),
            ("alias", c.selectable("models")),
            ("backend", [key for key in BACKENDS if key != "script" and key not in profiles]),
        ):
            for key in names:
                try:
                    route = c.related_route(r, key) if kind == "alias" else c.route(backend=key)
                except (KisoError, OSError, ValueError):
                    continue
                if route.backend == "script":
                    continue
                prefix = {"profile": "設定", "alias": "別名", "backend": "API"}[kind]
                detail = f"{prefix}  ·  {route.name}  ·  {origin(route)}"
                if route.auth_required():
                    detail += "  ·  キー未設定"
                items.append(Choice("alias" if kind == "alias" else "backend", key, key, detail))
        note = "次の依頼で会話履歴とツール結果も選択先に渡ります。"
        return cls(a, "models", "モデルの切り替え", note, items)

    def load(self, a):
        if self.sid != a.sid or self.route is not a.engine.route:
            raise KisoError("接続先が変わりました。")
        if self.mode == "compare":
            return self.changes(a)
        if self.mode == "project":
            from .project_map import index

            catalog = index(a.policy)
            menu = Picker(a, "project", "ファイルと定義", "", [])
            menu.project = catalog
            return menu
        if self.mode == "past":
            from .history_search import title

            result = a.search_history(self.query, limit=100)
            items = [
                Choice(
                    "close" if hit["session_id"] == a.sid else "resume",
                    hit["session_id"],
                    ("現在  ·  " if hit["session_id"] == a.sid else "") + hit["snippet"],
                    title(hit),
                )
                for hit in result["matches"]
            ]
            note = "Enter で再開  ·  各会話の最新の一致を表示  ·  /search で再検索"
            if result["truncated"]:
                note = "最新 100 会話のみ表示  ·  " + note
            return Picker(a, "past", "会話の検索  ·  " + self.query, note, items)
        return self.catalog(a)

    def preview(self, a):
        from .references import references

        ref = next(references(self.current.key))
        data = a.preview_file(ref.path, ref.first or 1, ref.last)
        info = (
            f"選択範囲  ·  約 {data['tokens']} tokens"
            if ref.first
            else f"ファイル全体の参照  ·  先頭 {data['last']} 行を表示"
        )
        return f"{ref.token}  ·  {info}  ·  全 {data['lines']} 行\n\n{data['text']}"

    def catalog(self, a):
        data = inventory(a.config, self.route, "list")
        items = []
        for m in data["models"]:
            key = m["id"]
            parts = [origin(self.route)]
            if m.get("display_name"):
                parts.append(m["display_name"])
            if m.get("input_tokens"):
                parts.append(f"{m['input_tokens']:,} tokens")
            if m.get("bytes"):
                parts.append(f"{m['bytes'] / 1024**3:.1f} GiB")
            if key == self.route.model:
                parts.insert(0, "現在のモデル")
            items.append(Choice("model", key, key, "  ·  ".join(parts)))
        note = "接続先を保ったまま ID を選びます。次の依頼で履歴も渡ります。"
        if data["truncated"]:
            note = "一覧は一部です。 " + note
        return Picker(a, "catalog", "モデル一覧  ·  " + origin(self.route), note, items)

    @classmethod
    def sessions(cls, a):
        items = []
        for row in a.store.sessions(a.config.root, limit=250):
            current = row["id"] == a.sid
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["updated"]))
            name = row["name"] or "名前なし"
            model = json.loads(row["meta"]).get("route", "")
            items.append(
                Choice(
                    "close" if current else "resume",
                    row["id"],
                    ("現在  ·  " if current else "") + name,
                    f"{when}  ·  {model}  ·  {row['id']}",
                )
            )
        return cls(
            a,
            "sessions",
            "会話を再開",
            "このプロジェクトで最近更新した会話を最大 250 件表示します。",
            items,
        )

    @classmethod
    def compare(cls, a):
        entries = [
            Choice(
                "source", "session", "この会話の編集", "ファイル操作の履歴を比較  ·  Git は不要"
            ),
            Choice("source", "git", "Git の差分", "追跡中の読み取り可能なファイルを HEAD と比較"),
        ]
        for cp in a.store.checkpoints(a.sid):
            if cp["edits"]:
                entries.append(
                    Choice(
                        "source",
                        str(cp["idx"]),
                        f"#{cp['idx']}  {cp['prompt']}",
                        f"この依頼の編集  ·  {cp['edits']} 件",
                    )
                )
        return cls(
            a,
            "compare",
            "差分を確認",
            "この会話の差分を開いて U で 1 ファイルを復元  ·  /rewind で依頼単位の復元",
            entries,
        )

    def changes(self, a):
        from . import git
        from .diffs import split_git, stats

        item = self.current
        note = "ファイルを選んで Enter で開きます。"
        if item.key == "git":
            diff = git.diff(a.config, cwd=a.policy.cwd, policy=a.policy)
            changes = split_git(diff)
        else:
            report = a.diff(None if item.key == "session" else item.key)
            if report["truncated"]:
                note = "一部の差分は出力上限のため省略しました。"
            changes = report["files"]
        entries = [
            Choice(
                "view",
                row["diff"],
                row["path"],
                stats(row) + "  ·  " + row["path"],
                restorable=item.key == "session" and row.get("state") in ("added", "modified"),
            )
            for row in changes
        ]
        return Picker(a, "files", "変更ファイル  ·  " + one_line(item.label), note, entries)

    @classmethod
    def checkpoints(cls, a):
        items = []
        for row in a.store.checkpoints(a.sid):
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["stamp"]))
            label = f"#{row['idx']}  {row['prompt'] or '(添付)'}"
            items.append(
                Choice(
                    "checkpoint",
                    str(int(row["idx"])),
                    label,
                    f"{when}  ·  ファイル操作 {row['edits']} 件",
                )
            )
        return cls(
            a,
            "checkpoints",
            "チェックポイント",
            "戻したい依頼の直前を選びます。次に対象を選択し、確認後に適用します。",
            items,
        )

    @classmethod
    def scope(cls, a, item):
        num = int(item.key)
        choices = [
            Choice("close", "", "キャンセル", "変更せずに閉じる"),
            Choice("rewind", f"{num} both", "会話とファイル", "選択した依頼の直前に戻す"),
            Choice("rewind", f"{num} chat", "会話のみ", "ファイルの変更は残す"),
            Choice("rewind", f"{num} files", "ファイルのみ", "会話の記録は残す"),
        ]
        return cls(a, "scope", f"復元範囲  ·  #{num}", item.label, choices)

    @classmethod
    def tasks(cls, a):
        items = []
        for t in a.tasks.all():
            items.append(
                Choice("view", t.get("description", ""), f"#{t['id']}  {t['subject']}", t["status"])
            )
        jobs = a.jobs.list(a.sid)
        queued = {j.get("agent_id") for j in jobs}
        for m in a.team.list()["members"]:
            if m["type"] != "lead" and m["id"] not in queued:
                items.append(Choice("view", m["id"], "Agent  ·  " + m["name"], m["status"]))
        for j in jobs:
            items.append(
                Choice(
                    "view", j["description"], j["task_id"] + "  " + j["description"], j["status"]
                )
            )
        for timer in list(a.timers.items.values()):
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(timer["next"]))
            items.append(
                Choice(
                    "view", timer["prompt"], timer["id"] + "  " + timer["prompt"], "次回  " + when
                )
            )
        return cls(
            a,
            "tasks",
            "タスクとタイマー  ·  サブエージェント",
            "表示時点の状態です。バックグラウンド処理とタイマーは /stop ID で停止できます。",
            items,
        )

    @classmethod
    def transcript(cls, a):
        # Limit the query before decoding. Never format inline media or native API signatures.
        rows = a.store.recent(a.sid, 250, full=True)
        items = []
        for row in rows:
            data = row["data"]
            role = data.get("name") or data["role"]
            when = time.strftime("%H:%M:%S", time.localtime(row["stamp"]))
            content = [data.get("text", "")]
            for call in data.get("calls", ()):
                content.append(call["name"] + "  " + dumps(redact(call["arguments"])))
            content.extend(f"[{media['mime']}]" for media in data.get("media", ()))
            text = clip("\n".join(content).strip(), 16000)
            if text:
                items.append(Choice("view", text, one_line(text)[:200], f"{when}  ·  {role}"))
        return cls(
            a,
            "transcript",
            "会話の記録",
            "最新 250 件を新しい順に表示します。Enter で詳細を開けます。",
            items,
        )

    def filter(self, query):
        self.query = one_line(query)[:128] + (
            " " if query.endswith(" ") and len(query) < 128 else ""
        )
        key = self.query.strip().casefold()
        if self.project is not None:
            from .project_map import find

            try:
                report = find(self.project, key, limit=250)
            except KisoError as exc:
                self.note = str(exc)
                self.items = self.matches = []
                self.index = 0
                return
            self.items = self.matches = [
                Choice(
                    "reference",
                    row["reference"],
                    row["name"] or row["path"],
                    (
                        row["kind"] + ("  ·  " if row["exact"] else " 宣言行  ·  ")
                        if row["name"]
                        else "ファイル  ·  "
                    )
                    + row["reference"],
                )
                for row in report["items"]
            ]
            self.note = (
                f"{report['matches']} 件一致  ·  Tab 内容確認  ·  Enter 挿入  ·  空白で絞り込み"
            )
            if report["limited"] or report["matches"] > len(self.matches):
                self.note = "一部を表示  ·  " + self.note
            self.index = 0
            return
        self.matches = [
            item
            for item in self.items
            if (
                not key
                or key in (item.label + " " + item.detail).casefold()
                or item.kind == "view"
                and key in item.key.casefold()
            )
        ]
        if self.mode == "palette" and key:
            typed = key.lstrip("/")
            self.matches.sort(
                key=lambda item: (
                    item.key[1:].casefold() != typed,
                    not item.key[1:].casefold().startswith(typed),
                )
            )
        self.index = 0

    @property
    def current(self):
        return self.matches[self.index] if self.matches else None

    def move(self, step):
        self.index = min(max(0, self.index + step), max(0, len(self.matches) - 1))

    def selection(self):
        if self.current:
            return Selection(self.sid, self.route, self.current)
