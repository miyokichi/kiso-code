"""Check a live switch from Chat Completions to a local Messages or Ollama model.

Only loopback targets are allowed. The model has Read and Edit. A separate
Python interpreter runs the test only after verifying every byte of the patch.
Use --single-task for a separate Japanese request with constrained tool output,
--test-tool to also let the model invoke one guarded test command, or
--verify-fix to exercise the harness-managed test and automatic coding route.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

BEFORE = "def add(left, right):\n    return left - right\n"
AFTER = BEFORE.replace(" - ", " + ")
TEST = """import unittest
from calc import add

class Addition(unittest.TestCase):
    def test_addition(self):
        self.assertEqual(add(8, 5), 13)
        self.assertEqual(add(7, -3), 4)
"""
CHECK_COMMAND = "python3 -I -S verify.py"
CHECK = """import os, subprocess, sys, tempfile
from pathlib import Path
source = Path("calc.py").read_bytes()
test = Path("test_calc.py").read_bytes()
if source not in ({before!r}, {after!r}) or test != {suite!r}:
    raise SystemExit("Unrecognized file contents. No code executed.")
with tempfile.TemporaryDirectory() as folder:
    Path(folder, "calc.py").write_bytes(source)
    Path(folder, "test_calc.py").write_bytes(test)
    run = subprocess.run(
        [sys.executable, "-B", "-S", "-m", "unittest", "-q"],
        cwd=folder, timeout=10, check=False,
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    # Tracebacks should refer to the project, not to the disposable test copy.
    print(run.stdout.replace(str(Path(folder).resolve()) + os.sep, ""), end="")
    if run.returncode:
        raise SystemExit(run.returncode)
    print("Verified both test cases.")
"""


def verified_command(repo):
    check = CHECK.format(before=BEFORE.encode(), after=AFTER.encode(), suite=TEST.encode())
    (repo / "verify.py").write_text(check, encoding="utf-8")
    return CHECK_COMMAND


def profile(backend, url, name, codec):
    loc = urlsplit(url)
    if loc.scheme != "http" or loc.hostname not in ("127.0.0.1", "::1"):
        raise ValueError("Use an HTTP loopback URL")
    return {
        "backend": backend,
        "baseUrl": url,
        "model": name,
        "apiKeyEnv": "",
        "toolFormat": codec,
        "maxTokens": 300,
        "contextWindow": 12288,
        "temperature": 0,
        "prices": [0, 0],
        **({"options": {"num_ctx": 12288}} if backend == "ollama" else {}),
    }


def check(opts):
    profiles = {
        "reader": profile("openai", opts.reader_url, opts.reader, opts.reader_codec),
        "editor": profile(opts.editor_backend, opts.editor_url, opts.editor, opts.editor_codec),
    }
    with tempfile.TemporaryDirectory(prefix="kiso-switch-") as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        file = repo / "calc.py"
        file.write_bytes(BEFORE.encode())
        (repo / "test_calc.py").write_bytes(TEST.encode())

        def tests():
            if (
                file.read_bytes() not in (BEFORE.encode(), AFTER.encode())
                or (repo / "test_calc.py").read_bytes() != TEST.encode()
            ):
                raise RuntimeError("Do not execute an unexpected patch")
            return subprocess.run(
                [sys.executable, "-B", "-S", "-m", "unittest", "-q"],
                cwd=repo,
                capture_output=True,
                timeout=10,
                text=True,
                check=False,
            )

        baseline = tests()
        if baseline.returncode == 0 or "3 != 13" not in baseline.stderr:
            raise RuntimeError("Expected the deliberately failing fixture")
        print("Expected failure before editing confirmed", flush=True)
        state = Path(tmp) / "state"
        executable = [sys.executable, "-I", "-S", str(opts.pyz.resolve(strict=True))]
        if opts.single_task or opts.test_tool or opts.verify_fix:
            # The Messages endpoint has no JSON grammar parameter. The llama.cpp
            # server used here also exposes Chat Completions under /v1.
            backend = "openai" if opts.editor_backend == "anthropic" else opts.editor_backend
            url = opts.editor_url.rstrip("/")
            if backend in {"openai", "responses"} and not url.endswith("/v1"):
                url += "/v1"
            tools = "Read,Edit"
            allow = "Edit(/calc.py)"
            prompt = (
                "calc.py の add(8, 5) が 13 でなく 3 になります。ファイルを読んでバグを修正してください。"
                "1行だけ変更し、結果を短く報告してください。"
            )
            if opts.test_tool or opts.verify_fix:
                command = verified_command(repo)
                tools += ",Bash"
                allow += f",Bash({command})"
                prompt = (
                    "calc.py の add(8, 5) が 13 でなく 3 になります。Read で calc.py を読み、"
                    f"Edit で1行だけ修正し、最後に Bash で {command} を実行してテストを確認してください。"
                )
            if opts.verify_fix:
                profiles["editor"] = profile(backend, url, opts.editor, "schema")
                profiles["editor"]["timeout"] = 360
                prompt = "/verify --fix calc.py の add を Read で確認して Edit で引き算を足し算に修正。テストはハーネスが再実行します。"
                route = [
                    "--settings",
                    json.dumps({"profiles": profiles}),
                    "--backend",
                    "reader",
                    "--auto-route",
                    "--implementation-model",
                    "editor",
                    "--verify-command",
                    command,
                    "--fix-attempts",
                    "2",
                ]
            else:
                route = [
                    "--backend",
                    backend,
                    "--base-url",
                    url,
                    "--api-key-env",
                    "",
                    "--model",
                    opts.editor,
                ]
            cmd = [
                *executable,
                "--cwd",
                str(repo),
                "--home",
                str(state),
                "--bare",
                "--local-models-only",
                "--no-env-file",
                *route,
                "--temperature",
                "0",
                "--context-window",
                "12288",
                "--max-tokens",
                "340",
                "--max-turns",
                "6",
                "--tools",
                tools,
                "--require-tools",
                "Read,Edit" if opts.verify_fix else tools,
                "--allowed-tools",
                allow,
                "--tool-format",
                "schema",
                "--output-format",
                "stream-json" if opts.test_tool or opts.verify_fix else "json",
                "--permission-mode",
                "dontAsk",
                "-p",
                prompt,
            ]
            proc = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                text=True,
                timeout=1500 if opts.verify_fix else 200,
                cwd=repo,
                stdin=subprocess.DEVNULL,
            )
            if opts.test_tool or opts.verify_fix:
                events = [json.loads(row) for row in proc.stdout.splitlines()]
                calls = [
                    item
                    for event in events
                    if event["type"] == "assistant"
                    for item in event["message"]["content"]
                    if item["type"] == "tool_use"
                ]
                print("Agent tools", [call["name"] for call in calls], flush=True)
            if proc.returncode:
                if opts.verify_fix:
                    print("Tool inputs", [item["input"] for item in calls])
                raise RuntimeError((proc.stdout[-900:], proc.stderr[-500:]))
            if opts.test_tool and (
                [call["name"] for call in calls] != tools.split(",")
                or calls[-1]["input"]["command"] != command
                or calls[-1]["input"].get("run_in_background")
                or not any(
                    item["type"] == "tool_result"
                    and item["tool_use_id"] == calls[-1]["id"]
                    and not item.get("is_error")
                    and "Verified both test cases." in str(item["content"])
                    for event in events
                    if event["type"] == "user"
                    for item in event["message"]["content"]
                )
            ):
                raise RuntimeError("Expected the agent to read, edit and run the guarded test")
            result = events[-1] if opts.verify_fix or opts.test_tool else json.loads(proc.stdout)
            if opts.verify_fix:
                checks = result["verification"]["attempts"]
                exits = [r["exit_code"] for r in checks]
                print("Automatic coding route", result["model"], "check exits", exits)
                if (
                    not result["model"].startswith("editor:")
                    or exits[0] != 1
                    or exits[-1] != 0
                    or result["verification"]["status"] != "passed"
                    or len(exits) > 3
                ):
                    raise RuntimeError("Expected measured failure, coding route and passing retry")
            if (
                result["is_error"]
                or result["permission_denials"]
                or set(result["tool_successes"])
                != set(("Read,Edit" if opts.verify_fix else tools).split(","))
            ):
                raise RuntimeError("Expected a successful read and edit")
            if file.read_bytes() != AFTER.encode() or tests().returncode:
                raise RuntimeError("The Japanese coding request did not produce the intended patch")
            print(
                "Japanese request, default instructions, constrained JSON, exact patch and passing tests",
                result["tool_successes"],
            )
            return
        for key, spec in profiles.items():
            proc = subprocess.run(
                [
                    *executable,
                    "models",
                    "add",
                    key,
                    "--bare",
                    "--home",
                    str(state),
                    "--backend",
                    spec["backend"],
                    "--base-url",
                    spec["baseUrl"],
                    "--api-key-env",
                    "",
                    "--model",
                    spec["model"],
                    "--context-window",
                    "12288",
                    "--max-tokens",
                    "300",
                    "--tool-format",
                    spec["toolFormat"],
                    "--prices",
                    "0,0",
                    "--temperature",
                    "0",
                ],
                check=False,
                stdin=subprocess.DEVNULL,
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode:
                raise RuntimeError("Could not create profile: " + proc.stderr)
        settings = state / "settings.json"
        if json.loads(settings.read_text(encoding="utf-8"))["profiles"] != profiles:
            raise RuntimeError("Unexpected stored model settings")
        cmd = [
            *executable,
            "--bare",
            "--local-models-only",
            "-p",
            "--settings",
            str(settings),
            "--backend",
            "editor" if opts.plan_mode else "reader",
            *(["--plan-model", "reader"] if opts.plan_mode else []),
            "--home",
            str(state),
            "--cwd",
            str(repo),
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--tools",
            "Read,Edit",
            "--allowed-tools",
            "Edit(/calc.py)",
            "--permission-mode",
            "plan" if opts.plan_mode else "dontAsk",
            "--max-turns",
            "5",
            "--retries",
            "0",
            "--system-prompt",
            "Use the requested tool exactly once, then give a short final answer. /no_think",
        ]
        frames = [
            {
                "type": "user",
                "content": "Call Read with file_path calc.py first. Tell me the current expression. Do not edit. /no_think",
            },
            {
                "type": "control_request",
                "request_id": "switch",
                "request": {"subtype": "set_permission_mode", "mode": "dontAsk"}
                if opts.plan_mode
                else {"subtype": "set_model", "model": "editor"},
            },
            {
                "type": "user",
                "content": "Call Edit now. Fix calc.py so add computes the sum. For old_string use the exact return statement from the file above, and for new_string use the corrected return statement. Use the tool, not a code block.",
            },
        ]
        proc = subprocess.run(
            cmd,
            input="".join(json.dumps(f) + "\n" for f in frames),
            capture_output=True,
            text=True,
            cwd=repo,
            timeout=180,
            check=False,
        )
        events = [json.loads(row) for row in proc.stdout.splitlines()]
        results = [e for e in events if e["type"] == "result"]
        calls = [
            (e["message"]["model"], b["name"], b["input"])
            for e in events
            if e["type"] == "assistant"
            for b in e["message"]["content"]
            if b["type"] == "tool_use"
        ]
        print("Calls", calls, flush=True)
        if (
            proc.returncode
            or len(results) != 2
            or any(r["is_error"] or r["permission_denials"] for r in results)
        ):
            raise RuntimeError((results, proc.stderr[-500:]))
        if results[0]["session_id"] != results[1]["session_id"]:
            raise RuntimeError("Conversation was lost")
        if opts.plan_mode:
            init = next(event for event in events if event.get("subtype") == "init")
            if init["tools"] != ["Read"] or init["permissionMode"] != "plan":
                raise RuntimeError("Planner had unexpected tools")
            changed = [
                (e["phase"], e["model"]) for e in events if e.get("subtype") == "model_switch"
            ]
            if changed != [("plan", "reader:" + opts.reader), ("execute", "editor:" + opts.editor)]:
                raise RuntimeError(("Expected a temporary switch", changed))
            print("Plan mode, read-only tools and execution model restore OK", flush=True)
        if [r["model"] for r in results] != ["reader:" + opts.reader, "editor:" + opts.editor]:
            raise RuntimeError("The profile did not change")
        if not any(
            e["type"] == "control_response" and e["response"]["subtype"] == "success"
            for e in events
        ):
            raise RuntimeError("Missing acknowledgement")
        if [(m, k) for m, k, _ in calls] != [
            ("reader:" + opts.reader, "Read"),
            ("editor:" + opts.editor, "Edit"),
        ]:
            raise RuntimeError(("Unexpected tool sequence", [r["result"][:500] for r in results]))
        outcomes = [
            b
            for e in events
            if e["type"] == "user"
            for b in e["message"]["content"]
            if b["type"] == "tool_result"
        ]
        if len(outcomes) != 2 or any(b.get("is_error") for b in outcomes):
            raise RuntimeError(("Failed tool result", outcomes))
        if "return left - right" not in str(outcomes[0]["content"]):
            raise RuntimeError("The first model did not see the input")
        if file.read_bytes() != AFTER.encode():
            raise RuntimeError("Unexpected edit")
        after = tests()
        if after.returncode:
            raise RuntimeError(after.stderr)
        api = {
            "ollama": "Ollama",
            "anthropic": "Messages",
            "responses": "Responses",
            "openai": "Chat Completions",
        }[opts.editor_backend]
        print(
            f"One session, two models, Chat Completions to {api}, exact patch and passing tests",
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pyz", type=Path)
    task = p.add_mutually_exclusive_group()
    task.add_argument(
        "--plan-mode", action="store_true", help="Use the reader as a temporary model in plan mode"
    )
    task.add_argument(
        "--single-task",
        action="store_true",
        help="Run a Japanese bug fix using Chat Completions, Responses or Ollama",
    )
    task.add_argument(
        "--verify-fix",
        action="store_true",
        help="Run guarded /verify --fix with a local, automatically routed editor",
    )
    task.add_argument(
        "--test-tool",
        action="store_true",
        help="Request a Japanese bug fix and one model-initiated, guarded test command (POSIX)",
    )
    p.add_argument("--reader-url", default="http://127.0.0.1:18644/v1")
    p.add_argument("--reader", default="qwen3")
    p.add_argument("--reader-codec", default="qwen")
    p.add_argument("--editor-url", default="http://127.0.0.1:18645")
    p.add_argument(
        "--editor-backend",
        choices=("anthropic", "ollama", "responses", "openai"),
        default="anthropic",
    )
    p.add_argument("--editor", default="coder")
    p.add_argument("--editor-codec", default="qwen")
    check(p.parse_args())
