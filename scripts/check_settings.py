"""Headless loopback tests for the settings UI. No real credentials or hosted models."""

import io
import sys
import tempfile
import threading
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.server import create_server
from kiso.util import dumps, load_json, save_json
from tests.test_mcp_auth import Endpoint, Protocol

KEY = "fixture-private-no-echo"
PEER = Path(__file__).resolve().parents[1] / "tests" / "rpc_fixture.py"


class Models(Endpoint):
    def do_GET(self):
        if self.path.startswith("/authorize?"):
            self.send_response(302)
            self.send_header("Location", self.server.sim.callback(self.server.sim.root + self.path))
            self.end_headers()
            return
        if self.path != "/v1/models":
            return super().do_GET()
        self.server.calls.append((self.path, self.headers.get("Authorization")))
        body = dumps({"data": [{"id": "team-small"}, {"id": "demo:remote"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def layout(page, directory, name, width):
    expect(page.locator("#prefError")).to_be_empty()
    expect(page.locator("#settingsDialog")).to_have_attribute("aria-busy", "false")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    clipped = page.locator(
        "#settingsDialog"
    ).evaluate("""el=>[el,...el.querySelectorAll(
      '#prefPane,#prefHead,#prefToolbar,#prefTabs,#prefScroll,#prefFoot,.pref-row,.pref-card,.pref-fields'
    )].filter(node=>node.scrollWidth>node.clientWidth+2).map(node=>[node.id||node.className,node.scrollWidth,node.clientWidth])""")
    assert not clipped, (name, width, clipped)
    if directory:
        page.screenshot(path=directory / f"{name}-{width}.png")


def button(page, label):
    return page.locator("#settingsDialog").get_by_role("button", name=label, exact=True)


def tab(page, name):
    page.locator(f'#prefTabs [data-section="{name}"]').click()
    expect(page.locator("#settingsDialog")).to_have_attribute("aria-busy", "false")
    expect(page.locator("#prefError")).to_be_empty()


def item(page, key):
    return page.locator(f'#prefBody [data-key="{key}"]')


def approve(page):
    page.locator("#prefYes").click()
    expect(page.locator("#prefConfirm")).not_to_be_visible()
    expect(page.locator("#settingsDialog")).to_have_attribute("aria-busy", "false")
    expect(page.locator("#prefError")).to_be_empty()


def connection(page, directory, width, server, agent, root):
    loc = page.locator
    loc("#settingsOpen").click()
    expect(item(page, "demo")).to_be_visible()
    layout(page, directory, "connections", width)
    loc("#prefAddButton").click()
    expect(loc("#connType")).to_have_value("openai")
    layout(page, directory, "connection-new", width)
    loc("#connBase").fill("")
    loc("#connProbe").click()
    expect(loc("#prefError")).to_contain_text("ベース URL")
    expect(loc("#prefConfirm")).not_to_be_visible()
    loc('#prefBody [data-kind="anthropic"]').click()
    loc("#connBase").fill("https://api.anthropic.com/v1/messages")
    expect(loc("#connAuth")).to_have_value("auto")
    loc('#prefBody [data-kind="compatible"]').click()
    expect(loc("#connName")).to_have_value("my-api")
    loc("#connName").fill("team")
    address = f"http://127.0.0.1:{server.server_port}/v1"
    loc("#connBase").fill(address + "/chat/completions")
    loc("#connKey").fill(KEY)
    expect(loc("#connAuth")).to_have_value("key")
    assert not server.calls
    loc("#connProbe").click()
    approve(page)
    button(page, "demo:remote").click()
    expect(loc("#connModel")).to_have_value("demo:remote")
    assert server.calls == [("/v1/models", "Bearer " + KEY)]
    expect(loc("#connBase")).to_have_value(address)
    assert KEY not in (root / ".env").read_text()
    loc("#connDefault").check()
    loc("#connSave").click()
    approve(page)
    row = item(page, "team")
    expect(row).to_contain_text("既定")
    assert KEY in (root / ".env").read_text()
    assert KEY not in (agent.config.home / "settings.json").read_text()
    assert KEY not in loc("#prefBody").inner_text()
    assert agent.engine.route.backend == "demo"
    row.get_by_text("編集", exact=True).click()
    expect(loc("#connKey")).to_have_value("")
    button(page, "複製").click()
    approve(page)
    expect(loc("#connAuth")).to_have_value("source")
    expect(loc("#connKey")).to_have_value("")
    loc("#connModel").fill("another")
    loc("#connSave").click()
    clone = item(page, "team-copy")
    expect(clone).to_contain_text("another")
    clone.get_by_text("編集", exact=True).click()
    button(page, "削除").click()
    expect(loc("#prefOption")).to_be_hidden()
    approve(page)
    expect(clone).to_have_count(0)
    row.get_by_text("編集", exact=True).click()
    loc("#connModel").fill("team-small")
    loc("#connUse").click()
    expect(loc("#settingsDialog")).not_to_be_visible()
    expect(loc("#activeModel")).to_contain_text("team")
    assert agent.engine.route.model == "team-small"
    assert agent.engine.route.base == address
    loc("#activeModel").click()
    expect(item(page, "team")).to_contain_text("使用中")
    item(page, "demo").get_by_text("使う", exact=True).click()
    expect(loc("#activeModel")).to_contain_text("demo")
    loc("#settingsOpen").click()
    item(page, "demo").get_by_text("既定にする", exact=True).click()
    expect(item(page, "demo")).to_contain_text("既定")
    item(page, "team").get_by_text("編集", exact=True).click()
    button(page, "削除").click()
    loc("#prefOptionValue").check()
    approve(page)
    expect(item(page, "team")).to_have_count(0)
    assert KEY not in (root / ".env").read_text()
    assert len(server.calls) == 1


def documents(page, directory, width, agent):
    loc = page.locator
    tab(page, "skills")
    layout(page, directory, "settings-skills", width)
    loc("#prefSearch").fill("議事録")
    item(page, "minutes").get_by_role("switch").click()
    expect(item(page, "minutes").get_by_role("switch")).to_have_attribute("aria-checked", "false")
    assert "minutes" not in agent.extensions.available(manual=True)
    item(page, "minutes").get_by_role("switch").click()
    expect(item(page, "minutes").get_by_role("switch")).to_have_attribute("aria-checked", "true")
    item(page, "minutes").get_by_text("詳細", exact=True).click()
    button(page, "複製").click()
    loc("#skillId").fill("letter")
    loc("#skillDescription").fill("会議後のお礼")
    loc("#skillPrompt").fill("メモを基にお礼メールを書いてください。\n$ARGUMENTS")
    layout(page, directory, "skill-edit", width)
    loc("#skillSave").click()
    approve(page)
    loc("#prefSearch").fill("letter")
    row = item(page, "letter")
    expect(row).to_contain_text("会議後のお礼")
    row.get_by_text("詳細", exact=True).click()
    with page.expect_download() as download:
        button(page, "書き出す").click()
    assert "お礼メール" in download.value.path().read_text()
    loc("#skillEdit").click()
    expect(loc("#skillFormat")).to_have_value("simple")
    loc("#skillFormat").select_option("source")
    loc("#skillSource").fill("---\ndescription: 新しい内容\n---\n要約する")
    loc("#skillSave").click()
    approve(page)
    expect(row).to_contain_text("新しい内容")
    row.get_by_text("詳細", exact=True).click()
    button(page, "削除").click()
    approve(page)
    expect(row).to_have_count(0)
    loc("#prefAddButton").click()
    loc("#prefBody input[type=file]").set_input_files(
        {
            "name": "brief.md",
            "mimeType": "text/markdown",
            "buffer": b"---\nname: brief\n---\nDraft a report.",
        }
    )
    expect(loc("#skillId")).to_have_value("brief")
    loc("#settingsClose").click()
    loc("#prefNo").click()
    expect(loc("#skillId")).to_have_value("brief")
    loc("#prefBackButton").click()
    approve(page)
    tab(page, "tools")
    layout(page, directory, "tools", width)
    loc("#prefSearch").fill("Write")
    item(page, "Write").locator("select").select_option("ask")
    expect(item(page, "Write").locator("select")).to_have_value("ask")
    assert agent.policy.tool_modes["Write"] == "ask"
    item(page, "Write").locator("select").select_option("deny")
    expect(item(page, "Write").locator("select")).to_have_value("deny")
    assert "Write" not in agent.runner.available()
    item(page, "Write").locator("select").select_option("default")
    expect(item(page, "Write").locator("select")).to_have_value("default")


def sign_in(page, sim):
    loc = page.locator
    loc("#prefAddButton").click()
    loc("#mcpName").fill("docs")
    loc("#mcpUrl").fill(sim.resource)
    loc("#mcpSave").click()
    approve(page)
    row = item(page, "docs")
    expect(row).to_contain_text("要ログイン")
    row.get_by_text("詳細", exact=True).click()
    button(page, "ログイン").click()
    loc("#prefYes").click()
    try:
        expect(loc("#prefIssuer")).to_have_text(sim.root)
        with page.context.expect_page(timeout=6000) as opened:
            loc("#prefLoginLink").click()
        popup = opened.value
        expect(popup.locator("body")).to_contain_text("Return to Kiso")
        popup.close()
        expect(row).to_contain_text("接続中")
        assert sim.valid not in loc("#settingsDialog").inner_text()
        assert not sim.sensitive_headers
    finally:
        if loc("#prefCancelLogin").is_visible():
            loc("#prefCancelLogin").click()
    row.get_by_text("詳細", exact=True).click()
    button(page, "ログアウト").click()
    approve(page)
    expect(row).to_contain_text("未接続")
    assert sim.revoked
    row.get_by_text("編集", exact=True).click()
    button(page, "削除").click()
    approve(page)
    expect(row).to_have_count(0)


def integrations(page, directory, width, agent, sim):
    loc = page.locator
    tab(page, "mcp")
    loc("#prefAddButton").click()
    loc("#mcpName").fill("calendar")
    loc("#mcpType").select_option("stdio")
    loc("#mcpCommand").fill(sys.executable)
    loc("#mcpArgs").fill(f"{PEER}\nmcp")
    loc("#mcpSave").click()
    approve(page)
    row = item(page, "calendar")
    expect(row).to_contain_text("接続中")
    layout(page, directory, "mcp", width)
    row.get_by_text("詳細", exact=True).click()
    button(page, "このサーバーのツールを管理").click()
    expect(loc("#prefHeading")).to_have_text("ツール")
    expect(loc("#prefBody .pref-row")).to_have_count(2)
    loc("#toolsBulk").select_option("deny")
    button(page, "適用").click()
    approve(page)
    expect(item(page, "mcp__calendar__echo").locator("select")).to_have_value("deny")
    assert "mcp__calendar__echo" not in agent.runner.available()
    tab(page, "mcp")
    row.get_by_role("switch").click()
    approve(page)
    expect(row).to_contain_text("無効")
    row.get_by_text("編集", exact=True).click()
    button(page, "削除").click()
    approve(page)
    expect(row).to_have_count(0)
    sign_in(page, sim)
    tab(page, "plugins")
    loc("#prefAddButton").click()
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as z:
        z.writestr(
            "plugin.json",
            dumps({"name": "reports", "description": "レポートの下書き", "version": "1.0"}),
        )
        z.writestr("skills/draft/SKILL.md", "Make an outline.")
    loc("#prefBody input[type=file]").set_input_files(
        {"name": "reports.zip", "mimeType": "application/zip", "buffer": payload.getvalue()}
    )
    expect(loc("#pluginInstall")).to_be_visible()
    assert "reports" not in agent.extensions.plugins
    loc("#pluginEnable").check()
    loc("#pluginInstall").click()
    approve(page)
    row = item(page, "reports")
    expect(row).to_contain_text("有効")
    layout(page, directory, "plugins", width)
    assert "reports:draft" in agent.extensions.skills
    row.get_by_role("switch").click()
    approve(page)
    assert "reports:draft" not in agent.extensions.skills
    expect(row).to_contain_text("無効")
    row.get_by_text("詳細", exact=True).click()
    expect(loc("#prefBody")).to_contain_text("reports:draft")
    assert "reports:draft" not in agent.extensions.skills
    button(page, "登録を解除").click()
    approve(page)
    expect(loc("#prefBody .pref-card")).to_have_count(0)


def check_settings(browser, directory, width, height):
    with tempfile.TemporaryDirectory() as directory_root:
        root = Path(directory_root) / "workspace"
        home = Path(directory_root) / "personal"
        root.mkdir()
        (root / ".env").write_text("OPENAI_API_KEY=sample-placeholder\n")
        save_json(
            home / "settings.json",
            {
                "backend": "demo",
                "profiles": {
                    "office": {"backend": "openai", "model": "gpt-4.1"},
                    "local": {"backend": "ollama", "model": "qwen3:8b"},
                },
            },
        )
        config = Config.load(root, home=home)
        with (
            ThreadingHTTPServer(("127.0.0.1", 0), Models) as remote,
            Agent(
                config, route=config.route(backend="demo"), options=Options(persist=False)
            ) as agent,
            create_server(agent) as panel,
        ):
            agent.start()
            remote.calls = []
            remote.sim = Protocol(f"http://127.0.0.1:{remote.server_port}")
            threads = []
            for server in (remote, panel):
                thread = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
                thread.start()
                threads.append(thread)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            try:
                loc = page.locator
                page.goto(f"http://127.0.0.1:{panel.server_port}/#{panel.control.token}")
                expect(loc("#busy")).to_have_text("待機中")
                loc("#prompt").fill("作業中の下書き")
                connection(page, directory, width, remote, agent, root)
                documents(page, directory, width, agent)
                integrations(page, directory, width, agent, remote.sim)
                loc("#settingsClose").click()
                expect(loc("#prompt")).to_have_value("作業中の下書き")
                loc("#theme").click()
                loc("#workOpen").click()
                loc("#manageSkills").click()
                expect(loc("#prefHeading")).to_have_text("スキル")
                layout(page, directory, "settings-dark", width)
                if width == 390:
                    for w, h in ((320, 568), (390, 352), (720, 565), (800, 590), (1024, 740)):
                        page.set_viewport_size({"width": w, "height": h})
                        for kind in ("connections", "skills", "tools", "mcp", "plugins"):
                            tab(page, kind)
                            layout(page, None, kind, w)
                            loc("#prefAddButton").click()
                            layout(page, None, "new-" + kind, w)
                            loc("#prefBackButton").click()
                assert not errors, errors
                assert load_json(home / "settings.json")["backend"] == "demo"
                print(
                    f"{width}x{height}: profiles, key handling, skills, permissions, MCP, plugins and draft preservation OK"
                )
            except Exception:
                print("Browser errors", errors)
                print(
                    "Panel",
                    page.locator("#prefError").text_content(),
                    page.locator("#prefMessage").text_content(),
                )
                if directory:
                    page.screenshot(path=directory / f"failure-{width}.png")
                raise
            finally:
                page.close()
                panel.control.close()
                for server in (panel, remote):
                    server.shutdown()
                for thread in threads:
                    thread.join(2)
