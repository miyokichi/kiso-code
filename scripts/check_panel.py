"""Optional developer check. Requires Playwright and a local Chromium."""

import argparse
import base64
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.providers import Script
from kiso.server import create_server


def check_touch(browser, url):
    screen = browser.new_page(
        viewport={"width": 320, "height": 568}, is_mobile=True, has_touch=True
    )
    try:
        screen.goto(url)
        expect(screen.locator("#busy")).to_have_text("待機中")
        field = screen.locator("#prompt")
        field.fill("一行目")
        field.press("Enter")
        expect(field).to_have_value("一行目\n")
        expect(screen.locator("#messages")).to_be_empty()
        for width, height in ((320, 568), (390, 352), (768, 1024), (872, 385)):
            screen.set_viewport_size({"width": width, "height": height})
            expect(screen.locator("#send")).to_be_in_viewport(ratio=1)
            expect(field).to_be_in_viewport(ratio=1)
            assert screen.evaluate("document.documentElement.scrollWidth<=innerWidth")
        screen.locator("#toggle").tap()
        expect(screen.locator("#mode")).to_be_visible()
        screen.locator("#closeSide").tap()
        expect(field).to_have_value("一行目\n")
    finally:
        screen.close()


def check(browser, directory, width, height):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "board"
        root.mkdir()
        (root / "guide book.txt").write_text("Kiso")
        (root / "test_board.py").write_text(
            "import unittest\nclass Board(unittest.TestCase):\n"
            "    def test_board(self): self.assertEqual(2 + 2, 4)\n"
        )
        c = Config.load(
            root,
            home=base / "private",
            settings={
                "profiles": {
                    "offline": {"backend": "demo"},
                    "outside": {
                        "backend": "openai",
                        "baseUrl": "https://example.invalid/v1",
                        "model": "never-contacted",
                        "apiKeyEnv": "",
                    },
                    "local": {
                        "backend": "ollama",
                        "baseUrl": "http://127.0.0.1:11434",
                        "model": "qwen3:8b",
                    },
                }
            },
        )

        def wait_for_interrupt(_request):
            if not agent.cancel.wait(15):
                raise AssertionError("Expected cancellation from the diff tab")
            return "stopped"

        script = Script(
            [
                {
                    "calls": [
                        {"name": "Write", "input": {"file_path": "sample.txt", "content": "Kiso"}}
                    ]
                },
                '確認しました。\n```html\n<button id="unsafe">sample</button>\n```',
                {"calls": [{"name": "Write", "input": {"file_path": "blocked", "content": "No"}}]},
                "取り消しました。",
                {
                    "calls": [
                        {
                            "name": "AskUserQuestion",
                            "input": {
                                "questions": [
                                    {
                                        "header": "target",
                                        "question": "対象は？",
                                        "multiSelect": True,
                                        "options": [
                                            {"label": "A"},
                                            {"label": "B", "description": "バックエンド"},
                                        ],
                                    },
                                    {
                                        "header": "method",
                                        "question": "方法は？",
                                        "options": [{"label": "標準"}],
                                    },
                                ]
                            },
                        }
                    ]
                },
                "回答を受け取りました。",
                wait_for_interrupt,
                {
                    "calls": [
                        {"name": "Write", "input": {"file_path": "later.txt", "content": "later"}}
                    ]
                },
                "再検証の準備ができました。",
            ]
        )
        with (
            Agent(
                c, provider=script, route=c.route(backend="demo"), options=Options(persist=False)
            ) as agent,
            create_server(agent) as http,
        ):
            agent.start()
            th = threading.Thread(target=http.serve_forever, daemon=True)
            th.start()
            page = browser.new_page(viewport={"width": width, "height": height})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                url = f"http://127.0.0.1:{http.server_port}/#{http.control.token}"
                if width == 390:
                    check_touch(browser, url)
                page.goto(url)
                expect(page.locator("#busy")).to_have_text("待機中")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not page.evaluate("location.hash")
                if directory:
                    page.screenshot(path=directory / f"panel-{width}.png")
                prompt_box = page.locator("#prompt")
                page.locator("#theme").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                page.locator("#theme").click()
                prompt_box.fill("下書き")
                prompt_box.evaluate(
                    """el=>{
                      el.dispatchEvent(new CompositionEvent('compositionstart'));
                      el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}));
                      el.dispatchEvent(new CompositionEvent('compositionend'));
                    }"""
                )
                expect(prompt_box).to_have_value("下書き")
                assert not script.requests
                prompt_box.press("Control+k")
                expect(page.locator("#menuList button").first).to_contain_text("/review")
                if directory:
                    page.screenshot(path=directory / f"palette-{width}.png")
                page.locator("#searchCommands").fill("refactor")
                expect(page.locator("#menuList button").first).to_contain_text("/refactor")
                page.locator("#searchCommands").press("Enter")
                expect(prompt_box).to_have_value("/refactor 下書き")
                prompt_box.fill("@guide")
                expect(page.locator("#completions button")).to_have_count(1)
                prompt_box.press("Tab")
                expect(prompt_box).to_have_value('@"guide book.txt" ')
                prompt_box.fill("/ver")
                expect(page.locator("#completions button").first).to_contain_text("/verify")
                prompt_box.press("Escape")
                expect(page.locator("#completions")).to_be_hidden()
                prompt_box.fill("")
                png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                page.locator("#imageFiles").set_input_files(
                    {"name": "proof.png", "mimeType": "image/png", "buffer": base64.b64decode(png)}
                )
                expect(page.locator("#images button")).to_have_count(1)
                page.locator("#images button").click()
                expect(page.locator("#images button")).to_have_count(0)
                for kind in ("drop", "paste"):
                    page.evaluate(
                        """([data, kind])=>{
                      const dt = new DataTransfer();
                      dt.items.add(new File([Uint8Array.from(atob(data),ch=>ch.charCodeAt(0))], 'paste.png', {type:'image/png'}));
                      if(kind==='drop')document.dispatchEvent(new DragEvent('drop',{dataTransfer:dt}));
                      else document.querySelector('#prompt').dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt}));
                    }""",
                        [png, kind],
                    )
                expect(page.locator("#images button")).to_have_count(2)
                expect(page.locator("#destination")).to_contain_text("demo:demo")
                page.locator("#images button").first.click()
                page.wait_for_function(
                    "document.querySelector('#images img').naturalWidth===1", timeout=3000
                )
                page.locator("[data-prompt]").first.click()
                expect(page.locator("#prompt")).not_to_have_value("")
                page.locator("#send").click()
                expect(page.locator("#dialog")).to_be_visible()
                expect(page.locator("dialog pre")).to_contain_text("sample.txt")
                expect(page.locator("#images button")).to_have_count(0)
                assert script.requests[0].messages[-1].media[0].data == png
                assert not (root / "paste.png").exists()
                if directory:
                    page.screenshot(path=directory / f"approve-{width}.png")
                page.locator("#allow").click()
                expect(page.locator("#messages")).to_contain_text("確認しました。")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert (root / "sample.txt").read_text() == "Kiso"
                expect(page.locator("#unsafe")).to_have_count(0)
                expect(page.locator(".snippet pre")).to_have_text(
                    '<button id="unsafe">sample</button>'
                )
                page.locator("#diffTab").click()
                expect(page.locator("#patches summary")).to_contain_text("sample.txt")
                expect(page.locator("#patches .patch .plus").last).to_have_text("+Kiso")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                if directory:
                    page.screenshot(path=directory / f"changes-{width}.png")
                page.locator("#chatTab").click()
                page.locator(".reuse").first.click()
                expect(prompt_box).to_have_value(
                    "このプロジェクトの構成と実行方法を、根拠となるファイルと一緒に説明してください。"
                )
                expect(page.locator("#images button")).to_have_count(0)
                page.locator("#prompt").fill("test")
                page.locator("#prompt").press("Enter")
                expect(page.locator("#dialog")).to_be_visible()
                page.locator("#deny").click()
                expect(page.locator("#messages")).to_contain_text("取り消しました。")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert not (root / "blocked").exists()

                def send(prompt):
                    page.locator("#prompt").fill(prompt)
                    page.locator("#prompt").press("Enter")

                send("選択肢を出して")
                expect(page.locator("#dialog")).to_be_visible()
                for checkbox in page.locator('dialog input[type="checkbox"]').all():
                    checkbox.check()
                page.locator('dialog input[type="radio"]').check()
                page.locator("#allow").click()
                expect(page.locator("#messages")).to_contain_text("回答を受け取りました。")
                import json

                answer = json.loads(script.requests[-1].messages[-1].text)["answers"]
                assert answer == {"target": ["A", "B"], "method": "標準"}, answer
                expect(page.locator("#busy")).to_have_text("待機中")
                prompt_box.press("ArrowUp")
                expect(prompt_box).to_have_value("選択肢を出して")
                prompt_box.fill("新しいメッセージ")
                prompt_box.press("ArrowUp")
                expect(prompt_box).to_have_value("新しいメッセージ")
                send("実行を中断するテスト")
                expect(page.locator("#elapsed")).to_be_visible()
                page.locator("#diffTab").click()
                expect(page.locator("#stopWork")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.locator("#stopWork").click()
                expect(page.locator("#busy")).to_have_text("待機中")
                expect(page.locator("#elapsed")).to_be_hidden()
                page.locator("#chatTab").click()
                expect(page.locator("#messages")).to_contain_text("Interrupted")
                send("/undo")
                expect(page.locator("dialog pre")).to_contain_text("sample.txt")
                page.locator("#allow").click()
                expect(page.locator("#messages")).to_contain_text("restored")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert not (root / "sample.txt").exists()
                expect(page.locator("#fileCount")).to_be_hidden()
                send("/pin Python 3.11 対応を維持")
                expect(page.locator("#notes")).to_contain_text("Python 3.11")
                expect(page.locator("#busy")).to_have_text("待機中")
                page.locator("#testTab").click()
                expect(page.locator("#checkCard")).to_contain_text("unittest discover")
                page.locator("#verifyOnly").click()
                expect(page.locator("dialog pre")).to_contain_text("unittest discover")
                page.locator("#allow").click()
                expect(page.locator("#checkStatus")).to_have_text("✓", timeout=15000)
                expect(page.locator("#busy")).to_have_text("待機中")
                page.locator("#testTab").click()
                expect(page.locator("#checkCard")).to_contain_text("成功")
                expect(page.locator("#checkCard")).to_contain_text("exit 0")
                if directory:
                    page.screenshot(path=directory / f"check-{width}.png")
                page.locator("#chatTab").click()
                send("検証後に新しいファイルを作成して")
                expect(page.locator("dialog pre")).to_contain_text("later.txt")
                page.locator("#allow").click()
                expect(page.locator("#checkStatus")).to_have_text("!")
                expect(page.locator("#busy")).to_have_text("待機中")
                page.locator("#testTab").click()
                expect(page.locator("#checkCard h3")).to_have_text("再検証を推奨")
                expect(page.locator("#checkCard")).to_contain_text("exit 0")
                page.locator("#chatTab").click()
                if width < 740:
                    page.locator("#toggle").click()
                page.locator("#mode").select_option("plan")
                expect(page.locator("#mode")).to_have_value("plan")
                page.locator("#profile").select_option("offline")
                expect(page.locator("#messages")).to_contain_text("offline:demo")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert agent.policy.mode == "plan"
                page.locator("#profile").select_option("local")
                expect(page.locator("#browse")).to_be_visible()
                listing = {
                    "active": "local:qwen3:8b",
                    "truncated": False,
                    "models": [
                        {"id": "qwen3:8b"},
                        {
                            "id": "qwen2.5-coder:1.5b",
                            "display_name": "Qwen2.5 Coder",
                            "bytes": 1110000000,
                        },
                        {"id": "openai:tiny", "display_name": "<b>literal model ID</b>"},
                    ],
                }
                with patch("kiso.server.list_models", return_value=listing):
                    page.locator("#browse").click()
                    expect(page.locator("#catalogList button")).to_have_count(3)
                    expect(page.locator("#catalogList b")).to_have_count(0)
                    expect(page.locator("#catalogList button").first).to_be_disabled()
                    page.locator("#filterModels").fill("qwen")
                    expect(page.locator("#catalogList button")).to_have_count(2)
                    assert page.evaluate(
                        "document.querySelector('#catalog').scrollWidth<=document.querySelector('#catalog').clientWidth"
                    )
                    if directory:
                        page.screenshot(path=directory / f"catalog-{width}.png")
                    page.locator("#filterModels").fill("literal")
                    page.locator("#catalogList button").click()
                    expect(page.locator("#messages")).to_contain_text("local:openai:tiny")
                    expect(page.locator("#catalog")).not_to_be_visible()
                    assert agent.engine.route.backend == "ollama"
                    assert agent.engine.route.model == "openai:tiny"
                expect(page.locator("#busy")).to_have_text("待機中")
                expect(page.locator("#shade")).to_be_hidden()
                assert not page.locator("#main").evaluate("el => el.inert")
                if width < 740 and not page.locator("#sidebar").is_visible():
                    page.locator("#toggle").click()
                page.locator("#profile").select_option("outside")
                expect(page.locator("#title")).to_have_text("会話履歴の送信")
                expect(page.locator("#question")).to_contain_text("example.invalid")
                expect(page.locator("#allow")).to_have_text("この会話で許可")
                page.locator("#deny").click()
                expect(page.locator("#messages")).to_contain_text("history-policy")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert agent.engine.route.backend == "ollama"
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors, errors
                print(
                    f"{width}x{height}: IME, palette, files, code, approval, diff, undo, "
                    "questions, pins, verification, mode and models OK"
                )
            finally:
                page.close()
                http.shutdown()
                th.join()
                http.control.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path)
    parser.add_argument(
        "--bundled", action="store_true", help="Use the Playwright-managed Chromium"
    )
    args = parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=None if args.bundled else shutil.which("chromium"), headless=True
        )
        for w, h in ((1320, 820), (390, 844)):
            check(browser, args.screens, w, h)
        browser.close()
