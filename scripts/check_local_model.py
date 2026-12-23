"""Optional end-to-end checks against a loopback OpenAI-compatible or Ollama model."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def check(executable, base, model, codec, backend="openai", enforce=False):
    url = urlsplit(base)
    if url.hostname not in {"127.0.0.1", "::1"} or url.scheme not in ("http", "https"):
        raise SystemExit("This test is restricted to loopback servers")
    with tempfile.TemporaryDirectory(prefix="kiso-model-") as temp:
        folder = Path(temp)
        repo = folder / "project"
        repo.mkdir()
        (repo / "color.txt").write_text("the correct project color is ultramarine\n")
        common = [
            sys.executable,
            "-I",
            "-S",
            str(executable),
            "-p",
            "--bare",
            "--local-models-only",
            "--home",
            str(folder / "state"),
            "--cwd",
            str(repo),
            "--output-format",
            "stream-json",
        ]
        route = [
            "--backend",
            backend,
            "--base-url",
            base,
            "--model",
            model,
            "--api-key-env",
            "",
            "--temperature",
            "0",
            "--max-turns",
            "4",
            "--max-tokens",
            "220",
            "--context-window",
            "12288",
            "--tool-format",
            codec,
        ]

        def run(*flags):
            proc = subprocess.run(
                [*common, *flags],
                check=False,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                text=True,
                timeout=180,
            )
            events = [json.loads(x) for x in proc.stdout.splitlines()]
            if proc.returncode or not events or events[-1].get("is_error"):
                raise RuntimeError((proc.stderr or proc.stdout)[-2000:])
            return events

        def used(events, name):
            assert any(
                b.get("type") == "tool_use" and b.get("name") == name
                for e in events
                if e["type"] == "assistant"
                for b in e["message"]["content"]
            ), events
            assert any(
                b.get("type") == "tool_result" and not b.get("is_error")
                for e in events
                if e["type"] == "user"
                for b in e["message"]["content"]
            ), events

        listing = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                str(executable),
                "models",
                "list",
                "--bare",
                "--local-models-only",
                "--home",
                str(folder / "state"),
                "--cwd",
                str(repo),
                "--output-format",
                "json",
                *route,
            ],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            check=True,
            timeout=40,
        )
        inventory = json.loads(listing.stdout)
        assert model in [m["id"] for m in inventory["models"]], inventory
        print("Live model listing OK", model, flush=True)
        read = run(
            *route,
            "--no-session-persistence",
            "--tools",
            "Read",
            *(["--require-tools", "Read"] if enforce else []),
            "--system-prompt",
            "Use the Read tool first. Then reply with the color only. /no_think",
            "What color is listed in color.txt? Call Read with file_path color.txt first. /no_think",
        )
        used(read, "Read")
        assert "ultramarine" in read[-1]["result"].lower(), read[-1]
        print("Model Read result OK", read[-1]["result"][:100], flush=True)
        write = run(
            *route,
            "--no-session-persistence",
            "--tools",
            "Write",
            *(["--require-tools", "Write"] if enforce else []),
            "--allowed-tools",
            "Write(/answer.txt)",
            "--permission-mode",
            "dontAsk",
            "--system-prompt",
            "Call Write to create the requested file, then finish with a short confirmation. /no_think",
            "Use Write with file_path answer.txt and content violet. After the file is created say OK. /no_think",
        )
        used(write, "Write")
        assert (repo / "answer.txt").read_text() == "violet", write[-1]
        print("Scoped model Write OK (6 bytes)", flush=True)
        script = folder / "fixture.jsonl"
        script.write_text(
            '{"calls":[{"name":"Read","arguments":{"file_path":"color.txt"}}]}\n"Noted."\n'
        )
        old = run(
            "--script", str(script), "--name", "switch", "--tools", "Read", "Please read color.txt"
        )
        used(old, "Read")
        # The model must obtain the word from Kiso's persisted tool result.
        (repo / "color.txt").unlink()
        final = run(
            *route,
            "--resume",
            "switch",
            "--tools",
            "",
            "--system-prompt",
            "Reply with only the color from the previous file result. /no_think",
            "What color is the project? Give just the word. /no_think",
        )
        assert old[-1]["session_id"] == final[-1]["session_id"]
        assert "ultramarine" in final[-1]["result"].lower(), final[-1]
        print("Cross-provider resume without file access OK", final[-1]["result"][:100], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pyz", type=Path)
    p.add_argument("--base", default="http://127.0.0.1:18643/v1")
    p.add_argument("--model", default="qwen3")
    p.add_argument("--backend", choices=["openai", "responses", "ollama"], default="openai")
    p.add_argument(
        "--enforce", action="store_true", help="Ask Kiso to enforce Read and Write on the two tasks"
    )
    p.add_argument(
        "--codec", default="qwen", choices=["native", "qwen", "hermes", "json", "schema"]
    )
    args = p.parse_args()
    check(
        args.pyz.resolve(strict=True), args.base, args.model, args.codec, args.backend, args.enforce
    )
