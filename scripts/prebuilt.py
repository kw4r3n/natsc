#!/usr/bin/env python3
"""Package, download, verify, and extract prebuilt Natsc release bundles."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import tarfile
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "kw4r3n/natsc"
MAX_CHECKSUMS_BYTES = 1 * 1024 * 1024
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
USER_AGENT = "natsc-installer"

CORE_ARTIFACTS = (
    ("build/mozkey/src/bazel-bin/unix/fcitx5/natsc.so", 0o755),
    ("build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer", 0o755),
    ("build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary", 0o755),
    ("build/mozkey/src/bazel-bin/natsc_settings/natsc_settings", 0o755),
    ("build/runtime/bin/llama-server", 0o755),
)

CANDIDATE_UI_ARTIFACTS = (
    ("build/candidate-ui/libnatscquick.so", 0o755),
)

SUPPORT_FILES = (
    ("install.sh", 0o755),
    ("LICENSE", 0o644),
    ("THIRD_PARTY_NOTICES.md", 0o644),
    ("upstream.json", 0o644),
    ("scripts/install.py", 0o755),
    ("scripts/install_runtime.py", 0o755),
    ("scripts/install_candidate_ui.py", 0o755),
    ("scripts/doctor.py", 0o755),
    ("scripts/prepare.py", 0o755),
    ("scripts/ensure_bazelisk.py", 0o755),
    ("scripts/download_model.py", 0o755),
    ("scripts/run_local.py", 0o755),
    ("scripts/natsc_dictionary_gui.py", 0o755),
    ("scripts/prebuilt.py", 0o755),
    ("overlay/src/natsc_settings/appearance.qss", 0o644),
    ("data/natsc-addon.conf", 0o644),
    ("data/natsc-inputmethod.conf", 0o644),
    ("candidate-ui/panel.py", 0o644),
    ("candidate-ui/CandidatePanel.qml", 0o644),
    ("candidate-ui/anchor.js", 0o644),
    ("candidate-ui/appearance.py", 0o644),
    ("candidate-ui/settings.py", 0o644),
    ("candidate-ui/offscreen_scene.py", 0o644),
    ("candidate-ui/natscquick.conf", 0o644),
)

SUPPORT_DIRS = (
    "data/icons",
    "data/themes",
)

LATIN_DATA_FILES = (
    "latin/data/natsclatin.conf",
    "latin/data/natsc-latin-en.conf",
    "latin/data/natsc-latin-fr.conf",
    "latin/data/natsc-latin-de.conf",
    "latin/data/natsc-latin-hu.conf",
)


def detect_release_target(os_release_text=None, machine=None):
    """Return a GitHub Release target ID for this distro/arch, or None if unsupported."""
    arch = (machine or platform.machine()).lower()
    if arch not in ("x86_64", "amd64"):
        return None
    if os_release_text is None:
        path = Path("/etc/os-release")
        if not path.is_file():
            return None
        os_release_text = path.read_text(encoding="utf-8", errors="replace")

    fields = {}
    for line in os_release_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        fields[key.strip()] = val.strip().strip('"').strip("'").lower()

    distro_id = fields.get("ID", "")
    id_like = fields.get("ID_LIKE", "").split()
    tokens = [distro_id, *id_like]
    version_id = fields.get("VERSION_ID", "")
    codename = fields.get("VERSION_CODENAME", "")
    ubuntu_codename = fields.get("UBUNTU_CODENAME", "")

    if codename == "noble" or ubuntu_codename == "noble" or (
        distro_id in ("ubuntu", "kubuntu", "neon") and version_id == "24.04"
    ):
        return "ubuntu-24.04-x86_64"
    if distro_id == "debian" and (version_id == "13" or codename == "trixie"):
        return "debian-13-x86_64"
    if distro_id == "fedora":
        return "fedora-x86_64"
    if any(t in ("arch", "cachyos", "manjaro", "endeavouros") for t in tokens):
        return "arch-x86_64"
    if distro_id == "opensuse-tumbleweed":
        return "opensuse-tumbleweed-x86_64"
    return None


def asset_name(target):
    return f"natsc-{target}.tar.gz"


def release_urls(target, *, repo=DEFAULT_REPO, version="latest"):
    filename = asset_name(target)
    if version == "latest":
        base = f"https://github.com/{repo}/releases/latest/download"
    else:
        base = f"https://github.com/{repo}/releases/download/{version}"
    return f"{base}/{filename}", f"{base}/SHA256SUMS.txt"


def sha256_file(path):
    with Path(path).open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def parse_sha256sums(text):
    checksums = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, name = parts[0].lower(), parts[1].strip()
        if name.startswith("*"):
            name = name[1:]
        if len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest):
            checksums[name] = digest
    return checksums


def _download_bytes(url, max_bytes, timeout=30):
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise RuntimeError(f"Downloaded file exceeds size limit: {url}")
    return data


def _download_to_file(url, dest_path, max_bytes, timeout=120):
    req = Request(url, headers={"User-Agent": USER_AGENT})
    written = 0
    with urlopen(req, timeout=timeout) as resp, Path(dest_path).open("wb") as out:
        while chunk := resp.read(1024 * 1024):
            written += len(chunk)
            if written > max_bytes:
                raise RuntimeError(f"Downloaded archive exceeds size limit: {url}")
            out.write(chunk)


def safe_extract_tar(archive_path, dest_dir):
    """Extract only safe regular files and directories from a tar archive."""
    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(f"Unsafe archive path: {member.name}")
            if member.issym() or member.islnk() or member.isdev():
                raise RuntimeError(f"Unsupported archive entry type: {member.name}")
            target = (dest_root / rel).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise RuntimeError(f"Archive path escapes target directory: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise RuntimeError(f"Failed to read archive member: {member.name}")
                with extracted, target.open("wb") as out:
                    shutil.copyfileobj(extracted, out)
                mode = member.mode & 0o777
                target.chmod(0o755 if (mode & 0o111) else 0o644)
            else:
                raise RuntimeError(f"Unsupported archive entry: {member.name}")
    return dest_root


def load_bundle_metadata(bundle_root):
    meta_path = Path(bundle_root) / "natsc-release.json"
    if not meta_path.is_file():
        raise RuntimeError(f"Invalid prebuilt bundle (missing natsc-release.json): {bundle_root}")
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("target"):
        raise RuntimeError(f"Invalid natsc-release.json in {bundle_root}")
    return data


def extract_local_bundle(archive_path, dest_dir):
    archive = Path(archive_path)
    if not archive.is_file():
        raise RuntimeError(f"Prebuilt archive not found: {archive}")
    root = safe_extract_tar(archive, dest_dir)
    meta = load_bundle_metadata(root)
    return root, meta


def download_release_bundle(
    target,
    dest_dir,
    *,
    repo=DEFAULT_REPO,
    version="latest",
):
    """Download, SHA-256 verify, and extract a GitHub Release archive into dest_dir."""
    archive_url, sums_url = release_urls(target, repo=repo, version=version)
    filename = asset_name(target)
    try:
        sums_text = _download_bytes(sums_url, MAX_CHECKSUMS_BYTES).decode("utf-8")
    except (HTTPError, URLError, OSError) as exc:
        raise RuntimeError(f"Failed to fetch release checksums ({sums_url}): {exc}") from exc

    checksums = parse_sha256sums(sums_text)
    expected = checksums.get(filename)
    if not expected:
        raise RuntimeError(f"No checksum entry for {filename} in {sums_url}")

    dest_path = Path(dest_dir)
    dest_path.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest_path, suffix=".tar.gz", delete=False) as tmp:
        archive_tmp = Path(tmp.name)
    try:
        try:
            _download_to_file(archive_url, archive_tmp, MAX_BUNDLE_BYTES)
        except (HTTPError, URLError, OSError) as exc:
            raise RuntimeError(f"Failed to download prebuilt archive ({archive_url}): {exc}") from exc
        actual = sha256_file(archive_tmp)
        if actual != expected:
            raise RuntimeError(
                f"Prebuilt archive SHA-256 mismatch for {filename}: expected {expected}, got {actual}"
            )
        extract_dir = dest_path / "bundle"
        root = safe_extract_tar(archive_tmp, extract_dir)
        meta = load_bundle_metadata(root)
        return root, meta
    finally:
        archive_tmp.unlink(missing_ok=True)


def package_bundle(
    source_root,
    output_path,
    *,
    target,
    version="dev",
    git_sha="",
    include_candidate_ui=True,
    include_latin=True,
    allow_native=False,
):
    """Create a distributable natsc-<target>.tar.gz archive from a built workspace."""
    src_root = Path(source_root).resolve()
    out_file = Path(output_path).resolve()
    out_file.parent.mkdir(parents=True, exist_ok=True)

    cmake_cache = src_root / "build/runtime/CMakeCache.txt"
    if not allow_native and cmake_cache.is_file():
        cache_lines = cmake_cache.read_text(encoding="utf-8", errors="replace").splitlines()
        native_line = next(
            (line.strip() for line in cache_lines if line.strip().startswith("GGML_NATIVE:")),
            None,
        )
        if native_line != "GGML_NATIVE:BOOL=OFF":
            raise RuntimeError(
                f"Refusing to package runtime without GGML_NATIVE:BOOL=OFF "
                f"({cmake_cache}: {native_line or 'missing'}). "
                "Rebuild with `GGML_NATIVE=OFF make runtime` or pass `--allow-native` to override."
            )

    entries = []
    components = ["core"]

    for rel, mode in (*CORE_ARTIFACTS, *SUPPORT_FILES):
        src = src_root / rel
        if not src.is_file():
            raise RuntimeError(f"Missing required bundle file: {src}")
        entries.append((src, rel, mode))

    for rel_dir in SUPPORT_DIRS:
        dir_path = src_root / rel_dir
        if not dir_path.is_dir():
            raise RuntimeError(f"Missing required bundle directory: {dir_path}")
        for path in sorted(dir_path.rglob("*")):
            if path.is_file():
                entries.append((path, path.relative_to(src_root).as_posix(), 0o644))

    if include_candidate_ui:
        for rel, mode in CANDIDATE_UI_ARTIFACTS:
            src = src_root / rel
            if not src.is_file():
                raise RuntimeError(f"Missing candidate-ui build artifact: {src}")
            entries.append((src, rel, mode))
        components.append("candidate-ui")

    if include_latin:
        latin_so = src_root / "build/lexical/addon/natsclatin.so"
        latin_share = src_root / "build/lexical/share/fcitx5/natsc-latin"
        if not latin_so.is_file():
            raise RuntimeError(f"Missing latin build artifact: {latin_so}")
        if not latin_share.is_dir():
            raise RuntimeError(f"Missing latin data directory: {latin_share}")
        latin_share_files = [path for path in sorted(latin_share.iterdir()) if path.is_file()]
        if not latin_share_files:
            raise RuntimeError(f"No latin data files found in: {latin_share}")
        entries.append((latin_so, "build/lexical/addon/natsclatin.so", 0o755))
        for path in latin_share_files:
            entries.append((path, path.relative_to(src_root).as_posix(), 0o644))
        for rel in LATIN_DATA_FILES:
            src = src_root / rel
            if not src.is_file():
                raise RuntimeError(f"Missing latin data file: {src}")
            entries.append((src, rel, 0o644))
        components.append("latin")

    metadata = {
        "schema_version": 1,
        "target": target,
        "arch": "x86_64",
        "version": version,
        "git_sha": git_sha,
        "components": components,
    }

    with tempfile.NamedTemporaryFile(dir=out_file.parent, suffix=".tar.gz", delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        with tarfile.open(pending, "w:gz") as tf:
            for src, arcname, mode in entries:
                info = tf.gettarinfo(str(src), arcname=arcname)
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                info.mode = mode
                with src.open("rb") as fh:
                    tf.addfile(info, fh)
            meta_bytes = (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            with tempfile.NamedTemporaryFile(delete=False) as mf:
                meta_tmp = Path(mf.name)
                mf.write(meta_bytes)
            try:
                meta_info = tf.gettarinfo(str(meta_tmp), arcname="natsc-release.json")
                meta_info.uid = 0
                meta_info.gid = 0
                meta_info.uname = ""
                meta_info.gname = ""
                meta_info.mode = 0o644
                with meta_tmp.open("rb") as fh:
                    tf.addfile(meta_info, fh)
            finally:
                meta_tmp.unlink(missing_ok=True)
        pending.chmod(0o644)
        pending.replace(out_file)
    finally:
        pending.unlink(missing_ok=True)

    return out_file, sha256_file(out_file)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Package or inspect prebuilt Natsc release bundles.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("detect-target", help="Print the release target ID for this machine")

    pkg = subparsers.add_parser("package", help="Build a distributable .tar.gz bundle")
    pkg.add_argument("--source-root", type=Path, default=ROOT)
    pkg.add_argument("--target", required=True)
    pkg.add_argument("--output", type=Path, required=True)
    pkg.add_argument("--version", default="dev")
    pkg.add_argument("--git-sha", default="")
    pkg.add_argument("--no-candidate-ui", action="store_true")
    pkg.add_argument("--no-latin", action="store_true")
    pkg.add_argument(
        "--allow-native",
        action="store_true",
        help="Allow packaging llama-server built with GGML_NATIVE=ON",
    )

    args = parser.parse_args(argv)
    if args.command == "detect-target":
        target = detect_release_target()
        if not target:
            return 1
        print(target)
        return 0
    if args.command == "package":
        out, digest = package_bundle(
            args.source_root,
            args.output,
            target=args.target,
            version=args.version,
            git_sha=args.git_sha,
            include_candidate_ui=not args.no_candidate_ui,
            include_latin=not args.no_latin,
            allow_native=args.allow_native,
        )
        print(f"{digest}  {out.name}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
