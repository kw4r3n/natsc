#!/usr/bin/env sh
set -eu

if [ "$(id -u)" -eq 0 ]; then
  printf '%s\n' "[エラー] sudo（root 権限）で実行しないでください。Natsc はユーザー領域へ導入します。" >&2
  printf '%s\n' "必要なシステムパッケージ導入時のみ自動で sudo を呼び出します。通常ユーザーで ./install.sh を実行してください。" >&2
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' "[エラー] python3 が見つかりません。先に Python 3.11 以降をインストールしてください。" >&2
  printf '%s\n' "例: sudo apt install python3  /  sudo pacman -S python  /  sudo dnf install python3  /  sudo zypper install python3" >&2
  exit 1
fi

SCRIPT_DIR=""
case "$0" in
  */*)
    SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || true)"
    ;;
esac

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/scripts/install.py" ]; then
  exec python3 "$SCRIPT_DIR/scripts/install.py" "$@"
fi

# Standalone execution (e.g. curl ... | sh): download & verify prebuilt bundle.
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/natsc-bootstrap.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT INT TERM

NATSC_TMP_DIR="$TMP_DIR" python3 - <<'PY'
import hashlib
import os
from pathlib import Path
import platform
import shutil
import sys
import tarfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

repo = os.environ.get("NATSC_REPO", "kw4r3n/natsc")
version = os.environ.get("NATSC_VERSION", "latest")
dest = Path(os.environ["NATSC_TMP_DIR"]).resolve()

arch = platform.machine().lower()
if arch not in ("x86_64", "amd64"):
    print(f"[エラー] 未対応のアーキテクチャです: {arch}", file=sys.stderr)
    sys.exit(1)

os_release = Path("/etc/os-release")
fields = {}
if os_release.is_file():
    for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        fields[k.strip()] = v.strip().strip('"').strip("'").lower()

did = fields.get("ID", "")
tokens = [did, *fields.get("ID_LIKE", "").split()]
vid = fields.get("VERSION_ID", "")
codename = fields.get("VERSION_CODENAME", "")
ucodename = fields.get("UBUNTU_CODENAME", "")

target = None
if codename == "noble" or ucodename == "noble" or (did in ("ubuntu", "kubuntu", "neon") and vid == "24.04"):
    target = "ubuntu-24.04-x86_64"
elif did == "debian" and (vid == "13" or codename == "trixie"):
    target = "debian-13-x86_64"
elif did == "fedora":
    target = "fedora-x86_64"
elif any(t in ("arch", "cachyos", "manjaro", "endeavouros") for t in tokens):
    target = "arch-x86_64"
elif did == "opensuse-tumbleweed":
    target = "opensuse-tumbleweed-x86_64"

if not target:
    print("[エラー] ビルド済みバイナリの自動取得に未対応のディストリビューションです。", file=sys.stderr)
    print(f"ソースからビルドする場合は git clone https://github.com/{repo}.git && cd natsc && ./install.sh --from-source を実行してください。", file=sys.stderr)
    sys.exit(1)

filename = f"natsc-{target}.tar.gz"
base = (
    f"https://github.com/{repo}/releases/latest/download"
    if version == "latest"
    else f"https://github.com/{repo}/releases/download/{version}"
)

try:
    with urlopen(Request(f"{base}/SHA256SUMS.txt", headers={"User-Agent": "natsc-bootstrap"}), timeout=30) as r:
        sums_raw = r.read(1024 * 1024 + 1)
except (HTTPError, URLError, OSError) as exc:
    print(f"[エラー] リリース情報の取得に失敗しました ({base}/SHA256SUMS.txt): {exc}", file=sys.stderr)
    print(f"未公開またはオフラインの場合は git clone https://github.com/{repo}.git && cd natsc && ./install.sh --from-source を実行してください。", file=sys.stderr)
    sys.exit(1)

if len(sums_raw) > 1024 * 1024:
    print("[エラー] SHA256SUMS.txt のサイズ上限を超えています。", file=sys.stderr)
    sys.exit(1)

expected = None
for line in sums_raw.decode("utf-8").splitlines():
    parts = line.strip().split(None, 1)
    if len(parts) == 2 and parts[1].lstrip("*") == filename:
        expected = parts[0].lower()
        break
if not expected or len(expected) != 64:
    print(f"[エラー] SHA256SUMS.txt に {filename} が見つかりません。", file=sys.stderr)
    sys.exit(1)

archive_path = dest / filename
print(f"Natsc ビルド済みバンドル ({target}) を取得しています...")
try:
    written = 0
    with urlopen(Request(f"{base}/{filename}", headers={"User-Agent": "natsc-bootstrap"}), timeout=120) as r, archive_path.open("wb") as out:
        while chunk := r.read(1024 * 1024):
            written += len(chunk)
            if written > 256 * 1024 * 1024:
                raise RuntimeError("サイズ上限を超えました")
            out.write(chunk)
except (HTTPError, URLError, OSError, RuntimeError) as exc:
    print(f"[エラー] {filename} の取得に失敗しました: {exc}", file=sys.stderr)
    sys.exit(1)

with archive_path.open("rb") as fh:
    actual = hashlib.file_digest(fh, "sha256").hexdigest()
if actual != expected:
    print(f"[エラー] SHA-256 が一致しません (expected={expected}, got={actual})", file=sys.stderr)
    sys.exit(1)

bundle_dir = dest / "bundle"
bundle_dir.mkdir(parents=True, exist_ok=True)
with tarfile.open(archive_path, "r:*") as tf:
    for m in tf.getmembers():
        rel = Path(m.name)
        if rel.is_absolute() or ".." in rel.parts or m.issym() or m.islnk() or m.isdev():
            raise RuntimeError(f"Unsafe tar member: {m.name}")
        target_path = (bundle_dir / rel).resolve()
        if target_path != bundle_dir and bundle_dir not in target_path.parents:
            raise RuntimeError(f"Escaping tar member: {m.name}")
        if m.isdir():
            target_path.mkdir(parents=True, exist_ok=True)
        elif m.isfile():
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with tf.extractfile(m) as src, target_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            target_path.chmod(0o755 if (m.mode & 0o111) else 0o644)
archive_path.unlink(missing_ok=True)
PY

python3 "$TMP_DIR/bundle/scripts/install.py" "$@"
