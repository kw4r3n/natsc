#!/usr/bin/env sh
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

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

exec python3 "$ROOT/scripts/install.py" "$@"
