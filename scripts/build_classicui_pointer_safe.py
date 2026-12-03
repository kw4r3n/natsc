#!/usr/bin/env python3
"""Build a pinned, user-local ClassicUI with foreign-surface guards."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '5.1.23'
COMMIT = '27cca6e0239938b2d53937061d0980c087856b22'


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def main():
    if run('pkg-config', '--modversion', 'Fcitx5Core') != VERSION:
        raise RuntimeError('This compatibility patch requires Fcitx ' + VERSION)
    source = ROOT / 'build/fcitx5-pointer-safe'
    build = ROOT / 'build/fcitx5-pointer-safe-build'
    patch = ROOT / 'candidate-ui/patches/fcitx5-5.1.23-foreign-surface.patch'
    if source.is_symlink():
        raise RuntimeError(f'Refusing symlink ClassicUI source path: {source}')
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.fcitx5-pointer-safe-', dir=source.parent) as temp:
            staging = Path(temp) / 'source'
            subprocess.run(['git', 'init', str(staging)], check=True)
            subprocess.run(['git', '-C', str(staging), 'remote', 'add', 'origin',
                            'https://github.com/fcitx/fcitx5.git'], check=True)
            subprocess.run(['git', '-C', str(staging), 'fetch', '--depth=1', 'origin', COMMIT], check=True)
            subprocess.run(['git', '-C', str(staging), 'checkout', '--detach', 'FETCH_HEAD'], check=True)
            if run('git', '-C', str(staging), 'rev-parse', 'HEAD') != COMMIT:
                raise RuntimeError('Unexpected Fcitx source revision')
            staging.rename(source)
    if run('git', '-C', str(source), 'rev-parse', 'HEAD') != COMMIT:
        raise RuntimeError('Unexpected Fcitx source revision')
    status = subprocess.check_output(
        ['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=all'],
        text=True,
    )
    if status:
        if any(line.startswith('??') or line[:2] != ' M' for line in status.splitlines()):
            raise RuntimeError('Preserving modified ClassicUI build sources')
        reverse = subprocess.run(
            ['git', '-C', str(source), 'apply', '--reverse', '--check', str(patch)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        diff = subprocess.check_output([
            'git', '-C', str(source),
            '-c', 'diff.noprefix=false',
            '-c', 'diff.mnemonicPrefix=false',
            '-c', 'diff.algorithm=myers',
            '-c', 'color.diff=never',
            'diff', '--no-ext-diff', '--',
        ])
        if reverse.returncode != 0 or diff != patch.read_bytes():
            raise RuntimeError('Preserving modified ClassicUI build sources')
    else:
        subprocess.run(['git', '-C', str(source), 'apply', str(patch)], check=True)
    subprocess.run(['git', '-C', str(source), 'submodule', 'update', '--init', '--depth', '1'], check=True)
    cmake = os.environ.get('CMAKE', 'cmake')
    subprocess.run([cmake, '-S', str(source), '-B', str(build), '-G', 'Ninja',
                    '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_SKIP_RPATH=ON',
                    '-DENABLE_TEST=OFF', '-DENABLE_TESTING_ADDONS=OFF',
                    '-DENABLE_ENCHANT=OFF', '-DENABLE_EMOJI=OFF', '-DBUILD_SPELL_DICT=OFF',
                    '-DUSE_SYSTEM_PLASMA_WAYLAND_PROTOCOLS=OFF'], check=True)
    subprocess.run([cmake, '--build', str(build), '--target', 'classicui', '-j', '4'], check=True)
    binary = build / 'bin/libclassicui.so'
    dynamic = run('readelf', '-d', str(binary))
    if '(RPATH)' in dynamic or '(RUNPATH)' in dynamic:
        raise RuntimeError('ClassicUI must use system runtime libraries')
    destination = ROOT / 'build/candidate-ui'
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(binary, destination / 'libnatsc-classicui.so')
    loader = destination / 'libnatsc-classicui-loader.so'
    system_library = str(Path(run('pkg-config', '--variable=libdir', 'Fcitx5Core')) / 'fcitx5/libclassicui.so')
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-fPIC', '-shared',
                    '-Wall', '-Wextra', '-Werror', str(ROOT / 'candidate-ui/classicui_loader.cc'),
                    '-DNATSC_SYSTEM_CLASSICUI=' + json.dumps(system_library), '-o', str(loader),
                    *shlex.split(run('pkg-config', '--cflags', 'Fcitx5Core')), '-ldl'], check=True)
    if 'libFcitx' in run('readelf', '-d', str(loader)):
        raise RuntimeError('Loader must resolve the public core API from its host')
    test = destination / 'test-classicui-loader'
    subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-Wall', '-Wextra', '-Werror',
                    '-rdynamic', str(ROOT / 'tests/test_classicui_loader.cc'), '-o', str(test),
                    *shlex.split(run('pkg-config', '--cflags', '--libs', 'Fcitx5Core')), '-ldl'], check=True)
    for version, expected in [(VERSION, str(destination / 'libnatsc-classicui.so')),
                              ('5.1.24', system_library)]:
        subprocess.run([str(test), str(loader), expected],
                       env={**os.environ, 'NATSC_TEST_CORE_VERSION': version}, check=True)
    with tempfile.TemporaryDirectory(prefix='classicui-loader-', dir=destination) as temp:
        fallback_loader = Path(temp) / loader.name
        shutil.copy2(loader, fallback_loader)
        subprocess.run([str(test), str(fallback_loader), system_library],
                       env={**os.environ, 'NATSC_TEST_CORE_VERSION': VERSION}, check=True)
    manifest = {'loader_sha256': hashlib.sha256(loader.read_bytes()).hexdigest(),
                'system_library': system_library, 'version': VERSION, 'source_commit': COMMIT,
                'patch_sha256': hashlib.sha256(patch.read_bytes()).hexdigest(),
                'binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest()}
    (destination / 'classicui-provenance.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(destination / 'classicui-provenance.json')


if __name__ == '__main__':
    main()
