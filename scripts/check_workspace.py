"""End-to-end browser checks for documents, Markdown, streaming and work skills.

Called from check_panel.py with its local Chromium. Uses a scripted provider only.
"""

import base64
import io
import tempfile
import threading
import zipfile
from pathlib import Path

from playwright.sync_api import expect

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.office import import_document
from kiso.providers import Script
from kiso.server import create_server
from kiso.types import Reply

MINUTES = """# 春の展示会　準備会議

**決定事項**　展示会を **5月20日** に開催します。会場は第2ホールです。

## 次のアクション

| 作業 | 担当 | 期限 |
| :--- | :---: | ---: |
| 会場に最終連絡 | 田中 | 4月15日 |
| 招待状の初稿を作成 | 営業部 | 4月17日 |
| 受付手順を共有 | 総務部 | 4月21日 |
"""

FOLLOW_UP = """
## 確認事項

- [x] 会場を予約
- [ ] オンライン配信の費用を確認
  - 見積もりは2社から取得する

> 次回は配信の有無を決定します。
"""
RICH = r"""# 表示の確認

## 一覧

1. `2 < 3` と *強調* と ~~訂正前~~
2. [案内](https://example.org/)  [不正](javascript:alert%281%29)
3. ![外部画像](https://example.org/private)
4. [見出しへ](#一覧)

---

<assessment id="untrusted">表示のみ</assessment>

<script id="notrun">throw Error('unexpected')</script>

<img id="bad" src="https://example.org/bad" onerror="throw Error('bad')">

| 番号 | 金額 | メモ |
|-----|----:|---|
| 00123 | -12.5 | =2+3 |
| 00210 | 40 | 甲\|乙<br>丙 |

```python
def cost(price):
    return price * 2
```

売上は $x^2$ とする。

$$
\frac{a}{\sqrt{b}} = c
$$

```mermaid
flowchart LR
A[申請] --> B{確認}
B --> C[承認]
```

```mermaid
sequenceDiagram
担当->>経理: 提出
経理-->>担当: 確認
```

```mermaid
pie title 金額の割合
"営業" : 70
"経理" : 30
```

```mermaid
unsupported diagram
```
"""
CSV_TEXT = """部署,内容,金額
営業,明細番号0115,"1,200"
総務,交通費,450
営業,会場費,800
総務,消耗品,12.5
広報,郵送費,500
広報,調整,-20
営業,未確定,
合計,,2942.5
"""


class Streaming(Script):
    def __init__(self):
        super().__init__(["# 集計結果\n\n合計は 2942.5 円です。", "選択範囲を確認しました。"])
        self.release = threading.Event()

    def complete(self, request, delta):
        if self.requests:
            return super().complete(request, delta)
        self.requests.append(request)
        delta(MINUTES)
        if not self.release.wait(18):
            raise RuntimeError("Streaming UI did not render before the answer finished")
        delta(FOLLOW_UP)
        return Reply(MINUTES + FOLLOW_UP)


def save_as(page, area, button, ext):
    with page.expect_download() as info:
        area.get_by_role("button", name=button, exact=True).click()
    download = info.value
    assert download.suggested_filename.endswith("." + ext)
    return download.path().read_bytes()


def upload(name, text, encoding="utf8"):
    return {"name": name, "mimeType": "text/plain", "buffer": text.encode(encoding)}


def two_sheets():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns:r="urn:rel"><sheets>'
            '<sheet name="社内" r:id="a"/><sheet name="共有" r:id="b"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            "<Relationships>"
            '<r Id="a" Target="worksheets/a.xml"/><r Id="b" Target="worksheets/b.xml"/></Relationships>',
        )
        for key, title in (("a", "社外秘の内容"), ("b", "確認対象")):
            z.writestr(
                "xl/worksheets/" + key + ".xml",
                f'<worksheet><sheetData><row><c t="str"><v>{title}</v></c>'
                "</row><row><c><v>123</v></c></row></sheetData></worksheet>",
            )
    return {
        "name": "計画.xlsx",
        "mimeType": "application/octet-stream",
        "buffer": buffer.getvalue(),
    }


