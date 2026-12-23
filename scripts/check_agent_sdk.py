"""Optional interoperability check using the official Python client and a local Kiso CLI."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import claude_agent_sdk as sdk


async def run(path, base):
    work = base / "project"
    work.mkdir()
    home = base / "private"
    (work / "example.txt").write_text("test")

    def options(**opts):
        return sdk.ClaudeAgentOptions(
            cwd=work,
            cli_path=str(path),
            env={"KISO_HOME": str(home)},
            stderr=lambda line: print("CLI>", line),
            **opts,
        )

    print("client", sdk.__version__)
    o = options(extra_args={"demo": None, "bare": None}, include_partial_messages=True)
    messages = [m async for m in sdk.query(prompt="list", options=o)]
    print([type(x).__name__ for x in messages])
    assert isinstance(messages[-1], sdk.ResultMessage), messages[-1]
    assert "example.txt" in messages[-1].result, messages[-1]
    assert messages[-1].num_turns == 2
    print("Single query and tool loop OK")
    async with sdk.ClaudeSDKClient(options=o) as client:
        await client.query("first")
        first = [m async for m in client.receive_response()]
        mode = await client.set_permission_mode("plan")
        assert mode == {"mode": "plan"}, mode
        await client.set_model("demo:updated")
        await client.query("second")
        second = [m async for m in client.receive_response()]
        assert first[-1].session_id == second[-1].session_id
        usage = await client.get_context_usage()
        assert usage["model"] == "demo:updated" and usage["totalTokens"] > 0
        await client.set_model(None)
        assert (await client.get_context_usage())["model"] != "demo:updated"
        print("Conversation, permission mode and model switch OK")
    script = base / "responses.jsonl"
    script.write_text(
        '{"calls":[{"name":"Write","arguments":{"file_path":"out.txt","content":"ok"}}]}\n"done"\n'
    )
    asked = []

    async def approve(name, args, ctx):
        asked.append(name)
        return sdk.PermissionResultAllow(updated_input=args)

    o = options(
        extra_args={"script": str(script), "bare": None, "replay-user-messages": None},
        can_use_tool=approve,
        enable_file_checkpointing=True,
    )
    async with sdk.ClaudeSDKClient(options=o) as client:
        await client.query("write")
        results = [m async for m in client.receive_response()]
        assert results[-1].result == "done", results[-1]
        assert (work / "out.txt").read_text() == "ok"
        user = next(m for m in results if isinstance(m, sdk.UserMessage))
        await client.rewind_files(user.uuid)
        assert not (work / "out.txt").exists()
    assert asked == ["Write"], asked
    print("Host approval and rewind by user message ID OK")
    seen = []

    async def deny_write(payload, tid, context):
        assert tid and payload["tool_name"] == "Write"
        seen.append(payload["tool_input"]["file_path"])
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "denied in SDK test",
            }
        }

    o = options(
        extra_args={"script": str(script), "bare": None},
        allowed_tools=["Write"],
        hooks={
            "PreToolUse": [
                sdk.HookMatcher(matcher="^Write$", hooks=[deny_write], on_failure="block")
            ]
        },
    )
    async with sdk.ClaudeSDKClient(options=o) as client:
        await client.query("hook")
        results = [m async for m in client.receive_response()]
        assert not (work / "out.txt").exists()
        assert results[-1].permission_denials, results[-1]
    assert seen == ["out.txt"], seen
    print("PreToolUse hook and denial OK")

    @sdk.tool("add", "Add two numbers", {"x": int, "y": int})
    async def add(data):
        seen.append(data)
        return {"content": [{"type": "text", "text": str(data["x"] + data["y"])}]}

    script.write_text('{"calls":[{"name":"mcp__math__add","arguments":{"x":4,"y":3}}]}\n"done"\n')
    srv = sdk.create_sdk_mcp_server(name="math", tools=[add])
    o = options(
        extra_args={"script": str(script), "bare": None},
        allowed_tools=["mcp__math__add"],
        mcp_servers={"math": srv},
    )
    async with sdk.ClaudeSDKClient(options=o) as client:
        status = await client.get_mcp_status()
        assert status["mcpServers"][0]["status"] == "connected", status
        await client.toggle_mcp_server("math", False)
        assert (await client.get_mcp_status())["mcpServers"][0]["status"] == "disabled"
        await client.reconnect_mcp_server("math")
        await client.query("invoke tool")
        results = [m async for m in client.receive_response()]
        assert seen[-1] == {"x": 4, "y": 3}, results
        assert any(
            isinstance(m, sdk.UserMessage)
            and any(isinstance(b, sdk.ToolResultBlock) and b.content == "7" for b in m.content)
            for m in results
        ), results
    print("SDK MCP server, reconnect and tool invocation OK")


async def live_switch(path, base):
    """Optional two-model run with the loopback servers documented in MODELS.md."""
    from check_model_switch import AFTER, BEFORE, TEST, profile

    work = base / "project"
    work.mkdir()
    home = base / "private"
    file = work / "calc.py"
    file.write_bytes(BEFORE.encode())
    suite = work / "test_calc.py"
    suite.write_bytes(TEST.encode())
    settings = base / "profiles.json"
    profiles = {
        "reader": profile("openai", "http://127.0.0.1:18644/v1", "qwen3", "qwen"),
        "editor": profile("anthropic", "http://127.0.0.1:18645", "coder", "qwen"),
    }
    settings.write_text(json.dumps({"profiles": profiles}), encoding="utf-8")
    approvals = []

    async def approve(name, args, ctx):
        approvals.append((name, args))
        if (
            name == "Edit"
            and len(approvals) == 1
            and args.get("file_path") == "calc.py"
            and args.get("old_string") == "return left - right"
            and args.get("new_string") == "return left + right"
            and not args.get("replace_all")
        ):
            return sdk.PermissionResultAllow(updated_input=args)
        return sdk.PermissionResultDeny(message="Only one exact edit is allowed in the fixture")

    options = sdk.ClaudeAgentOptions(
        cwd=work,
        cli_path=str(path),
        env={"KISO_HOME": str(home)},
        stderr=lambda line: print("CLI>", line),
        extra_args={"bare": None, "local-models-only": None, "backend": "reader", "retries": "0"},
        settings=str(settings),
        tools=["Read", "Edit"],
        can_use_tool=approve,
        max_turns=5,
        system_prompt="Use the requested tool exactly once, then give a short final answer. /no_think",
    )

    async with sdk.ClaudeSDKClient(options=options) as client:

        async def turn(prompt, model, tool):
            await client.query(prompt)
            log = [m async for m in client.receive_response()]
            assert isinstance(log[-1], sdk.ResultMessage) and not log[-1].is_error, log[-1]
            calls = [
                (msg.model, part.name)
                for msg in log
                if isinstance(msg, sdk.AssistantMessage)
                for part in msg.content
                if isinstance(part, sdk.ToolUseBlock)
            ]
            assert calls == [(model, tool)], calls
            print("Official client", calls, flush=True)
            return log[-1].session_id

        sid = await turn(
            "Call Read with file_path calc.py first. Tell me the current expression. Do not edit. /no_think",
            "reader:qwen3",
            "Read",
        )
        assert file.read_bytes() == BEFORE.encode() and not approvals
        await client.set_model("editor")
        second = await turn(
            "Call Edit now. Fix calc.py so add computes the sum. For old_string use the exact return statement from the file above, and for new_string use the corrected return statement. Use the tool, not a code block.",
            "editor:coder",
            "Edit",
        )
        assert second == sid and len(approvals) == 1, approvals
    if file.read_bytes() != AFTER.encode() or suite.read_bytes() != TEST.encode():
        raise RuntimeError("Unexpected output. Test not executed.")
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-B", "-S", "-m", "unittest", "-q"],
        cwd=work,
        check=True,
        timeout=10,
    )
    print("Official client, live switch, exact host approval, same session and passing tests OK")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cli", type=Path)
    p.add_argument("--live-switch", action="store_true", help=live_switch.__doc__)
    ns = p.parse_args()
    path = ns.cli.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        case = live_switch if ns.live_switch else run
        asyncio.run(asyncio.wait_for(case(path, Path(tmp)), timeout=200 if ns.live_switch else 30))
