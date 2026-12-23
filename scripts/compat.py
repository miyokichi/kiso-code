"""Compare the public documentation inventory to Kiso's registered interfaces.

Run with --scan PATH_TO_LLMS_FULL for a non-network diff against a new edition.
This checks names, not equivalent behavior, schemas or official compatibility.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kiso.catalog import BUILTINS
from kiso.cli import parser
from kiso.commands import COMMANDS
from kiso.hooks import EVENTS
from kiso.reference import TITLES, TOPICS, entries

BASE = "https://code.claude.com/docs/en/"
DATA = ROOT / "docs/reference.json"
REPORT = ROOT / "docs/REFERENCE.md"
MANUAL = ROOT / "docs/COMMANDS.md"
SECTIONS = {
    "cli-reference": "CLI の長いオプション",
    "commands": "スラッシュコマンド",
    "tools-reference": "組み込みツール",
    "hooks": "フックイベント",
}
PATTERNS = {
    "cli-reference": r"^\| `(--[\w-]+)",
    "commands": r"^\| `/([a-z0-9:_-]+)",
    "tools-reference": r"^\| `([A-Za-z_]+)` \|",
    "hooks": r"^### ([A-Z][A-Za-z]+)$",
}


def inventory():
    return {
        "cli-reference": {
            s for action in parser()._actions for s in action.option_strings if s.startswith("--")
        },
        "commands": set(COMMANDS),
        "tools-reference": set(BUILTINS),
        "hooks": set(EVENTS),
    }


def parse_docs(path):
    data = path.read_bytes()
    parts = re.split(
        r"^Source: https://code\.claude\.com/docs/en/(\S+)\s*$",
        data.decode("utf-8"),
        flags=re.MULTILINE,
    )
    chapters = dict(zip(parts[1::2], parts[2::2]))
    result = {}
    for name, pattern in PATTERNS.items():
        raw = chapters[name]
        if name == "tools-reference":
            raw = raw.split("## Configure tools")[0]
        if name == "hooks":
            raw = raw.split("## Hook events")[-1].split("## Prompt-based hooks")[0]
        result[name] = sorted(set(re.findall(pattern, raw, re.MULTILINE)))
        if not result[name]:
            raise ValueError("Document structure has changed: " + name)
    return {
        "url": "https://code.claude.com/docs/llms-full.txt",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "source_links": len(parts[1::2]),
        "names": result,
    }


def compare(before, after):
    changes = {}
    for name in SECTIONS:
        a, b = set(before[name]), set(after[name])
        changes[name] = {"added": sorted(b - a), "removed": sorted(a - b)}
    return changes


def render(snapshot):
    current = inventory()
    intro = [
        "# 公開名の照合結果",
        "",
        (
            "この一覧は名称を照合した結果です。**同名でも仕様や動作は異なります。** "
            "利用条件、ローカルで代替した処理、未対応の領域は[機能対応表](COMPATIBILITY.md)をご覧ください。"
        ),
        "",
        (
            f"参照日 {snapshot['date']} UTC。公開リファレンスの表で最初に示された長いオプション名、"
            "コマンド名、ツール名とフックの見出しを対象にしています。廃止済みの項目も残しています。"
            "設定キー、サブコマンド、イベントの全フィールド、非公開 API は集計外です。"
        ),
        "",
        "| 対象 | 公開名 | 同名の登録 | 同名登録なし | Kiso にのみ登録された名前 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    body = []
    for section, title in SECTIONS.items():
        official = set(snapshot["names"][section])
        local = current[section]
        both = official & local
        intro.append(
            f"| [{title}]({BASE + section}) | {len(official)} | {len(both)} | {len(official - local)} | {len(local - official)} |"
        )
        body += ["", f"## {title}", ""]
        prefix = "/" if section == "commands" else ""
        for label, names in (
            ("同名の登録あり", both),
            ("同名登録なし", official - local),
            ("Kiso 側だけにある名前", local - official),
        ):
            if not names:
                continue
            body += ["### " + label, ""]
            body += [" ".join(f"`{prefix}{n}`" for n in sorted(names)), ""]
    body += [
        (
            "このファイルは `python3 scripts/compat.py --write` で生成します。"
            "公開名のスナップショットは [reference.json](reference.json) に収録しています。"
        ),
        "",
    ]
    return "\n".join(intro + body)


def manual():
    items = list(entries())
    groups = {v: k for k, v in TOPICS.items()}
    body = [
        "# Kiso Code コマンド早見表",
        "",
        "[操作ガイド](GUIDE.md) · [モデル設定](MODELS.md) · [対応範囲](COMPATIBILITY.md) · [公開名の照合](REFERENCE.md)",
        "",
        (
            "`kiso help モデル` のように名前や説明を検索できます。`kiso help /model`、`kiso help --model`、"
            "`kiso help Edit` は各項目の詳細を表示します。対話中は `/help 検索語` を使えます。"
        ),
        (
            "このページと起動時の `kiso help` は静的な一覧です。プロジェクト設定やモデルを読み込みません。"
            "起動後の `/help`、`/tools`、`/skills` では読み込んだ拡張や利用中の設定を確認できます。"
        ),
        "",
        (
            "角括弧は任意の引数です。別名には本来の名前と同じ引数を渡せます。"
            "管理コマンド固有の引数は操作ガイドも参照してください。"
            "利用できる機能は OS、外部プログラム、端末、権限、接続先により異なります。"
            "例えば `--bare` は同梱スキルを読み込みません。ブラウザ版で使えるコマンドは画面内の `/help` で確認できます。"
        ),
        "",
        " · ".join(f"[{title}](#{title})" for title in TITLES.values()),
    ]

    def code(s):
        return "`" + s.replace("|", r"\|") + "`"

    def names(seq):
        return "、".join(map(code, seq)) or "—"

    for kind, title in TITLES.items():
        rows = [item for item in items if item["kind"] == kind]
        body.extend(
            [
                "",
                "## " + title,
                "",
                f"`kiso help {groups[kind]}` で {len(rows)} 件を表示します。",
                "",
            ]
        )
        fields = []
        if kind == "tool":
            body += [
                (
                    "`kiso help Edit --output-format json` で入力スキーマを取得できます。"
                    "条件付きの必須項目や実行時の制限はこの表では省略しています。"
                ),
                "",
            ]
            fields = [("必須", "required"), ("任意", "optional")]
        elif any(e["aliases"] for e in rows):
            fields = [("別名", "aliases")]
        cols = ["入力", "説明", *(label for label, _ in fields)]
        body += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for row in rows:
            parts = [code(row["usage"]), row["description"].replace("|", r"\|")]
            parts += [names(row[key]) for _, key in fields]
            body.append("| " + " | ".join(parts) + " |")
    body += [
        "",
        "生成元は `kiso/help_ja.py` と実装の登録情報です。`python3 -S scripts/compat.py --write` で再生成できます。",
        "",
    ]
    return "\n".join(body)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--scan", type=Path, help="Compare the saved inventory to a downloaded llms-full.txt"
    )
    cli.add_argument(
        "--write", action="store_true", help="Regenerate REFERENCE.md and COMMANDS.md offline"
    )
    cli.add_argument(
        "--check", action="store_true", help="Require the generated table to be up-to-date"
    )
    args = cli.parse_args()
    snapshot = json.loads(DATA.read_text(encoding="utf-8"))
    if args.scan:
        other = parse_docs(args.scan)
        print(
            json.dumps(
                {
                    "sha256": other["sha256"],
                    "differences": compare(snapshot["names"], other["names"]),
                },
                indent=2,
            )
        )
    content = render(snapshot)
    for path, text in ((REPORT, content), (MANUAL, manual())):
        if args.write:
            path.write_text(text, encoding="utf-8")
        if args.check and (not path.exists() or path.read_text(encoding="utf-8") != text):
            raise SystemExit(f"Regenerate docs/{path.name} with --write")
    print("\n".join(line for line in content.splitlines() if line.startswith("| ")))


if __name__ == "__main__":
    main()
