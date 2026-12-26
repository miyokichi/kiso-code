"""Verify a local Kiso release end to end without contacting model servers.

Run this only on a trusted build, since the checks execute its packaged code.
Python itself is sufficient for a zipapp and source release. A wheel check uses
pip plus the same build tools used to make the wheel. --tests runs the bundled
test suite in the extracted source directory. --uv additionally checks the
locked uv environment offline (prime the build cache with uv sync first).
"""

from __future__ import annotations

import argparse
import email
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import zipfile
from pathlib import Path, PurePosixPath


def verify(flag, detail):
    if not flag:
        raise RuntimeError(str(detail))


def run(cmd, *, cwd, env=None, timeout=60):
    proc = subprocess.run(
        [str(x) for x in cmd],
        check=False,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    verify(proc.returncode == 0, (cmd, proc.returncode, proc.stderr[-1500:], proc.stdout[-1200:]))
    return proc.stdout


def checksums(directory):
    result = {}
    for line in (directory / "SHA256SUMS.txt").read_text(encoding="ascii").splitlines():
        checksum, sep, name = line.partition("  ")
        verify(sep and re.fullmatch(r"[a-f0-9]{64}", checksum), line)
        verify(
            name in ("kiso.pyz", "kiso-code-source.zip")
            or re.fullmatch(r"kiso_code-[0-9.]+-py3-none-any\.whl", name),
            name,
        )
        verify(name not in result, name)
        path = directory / name
        verify(
            hashlib.sha256(path.read_bytes()).hexdigest() == checksum, f"Digest mismatch: {name}"
        )
        with zipfile.ZipFile(path) as archive:
            verify(archive.testzip() is None, name)
            verify(len(set(archive.namelist())) == len(archive.namelist()), "Duplicate zip entry")
            for item in archive.infolist():
                rel = PurePosixPath(item.filename)
                verify(
                    not rel.is_absolute() and ".." not in rel.parts and "\\" not in item.filename,
                    item,
                )
                verify(
                    not set(rel.parts).intersection(
                        {".git", "__pycache__", ".venv", ".env", "credentials.json"}
                    )
                    and not any(p.startswith(".env.") and p != ".env.example" for p in rel.parts),
                    item,
                )
                if name == "kiso-code-source.zip":
                    verify(rel.parts[0] == "kiso-code", rel)
                if name == "kiso.pyz":
                    verify(
                        (rel.parts[0] == "kiso" and rel.suffix == ".py")
                        or (
                            rel.parent == PurePosixPath("kiso/ui")
                            and rel.suffix in {".js", ".html", ".css"}
                        )
                        or str(rel) == "kiso/ui/MARKED-LICENSE.txt"
                        or str(rel) == "__main__.py",
                        rel,
                    )
        result[name] = checksum
    verify(
        len(result) in (2, 3) and {"kiso.pyz", "kiso-code-source.zip"} <= result.keys(),
        "Incomplete build",
    )
    return result


def docs(src):
    count = 0
    snippets = []
    for file in src.rglob("*.md"):
        data = file.read_text(encoding="utf-8")
        for block in re.findall(r"^```python\n(.*?)\n```$", data, flags=re.MULTILINE | re.DOTALL):
            compile(block, str(file), "exec")
            if file in (src / "README.md", src / "docs/SDK.md"):
                snippets.append(block)
        for link in re.findall(r"\[[^\]\n]*\]\(([^)\s]+)\)", data):
            uri = urllib.parse.urlsplit(link)
            if not uri.scheme and uri.path:
                target = (file.parent / urllib.parse.unquote(uri.path)).resolve()
                verify(
                    target.is_relative_to(src) and target.exists(),
                    f"{file.name}: broken link {link}",
                )
                count += 1
        for block in re.findall(r"^```json\n(.*?)\n```$", data, flags=re.MULTILINE | re.DOTALL):
            try:
                json.loads(block)
            except ValueError as exc:
                raise RuntimeError(f"{file}: invalid JSON example") from exc
    for file in [*src.rglob("*.json"), *src.rglob("*.jsonl")]:
        data = file.read_text(encoding="utf-8")
        for line in data.splitlines() if file.suffix == ".jsonl" else [data]:
            if line.strip():
                json.loads(line)
    print("Documentation, JSON examples and", count, "local links OK", flush=True)
    with tempfile.TemporaryDirectory(prefix="kiso-examples-") as folder:
        folder = Path(folder)
        repo = folder / "project"
        repo.mkdir()
        (repo / "README.md").write_text("Test fixture\n", encoding="utf-8")
        env = {
            k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG", "TMPDIR") if k in os.environ
        }
        env.update(
            {
                "PYTHONPATH": str(src),
                "PYTHONUTF8": "1",
                "KISO_HOME": str(folder / "state"),
                "HOME": str(folder),
                "USERPROFILE": str(folder),
            }
        )
        py = [sys.executable, "-B", "-S"]
        files = sorted((src / "examples").glob("*.py"))
        for block in snippets:
            run([*py, "-c", block], cwd=repo, env=env)
        for path in files:
            run([*py, path], cwd=repo, env=env)
        print(f"{len(snippets)} Python snippets and {len(files)} example programs OK", flush=True)


def smoke(directory, src, base, version):
    temp = base / "independent"
    temp.mkdir()
    repo = temp / "project"
    repo.mkdir()
    home = temp / "private"
    pyz = directory / "kiso.pyz"
    python = [sys.executable, "-I", "-S", pyz]

    def cli(*args):
        return run([*python, "--home", home, "--cwd", repo, "--bare", *args], cwd=temp)

    verify(version in cli("--version"), "Version mismatch")
    report = json.loads(cli("bench", "fixture", "--output-format", "json"))
    verify(report["targets"][0]["passed"] == 3, "Bundled benchmark failed")
    help_item = json.loads(cli("help", "Edit", "--output-format", "json"))[0]
    verify(
        "file_path" in help_item["required"] and help_item["name"] == "Edit",
        "Invalid offline help",
    )
    demo = cli("--demo", "-p", "--no-session-persistence", "--output-format", "json", "一覧")
    verify("offline demo" in json.loads(demo)["result"], demo)
    verify(not (home / "sessions.sqlite3").exists(), "Private mode persisted its conversation")
    verify(
        json.loads(cli("doctor", "--demo"))["dependencies"] == [], "Unexpected Python dependencies"
    )
    local = json.loads(
        cli(
            "doctor",
            "--local-models-only",
            "--backend",
            "ollama",
            "--base-url",
            "http://127.0.0.1:11434",
        )
    )
    verify(local["local_models_only"] and local["endpoint"] == "http://127.0.0.1:11434", local)
    first = json.loads(
        cli(
            "--script",
            src / "examples/edit.jsonl",
            "-p",
            "--name",
            "trial",
            "--output-format",
            "json",
            "--permission-mode",
            "dontAsk",
            "--allowed-tools",
            "Edit(/hello.py)",
            "edit",
        )
    )
    file = repo / "hello.py"
    verify(not first["permission_denials"] and not first["is_error"], first)
    verify(file.read_bytes() == "print('こんにちは')\n".encode(), file)
    second = json.loads(
        cli("--resume", "trial", "--demo", "--tools", "", "-p", "--output-format", "json", "follow")
    )
    verify(first["session_id"] == second["session_id"] and "follow" in second["result"], second)
    cp = json.loads(cli("rewind", "trial", "--demo"))[-1]
    patch = json.loads(cli("diff", "--resume", "trial", str(cp["idx"]), "--output-format", "json"))
    verify("こんにちは" in patch["files"][0]["diff"], patch)
    command = ["rewind", "trial", str(cp["idx"]), "both", "--demo"]
    preview = json.loads(cli(*command))
    verify(preview["dry_run"] and file.exists(), preview)
    # Keep flags out of positional argument parsing for the final apply.
    applied = json.loads(cli(*command, "apply"))
    verify(not applied["dry_run"] and not file.exists(), applied)
    # Exercise discovery, the attachment boundary, session search and selective
    # restore using the self-contained Python archive, without a checkout on sys.path.
    source = repo / "sample code.py"
    source.write_text("private_marker = 1\ndef greet():\n    return 'welcome'\n")
    catalog = json.loads(cli("map", "greet", "--output-format", "json"))
    ref = catalog["items"][0]["reference"]
    verify(
        ref == '@"sample code.py"#L2-L3' and "private_marker" not in json.dumps(catalog), catalog
    )
    query = "review-excerpt " + ref
    cli("--demo", "-p", "--name", "excerpt", "--tools", "Read", query)
    report = json.loads(
        cli("search", "review-excerpt", "--resume", "excerpt", "--output-format", "json")
    )
    verify(
        any(hit["role"] == "user" and hit["snippet"] == query for hit in report["matches"]), report
    )
    verify("welcome" not in json.dumps(report), "The demo echoed attached lines")
    verify(
        not json.loads(cli("search", "private_marker", "--output-format", "json"))["matches"],
        "An attachment leaked into search results",
    )
    cli(
        "--script",
        src / "examples/edit.jsonl",
        "-p",
        "--name",
        "one",
        "--permission-mode",
        "dontAsk",
        "--allowed-tools",
        "Edit(/hello.py)",
        "edit",
    )
    file_plan = json.loads(cli("undo-file", "one", "hello.py", "--output-format", "json"))
    verify(file_plan["delete"] and file.exists(), file_plan)
    cli("undo-file", "one", "hello.py", "apply", file_plan["revision"])
    verify(not file.exists() and source.exists(), "Selective file restore failed")
    fixture = temp / "structured.jsonl"
    fixture.write_text(json.dumps({"text": '{"status":"ok"}'}) + "\n", encoding="utf-8")
    schema = {
        "type": "object",
        "required": ["status"],
        "properties": {"status": {"type": "string", "pattern": "^ok$"}},
    }
    structured = json.loads(
        cli(
            "--script",
            fixture,
            "--json-schema",
            json.dumps(schema),
            "-p",
            "--output-format",
            "json",
            "report",
        )
    )
    verify(structured["structured_output"] == {"status": "ok"}, structured)
    bg = json.loads(cli("--bg", "--demo", "--tools", "", "background"))
    events = cli("attach", bg["session_id"], "--output-format", "stream-json")
    final = json.loads(events.splitlines()[-1])
    verify(
        final["type"] == "result" and not final["is_error"] and "background" in final["result"],
        final,
    )
    verify(json.loads(cli("agents", "--output-format", "json"))[0]["state"] == "completed", bg)
    if os.name == "posix":
        # Run only the constant test. The model may edit a text fixture, never
        # the test itself or an executable file.
        sample = repo / "answer.txt"
        sample.write_bytes(b"41")
        repair = temp / "repair.jsonl"
        repair.write_text(
            '{"calls":[{"name":"Read","arguments":{"file_path":"answer.txt"}}]}\n'
            '{"calls":[{"name":"Edit","arguments":{"file_path":"answer.txt",'
            '"old_string":"41","new_string":"42"}}]}\n'
            '{"text":"Done"}\n',
            encoding="ascii",
        )
        (repo / "check.py").write_text(
            "from pathlib import Path\nraise SystemExit(Path('answer.txt').read_bytes() != b'42')\n",
            encoding="ascii",
        )
        command = "python3 -I -S check.py"
        job = json.loads(
            cli(
                "--bg",
                "--script",
                repair,
                "--verify-command",
                command,
                "--fix-attempts",
                "1",
                "--tools",
                "Read,Edit,Bash",
                "--allowed-tools",
                f"Edit(/answer.txt),Bash({command})",
                "--permission-mode",
                "dontAsk",
                "/verify --fix",
            )
        )
        events = cli("attach", job["session_id"], "--output-format", "stream-json")
        result = json.loads(events.splitlines()[-1])
        verify(result["type"] == "result" and not result["is_error"], result)
        verify(
            [attempt["exit_code"] for attempt in result["verification"]["attempts"]] == [1, 0],
            result,
        )
        verify(sample.read_bytes() == b"42", "Incorrect repair")
        print(
            "Background verification: measured failure, exact edit and passing rerun OK", flush=True
        )
    print(
        "Isolated zipapp: offline run, edit, backend switch, rewind, schema and worker OK",
        flush=True,
    )


def wheel(path, base, version):
    with zipfile.ZipFile(path) as z:
        filename = next(name for name in z.namelist() if name.endswith(".dist-info/METADATA"))
        meta = email.message_from_bytes(z.read(filename))
        deps = meta.get_all("Requires-Dist", [])
        verify(
            meta["Version"] == version
            and len(deps) == 1
            and meta.get_all("Provides-Extra") == ["desktop"]
            and re.fullmatch(
                r"""pyside6\s*(?:\([^)]*\)|[<>=~!0-9., ]+)\s*;\s*extra\s*==\s*["']desktop["']""",
                deps[0],
                re.IGNORECASE,
            ),
            "Only the optional desktop extra may require PySide6",
        )
        entries = z.read(filename.removesuffix("METADATA") + "entry_points.txt").decode()
        verify(
            "[gui_scripts]" in entries
            and "kiso-desktop = kiso.desktop:main" in entries
            and {"kiso/desktop/window.py", "kiso/ui/desktop.js", "kiso/ui/desktop.css"}.issubset(
                z.namelist()
            ),
            "Missing desktop launcher or assets",
        )
    target = base / "installed"
    run(
        [
            sys.executable,
            "-m",
            "pip",
            "--disable-pip-version-check",
            "install",
            "--no-compile",
            "--no-index",
            "--no-deps",
            "--target",
            target,
            path,
        ],
        cwd=base,
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(target),
        "PYTHONNOUSERSITE": "1",
        "KISO_HOME": str(base / "wheel-state"),
    }
    entry = target / ("Scripts/kiso.exe" if os.name == "nt" else "bin/kiso")
    data = run(
        [
            entry,
            "--bare",
            "--demo",
            "--no-session-persistence",
            "--tools",
            "",
            "-p",
            "wheel",
            "--output-format",
            "json",
        ],
        cwd=base,
        env=env,
    )
    verify("wheel" in json.loads(data)["result"], data)
    loc = run(
        [sys.executable, "-S", "-c", "import kiso; print(kiso.__file__)"], cwd=base, env=env
    ).strip()
    verify(Path(loc).resolve().is_relative_to(target), loc)
    run(
        [
            sys.executable,
            "-S",
            "-c",
            "from kiso.desktop.runtime import desktop_html; assert 'window.kisoDesktop =' in desktop_html()",
        ],
        cwd=base,
        env=env,
    )
    print("Offline wheel install and console entry point OK", flush=True)


def uv_smoke(src, base, version):
    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "SYSTEMROOT", "LANG", "TMPDIR", "HOME", "USERPROFILE", "UV_CACHE_DIR"}
    }
    env["KISO_HOME"] = str(base / "uv-home")
    env["UV_PYTHON"] = sys.executable
    env["UV_PYTHON_DOWNLOADS"] = "never"

    def uv(*args):
        return run(["uv", "--offline", *args], cwd=src, env=env)

    uv("lock", "--check")
    uv("sync", "--locked")
    verify(uv("run", "--locked", "kiso", "--version").strip() == f"kiso {version}", "uv version")
    key = "fake-sentinel-for-uv-test"
    path = src / ".env"
    with path.open("x", encoding="utf-8") as f:
        f.write(f'OPENAI_API_KEY="{key}"\n')
    status = uv("run", "--locked", "kiso", "auth", "status", "--backend", "openai")
    verify(key not in status, "uv auth output disclosed credential")
    check = json.loads(status)
    verify(check["configured"] and check["source"] == ".env", "uv .env detection failed")
    choices = uv("run", "--locked", "kiso", "setup", "--output-format", "json")
    verify(
        key not in choices
        and any(
            x["name"] == "openai" and x["source"] == ".env" for x in json.loads(choices)["backends"]
        ),
        "Setup did not identify the private key source",
    )
    verify_release_bench = json.loads(
        uv("run", "--locked", "kiso", "bench", "--output-format", "json")
    )
    verify(verify_release_bench["targets"][0]["pass_rate"] == 1, "uv benchmark failed")
    print("Offline uv lock, sync, run and .env auth OK", flush=True)


