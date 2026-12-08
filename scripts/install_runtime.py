#!/usr/bin/env python3
"""Copy the CPU inference runtime out of the source tree and write its user unit."""

import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile

from download_model import MODEL, SHA256, digest

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = MODEL.relative_to(ROOT)
FILES = {
    "scripts/run_local.py": "scripts/run_local.py",
    "scripts/natsc_dictionary_gui.py": "scripts/natsc_dictionary_gui.py",
    "overlay/src/natsc_settings/appearance.qss": "overlay/src/natsc_settings/appearance.qss",
    "scripts/download_model.py": "scripts/download_model.py",
    "build/runtime/bin/llama-server": "build/runtime/bin/llama-server",
    "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer":
        "build/mozkey/src/bazel-bin/zenz_scorer/natsc_scorer",
    "build/mozkey/src/bazel-bin/natsc_dictionary/natsc_dictionary": "bin/natsc_dictionary",
    "build/mozkey/src/bazel-bin/unix/fcitx5/natsc.so": "lib/natsc.so",
    "build/mozkey/src/bazel-bin/natsc_settings/natsc_settings": "bin/natsc_settings",
    str(MODEL_PATH): str(MODEL_PATH),
}


def desktop_argument(path):
    return '"' + str(path).replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("`", "\\\\`").replace("$", "\\\\$").replace("%", "%%") + '"'


