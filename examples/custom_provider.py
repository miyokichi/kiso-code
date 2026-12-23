"""Switch between an in-process model adapter and another backend. No network."""

from kiso import Agent, Call, Config, Options, Policy, Reply, Route, register, tool


@tool(
    "Double",
    "整数を2倍にする",
    {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
        "required": ["n"],
        "additionalProperties": False,
    },
)
def double(args):
    return str(2 * args["n"])


class LocalAdapter:
    def complete(self, request, delta):
        last = request.messages[-1]
        if last.role == "user":
            return Reply(calls=[Call("Double", {"n": 21})], stop="tool_use")
        if last.error:
            return Reply(text="ツールを実行できませんでした")
        delta(last.text)
        return Reply(text=last.text)


def main():
    cfg = Config.load(".", bare=True)
    route = Route("custom", "example", prices=[0, 0])
    with Agent(
        cfg,
        route=route,
        provider=LocalAdapter(),
        policy=Policy(cfg, tools="Double", allow=["Double"]),
        options=Options(persist=False),
    ) as session:
        register(session, double)
        result = session.query("21を2倍にして")
        assert result.result == "42", result
        print(result.model, result.result)
        session.switch_model(backend="demo")
        print(session.query("テスト").result)
        session.switch_provider(route, LocalAdapter())
        print(session.query("もう一度").result)


if __name__ == "__main__":
    main()
