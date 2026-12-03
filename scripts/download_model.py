#!/usr/bin/env python3
"""Download the pinned jinen Q5 model; validate before making it available."""

import hashlib
from pathlib import Path
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "build/models/jinen-v2-small-Q5_K_M.gguf"
URL = "https://huggingface.co/togatogah/jinen-v2-small.gguf/resolve/3461d0573ab447985badde3174165b967d06076c/jinen-v2-small-Q5_K_M.gguf"
SHA256 = "80482707513d6b67dafc31774371cf95d765542abf8d74eebf5f32f92d788bd3"
SIZE = 81117824


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(target_path=None):
    dest = Path(target_path) if target_path is not None else MODEL
    if dest.exists():
        if digest(dest) != SHA256:
            raise RuntimeError(f"Preserving model with unexpected checksum: {dest}")
        print(dest)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as target:
            pending = Path(target.name)
            with urlopen(URL, timeout=60) as source:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    if target.tell() > SIZE:
                        raise RuntimeError("Downloaded model exceeds expected size")
        if digest(pending) != SHA256:
            raise RuntimeError("Downloaded model checksum mismatch")
        pending.replace(dest)
        print(dest)
        return dest
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


if __name__ == "__main__":
    download()
