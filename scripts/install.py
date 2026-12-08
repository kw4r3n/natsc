#!/usr/bin/env python3
"""Unified user-local installer and uninstaller for Natsc."""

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
import time

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import doctor
import download_model
import ensure_bazelisk
import install_candidate_ui
import install_runtime
import prebuilt
import prepare

ROOT = SCRIPT_DIR.parent
ICON_NAMES = ("natsc", "natsc-latin")
ICON_SIZES = (16, 32, 48, 128, 256)
LATIN_LANGS = ("en", "fr", "de", "hu")
PYSIDE6_SPEC = "PySide6-Essentials>=6.7,<6.13"
INSTALL_STATE_NAME = "natsc/install-state.json"


def _resolve_systemd_dir(systemd_dir, config_home):
    unit_dir = (config_home / "systemd/user") if systemd_dir is None else Path(systemd_dir).expanduser()
    validate_path(unit_dir, "systemd_dir")
    return unit_dir


def load_install_state(data_home):
    state_path = data_home / INSTALL_STATE_NAME
    if state_path.is_symlink():
        raise RuntimeError(f"Preserving symlink: {state_path}")
    if not state_path.is_file():
        return {}
    try:
        loaded = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def infer_installed_options(data_home, config_home):
    runtime_installed = (data_home / "natsc/runtime").is_dir()
    return {
        "with_latin": (data_home / "natsc/latin/natsclatin.so").is_file(),
        "with_themes": (data_home / "fcitx5/themes/natsc-dark").is_dir(),
        "with_candidate_ui": (data_home / "natsc/candidate-ui").is_dir() if runtime_installed else True,
        "with_icons": (data_home / "icons/hicolor/scalable/apps/natsc.svg").is_file() if runtime_installed else True,
        "systemd_dir": str(config_home / "systemd/user"),
    }


