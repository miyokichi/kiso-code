"""Offline tool execution, model switching and rollback. No API credentials needed."""

from pathlib import Path
from tempfile import TemporaryDirectory

from kiso import Agent, Config, Policy
from kiso.providers import Script


def main():
    with TemporaryDirectory() as folder:
        workspace = Path(folder) / "project"
        workspace.mkdir()
        cfg = Config.load(workspace, home=Path(folder) / "private", bare=True)
        script = Script.from_path(Path(__file__).with_name("edit.jsonl"))
        with Agent(
            cfg,
            route=cfg.route(backend="script"),
            provider=script,
            policy=Policy(cfg, mode="dontAsk", allow=["Edit(/hello.py)"]),
        ) as session:
            result = session.query("挨拶を日本語にする")
            assert not result.is_error and not result.permission_denials, result
            assert (workspace / "hello.py").read_text(encoding="utf-8") == "print('こんにちは')\n"
            print(session.sid, result.result)
            session.switch_model(backend="demo")
            print(session.query("一覧").result)
            print("Rewound", session.rewind())
            assert not (workspace / "hello.py").exists()


if __name__ == "__main__":
    main()
