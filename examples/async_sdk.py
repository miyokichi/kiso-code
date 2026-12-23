"""An offline Agent SDK-style example with an async in-process tool."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from kiso.agent_sdk import ClaudeAgentOptions, ResultMessage, create_sdk_mcp_server, query, tool
from kiso.providers import Script


@tool("double", "Double an integer", {"n": int})
async def double(args):
    return {"content": [{"type": "text", "text": str(2 * args["n"])}]}


async def main():
    with TemporaryDirectory() as tmp:
        provider = Script(
            [{"calls": [{"name": "mcp__math__double", "arguments": {"n": 21}}]}, "42"]
        )
        opts = ClaudeAgentOptions(
            cwd=tmp,
            home=Path(tmp) / ".state",
            provider=provider,
            backend="demo",
            persist=False,
            mcp_servers={"math": create_sdk_mcp_server("math", tools=[double])},
            tools=["mcp__math__double"],
            allowed_tools=["mcp__math__double"],
        )
        async for event in query(prompt="21を2倍にして", options=opts):
            if isinstance(event, ResultMessage):
                assert not event.is_error, event
                assert provider.requests[1].messages[-1].text == "42"
                print(event.result)


if __name__ == "__main__":
    asyncio.run(main())
