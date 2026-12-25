"""Bounded, in-memory document import and decimal summaries for the local panel.

Read selected text, not a file system path. Never invoke an office suite, run a
macro, evaluate a spreadsheet formula or follow an external relationship.
"""

from __future__ import annotations

import base64
import binascii
import csv
import io
import posixpath
import re
import struct
import unicodedata
import zipfile
import zlib
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from xml.etree import ElementTree as ET

from .files import MAX_MEDIA, _decode
from .permissions import secret_file
from .util import KisoError, printable_path

MAX_CHARS = 100_000
MAX_ROWS = 5000
MAX_COLUMNS = 128
MAX_CELLS = 25_000
_DATE_FORMATS = {str(n) for n in (14, 15, 16, 17, 22, *range(27, 32), 36, *range(50, 59))}
TEXT_TYPES = {".md", ".markdown", ".txt", ".csv", ".tsv"}
OFFICE_TYPES = {".docx", ".xlsx", ".pptx"}
TABLE_TYPES = {".csv", ".tsv", ".xlsx"}
TOO_BIG = "資料が大きすぎます。必要な範囲だけを別のファイルにして添付してください。"
INVALID = "資料を読み込めません。形式、破損、暗号化の有無を確認してください。"


def _name(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 255
        or not printable_path(value)
        or any(c in value for c in ("/", "\\", ":"))
        or value != value.strip()
        or value.startswith(".")
        or secret_file(Path(value))
        or Path(value).suffix.lower() not in TEXT_TYPES | OFFICE_TYPES
    ):
        raise KisoError("資料は Markdown、TXT、CSV、TSV、DOCX、XLSX、PPTX を選択してください。")
    return value


def validate_documents(value):
    """The browser submits just the text the user could inspect before sending."""
    if not isinstance(value, list) or len(value) > 4:
        raise KisoError("一度に添付できる資料は4件までです。")
    size = 0
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "text"}:
            raise KisoError(INVALID)
        name, text = _name(item["name"]), item["text"]
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise KisoError("空の資料・バイナリファイルは添付できません。")
        size += len(text)
        if size > MAX_CHARS:
            raise KisoError("添付する資料の本文は合計 10 万文字までです。")
        if re.search(r"[\ud800-\udfff]", text):
            raise KisoError(INVALID)
        result.append({"name": name, "text": text})
    return result


def _text(raw):
    try:
        value = _decode(raw)
    except KisoError:
        if b"\x00" in raw:
            raise KisoError(INVALID) from None
        try:
            value = raw.decode("cp932")
        except UnicodeError as exc:
            raise KisoError(
                "UTF-8、BOM 付き UTF-16、または Shift_JIS で保存してください。"
            ) from exc
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f]", value):
        raise KisoError(INVALID)
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _rows(values):
    if not isinstance(values, list) or not values or len(values) > MAX_ROWS:
        raise KisoError("表は見出しを含めて 1〜5,000 行で指定してください。")
    count = size = 0
    for row in values:
        if not isinstance(row, list) or len(row) > MAX_COLUMNS:
            raise KisoError("表の列数は128列までです。")
        count += len(row)
        for cell in row:
            if not isinstance(cell, str) or len(cell) > 32000:
                raise KisoError(INVALID)
            size += len(cell)
        if count > MAX_CELLS or size > MAX_CHARS:
            raise KisoError(TOO_BIG)
    width = max(map(len, values))
    if not width or width * len(values) > MAX_CELLS:
        raise KisoError(TOO_BIG)
    return values


def _rectangle(rows):
    """Include columns that have data but no corresponding header."""
    width = max(map(len, _rows(rows)))
    return [row + [""] * (width - len(row)) for row in rows]


def _tsv(rows):
    buffer = io.StringIO()
    csv.writer(buffer, delimiter="\t", lineterminator="\n").writerows(rows)
    return buffer.getvalue().rstrip("\n")


def _type(tag):
    return tag.rsplit("}", 1)[-1]


def _children_text(element):
    # Excel phonetic guides are alternate readings of the same text.
    return "".join(
        node.text or ""
        for child in element
        if _type(child.tag) != "rPh"
        for node in child.iter()
        if _type(node.tag) == "t"
    )


class _Package:
    def __init__(self, z):
        self.z = z
        members = z.infolist()
        if len(members) > 2000 or len({m.filename for m in members}) != len(members):
            raise KisoError(INVALID)
        if sum(m.file_size for m in members) > 32 * 1024**2:
            raise KisoError(TOO_BIG)
        self.remaining = 16 * 1024**2

    def read(self, name):
        info = self.z.getinfo(name)
        if info.file_size > min(self.remaining, 6 * 1024**2) or info.flag_bits & 1:
            raise KisoError(TOO_BIG)
        self.remaining -= info.file_size
        # Office XML is UTF-8. Reject DTDs, entity declarations and other encodings.
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise KisoError(INVALID)
        with self.z.open(info) as stream:
            raw = stream.read(info.file_size + 1)
        if len(raw) != info.file_size:
            raise KisoError(INVALID)
        text = raw.decode("utf-8-sig")
        if "\0" in text or "<!DOCTYPE" in text or "<!ENTITY" in text or text.count("<") > 250000:
            raise KisoError(INVALID)
        return ET.fromstring(text)

    def optional(self, name):
        return self.read(name) if name in self.z.NameToInfo else ()


