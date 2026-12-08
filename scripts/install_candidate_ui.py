#!/usr/bin/env python3
"""Install the optional Qt Quick panel in user-local paths; never restart Fcitx."""
from datetime import datetime, timezone
import argparse
import hashlib
import configparser
import json
import os
from pathlib import Path
from install_runtime import atomic_write, desktop_argument, systemd_argument

ROOT = Path(__file__).resolve().parents[1]
CLASSICUI_METADATA = Path('/usr/share/fcitx5/addon/classicui.conf')
CANDIDATE_UI_FILES = ('panel.py', 'CandidatePanel.qml', 'anchor.js', 'appearance.py', 'settings.py', 'offscreen_scene.py')


def validate_artifacts(source_root=None):
    src_root = Path(source_root) if source_root is not None else ROOT
    required = [
        *(src_root / 'candidate-ui' / name for name in CANDIDATE_UI_FILES),
        src_root / 'candidate-ui/natscquick.conf',
        src_root / 'build/candidate-ui/libnatscquick.so',
    ]
    for path in required:
        if not path.is_file():
            raise RuntimeError(f'Missing candidate-ui artifact: {path}; run make candidate-ui first.')


def recorded_file(state_home, path, digest):
    # Backup manifests precede publication, including an interrupted first install.
    for manifest in (state_home / 'natsc/backups').glob('qtquick-*/manifest.json'):
        try:
            records = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(records, list) and any(isinstance(record, dict)
                and record.get('path') == str(path) and record.get('after_sha256') == digest
                for record in records):
            return True
    return False


