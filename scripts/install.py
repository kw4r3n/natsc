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

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import doctor
import install_candidate_ui
import install_runtime

ROOT = SCRIPT_DIR.parent
ICON_NAMES = ("natsc", "natsc-latin")
ICON_SIZES = (16, 32, 48, 128, 256)
LATIN_LANGS = ("en", "fr", "de", "hu")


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


def collect_fcitx_natsc_files(data_home):
    addon_template = ROOT / "data/natsc-addon.conf"
    im_template = ROOT / "data/natsc-inputmethod.conf"
    for path in (addon_template, im_template):
        if not path.is_file():
            raise RuntimeError(f"Missing {path}")
    library_path = data_home / "natsc/runtime/lib/natsc"
    return {
        data_home / "fcitx5/addon/natsc.conf": (_rewrite_addon_library(addon_template, library_path), 0o644),
        data_home / "fcitx5/inputmethod/natsc.conf": (im_template.read_bytes(), 0o644),
    }


def collect_icon_files(data_home):
    files = {}
    for name in ICON_NAMES:
        for size in ICON_SIZES:
            src = ROOT / f"data/icons/{name}-{size}.png"
            if not src.is_file():
                raise RuntimeError(f"Missing icon file: {src}")
            dst = data_home / f"icons/hicolor/{size}x{size}/apps/{name}.png"
            files[dst] = (src.read_bytes(), 0o644)
        svg_src = ROOT / f"data/icons/{name}.svg"
        if not svg_src.is_file():
            raise RuntimeError(f"Missing icon file: {svg_src}")
        svg_dst = data_home / f"icons/hicolor/scalable/apps/{name}.svg"
        files[svg_dst] = (svg_src.read_bytes(), 0o644)
    return files


def collect_latin_files(data_home):
    so_src = ROOT / "build/lexical/addon/natsclatin.so"
    addon_src = ROOT / "latin/data/natsclatin.conf"
    data_dir = ROOT / "build/lexical/share/fcitx5/natsc-latin"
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
        src = ROOT / f"latin/data/natsc-latin-{lang}.conf"
        if not src.is_file():
            raise RuntimeError(f"Missing {src}")
        files[data_home / f"fcitx5/inputmethod/natsc-latin-{lang}.conf"] = (src.read_bytes(), 0o644)
    for src in model_files:
        files[data_home / "fcitx5/natsc-latin" / src.name] = (src.read_bytes(), 0o644)
    return files


def collect_theme_files(data_home):
    files = {}
    for theme in ("natsc-light", "natsc-dark"):
        theme_dir = ROOT / "data/themes" / theme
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
):
    """Build (unless skipped) and install Natsc components into user XDG paths."""
    for path in (data_home, config_home, state_home):
        validate_path(path, "XDG path")

    targets = ["build", "runtime", "model"]
    if with_candidate_ui:
        targets.append("candidate-ui")
    if with_latin:
        targets.append("lexical")

    if dry_run:
        print("[dry-run] 実行予定:")
        if not skip_build:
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
        if enable_services:
            units = ["natsc-inference.service"]
            if with_candidate_ui:
                units.append("natsc-candidate-ui.service")
            print(f"  9. systemd ユーザーサービス有効化・再起動: {', '.join(units)}")
        return {"dry_run": True, "targets": targets}

    if not skip_build:
        report = doctor.check_all(require_candidate_ui=with_candidate_ui, require_latin=with_latin)
        if not report["ok"]:
            print(doctor.format_report(report), file=sys.stderr)
            raise RuntimeError("Missing required dependencies; install them and retry (or pass --skip-build).")
        subprocess.run(["make", *targets], cwd=ROOT, check=True)

    # Validate staged sources and destination symlinks before writing.
    files_to_publish = {}
    files_to_publish.update(collect_fcitx_natsc_files(data_home))
    if with_icons:
        files_to_publish.update(collect_icon_files(data_home))
    if with_latin:
        files_to_publish.update(collect_latin_files(data_home))
    if with_themes:
        files_to_publish.update(collect_theme_files(data_home))

    runtime_dir, inference_unit = install_runtime.install(data_home, config_home)
    backup_dir = publish_files(files_to_publish, state_home, backup_prefix="install")

    candidate_result = None
    if with_candidate_ui:
        candidate_result = install_candidate_ui.install(data_home, config_home, state_home)

    if with_icons:
        _run_icon_cache(data_home)

    units = ["natsc-inference.service"]
    if with_candidate_ui:
        units.append("natsc-candidate-ui.service")
    services_ok = False
    if enable_services:
        services_ok = _manage_services(units, "start")

    print("\nNatsc のインストールが完了しました。")
    print(f"  ランタイム: {runtime_dir}")
    print(f"  推論サービス: {inference_unit}")
    print(f"  バックアップ: {backup_dir}")
    if candidate_result:
        print(f"  候補パネル: {candidate_result[0]}")
    if enable_services and not services_ok:
        print("\n[案内] systemd ユーザーサービスの自動有効化に失敗したため、必要に応じて手動で実行してください:")
        print("  systemctl --user daemon-reload")
        print(f"  systemctl --user enable --now {' '.join(units)}")
    print("\n次の手順:")
    print("  1. 入力中の文字があれば確定してから Fcitx 5 を再起動してください。")
    if with_latin:
        print("  2. Fcitx 設定から入力方式に「Natsc」（必要なら Natsc English/Français/Deutsch/Magyar も）を追加してください。")
        print("  3. Natsc Latin を使う場合は「Natsc 設定」→「外国語」タブから対象言語を有効にしてください。")
    else:
        print("  2. Fcitx 設定から入力方式に「Natsc」を追加してください（既定 IME は自動変更しません）。")
    return {
        "dry_run": False,
        "runtime": runtime_dir,
        "backup": backup_dir,
        "candidate_ui": candidate_result,
        "services_ok": services_ok,
    }


