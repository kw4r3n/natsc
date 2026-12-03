#!/usr/bin/env python3
"""Check build and runtime dependencies for Natsc and suggest distro packages."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

DISTRO_HINTS = {
    "arch": {
        "core": (
            "sudo pacman -S --needed git python base-devel pkgconf fcitx5 "
            "utf8proc sqlite qt6-base qt6-tools bazelisk cmake ninja"
        ),
        "candidate_ui": (
            "sudo pacman -S --needed wayland pyside6 python-gobject qt6-declarative"
        ),
        "dictionary_gui": "sudo pacman -S --needed pyside6 gtk3",
        "latin": "sudo pacman -S --needed hunspell",
    },
    "debian": {
        "core": (
            "sudo apt install git python3 build-essential pkg-config "
            "libfcitx5core-dev libfcitx5utils-dev libfcitx5config-dev "
            "libutf8proc-dev libsqlite3-dev qt6-base-dev qt6-l10n-tools "
            "cmake ninja-build\n"
            "# bazelisk は別途インストールしてください (https://github.com/bazelbuild/bazelisk)"
        ),
        "candidate_ui": (
            "sudo apt install libwayland-dev wayland-scanner "
            "python3-pyside6.qtquick python3-gi qml6-module-qtquick-controls"
        ),
        "dictionary_gui": "sudo apt install python3-pyside6.qtwidgets libgtk-3-bin",
        "latin": "sudo apt install libhunspell-dev",
    },
    "fedora": {
        "core": (
            "sudo dnf install git python3 gcc-c++ make pkgconf-pkg-config "
            "fcitx5-devel utf8proc-devel sqlite-devel qt6-qtbase-devel "
            "qt6-qttools-devel cmake ninja-build\n"
            "# bazelisk は別途インストールしてください (https://github.com/bazelbuild/bazelisk)"
        ),
        "candidate_ui": (
            "sudo dnf install wayland-devel python3-pyside6 python3-gobject "
            "qt6-qtdeclarative"
        ),
        "dictionary_gui": "sudo dnf install python3-pyside6 gtk3",
        "latin": "sudo dnf install hunspell-devel",
    },
}


def detect_distro(os_release_text=None):
    """Return 'arch', 'debian', 'fedora', or 'unknown' from os-release contents."""
    if os_release_text is None:
        path = Path("/etc/os-release")
        if not path.is_file():
            return "unknown"
        os_release_text = path.read_text(encoding="utf-8", errors="replace")
    fields = {}
    for line in os_release_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        fields[key.strip()] = val.strip().strip('"').strip("'").lower()
    tokens = []
    for key in ("ID", "ID_LIKE"):
        tokens.extend(fields.get(key, "").split())
    if any(t in ("arch", "cachyos", "manjaro", "endeavouros") for t in tokens):
        return "arch"
    if any(t in ("debian", "ubuntu", "linuxmint", "pop") for t in tokens):
        return "debian"
    if any(t in ("fedora", "rhel", "centos", "rocky", "almalinux") for t in tokens):
        return "fedora"
    return "unknown"


def _find_any_command(candidates):
    for candidate in candidates:
        if not candidate:
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _pkg_config_exists(pkg):
    if not shutil.which("pkg-config"):
        return False
    return (
        subprocess.run(
            ["pkg-config", "--exists", pkg],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )


def _python_module_exists(module_name):
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _item(name, kind, ok, detail, required):
    return {
        "name": name,
        "kind": kind,
        "ok": bool(ok),
        "detail": detail,
        "required": bool(required),
    }


def check_all(require_candidate_ui=True, require_latin=False):
    """Run dependency checks and return a structured report dictionary."""
    distro = detect_distro()
    cxx_env = os.environ.get("CXX")
    bazelisk_env = os.environ.get("BAZELISK")
    lrelease_env = os.environ.get("LRELEASE")

    core_items = [
        _item(
            "python>=3.11",
            "runtime",
            sys.version_info >= (3, 11),
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            True,
        ),
    ]
    command_groups = [
        ("git", ["git"]),
        ("c++-compiler", [cxx_env] if cxx_env else ["c++", "g++", "clang++"]),
        ("make", ["make"]),
        ("pkg-config", ["pkg-config"]),
        ("bazelisk", [bazelisk_env] if bazelisk_env else ["bazelisk"]),
        ("cmake", ["cmake"]),
        ("ninja", ["ninja"]),
        ("lrelease", [lrelease_env] if lrelease_env else ["lrelease6", "lrelease-qt6", "lrelease"]),
    ]
    for label, candidates in command_groups:
        path = _find_any_command(candidates)
        core_items.append(_item(label, "command", path is not None, path or "not found", True))

    for pkg in (
        "Fcitx5Core",
        "Fcitx5Module",
        "libutf8proc",
        "sqlite3",
        "Qt6Core",
        "Qt6Gui",
        "Qt6Widgets",
        "Qt6DBus",
    ):
        found = _pkg_config_exists(pkg)
        core_items.append(_item(pkg, "pkg-config", found, "found" if found else "missing", True))

    wayland_scanner = _find_any_command(["wayland-scanner"])
    wayland_client = _pkg_config_exists("wayland-client")
    candidate_items = [
        _item(
            "wayland-scanner",
            "command",
            wayland_scanner is not None,
            wayland_scanner or "not found",
            require_candidate_ui,
        ),
        _item(
            "wayland-client",
            "pkg-config",
            wayland_client,
            "found" if wayland_client else "missing",
            require_candidate_ui,
        ),
    ]
    for mod in ("PySide6", "PySide6.QtQuick", "gi"):
        found = _python_module_exists(mod)
        candidate_items.append(
            _item(mod, "python-module", found, "found" if found else "missing", require_candidate_ui)
        )

    gtk_launch = _find_any_command(["gtk-launch"])
    pyside6_ok = _python_module_exists("PySide6")
    dict_items = [
        _item("PySide6", "python-module", pyside6_ok, "found" if pyside6_ok else "missing", False),
        _item("gtk-launch", "command", gtk_launch is not None, gtk_launch or "not found", False),
    ]

    hunspell_ok = _pkg_config_exists("hunspell")
    latin_items = [
        _item("hunspell", "pkg-config", hunspell_ok, "found" if hunspell_ok else "missing", require_latin),
    ]

    runtime_items = []
    for cmd in ("fcitx5", "systemctl"):
        path = _find_any_command([cmd])
        runtime_items.append(_item(cmd, "command", path is not None, path or "not found", False))

    groups = {
        "core": core_items,
        "candidate_ui": candidate_items,
        "dictionary_gui": dict_items,
        "latin": latin_items,
        "runtime": runtime_items,
    }
    missing_required = [
        item for items in groups.values() for item in items if item["required"] and not item["ok"]
    ]
    missing_optional = [
        item for items in groups.values() for item in items if not item["required"] and not item["ok"]
    ]
    missing_groups = [
        group_name
        for group_name, items in groups.items()
        if any(not item["ok"] for item in items) and group_name in DISTRO_HINTS["arch"]
    ]
    return {
        "ok": len(missing_required) == 0,
        "distro": distro,
        "groups": groups,
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "hints": _build_hints(distro, missing_groups),
    }


def _build_hints(distro, missing_groups):
    if not missing_groups:
        return {}
    targets = [distro] if distro in DISTRO_HINTS else ["arch", "debian", "fedora"]
    return {
        name: [DISTRO_HINTS[name][group] for group in missing_groups]
        for name in targets
    }


def format_report(report):
    lines = [f"Natsc 依存チェック (distro: {report['distro']})"]
    labels = {
        "core": "基本ビルド",
        "candidate_ui": "Qt Quick 候補パネル",
        "dictionary_gui": "ユーザー辞書 GUI（任意）",
        "latin": "外国語補完 Natsc Latin",
        "runtime": "実行環境（参考）",
    }
    for group_name, items in report["groups"].items():
        lines.append(f"\n[{labels.get(group_name, group_name)}]")
        for item in items:
            if item["ok"]:
                mark = "OK  "
            elif item["required"]:
                mark = "NG  "
            else:
                mark = "SKIP"
            lines.append(f"  {mark} {item['name']:18s} ({item['detail']})")

    if report["hints"]:
        lines.append("\n不足している依存の導入例:")
        for distro_name, cmds in report["hints"].items():
            lines.append(f"  [{distro_name}]")
            for cmd in cmds:
                for sub in cmd.splitlines():
                    lines.append(f"    {sub}")

    lines.append(
        "\n判定: OK（ビルド・導入可能です）"
        if report["ok"]
        else "\n判定: NG（必須の依存関係が不足しています）"
    )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check Natsc build and runtime dependencies.")
    parser.add_argument("--latin", action="store_true", help="Require Natsc Latin dependencies (hunspell)")
    parser.add_argument(
        "--no-candidate-ui",
        action="store_true",
        help="Treat Qt Quick candidate panel dependencies as optional",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args(argv)
    report = check_all(
        require_candidate_ui=not args.no_candidate_ui,
        require_latin=args.latin,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
