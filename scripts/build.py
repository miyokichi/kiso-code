"""Reproducible zipapp and source bundle. Python >=3.11, no build dependencies.

Use --wheel for an additional wheel built by setuptools in a temporary directory.
Only an explicit allowlist of source extensions and directories is packaged.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
META = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
VERSION = META["version"]
ENTRY = b"from kiso.cli import main\nraise SystemExit(main())\n"
EPOCH = 1704067200
FILES = {
    "Kiso.pyw",
    "README.md",
    "pyproject.toml",
    "uv.lock",
    "MANIFEST.in",
    "CHANGELOG.md",
    "SECURITY.md",
    ".gitignore",
    ".env.example",
    ".github/workflows/ci.yml",
    "kiso/ui/MARKED-LICENSE.txt",
}
INCLUDE = {
    "kiso": {".py"},
    "kiso/ui": {".js", ".html", ".css"},
    "tests": {".py"},
    "scripts": {".py", ".mjs"},
    "docs": {".md", ".json", ".png"},
    "examples": {".py", ".json", ".jsonl", ".md", ".js", ".txt", ".yml"},
}


def collect():
    for fn in sorted(FILES):
        path = ROOT / fn
        if path.is_file() and not path.is_symlink():
            yield path
    for parent, extensions in INCLUDE.items():
        for path in sorted((ROOT / parent).rglob("*")):
            if (
                path.is_file()
                and path.suffix in extensions
                and not path.is_symlink()
                and "__pycache__" not in path.parts
                and not any(p == ".env" or p.startswith(".env.") for p in path.parts)
                and path.name != "credentials.json"
                and path.resolve().is_relative_to(ROOT / parent)
            ):
                yield path


def add(z, name, data):
    item = ZipInfo(name, date_time=(2024, 1, 1, 0, 0, 0))
    item.create_system = 3
    item.external_attr = 0o100644 << 16
    z.writestr(item, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def build(out, wheel=False):
    out = out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    archive = out / "kiso.pyz"
    source = out / "kiso-code-source.zip"
    outputs = [archive, source]
    with archive.open("wb") as f:
        f.write(b"#!/usr/bin/env python3\n")
        with ZipFile(f, "w") as executable, ZipFile(source, "w") as package:
            add(executable, "__main__.py", ENTRY)
            for path in collect():
                rel = path.relative_to(ROOT).as_posix()
                raw = path.read_bytes()
                if rel.startswith("kiso/"):
                    add(executable, rel, raw)
                add(package, "kiso-code/" + rel, raw)
    archive.chmod(0o755)
    if wheel:
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            with ZipFile(source) as bundle:
                bundle.extractall(temp)
            env = {**os.environ, "SOURCE_DATE_EPOCH": str(EPOCH)}
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "--disable-pip-version-check",
                    "wheel",
                    "--no-build-isolation",
                    "--no-deps",
                    "--no-index",
                    "--wheel-dir",
                    str(temp),
                    ".",
                ],
                check=True,
                cwd=temp / "kiso-code",
                env=env,
            )
            path = next(temp.glob(f"kiso_code-{VERSION}-*.whl"))
            outputs.append(Path(shutil.copyfile(path, out / path.name)))
    hashes = []
    for path in outputs:
        with ZipFile(path) as z:
            if z.testzip():
                raise RuntimeError("Corrupt package: " + path.name)
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        hashes.append(f"{checksum}  {path.name}")
        print(f"{path.name}  {path.stat().st_size:,} bytes")
    (out / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="ascii")
    return outputs


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("-o", "--out", type=Path, default=ROOT / "dist")
    cli.add_argument("--wheel", action="store_true")
    args = cli.parse_args()
    build(args.out, args.wheel)