def systemd_argument(path):
    # ExecStart has its own quoting, environment expansion, and %-specifiers.
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def atomic_write(path, data, mode=None):
    if mode is None:
        mode = 0o755 if Path(path).suffix == ".so" else 0o644
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        file.write(data)
    try:
        pending.chmod(mode)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def install(data_home, config_home, gui_python=None, source_root=None, model_path=None, systemd_dir=None):
    unit_dir = (config_home / "systemd/user") if systemd_dir is None else Path(systemd_dir)
    if not data_home.is_absolute() or not config_home.is_absolute() or not unit_dir.is_absolute():
        raise ValueError("XDG_DATA_HOME, XDG_CONFIG_HOME, and systemd_dir must be absolute paths")
    for path in (data_home, config_home, unit_dir):
        text = str(path)
        if any(character in text for character in "\n\r\0"):
            raise ValueError("Path cannot contain newline or NUL characters")
        text.encode("utf-8")
    service_python = Path(sys.executable)
    if not service_python.is_absolute() or any(character in str(service_python) for character in "\n\r\0"):
        raise ValueError("sys.executable must be an absolute path without newlines or NUL characters")
    gui_python_path = Path(gui_python if gui_python is not None else sys.executable)
    if not gui_python_path.is_absolute() or any(character in str(gui_python_path) for character in "\n\r\0"):
        raise ValueError("gui_python must be an absolute path without newlines or NUL characters")
    runtime = data_home / "natsc/runtime"
    script = str(runtime / "scripts/run_local.py")
    if any(character in script for character in "\n\r\0"):
        raise ValueError("Runtime path cannot contain newline or NUL characters")
    src_root = Path(source_root) if source_root is not None else ROOT
    model_override = Path(model_path) if model_path is not None else None
    source_paths = {}
    for source in FILES:
        candidate = model_override if (source == str(MODEL_PATH) and model_override is not None) else (src_root / source)
        if not candidate.is_file():
            raise RuntimeError(f"Missing {candidate}; run make build runtime model first")
        source_paths[source] = candidate
    argument = systemd_argument(script)
    python_exec = (
        str(service_python)
        if not any(ch in str(service_python) for ch in ' \t\'"%$\\')
        else systemd_argument(service_python)
    )
    unit = (
        "[Unit]\nDescription=Natsc local AI conversion\nPartOf=graphical-session.target\n\n"
        f"[Service]\nType=simple\nExecStart={python_exec} {argument}\n"
        "Restart=on-failure\nRestartSec=3\nUMask=0077\n\n"
        "[Install]\nWantedBy=graphical-session.target\n"
    )
    gui_script = str(runtime / "scripts/natsc_dictionary_gui.py")
    # Desktop Exec escaping has a general string layer and a quoted argument layer.
    gui_argument = desktop_argument(gui_script)
    if str(gui_python_path) == "/usr/bin/python3":
        gui_exec = f"Exec=/usr/bin/python3 {gui_argument}"
    else:
        gui_exec = (
            f"Exec=/bin/sh -c {desktop_argument('exec \"$1\" \"$2\"')} _ "
            f"{desktop_argument(gui_python_path)} {gui_argument}"
        )
    desktop_bytes = (
        "[Desktop Entry]\nType=Application\nName=Natsc User Dictionary\n"
        "Name[ja]=Natsc ユーザー辞書\nComment=Edit your Natsc Japanese dictionary\n"
        "Comment[ja]=Natsc のユーザー辞書を編集\n"
        f"{gui_exec}\nIcon=accessories-dictionary\n"
        "Terminal=false\nCategories=Settings;Utility;\n"
    ).encode()
    desktop_path = data_home / "applications/natsc-dictionary.desktop"
    settings_path = data_home / "applications/natsc-settings.desktop"
    settings_bytes = (
        "[Desktop Entry]\nType=Application\nName=Natsc Settings\nName[ja]=Natsc 設定\n"
        f"Exec=/bin/sh -c {desktop_argument('exec \"$1\"')} _ {desktop_argument(runtime / 'bin/natsc_settings')}\nIcon=natsc\n"
        "Terminal=false\nCategories=Settings;Utility;\n"
    ).encode()
    unit_path = unit_dir / "natsc-inference.service"
    unit_hash_path = runtime / "unit.sha256"
    backup_unit = unit_path.with_suffix(".service.bak")
    for path in (unit_path, unit_hash_path, desktop_path, settings_path, backup_unit):
        if path.is_symlink():
            raise RuntimeError(f"Preserving symlink: {path}")
    legacy_units = {
        unit.replace(
            f"ExecStart={python_exec} {argument}",
            f"WorkingDirectory={ROOT}\nExecStart={legacy_py} {ROOT / 'scripts/run_local.py'}",
        ).encode()
        for legacy_py in ("/usr/bin/python3", python_exec)
    }
    unit_bytes = unit.encode()
    existing_unit = unit_path.read_bytes() if unit_path.exists() else None
    managed_unit_hash = unit_hash_path.read_text(encoding="utf-8").strip() if unit_hash_path.is_file() else None
    matches_managed = (
        existing_unit is not None
        and managed_unit_hash is not None
        and hashlib.sha256(existing_unit).hexdigest() == managed_unit_hash
    )
    if (
        existing_unit is not None
        and existing_unit != unit_bytes
        and existing_unit not in legacy_units
        and not matches_managed
    ):
        raise RuntimeError(f"Preserving customized service: {unit_path}; update its ExecStart manually")
    unit_hash_bytes = (hashlib.sha256(unit_bytes).hexdigest() + "\n").encode()
    metadata = {
        unit_path: unit_bytes,
        unit_hash_path: unit_hash_bytes,
        desktop_path: desktop_bytes,
        settings_path: settings_bytes,
    }
    data_home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".natsc-install-", dir=data_home) as temporary:
        staging = Path(temporary)
        for source, target in FILES.items():
            pending = staging / target
            pending.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_paths[source], pending)
        if digest(staging / MODEL_PATH) != SHA256:
            raise RuntimeError("Model checksum mismatch; installed runtime preserved")
        backups = {}
        for target in FILES.values():
            destination = runtime / target
            backup = staging / "previous" / target
            if destination.exists() or destination.is_symlink():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destination, backup, follow_symlinks=False)
                backups[target] = backup
        for path in metadata:
            path.parent.mkdir(parents=True, exist_ok=True)
        if existing_unit is not None and existing_unit in legacy_units:
            if not backup_unit.exists() and not backup_unit.is_symlink():
                shutil.copy2(unit_path, backup_unit)
        previous_metadata = {path: path.read_bytes() if path.exists() else None for path in metadata}
        published_metadata = []
        published = []
        try:
            for target in FILES.values():
                destination = runtime / target
                destination.parent.mkdir(parents=True, exist_ok=True)
                (staging / target).replace(destination)
                published.append(target)
            for path, contents in metadata.items():
                atomic_write(path, contents)
                published_metadata.append(path)
        except BaseException:
            for path in reversed(published_metadata):
                if previous_metadata[path] is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, previous_metadata[path])
            for target in reversed(published):
                destination = runtime / target
                if target in backups:
                    backups[target].replace(destination)
                else:
                    destination.unlink()
            raise
    return runtime, unit_path


if __name__ == "__main__":
    runtime, unit = install(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"),
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"),
    )
    print(f"Installed CPU runtime: {runtime}\nUser service: {unit}")
    print("Apply with: systemctl --user daemon-reload && systemctl --user restart natsc-inference.service")
