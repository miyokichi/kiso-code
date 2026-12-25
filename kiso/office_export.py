"""Generate small, inert OOXML files in memory from the visible document or table."""

from __future__ import annotations

import base64
import io
import re
import unicodedata
import zipfile
from xml.sax.saxutils import escape

from .office import MAX_CHARS, TOO_BIG, _rows
from .util import KisoError

_NS = "http://schemas.openxmlformats.org"
_R = _NS + "/officeDocument/2006/relationships"
_W = _NS + "/wordprocessingml/2006/main"
_X = _NS + "/spreadsheetml/2006/main"
_MIME = "application/vnd.openxmlformats-officedocument."
_WORD = "wordprocessingml.document"
_BOOK = "spreadsheetml.sheet"
_INVALID = "保存できる文章または表を指定してください。"
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml(text):
    if _BAD_XML.search(text):
        raise KisoError("保存できない制御文字が含まれています。")
    return escape(text.replace("\r\n", "\n").replace("\r", "\n"))


def _rels(entries):
    links = "".join(
        f'<Relationship Id="rId{i}" Type="{_R}/{kind}" Target="{target}"/>'
        for i, (kind, target) in enumerate(entries, 1)
    )
    return f'<Relationships xmlns="{_NS}/package/2006/relationships">{links}</Relationships>'


def _package(parts, content_types, main):
    types = "".join(
        f'<Override PartName="/{part}" ContentType="{_MIME}{kind}+xml"/>'
        for part, kind in content_types.items()
    )
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{_NS}/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>' + types + "</Types>"
    )
    parts["_rels/.rels"] = _rels([("officeDocument", main)])
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for path, xml in parts.items():
            z.writestr(path, _XML + xml)
    return base64.b64encode(stream.getvalue()).decode("ascii")


def _widths(rows):
    widths = [0] * max(map(len, rows))
    if not widths:
        raise KisoError(_INVALID)
    for row in rows:
        for col, cell in enumerate(row):
            width = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in cell[:48])
            widths[col] = max(widths[col], min(52, width + 4))
    return [max(10, w) for w in widths]


def _word_styles():
    styles = [
        f'<w:styles xmlns:w="{_W}">',
        (
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
            '<w:pPr><w:spacing w:after="120" w:line="330" w:lineRule="auto"/></w:pPr>'
            '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Yu Gothic"/>'
            '<w:color w:val="192F2B"/><w:sz w:val="22"/><w:lang w:eastAsia="ja-JP"/></w:rPr></w:style>'
        ),
    ]
    for level, size in enumerate((38, 32, 28, 26, 24, 22), 1):
        styles.append(
            f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/>'
            '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr>'
            '<w:keepNext/><w:keepLines/><w:spacing w:before="200" w:after="120"/>'
            f'<w:outlineLvl w:val="{level - 1}"/></w:pPr><w:rPr><w:b/><w:color w:val="04634F"/>'
            f'<w:sz w:val="{size}"/></w:rPr></w:style>'
        )
    return "".join(styles) + "</w:styles>"


def _paragraph(text, kind):
    ppr = rpr = ""
    if len(kind) == 2 and kind.startswith("h"):
        ppr = f'<w:pStyle w:val="Heading{kind[1]}"/>'
    elif kind == "code":
        ppr = '<w:shd w:val="clear" w:fill="F1F5F4"/><w:ind w:left="100"/>'
        rpr = '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="19"/>'
    elif kind in ("header", "cell"):
        ppr = '<w:spacing w:before="50" w:after="50"/>'
        if kind == "header":
            rpr = '<w:b/><w:color w:val="FFFFFF"/>'
    span = '<w:t xml:space="preserve">'
    body = _xml(text).replace("\n", "</w:t><w:br/>" + span).replace("\t", "</w:t><w:tab/>" + span)
    return f"<w:p><w:pPr>{ppr}</w:pPr><w:r><w:rPr>{rpr}</w:rPr>{span}{body}</w:t></w:r></w:p>"