def _collect_managed_uninstall_paths(data_home, config_home):
    dirs = [
        data_home / "natsc/runtime",
        data_home / "natsc/candidate-ui",
        data_home / "natsc/latin",
        data_home / "fcitx5/natsc-latin",
        data_home / "fcitx5/themes/natsc-light",
        data_home / "fcitx5/themes/natsc-dark",
    ]
    files = [
        data_home / "fcitx5/addon/natsc.conf",
        data_home / "fcitx5/addon/natscquick.conf",
        data_home / "fcitx5/addon/natsclatin.conf",
        data_home / "fcitx5/inputmethod/natsc.conf",
        *(data_home / f"fcitx5/inputmethod/natsc-latin-{lang}.conf" for lang in LATIN_LANGS),
        data_home / "applications/natsc-settings.desktop",
        data_home / "applications/natsc-dictionary.desktop",
        data_home / "applications/natsc-candidate-ui.desktop",
        config_home / "systemd/user/natsc-inference.service",
        config_home / "systemd/user/natsc-candidate-ui.service",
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
    dry_run=False,
):
    """Remove Natsc-installed user files and services while preserving personal data."""
    for path in (data_home, config_home, state_home):
        validate_path(path, "XDG path")
    addon_home = addon_home or Path.home() / ".local/lib/fcitx5"
    if with_classicui:
        validate_path(addon_home, "Addon path")

    dirs, files = _collect_managed_uninstall_paths(data_home, config_home)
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
            if (config_home / "systemd/user" / name).exists()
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
        target.add_argument("--dry-run", action="store_true", help="Show planned actions without writing files", **default_kwargs)

    add_install_flags(parser)
    install_parser = subparsers.add_parser("install", help="Build and install Natsc into user XDG paths")
    add_install_flags(install_parser, suppress_defaults=True)

    uninstall_parser = subparsers.add_parser("uninstall", help="Remove installed Natsc files while keeping personal data")
    uninstall_parser.add_argument("--no-services", action="store_true", help="Skip systemd --user disable/stop")
    uninstall_parser.add_argument("--with-classicui", action="store_true", help="Also remove verified Classic UI loader files")
    uninstall_parser.add_argument("--addon-dir", type=Path, default=Path.home() / ".local/lib/fcitx5")
    uninstall_parser.add_argument("--dry-run", action="store_true", help="Show planned removals without modifying files")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    data_home, config_home, state_home = resolve_xdg_paths()

    if args.command == "uninstall":
        uninstall_all(
            data_home,
            config_home,
            state_home,
            disable_services=not args.no_services,
            with_classicui=args.with_classicui,
            addon_home=args.addon_dir,
            dry_run=args.dry_run,
        )
    else:
        install_all(
            data_home,
            config_home,
            state_home,
            with_latin=args.with_latin,
            with_themes=args.with_themes,
            with_candidate_ui=not args.no_candidate_ui,
            with_icons=not args.no_icons,
            enable_services=not args.no_services,
            skip_build=args.skip_build,
            dry_run=args.dry_run,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