def install(
    data_home,
    config_home,
    state_home,
    with_classicui=False,
    addon_home=None,
    python_executable="/usr/bin/python3",
    source_root=None,
    systemd_dir=None,
):
    addon_home = addon_home or Path.home() / '.local/lib/fcitx5'
    src_root = Path(source_root) if source_root is not None else ROOT
    unit_dir = (config_home / 'systemd/user') if systemd_dir is None else Path(systemd_dir)
    if not addon_home.is_absolute() or any(c in str(addon_home) for c in '\n\r\0'):
        raise ValueError('Addon path must be absolute and contain no newlines or NUL')
    for directory in (data_home, config_home, state_home, unit_dir):
        if not directory.is_absolute() or any(c in str(directory) for c in '\n\r\0'):
            raise ValueError('XDG and systemd paths must be absolute and contain no newlines or NUL')
    py_path = Path(python_executable)
    if not py_path.is_absolute() or any(c in str(py_path) for c in '\n\r\0'):
        raise ValueError('python_executable must be an absolute path and contain no newlines or NUL')
    runtime = data_home / 'natsc/candidate-ui'
    files = {runtime / name: (src_root / 'candidate-ui' / name).read_bytes()
             for name in CANDIDATE_UI_FILES}
    files[runtime / 'libnatscquick.so'] = (src_root / 'build/candidate-ui/libnatscquick.so').read_bytes()
    metadata = (src_root / 'candidate-ui/natscquick.conf').read_text(encoding='utf-8').replace('Library=libnatscquick', f'Library={runtime}/libnatscquick')
    files[data_home / 'fcitx5/addon/natscquick.conf'] = metadata.encode()
    argument = systemd_argument(runtime / 'panel.py')
    if str(py_path) == '/usr/bin/python3':
        desktop_exec = f'Exec=/usr/bin/python3 {desktop_argument(runtime / "settings.py")}'
        systemd_python = '/usr/bin/python3'
    else:
        desktop_exec = (
            f'Exec=/bin/sh -c {desktop_argument("exec \"$1\" \"$2\"")} _ '
            f'{desktop_argument(py_path)} {desktop_argument(runtime / "settings.py")}'
        )
        systemd_python = systemd_argument(py_path)
    files[data_home / 'applications/natsc-candidate-ui.desktop'] = ('[Desktop Entry]\nType=Application\nName=Natsc Candidate Display\nName[ja]=Natsc 候補表示の設定\n'
        + f'{desktop_exec}\nIcon=natsc\nTerminal=false\nCategories=Settings;Utility;\n').encode()
    unit_path = unit_dir / 'natsc-candidate-ui.service'
    files[unit_path] = (
        '[Unit]\nDescription=Natsc Qt Quick candidate panel\nPartOf=graphical-session.target\nAfter=graphical-session.target\nStartLimitIntervalSec=120\nStartLimitBurst=3\n\n'
        '[Service]\nType=simple\nEnvironment=QT_QPA_PLATFORM=xcb\nEnvironment=QT_IM_MODULE=none\n'
        'Environment=QT_QUICK_BACKEND=software\nEnvironment=QT_QPA_PLATFORMTHEME=\n'
        f'ExecStart={systemd_python} {argument}\nRestart=on-failure\nRestartSec=3\nUMask=0077\n\n'
        '[Install]\nWantedBy=graphical-session.target\n'
    ).encode()
    if with_classicui:
        provenance_path = src_root / 'build/candidate-ui/classicui-provenance.json'
        provenance = json.loads(provenance_path.read_text(encoding='utf-8'))
        classic = (src_root / 'build/candidate-ui/libnatsc-classicui.so').read_bytes()
        loader = (src_root / 'build/candidate-ui/libnatsc-classicui-loader.so').read_bytes()
        patch = (src_root / 'candidate-ui/patches/fcitx5-5.1.23-foreign-surface.patch').read_bytes()
        metadata = CLASSICUI_METADATA.read_text(encoding='utf-8')
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(metadata)
        if (provenance.get('version') != '5.1.23'
                or not config.get('Addon', 'Version', fallback=None)
                or config['Addon'].get('Library') != 'libclassicui'
                or metadata.splitlines().count('Library=libclassicui') != 1
                or provenance.get('source_commit') != '27cca6e0239938b2d53937061d0980c087856b22'
                or provenance.get('loader_sha256') != hashlib.sha256(loader).hexdigest()
                or provenance.get('binary_sha256') != hashlib.sha256(classic).hexdigest()
                or provenance.get('patch_sha256') != hashlib.sha256(patch).hexdigest()):
            raise RuntimeError('ClassicUI compatibility build provenance/version mismatch')
        libraries = {addon_home / 'libclassicui.so': loader,
                     addon_home / 'libnatsc-classicui.so': classic}
        installed_path = addon_home / '.natsc-classicui-installed.json'
        if installed_path.is_symlink():
            raise RuntimeError(f'Preserving symlink: {installed_path}')
        try:
            owned = json.loads(installed_path.read_text(encoding='utf-8')) if installed_path.exists() else {}
        except (OSError, ValueError):
            owned = {}
        if not isinstance(owned, dict):
            owned = {}
        for path in libraries:
            if path.is_symlink() or (path.exists()
                    and owned.get(str(path)) != hashlib.sha256(path.read_bytes()).hexdigest()
                    and not recorded_file(state_home, path, hashlib.sha256(path.read_bytes()).hexdigest())):
                raise RuntimeError(f'Preserving unowned ClassicUI library: {path}')
        files.update(libraries)
        files[installed_path] = (json.dumps({str(path): hashlib.sha256(contents).hexdigest()
                                          for path, contents in libraries.items()}, indent=2) + '\n').encode()
        files[runtime / 'classicui-provenance.json'] = provenance_path.read_bytes()
        override = data_home / 'fcitx5/addon/classicui.conf'
        if override.is_symlink():
            raise RuntimeError(f'Preserving symlink: {override}')
        if override.exists():
            existing = override.read_bytes()
            digest = hashlib.sha256(existing).hexdigest()
            old_library = f'Library={runtime}/libnatsc-classicui-loader'.encode()
            owned_override = old_library in existing.splitlines() and recorded_file(state_home, override, digest)
            if not owned_override:
                raise RuntimeError(f'Preserving unowned ClassicUI metadata: {override}')
            # Remove only our verified old override; future metadata comes from the system.
            files[override] = None
    previous = {}
    for path in files:
        if path.is_symlink():
            raise RuntimeError(f'Preserving symlink: {path}')
        previous[path] = (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None
    backup = state_home / 'natsc/backups' / ('qtquick-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    backup.mkdir(parents=True, mode=0o700)
    manifest = []
    for index, (path, data) in enumerate(files.items()):
        old_entry = previous[path]
        old = old_entry[0] if old_entry is not None else None
        if old is not None:
            (backup / str(index)).write_bytes(old)
        manifest.append({'path': str(path), 'backup': str(index) if old is not None else None,
                         'before_sha256': hashlib.sha256(old).hexdigest() if old is not None else None,
                         'after_sha256': hashlib.sha256(data).hexdigest() if data is not None else None})
    (backup / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    published = []
    try:
        for path, data in files.items():
            if data is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, data)
            published.append(path)
    except BaseException:
        for path in reversed(published):
            if previous[path] is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, previous[path][0])
                default_mode = 0o755 if path.suffix == '.so' else 0o644
                if previous[path][1] != default_mode:
                    path.chmod(previous[path][1])
        raise
    return runtime, unit_path, backup


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--with-classicui', action='store_true', help='Install the verified Fcitx 5.1.23 compatibility build')
    parser.add_argument('--addon-dir', type=Path, default=Path.home() / '.local/lib/fcitx5')
    args = parser.parse_args()
    result = install(Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share'),
                     Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'),
                     Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state'), args.with_classicui, args.addon_dir)
    print('\n'.join(map(str, result)))
    print('Enable: systemctl --user daemon-reload && systemctl --user enable --now natsc-candidate-ui.service')
    print('New addon discovery requires one Fcitx restart. Stop Qt Quick panel: systemctl --user disable --now natsc-candidate-ui.service (Classic UI remains active)')
