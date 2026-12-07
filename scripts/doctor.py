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

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import ensure_bazelisk
import prepare

DISTRO_CMD_PREFIX = {
    "arch": ["sudo", "pacman", "-S", "--needed"],
    "debian": ["sudo", "apt", "install"],
    "fedora": ["sudo", "dnf", "install"],
    "opensuse": ["sudo", "zypper", "install"],
}

DISTRO_NONINTERACTIVE_PREFIX = {
    "arch": ["sudo", "pacman", "-S", "--needed", "--noconfirm"],
    "debian": ["sudo", "apt", "install", "-y"],
    "fedora": ["sudo", "dnf", "install", "-y"],
    "opensuse": ["sudo", "zypper", "--non-interactive", "install"],
}

DISTRO_PACKAGES = {
    "arch": {
        "core": [
            "git",
            "python",
            "base-devel",
            "pkgconf",
            "fcitx5",
            "libutf8proc",
            "sqlite",
            "qt6-base",
            "qt6-tools",
            "cmake",
            "ninja",
        ],
        "candidate_ui": ["wayland", "pyside6", "python-gobject", "qt6-declarative"],
        "dictionary_gui": ["pyside6", "gtk3"],
        "latin": ["hunspell"],
    },
    "debian": {
        "core": [
            "git",
            "python3",
            "build-essential",
            "pkg-config",
            "libfcitx5core-dev",
            "libfcitx5utils-dev",
            "libfcitx5config-dev",
            "fcitx5-modules-dev",
            "fcitx5",
            "libutf8proc-dev",
            "libsqlite3-dev",
            "qt6-base-dev",
            "qt6-l10n-tools",
            "cmake",
            "ninja-build",
        ],
        "candidate_ui": [
            "libwayland-dev",
            "libwayland-bin",
            "python3-pyside6.qtquick",
            "python3-pyside6.qtwidgets",
            "python3-pyside6.qtdbus",
            "python3-gi",
            "qml6-module-qtquick-controls",
        ],
        "dictionary_gui": [
            "python3-pyside6.qtwidgets",
            "python3-pyside6.qtdbus",
            "libgtk-3-bin",
        ],
        "latin": ["libhunspell-dev"],
    },
    "fedora": {
        "core": [
            "git",
            "python3",
            "gcc-c++",
            "make",
            "pkgconf-pkg-config",
            "fcitx5",
            "fcitx5-devel",
            "utf8proc-devel",
            "sqlite-devel",
            "qt6-qtbase-devel",
            "qt6-qttools-devel",
            "cmake",
            "ninja-build",
        ],
        "candidate_ui": [
            "wayland-devel",
            "python3-pyside6",
            "python3-gobject",
            "qt6-qtdeclarative",
        ],
        "dictionary_gui": ["python3-pyside6", "gtk3"],
        "latin": ["hunspell-devel"],
    },
    "opensuse": {
        "core": [
            "git",
            "python3",
            "gcc-c++",
            "make",
            "pkgconf-pkg-config",
            "fcitx5",
            "fcitx5-devel",
            "utf8proc-devel",
            "sqlite3-devel",
            "qt6-base-devel",
            "qt6-tools-linguist",
            "cmake",
            "ninja",
        ],
        "candidate_ui": [
            "wayland-devel",
            "python3-pyside6",
            "python3-gobject",
            "qt6-declarative-imports",
        ],
        "dictionary_gui": ["python3-pyside6", "gtk3-tools"],
        "latin": ["hunspell-devel"],
    },
}

