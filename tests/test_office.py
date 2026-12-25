"""Local document handling never needs an office suite, network or model."""

import base64
import io
import unittest
import zipfile
from xml.etree import ElementTree as ET

from kiso.office import aggregate, import_document, upload, validate_documents
from kiso.office_export import download
from kiso.util import KisoError, dumps


def package(parts, compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as z:
        for path, xml in parts.items():
            z.writestr(path, xml)
    return buffer.getvalue()


def exported(fmt, data):
    response = download({"data": data, "format": fmt})
    return base64.b64decode(response["data"], validate=True)


def workbook(data, *, target="worksheets/data.xml", date_1904=False):
    return package(
        {
            "xl/workbook.xml": f"""<workbook xmlns:r="urn:rel">
          <workbookPr date1904="{int(date_1904)}"/>
          <sheets><sheet name="秘密" state="veryHidden" r:id="ignored"/>
          <sheet name="売上" r:id="first"/></sheets></workbook>""",
            "xl/_rels/workbook.xml.rels": f"""<Relationships>
          <Relationship Id="first" Target="{target}"/>
          <Relationship Id="ignored" Target="worksheets/hidden.xml"/></Relationships>""",
            "xl/worksheets/data.xml": data,
            "xl/worksheets/hidden.xml": "<worksheet>機密</worksheet>",
            "xl/sharedStrings.xml": "<sst><si><r><t>商</t></r><r><t>品</t></r><rPh><t>ショウヒン</t></rPh></si></sst>",
            "xl/styles.xml": """<styleSheet><numFmts>
          <numFmt numFmtId="166" formatCode="yyyy/mm/dd"/></numFmts>
          <cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="166"/></cellXfs>
          </styleSheet>""",
        }
    )


class TestDocuments(unittest.TestCase):
    def test_text_and_japanese_tables(self):
        text = '明細,金額\r\n"支店, 本店","1,200"\r\n交通費,150,未精算\r\n'
        for encoding in ("utf-8-sig", "utf-16", "cp932"):
            result = upload(
                {"name": "経費.CSV", "data": base64.b64encode(text.encode(encoding)).decode()}
            )
            self.assertEqual(result["kind"], "table")
            self.assertEqual(
                result["tables"][0]["rows"],
                [["明細", "金額", ""], ["支店, 本店", "1,200", ""], ["交通費", "150", "未精算"]],
            )
            self.assertEqual(result["text"], text.replace("\r\n", "\n"))
        self.assertEqual(
            import_document("予定.tsv", b"a\tb\n1\t2")["tables"][0]["rows"][1], ["1", "2"]
        )
        self.assertEqual(import_document("会議.MARKDOWN", b"# a")["kind"], "markdown")
        self.assertEqual(import_document("Memo.txt", b"# a")["kind"], "text")

    def test_unexpected_files_are_rejected(self):
        for name, raw in [
            ("../a.txt", b"unsafe"),
            ("a/b.md", b"unsafe"),
            ("a\\b.txt", b"unsafe"),
            (".env.txt", b"env"),
            ("name\nfile.md", b"user"),
            ("a.xlsm", b"x"),
            ("a.doc", b"x"),
            ("a.docx", b"broken"),
            ("a.txt", b"\0\0"),
            ("a.md", b" "),
            ("a.md", b"a" * 100001),
            ("a.md", b"x" * (5 * 1024**2 + 1)),
            ("a.csv", b'"incomplete'),
            ("a.csv", b"a," * 129),
            ("a.csv", b"1\n" * 5001),
            ("a.csv", b"head," * 99 + b"head\n" + b"1\n" * 299),
        ]:
            with self.subTest(name=name), self.assertRaises(KisoError):
                import_document(name, raw)
        for obj in [
            {"data": "???", "name": "a.txt"},
            {"path": "a.txt", "data": "YQ==", "name": "a.txt"},
        ]:
            with self.assertRaises(KisoError):
                upload(obj)

    def test_attachment_limits_apply_across_files(self):
        item = {"name": "会議.md", "text": "要点"}
        for bad in [
            None,
            {},
            [item] * 5,
            [dict(item, path="/fake")],
            [dict(item, text="a" * 50001)] * 2,
            [dict(item, text="\ud800")],
            [dict(item, text="秘密\x00")],
            [dict(item, text=[])],
        ]:
            with self.assertRaises(KisoError):
                validate_documents(bad)
        self.assertEqual(validate_documents([item]), [item])

    def test_word_and_slides_skip_hidden_content_and_notes(self):
        body = """<w:document xmlns:w="urn:w"><w:body><w:p>
          <w:r><w:t>第1回</w:t><w:tab/><w:t>会議</w:t></w:r>
          <w:r><w:rPr><w:vanish/></w:rPr><w:t>非表示</w:t></w:r></w:p>
          <w:tbl><w:tr><w:tc><w:p><w:r><w:t>部署</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>総務</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
          </w:body></w:document>"""
        raw = package({"word/document.xml": body, "word/comments.xml": "コメント"})
        self.assertEqual(import_document("議事録.docx", raw)["text"], "第1回\t会議\n部署\t総務")
        slides = package(
            {
                "ppt/presentation.xml": '<presentation xmlns:r="urn:r"><sldIdLst>'
                '<sldId r:id="b"/><sldId r:id="a"/><sldId r:id="c"/></sldIdLst></presentation>',
                "ppt/_rels/presentation.xml.rels": "<Relationships>"
                '<r Id="a" Target="slides/slide1.xml"/><r Id="b" Target="slides/slide2.xml"/>'
                '<r Id="c" Target="slides/slide3.xml"/></Relationships>',
                "ppt/slides/slide1.xml": "<sld><p><r><t>計画</t></r></p></sld>",
                "ppt/slides/slide2.xml": "<sld><p><r><t>概要</t></r></p></sld>",
                "ppt/slides/slide3.xml": '<sld show="0"><p><t>未公開</t></p></sld>',
                "ppt/notesSlides/notesSlide1.xml": "<p><t>発表者のメモ</t></p>",
            }
        )
        self.assertEqual(
            import_document("発表.pptx", slides)["text"], "スライド 1\n概要\nスライド 2\n計画"
        )

    def test_no_xml_entities_external_parts_or_large_xml(self):
        for payload in (
            '<!DOCTYPE w [<!ENTITY note "block">]><w><body><p>&note;</p></body></w>',
            "<w><body>" + "x" * (6 * 1024**2) + "</body></w>",
            "<w><body><p>",
            b"\xff\xfe\x01",
        ):
            with self.assertRaises(KisoError):
                import_document("a.docx", package({"word/document.xml": payload}))
        for path in ("https://example.org/data", "../worksheets/data.xml"):
            with self.assertRaises(KisoError):
                import_document("a.xlsx", workbook("<sheet/>", target=path))
        with self.assertRaises(KisoError):
            import_document("a.docx", package({"word/document.xml": "<w/>"}, zipfile.ZIP_LZMA))

    def test_excel_order_visibility_dates_and_formula_cache(self):
        xml = """<worksheet><cols><col min="2" max="2" hidden="1"/></cols>
          <sheetData><row><c r="A1" t="s"><v>0</v></c><c r="B1" t="str"><v>非表示</v></c>
          <c r="C1" t="inlineStr"><is><t>金額</t></is></c></row>
          <row hidden="1"><c t="str"><v>非公開</v></c></row>
          <row><c r="A3" s="1"><v>45292</v></c><c r="C3"><f>1+2</f><v>3</v></c></row>
          <row><c r="A4" s="2"><v>45292.5</v></c><c r="C4"><f>2+6</f></c></row>
          <row><c/><c/><c t="b"><v>1</v></c></row></sheetData></worksheet>"""
        result = import_document("決算.xlsx", workbook(xml))
        self.assertEqual(
            result["tables"],
            [
                {
                    "title": "売上",
                    "rows": [
                        ["商品", "金額"],
                        ["2024-01-01", "3"],
                        ["2024-01-01 12:00:00", "［未計算］"],
                        ["", "TRUE"],
                    ],
                }
            ],
        )
        for forbidden in ("機密", "非公開", "2+6", "1+2", "秘密"):
            self.assertNotIn(forbidden, dumps(result))
        self.assertNotIn("非表示", result["text"])
        self.assertTrue(any("数式" in t for t in result["notes"]))
        result = import_document("決算.xlsx", workbook(xml, date_1904=True))
        self.assertIn("2028-01-02", result["text"])

    def test_invalid_cells(self):
        for cell in ('<c r="XFD1"><v>1</v></c>', '<c t="s"><v>42</v></c>', '<c r="!"><v>1</v></c>'):
            with self.assertRaises(KisoError):
                import_document(
                    "a.xlsx",
                    workbook(f"<worksheet><sheetData><row>{cell}</row></sheetData></worksheet>"),
                )


class TestAnalysisAndExport(unittest.TestCase):
    def test_exact_group_totals_no_double_counting_and_clear_omissions(self):
        rows = [
            ["部署", "金額"],
            ["営業", " ￥１，２３０ "],
            ["総務", "0.1"],
            ["総務", "0.2円"],
            ["営業", "-20"],
            ["総務", "要確認"],
            ["総務"],
            ["小計", "1210"],
            ["計画", ""],
            ["総計", "999"],
        ]
        result = aggregate({"rows": rows, "value": 1, "group": 0})
        self.assertEqual(
            result["rows"][1:],
            [
                ["営業", "2", "1210", "605", "-20", "1230"],
                ["総務", "2", "0.3", "0.15", "0.1", "0.2"],
                ["総合計", "4", "1210.3", "302.575", "-20", "1230"],
            ],
        )
        for s in ("単位 円", "数値以外 1件", "空欄 2件", "合計行 2件"):
            self.assertIn(s, result["note"])
        self.assertNotIn("要確認", result["text"])
        # A second summary of these results must not add the grand total twice.
        self.assertEqual(aggregate({"rows": result["rows"], "value": 2})["rows"][1][2], "1210.3")

    def test_invalid_numbers_groupings_and_no_currency_mixing(self):
        invalid = [
            {"rows": [["金額"], ["1,00"], ["=2+3"], ["NaN"], ["3.5%"], ["-"]], "value": 0},
            {"rows": [["金額"], ["$1.00"], ["200円"]], "value": 0},
            {"rows": [["金額"], ["200"]], "value": True},
            {"rows": [["金額"], ["200"]], "value": 0, "group": 0},
            {"rows": [["金額"], ["200"]], "value": -1},
            {
                "rows": [["金額", "番号"]] + [["1", str(i)] for i in range(201)],
                "value": 0,
                "group": 1,
            },
        ]
        for obj in invalid:
            with self.assertRaises(KisoError):
                aggregate(obj)

    def test_excel_inert_text_numbers_widths_and_unicode(self):
        rows = [
            ["番号", "金額", "備考", "仕入先"],
            ["0012", "-13.75", "=1+2", "日本語 & <b>"],
            ["1234567891234567", "400", "+123", "𠮷野"],
            ["-TEXT", "0", "@Alert", "A\nB"],
        ]
        data = exported("xlsx", rows)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for filename in z.namelist():
                ET.fromstring(z.read(filename))
            xml = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(xml.find(".//{*}pane").get("state"), "frozen")
            self.assertEqual(xml.find("{*}autoFilter").get("ref"), "A1:D4")
            self.assertFalse(xml.findall(".//{*}f"))
            nums = [c.get("r") for c in xml.findall('.//{*}c[@t="n"]')]
            self.assertEqual(nums, ["B2", "B3", "B4"])
        self.assertEqual(import_document("再読込.xlsx", data)["tables"][0]["rows"], rows)
        wide = [[str(n) for n in range(128)]]
        self.assertEqual(
            import_document("横長.xlsx", exported("xlsx", wide))["tables"][0]["rows"], wide
        )

    def test_word_headings_breaks_and_table(self):
        blocks = [
            ["h1", "営業会議"],
            ["text", "一行目\n二行目\t<経費> & 売上"],
            ["h2", "次の作業"],
            ["table", [["発注", "担当"], ["看板", "営業部\n総務部"]]],
            ["code", "a < b"],
        ]
        data = exported("docx", blocks)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for filename in z.namelist():
                ET.fromstring(z.read(filename))
            doc = ET.fromstring(z.read("word/document.xml"))
            self.assertEqual(len(doc.findall(".//{*}pStyle")), 2)
            self.assertIsNotNone(doc.find(".//{*}tblHeader"))
            self.assertNotIn(b"External", z.read("word/_rels/document.xml.rels"))
        text = import_document("会議.docx", data)["text"]
        self.assertIn("一行目\n二行目\t<経費> & 売上", text)
        self.assertIn("看板\t営業部\n総務部", text)
        self.assertIn("a < b", text)

    def test_invalid_export_input(self):
        for fmt, data in [
            ("xlsx", [[12]]),
            ("pdf", []),
            ("xlsx", [[{}]]),
            ("docx", [["text", "\x0b"]]),
            ("docx", [["image", "a"]]),
            ("xlsx", [[]]),
            ("xlsx", [[" " * 32001]]),
            ("docx", [["h8", "bad"]]),
            ("docx", [["text", "a" * 100001]]),
            ("docx", [["table", [["a"] * 64]]]),
            ("docx", [["text", None]]),
        ]:
            with self.assertRaises(KisoError):
                exported(fmt, data)
