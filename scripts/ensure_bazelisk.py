#!/usr/bin/env python3
"""Ensure a verified Bazelisk binary is available without requiring manual PATH setup."""

import hashlib
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION = "v1.31.0"
URL_TEMPLATE = "https://github.com/bazelbuild/bazelisk/releases/download/{version}/{asset}"

_AMD64_SPEC = {
    "asset": "bazelisk-linux-amd64",
    "sha256": "37c6c243a5a0d2cb6a16a74012c108c47ae9eb5c0455251881e66e7f393a4ce1",
    "size": 7823520,
}
_ARM64_SPEC = {
    "asset": "bazelisk-linux-arm64",
    "sha256": "202bd85dfd6b427187ffa0cf4892dbae7796ddd37a66f69c75519260492c4aaf",
    "size": 7209120,
}
ASSETS = {
    "x86_64": _AMD64_SPEC,
    "amd64": _AMD64_SPEC,
    "aarch64": _ARM64_SPEC,
    "arm64": _ARM64_SPEC,
}


def arch_spec(machine=None):
    """Return pinned Bazelisk asset metadata for the current Linux architecture, or None."""
    arch = (platform.machine() if machine is None else machine).lower()
    return ASSETS.get(arch)


def digest(path):
    """Return the SHA-256 hex digest of path."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def find_bazelisk(root=None, environ=None, which_fn=None):
    """Locate an existing Bazelisk binary; return (path_or_none, is_explicit_override)."""
    env = os.environ if environ is None else environ
    which = shutil.which if which_fn is None else which_fn
    base = ROOT if root is None else Path(root)

    configured = env.get("BAZELISK", "").strip()
    if configured:
        return which(configured), True

    for candidate in ("bazelisk", str(Path.home() / ".local/bin/bazelisk")):
        resolved = which(candidate)
        if resolved:
            return resolved, False

    local_tool = base / "build/tools/bazelisk"
    if not local_tool.is_symlink():
        resolved = which(str(local_tool))
        if resolved:
            return resolved, False

    return None, False


def ensure_bazelisk(root=None, environ=None, which_fn=None):
    """Return path to a usable Bazelisk binary, downloading and verifying it if needed."""
    env = os.environ if environ is None else environ
    base = ROOT if root is None else Path(root)

    resolved, is_override = find_bazelisk(root=base, environ=env, which_fn=which_fn)
    if is_override:
        if not resolved:
            raise RuntimeError(f"Configured BAZELISK executable not found: {env.get('BAZELISK')}")
        return resolved

    dest = base / "build/tools/bazelisk"
    if resolved and Path(resolved) != dest:
        return resolved

    if dest.is_symlink():
        raise RuntimeError(f"Preserving symlink: {dest}")

    spec = arch_spec()
    if spec is None:
        raise RuntimeError(
            "Unsupported architecture for automatic Bazelisk download; install bazelisk manually."
        )

    if dest.exists():
        if digest(dest) != spec["sha256"]:
            raise RuntimeError(f"Preserving bazelisk with unexpected checksum: {dest}")
        dest.chmod(0o755)
        return str(dest)

    dest.parent.mkdir(parents=True, exist_ok=True)
    url = URL_TEMPLATE.format(version=VERSION, asset=spec["asset"])
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as target:
            pending = Path(target.name)
            with urlopen(url, timeout=60) as source:
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    if target.tell() > spec["size"]:
                        raise RuntimeError("Downloaded Bazelisk exceeds expected size")
        if digest(pending) != spec["sha256"]:
            raise RuntimeError("Downloaded Bazelisk checksum mismatch")
        pending.chmod(0o755)
        pending.replace(dest)
        print(f"Downloaded Bazelisk {VERSION} -> {dest}", file=sys.stderr)
        return str(dest)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


if __name__ == "__main__":
    print(ensure_bazelisk())