DISTRO_RUNTIME_PACKAGES = {
    "arch": {
        "core": ["python", "fcitx5", "libutf8proc", "sqlite", "qt6-base"],
        "candidate_ui": ["wayland", "pyside6", "python-gobject", "qt6-declarative"],
        "dictionary_gui": ["pyside6", "gtk3"],
        "latin": ["hunspell"],
    },
    "debian": {
        "core": [
            "python3",
            "fcitx5",
            "libutf8proc3",
            "libsqlite3-0",
            "libqt6widgets6",
            "libqt6dbus6",
            "libgomp1",
        ],
        "candidate_ui": [
            "libwayland-client0",
            "python3-pyside6.qtquick",
            "python3-pyside6.qtwidgets",
            "python3-pyside6.qtdbus",
            "python3-gi",
            "qml6-module-qtquick-controls",
        ],
        "dictionary_gui": [
            "python3-pyside6.qtwidgets",
            "python3-pyside6.qtdbus",
            "libgtk-3-bin",
        ],
        "latin": ["libhunspell-1.7-0"],
    },
    "fedora": {
        "core": [
            "python3",
            "fcitx5",
            "utf8proc",
            "sqlite-libs",
            "qt6-qtbase",
            "qt6-qtbase-gui",
            "libgomp",
        ],
        "candidate_ui": [
            "libwayland-client",
            "python3-pyside6",
            "python3-gobject",
            "qt6-qtdeclarative",
        ],
        "dictionary_gui": ["python3-pyside6", "gtk3"],
        "latin": ["hunspell"],
    },
    "opensuse": {
        "core": [
            "python3",
            "fcitx5",
            "libutf8proc3",
            "libsqlite3-0",
            "libQt6Widgets6",
            "libQt6DBus6",
            "libgomp1",
        ],
        "candidate_ui": [
            "libwayland-client0",
            "python3-pyside6",
            "python3-gobject",
            "qt6-declarative-imports",
        ],
        "dictionary_gui": ["python3-pyside6", "gtk3-tools"],
        "latin": ["libhunspell-1_7-0"],
    },
}


def detect_distro(os_release_text=None):
    """Return 'arch', 'debian', 'fedora', 'opensuse', or 'unknown' from os-release contents."""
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
    if any(t in ("debian", "ubuntu", "kubuntu", "neon", "linuxmint", "mint", "pop") for t in tokens):
        return "debian"
    if any(t in ("fedora", "rhel", "centos", "rocky", "almalinux") for t in tokens):
        return "fedora"
    if any(t in ("opensuse", "opensuse-tumbleweed", "opensuse-leap", "suse", "sles") for t in tokens):
        return "opensuse"
    return "unknown"


def _find_any_command(candidates):
    for candidate in candidates:
        if not candidate:
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _find_lrelease():
    try:
        return prepare.find_lrelease(which_fn=shutil.which)
    except RuntimeError:
        return None