def _word_text(paragraph):
    parts = []
    for run in paragraph.iterfind(".//{*}r"):
        hidden = run.find("./{*}rPr/{*}vanish")
        if hidden is not None and next(
            (v for k, v in hidden.items() if _type(k) == "val"), "1"
        ) not in ("0", "false", "off"):
            continue
        for node in run:
            tag = _type(node.tag)
            if tag == "t":
                parts.append(node.text or "")
            elif tag in ("br", "cr", "tab"):
                parts.append("\t" if tag == "tab" else "\n")
    return "".join(parts)


def _word(package):
    body = package.read("word/document.xml").find("{*}body")
    if body is None:
        raise KisoError(INVALID)
    parts = []
    for child in body:
        kind = _type(child.tag)
        if kind == "p":
            parts.append(_word_text(child))
        elif kind == "tbl":
            for row in child.findall("{*}tr"):
                parts.append(
                    "\t".join(
                        "\n".join(_word_text(p) for p in cell.findall("{*}p"))
                        for cell in row.findall("{*}tc")
                    )
                )
    return "\n".join(parts).strip()


def _slides(package):
    paths = {
        int(m[1]): path
        for path in package.z.namelist()
        if (m := re.fullmatch(r"ppt/slides/slide(\d{1,6})\.xml", path))
    }
    if len(paths) > 200:
        raise KisoError(TOO_BIG)
    ordered = [paths[n] for n in sorted(paths)]
    if "ppt/presentation.xml" in package.z.NameToInfo:
        presentation = package.read("ppt/presentation.xml")
        relations = _relations(package, "ppt", "presentation.xml")
        ids = presentation.findall("./{*}sldIdLst/{*}sldId")
        if ids and relations:
            ordered = [relations[_rel_id(s)] for s in ids]
    if len(ordered) > 200 or len(set(ordered)) != len(ordered):
        raise KisoError(TOO_BIG)
    chunks = []
    for n, path in enumerate(ordered, 1):
        if path not in paths.values():
            raise KisoError(INVALID)
        slide = package.read(path)
        if slide.get("show") in {"0", "false"}:
            continue
        chunks.append(f"スライド {n}")
        chunks.extend(_children_text(p) for p in slide.iterfind(".//{*}p"))
    return "\n".join(chunks).strip()


def _rel_id(node):
    return next((v for k, v in node.attrib.items() if k.endswith("}id")), "")


def _relations(package, folder, part):
    result = {}
    for rel in package.optional(f"{folder}/_rels/{part}.rels"):
        target = rel.get("Target", "")
        if rel.get("TargetMode", "Internal") != "Internal" or ":" in target or "\\" in target:
            continue
        path = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
        if path.startswith(folder + "/"):
            result[rel.get("Id")] = path
    return result


def _column(letters):
    result = 0
    for ch in letters:
        result = result * 26 + ord(ch) - 64
    return result - 1


def _date_styles(package):
    styles = package.optional("xl/styles.xml")
    if not len(styles):
        return set()
    formats = {}
    for f in styles.findall("./{*}numFmts/{*}numFmt"):
        formats[f.get("numFmtId")] = re.sub(r'"[^"]*"|\\.', "", f.get("formatCode", ""))
    result = set()
    for i, xf in enumerate(styles.findall("./{*}cellXfs/{*}xf")):
        num = xf.get("numFmtId", "0")
        if num in _DATE_FORMATS or re.search("[yd]", formats.get(num, ""), re.IGNORECASE):
            result.add(str(i))
    return result


def _excel_date(value, use_1904):
    number = float(value)
    if not use_1904 and 60 <= number < 61:
        return value
    epoch = date(1904, 1, 1) if use_1904 else date(1899, 12, 31 if number < 60 else 30)
    day = epoch + timedelta(days=int(number))
    secs = round((number - int(number)) * 86400)
    carry, secs = divmod(secs, 86400)
    day += timedelta(days=carry)
    return day.isoformat() + (
        f" {secs // 3600:02}:{secs // 60 % 60:02}:{secs % 60:02}" if secs else ""
    )


