#!/usr/bin/env python3
"""Assemble pinned Mozkey and Fcitx sources without modifying installed IMEs."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=None):
    try:
        return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()
    except subprocess.CalledProcessError as error:
        if error.stderr:
            print(error.stderr, file=sys.stderr, end="" if error.stderr.endswith("\n") else "\n")
        raise


def find_lrelease(which_fn=None):
    which = shutil.which if which_fn is None else which_fn
    configured = os.environ.get("LRELEASE")
    if configured:
        resolved = which(configured)
        if not resolved:
            raise RuntimeError(f"Configured LRELEASE executable not found: {configured}")
        return resolved
    for candidate in ("lrelease6", "lrelease-qt6", "lrelease"):
        resolved = which(candidate)
        if resolved:
            return resolved
    pkg_config = which("pkg-config")
    if pkg_config:
        for variable in ("bindir", "libexecdir"):
            res = subprocess.run(
                [pkg_config, f"--variable={variable}", "Qt6Core"],
                capture_output=True,
                text=True,
                check=False,
            )
            directory = res.stdout.strip() if res.returncode == 0 else ""
            if directory:
                for name in ("lrelease", "lrelease6", "lrelease-qt6"):
                    resolved = which(str(Path(directory) / name))
                    if resolved:
                        return resolved
    for directory in ("/usr/lib/qt6/bin", "/usr/lib64/qt6/bin", "/usr/libexec/qt6"):
        resolved = which(f"{directory}/lrelease")
        if resolved:
            return resolved
    raise RuntimeError(
        "Missing Qt Linguist lrelease tool (tried LRELEASE, PATH, Qt6Core pkg-config bindir, /usr/lib/qt6/bin/lrelease)"
    )


def check_source(path, commit):
    if run("git", "rev-parse", "HEAD", cwd=path) != commit:
        raise RuntimeError(f"Unexpected upstream revision: {path}")
    if run("git", "status", "--porcelain", "--untracked-files=all", cwd=path):
        raise RuntimeError(f"Preserving modified source tree: {path}")


def compute_fingerprint(root=None):
    base = ROOT if root is None else root
    inputs = [
        base / "upstream.json",
        base / "scripts/prepare.py",
        *sorted((base / "patches").glob("*.patch")),
        *sorted((base / "runtime").glob("*.patch")),
        *sorted(p for p in (base / "overlay").rglob("*") if p.is_file()),
    ]
    return hashlib.sha256(
        b"".join(p.relative_to(base).as_posix().encode() + b"\0" + p.read_bytes() + b"\0" for p in inputs)
    ).hexdigest()


def is_stale(root=None):
    base = ROOT if root is None else root
    stamp = base / "build/prepared.sha256"
    return stamp.exists() and stamp.read_text(encoding="utf-8").strip() != compute_fingerprint(base)


def prepare(refresh=False):
    refresh = refresh or os.environ.get("NATSC_REFRESH_BUILD") == "1"
    lock = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))
    fingerprint = compute_fingerprint(ROOT)
    build = ROOT / "build"
    stamp = build / "prepared.sha256"
    if stamp.exists():
        if stamp.read_text(encoding="utf-8").strip() != fingerprint:
            if not refresh:
                raise RuntimeError(
                    "Preparation inputs changed; move build/ aside and prepare again (or run with --refresh)."
                )
            archive = build / f".natsc-previous-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
            archive.mkdir(mode=0o700)
            for name in lock:
                existing = build / name
                if existing.exists():
                    existing.rename(archive / name)
            stamp.unlink(missing_ok=True)
            print(f"Archived previous prepared sources: {archive}")
        elif all((build / name).is_dir() for name in lock):
            print(build / "mozkey/src")
            return
    build.mkdir(exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".natsc-prepare-", dir=build))
    try:
        for name, source in lock.items():
            original = build / name
            dest = staging / name
            if original.exists():
                check_source(original, source["commit"])
                shutil.copytree(original, dest, symlinks=True)
            else:
                run("git", "init", str(dest))
                run("git", "remote", "add", "origin", source["url"], cwd=dest)
                run("git", "fetch", "--depth=1", "origin", source["commit"], cwd=dest)
                run("git", "checkout", "--detach", "FETCH_HEAD", cwd=dest)
                check_source(dest, source["commit"])
        target = staging / "mozkey"
        shutil.copytree(staging / "fcitx-mozc/src/unix/fcitx5", target / "src/unix/fcitx5", dirs_exist_ok=True)
        for patch in sorted((ROOT / "patches").glob("*.patch")):
            run("git", "apply", "--check", str(patch), cwd=target)
            run("git", "apply", str(patch), cwd=target)
        for patch in sorted((ROOT / "runtime").glob("*.patch")):
            run("git", "apply", "--check", str(patch), cwd=staging / "llama.cpp")
            run("git", "apply", str(patch), cwd=staging / "llama.cpp")
        for path in (ROOT / "overlay").rglob("*"):
            if path.is_file():
                dest = target / path.relative_to(ROOT / "overlay")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
        catalogs = sorted((target / "src/gui/config_dialog").glob("config_dialog_*.qtts"))
        if catalogs:
            lrelease = find_lrelease()
            for catalog in catalogs:
                run(lrelease, "-nounfinished", str(catalog), "-qm", str(catalog.with_suffix(".qm")))
        pending_stamp = staging / "prepared.sha256"
        pending_stamp.write_text(fingerprint + "\n", encoding="utf-8")
        published = []
        try:
            for name in lock:
                dest = build / name
                had_previous = dest.exists()
                if had_previous:
                    check_source(dest, lock[name]["commit"])
                published.append((name, had_previous))
                if had_previous:
                    dest.rename(staging / (name + ".previous"))
                (staging / name).rename(dest)
            pending_stamp.replace(stamp)
        except BaseException:
            stamp.unlink(missing_ok=True)
            errors = []
            for name, had_previous in reversed(published):
                try:
                    dest = build / name
                    previous = staging / (name + ".previous")
                    if had_previous and not previous.exists():
                        continue
                    if dest.exists():
                        shutil.rmtree(dest)
                    if previous.exists():
                        previous.rename(dest)
                except OSError as error:
                    errors.append(error)
            if errors:
                raise ExceptionGroup(f"Source rollback failed; originals preserved in {staging}", errors)
            raise
    finally:
        if any(staging.glob("*.previous")):
            print(f"Preserved original source trees: {staging}")
        else:
            shutil.rmtree(staging)
    print(build / "mozkey/src")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Assemble pinned Mozkey and Fcitx sources.")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Archive stale prepared sources in build/ and re-prepare",
    )
    args = parser.parse_args()
    prepare(refresh=args.refresh)
