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

if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
  PY_VER="$(python3 --version 2>&1 || true)"
  printf '%s\n' "[エラー] Python 3.11 以降が必要です（現在: ${PY_VER:-unknown}）。" >&2
  exit 1
fi

SCRIPT_DIR=""
case "$0" in
  */*)
    SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || true)"
    ;;
esac

if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/scripts/install.py" ]; then
  exec python3 "$SCRIPT_DIR/scripts/install.py" "$@"
fi

# Standalone execution (e.g. curl ... | sh): inspect flags before downloading bundle.
BOOTSTRAP_REPO="${NATSC_REPO:-kw4r3n/natsc}"
BOOTSTRAP_VERSION="${NATSC_VERSION:-latest}"
BOOTSTRAP_FROM_SOURCE=0
BOOTSTRAP_HELP=0
BOOTSTRAP_UNINSTALL=0
BOOTSTRAP_EXPECT=""
for arg in "$@"; do
  if [ -n "$BOOTSTRAP_EXPECT" ]; then
    case "$BOOTSTRAP_EXPECT" in
      release-version) BOOTSTRAP_VERSION="$arg" ;;
      release-repo) BOOTSTRAP_REPO="$arg" ;;
    esac
    BOOTSTRAP_EXPECT=""
    continue
  fi
  case "$arg" in
    -h|--help)
      BOOTSTRAP_HELP=1
      ;;
    --from-source)
      BOOTSTRAP_FROM_SOURCE=1
      ;;
    --release-version)
      BOOTSTRAP_EXPECT="release-version"
      ;;
    --release-version=*)
      BOOTSTRAP_VERSION="${arg#*=}"
      ;;
    --release-repo)
      BOOTSTRAP_EXPECT="release-repo"
      ;;
    --release-repo=*)
      BOOTSTRAP_REPO="${arg#*=}"
      ;;
    --systemd-dir)
      BOOTSTRAP_EXPECT="systemd-dir"
      ;;
    --prebuilt-file)
      BOOTSTRAP_EXPECT="prebuilt-file"
      ;;
    --systemd-dir=*|--prebuilt-file=*)
      ;;
    uninstall)
      BOOTSTRAP_UNINSTALL=1
      ;;
  esac
done

if [ -n "$BOOTSTRAP_EXPECT" ]; then
  printf '%s\n' "[エラー] --${BOOTSTRAP_EXPECT} に値が指定されていません。" >&2
  exit 2
fi

if [ "$BOOTSTRAP_HELP" -eq 1 ]; then
  cat <<EOF
Usage: install.sh [update] [options]

Standalone bootstrap downloads and verifies the prebuilt Natsc release bundle
for this Linux distribution, then runs scripts/install.py with all options.

Subcommands:
  update                  Update an existing install keeping previous options

Common options:
  --with-latin            Also install Natsc Latin
  --with-themes           Also install Natsc Light/Dark Classic UI themes
  --systemd-dir DIR       Write systemd user units to DIR (e.g. dotfiles dir)
  --no-candidate-ui       Skip Qt Quick candidate panel
  --release-version TAG   Download a specific GitHub Release tag (default: latest)
  -y, --yes               Accept dependency installation prompts automatically
  --dry-run               Show planned actions without modifying files
  -h, --help              Show this help message and exit

Source build / uninstall from a repository checkout:
  git clone https://github.com/${BOOTSTRAP_REPO}.git && cd natsc
  ./install.sh --from-source
  ./install.sh uninstall
EOF
  exit 0
fi

if [ "$BOOTSTRAP_FROM_SOURCE" -eq 1 ]; then
  printf '%s\n' "[エラー] スタンドアロン実行では --from-source は使用できません。" >&2
  printf '%s\n' "ソースからビルドする場合は次を実行してください:" >&2
  printf '%s\n' "  git clone https://github.com/${BOOTSTRAP_REPO}.git && cd natsc && ./install.sh --from-source" >&2
  exit 1
fi

if [ "$BOOTSTRAP_UNINSTALL" -eq 1 ]; then
  printf '%s\n' "[エラー] スタンドアロン実行では巨大バンドルの再ダウンロードを避けるため uninstall を直接実行しません。" >&2
  printf '%s\n' "クローン済みリポジトリから ./install.sh uninstall を実行するか、次を実行してください:" >&2
  printf '%s\n' "  git clone --depth=1 https://github.com/${BOOTSTRAP_REPO}.git && cd natsc && ./install.sh uninstall" >&2
  exit 1
fi

# Download & verify prebuilt bundle.
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/natsc-bootstrap.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT INT TERM

NATSC_TMP_DIR="$TMP_DIR" NATSC_REPO="$BOOTSTRAP_REPO" NATSC_VERSION="$BOOTSTRAP_VERSION" python3 - <<'PY'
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
base_root = os.environ.get("NATSC_RELEASE_BASE_URL", f"https://github.com/{repo}/releases").rstrip("/")
base = (
    f"{base_root}/latest/download"
    if version == "latest"
    else f"{base_root}/download/{version}"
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
if not expected or len(expected) != 64 or not all(c in "0123456789abcdef" for c in expected):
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
        else:
            raise RuntimeError(f"Unsupported tar member: {m.name}")
archive_path.unlink(missing_ok=True)
PY

if [ ! -t 0 ] && [ -t 1 ] && [ -r /dev/tty ]; then
  python3 "$TMP_DIR/bundle/scripts/install.py" "$@" </dev/tty
else
  python3 "$TMP_DIR/bundle/scripts/install.py" "$@"
fi
