#!/usr/bin/env python3
"""Assemble pinned Mozkey and Fcitx sources without modifying installed IMEs."""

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


def find_lrelease():
    configured = os.environ.get("LRELEASE")
    if configured:
        resolved = shutil.which(configured)
        if not resolved:
            raise RuntimeError(f"Configured LRELEASE executable not found: {configured}")
        return resolved
    for candidate in ("lrelease6", "lrelease-qt6", "lrelease"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise RuntimeError("Missing Qt Linguist lrelease tool (tried LRELEASE, lrelease6, lrelease-qt6, lrelease)")


def check_source(path, commit):
    if run("git", "rev-parse", "HEAD", cwd=path) != commit:
        raise RuntimeError(f"Unexpected upstream revision: {path}")
    if run("git", "status", "--porcelain", "--untracked-files=all", cwd=path):
        raise RuntimeError(f"Preserving modified source tree: {path}")


def prepare():
    lock = json.loads((ROOT / "upstream.json").read_text())
    inputs = [ROOT / "upstream.json", ROOT / "scripts/prepare.py", *sorted((ROOT / "patches").glob("*.patch")), *sorted((ROOT / "runtime").glob("*.patch")), *sorted(p for p in (ROOT / "overlay").rglob("*") if p.is_file())]
    fingerprint = hashlib.sha256(b"".join(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes() + b"\0" for p in inputs)).hexdigest()
    build = ROOT / "build"
    stamp = build / "prepared.sha256"
    if stamp.exists():
        if stamp.read_text().strip() != fingerprint:
            raise RuntimeError("Preparation inputs changed; move build/ aside and prepare again.")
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
        pending_stamp.write_text(fingerprint + "\n")
        published = []
        try:
            for name in lock:
                dest = build / name
                if dest.exists():
                    check_source(dest, lock[name]["commit"])
                    dest.rename(staging / (name + ".previous"))
                published.append(name)
                (staging / name).rename(dest)
            pending_stamp.replace(stamp)
        except BaseException:
            stamp.unlink(missing_ok=True)
            errors = []
            for name in reversed(published):
                try:
                    dest = build / name
                    if dest.exists():
                        shutil.rmtree(dest)
                    previous = staging / (name + ".previous")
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
    prepare()
