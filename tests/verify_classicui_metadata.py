#!/usr/bin/env python3
"""Verify real Fcitx metadata resolution across an upgrade in isolated data roots."""
from pathlib import Path
import tempfile,os,subprocess,shlex,time
root=Path(__file__).resolve().parents[1]
(root/'build/candidate-ui').mkdir(parents=True,exist_ok=True)
subprocess.run(['c++','-std=c++20','-O2','-Wall','-Wextra','-Werror',str(root/'tests/test_classicui_metadata.cc'),'-o',str(root/'build/candidate-ui/test-classicui-metadata'),*shlex.split(subprocess.check_output(['pkg-config','--cflags','--libs','Fcitx5Core'],text=True))],check=True)
with tempfile.TemporaryDirectory(prefix='metadata-upgrade-',dir=root/'build') as temp:
 p=Path(temp);user=p/'user';system=p/'system';(system/'fcitx5/addon').mkdir(parents=True)
 env={**os.environ,'XDG_DATA_HOME':str(user),'XDG_DATA_DIRS':str(system),'FCITX_DATA_HOME':str(user/'fcitx5'),'FCITX_DATA_DIRS':str(system/'fcitx5'),'SKIP_FCITX_PATH':'1'}
 for version,library,ondemand,dependency in [('5.1.23','libclassicui','true','wayland'),('5.1.24','libclassicui-new','false','new-system-dependency')]:
  (system/'fcitx5/addon/classicui.conf').write_text(f'[Addon]\nName=System UI\nCategory=UI\nType=SharedLibrary\nVersion={version}\nLibrary={library}\nOnDemand={ondemand.title()}\n[Addon/Dependencies]\n0=core\n[Addon/OptionalDependencies]\n0={dependency}\n')
  subprocess.run([str(root/'build/candidate-ui/test-classicui-metadata'),version,library,ondemand,dependency],env=env,check=True)
 print('PASS real AddonManager reads upgraded system version/library/dependencies/OnDemand without user config refresh')

def system_addon_dir():
    try:
        libdir = subprocess.check_output(['pkg-config', '--variable=libdir', 'Fcitx5Core'], text=True).strip()
        if libdir:
            return str(Path(libdir) / 'fcitx5')
    except (OSError, subprocess.CalledProcessError):
        pass
    return '/usr/lib/fcitx5'


addon_dir = system_addon_dir()
with tempfile.TemporaryDirectory(prefix='library-fallback-',dir=root/'build') as temp:
 p=Path(temp);(p/'addons').mkdir();(p/'addons/libclassicui.so').write_bytes(b'invalid ELF simulates an unloadable user shim')
 env={**os.environ,'XDG_CONFIG_HOME':str(p/'config'),'XDG_DATA_HOME':str(p/'data'),'XDG_STATE_HOME':str(p/'state'),'XDG_CACHE_HOME':str(p/'cache'),'FCITX_ADDON_DIRS':str(p/'addons')+':'+addon_dir}
 for name in ['DISPLAY','WAYLAND_DISPLAY','WAYLAND_SOCKET','DBUS_SESSION_BUS_ADDRESS']:env.pop(name,None)
 with (root/'build/classicui-library-fallback.log').open('w') as log:
  child=subprocess.Popen(['fcitx5','--disable=all','--enable=classicui','--keep'],env=env,stdout=log,stderr=log)
  try:
   for _ in range(40):
    if child.poll() is not None:raise RuntimeError('Fcitx exited')
    maps = Path(f'/proc/{child.pid}/maps').read_text()
    if f'{addon_dir}/libclassicui.so' in maps or f'{Path(addon_dir).resolve()}/libclassicui.so' in maps:break
    time.sleep(.05)
   else:raise RuntimeError('System ClassicUI not loaded')
   print('PASS actual Fcitx skips unloadable user library and loads system ClassicUI')
  finally:
   child.terminate();child.wait(timeout=5)