def _word_table(rows, available):
    widths = _widths(rows)
    total = sum(widths)
    sizes = [available * w // total for w in widths]
    borders = "".join(
        f'<w:{edge} w:val="single" w:sz="4" w:color="CADAD4"/>'
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    grid = "".join(f'<w:gridCol w:w="{size}"/>' for size in sizes)
    result = [
        (
            f'<w:tbl><w:tblPr><w:tblW w:w="{available}" w:type="dxa"/>'
            f'<w:tblBorders>{borders}</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr>'
            f"<w:tblGrid>{grid}</w:tblGrid>"
        )
    ]
    for i, row in enumerate(rows):
        result.append("<w:tr>" if i else "<w:tr><w:trPr><w:tblHeader/></w:trPr>")
        fill = "066851" if not i else ("F3F8F6" if i % 2 == 0 else "FFFFFF")
        for col, size in enumerate(sizes):
            para = _paragraph(row[col] if col < len(row) else "", "cell" if i else "header")
            result.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{size}" w:type="dxa"/>'
                f'<w:shd w:val="clear" w:fill="{fill}"/></w:tcPr>{para}</w:tc>'
            )
        result.append("</w:tr>")
    return "".join(result) + "</w:tbl><w:p/>"


def _docx(blocks):
    if not isinstance(blocks, list) or not 0 < len(blocks) <= 5000:
        raise KisoError(_INVALID)
    size = cells = breaks = 0
    wide = False
    for block in blocks:
        if not isinstance(block, list) or len(block) != 2:
            raise KisoError(_INVALID)
        kind, value = block
        if kind == "table":
            cols = max(map(len, _rows(value)))
            if cols > 63:
                raise KisoError("Word の表は63列までです。表の Excel 保存をご利用ください。")
            cells += cols * len(value)
            wide |= cols > 6
            texts = (cell for row in value for cell in row)
        elif kind in ("text", "code", "h1", "h2", "h3", "h4", "h5", "h6") and isinstance(
            value, str
        ):
            texts = (value,)
        else:
            raise KisoError(_INVALID)
        for t in texts:
            size += len(t)
            breaks += t.count("\n") + t.count("\t") + t.count("\r")
        if size > MAX_CHARS or cells > 16000 or breaks > 15000:
            raise KisoError(TOO_BIG)
    if not size:
        raise KisoError(_INVALID)
    paper = 'w:w="16838" w:h="11906" w:orient="landscape"' if wide else 'w:w="11906" w:h="16838"'
    body = "".join(
        _word_table(value, 14678 if wide else 9746) if kind == "table" else _paragraph(value, kind)
        for kind, value in blocks
    )
    document = (
        f'<w:document xmlns:w="{_W}"><w:body>{body}<w:sectPr><w:pgSz {paper}/>'
        '<w:pgMar w:top="1134" w:right="1080" w:bottom="1134" w:left="1080" '
        'w:header="540" w:footer="540" w:gutter="0"/></w:sectPr></w:body></w:document>'
    )
    return _package(
        {
            "word/document.xml": document,
            "word/styles.xml": _word_styles(),
            "word/_rels/document.xml.rels": _rels([("styles", "styles.xml")]),
        },
        {"word/document.xml": _WORD + ".main", "word/styles.xml": "wordprocessingml.styles"},
        "word/document.xml",
    )


def _col(n):
    name = ""
    while n:
        n, suffix = divmod(n - 1, 26)
        name = chr(65 + suffix) + name
    return name


def _cell(value, coord, header):
    # Only unambiguous, finite decimals that fit Excel's precision become numbers.
    # Identifiers, leading zeroes and all formula-like text stay literal strings.
    if (
        not header
        and re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", value)
        and len(value.lstrip("-").replace(".", "")) <= 15
    ):
        return f'<c r="{coord}" t="n"><v>{value}</v></c>'
    style = 1 if header else 0
    return (
        f'<c r="{coord}" s="{style}" t="inlineStr"><is>'
        f'<t xml:space="preserve">{_xml(value)}</t></is></c>'
    )


_X_STYLES = f"""<styleSheet xmlns="{_X}">
<fonts count="2">
<font><name val="Yu Gothic"/><sz val="11"/></font>
<font><name val="Yu Gothic"/><b/><color rgb="FFFFFFFF"/><sz val="11"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF066851"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="2">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">
<alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1">
<alignment vertical="center" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _xlsx(rows):
    widths = _widths(_rows(rows))
    if not any(any(row) for row in rows):
        raise KisoError(_INVALID)
    bounds = f"A1:{_col(len(widths))}{len(rows)}"
    columns = "".join(
        f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>'
        for i, width in enumerate(widths, 1)
    )
    data = []
    for i, row in enumerate(rows, 1):
        cells = "".join(_cell(v, _col(j) + str(i), i == 1) for j, v in enumerate(row, 1))
        height = ' ht="25" customHeight="1"' if i == 1 else ""
        data.append(f'<row r="{i}"{height}>{cells}</row>')
    sheet = (
        f'<worksheet xmlns="{_X}"><dimension ref="{bounds}"/><sheetViews>'
        '<sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        f'<cols>{columns}</cols><sheetData>{"".join(data)}</sheetData><autoFilter ref="{bounds}"/></worksheet>'
    )
    book = (
        f'<workbook xmlns="{_X}" xmlns:r="{_R}"><sheets>'
        '<sheet name="一覧" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    return _package(
        {
            "xl/workbook.xml": book,
            "xl/worksheets/sheet1.xml": sheet,
            "xl/styles.xml": _X_STYLES,
            "xl/_rels/workbook.xml.rels": _rels(
                [("worksheet", "worksheets/sheet1.xml"), ("styles", "styles.xml")]
            ),
        },
        {
            "xl/workbook.xml": _BOOK + ".main",
            "xl/worksheets/sheet1.xml": "spreadsheetml.worksheet",
            "xl/styles.xml": "spreadsheetml.styles",
        },
        "xl/workbook.xml",
    )


def download(obj):
    if set(obj) != {"format", "data"}:
        raise KisoError(_INVALID)
    if obj["format"] == "docx":
        return {"data": _docx(obj["data"]), "mime": _MIME + _WORD}
    if obj["format"] == "xlsx":
        return {"data": _xlsx(obj["data"]), "mime": _MIME + _BOOK}
    raise KisoError(_INVALID)