def _sheets(package, warnings):
    book = package.read("xl/workbook.xml")
    settings = book.find("{*}workbookPr")
    use_1904 = settings is not None and settings.get("date1904") in {"true", "1"}
    shared = [
        _children_text(t) for t in package.optional("xl/sharedStrings.xml") if _type(t.tag) == "si"
    ]
    styles = _date_styles(package)
    paths = _relations(package, "xl", "workbook.xml")
    output = []
    count = size = 0
    for sheet in book.findall("./{*}sheets/{*}sheet"):
        if sheet.get("state", "visible") != "visible":
            warnings.add("非表示シートを除外しました。")
            continue
        path = paths.get(_rel_id(sheet), "")
        if not path.startswith("xl/worksheets/") or len(output) >= 20:
            raise KisoError(INVALID)
        xml = package.read(path)
        rows, hidden = [], set()
        for col in xml.findall("./{*}cols/{*}col"):
            if col.get("hidden") in ("1", "true"):
                hidden.update(
                    range(max(0, int(col.get("min")) - 1), min(MAX_COLUMNS, int(col.get("max"))))
                )
        if hidden:
            warnings.add("非表示列を除外しました。")
        for row in xml.iterfind("./{*}sheetData/{*}row"):
            if row.get("hidden") in ("1", "true"):
                warnings.add("非表示行を除外しました。")
                continue
            line = []
            cursor = 0
            for cell in row.findall("{*}c"):
                label = cell.get("r")
                if label is None:
                    pos = cursor
                else:
                    m = re.fullmatch(r"([A-Z]{1,3})\d{1,7}", label)
                    if not m:
                        raise KisoError(INVALID)
                    pos = _column(m[1])
                cursor = pos + 1
                if pos in hidden:
                    continue
                kind, value = cell.get("t", "n"), cell.findtext("{*}v", "")
                if cell.find("{*}f") is not None:
                    warnings.add("数式は再計算せず、保存済みの値を使用します。")
                    if not value:
                        value, kind = "［未計算］", "str"
                if kind == "s":
                    index = int(value)
                    if not 0 <= index < len(shared):
                        raise KisoError(INVALID)
                    value = shared[index]
                elif kind == "inlineStr":
                    content = cell.find("{*}is")
                    value = _children_text(content) if content is not None else ""
                elif kind == "b":
                    value = "TRUE" if value == "1" else "FALSE"
                elif kind == "n" and value and cell.get("s") in styles:
                    value = _excel_date(value, use_1904)
                if not value:
                    continue
                if pos >= MAX_COLUMNS or pos < len(line):
                    raise KisoError(TOO_BIG)
                size += len(value)
                if size > MAX_CHARS:
                    raise KisoError(TOO_BIG)
                line.extend([""] * (pos - len(line)))
                line.append(value)
            if line:
                if hidden:
                    line = [v for i, v in enumerate(line) if i not in hidden]
                count += len(line)
                if count > MAX_CELLS or len(rows) >= MAX_ROWS:
                    raise KisoError(TOO_BIG)
                rows.append(line)
        if rows:
            count += len(rows) * max(map(len, rows)) - sum(map(len, rows))
            if count > MAX_CELLS:
                raise KisoError(TOO_BIG)
            output.append({"title": sheet.get("name", ""), "rows": _rectangle(rows)})
    if not output:
        raise KisoError("表示できるデータがありません。")
    return output


def import_document(name, raw):
    """Extract a transient display model and an exact, inspectable text attachment."""
    name = _name(name)
    if not raw or len(raw) > MAX_MEDIA:
        raise KisoError("各資料は空でない 5 MiB 以下のファイルにしてください。")
    suffix = Path(name).suffix.lower()
    tables = []
    notes = set()
    try:
        if suffix in TEXT_TYPES:
            text = _text(raw)
            if len(text) > MAX_CHARS:
                raise KisoError(TOO_BIG)
            if suffix in TABLE_TYPES:
                delimiter = "\t" if suffix == ".tsv" else ","
                reader = csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
                rows = [row for row in reader if row]
                tables = [{"title": name, "rows": _rectangle(rows)}]
        else:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                package = _Package(z)
                if suffix == ".docx":
                    text = _word(package)
                    notes.add(
                        "本文と表の文字を抽出しました。画像やヘッダー、コメントなどは対象外です。"
                    )
                elif suffix == ".pptx":
                    text = _slides(package)
                    notes.add(
                        "スライド上の文字を抽出しました。画像、発表者ノートなどは対象外です。"
                    )
                else:
                    tables = _sheets(package, notes)
                    if len(tables) > 1:
                        for table in tables:
                            table["tsv"] = _tsv(table["rows"])
                    text = "\n\n".join(
                        "シート　" + t["title"] + "\n" + _tsv(t["rows"]) for t in tables
                    )
                    notes.add("空の行と書式を省略し、表示対象のシートをタブ区切りで抽出しました。")
    except (
        zipfile.BadZipFile,
        OSError,
        ValueError,
        OverflowError,
        RuntimeError,
        KeyError,
        TypeError,
        ET.ParseError,
        csv.Error,
        zlib.error,
        struct.error,
    ) as exc:
        raise KisoError(INVALID) from exc
    validate_documents([{"name": name, "text": text}])
    kind = "table" if tables else "markdown" if suffix in {".md", ".markdown"} else "text"
    return {"name": name, "kind": kind, "text": text, "tables": tables, "notes": sorted(notes)}


