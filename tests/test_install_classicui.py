import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import install_candidate_ui as installer


class ClassicUIInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = root = Path(self.temp.name)
        shutil.copytree(installer.ROOT / 'candidate-ui', root / 'candidate-ui')
        self.build = build = root / 'build/candidate-ui'
        build.mkdir(parents=True)
        (build / 'libnatscquick.so').write_bytes(b'quick fixture')
        self.loader, self.binary = b'loader fixture', b'patched classic fixture'
        (build / 'libnatsc-classicui-loader.so').write_bytes(self.loader)
        (build / 'libnatsc-classicui.so').write_bytes(self.binary)
        patch_bytes = (root / 'candidate-ui/patches/fcitx5-5.1.23-foreign-surface.patch').read_bytes()
        provenance = {'loader_sha256': hashlib.sha256(self.loader).hexdigest(), 'version': '5.1.23',
                      'source_commit': '27cca6e0239938b2d53937061d0980c087856b22',
                      'binary_sha256': hashlib.sha256(self.binary).hexdigest(),
                      'patch_sha256': hashlib.sha256(patch_bytes).hexdigest()}
        (build / 'classicui-provenance.json').write_text(json.dumps(provenance))
        self.metadata = root / 'system-classicui.conf'
        self.metadata.write_text('[Addon]\nVersion=5.1.23\nLibrary=libclassicui\n')
        self.data, self.config, self.state, self.addons = (root / part for part in ('data', 'config', 'state', 'lib'))
        self.runtime = self.data / 'natsc/candidate-ui'
        self.override = self.data / 'fcitx5/addon/classicui.conf'
        self.enterContext(patch.object(installer, 'ROOT', root))
        self.enterContext(patch.object(installer, 'CLASSICUI_METADATA', self.metadata))

    def install(self):
        return installer.install(self.data, self.config, self.state, with_classicui=True, addon_home=self.addons)

    def legacy_override(self):
        self.override.parent.mkdir(parents=True)
        contents = self.metadata.read_text().replace('Library=libclassicui', f'Library={self.runtime}/libnatsc-classicui-loader')
        self.override.write_text(contents)
        backup = self.state / 'natsc/backups/qtquick-previous'
        backup.mkdir(parents=True)
        (backup / 'manifest.json').write_text(json.dumps([{'path': str(self.override),
            'after_sha256': hashlib.sha256(contents.encode()).hexdigest()}]))
        return contents

    def test_migration_removes_owned_metadata_and_preserves_backup(self):
        original = self.legacy_override()
        _, _, backup = self.install()
        self.assertFalse(self.override.exists())
        self.assertEqual((self.addons / 'libclassicui.so').read_bytes(), self.loader)
        self.assertEqual((self.addons / 'libnatsc-classicui.so').read_bytes(), self.binary)
        self.assertEqual((self.runtime / 'libnatscquick.so').stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.addons / 'libclassicui.so').stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.addons / 'libnatsc-classicui.so').stat().st_mode & 0o777, 0o755)
        manifest = json.loads((backup / 'manifest.json').read_text())
        entry = next(e for e in manifest if e['path'] == str(self.override))
        self.assertIsNone(entry['after_sha256'])
        self.assertEqual((backup / entry['backup']).read_text(), original)
        self.install()  # An owned installation can be repeated.
        self.assertFalse(self.override.exists())

    def test_migration_after_system_metadata_upgrade(self):
        self.legacy_override()
        upgraded = '[Addon]\nVersion=5.1.24\nLibrary=libclassicui\nOnDemand=False\n[Addon/OptionalDependencies]\n0=new-system-dependency\n'
        self.metadata.write_text(upgraded)
        self.install()
        self.assertFalse(self.override.exists())
        self.assertEqual(self.metadata.read_text(), upgraded)

    def test_unknown_metadata_and_library_preserved(self):
        self.override.parent.mkdir(parents=True)
        self.override.write_text('user customization')
        with self.assertRaisesRegex(RuntimeError, 'unowned.*metadata'):
            self.install()
        self.assertEqual(self.override.read_text(), 'user customization')
        self.override.unlink()
        self.addons.mkdir()
        library = self.addons / 'libclassicui.so'
        library.write_bytes(b'other addon')
        with self.assertRaisesRegex(RuntimeError, 'unowned.*library'):
            self.install()
        self.assertEqual(library.read_bytes(), b'other addon')
        library.unlink()
        library.symlink_to(self.metadata)
        with self.assertRaisesRegex(RuntimeError, 'unowned.*library'):
            self.install()
        self.assertTrue(library.is_symlink())

    def test_modified_owned_metadata_not_removed(self):
        self.legacy_override()
        self.override.write_text(self.override.read_text() + '# user modification\n')
        with self.assertRaisesRegex(RuntimeError, 'unowned.*metadata'):
            self.install()
        self.assertTrue(self.override.exists())

    def test_failed_migration_restores_files_and_metadata(self):
        original = self.legacy_override()
        real_unlink = Path.unlink
        def fail(path, *args, **kwargs):
            if path == self.override:
                raise OSError('migration unlink failure')
            return real_unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail):
            with self.assertRaisesRegex(OSError, 'migration'):
                self.install()
        self.assertEqual(self.override.read_text(), original)
        self.assertFalse((self.addons / 'libclassicui.so').exists())
        self.assertFalse((self.addons / 'libnatsc-classicui.so').exists())
        self.assertFalse((self.addons / '.natsc-classicui-installed.json').exists())

    def test_interrupted_publication_and_missing_ledger_recover_from_backup(self):
        # Model SIGKILL after a library rename: no Python exception rollback runs.
        self.addons.mkdir()
        (self.addons / 'libclassicui.so').write_bytes(self.loader)
        backup = self.state / 'natsc/backups/qtquick-interrupted'
        backup.mkdir(parents=True)
        (backup / 'manifest.json').write_text(json.dumps([{'path': str(self.addons / 'libclassicui.so'),
            'after_sha256': hashlib.sha256(self.loader).hexdigest()}]))
        self.install()
        (self.addons / '.natsc-classicui-installed.json').write_text('malformed')
        self.install()
        self.assertEqual((self.addons / 'libclassicui.so').read_bytes(), self.loader)

    def test_owned_library_update_uses_previous_hash(self):
        self.install()
        new_loader = b'updated verified loader'
        (self.build / 'libnatsc-classicui-loader.so').write_bytes(new_loader)
        provenance = json.loads((self.build / 'classicui-provenance.json').read_text())
        provenance['loader_sha256'] = hashlib.sha256(new_loader).hexdigest()
        (self.build / 'classicui-provenance.json').write_text(json.dumps(provenance))
        self.install()
        self.assertEqual((self.addons / 'libclassicui.so').read_bytes(), new_loader)

    def test_corrupt_build_or_wrong_metadata_rejected_before_writes(self):
        (self.build / 'libnatsc-classicui.so').write_bytes(b'corrupt')
        with self.assertRaisesRegex(RuntimeError, 'mismatch'):
            self.install()
        (self.build / 'libnatsc-classicui.so').write_bytes(self.binary)
        for contents in ('[Addon]\nLibrary=libclassicui\n', '[Other]\nName=missing addon\n'):
            self.metadata.write_text(contents)
            with self.assertRaisesRegex(RuntimeError, 'mismatch'):
                self.install()
        self.metadata.unlink()
        with self.assertRaises(FileNotFoundError):
            self.install()
        self.assertFalse(self.addons.exists())


if __name__ == '__main__':
    unittest.main()