def save_install_state(data_home, state):
    state_path = data_home / INSTALL_STATE_NAME
    if state_path.is_symlink():
        raise RuntimeError(f"Preserving symlink: {state_path}")
    install_runtime.atomic_write(
        state_path,
        (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        mode=0o644,
    )


def _default_python_executable():
    if sys.prefix != sys.base_prefix:
        base_py = Path(sys.base_prefix) / "bin" / "python3"
        if base_py.is_file() and os.access(base_py, os.X_OK):
            return str(base_py)
        return shutil.which("python3") or sys.executable
    return sys.executable or shutil.which("python3") or "/usr/bin/python3"


def resolve_xdg_paths(environ=None):
    """Resolve and validate XDG_DATA_HOME, XDG_CONFIG_HOME, and XDG_STATE_HOME."""
    env = os.environ if environ is None else environ
    data_raw = env.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    config_raw = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    state_raw = env.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    paths = (Path(data_raw), Path(config_raw), Path(state_raw))
    for path in paths:
        validate_path(path, "XDG path")
    return paths


def validate_path(path, label="Path"):
    text = str(path)
    if not path.is_absolute() or any(ch in text for ch in "\n\r\0"):
        raise ValueError(f"{label} must be absolute and contain no newlines or NUL: {text!r}")


def atomic_write_mode(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        pending = Path(handle.name)
        handle.write(data)
    try:
        pending.chmod(mode)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def publish_files(files, state_home, backup_prefix="natsc"):
    """Atomically write {path: (bytes, mode)} with backup manifest and rollback."""
    previous = {}
    for path in files:
        if path.is_symlink():
            raise RuntimeError(f"Preserving symlink: {path}")
        previous[path] = (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None

    backup_dir = (
        state_home
        / "natsc/backups"
        / f"{backup_prefix}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
    )
    backup_dir.mkdir(parents=True, mode=0o700)
    manifest = []
    for index, (path, (data, _mode)) in enumerate(files.items()):
        old_entry = previous[path]
        old_bytes = old_entry[0] if old_entry is not None else None
        if old_bytes is not None:
            (backup_dir / str(index)).write_bytes(old_bytes)
        manifest.append(
            {
                "path": str(path),
                "backup": str(index) if old_bytes is not None else None,
                "before_sha256": hashlib.sha256(old_bytes).hexdigest() if old_bytes is not None else None,
                "after_sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    published = []
    try:
        for path, (data, mode) in files.items():
            atomic_write_mode(path, data, mode)
            published.append(path)
    except BaseException:
        for path in reversed(published):
            old_entry = previous[path]
            if old_entry is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write_mode(path, old_entry[0], old_entry[1])
        raise
    return backup_dir


def _rewrite_addon_library(template_path, library_target):
    text = template_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    replaced = 0
    out = []
    for line in lines:
        stripped = line.rstrip("\r\n")
        if stripped == f"Library={template_path.stem}" or (
            template_path.name == "natsc-addon.conf" and stripped == "Library=natsc"
        ):
            ending = line[len(stripped):]
            out.append(f"Library={library_target}{ending}")
            replaced += 1
        else:
            out.append(line)
    if replaced != 1:
        raise RuntimeError(f"Expected single Library= entry in {template_path}")
    return "".join(out).encode("utf-8")


def collect_fcitx_natsc_files(data_home, source_root=None):
    src_root = ROOT if source_root is None else Path(source_root)
    addon_template = src_root / "data/natsc-addon.conf"
    im_template = src_root / "data/natsc-inputmethod.conf"
    for path in (addon_template, im_template):
        if not path.is_file():
            raise RuntimeError(f"Missing {path}")
    library_path = data_home / "natsc/runtime/lib/natsc"
    return {
        data_home / "fcitx5/addon/natsc.conf": (_rewrite_addon_library(addon_template, library_path), 0o644),
        data_home / "fcitx5/inputmethod/natsc.conf": (im_template.read_bytes(), 0o644),
    }


def collect_icon_files(data_home, source_root=None):
    src_root = ROOT if source_root is None else Path(source_root)
    files = {}
    for name in ICON_NAMES:
        for size in ICON_SIZES:
            src = src_root / f"data/icons/{name}-{size}.png"
            if not src.is_file():
                raise RuntimeError(f"Missing icon file: {src}")
            dst = data_home / f"icons/hicolor/{size}x{size}/apps/{name}.png"
            files[dst] = (src.read_bytes(), 0o644)
        svg_src = src_root / f"data/icons/{name}.svg"
        if not svg_src.is_file():
            raise RuntimeError(f"Missing icon file: {svg_src}")
        svg_dst = data_home / f"icons/hicolor/scalable/apps/{name}.svg"
        files[svg_dst] = (svg_src.read_bytes(), 0o644)
    return files


def collect_latin_files(data_home, source_root=None):
    src_root = ROOT if source_root is None else Path(source_root)
    so_src = src_root / "build/lexical/addon/natsclatin.so"
    addon_src = src_root / "latin/data/natsclatin.conf"
    data_dir = src_root / "build/lexical/share/fcitx5/natsc-latin"
    if not so_src.is_file() or not data_dir.is_dir():
        raise RuntimeError("Missing Natsc Latin build artifacts; run make lexical first.")
    model_files = sorted(p for p in data_dir.iterdir() if p.is_file())
    if not model_files:
        raise RuntimeError(f"No Natsc Latin data files found in {data_dir}")

    files = {
        data_home / "natsc/latin/natsclatin.so": (so_src.read_bytes(), 0o755),
        data_home / "fcitx5/addon/natsclatin.conf": (
            _rewrite_addon_library(addon_src, data_home / "natsc/latin/natsclatin"),
            0o644,
        ),
    }
    for lang in LATIN_LANGS:
        src = src_root / f"latin/data/natsc-latin-{lang}.conf"
        if not src.is_file():
            raise RuntimeError(f"Missing {src}")
        files[data_home / f"fcitx5/inputmethod/natsc-latin-{lang}.conf"] = (src.read_bytes(), 0o644)
    for src in model_files:
        files[data_home / "fcitx5/natsc-latin" / src.name] = (src.read_bytes(), 0o644)
    return files


def collect_theme_files(data_home, source_root=None):
    src_root = ROOT if source_root is None else Path(source_root)
    files = {}
    for theme in ("natsc-light", "natsc-dark"):
        theme_dir = src_root / "data/themes" / theme
        if not theme_dir.is_dir():
            raise RuntimeError(f"Missing theme directory: {theme_dir}")
        for src in sorted(p for p in theme_dir.iterdir() if p.is_file()):
            files[data_home / "fcitx5/themes" / theme / src.name] = (src.read_bytes(), 0o644)
    return files


def _run_icon_cache(data_home):
    tool = shutil.which("gtk-update-icon-cache")
    icon_root = data_home / "icons/hicolor"
    if tool and icon_root.is_dir():
        subprocess.run(
            [tool, "-q", "-t", str(icon_root)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def _manage_services(units, action):
    """Best-effort systemd --user management; returns True on full success."""
    if not shutil.which("systemctl") or not units:
        return False
    cmds = [["systemctl", "--user", "daemon-reload"]]
    if action == "start":
        cmds.append(["systemctl", "--user", "enable", *units])
        cmds.append(["systemctl", "--user", "restart", *units])
    elif action == "stop":
        for unit in units:
            cmds.append(["systemctl", "--user", "disable", "--now", unit])
    for cmd in cmds:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            print(f"[警告] {' '.join(cmd)} に失敗しました: {detail}", file=sys.stderr)
            return False
    return True


def _check_not_root():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise RuntimeError(
            "sudo（root 権限）で実行しないでください。Natsc はユーザー領域へ導入します。"
            "必要なシステムパッケージ導入時のみ自動で sudo を呼び出します。通常ユーザーで再実行してください。"
        )


def _is_interactive():
    return bool(sys.stdin.isatty() and sys.stdout.isatty())


def _confirm(prompt, default=False):
    try:
        answer = input(prompt).strip().lower()
    except EOFError:
        return default
    if not answer:
        return default
    return answer in ("y", "yes")


def _install_distro_packages(distro, install_cmd, auto_yes=False, *, refresh_report=None):
    cmd = list(install_cmd)
    env = os.environ.copy()
    if distro == "debian":
        env["DEBIAN_FRONTEND"] = "noninteractive"
        subprocess.run(["sudo", "apt", "update"], env=env, check=True)
        if refresh_report is not None:
            refreshed = refresh_report()
            refreshed_cmd = refreshed.get("install_command")
            if not refreshed_cmd:
                return
            cmd = list(refreshed_cmd)
    prefix = doctor.DISTRO_CMD_PREFIX.get(distro)
    non_interactive_prefix = doctor.DISTRO_NONINTERACTIVE_PREFIX.get(distro)
    if (
        auto_yes
        and prefix
        and non_interactive_prefix
        and cmd[: len(non_interactive_prefix)] != non_interactive_prefix
        and cmd[: len(prefix)] == prefix
    ):
        cmd = [*non_interactive_prefix, *cmd[len(prefix) :]]
    subprocess.run(cmd, env=env, check=True)


def _system_has_pyside6():
    return all(
        doctor._python_module_exists(mod)
        for mod in ("PySide6", "PySide6.QtQuick", "PySide6.QtWidgets", "PySide6.QtDBus")
    )


def _existing_pyside6_venv(data_home):
    venv_dir = data_home / "natsc/venv"
    venv_python = venv_dir / "bin/python3"
    if venv_dir.is_symlink() or venv_python.parent.is_symlink():
        raise RuntimeError(f"Preserving symlink: {venv_dir}")
    required_modules = ("PySide6", "PySide6.QtQuick", "PySide6.QtWidgets", "PySide6.QtDBus")
    if venv_python.is_file() and all(
        doctor._venv_python_module_exists(venv_python, mod) for mod in required_modules
    ):
        return str(venv_python)
    return None


def _ensure_pyside6_venv(data_home):
    existing = _existing_pyside6_venv(data_home)
    if existing is not None:
        return existing
    venv_dir = data_home / "natsc/venv"
    venv_python = venv_dir / "bin/python3"
    required_modules = ("PySide6", "PySide6.QtQuick", "PySide6.QtWidgets", "PySide6.QtDBus")
    if not venv_python.is_file():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [sys.executable, "-m", "venv", "--system-site-packages", str(venv_dir)],
            check=True,
        )
    subprocess.run(
        [str(venv_python), "-m", "pip", "install", "--upgrade", PYSIDE6_SPEC],
        check=True,
    )
    if not all(doctor._venv_python_module_exists(venv_python, mod) for mod in required_modules):
        raise RuntimeError("Failed to verify PySide6-Essentials in Natsc virtualenv.")
    return str(venv_python)


def _find_fcitx_config_cmd():
    if shutil.which("fcitx5-configtool"):
        return ["fcitx5-configtool"]
    if shutil.which("kcmshell6"):
        return ["kcmshell6", "kcm_fcitx5"]
    return None


def _offer_fcitx_setup(with_latin=False, interactive=False):
    if not interactive or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    if not shutil.which("fcitx5"):
        return False
    if not _confirm(
        "\n今すぐ Fcitx 5 を再起動して設定画面を開きますか？（未確定の文字がある場合は先に確定してください）[y/N]: ",
        default=False,
    ):
        return False
    subprocess.run(
        ["fcitx5", "-r", "-d"],
        check=False,
        timeout=10,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.0)
    cmd = _find_fcitx_config_cmd()
    if cmd:
        subprocess.Popen(
            cmd,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("Fcitx 5 を再起動し、設定画面を開きました。")
        if with_latin:
            print(
                "入力方式一覧から「Natsc」（必要なら Natsc English/Français/Deutsch/Magyar も）を追加してください。"
            )
            print("Natsc Latin を使う場合は「Natsc 設定」→「外国語」タブから対象言語を有効にしてください。")
        else:
            print("入力方式一覧から「Natsc」を追加してください（既定 IME は自動変更しません）。")
    else:
        print("Fcitx 5 を再起動しました。Fcitx 設定を開き、入力方式に「Natsc」を追加してください。")
    return True


def _ensure_dependencies_and_gui_python(
    data_home,
    *,
    with_candidate_ui,
    with_latin,
    runtime_only,
    auto_install_deps,
    auto_yes,
    effective_interactive,
):
    def run_check():
        return doctor.check_all(
            require_candidate_ui=with_candidate_ui,
            require_latin=with_latin,
            runtime_only=runtime_only,
            non_interactive=auto_yes,
        )

    report = run_check()
    if not report["ok"]:
        print(doctor.format_report(report), file=sys.stderr)
        install_cmd = report.get("install_command")
        if auto_install_deps and install_cmd:
            cmd_str = " ".join(install_cmd)
            should_install = auto_yes or (
                effective_interactive
                and _confirm(
                    f"\n不足している依存パッケージをインストールしますか？\n  {cmd_str}\n実行する [y/N]: ",
                    default=False,
                )
            )
            if should_install:
                _install_distro_packages(
                    report["distro"],
                    install_cmd,
                    auto_yes=auto_yes,
                    refresh_report=run_check,
                )
                report = run_check()
        if not report["ok"]:
            retry_hint = "--skip-build" if not runtime_only else "--no-candidate-ui"
            install_cmd = report.get("install_command")
            if install_cmd:
                cmd_str = " ".join(install_cmd)
                raise RuntimeError(
                    f"Missing required dependencies; run `{cmd_str}` "
                    f"(or re-run with `--yes` to install automatically, or pass {retry_hint})."
                )
            raise RuntimeError(
                f"Missing required dependencies; install them and retry (or pass {retry_hint})."
            )
    if not _system_has_pyside6():
        existing_venv = _existing_pyside6_venv(data_home)
        if existing_venv is not None:
            return existing_venv
        if with_candidate_ui or report.get("needs_pyside6_venv"):
            if not auto_install_deps:
                raise RuntimeError(
                    f"Missing PySide6 for Natsc GUI components and `--no-install-deps` prevents installing "
                    f"`{PYSIDE6_SPEC}` into `{data_home / 'natsc/venv'}`. Install system PySide6, "
                    "re-run without `--no-install-deps`, or pass `--no-candidate-ui`."
                )
            return _ensure_pyside6_venv(data_home)
    return _default_python_executable()


def _resolve_model_for_prebuilt(data_home, bundle_root, staging_dir):
    candidates = [
        data_home / "natsc/runtime" / install_runtime.MODEL_PATH,
        bundle_root / install_runtime.MODEL_PATH,
        ROOT / install_runtime.MODEL_PATH,
    ]
    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            if download_model.digest(candidate) == install_runtime.SHA256:
                return candidate
    return download_model.download(target_path=staging_dir / "model.gguf")


def install_all(
    data_home,
    config_home,
    state_home,
    *,
    with_latin=False,
    with_themes=False,
    with_candidate_ui=True,
    with_icons=True,
    enable_services=True,
    skip_build=False,
    dry_run=False,
    auto_install_deps=True,
    auto_yes=False,
    refresh_build=False,
    fcitx_setup=True,
    interactive=None,
    install_mode="auto",
    prebuilt_file=None,
    release_version="latest",
    release_repo=prebuilt.DEFAULT_REPO,
    systemd_dir=None,
    is_update=False,
):
    """Install Natsc into user XDG paths from prebuilt bundles or local source build."""
    _check_not_root()
    for path in (data_home, config_home, state_home):
        validate_path(path, "XDG path")
    unit_dir = _resolve_systemd_dir(systemd_dir, config_home)
    previous_state = load_install_state(data_home)
    if install_mode not in ("auto", "prebuilt", "from-source"):
        raise ValueError(f"Unsupported install_mode: {install_mode!r}")
    if prebuilt_file is not None and install_mode == "from-source":
        raise RuntimeError("--prebuilt-file と --from-source は同時に指定できません。")
    if skip_build and (prebuilt_file is not None or install_mode == "prebuilt"):
        raise RuntimeError("--skip-build と --prebuilt / --prebuilt-file は同時に指定できません。")
    effective_interactive = _is_interactive() if interactive is None else bool(interactive)

    targets = ["build", "runtime", "model"]
    if with_candidate_ui:
        targets.append("candidate-ui")
    if with_latin:
        targets.append("lexical")

    local_bundle = (ROOT / "natsc-release.json").is_file()
    detected_target = None if (skip_build or install_mode == "from-source" or prebuilt_file is not None) else prebuilt.detect_release_target()

    if dry_run:
        print("[dry-run] 実行予定:")
        if skip_build:
            print("  1. 既存の build/ 成果物を使って配置（--skip-build）")
        elif prebuilt_file is not None:
            print(f"  1. ランタイム依存チェック（ビルドツール不要） & ローカルアーカイブ展開: {prebuilt_file}")
            print("  2. 既定モデル検証/取得（未取得時のみ約 81 MB）")
        elif install_mode != "from-source" and local_bundle:
            print("  1. 展開済みビルド済みバンドル (natsc-release.json) から導入")
            print("  2. ランタイム依存チェック & 既定モデル検証/取得")
        elif install_mode == "prebuilt" or (install_mode == "auto" and detected_target):
            print(f"  1. ビルド済みバイナリ取得・SHA-256 検証 (target={detected_target}, release={release_version})")
            if install_mode == "auto":
                print("     ※ 未公開/オフライン時は自動でソースビルドへフォールバック")
            print("  2. ランタイム依存チェック & 既定モデル検証/取得")
        else:
            print(f"  1. 依存チェック (candidate_ui={with_candidate_ui}, latin={with_latin})")
            print(f"  2. make {' '.join(targets)}")
        print(f"  3. ランタイム配置 -> {data_home / 'natsc/runtime'}")
        print(f"  4. Fcitx 5 Natsc 定義配置 -> {data_home / 'fcitx5'}")
        if with_icons:
            print(f"  5. アイコン配置 -> {data_home / 'icons/hicolor'}")
        if with_candidate_ui:
            print(f"  6. Qt Quick 候補パネル配置 -> {data_home / 'natsc/candidate-ui'}")
        if with_latin:
            print(f"  7. Natsc Latin 配置 -> {data_home / 'natsc/latin'}, {data_home / 'fcitx5/natsc-latin'}")
        if with_themes:
            print(f"  8. Classic UI テーマ配置 -> {data_home / 'fcitx5/themes'}")
        print(f"  9. systemd ユニット配置 -> {unit_dir}")
        if enable_services:
            units = ["natsc-inference.service"]
            if with_candidate_ui:
                units.append("natsc-candidate-ui.service")
            print(f"  10. systemd ユーザーサービス有効化・再起動: {', '.join(units)}")
        return {"dry_run": True, "targets": targets, "systemd_dir": unit_dir}

    gui_python = _default_python_executable()
    with tempfile.TemporaryDirectory(prefix="natsc-install-") as work_tmp:
        work_tmp_path = Path(work_tmp)
        artifact_root = ROOT
        model_override = None
        used_mode = "skip-build" if skip_build else "from-source"
        installed_version = used_mode

        if not skip_build:
            bundle_root = None
            bundle_meta = None
            if prebuilt_file is not None:
                bundle_root, bundle_meta = prebuilt.extract_local_bundle(prebuilt_file, work_tmp_path / "bundle")
            elif install_mode != "from-source" and local_bundle:
                bundle_meta = prebuilt.load_bundle_metadata(ROOT)
                bundle_root = ROOT
            elif install_mode in ("auto", "prebuilt"):
                if detected_target is None:
                    if install_mode == "prebuilt":
                        raise RuntimeError(
                            "お使いの環境には対応するビルド済みバイナリがありません。`--from-source` でソースビルドを試してください。"
                        )
                else:
                    try:
                        print(f"ビルド済みバイナリ ({detected_target}) を取得しています...")
                        bundle_root, bundle_meta = prebuilt.download_release_bundle(
                            detected_target,
                            work_tmp_path,
                            repo=release_repo,
                            version=release_version,
                        )
                    except RuntimeError as exc:
                        if install_mode == "prebuilt":
                            raise
                        print(
                            f"[案内] ビルド済みバイナリの取得をスキップし、ソースからビルドします: {exc}"
                        )

            if bundle_root is not None:
                used_mode = "prebuilt"
                installed_version = (bundle_meta or {}).get("version") or "prebuilt"
                artifact_root = bundle_root
                if with_latin and not (artifact_root / "build/lexical/addon/natsclatin.so").is_file():
                    raise RuntimeError(
                        "このビルド済みバンドルには Natsc Latin が含まれていません。`--from-source` を指定するか `--with-latin` を外してください。"
                    )
                gui_python = _ensure_dependencies_and_gui_python(
                    data_home,
                    with_candidate_ui=with_candidate_ui,
                    with_latin=with_latin,
                    runtime_only=True,
                    auto_install_deps=auto_install_deps,
                    auto_yes=auto_yes,
                    effective_interactive=effective_interactive,
                )
                model_override = _resolve_model_for_prebuilt(data_home, artifact_root, work_tmp_path)
            else:
                used_mode = "from-source"
                gui_python = _ensure_dependencies_and_gui_python(
                    data_home,
                    with_candidate_ui=with_candidate_ui,
                    with_latin=with_latin,
                    runtime_only=False,
                    auto_install_deps=auto_install_deps,
                    auto_yes=auto_yes,
                    effective_interactive=effective_interactive,
                )
                bazelisk_bin = ensure_bazelisk.ensure_bazelisk(ROOT)
                make_env = os.environ.copy()
                make_env["BAZELISK"] = bazelisk_bin
                for var in (
                    "ANDROID_HOME",
                    "ANDROID_SDK_ROOT",
                    "ANDROID_NDK_HOME",
                    "ANDROID_NDK_ROOT",
                    "ANDROID_NDK_LATEST_HOME",
                ):
                    make_env.pop(var, None)
                if prepare.is_stale(ROOT):
                    should_refresh = refresh_build or auto_yes or (
                        effective_interactive
                        and _confirm(
                            "\nソース・パッチが更新されています。既存の build/ ソースを退避して再準備しますか？ [Y/n]: ",
                            default=True,
                        )
                    )
                    if should_refresh:
                        make_env["NATSC_REFRESH_BUILD"] = "1"
                subprocess.run(["make", *targets], cwd=ROOT, env=make_env, check=True)
        elif not _system_has_pyside6():
            venv_dir = data_home / "natsc/venv"
            venv_python = venv_dir / "bin/python3"
            if not venv_dir.is_symlink() and not venv_python.parent.is_symlink() and venv_python.is_file():
                gui_python = str(venv_python)

        # Validate staged sources and destination symlinks before writing.
        files_to_publish = {}
        files_to_publish.update(collect_fcitx_natsc_files(data_home, source_root=artifact_root))
        if with_icons:
            files_to_publish.update(collect_icon_files(data_home, source_root=artifact_root))
        if with_latin:
            files_to_publish.update(collect_latin_files(data_home, source_root=artifact_root))
        if with_themes:
            files_to_publish.update(collect_theme_files(data_home, source_root=artifact_root))
        if with_candidate_ui:
            install_candidate_ui.validate_artifacts(source_root=artifact_root)

        runtime_dir, inference_unit = install_runtime.install(
            data_home,
            config_home,
            gui_python=gui_python,
            source_root=artifact_root,
            model_path=model_override,
            systemd_dir=unit_dir,
        )
        backup_dir = publish_files(files_to_publish, state_home, backup_prefix="install")

        candidate_result = None
        if with_candidate_ui:
            candidate_result = install_candidate_ui.install(
                data_home,
                config_home,
                state_home,
                python_executable=gui_python,
                source_root=artifact_root,
                systemd_dir=unit_dir,
            )

        save_install_state(
            data_home,
            {
                "schema_version": 1,
                "version": installed_version,
                "mode": used_mode,
                "systemd_dir": str(unit_dir),
                "with_latin": bool(with_latin),
                "with_themes": bool(with_themes),
                "with_candidate_ui": bool(with_candidate_ui),
                "with_icons": bool(with_icons),
            },
        )

    if with_icons:
        _run_icon_cache(data_home)

    units = ["natsc-inference.service"]
    if with_candidate_ui:
        units.append("natsc-candidate-ui.service")
    services_ok = False
    if enable_services:
        services_ok = _manage_services(units, "start")

    action_label = "更新" if is_update else "インストール"
    print(f"\nNatsc の{action_label}が完了しました。")
    if is_update and previous_state.get("version"):
        print(f"  バージョン: {previous_state['version']} -> {installed_version}")
    print(f"  導入方式: {used_mode}")
    print(f"  ランタイム: {runtime_dir}")
    print(f"  推論サービス: {inference_unit}")
    print(f"  バックアップ: {backup_dir}")
    if candidate_result:
        print(f"  候補パネル: {candidate_result[0]}")
    if enable_services and not services_ok:
        print("\n[案内] systemd ユーザーサービスの自動有効化に失敗したため、必要に応じて手動で実行してください:")
        print("  systemctl --user daemon-reload")
        print(f"  systemctl --user enable --now {' '.join(units)}")
    fcitx_handled = False
    if fcitx_setup:
        fcitx_handled = _offer_fcitx_setup(
            with_latin=with_latin,
            interactive=effective_interactive,
        )
    if not fcitx_handled:
        print("\n次の手順:")
        print("  1. 入力中の文字があれば確定してから Fcitx 5 を再起動してください。")
        if with_latin:
            print("  2. Fcitx 設定から入力方式に「Natsc」（必要なら Natsc English/Français/Deutsch/Magyar も）を追加してください。")
            print("  3. Natsc Latin を使う場合は「Natsc 設定」→「外国語」タブから対象言語を有効にしてください。")
        else:
            print("  2. Fcitx 設定から入力方式に「Natsc」を追加してください（既定 IME は自動変更しません）。")
    return {
        "dry_run": False,
        "mode": used_mode,
        "runtime": runtime_dir,
        "backup": backup_dir,
        "candidate_ui": candidate_result,
        "systemd_dir": unit_dir,
        "services_ok": services_ok,
    }


def _collect_managed_uninstall_paths(data_home, config_home, systemd_dir=None):
    unit_dir = _resolve_systemd_dir(systemd_dir, config_home)
    dirs = [
        data_home / "natsc/runtime",
        data_home / "natsc/candidate-ui",
        data_home / "natsc/latin",
        data_home / "natsc/venv",
        data_home / "fcitx5/natsc-latin",
        data_home / "fcitx5/themes/natsc-light",
        data_home / "fcitx5/themes/natsc-dark",
    ]
    files = [
        data_home / INSTALL_STATE_NAME,
        data_home / "fcitx5/addon/natsc.conf",
        data_home / "fcitx5/addon/natscquick.conf",
        data_home / "fcitx5/addon/natsclatin.conf",
        data_home / "fcitx5/inputmethod/natsc.conf",
        *(data_home / f"fcitx5/inputmethod/natsc-latin-{lang}.conf" for lang in LATIN_LANGS),
        data_home / "applications/natsc-settings.desktop",
        data_home / "applications/natsc-dictionary.desktop",
        data_home / "applications/natsc-candidate-ui.desktop",
        unit_dir / "natsc-inference.service",
        unit_dir / "natsc-inference.service.bak",
        unit_dir / "natsc-candidate-ui.service",
    ]
    for name in ICON_NAMES:
        for size in ICON_SIZES:
            files.append(data_home / f"icons/hicolor/{size}x{size}/apps/{name}.png")
        files.append(data_home / f"icons/hicolor/scalable/apps/{name}.svg")
    return dirs, files


def _collect_classicui_uninstall_files(addon_home):
    validate_path(addon_home, "Addon path")
    record_path = addon_home / ".natsc-classicui-installed.json"
    if record_path.is_symlink():
        raise RuntimeError(f"Preserving symlink: {record_path}")
    if not record_path.exists():
        return []
    try:
        owned = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Invalid ClassicUI ownership record: {record_path}") from exc
    if not isinstance(owned, dict):
        raise RuntimeError(f"Invalid ClassicUI ownership record: {record_path}")

    expected = (addon_home / "libclassicui.so", addon_home / "libnatsc-classicui.so")
    to_remove = []
    for path in expected:
        if path.is_symlink():
            raise RuntimeError(f"Preserving symlink: {path}")
        if path.exists():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if owned.get(str(path)) != digest:
                raise RuntimeError(f"Preserving unowned ClassicUI library: {path}")
            to_remove.append(path)
    to_remove.append(record_path)
    return to_remove


def uninstall_all(
    data_home,
    config_home,
    state_home,
    *,
    disable_services=True,
    with_classicui=False,
    addon_home=None,
    systemd_dir=None,
    dry_run=False,
):
    """Remove Natsc-installed user files and services while preserving personal data."""
    for path in (data_home, config_home, state_home):
        validate_path(path, "XDG path")
    saved_systemd = load_install_state(data_home).get("systemd_dir") if systemd_dir is None else None
    unit_dir = _resolve_systemd_dir(systemd_dir if systemd_dir is not None else saved_systemd, config_home)
    addon_home = addon_home or Path.home() / ".local/lib/fcitx5"
    if with_classicui:
        validate_path(addon_home, "Addon path")

    dirs, files = _collect_managed_uninstall_paths(data_home, config_home, systemd_dir=unit_dir)
    classicui_files = _collect_classicui_uninstall_files(addon_home) if with_classicui else []

    for path in [*dirs, *files, *classicui_files]:
        if path.is_symlink():
            raise RuntimeError(f"Preserving symlink: {path}")

    existing_dirs = [d for d in dirs if d.exists()]
    existing_files = [f for f in [*files, *classicui_files] if f.exists()]

    if dry_run:
        print("[dry-run] 削除予定:")
        for d in existing_dirs:
            print(f"  dir : {d}")
        for f in existing_files:
            print(f"  file: {f}")
        print(f"  保護（削除しません）: {config_home / 'natsc'}, {state_home / 'natsc'}")
        return {"dry_run": True, "dirs": existing_dirs, "files": existing_files}

    if disable_services:
        units = [
            name
            for name in ("natsc-inference.service", "natsc-candidate-ui.service")
            if (unit_dir / name).exists() or (config_home / "systemd/user" / name).exists()
        ]
        if units:
            _manage_services(units, "stop")

    removed_dirs = []
    for directory in existing_dirs:
        if directory.is_symlink():
            raise RuntimeError(f"Preserving symlink: {directory}")
        shutil.rmtree(directory)
        removed_dirs.append(directory)

    removed_files = []
    for file_path in existing_files:
        if file_path.is_symlink():
            raise RuntimeError(f"Preserving symlink: {file_path}")
        file_path.unlink(missing_ok=True)
        removed_files.append(file_path)

    natsc_data_root = data_home / "natsc"
    if natsc_data_root.is_dir() and not natsc_data_root.is_symlink() and not any(natsc_data_root.iterdir()):
        natsc_data_root.rmdir()

    if disable_services and shutil.which("systemctl"):
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    _run_icon_cache(data_home)

    print("Natsc の配置ファイルとサービスを削除しました。")
    if not with_classicui and (addon_home / ".natsc-classicui-installed.json").exists():
        print(
            f"[案内] Classic UI 互換ローダーが残っています ({addon_home})。"
            " 削除する場合は `--with-classicui` を付けて再実行してください。"
        )
    print("\n以下の個人データ・バックアップは保持しました（必要に応じて手動削除してください）:")
    print(f"  - 設定・辞書・日本語学習・混在学習: {config_home / 'natsc'}")
    print(f"  - 外国語学習・バックアップ: {state_home / 'natsc'}")
    print("Fcitx 設定の入力方式一覧から Natsc を外し、Fcitx 5 を再起動してください。")
    return {"dry_run": False, "dirs": removed_dirs, "files": removed_files}


def build_parser():
    parser = argparse.ArgumentParser(description="Unified user-local installer/uninstaller for Natsc.")
    subparsers = parser.add_subparsers(dest="command")

    def add_install_flags(target, *, suppress_defaults=False):
        default_kwargs = {"default": argparse.SUPPRESS} if suppress_defaults else {}
        target.add_argument("--with-latin", action="store_true", help="Also build/install Natsc Latin", **default_kwargs)
        target.add_argument("--with-themes", action="store_true", help="Also install Natsc Light/Dark Classic UI themes", **default_kwargs)
        target.add_argument("--no-candidate-ui", action="store_true", help="Skip Qt Quick candidate panel", **default_kwargs)
        target.add_argument("--no-icons", action="store_true", help="Skip Natsc hicolor icons", **default_kwargs)
        target.add_argument("--no-services", action="store_true", help="Skip systemd --user service enable/restart", **default_kwargs)
        target.add_argument("--skip-build", action="store_true", help="Install from existing build/ outputs without building", **default_kwargs)
        target.add_argument("--prebuilt", action="store_true", help="Require prebuilt binary install from GitHub Releases", **default_kwargs)
        target.add_argument("--from-source", action="store_true", help="Force local source build instead of prebuilt binaries", **default_kwargs)
        target.add_argument("--prebuilt-file", type=Path, help="Install from a local natsc-<target>.tar.gz archive", **default_kwargs)
        target.add_argument(
            "--release-version",
            help="GitHub Release tag (default: latest)",
            **({"default": "latest"} if not suppress_defaults else default_kwargs),
        )
        target.add_argument(
            "--release-repo",
            help=argparse.SUPPRESS,
            **({"default": prebuilt.DEFAULT_REPO} if not suppress_defaults else default_kwargs),
        )
        target.add_argument("--dry-run", action="store_true", help="Show planned actions without writing files", **default_kwargs)
        target.add_argument("-y", "--yes", action="store_true", dest="auto_yes", help="Accept dependency/build-refresh prompts automatically", **default_kwargs)
        target.add_argument("--no-install-deps", action="store_true", help="Do not offer automatic OS dependency installation", **default_kwargs)
        target.add_argument("--no-fcitx-setup", action="store_true", help="Do not offer restarting Fcitx 5 and opening settings after install", **default_kwargs)
        target.add_argument("--refresh-build", action="store_true", help="Archive stale build/ prepared sources before building", **default_kwargs)
        target.add_argument(
            "--systemd-dir",
            type=Path,
            help="Directory to write systemd user unit files (default: $XDG_CONFIG_HOME/systemd/user)",
            **default_kwargs,
        )

    add_install_flags(parser)
    install_parser = subparsers.add_parser("install", help="Build and install Natsc into user XDG paths")
    add_install_flags(install_parser, suppress_defaults=True)

    update_parser = subparsers.add_parser(
        "update",
        help="Update an existing Natsc installation keeping previous options",
    )
    add_install_flags(update_parser, suppress_defaults=True)

    uninstall_parser = subparsers.add_parser("uninstall", help="Remove installed Natsc files while keeping personal data")
    uninstall_parser.add_argument("--no-services", action="store_true", help="Skip systemd --user disable/stop")
    uninstall_parser.add_argument("--with-classicui", action="store_true", help="Also remove verified Classic UI loader files")
    uninstall_parser.add_argument("--addon-dir", type=Path, default=Path.home() / ".local/lib/fcitx5")
    uninstall_parser.add_argument(
        "--systemd-dir",
        type=Path,
        default=None,
        help="Directory holding systemd user unit files (default: saved state or $XDG_CONFIG_HOME/systemd/user)",
    )
    uninstall_parser.add_argument("--dry-run", action="store_true", help="Show planned removals without modifying files")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        _check_not_root()
        data_home, config_home, state_home = resolve_xdg_paths()

        if args.command == "uninstall":
            uninstall_all(
                data_home,
                config_home,
                state_home,
                disable_services=not args.no_services,
                with_classicui=args.with_classicui,
                addon_home=args.addon_dir,
                systemd_dir=args.systemd_dir,
                dry_run=args.dry_run,
            )
        else:
            arg_dict = vars(args)
            is_update = args.command == "update"
            if is_update:
                saved = load_install_state(data_home)
                inferred = infer_installed_options(data_home, config_home)
                base_systemd = saved.get("systemd_dir") or inferred["systemd_dir"]
                with_latin = bool(arg_dict.get("with_latin")) or bool(saved.get("with_latin", inferred["with_latin"]))
                with_themes = bool(arg_dict.get("with_themes")) or bool(
                    saved.get("with_themes", inferred["with_themes"])
                )
                with_candidate_ui = (
                    False
                    if arg_dict.get("no_candidate_ui")
                    else bool(saved.get("with_candidate_ui", inferred["with_candidate_ui"]))
                )
                with_icons = (
                    False
                    if arg_dict.get("no_icons")
                    else bool(saved.get("with_icons", inferred["with_icons"]))
                )
                systemd_dir = (
                    arg_dict["systemd_dir"]
                    if arg_dict.get("systemd_dir") is not None
                    else (Path(base_systemd) if base_systemd else None)
                )
            else:
                with_latin = bool(arg_dict.get("with_latin", False))
                with_themes = bool(arg_dict.get("with_themes", False))
                with_candidate_ui = not bool(arg_dict.get("no_candidate_ui", False))
                with_icons = not bool(arg_dict.get("no_icons", False))
                systemd_dir = arg_dict.get("systemd_dir", None)
            prebuilt_flag = bool(arg_dict.get("prebuilt", False))
            from_source_flag = bool(arg_dict.get("from_source", False))
            if prebuilt_flag and from_source_flag:
                raise RuntimeError("--prebuilt と --from-source は同時に指定できません。")
            install_mode = "from-source" if from_source_flag else ("prebuilt" if prebuilt_flag else "auto")
            install_all(
                data_home,
                config_home,
                state_home,
                with_latin=with_latin,
                with_themes=with_themes,
                with_candidate_ui=with_candidate_ui,
                with_icons=with_icons,
                enable_services=not bool(arg_dict.get("no_services", False)),
                skip_build=bool(arg_dict.get("skip_build", False)),
                dry_run=bool(arg_dict.get("dry_run", False)),
                auto_install_deps=not bool(arg_dict.get("no_install_deps", False)),
                auto_yes=bool(arg_dict.get("auto_yes", False)),
                refresh_build=bool(arg_dict.get("refresh_build", False)),
                fcitx_setup=not bool(arg_dict.get("no_fcitx_setup", False)),
                install_mode=install_mode,
                prebuilt_file=arg_dict.get("prebuilt_file", None),
                release_version=arg_dict.get("release_version", "latest"),
                release_repo=arg_dict.get("release_repo", prebuilt.DEFAULT_REPO),
                systemd_dir=systemd_dir,
                is_update=is_update,
            )
    except (RuntimeError, ValueError) as exc:
        print(f"[エラー] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
