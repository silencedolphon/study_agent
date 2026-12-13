"""Package a committed Study Agent tree with pinned Windows x64 runtimes."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "study_agent-v1.1.0"
PYTHON_ARCHIVE = "cpython-3.13.18+20261208-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261208/"
    + PYTHON_ARCHIVE.replace("+", "%2B")
)
PYTHON_SHA256 = "6d098792842b513c60c6e96f087257553cc705b9e06e8d7a200e10021eaf1c05"
NODE_ARCHIVE = "node-v24.9.0-win-x64.zip"
NODE_URL = f"https://nodejs.org/dist/v24.9.0/{NODE_ARCHIVE}"
NODE_SHA256 = "6873514c3e6a012917cc6f95ce48a6289253370d025f1b69db290d70feebfa6e"


def runtime_archive(path: Path, url: str, sha256: str) -> Path:
    download_path = path if path.exists() else path.with_suffix(".download")
    if download_path != path:
        print(f"Downloading {path.name}", flush=True)
        with urllib.request.urlopen(url, timeout=60) as response, download_path.open("wb") as output:
            shutil.copyfileobj(response, output)
    with download_path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != sha256:
        raise ValueError(f"SHA-256 does not match for {path.name}")
    if download_path != path:
        download_path.replace(path)
    return path


def copy_zip(source: zipfile.ZipFile, bundle: zipfile.ZipFile, prefix: str, trim: str = "") -> None:
    for member in source.infolist():
        if member.is_dir():
            continue
        if not member.filename.startswith(trim):
            raise ValueError(f"Unexpected archive member {member.filename}")
        with source.open(member) as content, bundle.open(prefix + member.filename[len(trim):], "w") as output:
            shutil.copyfileobj(content, output)


def build(output: Path, cache: Path, ref: str) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    python_path = runtime_archive(cache / PYTHON_ARCHIVE, PYTHON_URL, PYTHON_SHA256)
    node_path = runtime_archive(cache / NODE_ARCHIVE, NODE_URL, NODE_SHA256)
    tree = subprocess.check_output(["git", "archive", "--format=zip", ref], cwd=ROOT)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".study-agent-build-") as staging:
        candidate = Path(staging) / output.name
        with zipfile.ZipFile(candidate, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            with zipfile.ZipFile(io.BytesIO(tree)) as source:
                copy_zip(source, bundle, f"{PACKAGE}/")
            with tarfile.open(python_path, "r|gz") as source:
                for member in source:
                    if member.isdir():
                        continue
                    if not member.isfile() or not member.name.startswith("python/"):
                        raise ValueError(f"Unexpected Python archive member {member.name}")
                    with source.extractfile(member) as content:
                        with bundle.open(f"{PACKAGE}/runtime/{member.name}", "w") as target:
                            shutil.copyfileobj(content, target)
            with zipfile.ZipFile(node_path) as source:
                copy_zip(source, bundle, f"{PACKAGE}/runtime/node/", trim="node-v24.9.0-win-x64/")
        candidate.replace(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="path to the Windows x64 ZIP")
    parser.add_argument("--ref", default="HEAD", help="Git commit or tag to package")
    parser.add_argument("--cache-dir", type=Path, help="directory containing verified upstream archives")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="study-agent-runtimes-") as temporary:
        build(args.output.resolve(), args.cache_dir or Path(temporary), args.ref)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