def upload(obj):
    if set(obj) != {"name", "data"} or not isinstance(obj["data"], str):
        raise KisoError(INVALID)
    if len(obj["data"]) > (MAX_MEDIA + 2) // 3 * 4:
        raise KisoError(TOO_BIG)
    try:
        raw = base64.b64decode(obj["data"], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise KisoError(INVALID) from exc
    return import_document(obj["name"], raw)


def _number(cell):
    text = unicodedata.normalize("NFKC", cell).strip().replace("−", "-")
    if len(text) > 48:
        return None
    match = re.fullmatch(r"([+-]?)([¥$€]?)\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(円?)", text)
    if not match or (match[2] and match[4] and match[2] != "¥"):
        return None
    try:
        unit = "円" if match[2] == "¥" else match[2] or match[4]
        return Decimal(match[1] + match[3].replace(",", "")), unit
    except InvalidOperation:
        return None


def aggregate(obj):
    """Group one numeric column. Do not infer missing values or add totals twice."""
    rows = _rows(obj.get("rows"))
    value, group = obj.get("value"), obj.get("group")
    for index in (value, group if group is not None else value):
        if type(index) is not int or not 0 <= index < len(rows[0]):
            raise KisoError("見出しにある列を選択してください。")
    if value == group:
        raise KisoError("分類と数値には異なる列を選択してください。")
    groups = {}
    units = set()
    omitted = {"空欄": 0, "数値以外": 0, "合計行": 0}
    with localcontext() as ctx:
        ctx.prec = 108
        for row in rows[1:]:
            if any(
                unicodedata.normalize("NFKC", s).strip().casefold()
                in {"合計", "小計", "総計", "総合計", "total", "subtotal", "grand total"}
                for i, s in enumerate(row)
                if i != value
            ):
                omitted["合計行"] += 1
                continue
            text = row[value].strip() if value < len(row) else ""
            parsed = _number(text)
            if not parsed:
                omitted["数値以外" if text else "空欄"] += 1
                continue
            number, unit = parsed
            if unit:
                units.add(unit)
            key = (
                "全体"
                if group is None
                else (row[group].strip() if group < len(row) else "") or "（空欄）"
            )
            groups.setdefault(key, []).append(number)
            if len(groups) > 200:
                raise KisoError("分類が200件を超えます。別の列を選択してください。")
        if len(units) > 1:
            raise KisoError("通貨が混在しています。通貨別に分けて集計してください。")
        if not groups:
            raise KisoError("集計できる数値がありません。1行目は見出しとして扱います。")

        def formatted(number):
            return format(number.normalize(), "f") if number else "0"

        def summary(key, values):
            total = sum(values)
            return [
                key,
                str(len(values)),
                formatted(total),
                formatted(round(total / len(values), 4)),
                formatted(min(values)),
                formatted(max(values)),
            ]

        label = rows[0][value] or f"{value + 1} 列目"
        heading = (rows[0][group] or f"{group + 1} 列目") if group is not None else "対象"
        result = [[heading, "件数", "合計", "平均", "最小", "最大"]]
        result.extend(summary(k, v) for k, v in groups.items())
        if group is not None:
            result.append(summary("総合計", [n for values in groups.values() for n in values]))
    note = f"数値列「{label}」" + ("　単位 " + next(iter(units)) if units else "")
    note += "　平均は小数第4位まで。"
    note += "除外 " + "、".join(f"{k} {v}件" for k, v in omitted.items())
    return {"rows": result, "note": note, "text": note + "\n" + _tsv(result)}


def preview(policy, name):
    """Require the same ignore checks and Read/Glob permissions as the picker."""
    from .files import _bytes, _mime
    from .project_map import listed_path

    path = listed_path(policy, name)
    suffix = path.suffix.lower()
    try:
        if suffix in TEXT_TYPES | OFFICE_TYPES:
            return import_document(path.name, _bytes(path, MAX_MEDIA))
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raw = _bytes(path, MAX_MEDIA)
            mime = _mime(raw)
            if mime and mime.startswith("image/"):
                return {
                    "kind": "image",
                    "src": "data:" + mime + ";base64," + base64.b64encode(raw).decode(),
                }
    except OSError as exc:
        raise KisoError(INVALID) from exc
    raise KisoError("この形式は資料のプレビューに対応していません。")