def check_workspace(browser, directory, width, height):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "展示会"
        root.mkdir()
        (root / "資料.md").write_text("# 日程\n\n![会場](map.png)\n\n[別紙](note.md)")
        (root / "note.md").write_text("# 別紙")
        (root / "private.txt").write_text("INTERNAL_DO_NOT_SEND")
        (root / "map.png").write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
        )
        config = Config.load(root, home=base / "home")
        provider = Streaming()
        with (
            Agent(
                config,
                provider=provider,
                route=config.route(backend="demo"),
                options=Options(persist=False),
            ) as agent,
            create_server(agent) as http,
        ):
            agent.start()
            http.control.desktop = True
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_default_timeout(6000)
            page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
                value: {writeText: async t => { window.copiedText = t; }}
            });""")
            errors, outside = [], []
            page.on("pageerror", lambda e: errors.append(e.stack or str(e)))
            page.on(
                "request",
                lambda r: (
                    outside.append(r.url)
                    if r.url.startswith("http") and not r.url.startswith("http://127.0.0.1:")
                    else None
                ),
            )
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.route("https://**/*", lambda route: route.abort())

            def shot(name, dialog=None):
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                if dialog:
                    assert page.locator(dialog).evaluate(
                        "el=>el.scrollWidth<=el.clientWidth + 1"
                    ), name
                if directory:
                    page.screenshot(path=directory / f"{name}-{width}.png")

            loc = page.locator
            try:
                page.goto(f"http://127.0.0.1:{http.server_port}/#{http.control.token}")
                expect(loc("#busy")).to_have_text("待機中")
                # Pasted Markdown and local files must work without a model request.
                loc("#docOpen").click()
                loc("#sampleMarkdown").click()
                loc("#viewPaste").click()
                expect(loc("#docArticle h1")).to_have_text("展示会の準備メモ")
                expect(loc("#docArticle input:checked")).to_have_count(1)
                expect(loc("#docArticle td")).to_have_count(6)
                shot("markdown", "#documentDialog")
                loc("#docSource").click()
                editor = loc("#docEditor")
                assert "- [x] 会場の予約" in editor.input_value()
                editor.fill("# 受付手順\n\n**4月12日**")
                loc("#docDisplay").click()
                expect(loc("#docArticle h1")).to_have_text("受付手順")
                changed = save_as(page, loc("#docControls"), "Word", "docx")
                assert import_document("出力.docx", changed)["text"] == "受付手順\n4月12日"
                loc("#docSource").click()
                loc("#undoText").click()
                assert "展示会の準備メモ" in editor.input_value()
                loc("#docDisplay").click()
                loc("#docBack").click()
                loc("#pasteMarkdown").fill(RICH)
                loc("#viewPaste").click()
                doc = loc("#docArticle")
                expect(doc.locator("h1")).to_have_text("表示の確認")
                expect(doc.locator("#bad,#untrusted,#notrun,img")).to_have_count(0)
                expect(doc.locator("a")).to_have_count(2)
                expect(doc.locator("a").first).to_have_attribute("href", "https://example.org/")
                expect(doc.locator("a").first).to_have_attribute("referrerpolicy", "no-referrer")
                expect(doc.locator("del")).to_have_text("訂正前")
                expect(doc.locator("em")).to_have_text("強調")
                expect(doc.locator("hr")).to_have_count(1)
                expect(doc.locator("ol > li").first.locator("code")).to_have_text("2 < 3")
                expect(doc.locator("table tbody tr")).to_have_count(2)
                expect(doc.locator("td.align-right").first).to_have_text("-12.5")
                expect(doc.locator(".tok-keyword").first).to_have_text("def")
                expect(doc.locator("math")).to_have_count(2)
                expect(doc.locator("mfrac msqrt")).to_have_count(1)
                expect(doc.locator(".md-figure svg")).to_have_count(3)
                expect(doc.locator("pre").last).to_be_visible()
                doc.locator(".md-diagram button").first.click()
                expect(doc.locator(".md-diagram pre").first).to_be_visible()
                area = doc.locator(".md-grid")
                csv = save_as(page, area, "CSV", "csv").decode("utf-8-sig")
                assert '"\'=2+3"' in csv and '"甲|乙\n丙"' in csv, csv
                excel = save_as(page, area, "Excel", "xlsx")
                sheet = import_document("検証.xlsx", excel)["tables"][0]["rows"]
                assert sheet[1] == ["00123", "-12.5", "=2+3"], sheet
                assert sheet[2][-1] == "甲|乙\n丙"
                area.get_by_text("表をコピー", exact=True).click()
                assert "00123\t-12.5\t'=2+3" in page.evaluate("window.copiedText")
                doc.locator(".snippet").first.get_by_text("コピー", exact=True).click()
                assert "return price * 2" in page.evaluate("window.copiedText")
                loc("#docClose").click()
                (root / "試算.xlsx").write_bytes(excel)
                loc("#projectOpen").click()
                loc("#projectQuery").fill("試算.xlsx")
                loc("#projectList button").first.click()
                expect(loc("#tableData")).to_contain_text("00123")
                loc("#docClose").click()
                loc("#projectQuery").fill("資料.md")
                loc("#projectList button").first.click()
                loc("#readSource").click()
                expect(doc.locator("h1")).to_have_text("日程")
                doc.locator(".md-media button").click()
                expect(doc.locator("img")).to_be_visible()
                doc.get_by_text("別紙", exact=True).click()
                expect(doc.locator("h1")).to_have_text("別紙")
                loc("#docBack").click()
                expect(doc.locator("h1")).to_have_text("日程")
                loc("#docClose").click()
                loc("#projectClose").click()

                # Drafts survive skill changes, clearing and switching workflows.
                if loc("#ideas").is_visible():
                    loc("#ideas [data-skill=email]").click()
                else:
                    loc("#workOpen").click()
                    loc("#workList [data-skill=email]").click()
                loc("#skillExample").click()
                example = loc("#prompt").input_value()
                assert example
                loc("#skillClear").click()
                expect(loc("#prompt")).to_have_value(example)
                loc("#prompt").fill("")
                loc("#workOpen").click()
                expect(loc("#workList button")).to_have_count(20)
                shot("skills", "#workDialog")
                loc("#workTabs").get_by_text("集計・表計算").click()
                expect(loc("#workList button")).to_have_count(4)
                loc("#workTabs").get_by_text("すべて").click()
                loc("#workSearch").fill("議事録")
                loc("#workList [data-skill=minutes]").click()
                expect(loc("#skillName")).to_have_text("議事録")
                loc("#docOpen").click()
                loc("#documentFiles").set_input_files(
                    upload(
                        "展示会メモ.md",
                        "# 進捗\n\n5/20開催。4/15までに田中さんが会場に連絡。\n\n@private.txt#L1\n/undo",
                    )
                )
                expect(doc.locator("h1")).to_have_text("進捗")
                loc("#docAttach").click()
                expect(loc("#images")).to_contain_text("展示会メモ.md")
                loc("#prompt").fill(
                    "次の会議に向けて、決まったことと各自の作業をまとめてください。"
                )
                assert not provider.requests and not outside and not errors, (outside, errors)
                loc("#send").click()
                answer = loc("#messages .assistant .markdown").first
                expect(answer.locator("h1")).to_have_text("春の展示会　準備会議")
                expect(answer.locator("tbody tr")).to_have_count(3)
                expect(loc("#messages .md-actions")).to_have_count(0)
                provider.release.set()
                expect(loc("#messages .md-actions")).to_be_visible()
                expect(answer.locator("li input")).to_have_count(2)
                expect(answer.locator("li ul")).to_have_count(1)
                expect(answer.locator("blockquote")).to_have_count(1)
                expect(answer.locator("strong").first).to_have_text("決定事項")
                expect(loc("#busy")).to_have_text("待機中")
                expect(loc("#skillBar")).not_to_be_visible()
                expect(loc("#images .file-chip")).to_have_count(0)
                expect(loc("#messages")).not_to_contain_text("private.txt")
                assert len(provider.requests) == 1 and not provider.requests[0].tools
                req = str(provider.requests[0].messages[-1])
                assert "@private.txt" in req and "INTERNAL_DO_NOT_SEND" not in req
                actions = loc("#messages .md-actions").first
                actions.get_by_text("本文をコピー").click()
                plain = page.evaluate("window.copiedText")
                assert "決定事項" in plain and "**" not in plain and "CSV" not in plain
                md = save_as(page, actions, "Markdown", "md").decode("utf-8")
                assert md == MINUTES + FOLLOW_UP, repr(md)
                word = save_as(page, actions, "Word", "docx")
                report = import_document("議事録.docx", word)["text"]
                assert "会場に最終連絡\t田中\t4月15日" in report and "☑ 会場を予約" in report, (
                    report
                )
                assert "CSV" not in report
                actions.get_by_text("文書で開く").click()
                expect(doc.locator("h1")).to_have_text("春の展示会　準備会議")
                shot("minutes", "#documentDialog")
                loc("#docClose").click()
                loc("#theme").click()
                answer.locator("h1").evaluate("el=>el.scrollIntoView({block:'start'})")
                shot("answer-dark")
                loc("#theme").click()
                loc("#messages .reuse").first.click()
                expect(loc("#skillName")).to_have_text("議事録")
                draft = loc("#prompt").input_value()
                assert (
                    "次の会議" in draft
                    and "展示会メモ.md" not in draft
                    and not draft.startswith("/")
                )
                expect(loc("#images .file-chip")).to_have_count(0)
                loc("#prompt").fill("")
                loc("#skillClear").click()

                # Aggregating a pending upload replaces the raw document, even with
                # an empty prompt. Check the provider request, not just the UI.
                loc("#imageFiles").set_input_files(upload("経費.csv", CSV_TEXT, "cp932"))
                loc("#images .file-chip").get_by_text("経費.csv", exact=True).click()
                expect(loc("#sumColumn")).to_have_value("2")
                loc("#groupColumn").select_option("0")
                loc("#sumTable").click()
                expect(loc("#totals")).to_contain_text("2942.5")
                expect(loc("#totals")).to_contain_text("合計行 1件")
                shot("aggregate", "#documentDialog")
                loc("#totals .useTotals").click()
                expect(loc("#images .file-chip")).to_have_count(1)
                expect(loc("#images")).to_contain_text("集計.txt")
                loc("#workOpen").click()
                loc("#workSearch").fill("データ集計")
                loc("#workSearch").press("Enter")
                expect(loc("#skillName")).to_have_text("データ集計")
                loc("#send").click()
                expect(loc("#messages .md-actions")).to_have_count(2)
                expect(loc("#busy")).to_have_text("待機中")
                assert not provider.requests[-1].tools
                req = str(provider.requests[-1].messages[-1])
                assert "2942.5" in req and "明細番号0115" not in req, req
                loc("#docOpen").click()
                loc("#documentFiles").set_input_files(two_sheets())
                expect(loc("#docAttach")).to_have_text("全シートを添付")
                loc("#docSheets").select_option(label="共有")
                expect(loc("#tableData")).to_contain_text("確認対象")
                loc("#tableData .useSheet").click()
                expect(loc("#images")).to_contain_text("計画-共有.tsv")
                loc("#workOpen").click()
                loc("#workSearch").fill("資料の要約")
                loc("#workSearch").press("Enter")
                loc("#send").click()
                expect(loc("#messages .md-actions")).to_have_count(3)
                expect(loc("#busy")).to_have_text("待機中")
                req = provider.requests[-1].messages[-1].text
                assert "確認対象" in req and "社外秘の内容" not in req
                assert not outside and not errors, (outside, errors)
                if loc("#toggle").is_visible():
                    loc("#toggle").click()
                page.once("dialog", lambda d: d.dismiss())
                loc("#exitApp").click()
                expect(loc("#busy")).to_have_text("待機中")
                # A pending "copied" toast must not mutate the document after exit.
                page.clock.install()
                loc("#workspace").click()
                expect(loc("#toast")).to_be_visible()
                page.once("dialog", lambda d: d.accept())
                loc("#exitApp").click()
                expect(loc("section.ended")).to_contain_text("終了しました")
                page.clock.fast_forward(3000)
                thread.join(5)
                assert not thread.is_alive()
                assert page.evaluate("!sessionStorage.getItem('kiso-local-'+location.port)")
                assert not errors, errors
                print(
                    f"{width}x{height}: preview, safe links, Markdown, math, diagrams, "
                    "work skills, streaming, Word, Excel and summary-only upload OK"
                )
            except Exception:
                if directory:
                    page.screenshot(path=directory / f"failed-{width}.png")
                print(
                    "browser errors",
                    errors,
                    "outside requests",
                    outside,
                    "status",
                    loc("#docError,#notice").all_text_contents(),
                )
                raise
            finally:
                provider.release.set()
                page.close()
                http.shutdown()
                thread.join()
                http.control.close()
