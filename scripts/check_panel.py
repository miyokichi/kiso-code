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


def check(browser, directory, width, height):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "board"
        root.mkdir()
        c = Config.load(
            root,
            home=base / "private",
            settings={
                "profiles": {
                    "offline": {"backend": "demo"},
                    "local": {
                        "backend": "ollama",
                        "baseUrl": "http://127.0.0.1:11434",
                        "model": "qwen3:8b",
                    },
                }
            },
        )
        script = Script(
            [
                {
                    "calls": [
                        {"name": "Write", "input": {"file_path": "sample.txt", "content": "Kiso"}}
                    ]
                },
                "確認しました。",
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
                page.goto(f"http://127.0.0.1:{http.server_port}/#{http.control.token}")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                if directory:
                    page.screenshot(path=directory / f"panel-{width}.png")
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
                send("/undo")
                expect(page.locator("dialog pre")).to_contain_text("sample.txt")
                page.locator("#allow").click()
                expect(page.locator("#messages")).to_contain_text("restored")
                expect(page.locator("#busy")).to_have_text("待機中")
                assert not (root / "sample.txt").exists()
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
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert not errors, errors
                print(
                    f"{width}x{height}: compose, approve, deny, questions, undo, mode, profile and model picker OK"
                )
            finally:
                page.close()
                http.shutdown()
                th.join()
                http.control.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path)
    args = parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        for w, h in ((1320, 820), (390, 844)):
            check(browser, args.screens, w, h)
        browser.close()