def _apt_has_package(pkg):
    apt_cache = shutil.which("apt-cache")
    if not apt_cache:
        return False
    try:
        return (
            subprocess.run(
                [apt_cache, "show", pkg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            ).returncode
            == 0
        )
    except OSError:
        return False


def _natsc_venv_python():
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return data_home / "natsc/venv/bin/python3"


def _venv_python_module_exists(venv_python, module_name):
    venv_dir = venv_python.parent.parent
    if venv_dir.is_symlink() or venv_python.parent.is_symlink() or not venv_python.is_file():
        return False
    return (
        subprocess.run(
            [
                str(venv_python),
                "-c",
                f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({module_name!r}) else 1)",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )


def build_install_command(
    distro,
    groups,
    *,
    debian_apt_pyside6=True,
    runtime_only=False,
    debian_qt6_t64=False,
    non_interactive=False,
):
    """Return a single deduplicated distro package install command list, or None."""
    table = DISTRO_RUNTIME_PACKAGES if runtime_only else DISTRO_PACKAGES
    if distro not in table or not groups:
        return None
    t64_map = {"libqt6widgets6": "libqt6widgets6t64", "libqt6dbus6": "libqt6dbus6t64"}
    packages = []
    seen = set()
    for group in groups:
        for pkg in table[distro].get(group, ()):
            if distro == "debian" and not debian_apt_pyside6 and pkg.startswith("python3-pyside6."):
                continue
            if distro == "debian" and debian_qt6_t64:
                pkg = t64_map.get(pkg, pkg)
            if pkg not in seen:
                seen.add(pkg)
                packages.append(pkg)
    if (
        distro == "debian"
        and not debian_apt_pyside6
        and any(g in ("candidate_ui", "dictionary_gui") for g in groups)
        and "python3-venv" not in seen
    ):
        packages.append("python3-venv")
    if not packages:
        return None
    prefix = DISTRO_NONINTERACTIVE_PREFIX[distro] if non_interactive else DISTRO_CMD_PREFIX[distro]
    return [*prefix, *packages]


def _list_shared_libraries():
    ldconfig = shutil.which("ldconfig") or next(
        (cand for cand in ("/sbin/ldconfig", "/usr/sbin/ldconfig") if os.access(cand, os.X_OK)),
        None,
    )
    names = set()
    if ldconfig:
        res = subprocess.run(
            [ldconfig, "-p"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                stripped = line.strip()
                if " => " in stripped:
                    names.add(stripped.split(" ", 1)[0])
    if not names:
        for libdir in (
            Path("/usr/lib"),
            Path("/usr/lib64"),
            Path("/usr/lib/x86_64-linux-gnu"),
            Path("/lib"),
            Path("/lib64"),
            Path("/lib/x86_64-linux-gnu"),
        ):
            if libdir.is_dir():
                for entry in libdir.glob("*.so*"):
                    names.add(entry.name)
    return names


def _shared_library_exists(soname_prefix, cached_libs=None):
    libs = _list_shared_libraries() if cached_libs is None else cached_libs
    return any(name == soname_prefix or name.startswith(soname_prefix) for name in libs)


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


def check_all(require_candidate_ui=True, require_latin=False, runtime_only=False, non_interactive=False):
    """Run dependency checks and return a structured report dictionary."""
    distro = detect_distro()
    cxx_env = os.environ.get("CXX")
    bazelisk_env = os.environ.get("BAZELISK")

    core_items = [
        _item(
            "python>=3.11",
            "runtime",
            sys.version_info >= (3, 11),
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            True,
        ),
    ]
    cached_libs = _list_shared_libraries() if runtime_only else None
    if runtime_only:
        fcitx5_path = _find_any_command(["fcitx5"])
        core_items.append(_item("fcitx5", "command", fcitx5_path is not None, fcitx5_path or "not found", True))
        for soname in (
            "libFcitx5Core.so.7",
            "libFcitx5Config.so.6",
            "libFcitx5Utils.so.2",
            "libutf8proc.so",
            "libsqlite3.so.0",
            "libQt6Core.so.6",
            "libQt6Gui.so.6",
            "libQt6Widgets.so.6",
            "libQt6DBus.so.6",
            "libgomp.so.1",
        ):
            found = _shared_library_exists(soname, cached_libs)
            core_items.append(_item(soname, "shared-lib", found, "found" if found else "missing", True))
    else:
        command_groups = [
            ("git", ["git"]),
            ("c++-compiler", [cxx_env] if cxx_env else ["c++", "g++", "clang++"]),
            ("make", ["make"]),
            ("pkg-config", ["pkg-config"]),
            ("cmake", ["cmake"]),
            ("ninja", ["ninja"]),
        ]
        for label, candidates in command_groups:
            path = _find_any_command(candidates)
            core_items.append(_item(label, "command", path is not None, path or "not found", True))

        bazelisk_path, bazelisk_override = ensure_bazelisk.find_bazelisk(which_fn=shutil.which)
        if bazelisk_path is not None:
            core_items.append(_item("bazelisk", "command", True, bazelisk_path, True))
        elif bazelisk_override:
            core_items.append(_item("bazelisk", "command", False, f"not found ({bazelisk_env})", True))
        elif ensure_bazelisk.arch_spec() is not None:
            core_items.append(
                _item(
                    "bazelisk",
                    "command",
                    True,
                    f"auto-download on build ({ensure_bazelisk.VERSION})",
                    False,
                )
            )
        else:
            core_items.append(
                _item(
                    "bazelisk",
                    "command",
                    False,
                    "not found (unsupported arch for auto-download)",
                    True,
                )
            )

        lrelease_path = _find_lrelease()
        core_items.append(_item("lrelease", "command", lrelease_path is not None, lrelease_path or "not found", True))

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

    debian_apt_pyside6 = True if distro != "debian" else _apt_has_package("python3-pyside6.qtquick")
    debian_qt6_t64 = (
        distro == "debian"
        and runtime_only
        and not _apt_has_package("libqt6widgets6")
        and _apt_has_package("libqt6widgets6t64")
    )
    venv_python = _natsc_venv_python()
    needs_pyside6_venv = False

    def check_pyside6_module(mod, required):
        nonlocal needs_pyside6_venv
        if _python_module_exists(mod):
            return _item(mod, "python-module", True, "found", required)
        if _venv_python_module_exists(venv_python, mod):
            return _item(mod, "python-module", True, f"venv ({venv_python})", required)
        if distro == "debian" and not debian_apt_pyside6:
            needs_pyside6_venv = True
            return _item(
                mod,
                "python-module",
                True,
                "auto-install into ~/.local/share/natsc/venv",
                False,
            )
        return _item(mod, "python-module", False, "missing", required)

    gi_ok = _python_module_exists("gi")
    if runtime_only:
        wayland_runtime = _shared_library_exists("libwayland-client.so.0", cached_libs)
        candidate_items = [
            _item(
                "libwayland-client.so.0",
                "shared-lib",
                wayland_runtime,
                "found" if wayland_runtime else "missing",
                require_candidate_ui,
            ),
            *(check_pyside6_module(mod, require_candidate_ui) for mod in ("PySide6", "PySide6.QtQuick", "PySide6.QtWidgets")),
            _item("gi", "python-module", gi_ok, "found" if gi_ok else "missing", require_candidate_ui),
        ]
    else:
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
            *(check_pyside6_module(mod, require_candidate_ui) for mod in ("PySide6", "PySide6.QtQuick", "PySide6.QtWidgets")),
            _item("gi", "python-module", gi_ok, "found" if gi_ok else "missing", require_candidate_ui),
        ]

    gtk_launch = _find_any_command(["gtk-launch"])
    dict_items = [
        *(check_pyside6_module(mod, False) for mod in ("PySide6", "PySide6.QtWidgets", "PySide6.QtDBus")),
        _item("gtk-launch", "command", gtk_launch is not None, gtk_launch or "not found", False),
    ]

    if distro == "debian" and not debian_apt_pyside6:
        ensurepip_ok = _python_module_exists("ensurepip")
        candidate_items.append(
            _item(
                "python3-venv",
                "python-module",
                ensurepip_ok,
                "found" if ensurepip_ok else "missing",
                require_candidate_ui,
            )
        )
        dict_items.append(
            _item(
                "python3-venv",
                "python-module",
                ensurepip_ok,
                "found" if ensurepip_ok else "missing",
                False,
            )
        )

    if runtime_only:
        hunspell_ok = _shared_library_exists("libhunspell-", cached_libs)
        latin_items = [
            _item("libhunspell", "shared-lib", hunspell_ok, "found" if hunspell_ok else "missing", require_latin),
        ]
    else:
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
    missing_groups = []
    if any(not item["ok"] for item in core_items):
        missing_groups.append("core")
    if require_candidate_ui and any(not item["ok"] for item in candidate_items):
        missing_groups.append("candidate_ui")
    if require_latin and any(not item["ok"] for item in latin_items):
        missing_groups.append("latin")
    if any(not item["ok"] for item in dict_items):
        missing_groups.append("dictionary_gui")

    return {
        "ok": len(missing_required) == 0,
        "distro": distro,
        "runtime_only": bool(runtime_only),
        "groups": groups,
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "missing_groups": missing_groups,
        "needs_pyside6_venv": needs_pyside6_venv,
        "install_command": build_install_command(
            distro,
            missing_groups,
            debian_apt_pyside6=debian_apt_pyside6,
            runtime_only=runtime_only,
            debian_qt6_t64=debian_qt6_t64,
            non_interactive=non_interactive,
        ),
        "hints": _build_hints(
            distro,
            missing_groups,
            debian_apt_pyside6=debian_apt_pyside6,
            runtime_only=runtime_only,
            debian_qt6_t64=debian_qt6_t64,
            non_interactive=non_interactive,
        ),
    }


def _build_hints(
    distro,
    missing_groups,
    *,
    debian_apt_pyside6=True,
    runtime_only=False,
    debian_qt6_t64=False,
    non_interactive=False,
):
    if not missing_groups:
        return {}
    table = DISTRO_RUNTIME_PACKAGES if runtime_only else DISTRO_PACKAGES
    targets = [distro] if distro in table else ["arch", "debian", "fedora", "opensuse"]
    hints = {}
    for name in targets:
        cmd = build_install_command(
            name,
            missing_groups,
            debian_apt_pyside6=(debian_apt_pyside6 if name == "debian" and distro == "debian" else True),
            runtime_only=runtime_only,
            debian_qt6_t64=(debian_qt6_t64 if name == "debian" and distro == "debian" else False),
            non_interactive=non_interactive,
        )
        if cmd:
            hints[name] = [" ".join(cmd)]
    return hints


def format_report(report):
    mode = "ランタイムのみ" if report.get("runtime_only") else "ビルド＋ランタイム"
    lines = [f"Natsc 依存チェック (distro: {report['distro']}, mode: {mode})"]
    labels = {
        "core": "基本依存",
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
            lines.append(f"  {mark} {item['name']:24s} ({item['detail']})")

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
    parser.add_argument(
        "--runtime-only",
        action="store_true",
        help="Check runtime dependencies only (for prebuilt binary installs)",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Include non-interactive package manager flags in install_command and hints",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args(argv)
    report = check_all(
        require_candidate_ui=not args.no_candidate_ui,
        require_latin=args.latin,
        runtime_only=args.runtime_only,
        non_interactive=args.non_interactive,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