def verify_release(directory, tests=False, *, uv=False):
    directory = directory.resolve(strict=True)
    expected = checksums(directory)
    wheels = [directory / name for name in expected if name.endswith(".whl")]
    print("SHA-256 and ZIP integrity OK", flush=True)
    with tempfile.TemporaryDirectory(prefix="kiso-release-") as folder:
        base = Path(folder).resolve()
        with zipfile.ZipFile(directory / "kiso-code-source.zip") as z:
            z.extractall(base)
        src = base / "kiso-code"
        version = tomllib.loads((src / "pyproject.toml").read_text(encoding="utf-8"))["project"][
            "version"
        ]
        template = (src / ".env.example").read_text(encoding="utf-8")
        verify((src / "uv.lock").is_file(), "Missing uv.lock")
        verify(
            "OPENAI_API_KEY=" in template
            and all(
                not line.partition("=")[2].strip()
                for line in template.splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            ),
            "Expected a blank credential template",
        )
        docs(src)
        # Each standalone distribution must include the same offline browser,
        # including the parser and its license. Keep the checkout off sys.path.
        panel_check = """
import sys
sys.path.insert(0, sys.argv[1])
from kiso.panel import HTML
from kiso.work_skills import SKILLS
from importlib.resources import files
assert len(SKILLS) >= 20
assert 'new marked.Marked(' in HTML and 'id="documentDialog"' in HTML
assert 'id="workDialog"' in HTML and '__LEXER__' not in HTML
assert 'id="settingsDialog"' in HTML
for name in ("connections", "skills", "tools", "mcp", "plugins"):
    assert 'register("' + name + '"' in HTML
from kiso.panel_settings import dispatch
from kiso import connection_settings, extension_settings, mcp_settings, plugin_settings
assert files("kiso").joinpath("ui", "MARKED-LICENSE.txt").is_file()
print("OK")
"""
        for bundle in [src, directory / "kiso.pyz", *wheels]:
            checked = run([sys.executable, "-I", "-B", "-S", "-c", panel_check, bundle], cwd=base)
            verify(checked.strip() == "OK", f"Missing UI assets in {bundle.name}")
        print("Self-contained browser and document skills OK", flush=True)
        run([sys.executable, "-S", "scripts/compat.py", "--check"], cwd=src)
        smoke(directory, src, base, version)
        for path in wheels:
            wheel(path, base, version)
        if uv:
            uv_smoke(src, base, version)
        out = base / "rebuild"
        run(
            [sys.executable, "scripts/build.py", "--out", out, *(["--wheel"] if wheels else [])],
            cwd=src,
        )
        verify(
            checksums(out) == expected,
            "The clean rebuild differed. Check Python, zlib and build tool versions.",
        )
        print("All artifacts reproduced byte-for-byte from the source bundle", flush=True)
        if tests:
            run([sys.executable, "-S", "-m", "unittest", "discover", "-q"], cwd=src, timeout=240)
            print("Extracted source tests OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, nargs="?", default=Path(__file__).resolve().parents[1] / "dist"
    )
    parser.add_argument("--tests", action="store_true")
    parser.add_argument("--uv", action="store_true", help="Also check uv sync/run offline")
    args = parser.parse_args()
    verify_release(args.directory, args.tests, uv=args.uv)
